"""Only expire image objects. Attendance metadata remains available."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import db
from services.storage_service import backend

log = logging.getLogger(__name__)


async def purge(days, *, apply=False):
    if days <= 0:
        raise ValueError("Set a positive retention period.")
    before = datetime.now(UTC) - timedelta(days=days)
    after = last_id = None
    total = failed = 0
    while True:
        async with db.pool.connection() as conn:
            rows = await db.many(
                conn,
                """SELECT id,recorded_at,selfie_storage,selfie_key FROM attendances
                WHERE selfie_key IS NOT NULL AND recorded_at<%s
                AND (%s::timestamptz IS NULL OR (recorded_at,id)>(%s,%s))
                ORDER BY recorded_at,id LIMIT 100""",
                (before, after, after, last_id),
            )
        if not rows:
            return total, failed
        for row in rows:
            after, last_id = row["recorded_at"], row["id"]
            if not apply:
                total += 1
                continue
            try:
                store = await asyncio.to_thread(backend, row["selfie_storage"])
                await store.delete(row["selfie_key"])
                async with db.pool.connection() as conn:
                    result = await conn.execute(
                        """UPDATE attendances SET selfie_key=NULL,selfie_deleted_at=now()
                        WHERE id=%s AND selfie_key=%s""",
                        (last_id, row["selfie_key"]),
                    )
                    total += result.rowcount
            except Exception:
                failed += 1
                log.warning("Selfie retention failed for attendance %s", last_id)


async def worker(days):
    while True:
        try:
            if db.ready or await db.check_schema():
                await purge(days, apply=True)
        except Exception:
            log.warning("Selfie retention unavailable")
        await asyncio.sleep(86400)
