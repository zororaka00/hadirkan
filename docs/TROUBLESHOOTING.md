# Troubleshooting

| Symptom | What to check |
| --- | --- |
| Fast blue blink | Join `SETUP-HADIRKAN` and visit the setup address. If the phone prefers cellular, stay on the network without internet for setup. |
| Solid LED followed by double blink | Check 2.4 GHz WiFi, power, credential, DNS, and outbound UDP 123. Check that a fixed address is unused and belongs to the gateway subnet. |
| QR opens nothing | From staff WiFi open the local `/health` page on the counter. Check AP isolation, client isolation, and VLAN rule. Allow phone traffic to reach the counter on port 80. Do not forward this port from the internet. |
| An old sticker stopped working | Compare the printed IP with the dashboard. Reserve the address in DHCP or choose a static address outside its pool. Verify gateway, subnet mask, and DNS before reprinting. |
| Device stays offline | Check the device code, key, clock, and HTTPS certificate chain. Wait a minute. A custom CA requires rebuilding the firmware. A slow pulse confirms local readiness, not server delivery. |
| Employee session ended | An employee session ends 30 minutes after sign in, while the shift stays open. Scan the counter QR on workplace WiFi, confirm with your passkey or approved PIN, and check Recent Activity before recording an entry. |
| Passkey missing, setup failed, or canceled | Use the regular Chrome or Safari browser on the phone (not an embedded QR scanner browser), a stable HTTPS domain (not an IP address), an active screen lock, and iCloud Keychain (iPhone) or Google Password Manager (Android). If you picked the wrong branch passkey while the scan is still active, tap **Sign in with a passkey** again to retry without rescanning. If a scan expired during first setup before Hadirkan saved the passkey, scan again and open **First sign in or PIN access** to replace it. |
| Phone replaced or passkey unavailable | Ask a branch administrator to verify your identity and [reset the passkey or allow PIN login](../README.md#employee-passkey-and-recovery). Changing the PIN alone leaves the old passkey active. |
| Browser asks to scan again | Scan the sticker again on staff WiFi. Only the local ESP32 address is reusable. An initial ESP32 redirect expires after 30 to 60 seconds, and a verified browser scan stays open for the configured branch scan expiry (default 5 minutes, adjustable by Super Admin under **Setting → Attendance Policy**). Do not refresh the web page. An already used window cannot record another event. After many attempts wait for the next minute. |
| Camera does not open or row shows No selfie | Attendance selfie capture is off by default. Sign in as Super Admin and turn on **Setting → Attendance Policy → Require selfie for attendance** for that branch if you want photo capture. Any row recorded while off stays marked **No selfie**. |
| Camera missing | Use the normal phone browser over trusted HTTPS when a selfie is required. Grant camera permission, close any competing camera app, and retry. Avoid an embedded QR reader browser. See [camera requirement](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia). |
| Health check returns 503 | Verify PostgreSQL access and check that all migrations through `0012_audit_details` are applied. Copy the request ID for server log lookup. |
| Sign in or heartbeat returns 429 | Wait one minute. Check [proxy configuration](DEPLOY_SELFHOST.md#proxy-and-readiness) if unrelated traffic shares the limit. |
| A write returns Unexpected request origin | Match `PUBLIC_ORIGIN` to the exact scheme, host, and port. Ensure the proxy preserves `Origin` on every write, including logout. |
| Clock out blocked before shift end | Assigned shifts lock self clock out until the scheduled end time captured at clock in. Wait until the countdown finishes, or ask a manager to record an early departure through **Overview → Help Clock Out**. |
| Screen shows Done Today or Missed Clock Out | Each employee can record one shift per attendance day. For a missed clock out, ask a manager to use **History → Add Clock Out**. For an accidental or duplicate entry, a Super Admin can use **History → Void Shift** with a reason to remove the entry and reopen that shift day. |
| Missing clock out | Use **Overview → Help Clock Out** for an open shift. Once its self clock out window closes (up to 9 hours after a scheduled shift ends, or 16 hours from clock in), select the original check in date and **Incomplete** in **History**. Verify the record and actual leaving time, then record a reason. |
| Cannot delete a shift or device | A shift still assigned to staff returns 409; reassign those employees to another shift first. A device with attendance history returns 409; deactivate it instead of deleting it. |
| Cannot find a branch or photo | Check archived branch data in **Branch** as Super Admin. Check [retention](DEPLOY_SELFHOST.md#photo-retention). A manual clock out or entry recorded while selfie capture is off has no photo. |
| Admin forgot password | Follow [account recovery](DEPLOY_SELFHOST.md#account-recovery) on the server. |
| Site asks for migration | Run `make migrate-up` before setup. Check the database connection and applied migration list if the message stays. |
| Setup is closed | An administrator already exists. Use `/admin/login` instead. Staff scan the counter sticker. |
| No Branch menu | Rebuild the app and apply [the branch migration](DEPLOY_SELFHOST.md#upgrade-for-multi-branch). **Switch Branch** appears once you have at least two branch workspaces. |
| Branch code already in use | Pick a code unique to this installation. Adding a branch cannot claim another workspace. |
| Branch not found | Open `/admin/branches` to check current access. A saved link may point to a branch that is no longer assigned. |
| Missing Admin menu or Add Branch button | Both require Super Admin. For an upgraded owner, check that `0005_admin_roles` is applied and the updated app is running. |
| Admin cannot see a new branch | Open **Admin** → **Edit** as Super Admin, select the branch, and save. A new branch requires explicit access even after an earlier **Select all**. |
| Signed out after an account update | Editing an admin invalidates every previous session. Sign in again at `/admin/login` with the current email and password. Check **Active account** if login is still blocked. |
| Missing staff or attendance | Check the branch above the page title, the report month, and the local time zone. A new branch starts empty. |
| Setup asks for a token | Use the value configured in `app/.env`. Keep it private and out of any URL. |
| Browser rejected the session cookie | Use HTTPS or a local browser at `http://localhost` with the configured port. Allow first party cookie storage. A plain HTTP LAN address cannot carry this Secure session. |
| Employee page returns 403 | A direct visit, stale scan, copied redirect URL, or page refresh is blocked. Use the ESP32 again. If a new scan fails, check device activation, time sync, firmware, and first party cookie setting. Legacy firmware can still show Online. |
| Login request returns 403 | Match `PUBLIC_ORIGIN` to the external scheme, host, and port. Recreate the app container after editing configuration. |
| Photo storage fails | Check disk space, UID 10001 write permission, bucket policy, region, and endpoint. Keep the old storage backend for historical photo access. |
| Telegram test fails | Save setting first, start the bot or add it to the target chat, then check chat ID and posting right. Enter the token again if the encryption key changed. |
| Hour total looks low | Check time zone, missing checkout, month boundary, and the 16 hour pairing limit. |
| Login screen has no styling | Run `npm ci` and `npm run build` inside `app`, or rebuild the image. |

Before sharing diagnostic data remove every token, cookie, organization ID, phone number, and photo. Never paste a complete environment file into a ticket.
