# Self-hosting guide

## First installation

Use a private PostgreSQL 16 database, an HTTPS domain reachable from staff phones, Docker with Compose v2 and a server that can write to your chosen storage. The counter and server need accurate clocks.

1. From the project root run `python app/scripts/init_env.py` once. It uses Python's standard library to create `app/.env` with fresh signing and encryption keys. Keep it private. Back it up separately from the database. Replacing the encryption key breaks access to stored Telegram tokens.
2. The bundled database password is for development. For production, before creating the volume, generate a random URL-safe password. Set `POSTGRES_PASSWORD` in a private **root** `.env` and replace the password in `DATABASE_URL` inside **app/.env** with the same value. The database host inside Compose is `postgres`. Changing the variable later does not rotate an existing database password.
3. Set `PUBLIC_ORIGIN=https://attendance.example.com` in **app/.env**, replacing the example domain with your real site. Use the exact scheme, hostname and port without a path. Only the local desktop demo uses HTTP on localhost. If you choose `APP_PORT=9191` in the root `.env` for a local trial, use `PUBLIC_ORIGIN=http://localhost:9191` and open that same URL.

   **Protect setup before starting.** Set an optional long random `SETUP_TOKEN` in `app/.env` or keep the site private until you finish the wizard. Without a token, the first visitor can claim the installation. Never include the token in a URL.
4. Choose storage below. Launch with `docker compose up -d --build`. The app binds to localhost port 8080 by default. The database has no host port. Set `APP_PORT` in the root environment to change the app port.
5. Run `make migrate-up`. Without Make use `docker compose exec app python scripts/migrate.py up`. Use `make setup` to combine the Compose start and migration steps. The app never migrates automatically. Until the schema is ready, the site displays a migration message.
6. Serve the app through a reverse proxy with a valid certificate. A minimal Caddy site on the same host can use the following configuration. Replace the domain. Avoid logging query strings containing short-lived codes or request bodies containing photos.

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

Allow HTTPS from the counter to the server and keep the counter's HTTP service private. Use a trusted certificate chain supported by the firmware. Verify sign-in from a phone before printing stickers. The app keeps Secure cookies in all environments.

## Proxy and readiness

Use a direct connection from the trusted reverse proxy to the app. The Caddy example overwrites X-Real-IP with the address of the connecting client. In `app/.env`, set `TRUSTED_PROXIES` to the immediate proxy address as seen by the app. With Docker this may be a bridge gateway. Separate multiple IPs or CIDR ranges with spaces. Keep the app port private. Leave the setting empty if the proxy does not overwrite X-Real-IP. Empty uses only the direct peer, so all users behind one proxy may share a quota.

Each worker limits requests per client IP over 60 seconds. Login and account edits share 60 requests, session checks and logout share 180, setup accepts 20, device heartbeats accept 180 and scans accept 240. These in-memory limits reset on restart. For multiple workers or replicas, enforce a shared limit at your entry proxy as well.

The image checks `GET /health`. Expect HTTP 503 until migrations are ready and HTTP 200 with `{"status":"ok"}` after a successful database query. Schema compatibility is checked at startup and retried while pending. Use `docker compose ps` to check health. Run migrations before opening traffic. The database has a separate health check.

## Create the workspace

Open your HTTPS origin. While no administrator exists, the site redirects to `/setup`.

1. Enter the main branch name and a unique branch code of 1 to 100 lowercase letters, digits or hyphens. This code is the workspace slug used by employees.
2. Select the IANA time zone for attendance and reports. The default is `Asia/Jakarta`.
3. Enter the owner's name, email address and the same password twice. Use 12 to 256 characters. Enter the setup token if prompted.
4. Select **Create workspace**. The site signs you into the dashboard. A second submission cannot create another owner. You can remove the setup token from `app/.env` after setup and recreate the app container. This does not reopen setup.

Return to `/admin/login` with your email and password. Employees open the counter on their workplace Wi-Fi, check the displayed branch and sign in with their phone number and PIN. Direct employee links are blocked. Keep Secure cookies enabled. If your browser rejects the cookie after registration, the account already exists. Correct the HTTPS origin and sign in as the administrator.

## Upgrade for multiple branches

Back up PostgreSQL, the environment files and selfie storage. Update the source in the existing Compose project directory, keeping the same database volume and configuration. Pause traffic during the upgrade. Run these commands from the project root.

```sh
docker compose up -d --build
docker compose exec app python scripts/migrate.py up
docker compose exec app python scripts/migrate.py status
```

Check for `0004_admin_branches APPLIED`, `0005_admin_roles APPLIED`, `0006_operations APPLIED` and `0007_counter_scans APPLIED`. Confirm the app is healthy. Migration 0006 adds the audit log, branch archives, manual clock outs and photo expiry. The migration does not remove photos. Sign in at `/admin/login` with the original owner account. Confirm **Super Admin** appears in the menu and the original workspace appears as **Main** in **Branch**. The workspace slug is now labeled **Branch Code**. Existing employee PINs and device credentials remain valid.

**Coordinate the web and firmware upgrade.** Migration 0007 adds temporary scan tickets. Update each [ESP32](../firmware/README.md) to the matching firmware without erasing its settings. An old board may show Online while its legacy `/attendance?t=` links are refused. Existing QR stickers work as long as the local IP stays the same. Keep proxy query strings out of access logs. On a phone, confirm a direct visit to `/login` returns scan instructions with status 403. Scan the counter, verify the branch, sign in, then scan again within 30 minutes to check that a fresh link opens the camera without another PIN. Resume traffic after checking each counter.

**Employee sessions on upgrade.** If migration 0007 is applied and your devices already issue signed `/scan` links, deploy the updated web app to enforce the 30-minute limit. This change requires no new migration or firmware installation. An old `EMPLOYEE_SESSION_DAYS` setting is ignored. Older long-lived employee sessions are rejected immediately. After 30 minutes from successful sign-in, check that a new scan requests the employee's phone number and PIN. A session ending does not record a clock out. Admin sessions retain their configured lifetime.

Migration 0005 treats each legacy administrator as an independent Super Admin. Each keeps their original workspace and additional branch grants. If you used custom SQL to add administrators before upgrading, review those accounts first. The migration cannot identify staff accounts you created outside the application. Integrations that check login or session responses must recognize `SUPER_ADMIN` as well as `ADMIN`.

Use **Branch** → **Add Branch** for each additional workspace under this login. Choose the branch before registering devices or adding staff. Renaming a branch or changing its code updates the label employees see on their next scan. See [Manage multiple branches](../README.md#manage-multiple-branches).

Use **Admin** → **Add Admin** to delegate existing branches. An admin account can cover one or more branches. See [Assign admin access](../README.md#assign-admin-access). To verify, sign in as a delegated admin in a separate browser session and check **Branch**. Only their assignments should be visible. The **Admin** menu and **Add Branch** button should be absent.

Migration 0006 refuses rollback if it would discard audit history, archived branches, manual attendance or photo expiry records. Migration 0005 blocks rollback while any delegated account exists, including inactive accounts. Older releases would give them owner rights. Migration 0004 also blocks rollback while branch grants exist. For a full rollback, use matching application and database backups and account for any new attendance data first.

## Account recovery

Use **My Account** when signed in. For emergency recovery, run the following in a trusted interactive server terminal. It prompts for the admin email and the new password twice without putting the password on the command line.

```sh
docker compose exec app python scripts/reset_password.py
```

Recovery clears the login lock, expires previous sessions and logs the recovery. It preserves account status and branch access.

## CLI alternatives

Use these only as alternatives to the wizard. The command line connects directly to the database and does not require a web setup token.

- To create an independent workspace with its own Super Admin from a trusted terminal, run `docker compose exec app python scripts/seed.py --owner` and follow the prompts. An existing slug is left untouched. Use **Admin** in the dashboard for staff who manage existing branches.
- For a disposable demo only, use `make seed` or `docker compose exec app python scripts/seed.py`. Keep the one-time owner login, employee PIN and device key private. Never seed demo credentials in production.

## Private local folder

For a native installation set `STORAGE_DRIVER=local` and `LOCAL_STORAGE_DIR=./storage/selfies` or an absolute directory such as `/mnt/data/hadirkan-selfies`. Run the application from `app/`. The default Docker mount is `./storage/selfies` on the host. Set `SELFIE_HOST_DIR` in the **root** environment to change it. Docker exposes that folder to the application as `/data/selfies`, overriding the native path setting.

On Linux create the new host directory with UID 10001 write access. Avoid changing permissions on shared directories. On Docker Desktop grant file sharing for the selected drive if needed.

```sh
sudo install -d -m 750 -o 10001 -g 10001 /mnt/data/hadirkan-selfies
```

Set the host path before creating the containers. Verify it with `docker compose exec app test -w /data/selfies`. Never put private photos in the static folder. Object keys are under `orgs/<organization-id>/<year>/<month>/`.

## Private S3 storage

Set `STORAGE_DRIVER=s3`, `S3_BUCKET` and optionally `S3_KEY_PREFIX=hadirkan/selfies`. Give the app a dedicated key with read, write and delete access limited to this bucket or prefix. Keep public access disabled. Store the credentials in `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`, or use the SDK's credential chain.

| Provider | S3_ENDPOINT_URL | S3_REGION | S3_ADDRESSING_STYLE |
| --- | --- | --- | --- |
| [Cloudflare R2](https://developers.cloudflare.com/r2/api/s3/api/) | https://<account_id>.r2.cloudflarestorage.com | auto | auto |
| [Backblaze B2](https://www.backblaze.com/docs/cloud-storage-s3-compatible-api) | https://s3.<region>.backblazeb2.com | Bucket region | path |
| AWS S3 | Leave blank | Bucket region | virtual |
| MinIO | Your private HTTPS endpoint | Configured region | path |

For R2 create a private bucket, create an object read/write API token scoped to it and use its S3 access key pair. For B2 create a private bucket, copy its S3 endpoint and create a bucket-scoped application key. Use the key ID and application key. For other S3 providers confirm signature v4 support.

The default `S3_SERVE_MODE=presigned` redirects authorized admins to a temporary URL valid for `S3_PRESIGNED_EXPIRES_SEC=300` seconds. Anyone with that URL can use it during its lifetime. Use `proxy` if the bucket endpoint is only reachable from the server. Recreate the app container after changing configuration. Switching the driver affects new photos only. Keep the old directory, bucket, prefix and credentials available or migrate objects separately.

## Telegram notifications

1. Use [BotFather](https://t.me/BotFather) to create a bot with `/newbot`. Keep the issued token private.
2. Start a private conversation with the bot or add it to a restricted admin group. Send the bot a command in that chat. Read the numeric `message.chat.id` through the [Bot API getUpdates method](https://core.telegram.org/bots/api#getupdates) from a trusted environment. Avoid exposing tokens in browser history or logs. If a webhook is configured, use the existing receiver.
3. Save the token and chat ID under **Setting**. Click **Test Connection**. Enable notifications and save again. Clear **Attach Selfie** for text-only alerts.
4. Review group membership and staff consent before enabling photo alerts. Telegram receives a separate copy and has its own retention rules. A failed notification does not undo attendance. Delivery is best effort. Never use Telegram as the only archive.

## Browser installer

Build with `pio run -d firmware` and then `python firmware/package_image.py` from the root using the same Python environment as PlatformIO. The script produces a merged image at offset zero, verifying all four sections. Alternatively unpack a release's installer archive. Serve the entire `docs/flasher` folder on HTTPS or run this local preview:

```sh
python -m http.server 8090 --bind 127.0.0.1 --directory docs/flasher
```

Open [the local installer](http://localhost:8090/) in a supported desktop browser. It loads [ESP Web Tools](https://esphome.github.io/esp-web-tools/) over the internet. Verify the device type and back up existing firmware before installation. Follow [the counter guide](../firmware/README.md) after flashing. The setup network has a shared default password. Provision in a controlled area.

## Operations

- Run `docker compose exec app python scripts/migrate.py status` to check schema state. Back up the database and images before upgrades. Rebuild and run migrations before accepting traffic.
- From `app/`, use `python scripts/migrate.py down --steps 1` only after a backup. `down --all` removes the application schema and its records. It is intended for disposable databases.
- Keep database access, device credentials and storage keys private. Use a documented photo retention schedule, restrict manager accounts and periodically check backups. Automatic photo expiry is off by default.
- For local development use Python 3.12, Node 22 and uv. Set DATABASE_URL to a local database, install dependencies as described in the README and run `uv run python src/main.py --log-level WARNING` from `app/`.

## Photo retention

The default `SELFIE_RETENTION_DAYS=0` keeps automatic deletion off. Review your retention policy and backups first. For example, preview how many images are older than 90 days with the following read only command.

```sh
docker compose exec app python scripts/retention.py --days 90
```

Adding `--apply` permanently deletes matching images from their original storage. A positive `SELFIE_RETENTION_DAYS` in `app/.env` applies automatic deletion on startup with a ready database and every 24 hours thereafter. Recreate the app container after changing it. This affects all branches including archived ones. Keep both storage backends accessible if you changed drivers.

The job keeps attendance records and worked hours. It clears the image reference after successful deletion and retries failed entries on a later run. Backups, versioned object history and Telegram copies have separate lifetimes.
