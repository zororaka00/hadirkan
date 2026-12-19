"""Merge the bootloader, partition map, OTA selector and app for ESP Web Tools."""

import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
build = root / ".pio/build/esp32doit-devkit-v1"
packages = Path(os.getenv("PLATFORMIO_CORE_DIR", Path.home() / ".platformio")) / "packages"
target = root.parent / "docs/flasher/hadirkan.bin"
parts = {
    0x1000: build / "bootloader.bin",
    0x8000: build / "partitions.bin",
    0xE000: packages / "framework-arduinoespressif32/tools/partitions/boot_app0.bin",
    0x10000: build / "firmware.bin",
}
subprocess.run(
    [
        sys.executable,
        str(packages / "tool-esptoolpy/esptool.py"),
        "--chip",
        "esp32",
        "merge_bin",
        "-o",
        str(target),
        *[arg for offset, path in parts.items() for arg in (hex(offset), str(path))],
    ],
    check=True,
)
image = target.read_bytes()
for offset, path in parts.items():
    data = path.read_bytes()
    if image[offset : offset + len(data)] != data:
        raise RuntimeError(f"Image mismatch at {offset:#x}")
print("All four image sections verified.")
