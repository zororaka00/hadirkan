"""Preview retention by default. Pass --apply to delete expired objects."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import db
from config import settings
from services.retention import purge


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=settings().selfie_retention_days)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.days <= 36500:
        parser.error("Set --days between 1 and 36500.")
    await db.start()
    try:
        if not db.ready:
            raise SystemExit("Run migrations first.")
        total, failed = await purge(args.days, apply=args.apply)
        print("Deleted" if args.apply else "Would delete", total, "photos. Failed:", failed)
        if failed:
            raise SystemExit(1)
    finally:
        await db.stop()


if __name__ == "__main__":
    asyncio.run(main())
