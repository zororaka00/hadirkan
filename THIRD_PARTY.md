# Third party notice

The [project license](LICENSE) covers original Hadirkan code. Each package below has separate terms. Keep the notice with any redistributed build.

- [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss/blob/v3.4.17/LICENSE) uses the MIT license reproduced in LICENSE, with Copyright (c) Tailwind Labs, Inc.
- Application dependency version and source distribution data are listed in `app/uv.lock` and `app/package-lock.json`. Installed Python package metadata and notice files remain in the runtime environment.
- The firmware links the [Arduino core for ESP32](https://github.com/espressif/arduino-esp32/tree/2.0.17) and ESP-IDF component libraries including mbedTLS. See each component notice, including the [Arduino core license](https://github.com/espressif/arduino-esp32/blob/2.0.17/LICENSE.md). The build extracts public ISRG trust anchor data from [certifi](https://github.com/certifi/python-certifi). The browser installer loads [ESP Web Tools](https://esphome.github.io/esp-web-tools) separately.

Before distributing hardware or compiled firmware, review every linked component license and provide the applicable notice, corresponding source, and relinking material. Source build steps and the pinned PlatformIO environment live in `firmware/`.
