# Troubleshooting

| Symptom | What to check |
| --- | --- |
| Fast blue blink | Join SETUP-HADIRKAN and visit the setup address. If the phone prefers cellular, stay on the network without internet for setup. |
| Solid LED followed by double blinks | Check 2.4 GHz Wi-Fi, power, credentials, DNS and outbound UDP 123. Check that a fixed address is unused and belongs to the gateway subnet. |
| QR opens nothing | From the staff Wi-Fi open the counter's local /health page. Check AP isolation, client isolation and VLAN rules. Allow phones to reach the counter on port 80. Do not forward this port from the internet. |
| An old sticker stopped working | Compare the printed IP with the dashboard. Reserve the address in DHCP or choose a static address outside its pool. Verify gateway, subnet mask and DNS before reprinting. |
| Device stays offline | Check the device code, key, clock and HTTPS certificate chain. Wait a minute. A custom CA requires rebuilding the firmware. A slow pulse confirms local readiness, not server delivery. |
| Employee session ended | The session ends 30 minutes after sign-in, even if you have just scanned again or recorded attendance. Your shift stays open. Connect to the workplace Wi-Fi, scan the counter QR again, enter your phone number and PIN, then check Recent Activity before recording an entry. |
| Browser asks to scan again | Scan the sticker again on the staff Wi-Fi. Only the local ESP32 address is reusable. Signed links expire after about 30 to 60 seconds. Do not refresh the web page. An already used window cannot record another event. After many attempts wait for the next minute. |
| Camera missing | Use the phone's normal browser over trusted HTTPS. Grant camera permission, close competing camera apps and retry. Avoid embedded QR reader browsers. See [camera requirements](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia). |
| Health check returns 503 | Verify PostgreSQL access and check that `0007_counter_scans` is applied. Copy the request ID for server log lookup. |
| Sign in or heartbeat returns 429 | Wait one minute. Check [proxy settings](DEPLOY_SELFHOST.md#proxy-and-readiness) if unrelated clients share the limit. |
| A write returns Unexpected request origin | Match PUBLIC_ORIGIN to the exact scheme, host and port. Ensure the proxy preserves Origin on writes, including logout. |
| Missing clock out | Use **Overview → Help Clock Out** for open shifts. After 16 hours select the original check-in date and **Incomplete** in **History**. Verify the record and actual leaving time, then record a reason. |
| Cannot find a branch or photo | Check archived branches in **Branch** as Super Admin. Check [retention](DEPLOY_SELFHOST.md#photo-retention). Manual clock outs have no photo. |
| Admin forgot password | Follow [account recovery](DEPLOY_SELFHOST.md#account-recovery) on the server. |
| Site asks for migrations | Run `make migrate-up` before setup. Check the database connection and applied versions if the message persists. |
| Setup is closed | An administrator already exists. Use `/admin/login` instead. Employees scan the counter sticker. |
| No Branch menu | Rebuild the app and apply [the branch migration](DEPLOY_SELFHOST.md#upgrade-for-multiple-branches). **Switch Branch** appears once you have at least two branches. |
| Branch code already in use | Pick a code unique to this installation. Adding a branch cannot claim another workspace. |
| Branch not found | Open `/admin/branches` to check current access. A saved link may point to a branch that is no longer assigned. |
| Missing Admin menu or Add Branch button | Both require Super Admin. For an upgraded owner, check that `0005_admin_roles` is applied and the updated app is running. |
| Admin cannot see a new branch | Open **Admin** → **Edit** as Super Admin, select the branch and save. New branches require explicit access even after an earlier **Select all**. |
| Signed out after an account update | Editing an admin invalidates previous sessions. Sign in again at `/admin/login` with the current email and password. Check **Active account** if login is still blocked. |
| Missing staff or attendance | Check the branch above the page title, the report month and the local time zone. A new branch starts empty. |
| Setup asks for a token | Use the value configured in `app/.env`. Keep it private and out of URLs. |
| Browser rejected the session cookie | Use HTTPS or a local browser at `http://localhost` with the configured port. Allow first-party cookies. A plain HTTP LAN address cannot carry this Secure session. |
| Employee page returns 403 | Direct visits, stale scans, copied post-redirect URLs and refreshes are blocked. Use the ESP32 again. If a new scan fails, check device activation, time sync, firmware and first-party cookies. Legacy firmware can still show Online. |
| Sign-in request returns 403 | Match PUBLIC_ORIGIN to the external scheme, host and port. Recreate the app container after editing configuration. |
| Photo storage fails | Check disk space, UID 10001 write permission, bucket policy, region and endpoint. Retain the old storage backend for historical photos. |
| Telegram test fails | Save settings first, start the bot or add it to the target chat, then check chat ID and posting rights. Re-enter the token if the encryption key changed. |
| Hours look low | Check time zone, missing checkouts, month boundary and the 16-hour pairing limit. |
| Login screen has no styling | Run npm ci and npm run build inside app, or rebuild the image. |

Before sharing diagnostics remove tokens, cookies, organization identifiers, phone numbers and photos. Never paste a complete environment file into a ticket.
