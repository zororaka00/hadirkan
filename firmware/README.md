# Counter firmware

Use a 30 pin DOIT ESP32 DevKit V1 (ESP32-WROOM-32), a USB data cable, and a 2.4 GHz network. No other hardware is required.

1. Select the branch, then create a device in **Device**. Check the branch in **Connect Counter** and use **Copy Setup**. This copies the HTTPS origin, device code, one time secret, and branch label for the setup preview. Keep it private.
2. From this folder run `pip install platformio==6.2.0 certifi`, then `pio run`. Use `pio run -t upload` with only the intended board connected. The firmware uses [Arduino WiFi](https://github.com/espressif/arduino-esp32/tree/2.0.17/libraries/WiFi) and validates the server certificate against ISRG Root X1 and X2. For another CA set `HADIRKAN_CA_FILE` to a trusted public root PEM before building. Never supply a private key.
3. Power up in a controlled area. The initial access point has a public default password. Join **SETUP-HADIRKAN** with `12345678` and browse to `http://192.168.4.1/` if the portal stays closed. The form is served locally over HTTP. Do this away from untrusted hardware.
4. Enter the WiFi name and password, optional static address outside the DHCP pool, gateway, mask, and DNS. For DHCP leave the address blank. Use **Paste setup**, or expand **Enter credential separately** and enter the HTTPS origin, device code, and secret. Clear the clipboard afterward. The server looks up the current branch of the authenticated device on each scan. Save, and the board restarts in station only mode.
5. Check the local address on the dashboard. On the first successful heartbeat after startup, Serial Monitor at 115200 baud shows the branch code confirmed by the server. Visit `http://<ip>/health` and confirm the clock is synced. Scan a printed sticker. Verify the displayed branch, sign in with your passkey (or phone number and PIN for first setup), and confirm the attendance screen opens over HTTPS (with the camera if selfie capture is enabled for the branch). Test after a power cycle.

The blue LED on GPIO 2 blinks rapidly during setup, stays on while connecting, pulses every three seconds when ready, and blinks twice for WiFi or time error. To erase configuration hold BOOT (GPIO 0) for five seconds while running, then release it before boot. Secret rotation requires provisioning again. Protect the board against physical access. Saved configuration lives in NVS without flash encryption by default.

## Upgrading

Apply web migration `0007_counter_scans` and upload the matching firmware to each counter in one maintenance window. Keep flash erase disabled to preserve existing configuration. Keeping the same IP keeps each printed sticker valid. Each visit to the local counter creates a fresh signed link. Any direct employee URL or redirect from older firmware is rejected. Later web migrations (`0008_employee_passkeys` through `0012_audit_details`) require no firmware change on boards already running this signed redirect firmware.

## Timing and test

The board verifies five shared SHA-256 token vectors, a signed scan, and a signed heartbeat at startup. A failed test stops normal service. Compile the host test on Linux with `c++ tests/vectors.cpp src/crypto_totp.cpp -lcrypto -o /tmp/vectors && /tmp/vectors`. The host uses OpenSSL or Windows CNG, and the board uses mbedTLS.

[SNTP](https://docs.espressif.com/projects/esp-idf/en/v4.4.8/esp32/api-reference/system/system_time.html) sets the clock and refreshes it every six hours. Until sync finishes the counter returns 503. A separate task sends a signed HTTPS heartbeat after connection and each minute. Reconnect retry backs off to one minute. Keep UDP 123, DNS, and outbound HTTPS available.
