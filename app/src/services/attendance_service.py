import asyncio
import base64
import hmac
import logging
from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from PIL import Image

import db
from config import settings
from db import many, one
from security.dependencies import Problem
from security.scans import require_scan
from security.totp import token_for_window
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
    if local.tzinfo:
        local, scheduled = local.astimezone(UTC), scheduled.astimezone(UTC)
    diff = int((local - scheduled).total_seconds() // 60)
    return diff if diff > shift["late_tolerance_min"] else 0


def shift_info(start, shift, timezone):
    zone = ZoneInfo(timezone)
    local = start.astimezone(zone)
    limit = start.astimezone(UTC) + timedelta(hours=16)
    end = shift["end_time"]
    scheduled = None
    if end and end != shift["start_time"]:
        day = local.date()
        if end < shift["start_time"] and local.time() > end:
            day += timedelta(days=1)
        scheduled = datetime.combine(day, end, zone).isoformat()
    return {"scheduled": scheduled, "deadline": limit.isoformat()}


async def active_check_in(conn, user_id, now):
    last = await one(
        conn,
        """SELECT a.id,a.type,a.recorded_at,s.start_time,s.end_time FROM attendances a
        JOIN users u ON u.id=a.user_id LEFT JOIN shifts s ON s.id=u.shift_id
        WHERE a.user_id=%s AND recorded_at >= %s ORDER BY recorded_at DESC,a.id DESC LIMIT 1""",
        (user_id, now - timedelta(hours=16)),
    )
    return last if last and last["type"] == "CHECK_IN" else None


async def history(conn, user):
    return await many(
        conn,
        """SELECT a.id,type, recorded_at AT TIME ZONE %s AS recorded_at,late_minutes,
        a.manual_entry,d.name AS device FROM attendances a JOIN devices d ON a.device_id=d.id
        WHERE a.user_id=%s AND a.organization_id=%s
        AND a.recorded_at>=date_trunc('month',now(),%s) ORDER BY a.recorded_at DESC""",
        (user["timezone"], user["id"], user["organization_id"], user["timezone"]),
    )


async def submit(user, token, encoded, request, nonce):
    # Charge attempts outside the attendance transaction, including invalid codes.
    async with db.pool.connection() as conn:
        scan = await require_scan(conn, request, nonce, employee=user)
        if scan["submitted"]:
            raise Problem(409, "Scan already used. Scan the QR sticker again.")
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
    photo = mime = key = store = None
    if scan["selfie_required"]:
        if not encoded:
            raise Problem(400, "A selfie is required for this branch. Scan the QR sticker again.")
        photo, mime = await asyncio.to_thread(decode, encoded)
    org_id = user["organization_id"]
    driver = settings().storage_driver
    async with db.pool.connection() as conn:
        devices = await many(
            conn,
            "SELECT id,secret_key FROM devices WHERE organization_id=%s AND is_active",
            (org_id,),
        )
        now = datetime.now(UTC)
        matches = [
            d
            for d in devices
            if hmac.compare_digest(token_for_window(d["secret_key"], scan["token_window"]), token)
        ]
        if len(matches) != 1 or matches[0]["id"] != scan["device_id"]:
            raise Problem(400, "Invalid or expired code. Scan the QR sticker again.")
        candidate, window = matches[0], scan["token_window"]
        if await one(
            conn,
            "SELECT FROM attendances WHERE user_id=%s AND device_id=%s AND token_window=%s",
            (user["id"], candidate["id"], window),
        ):
            raise Problem(409, "Code already used. Scan the QR sticker again.")
    if photo is not None:
        store = await asyncio.to_thread(backend, driver)
        ext = "jpg" if mime == "image/jpeg" else "webp"
        key = f"orgs/{org_id}/{now.astimezone(ZoneInfo(user['timezone'])):%Y/%m}/{uuid4()}.{ext}"
        await store.put(key, photo, mime)
    discard_key = None
    try:
        async with db.pool.connection() as conn, conn.transaction():
            org = await one(
                conn,
                "SELECT * FROM organizations WHERE id=%s AND archived_at IS NULL FOR SHARE",
                (org_id,),
            )
            shift = await one(
                conn,
                """SELECT s.start_time,s.end_time,s.late_tolerance_min FROM users u
                LEFT JOIN shifts s ON u.shift_id=s.id WHERE u.id=%s AND u.organization_id=%s
                AND u.is_active AND u.session_version=%s FOR UPDATE OF u""",
                (user["id"], org_id, user["session_version"]),
            )
            if not org or not shift:
                raise Problem(401, "Please sign in again.")
            if org["selfie_required"] and photo is None:
                raise Problem(
                    400, "A selfie is required for this branch. Scan the QR sticker again."
                )
            saved_key = key if org["selfie_required"] else None
            saved_mime = mime if saved_key else "image/jpeg"
            if key and not saved_key:
                discard_key = key
            device = await one(
                conn,
                """SELECT id,name FROM devices WHERE id=%s AND organization_id=%s
                AND is_active AND secret_key=%s FOR SHARE""",
                (candidate["id"], org_id, scan["secret_key"]),
            )
            if not device:
                raise Problem(409, "Counter changed. Scan again.")
            if await one(
                conn,
                "SELECT FROM attendances WHERE user_id=%s AND recorded_at>=%s",
                (user["id"], now),
            ):
                raise Problem(409, "Attendance changed. Scan the QR sticker again.")
            local = now.astimezone(ZoneInfo(org["timezone"]))
            active = await active_check_in(conn, user["id"], now)
            if (active["id"] if active else None) != scan["expected_check_in"]:
                raise Problem(409, "Shift changed. Check your attendance and scan again.")
            # Uploading the selfie or waiting for a lock can outlast the login.
            if datetime.now(UTC) >= user["session_expires_at"]:
                raise Problem(401, "Your session ended. Scan the counter QR and sign in again.")
            if not await one(
                conn,
                """UPDATE counter_scans SET submitted=true WHERE nonce=%s
                AND employee_id=%s AND NOT submitted AND expires_at>clock_timestamp() RETURNING nonce""",
                (nonce, user["id"]),
            ):
                raise Problem(409, "Scan expired or already used. Scan the QR sticker again.")
            kind = "CHECK_OUT" if active else "CHECK_IN"
            late = lateness(local, shift) if kind == "CHECK_IN" else 0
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
                    saved_key,
                    saved_mime,
                    window,
                    (request.headers.get("user-agent") or "")[:512],
                ),
            )
            if not row:
                raise Problem(409, "Code already used. Scan the QR sticker again.")
    except (Exception, asyncio.CancelledError):
        if key and store:
            try:
                # If commit acknowledgement was lost, never delete a referenced image.
                async with db.pool.connection() as conn:
                    linked = await one(
                        conn,
                        "SELECT 1 FROM attendances WHERE user_id=%s AND device_id=%s AND token_window=%s AND selfie_key=%s",
                        (user["id"], candidate["id"], window, key),
                    )
                if not linked:
                    await store.delete(key)
            except Exception:
                logging.getLogger(__name__).warning("Could not clean up pending selfie %s", key)
        raise
    if discard_key and store:
        try:
            await store.delete(discard_key)
        except Exception:
            logging.getLogger(__name__).warning("Could not clean up unused selfie %s", discard_key)
    notify(
        org,
        caption(kind, org["name"], user["name"], local, device["name"], late),
        photo if saved_key else None,
        saved_mime,
    )
    return {
        "id": row["id"],
        "type": kind,
        "recorded_at": local.isoformat(),
        "server_now": datetime.now(UTC).isoformat(),
        "shift": shift_info(now, shift, org["timezone"]) if kind == "CHECK_IN" else None,
        "late_minutes": late,
        "device": device["name"],
    }
