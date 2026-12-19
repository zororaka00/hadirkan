import asyncio
import base64
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from PIL import Image

from config import settings
from db import many, one
from security.dependencies import Problem
from security.totp import verify
from services.storage_service import backend
from services.telegram_service import caption, notify


def decode(value):
    try:
        raw = base64.b64decode(value, validate=True)
        if not raw or len(raw) > 150 * 1024:
            raise ValueError
        with Image.open(BytesIO(raw), formats=["JPEG", "WEBP"]) as image:
            if image.width * image.height > 4000000 or getattr(image, "is_animated", False):
                raise ValueError
            image.load()
            return raw, "image/jpeg" if image.format == "JPEG" else "image/webp"
    except (ValueError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise Problem(400, "Use a valid JPEG or WebP selfie up to 150 KB.") from exc


def lateness(local, shift):
    start = shift["start_time"]
    if start is None:
        return 0
    scheduled = datetime.combine(local.date(), start, local.tzinfo)
    if shift["end_time"] < start and local.time() <= shift["end_time"]:
        scheduled -= timedelta(days=1)
    diff = int((local - scheduled).total_seconds() // 60)
    return diff if diff > shift["late_tolerance_min"] else 0


async def next_action(conn, user_id, now):
    last = await one(
        conn,
        """SELECT type FROM attendances WHERE user_id=%s
        AND recorded_at >= %s ORDER BY recorded_at DESC LIMIT 1""",
        (user_id, now - timedelta(hours=16)),
    )
    return "CHECK_OUT" if last and last["type"] == "CHECK_IN" else "CHECK_IN"


async def history(conn, user):
    return await many(
        conn,
        """SELECT a.id,type, recorded_at AT TIME ZONE %s AS recorded_at,late_minutes,
        d.name AS device FROM attendances a JOIN devices d ON a.device_id=d.id
        WHERE a.user_id=%s AND a.organization_id=%s
        AND a.recorded_at>=date_trunc('month',now(),%s) ORDER BY a.recorded_at DESC""",
        (user["timezone"], user["id"], user["organization_id"], user["timezone"]),
    )


async def submit(conn, user, token, encoded, agent):
    # Charge attempts outside the attendance transaction, including invalid codes.
    allowed = await one(
        conn,
        """INSERT INTO submission_limits AS l(user_id,minute,attempts)
        VALUES(%s,date_trunc('minute',now()),1)
        ON CONFLICT(user_id) DO UPDATE SET minute=excluded.minute,
            attempts=CASE WHEN l.minute=excluded.minute THEN l.attempts+1 ELSE 1 END
        WHERE l.minute<>excluded.minute OR l.attempts<12 RETURNING attempts""",
        (user["id"],),
    )
    if not allowed:
        raise Problem(429, "Too many attempts. Wait a minute and scan again.")
    photo, mime = await asyncio.to_thread(decode, encoded)
    org_id = user["organization_id"]
    driver = settings().storage_driver
    store = await asyncio.to_thread(backend, driver)
    saved = False
    try:
        async with conn.transaction():
            shift = await one(
                conn,
                """SELECT s.start_time,s.end_time,s.late_tolerance_min FROM users u
                LEFT JOIN shifts s ON u.shift_id=s.id WHERE u.id=%s AND u.is_active AND u.session_version=%s
                FOR UPDATE OF u""",
                (user["id"], user["session_version"]),
            )
            if shift is None:
                raise Problem(401, "Please sign in again.")
            org = await one(conn, "SELECT * FROM organizations WHERE id=%s", (org_id,))
            devices = await many(
                conn,
                "SELECT * FROM devices WHERE organization_id=%s AND is_active FOR SHARE",
                (org_id,),
            )
            now = datetime.now(UTC)
            local = now.astimezone(ZoneInfo(org["timezone"]))
            matches = [
                (d, w)
                for d in devices
                if (w := verify(d["secret_key"], token, int(now.timestamp()))) is not None
            ]
            if len(matches) != 1:
                raise Problem(400, "Invalid or expired code. Re-scan QR sticker.")
            device, window = matches[0]
            kind = await next_action(conn, user["id"], now)
            late = lateness(local, shift) if kind == "CHECK_IN" else 0
            ext = "jpg" if mime == "image/jpeg" else "webp"
            key = f"orgs/{org_id}/{local:%Y/%m}/{uuid4()}.{ext}"
            row = await one(
                conn,
                """INSERT INTO attendances(organization_id,user_id,device_id,type,
                recorded_at,is_late,late_minutes,selfie_storage,selfie_key,selfie_mime,token_window,user_agent)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (user_id,device_id,token_window) DO NOTHING RETURNING id""",
                (
                    org_id,
                    user["id"],
                    device["id"],
                    kind,
                    now,
                    late > 0,
                    late,
                    driver,
                    key,
                    mime,
                    window,
                    agent[:512],
                ),
            )
            if not row:
                raise Problem(409, "Code already used. Re-scan QR sticker.")
            await store.put(key, photo, mime)
            saved = True
    except Exception:
        if saved:
            await store.delete(key)
        raise
    notify(org, caption(kind, org["name"], user["name"], local, device["name"], late), photo, mime)
    return {
        "id": row["id"],
        "type": kind,
        "recorded_at": local.isoformat(),
        "late_minutes": late,
        "device": device["name"],
    }
