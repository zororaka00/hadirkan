<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="app/src/static/img/logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="app/src/static/img/logo-light.png">
    <img alt="Hadirkan" src="app/src/static/img/logo-light.png" height="44">
  </picture>
</h1>

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12 to 3.13](https://img.shields.io/badge/python-3.12%20to%203.13-blue)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-blue)
![ESP32](https://img.shields.io/badge/hardware-ESP32-orange)

**Open source attendance for a small team, built for a five second check in.**

Run one 30 pin ESP32 DevKit V1 at the counter. Staff open their phone browser on workplace WiFi. There is no mobile app, no extra sensor, no WiFi switching, and no GPS tracking. Attendance selfie capture is optional and off by default, controlled per branch by the Super Admin. When turned on, photo storage stays on a local drive or in a private S3 compatible bucket. Telegram Bot API alert delivery, with or without a photo, is optional and free.

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Requirements](#requirements)
- [Quick start (local trial)](#quick-start-local-trial)
- [Production deployment](#production-deployment)
- [First setup in the dashboard](#first-setup-in-the-dashboard)
- [Multi branch setup](#multi-branch-setup)
- [Assign admin access](#assign-admin-access)
- [Configuration](#configuration)
- [Security and privacy](#security-and-privacy)
- [FAQ](#faq)
- [Development](#development)
- [Contributing](#contributing)
- [Support](#support)
- [License](#license)

## How it works

A GPS only time clock accepts location data from a phone, and a fake GPS app can forge that data. Hadirkan instead asks for a temporary signed link from hardware on the workplace network, plus an optional front camera selfie when enabled for the branch by the Super Admin. The attendance page targets Android Chrome and iOS Safari.

1. Scan a printed QR sticker, or open a saved counter shortcut, on workplace WiFi.
2. Check the branch shown on the HTTPS page. On your first visit, open **First sign in or PIN access**, enter your phone number and PIN, then choose **Create passkey** on your own phone. On later visits, choose **Sign in with a passkey** and confirm with your screen lock. If the branch requires a selfie, allow camera access when prompted.
3. Tap **Clock In Now** or **Clock Out Now**. When selfie capture is on for the branch, the browser stamps a visible timestamp and the branch name, compresses the photo, and submits it. When selfie capture is off (the default), the tap submits attendance right away without opening the camera. Look for the green receipt.
4. Your activity stays visible for up to **30 minutes from sign in**. The shift countdown shows the scheduled end in branch time or the remaining clock out window when unscheduled or past the scheduled end. Ending the session closes the camera and hides your activity, while your shift stays open. When a shift is assigned (1 minute to 14 hours, including overnight schedules), self clock out opens once the scheduled end time captured at clock in is reached; for an early departure, ask your manager to record it with **Help Clock Out**. Each employee can record at most one clock in and one clock out per shift attendance day, and a Super Admin can void an incorrect entry with a reason from **History** if needed.

Opening the website directly shows scan instruction. Direct access to `/login` and `/attendance` returns 403 even with an active employee session. The signed redirect from the ESP32 must open within 30 to 60 seconds, after which the verified browser scan stays open for **5 minutes by default** (adjustable from 1 to 30 minutes per branch by the Super Admin) so first passkey setup, login, and attendance can finish comfortably. If it expires or you refresh the page, reopen the local counter address or scan the sticker again.

```mermaid
flowchart LR
  LAN[Workplace WiFi] --> ESP[ESP32 at a fixed LAN address]
  ESP -->|HTTP 302 with signed link| Phone[Employee phone]
  Phone -->|HTTPS, passkey and optional selfie| App[Hadirkan server]
  App --> DB[(PostgreSQL)]
  App --> Files[Local folder or private S3]
  App --> Owner[Owner dashboard and report]
  App -. Optional .-> Alerts[Telegram bot]
```

> [!NOTE]
> The 5 to 7 second goal assumes an enrolled passkey, a responsive network, and (when selfie capture is on) camera permission. Measure it on your own phone and router. The LAN check discourages GPS spoofing, though a relayed unused link, remote network access, or a modified client can still defeat it. Turning selfie capture on helps with visual review, though a photo does not prove liveness.

## Features

- Counter only employee entry with automatic branch selection and a clock out countdown.
- One tap clock in and out, with an optional timestamped selfie controlled per branch by the Super Admin (off by default).
- A Super Admin can manage every branch and assign each admin one or more workspaces. Each branch has its own time zone, staff roster, and shift schedule.
- Branch dashboard, searchable attendance history, manual clock out with a reason, and monthly Excel and CSV report export.
- Photo storage in a local folder or a private S3 compatible bucket (Cloudflare R2, Backblaze B2, AWS S3, MinIO).
- Optional Telegram alert.
- Web browser or PlatformIO firmware flashing.

## Requirements

| Component | Requirement |
| --- | --- |
| Server | Linux host or VPS with Docker and Compose v2, a public HTTPS domain, and an accurate clock |
| Database | PostgreSQL 16 (bundled in `docker-compose.yml` for the default setup) |
| Counter | 30 pin ESP32 DevKit V1 with a USB cable, on workplace WiFi at a fixed LAN address |
| Tool | Python 3 (for the setup script) and Make (optional) |
| Staff | A phone with Android Chrome or iOS Safari (and a front camera if selfie capture is on) |

## Quick start (local trial)

Start with an empty local database and create your first workspace in the browser. Use HTTPS for real staff.

```sh
git clone https://github.com/zororaka00/hadirkan.git
cd hadirkan

# Create app/.env with fresh secret values. It never overwrites an existing file.
python app/scripts/init_env.py

# Linux only: create a selfie folder writable by the app user (UID 10001).
sudo install -d -m 750 -o 10001 -g 10001 storage/selfies

docker compose up -d --build
make migrate-up
```

`make setup` combines the last two commands. Without Make, start Compose and run `docker compose exec app python scripts/migrate.py up`. The app does not run schema migration on startup.

1. Open <http://localhost:8080>. A new installation redirects to `/setup`. If you set a different `APP_PORT` in the root `.env`, use that port in both the browser and `PUBLIC_ORIGIN` in `app/.env`.
2. Enter your main branch name, a unique branch code, your name, email, and password twice (at least 12 characters). Choose your time zone. The default is `Asia/Jakarta`. Enter the setup token if configured.
3. Select **Create Workspace** to enter the dashboard as Super Admin. Setup closes once an administrator exists. Both admin roles use `/admin/login`. Staff start at their branch counter.

For optional demo data or command line provisioning, see [CLI alternative](docs/DEPLOY_SELFHOST.md#cli-alternative).

> [!NOTE]
> Secure cookie mode is always on. For a desktop trial, use a browser that accepts a Secure cookie on `localhost`. A phone and counter need the HTTPS setup below.

## Production deployment

Follow the full [self hosting guide](docs/DEPLOY_SELFHOST.md). In short:

1. **Create secret key.** Run `python app/scripts/init_env.py` once. Back up `app/.env` separately from the database. Replacing `APP_ENCRYPTION_KEY` breaks access to any stored Telegram token.
2. **Replace the development database password.** Before the first start, put a random URL safe value in `POSTGRES_PASSWORD` in a private root `.env`. Use the same value in `DATABASE_URL` in `app/.env`.
3. **Protect the first visit.** Set `PUBLIC_ORIGIN=https://attendance.example.com` in `app/.env` using the exact browser origin, including any custom port. Set a long random `SETUP_TOKEN` before exposing the site or keep access private until setup is complete. Without the token anyone who can reach an unclaimed site can become its first administrator.
4. **Choose photo storage.** Use a local folder, or a private S3 bucket with a dedicated key scoped to that bucket. See [storage option](docs/DEPLOY_SELFHOST.md#private-local-folder).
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
       reverse_proxy 127.0.0.1:8080 {
           header_up X-Real-IP {remote_host}
       }
   }
   ```

   Do not log query string data, which carries temporary code, or request body data, which carries photo upload.
7. **Open the HTTPS site.** Complete `/setup` with the owner detail. Confirm you can sign out and return through `/admin/login`.
8. **Verify employee login** from a phone by opening the configured ESP32 private address on workplace WiFi before printing any QR sticker.

To upgrade, pull the latest code, run `docker compose up -d --build`, then `make migrate-up`. Back up the database and `app/.env` first.

## First setup in the dashboard

1. Open **Setting** to choose the time zone and shift schedule. As Super Admin, configure **Attendance Policy** to choose whether staff must take a selfie (off by default) and how many minutes a verified QR scan stays open (default 5 minutes, 1 to 30 minutes). To use Telegram, create a bot with [BotFather](https://t.me/BotFather), save the bot token and chat ID, and send a test alert.
2. Open **Employee** to add staff, assign a shift, and give each person a private 6 digit setup PIN. Verify their identity before giving it out. Anyone with the PIN, phone number, and a valid scan could register the first passkey.
3. Choose the branch. In **Device**, add a counter and select **Copy Setup** in **Connect Counter**. The copied value holds the one time secret, so keep it private. Flash the board with [PlatformIO](firmware/README.md) or the [browser installer](docs/DEPLOY_SELFHOST.md#browser-installer), then enter the WiFi detail and use **Paste setup**. When the correct LAN IP appears, use **Print QR**.
4. Open **History** to review up to 366 days of attendance in branch time. Filter by employee, counter, or status. Select a photo to inspect it. An open shift shows **In Progress**, and a missing clock out becomes **Incomplete** once its self clock out window closes (up to 9 hours after a scheduled shift ends, or 16 hours from clock in).
5. For an early departure, use **Overview → Help Clock Out**. Verify the existing check in, selfie, and actual leaving time, then select **Help Clock Out** on that row. Use server time for an employee leaving now or enter the actual branch local date and time, and record the reason. For an older **Incomplete** entry use **History → Add Clock Out**. Both admin roles can add a missing clock out in an assigned branch. The entry records the admin name and has no selfie. The end time must come after the start, within 16 hours, before the next shift, and no later than now. If an employee recorded a shift by mistake, a Super Admin can select **History → Void Shift** and record a reason to remove the entry and reopen that shift day.
6. In **Report**, choose a month and check the incomplete count before exporting Excel or CSV. Only a completed pair contributes to worked hours total. Overnight work belongs to the month of the clock in.

### Employee passkey and recovery

Use a stable HTTPS domain, Chrome on Android or Safari on iPhone, and an active screen lock. Each branch account has one active passkey. The phone can use a fingerprint, Face ID, or its unlock code. Hadirkan stores only the public key and credential metadata. Attendance selfie capture is off by default so staff can clock in without a camera; a Super Admin can enable **Require selfie for attendance** and adjust **QR Scan Expiry (min)** per branch in **Setting → Attendance Policy** whenever needed.

- **Unsupported phone**. In **Employee → Edit / Access**, select **Allow PIN sign in** for that person only. You can search or filter the **Employee** table by **Access** (`Passkey`, `Passkey or PIN`, `PIN only`, `Setup pending`). A PIN only account can reuse its session for another scan in the same branch for up to 30 minutes. Clear the checkbox to trigger enrollment on the next login or require the existing passkey again.
- **Lost phone or inaccessible passkey**. Verify the employee, select **Reset passkey**, enter a fresh PIN, and save. Leave PIN login unchecked for new enrollment. Changing the PIN alone keeps the current passkey intact. Changing PIN access or resetting a passkey signs the employee out. The Super Admin can review passkey registration, reset, and PIN access in **Audit Log**.

## Multi branch setup

One workspace represents one branch. Your original workspace is the main branch. After an [upgrade](docs/DEPLOY_SELFHOST.md#upgrade-for-multi-branch), sign in with the same admin account. Existing employee code and attendance history stay in place.

1. As Super Admin, open **Branch** and choose **Add Branch**.
2. Enter the name, a unique branch code, and the local time zone. Choose **Create Branch**. The new workspace opens right away.
3. Set up the shift schedule, staff, counter, and optional Telegram alert for that branch. A new branch starts empty. Staff see the branch automatically when they scan its counter.
4. Use **Switch Branch** to change branch on the current page, or open **Branch** to search, filter, and edit. On a phone, open the menu in the upper left corner.

Each tab can show a different branch. Check the name above the page title before saving. Excel and CSV download filenames include the branch code and cover only the selected branch.

The Super Admin can select **Archive** in **Branch** to pause a location. Keep at least one branch open. Archiving blocks attendance, device update, and normal access there, signs out staff and assigned admin, and keeps every record and assignment intact. The configured photo retention policy still applies. Use **Restore** to reopen the branch, and review access before restoring it.

## Assign admin access

The workspace owner is the Super Admin for every branch under their account. Adding another admin is optional. Separate owners created on the same server keep separate account and branch data.

1. Sign in as Super Admin. Open **Admin** → **Add Admin**.
2. Enter the person name, a unique email, and a password of 12 to 256 characters. Confirm the password.
3. Under **Branch Access**, tick one or more branch workspaces, then choose **Save Admin**. **Select all** covers the current list. When filtering, **Select result** affects only matching branch items. Grant access to a new branch separately.
4. The new admin can sign in at `/admin/login` and manage staff, shift, device, report, selfie, branch setting, and Telegram in each assigned workspace. Only the Super Admin can add a branch, manage admin access, or change branch attendance policy (selfie requirement and QR scan expiry).

Use **Edit** to change branch access, update an email, or reset a password. Leave both password inputs blank to keep the current password. Clear **Active account** and save to block login while keeping branch assignment. Saving an edit signs that admin out of every session. Use **My Account** to edit your own name, email, or password, confirmed with your current password. Other active sessions end when you save. See [account recovery](docs/DEPLOY_SELFHOST.md#account-recovery) if you cannot sign in.

The **Audit Log** is available to the Super Admin for the selected branch. It shows who performed an action such as a PIN reset, key rotation, manual clock out, or voided shift along with readable detail and the record ID. In **Setting**, **Remove Token** clears the saved Telegram credential and disables alert delivery.

**Example.** An admin assigned Jakarta and Bandung can switch between those two branches. A second admin assigned Surabaya sees only Surabaya. Both can share a branch when needed.

## Configuration

Configuration lives in `app/.env`. Copy [`app/.env.example`](app/.env.example) or generate the file with `init_env.py`.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. The Compose host is `postgres`. |
| `JWT_SECRET`, `APP_ENCRYPTION_KEY` | Generated by `init_env.py`. Keep both private and stable. |
| `PUBLIC_ORIGIN` | Exact public HTTPS origin of the app. |
| `SETUP_TOKEN` | Optional shared secret for the first web setup. Leave empty only on a private installation. |
| `STORAGE_DRIVER` | `local` or `s3`. |
| `LOCAL_STORAGE_DIR` | Selfie folder for local storage. Docker mounts the host folder at `/data/selfies`. |
| `S3_*` | Endpoint, bucket, key prefix, credential, and serve mode for S3 storage. |
| `ADMIN_SESSION_DAYS` | Admin session lifetime in days. An employee session always lasts up to 30 minutes. |
| `TRUSTED_PROXIES` | Space separated proxy address or CIDR list. Empty by default. [Configure the proxy](docs/DEPLOY_SELFHOST.md#proxy-and-readiness) to overwrite X-Real-IP. |
| `SELFIE_RETENTION_DAYS` | Default is 0 (off). [Preview the impact](docs/DEPLOY_SELFHOST.md#photo-retention) before enabling automatic deletion. |

Variable list read by Compose from a root `.env`: `POSTGRES_PASSWORD`, `APP_PORT` (default `8080`), and `SELFIE_HOST_DIR` (default `./storage/selfies`).

## Security and privacy

- Never commit `.env` files, device key, bot token, or storage credential. `.gitignore` already excludes `.env` and `storage/`.
- Never expose the counter HTTP service to the public internet. Allow only your staff network to reach it on TCP port 80.
- Use HTTPS with a trusted certificate chain, a dedicated staff WiFi, and a bucket with public access disabled.
- A selfie is personal data. Tell staff what you collect, set a retention period, and follow local privacy law.
- Set the database password before the first start. Changing the variable later does not rotate the password of an existing database.
- Report a vulnerability privately to the maintainer. Do not open a public issue with exploit detail.

## FAQ

**Do I need to change my router?** Staff phone traffic must reach the board on TCP port 80. Guest WiFi often blocks device to device traffic. A dedicated staff network with a narrow allow rule is better than broad guest access.

**Can I use DHCP?** Yes. Reserve the address, or set a static IP outside the DHCP pool. Reprint the QR sticker if the address changes.

**What happens during an outage?** The board remembers its setup and retries WiFi, and it waits for time sync after a reboot. The server must be reachable for attendance submission to succeed. There is no offline queue.

**Can someone clock in for a friend?** A passkey verifies access to a credential. It can [sync between devices](https://support.apple.com/en-us/102195) and the [screen lock can use a PIN](https://developers.google.com/identity/passkeys). The server cannot independently prove who held the phone. Attendance selfie capture is off by default; if your workplace wants visual review, the Super Admin can turn on **Require selfie for attendance** in **Setting** and keep PIN access limited.

**Where is photo storage kept?** In a folder you choose or in private S3 compatible storage. Grant the app user write access to the folder and restrict bucket permission. When you change storage driver, keep the old storage configuration available. Telegram is only an optional alert channel.

More help: [troubleshooting](docs/TROUBLESHOOTING.md).

## Development

Documentation: [architecture and API](docs/ARCHITECTURE.md), [deployment](docs/DEPLOY_SELFHOST.md), [counter setup](firmware/README.md), and [troubleshooting](docs/TROUBLESHOOTING.md).

Requires Python 3.12 to 3.13, [uv](https://docs.astral.sh/uv/), and Node.js.

```sh
cd app
uv sync --locked
npm ci --ignore-scripts
npm run build
uv run ruff check .
uv run pytest
node --test tests/camera.test.mjs tests/auth.test.mjs tests/ui.test.mjs
```

Or run `make test` from the project root. Set `TEST_DATABASE_URL` to a **disposable** PostgreSQL 16 database to include the migration and application test suite. Run the command below from `app/` with that variable set for an additional browser test. It uses a temporary schema and a local server.

```sh
npx playwright install chromium --only-shell
npm run smoke
```

```text
app/        Python web app, SQL migration, script, and test suite
firmware/   ESP32 firmware (PlatformIO)
docs/       Architecture, deployment, troubleshooting, and browser flasher
```

## Contributing

Contribution is welcome. Code, test, issue, and documentation use English. Open a focused pull request with:

- test coverage for the change;
- paired up and down migration for any schema change;
- a screenshot for UI work;
- no real photo, credential, or staff data in any example.

Open an issue first for a large change.

## Support

If Hadirkan helps your workplace, you can support ongoing development via [GitHub Sponsors](https://github.com/sponsors/zororaka00) or cryptocurrency:

| Network | Address |
| --- | --- |
| Bitcoin (Taproot) | `bc1p7vs9nxssq2qgxvxd3s26vk3933542s4ckhncq3ghm58ukca72udsat589n` |
| Bitcoin (Native SegWit) | `bc1q2n44r9ztzu6zydwsql5apxfagjhhlnpxlfzxaj` |
| Solana | `27kmcxD67SHP1E3AhTN3W9wbMTDDUqxoPjVibto3XTSp` |
| TRON | `TFGTSbetGvvUCZ3sJ15a2dJXF3bEAapeZU` |
| Ethereum | `0x3a1bc123c1896d2ac6b88389107899065c051a10` |

## License

Original Hadirkan source code is released under the [MIT License](LICENSE). Each dependency keeps its own license. See the [third party notice](THIRD_PARTY.md).
