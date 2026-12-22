# Counter firmware

Use a 30-pin DOIT ESP32 DevKit V1 (ESP32-WROOM-32), a USB data cable and a 2.4 GHz network. No other hardware is required.

1. Select the branch, then create a device in **Device**. Check the branch in **Connect Counter** and use **Copy Setup**. This copies the HTTPS origin, device code, one-time secret and a branch label for the setup preview. Keep it private.
2. From this folder run `pip install platformio certifi`, then `pio run`. Use `pio run -t upload` with only the intended board connected. The firmware uses [Arduino Wi-Fi](https://github.com/espressif/arduino-esp32/tree/2.0.17/libraries/WiFi) and validates server certificates against ISRG Root X1 and X2. For another CA set `HADIRKAN_CA_FILE` to a trusted public root PEM before building. Never supply private keys.
3. Power up in a controlled area. The initial access point has a public default password. Join **SETUP-HADIRKAN** with `12345678` and browse to `http://192.168.4.1/` if the portal stays closed. The form is served locally over HTTP. Do this away from untrusted devices.
4. Enter the Wi-Fi name and password, optional static address outside the DHCP pool, gateway, mask and DNS. For DHCP leave the address blank. Use **Paste setup**, or expand **Enter credentials separately** and enter the HTTPS origin, device code and secret. Clear the clipboard afterward. The server looks up the current branch of the authenticated device on each scan. Save. The board restarts in station-only mode.
5. Check the local address on the dashboard. On the first successful heartbeat after startup, Serial Monitor at 115200 baud shows the branch code confirmed by the server. Visit `http://<ip>/health` and confirm the clock is synced. Scan a printed sticker. Verify the displayed branch, sign in with a phone and PIN if prompted and confirm the camera opens over HTTPS. Test after a power cycle.

The blue LED on GPIO 2 blinks rapidly during setup, stays on while connecting, pulses every three seconds when ready and blinks twice for Wi-Fi or time errors. To erase the configuration hold BOOT (GPIO 0) for five seconds while running. Release it before boot. A secret rotation requires provisioning again. Protect the board against physical access. Preferences are stored in NVS without flash encryption by default.

## Upgrading

Apply web migration `0007_counter_scans` and upload the matching firmware to each counter in one maintenance window. Keep flash erase disabled to preserve the existing configuration. The same IP keeps printed stickers valid. Each visit to the local counter creates a fresh signed link. Direct employee URLs and redirects from older firmware are rejected.

## Timing and tests

The board verifies five shared SHA-256 token vectors, a signed scan and a signed heartbeat at startup. A failed test stops normal service. Compile the host test on Linux with `c++ tests/vectors.cpp src/crypto_totp.cpp -lcrypto -o /tmp/vectors && /tmp/vectors`. The host uses OpenSSL or Windows CNG, the board uses mbedTLS.

[SNTP](https://docs.espressif.com/projects/esp-idf/en/v4.4.8/esp32/api-reference/system/system_time.html) sets the clock and refreshes it every six hours. Until sync the counter returns 503. A separate task sends a signed HTTPS heartbeat after connection and each minute. Reconnect retries back off to one minute. Keep UDP 123, DNS and outbound HTTPS available.
