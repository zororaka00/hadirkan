# Architecture and API

One Robyn process serves Jinja2 pages and JSON endpoints. HTMX refreshes dashboard activity. Separate Jinja templates serve employee and admin sign-in. Plain JavaScript verifies the session and runs the camera. Tailwind CSS is compiled at build time. Application pages only load local assets.

## Trust boundaries

- The printed sticker contains only `http://<private IPv4>/`. The board supplies a non-cacheable redirect. A token is kept in page memory and removed from browser history. The login page allows only known internal destinations. Avoid logging query strings on reverse proxies.
- Both implementations use the UTF-8 bytes of the 32-character hexadecimal string as the key, without hex decoding. The payload is the unsigned eight-byte big-endian Unix counter divided into 30-second steps. The low nibble of the last HMAC-SHA256 byte selects a four-byte slice. Clear its high bit, reduce modulo one million and pad to six digits. Five shared vectors run in Python and at firmware boot.
- The server accepts the current or preceding window. A token matching multiple devices is refused. A unique constraint on employee, device and matched window stops repeat submissions while allowing coworkers to scan the same board. A database counter limits each employee to 12 submission attempts per UTC minute.
- A user row lock serializes concurrent attendance. A latest check-in within 16 hours becomes a checkout, including across midnight. A stale open entry remains incomplete. The monthly report counts distinct local check-in dates, credits complete pairs to their start month and ignores unpaired time. Once grace is exceeded, late minutes are measured from scheduled start.
- The browser draws a watermark and submits base64 without a data URL prefix. The server decodes JPEG or WebP up to 153,600 bytes and four megapixels. A user-controlled client can fabricate images. No biometric matching is performed.
- The transaction inserts the attendance and waits for private storage before commit. Storage failures roll back the row. A best-effort cleanup handles commit failure. Back up and reconcile files and metadata together. Each row selects its original storage backend. Telegram delivery runs after commit and is best effort, without a durable queue.
- Passwords and PINs use Argon2. Five failed logins lock an account for 15 minutes. The [session cookie](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) is Secure, HttpOnly, host-only and SameSite=Lax. Employee sessions refresh for 90 days on success, admin sessions last seven days. Logout, PIN reset and deactivation invalidate prior sessions. Changes from browser origins other than PUBLIC_ORIGIN are rejected.
- The application derives the organization from the signed-in user. Composite foreign keys reject cross-tenant assignment. The database stores device keys for verification, so limit administrator and backup access. Telegram bot credentials use Fernet and never return to the browser.

## Setup and sign-in

After migrations, pages redirect to `/setup` if there is no administrator. The server checks the optional setup token, validates workspace details and creates the owner in a single transaction. The [PostgreSQL transaction advisory lock](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS) serializes this check with other setup requests, CLI provisioning and migrations. Disabled administrators still count. The web wizard closes as soon as the first administrator exists.

Employees use `/login`. A redirect from `/attendance?t=012345` preserves the six-digit code through sign-in. Administrators use `/admin/login` and can return only to a known admin page. Both pages check the current session on the server before navigating. The [Secure, HttpOnly cookie](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie) always uses the `__Host-` prefix and path `/`. The script never reads the cookie.

## HTTP contract

Send JSON with Content-Type application/json. All timestamps are server-derived. Preserve cookies between requests. Errors contain an English `error` string.

| Route | Method | Input or result |
| --- | --- | --- |
| /api/setup | POST | name, slug, timezone, email, password, confirm_password and setup_token when configured. Returns 201 and a session, or 404 once closed |
| /api/auth/session | GET | Current role, or 401 if the session is missing or expired |
| /api/auth/admin/login | POST | email, password |
| /api/auth/employee/login | POST | slug, phone, pin as a six-digit string |
| /api/auth/logout | POST | Invalidate sessions |
| /api/attendance/submit | POST | token, selfie_base64. Returns 201 and the confirmed action |
| /api/attendance/me | GET | Current month in workspace time |
| /api/admin/employees | GET, POST, PATCH, DELETE | name, phone, pin, shift_id, is_active |
| /api/admin/shifts | GET, POST, PATCH, DELETE | name, start_time, end_time, late_tolerance_min |
| /api/admin/devices | GET, POST, PATCH, DELETE | name, optional device_code at creation, local_ip, is_active |
| /api/admin/devices/:id/rotate-secret | POST | Returns new key once and resets heartbeat history |
| /api/admin/devices/:id/qr.svg | GET | Printable local counter QR |
| /api/admin/selfies/:attendance_id | GET | Admin-only image or temporary redirect |
| /api/admin/reports/monthly | GET | month=YYYY-MM and format=json, xlsx or csv |
| /api/admin/settings | PATCH | name, slug, timezone, telegram_bot_token, telegram_chat_id, telegram_notify_enabled, telegram_send_selfie |
| /api/admin/settings/telegram/test | POST | Test the saved chat configuration |
| /api/devices/heartbeat | POST | Signed device_code and local_ip |

PATCH and DELETE accept the record id in the body, as a query parameter or as the final path segment. Employees with attendance history should be deactivated. A blank Telegram token in a direct settings request clears it. An omitted token stays unchanged.

For heartbeat authentication send decimal Unix seconds as `X-Timestamp`. Send lowercase hex HMAC-SHA256 as `X-Signature` over `device_code\nlocal_ip\ntimestamp`, using two newline bytes and no trailing newline. Timestamps must be strictly increasing and within 90 seconds of server time. The dashboard marks devices offline after three minutes without a heartbeat.
