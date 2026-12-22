# Self hosting guide

## First installation

Use a private PostgreSQL 16 database, an HTTPS domain reachable from staff phone traffic, Docker with Compose v2, and a server that can write to your chosen storage. Both counter and server need an accurate clock.

1. From the project root run `python app/scripts/init_env.py` once. It uses the Python standard library to create `app/.env` with fresh signing and encryption key material. Keep it private and back it up separately from the database. Replacing the encryption key breaks access to any stored Telegram token.
2. The bundled database password is for development. For production, before creating the volume, generate a random URL safe password. Set `POSTGRES_PASSWORD` in a private **root** `.env` and replace the password in `DATABASE_URL` inside **app/.env** with the same value. The database host inside Compose is `postgres`. Changing the variable later does not rotate an existing database password.
3. Set `PUBLIC_ORIGIN=https://attendance.example.com` in **app/.env**, replacing the example domain with your real site. Use the exact scheme, hostname, and port without a path. Only the local desktop demo uses HTTP on localhost. If you choose `APP_PORT=9191` in the root `.env` for a local trial, use `PUBLIC_ORIGIN=http://localhost:9191` and open that same URL.

   **Protect setup before starting.** Set an optional long random `SETUP_TOKEN` in `app/.env` or keep the site private until you finish the wizard. Without a token, the first visitor can claim the installation. Never include the token in a URL.
4. Choose storage below. Launch with `docker compose up -d --build`. The app binds to localhost port 8080 by default. The database has no host port. Set `APP_PORT` in the root environment to change the app port.
5. Run `make migrate-up`. Without Make use `docker compose exec app python scripts/migrate.py up`. Use `make setup` to combine Compose startup and migration. The app never migrates automatically. Until the schema is ready, the site displays a migration notice.
6. Serve the app through a reverse proxy with a valid certificate. A minimal Caddy site on the same host can use the configuration below. Replace the domain. Avoid logging query string data carrying temporary code or request body data carrying photo upload.

```caddyfile
attendance.example.com {
    request_body {
        max_size 220KB
    }
    reverse_proxy 127.0.0.1:8080 {
        header_up X-Real-IP {remote_host}
    }
}
```

Allow HTTPS from the counter to the server and keep the counter HTTP service private. Use a trusted certificate chain supported by the firmware. Verify login from a phone before printing any QR sticker. The app keeps Secure cookie mode on in every environment.

## Proxy and readiness

Use a direct connection from the trusted reverse proxy to the app. The Caddy example overwrites `X-Real-IP` with the address of the connecting client. In `app/.env`, set `TRUSTED_PROXIES` to the immediate proxy address as seen by the app. With Docker this may be a bridge gateway. Separate multiple IP or CIDR entries with a space. Keep the app port private. Leave the setting empty if the proxy does not overwrite `X-Real-IP`. Leaving it empty uses only the direct peer, so every user behind one proxy may share a quota.

Each worker limits traffic per client IP over 60 seconds. PIN or password login and account edit share 60 requests. Passkey registration and login share a separate 240 requests. Session check and logout share 180, setup accepts 20, device heartbeat accepts 180, and scan accepts 240. This in memory limit resets on restart. For multiple workers or replicas, enforce a shared limit at your entry proxy as well.

The container image checks `GET /health`. Expect HTTP 503 until schema migration is ready and HTTP 200 with `{"status":"ok"}` after a successful database query. Schema compatibility is checked at startup and retried while pending. Use `docker compose ps` to check health. Run migration before opening traffic. The database has a separate health check.

## Create the workspace

Open your HTTPS origin. While no administrator exists, the site redirects to `/setup`.

1. Enter the main branch name and a unique branch code of 1 to 100 lowercase letters, digits, or hyphens. This code is the workspace slug shown to staff.
2. Select the IANA time zone for attendance and report export. The default is `Asia/Jakarta`.
3. Enter the owner name, email address, and the same password twice. Use 12 to 256 characters. Enter the setup token if prompted.
4. Select **Create Workspace**. The site signs you into the dashboard. A second submission cannot create another owner. You can remove the setup token from `app/.env` after setup and recreate the app container. This does not reopen setup.

Return to `/admin/login` with your email and password. Staff open the counter on workplace WiFi, check the displayed branch, and [set up a passkey](../README.md#employee-passkey-and-recovery) with their phone number and PIN. Direct employee link access is blocked. Keep Secure cookie support enabled. If your browser rejects the cookie after registration, the account already exists. Correct the HTTPS origin and sign in as the administrator.

## Upgrade for multi branch

Back up PostgreSQL, every environment file, and selfie storage. Update the source in the existing Compose project directory, keeping the same database volume and configuration. Pause traffic during the upgrade. Run these commands from the project root.

```sh
docker compose up -d --build
docker compose exec app python scripts/migrate.py up
docker compose exec app python scripts/migrate.py status
```

Check for `0004_admin_branches APPLIED`, `0005_admin_roles APPLIED`, `0006_operations APPLIED`, and `0007_counter_scans APPLIED`. Confirm the app is healthy. Migration 0006 adds audit log, branch archive, manual clock out, and photo expiry. The migration does not remove any photo. Sign in at `/admin/login` with the original owner account. Confirm **Super Admin** appears in the menu and the original workspace appears as **Main** in **Branch**. The workspace slug is now labeled **Branch Code**. Existing employee PIN and device credential data remain valid.

**Coordinate the web and firmware upgrade.** Migration 0007 adds temporary scan ticket tracking. If upgrading from before 0007, update each [ESP32](../firmware/README.md) to the matching firmware without erasing its configuration. An old board may show Online while its legacy `/attendance?t=` link is refused. An existing QR sticker keeps working as long as the local IP stays the same. Keep proxy query string data out of access log output. On a phone, confirm a direct visit to `/login` returns scan instruction with status 403.

**Passkey, optional selfie, and scan expiry rollout.** Confirm `0008_employee_passkeys APPLIED`, `0009_optional_selfie APPLIED`, and `0010_scan_expiry APPLIED`. No firmware change is needed for a board already issuing signed scan link redirects. Keep `PUBLIC_ORIGIN` on a stable HTTPS domain (avoid an IP address, which a browser rejects for WebAuthn passkey login). A different hostname will generally require new enrollment. Migration 0008 signs existing staff out and requires first passkey setup at their next scan while keeping PIN data for setup, admin session state, and all attendance history. Migration 0009 adds the per branch `selfie_required` column with default `false` while keeping every existing selfie intact. Migration 0010 adds the per branch `scan_expiry_minutes` column with default `5` minutes (adjustable from 1 to 30 minutes by the Super Admin). Review selfie and scan expiry policy across every workspace from **Branch** (Branch Directory). Plan the rollout outside shift handover. Verify the identity of each employee before setup and replace any shared PIN. For an unsupported phone, enable **Employee → Edit / Access → Allow PIN sign in** before reopening attendance. If a branch requires a selfie or a different scan timeout, sign in as Super Admin and adjust **Setting → Attendance Policy**. Rollback of 0009 is blocked while attendance without a selfie exists, and rollback of 0008 is blocked while a registered passkey exists.

On both Android Chrome and iPhone Safari, scan the counter, verify the branch, enter the phone number and PIN, then create the passkey. Confirm the attendance page opens without asking for camera access when selfie capture is off, and with the live camera when the Super Admin enables **Require selfie for attendance**. Scan again within 30 minutes and verify that the passkey prompt appears without typing a phone number. Cancel and confirm the attendance screen stays closed. Test the PIN exception with a separate account. Each employee session ends 30 minutes after successful sign in and never clocks anyone out automatically.

**Daily attendance, shift rules, and audit detail rollout.** Confirm `0011_daily_attendance APPLIED` and `0012_audit_details APPLIED`. No firmware change is required for boards already running the `0007_counter_scans` signed redirect firmware. Migration 0011 adds the `shifts_valid_duration` check constraint (1 minute to 14 hours) as `NOT VALID` so any existing legacy shift longer than 14 hours does not block the upgrade; review and adjust any legacy shift longer than 14 hours before editing it. Migration 0011 also backfills `attendance_date` and the `scheduled_end_at` snapshot on existing records while leaving pre upgrade same day duplicate entries `NULL` so upgrades complete cleanly, and adds the unique index limiting each employee to one clock in and one clock out per shift attendance day. Migration 0012 adds `audit_logs.detail` so **Audit Log** records readable employee names, branch names, and reasons for manual checkout and **History → Void Shift**.

Migration 0005 treats each legacy administrator as an independent Super Admin. Each keeps their original workspace and any extra branch grant. If you used custom SQL to add an administrator before upgrading, review that account first. The migration cannot identify staff created outside the application. Any integration reading login or session output must recognize `SUPER_ADMIN` as well as `ADMIN`.

Use **Branch** → **Add Branch** for each extra workspace under this login. Choose the branch before registering a device or adding staff. Renaming a branch or changing its code updates the label staff see on their next scan. See [Multi branch setup](../README.md#multi-branch-setup).

Use **Admin** → **Add Admin** to delegate an existing branch. An admin account can cover one or more workspaces. See [Assign admin access](../README.md#assign-admin-access). To verify, sign in as a delegated admin in a separate browser session and check **Branch**. Only assigned branch workspaces should appear, and the **Admin** menu and **Add Branch** button should stay hidden.

Migration 0006 refuses rollback if it would discard audit history, archived branch data, manual attendance, or photo expiry data. Migration 0005 blocks rollback while any delegated account exists, including an inactive account, because an older release would grant owner right. Migration 0004 also blocks rollback while any branch grant exists. For a full rollback, restore a matching application and database backup and account for any new attendance data first.

## Account recovery

Use **My Account** when signed in. For emergency recovery, run the command below in a trusted interactive server terminal. It prompts for the admin email and the new password twice without putting the password on the command line.

```sh
docker compose exec app python scripts/reset_password.py
```

Recovery clears the login lock, ends every previous session, and logs the recovery. It keeps account status and branch access intact.

## CLI alternative

Use these only as an alternative to the wizard. The command line connects directly to the database and does not require a web setup token.

- To create an independent workspace with its own Super Admin from a trusted terminal, run `docker compose exec app python scripts/seed.py --owner` and follow the prompt. An existing slug is left untouched. Use **Admin** in the dashboard for staff who manage an existing branch.
- For a disposable demo only, use `make seed` or `docker compose exec app python scripts/seed.py`. Keep the one time owner login, employee PIN, and device key private. Never seed demo credential data in production.

## Private local folder

For a native installation set `STORAGE_DRIVER=local` and `LOCAL_STORAGE_DIR=./storage/selfies` or an absolute directory such as `/mnt/data/hadirkan-selfies`. Run the application from `app/`. The default Docker mount is `./storage/selfies` on the host. Set `SELFIE_HOST_DIR` in the **root** environment to change it. Docker exposes that folder to the application as `/data/selfies`, overriding the native path setting.

On Linux create the new host directory with UID 10001 write access. Avoid changing permission on a shared directory. On Docker Desktop grant file sharing for the selected drive if needed.

```sh
sudo install -d -m 750 -o 10001 -g 10001 /mnt/data/hadirkan-selfies
```

Set the host path before creating the container. Verify it with `docker compose exec app test -w /data/selfies`. Never put a private photo in the static folder. Object key paths live under `orgs/<organization-id>/<year>/<month>/`.

## Private S3 storage

Set `STORAGE_DRIVER=s3`, `S3_BUCKET`, and optionally `S3_KEY_PREFIX=hadirkan/selfies`. Give the app a dedicated key with read, write, and delete access limited to this bucket or prefix. Keep public access disabled. Store credential values in `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`, or use the default SDK credential chain.

| Provider | S3_ENDPOINT_URL | S3_REGION | S3_ADDRESSING_STYLE |
| --- | --- | --- | --- |
| [Cloudflare R2](https://developers.cloudflare.com/r2/api/s3/api/) | https://<account_id>.r2.cloudflarestorage.com | auto | auto |
| [Backblaze B2](https://www.backblaze.com/docs/cloud-storage-s3-compatible-api) | https://s3.<region>.backblazeb2.com | Bucket region | path |
| AWS S3 | Leave blank | Bucket region | virtual |
| MinIO | Your private HTTPS endpoint | Configured region | path |

For R2 create a private bucket, create an object read/write API token scoped to it, and use its S3 access key pair. For B2 create a private bucket, copy its S3 endpoint, and create a bucket scoped application key. Use the key ID and application key. For another S3 provider confirm signature v4 support.

The default `S3_SERVE_MODE=presigned` redirects an authorized admin to a temporary URL valid for `S3_PRESIGNED_EXPIRES_SEC=300` seconds. Anyone with that URL can open it during its lifetime. Use `proxy` if the bucket endpoint is only reachable from the server. Recreate the app container after changing configuration. Switching the driver affects new photo upload only. Keep the old directory, bucket, prefix, and key available or migrate existing object data separately.

## Telegram alert

1. Use [BotFather](https://t.me/BotFather) to create a bot with `/newbot`. Keep the issued token private.
2. Start a private chat with the bot or add it to a restricted admin group. Send the bot a command in that chat. Read the numeric `message.chat.id` through the [Bot API getUpdates method](https://core.telegram.org/bots/api#getupdates) from a trusted environment. Avoid exposing the token in browser history or log output. If a webhook is configured, use the existing receiver.
3. Save the token and chat ID under **Setting**. Click **Test Connection**. Enable alert delivery and save again. Clear **Attach Selfie** for a text only alert. When **Require selfie for attendance** is off for the branch, **Attach Selfie** is disabled in the UI and Telegram delivers a text only message.
4. Review group membership and staff consent before turning photo alert delivery on. Telegram keeps a separate copy with its own retention rule. A failed alert does not undo attendance. Delivery is best effort, so never use Telegram as the only archive.

## Browser installer

Build with `pio run -d firmware` and then `python firmware/package_image.py` from the root using the same Python environment as PlatformIO. The script produces a merged image at offset zero, verifying all four sections. Alternatively unpack the installer archive from a release. Serve the entire `docs/flasher` folder on HTTPS or run this local preview:

```sh
python -m http.server 8090 --bind 127.0.0.1 --directory docs/flasher
```

Open [the local installer](http://localhost:8090/) in a supported desktop browser. It loads [ESP Web Tools](https://esphome.github.io/esp-web-tools/) over the internet. Verify the device type and back up existing firmware before installation. Follow [the counter guide](../firmware/README.md) after flashing. The setup network has a shared default password. Provision in a controlled area.

## Operation

- Run `docker compose exec app python scripts/migrate.py status` to check schema state. Back up the database and photo storage before an upgrade. Rebuild and run migration before accepting traffic.
- From `app/`, use `python scripts/migrate.py down --steps 1` only after a backup. `down --all` removes the application schema and its data. It is intended for a disposable database.
- Keep database access, device credential, and storage key private. Use a documented photo retention schedule, restrict manager access, and check your backup periodically. Automatic photo expiry is off by default.
- For local development use Python 3.12, Node 22, and uv. Set `DATABASE_URL` to a local database, install dependency packages as described in the README, and run `uv run python src/main.py --log-level WARNING` from `app/`.

## Photo retention

The default `SELFIE_RETENTION_DAYS=0` keeps automatic deletion off. Review your retention policy and backup first. For example, preview how many image files are older than 90 days with the read only command below.

```sh
docker compose exec app python scripts/retention.py --days 90
```

Adding `--apply` permanently deletes each matching image from its original storage. A positive `SELFIE_RETENTION_DAYS` in `app/.env` runs automatic deletion on startup with a ready database and every 24 hours after that. Recreate the app container after changing it. This applies to every branch including any archived branch. Keep both storage backends accessible if you changed driver.

The job keeps attendance history and worked hours total. It clears the image reference after successful deletion and retries any failed entry on a later run. Backup storage, versioned object history, and Telegram copy data each have a separate lifetime.
