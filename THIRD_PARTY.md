# Third-party notices

The [project license](LICENSE) covers original Hadirkan code. The packages below have separate terms. Keep their notices with redistributed builds.

- [Alpine.js](https://github.com/alpinejs/alpine/blob/main/LICENSE.md) uses the MIT terms reproduced in LICENSE, with Copyright © 2019-2025 Caleb Porzio and contributors.
- [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss/blob/v3.4.17/LICENSE) uses the MIT terms reproduced in LICENSE, with Copyright (c) Tailwind Labs, Inc.
- [HTMX](https://github.com/bigskysoftware/htmx/blob/master/LICENSE) uses the Zero-Clause BSD license. The frontend build copies the package notice to static/vendor.
- The application dependency versions and source distributions are listed in app/uv.lock and app/package-lock.json. Installed Python package metadata and notices remain in the runtime environment.
- The firmware links the [Arduino core for ESP32](https://github.com/espressif/arduino-esp32/tree/2.0.17) and ESP-IDF components including mbedTLS. See their component notices, including the [Arduino core license](https://github.com/espressif/arduino-esp32/blob/2.0.17/LICENSE.md). The build extracts public ISRG trust anchors from [certifi](https://github.com/certifi/python-certifi). The browser installer loads [ESP Web Tools](https://github.com/esphome/esp-web-tools) separately.

Before distributing hardware or compiled firmware, review all linked component licenses and provide the applicable notices, corresponding sources and relinking materials. The source build steps and pinned PlatformIO environment are in firmware/.
