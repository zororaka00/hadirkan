<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="app/src/static/img/logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="app/src/static/img/logo-light.png">
    <img alt="Hadirkan" src="app/src/static/img/logo-light.png" height="44">
  </picture>
</h1>

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-blue)
![ESP32](https://img.shields.io/badge/hardware-ESP32-orange)

**Open-source attendance for small teams, designed for a five-second check-in.**

Run one 30-pin ESP32 DevKit V1 at the counter. Staff use their phone browser on their workplace Wi-Fi. There is no mobile app, no extra sensor, no Wi-Fi switching and no GPS tracking. Selfies stay on a local drive or in a private S3-compatible bucket. Telegram Bot API alerts, with or without a photo, are optional and free.

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Requirements](#requirements)
- [Quick start (local trial)](#quick-start-local-trial)
- [Production deployment](#production-deployment)
- [First-time setup in the dashboard](#first-time-setup-in-the-dashboard)
- [Manage multiple branches](#manage-multiple-branches)
- [Assign admin access](#assign-admin-access)
- [Configuration](#configuration)
- [Security and privacy](#security-and-privacy)
- [FAQ](#faq)
- [Development](#development)
- [Contributing](#contributing)
- [License](#license)

## How it works

GPS-only time clocks accept location data from a phone, and a fake GPS app can change that data. Hadirkan instead asks for a short-lived signed link issued by a device on the workplace network, plus a fresh front-camera selfie. The camera page targets Android Chrome and iOS Safari.

1. Scan a printed QR sticker, or open a saved counter shortcut, on the workplace Wi-Fi.
2. The board redirects the phone to the HTTPS app with a single-use link. The server verifies the counter and displays its branch. On the first visit, enter your phone number and PIN and allow camera access. Your session lasts **30 minutes from sign-in**. During that time a fresh scan in the same branch opens the camera without another PIN. Scans and attendance submissions never extend the session.
3. Tap **Clock In Now** or **Clock Out Now**. The browser adds a visible timestamp and the branch name, compresses the selfie and submits it. Look for the green receipt.
4. After clock in, the screen shows separate countdowns for your session and your shift. The app shows the scheduled end in branch time, plus the latest clock out 16 hours after clock in. Without a schedule or after the scheduled end, the countdown uses the 16-hour deadline. Always scan again to clock out, including for early departures. When your session ends, the camera closes and your activity disappears. Your shift stays open. Scan again and enter your phone number and PIN to continue.

Opening the website directly shows scan instructions. Direct requests to `/login` and `/attendance` return 403 even with an active employee session. A scan lasts about 30 to 60 seconds. If it expires or you refresh the page, reopen the local counter address or scan the sticker again.

```mermaid
flowchart LR
  LAN[Workplace Wi-Fi] --> ESP[ESP32 at a fixed LAN address]
  ESP -->|HTTP 302 with signed link| Phone[Employee phone]
  Phone -->|HTTPS and one-tap selfie| App[Hadirkan server]
  App --> DB[(PostgreSQL)]
  App --> Files[Local folder or private S3]
  App --> Owner[Owner dashboard and reports]
  App -. Optional .-> Alerts[Telegram bot]
```

> [!NOTE]
> The 5–7 second goal assumes an active session, camera permission and a responsive network. Measure it on your own phones and router. The LAN check discourages GPS spoofing, but a relayed unused link, remote network access or a modified client can still defeat it. A selfie helps with review. It does not prove liveness.

## Features

- Counter-only employee entry with automatic branch selection and a clock out countdown.
- One-tap clock in and out with a timestamped selfie.
- A Super Admin manages all their branches and can assign each admin one or more workspaces. Each branch has a separate time zone, staff roster and shift schedule.
- Branch dashboard, searchable attendance history, manual clock out with a reason, and monthly Excel and CSV reports.
- Selfie storage in a local folder or a private S3-compatible bucket (Cloudflare R2, Backblaze B2, AWS S3, MinIO).
- Optional Telegram notifications.
- Browser-based or PlatformIO firmware flashing.

## Requirements

| Component | Needs |
| --- | --- |
| Server | Linux host or VPS with Docker and Compose v2, a public HTTPS domain and an accurate clock |
| Database | PostgreSQL 16 (bundled in `docker-compose.yml` for the default setup) |
| Counter | 30-pin ESP32 DevKit V1 with a USB cable, on the workplace Wi-Fi at a fixed LAN address |
| Tools | Python 3 (for the setup script) and Make (optional) |
| Staff | A phone with Android Chrome or iOS Safari and a front camera |

## Quick start (local trial)

Start with an empty local database and create your first workspace in the browser. Use HTTPS for real staff.

```sh
git clone https://github.com/<your-account>/hadirkan.git
cd hadirkan

# Create app/.env with fresh secrets. It never overwrites an existing file.
python app/scripts/init_env.py

# Linux only: create a selfie folder writable by the app user (UID 10001).
sudo install -d -m 750 -o 10001 -g 10001 storage/selfies

docker compose up -d --build
make migrate-up
```

`make setup` combines the last two commands. Without Make, start Compose and run `docker compose exec app python scripts/migrate.py up`. The app does not run migrations on startup.

1. Open <http://localhost:8080>. A new installation redirects to `/setup`. If you set a different `APP_PORT` in the root `.env`, use that port in both the browser and `PUBLIC_ORIGIN` in `app/.env`.
2. Enter your main branch name, a unique branch code, your name, email and password twice (at least 12 characters). Choose your time zone. The default is `Asia/Jakarta`. Enter the setup token if configured.
3. Select **Create Workspace** to enter the dashboard as Super Admin. Setup closes once an administrator exists. Both admin roles use `/admin/login`. Employees start at their branch counter.

For optional demo data or command-line provisioning, see [CLI alternatives](docs/DEPLOY_SELFHOST.md#cli-alternatives).

> [!NOTE]
> Secure cookies are always on. For a desktop trial, use a browser that accepts Secure cookies on `localhost`. Phones and the counter need the HTTPS setup below.

## Production deployment

Follow the full [self-hosting guide](docs/DEPLOY_SELFHOST.md). In short:

1. **Create secrets.** Run `python app/scripts/init_env.py` once. Back up `app/.env` separately from the database. Replacing `APP_ENCRYPTION_KEY` breaks access to stored Telegram tokens.
2. **Replace the development database password.** Before the first start, put a random URL-safe value in `POSTGRES_PASSWORD` in a private root `.env`. Use the same value in `DATABASE_URL` in `app/.env`.
3. **Protect the first visit.** Set `PUBLIC_ORIGIN=https://attendance.example.com` in `app/.env` using the exact browser origin, including any non-default port. Set a long random `SETUP_TOKEN` before exposing the site or keep access private until setup is complete. Without the token anyone who can reach an unclaimed site can become its first administrator.
4. **Choose photo storage.** Use a local folder, or a private S3 bucket with a dedicated key scoped to that bucket. See [storage options](docs/DEPLOY_SELFHOST.md#private-local-folder).
5. **Start and migrate.**

   ```sh
   docker compose up -d --build
   make migrate-up
   ```

6. **Put a reverse proxy with a valid certificate in front.** The app only listens on `127.0.0.1:8080`, and the database has no host port. A minimal Caddy configuration:

   ```caddyfile
   attendance.example.com {
       request_body {
           max_size 220KB
       }
       reverse_proxy 127.0.0.1:8080
   }
   ```

   Do not log query strings, which contain short-lived codes, or request bodies, which contain photos.
7. **Open the HTTPS site.** Complete `/setup` with the owner details. Confirm you can sign out and return through `/admin/login`.
8. **Verify employee sign-in** from a phone by opening the configured ESP32's private address on the workplace Wi-Fi before printing stickers.

To upgrade, pull the latest code, run `docker compose up -d --build`, then `make migrate-up`. Back up the database and `app/.env` first.

## First-time setup in the dashboard

1. Open **Setting** to choose the time zone and shifts. To use Telegram, create a bot with [BotFather](https://t.me/BotFather), save the bot token and chat ID and send a test.
2. Open **Employee** to add staff, assign shifts and give each person a private PIN.
3. Choose the branch. In **Device**, add a counter and select **Copy Setup** in **Connect Counter**. The copied value includes the one-time secret. Keep it private. Flash the board with [PlatformIO](firmware/README.md) or the [browser installer](docs/DEPLOY_SELFHOST.md#browser-installer), then enter the Wi-Fi settings and use **Paste setup**. When the correct LAN IP appears, use **Print QR**.
4. Open **History** to review up to 366 days of attendance in the branch time zone. Filter by employee, counter or status. Select a photo to inspect it. Open shifts show **In Progress**. A missing clock out becomes **Incomplete** after 16 hours.
5. For early departures, use **Overview → Help Clock Out**. Verify the existing check-in, selfie and actual leaving time, then select **Help Clock Out** on that row. Use server time for an employee leaving now or enter the actual branch-local date and time. Record the reason. For an older **Incomplete** entry use **History → Add Clock Out**. Both admin roles can add a missing clock out in an assigned branch. The entry identifies the admin and has no selfie. The end must be after the start, within 16 hours, before the next shift and no later than now.
6. In **Report**, choose a month and check the incomplete count before exporting Excel or CSV. Only completed pairs contribute to work hours. Overnight work belongs to the month of the clock in.

## Manage multiple branches

One workspace represents one branch. Your original workspace is the main branch. After an [upgrade](docs/DEPLOY_SELFHOST.md#upgrade-for-multiple-branches), sign in with the same admin account. Existing employee codes and attendance history stay in place.

1. As Super Admin, open **Branch** and choose **Add Branch**.
2. Enter the name, a unique branch code and the local time zone. Choose **Create Branch**. The new workspace opens immediately.
3. Set up that branch's shifts, employees, counters and optional Telegram alerts. New branches start empty. Employees see the branch automatically when they scan its counter.
4. Use **Switch Branch** to change branches on the current page, or open **Branch** to search, filter and edit. On a phone, open the menu in the upper left corner.

Each tab can show a different branch. Check the name above the page title before saving. Excel and CSV downloads include the branch code in the filename and cover only the selected branch.

The Super Admin can select **Archive** in **Branch** to pause a location. Keep at least one branch open. This blocks attendance, device updates and normal access there, signs out employees and assigned admins, and keeps the records and assignments. The configured photo retention policy still applies. Use **Restore** to reopen the branch. Review the assignments before restoring it.

## Assign admin access

The workspace owner is the Super Admin for all their branches. Adding other admins is optional. Owners set up separately on the same server keep separate accounts and branches.

1. Sign in as Super Admin. Open **Admin** → **Add Admin**.
2. Enter the person's name, a unique email and a password of 12 to 256 characters. Confirm the password.
3. Under **Branch Access**, tick one or more workspaces, then choose **Save Admin**. **Select all** covers the current list. When filtering, **Select results** affects only matching branches. Grant access to new branches separately.
4. The new admin signs in at `/admin/login`. They can manage employees, shifts, devices, reports, selfies, branch settings and Telegram in their assigned workspaces. Only the Super Admin can add branches or manage admin accounts.

Use **Edit** to change an assignment, update an email or reset a password. Leave both password fields blank to keep the current password. Clear **Active account** and save to block sign-in while retaining the assignments. Saving an edit signs the affected admin out of every session. Use **My Account** to edit your own name, email or password. Confirm with your current password. Other sessions expire when you save. See [account recovery](docs/DEPLOY_SELFHOST.md#account-recovery) if you cannot sign in.

The **Audit Log** is available to the Super Admin for the selected branch. It shows who performed actions such as a PIN reset, a key rotation or a manual clock out. Check **History** for the correction reason. In **Setting**, **Remove Token** clears the saved Telegram credential and disables alerts.

**Example.** An admin assigned Jakarta and Bandung can switch between those two branches. A second admin assigned Surabaya sees only Surabaya. Both admins can share a branch when needed.

## Configuration

Settings live in `app/.env`. Copy [`app/.env.example`](app/.env.example) or generate the file with `init_env.py`.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. The Compose host is `postgres`. |
| `JWT_SECRET`, `APP_ENCRYPTION_KEY` | Generated by `init_env.py`. Keep them private and stable. |
| `PUBLIC_ORIGIN` | Exact public HTTPS origin of the app. |
| `SETUP_TOKEN` | Optional shared secret for the first web setup. Leave empty only on a private installation. |
| `STORAGE_DRIVER` | `local` or `s3`. |
| `LOCAL_STORAGE_DIR` | Selfie folder for local storage. Docker mounts the host folder at `/data/selfies`. |
| `S3_*` | Endpoint, bucket, key prefix, credentials and serve mode for S3 storage. |
| `ADMIN_SESSION_DAYS` | Admin session lifetime in days. Employee sessions always last up to 30 minutes. |
| `TRUSTED_PROXIES` | Space separated proxy addresses or CIDRs. Empty by default. [Configure the proxy](docs/DEPLOY_SELFHOST.md#proxy-and-readiness) to overwrite X-Real-IP. |
| `SELFIE_RETENTION_DAYS` | Defaults to 0 (off). [Preview the impact](docs/DEPLOY_SELFHOST.md#photo-retention) before enabling automatic deletion. |

Variables read by Compose from a root `.env`: `POSTGRES_PASSWORD`, `APP_PORT` (default `8080`) and `SELFIE_HOST_DIR` (default `./storage/selfies`).

## Security and privacy

- Never commit `.env` files, device keys, bot tokens or storage credentials. `.gitignore` already excludes `.env` files and `storage/`.
- Never expose the counter's HTTP service to the public internet. Allow only your staff network to reach it on TCP port 80.
- Use HTTPS with a trusted certificate chain, a dedicated staff Wi-Fi and a bucket with public access disabled.
- Selfies are personal data. Tell staff what you collect, set a retention period and follow the privacy rules that apply to you.
- Set the database password before first start. Changing the variable later does not rotate the password of an existing database.
- Report vulnerabilities privately to the maintainer. Do not open a public issue with exploit details.

## FAQ

**Do I need to change my router?** Staff phones must reach the board on TCP port 80. Guest Wi-Fi often blocks device-to-device traffic. A dedicated staff network with a narrow allow rule is better than broad guest access.

**Can I use DHCP?** Yes. Reserve the address, or set a static IP outside the DHCP pool. Reprint stickers if the address changes.

**What happens during an outage?** The board remembers its setup and retries Wi-Fi, and it waits for time sync after a reboot. The server must be reachable for a submission to succeed. There is no offline queue.

**Can someone clock in for a friend?** The PIN, live camera interface, server timestamp and optional manager review discourage it. The server cannot independently establish who held the phone.

**Where are photos kept?** In a folder you choose or in private S3-compatible storage. Grant the app user write access to the folder and restrict bucket permissions. When you change drivers, keep the old storage settings available. Telegram is only an optional notification channel.

More help: [troubleshooting](docs/TROUBLESHOOTING.md).

## Development

Documentation: [architecture and API](docs/ARCHITECTURE.md), [deployment](docs/DEPLOY_SELFHOST.md), [counter setup](firmware/README.md) and [troubleshooting](docs/TROUBLESHOOTING.md).

Requires Python 3.12–3.13, [uv](https://docs.astral.sh/uv/) and Node.js.

```sh
cd app
uv sync --locked
npm ci --ignore-scripts
npm run build
uv run ruff check .
uv run pytest
node --test tests/camera.test.mjs tests/auth.test.mjs tests/ui.test.mjs
```

Or run `make test` from the project root. Set `TEST_DATABASE_URL` to a **disposable** PostgreSQL 16 database to include the migration and application tests. Run the following from `app/` with that variable set for an additional browser test. It uses a temporary schema and a local server.

```sh
npx playwright install chromium --only-shell
npm run smoke
```

```text
app/        Python web app, SQL migrations, scripts and tests
firmware/   ESP32 firmware (PlatformIO)
docs/       Architecture, deployment, troubleshooting and the browser flasher
```

## Contributing

Contributions are welcome. Code, tests, issues and documentation use English. Open a focused pull request with:

- tests for the change;
- paired up and down migrations for any schema change;
- screenshots for UI work;
- no photos, credentials or real staff data in examples.

Open an issue first for large changes.

## License

Hadirkan's original source is released under the [MIT License](LICENSE). Dependencies keep their own licenses. See the [third-party notices](THIRD_PARTY.md).
