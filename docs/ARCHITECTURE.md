# Architecture and API

One Robyn process serves Jinja2 pages and JSON endpoints. The admin script refreshes dashboard activity every 30 seconds while the tab is visible. It checks for an expired session before replacing the activity fragment. A new login always uses the full page. Separate Jinja templates serve employee and admin sign-in. Plain JavaScript verifies the session and runs the camera. Tailwind CSS is compiled at build time. The application loads local scripts and CSS with content hashes in their URLs. Only admin pages load admin.js. The camera script is limited to the attendance page.

## Trust boundaries

- The printed sticker contains only `http://<private IPv4>/`. The board supplies a non-cacheable redirect. Each redirect to `/scan` carries device code `d`, decimal 30-second window `w`, a fresh random 16-byte lowercase hex nonce `n` and a lowercase hex signature `s`. The signature is HMAC-SHA256 over `scan-v1\nd\nw\nn\ntoken` with those values substituted, LF separators and no trailing newline. The token is the six-digit value for that window. The server checks the active device and branch and accepts each nonce once. The browser receives a short-lived HttpOnly Secure cookie, with only its hash retained in `counter_scans`. The login and attendance pages remove the scan reference from browser history. Avoid logging query strings on reverse proxies.
- Both implementations use the UTF-8 bytes of the 32-character hexadecimal string as the key, without hex decoding. The payload is the unsigned eight-byte big-endian Unix counter divided into 30-second steps. The low nibble of the last HMAC-SHA256 byte selects a four-byte slice. Clear its high bit, reduce modulo one million and pad to six digits. Python and the board share five token vectors plus scan and heartbeat vectors.
- The server accepts the current or preceding window. A token matching multiple devices is refused. A unique constraint on employee, device and matched window stops repeat submissions while allowing coworkers to scan the same board. A database counter limits each employee to 12 submission attempts per UTC minute.
- A user row lock serializes concurrent attendance and manual corrections. The server records the open check-in ID when it opens the camera page. A change before submission invalidates that action. A latest check-in within 16 hours becomes a checkout, including across midnight. A stale open entry remains incomplete. The monthly report counts distinct local check-in dates, credits complete pairs to their start month and ignores unpaired time. Once grace is exceeded, late minutes are measured from scheduled start.
- The browser draws a watermark and submits base64 without a data URL prefix. The server decodes JPEG or WebP up to 153,600 bytes and four megapixels. A user-controlled client can fabricate images. No biometric matching is performed.
- After validating the code, the app uploads the selfie without holding a database connection. A short transaction rechecks branch, session, device, sequence and replay protection before inserting attendance. Failed writes trigger best effort cleanup of unreferenced objects. Back up and reconcile files and metadata together. Each row selects its original storage backend. Telegram delivery runs after commit and is best effort, without a durable queue.
- Passwords and PINs use Argon2. Hashing and verification run outside the connection pool. The app checks credentials and session version again under a row lock before it records the login result. Five failed logins lock an account for 15 minutes. The [session cookie](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) is Secure, HttpOnly, host-only and SameSite=Lax. Employee sessions expire 30 minutes after successful sign-in. Scans, status checks and attendance entries never renew the session. The server rejects older employee cookies issued for longer periods and checks expiration again after the selfie upload. A scan linked to a signed-in employee expires at the earlier of the scan deadline and the session deadline. Admin sessions default to seven days. Logout, PIN reset and deactivation invalidate prior sessions. Changes from browser origins other than PUBLIC_ORIGIN are rejected.
- The application derives the organization from the signed-in user. Composite foreign keys reject cross-tenant assignment. The database stores device keys for verification, so limit administrator and backup access. Telegram bot credentials use Fernet and never return to the browser.

## Setup and sign-in

After migrations, pages redirect to `/setup` if there is no administrator. The server checks the optional setup token, validates workspace details and creates the owner in a single transaction. The [PostgreSQL transaction advisory lock](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS) serializes this check with other setup requests, CLI provisioning and migrations. Disabled administrators still count. The web wizard closes as soon as the first administrator exists.

The root page provides scan instructions. A successful scan redirects to `/login?scan=<nonce>` or, with a current same-branch employee session, `/attendance?scan=<nonce>`. Both pages require the matching scan cookie. Each scan allows one successful sign-in and one camera page load. The verified device determines the branch. Employee sessions alone cannot reopen the form or camera. Opening a new scan in the same browser replaces its earlier scan cookie. Administrators use `/admin/login` and can return only to a known admin page. Both pages check the current session on the server before navigating. The [Secure, HttpOnly cookie](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie) always uses the `__Host-` prefix and path `/`. The script never reads the cookie.

## Branch access

Each row in `organizations` is one branch workspace. Setup and CLI provisioning create independent owners. Migration 0005 maps each previous owner to `SUPER_ADMIN`, retaining the main workspace and additional grants. Only a Super Admin can create branches. Branch creation inserts the workspace and its grant in one SQL statement. A duplicate slug returns 409 without creating a grant.

The `admin_workspace_access` view returns the same access set for the branch picker, default branch and explicit requests. A Super Admin has their home branch and additional `admin_branches` records. An `ADMIN` is linked to one owner through `users.managed_by`. Their effective access is the intersection of the owner's branches and their explicit grants. Even the default workspace requires a grant. Admins do not inherit branches created later.

Account management at `/admin/admins` and its API require `SUPER_ADMIN`. The directory includes a read only owner row and the owner's assigned admins. Editing locks the target admin row, checks ownership, replaces the submitted branch set and advances the session version in the same transaction. The default branch stays selected if still assigned, otherwise the first supplied branch becomes the default. Access changes take effect on the next request. Previously issued S3 links remain valid until their configured expiry. The API never returns password hashes or accepts a role change.

The optional `branch` query parameter selects a workspace UUID for admin pages and admin API calls. Omitting it selects the home branch, falling back to the first available branch when the home branch is archived. Archived grants are retained but filtered out of active access. Each request checks the current role and grant before applying that workspace's ID, name, slug and time zone. An unknown or inaccessible branch returns 404. The selected branch travels with navigation, form requests, dashboard refreshes, QR images, selfies and report exports. Tabs share the signed login cookie and can use different branches.

Employee authentication uses the branch ID of the verified counter. The login form displays the current branch name and code read-only. A phone number can belong to separate employee accounts in different branches. Each branch has its own shifts, attendance, device secrets and Telegram configuration. Device codes and branch codes must each be unique across the installation.

## HTTP contract

Send JSON with Content-Type application/json. Preserve cookies between requests. Errors from the API contain an English `error` string. Page errors are HTML. Each response from an application handler has an X-Request-ID header. Use this value to correlate an unexpected failure with its server log.

Send Origin matching PUBLIC_ORIGIN on every write, even when the body is empty. Without Origin the browser must indicate Sec-Fetch-Site same-origin. The signed device heartbeat is exempt. [IP limits](DEPLOY_SELFHOST.md#proxy-and-readiness) return 429 when exceeded.

The server timestamps scans. Manual corrections use server time or the entered local time and record the responsible admin and the reason. Search results and report totals pair events before applying display filters. Open shifts remain in progress for 16 hours. Only unpaired check-ins older than this count as incomplete. While the employee is signed in, a separate session timer shows the time left before a new scan and login are required. On expiry the browser stops the camera and removes the attendance screen. This leaves the shift unchanged. The shift countdown uses the earlier of the scheduled end and the deadline, then the remaining time to the deadline. A missing schedule falls back to the deadline. Inactive employees appear only in months with a record.

| Route | Method | Input or result |
| --- | --- | --- |
| /health | GET | Returns 200 with status ok when the app and database are ready, or 503 during pending migrations |
| /api/setup | POST | name, optional owner_name, slug, timezone, email, password, confirm_password and setup_token when configured. Returns 201 and a session, or 404 once closed |
| /api/auth/session | GET | Current role (`SUPER_ADMIN`, `ADMIN` or `EMPLOYEE`), or 401 if the session is missing or expired |
| /api/auth/admin/login | POST | email, password |
| /scan | GET | Signed d, w, n and s from the counter. Returns 302 and a scan cookie on success, 403 on invalid, expired or repeated links |
| /api/auth/employee/login | POST | scan reference, phone and six-digit pin string. Requires a valid scan cookie |
| /api/auth/logout | POST | Invalidate sessions |
| /api/attendance/submit | POST | scan reference, token and selfie_base64 with the opened scan cookie. Returns 201, confirmed action, server_now and shift times for a check-in |
| /api/attendance/me | GET | scan reference and opened scan cookie. Current month in workspace time |
| /api/attendance/shift | GET | check_in UUID from the employee's own recent receipt. Returns server_now, checkout and manual_entry for that shift only. Used to refresh the countdown and notice admin corrections |
| /api/admin/account | PATCH | name, email, current_password and optional password plus confirm_password. Replaces the session cookie |
| /api/admin/history | GET | Inclusive from and to dates in YYYY-MM-DD format, up to 366 days. Optional employee and device UUIDs, status (late, ontime, in_progress, incomplete, manual), page starting at 1 and size (10, 25, 50, 100). Defaults to month to date. Returns records, total, page, pages, size and filters |
| /api/admin/history/:id/checkout | POST | Check in UUID, checkout as `now` or YYYY-MM-DDTHH:mm in the branch time zone and reason (1 to 500 characters). Returns 201. Rejects ambiguous local times, future times, overlaps and corrections beyond 16 hours |
| /api/admin/branches/:id | PATCH | Super Admin only. Set archived to true or false. The last active branch cannot be archived |
| /api/admin/branches | GET | Accessible active branches with id, name, slug, timezone and is_home |
| /api/admin/branches | POST | Super Admin only. name, slug, timezone. Returns 201 with id, name, slug and timezone. Use the id as `?branch=<uuid>` |
| /api/admin/admins | GET | Super Admin only. Returns id, name, email, role, is_active and branch_ids for each account |
| /api/admin/admins | POST | Super Admin only. name, email, password, confirm_password, branch_ids (a nonempty array of distinct workspace UUIDs) and optional is_active. Returns 201 with id |
| /api/admin/admins/:id | PATCH | Super Admin only. Send the changed fields. Submit both password fields for resets. branch_ids replaces the full selection when provided. Set is_active to false to disable the account |
| /api/admin/employees | GET, POST, PATCH, DELETE | name, phone, pin, shift_id, is_active |
| /api/admin/shifts | GET, POST, PATCH, DELETE | name, start_time, end_time, late_tolerance_min |
| /api/admin/devices | GET, POST, PATCH, DELETE | name, optional device_code at creation, local_ip, is_active |
| /api/admin/devices/:id/rotate-secret | POST | Returns new key once and resets heartbeat history |
| /api/admin/devices/:id/qr.svg | GET | Printable local counter QR |
| /api/admin/selfies/:attendance_id | GET | Admin-only image or temporary redirect |
| /api/admin/reports/monthly | GET | month=YYYY-MM and format=json, xlsx or csv. Includes employee status and incomplete_shifts |
| /api/admin/settings | PATCH | name, slug, timezone, telegram_bot_token, telegram_chat_id, telegram_notify_enabled, telegram_send_selfie |
| /api/admin/settings/telegram/test | POST | Test the saved chat configuration |
| /api/devices/heartbeat | POST | Signed device_code and local_ip. A successful response confirms the current branch code in the X-Hadirkan-Branch header |

For employees, devices and shifts, PATCH and DELETE accept the record id in the body, as a query parameter or as the final path segment. Employees with attendance history should be deactivated. A blank Telegram token in a direct settings request clears it. An omitted token stays unchanged.

For heartbeat authentication send decimal Unix seconds as `X-Timestamp`. Send lowercase hex HMAC-SHA256 as `X-Signature` over `device_code\nlocal_ip\ntimestamp`, using two newline bytes and no trailing newline. Timestamps must be strictly increasing and within 90 seconds of server time. The dashboard marks devices offline after three minutes without a heartbeat.
