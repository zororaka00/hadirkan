import asyncio
import base64
import hmac
import logging
from datetime import UTC, datetime, time, timedelta
from io import BytesIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from PIL import Image
from psycopg import errors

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


MAX_SHIFT_SECONDS = 14 * 3600
MAX_ACTIVE_HOURS = 16
POST_SHIFT_GRACE_HOURS = 9
EARLY_CHECKIN_SPAN_SECONDS = 15 * 3600


def _time_seconds(value):
    return value.hour * 3600 + value.minute * 60 + value.second + value.microsecond / 1_000_000


def shift_duration_seconds(start, end):
    if start is None or end is None or start == end:
        return None
    return (_time_seconds(end) - _time_seconds(start)) % 86400


def _cutover_seconds(start, end):
    dur = shift_duration_seconds(start, end)
    if dur is None:
        return None
    early_buffer = min((86400.0 - dur) / 2.0, max(0.0, EARLY_CHECKIN_SPAN_SECONDS - dur))
    return _time_seconds(start) - early_buffer


def _resolve_local(day, wall_time, tz):
    combined = datetime.combine(day, wall_time, tz)
    if tz is None:
        return combined
    # Round trip through UTC so nonexistent DST gap times resolve to the actual
    # wall clock instant instead of formatting a skipped timestamp.
    return combined.astimezone(UTC).astimezone(tz)


def attendance_day(local, shift):
    day = local.date()
    start = shift.get("start_time") if shift else None
    end = shift.get("end_time") if shift else None
    cutover = _cutover_seconds(start, end)
    if cutover is None:
        return day
    local_s = _time_seconds(local.time())
    if cutover < 0 and local_s >= cutover + 86400.0:
        return day + timedelta(days=1)
    if cutover >= 0 and local_s < cutover:
        return day - timedelta(days=1)
    return day


def lateness(local, shift):
    start = shift["start_time"]
    if start is None:
        return 0
    scheduled = _resolve_local(attendance_day(local, shift), start, local.tzinfo)
    if local.tzinfo:
        local, scheduled = local.astimezone(UTC), scheduled.astimezone(UTC)
    diff = int((local - scheduled).total_seconds() // 60)
    return diff if diff > shift["late_tolerance_min"] else 0


def scheduled_shift_end(start, shift, timezone):
    end = shift.get("end_time") if shift else None
    shift_start = shift.get("start_time") if shift else None
    if shift_duration_seconds(shift_start, end) is None:
        return None
    zone = ZoneInfo(timezone)
    local = start.astimezone(zone)
    day = attendance_day(local, shift)
    if end < shift_start:
        day += timedelta(days=1)
    scheduled = _resolve_local(day, end, zone)
    # Never let a DST fall back day or legacy >14h shift exceed the 16h window.
    cap = start.astimezone(UTC) + timedelta(seconds=EARLY_CHECKIN_SPAN_SECONDS)
    if scheduled.astimezone(UTC) > cap:
        scheduled = cap.astimezone(zone)
    return scheduled


def resolve_scheduled_end(start, shift, timezone, scheduled_end_at=None, *, allow_fallback=True):
    zone = ZoneInfo(timezone)
    if scheduled_end_at is not None:
        return scheduled_end_at.astimezone(zone)
    if not allow_fallback:
        return None
    return scheduled_shift_end(start, shift, timezone)


def shift_deadline(start, scheduled_end):
    start_utc = start.astimezone(UTC)
    limit = start_utc + timedelta(hours=MAX_ACTIVE_HOURS)
    if scheduled_end is not None:
        end_utc = scheduled_end.astimezone(UTC)
        if start_utc < end_utc:
            return min(limit, end_utc + timedelta(hours=POST_SHIFT_GRACE_HOURS))
    return limit


def shift_info(start, shift, timezone, *, scheduled_end_at=None, allow_fallback=True):
    scheduled = resolve_scheduled_end(
        start,
        shift,
        timezone,
        scheduled_end_at=scheduled_end_at,
        allow_fallback=allow_fallback,
    )
    deadline = shift_deadline(start, scheduled)
    return {
        "scheduled": scheduled.isoformat() if scheduled else None,
        "deadline": deadline.isoformat(),
    }


async def user_shift(conn, user_id, org_id):
    return await one(
        conn,
        """SELECT s.start_time,s.end_time,s.late_tolerance_min FROM users u
        LEFT JOIN shifts s ON u.shift_id=s.id WHERE u.id=%s AND u.organization_id=%s""",
        (user_id, org_id),
    )


async def active_check_in(conn, user_id, now, timezone):
    last = await one(
        conn,
        """SELECT a.id,a.type,a.recorded_at,a.attendance_date,a.scheduled_end_at,
        s.start_time,s.end_time
        FROM attendances a
        JOIN users u ON u.id=a.user_id LEFT JOIN shifts s ON s.id=u.shift_id
        WHERE a.user_id=%s AND recorded_at >= %s ORDER BY recorded_at DESC,a.id DESC LIMIT 1""",
        (user_id, now - timedelta(hours=MAX_ACTIVE_HOURS)),
    )
    if not last or last["type"] != "CHECK_IN":
        return None
    scheduled = resolve_scheduled_end(
        last["recorded_at"],
        last,
        timezone,
        scheduled_end_at=last["scheduled_end_at"],
        allow_fallback=last["attendance_date"] is None,
    )
    deadline = shift_deadline(last["recorded_at"], scheduled)
    hard_limit = last["recorded_at"].astimezone(UTC) + timedelta(hours=MAX_ACTIVE_HOURS)
    if deadline < hard_limit and now.astimezone(UTC) >= deadline:
        return None
    return last


async def daily_check_in(conn, user_id, day, timezone, shift=None):
    zone = ZoneInfo(timezone)
    window_start = datetime.combine(day - timedelta(days=1), time.min, zone)
    window_end = datetime.combine(day + timedelta(days=2), time.min, zone)
    rows = await many(
        conn,
        """SELECT a.id,a.recorded_at,a.recorded_at AT TIME ZONE %s AS local_recorded_at,
               a.attendance_date,
               (SELECT b.recorded_at AT TIME ZONE %s FROM attendances b
                WHERE b.user_id=a.user_id AND b.type='CHECK_OUT'
                  AND (b.corrected_check_in=a.id
                       OR (b.corrected_check_in IS NULL
                           AND b.recorded_at>a.recorded_at
                           AND b.recorded_at<=a.recorded_at+interval '16 hours'
                           AND NOT EXISTS (
                               SELECT 1 FROM attendances mid
                               WHERE mid.user_id=a.user_id AND mid.type='CHECK_IN'
                                 AND mid.recorded_at>a.recorded_at
                                 AND mid.recorded_at<b.recorded_at
                           )))
                ORDER BY b.recorded_at,b.id LIMIT 1) AS checkout_at
        FROM attendances a
        WHERE a.user_id=%s AND a.type='CHECK_IN'
          AND (a.attendance_date=%s
               OR (a.attendance_date IS NULL
                   AND a.recorded_at>=%s AND a.recorded_at<%s))
        ORDER BY (a.attendance_date IS NULL),a.recorded_at DESC,a.id DESC""",
        (timezone, timezone, user_id, day, window_start, window_end),
    )
    for row in rows:
        row_day = row["attendance_date"] or attendance_day(
            row["recorded_at"].astimezone(zone), shift
        )
        if row_day == day:
            row["recorded_at"] = row["local_recorded_at"]
            return row
    return None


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
        if photo is not None and scan["expected_check_in"]:
            pending_active = await active_check_in(conn, user["id"], now, user["timezone"])
            if pending_active and pending_active["id"] == scan["expected_check_in"]:
                pre_end = resolve_scheduled_end(
                    pending_active["recorded_at"],
                    pending_active,
                    user["timezone"],
                    scheduled_end_at=pending_active["scheduled_end_at"],
                    allow_fallback=pending_active["attendance_date"] is None,
                )
                if pre_end and now < pre_end.astimezone(UTC):
                    raise Problem(
                        409,
                        f"Clock out opens at {pre_end:%H:%M} ({pre_end:%b %d}). Ask your manager if you need to leave early.",
                        code="early_checkout",
                        server_now=now.isoformat(),
                        scheduled=pre_end.isoformat(),
                    )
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
            # Refresh server time after selfie upload and row lock so checks stay accurate.
            now = datetime.now(UTC)
            if now >= user["session_expires_at"]:
                raise Problem(401, "Your session ended. Scan the counter QR and sign in again.")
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
            active = await active_check_in(conn, user["id"], now, org["timezone"])
            if (active["id"] if active else None) != scan["expected_check_in"]:
                raise Problem(409, "Shift changed. Check your attendance and scan again.")
            kind = "CHECK_OUT" if active else "CHECK_IN"
            today_day = attendance_day(local, shift)
            if kind == "CHECK_OUT":
                scheduled_end = resolve_scheduled_end(
                    active["recorded_at"],
                    shift,
                    org["timezone"],
                    scheduled_end_at=active["scheduled_end_at"],
                    allow_fallback=active["attendance_date"] is None,
                )
                if scheduled_end and now < scheduled_end.astimezone(UTC):
                    raise Problem(
                        409,
                        f"Clock out opens at {scheduled_end:%H:%M} ({scheduled_end:%b %d}). Ask your manager if you need to leave early.",
                        code="early_checkout",
                        server_now=now.isoformat(),
                        scheduled=scheduled_end.isoformat(),
                    )
                if active["attendance_date"] is not None:
                    att_date = active["attendance_date"]
                    effective_day = att_date
                    if await one(
                        conn,
                        "SELECT 1 FROM attendances WHERE user_id=%s AND attendance_date=%s AND type='CHECK_OUT'",
                        (user["id"], att_date),
                    ):
                        raise Problem(409, "You already clocked out for this shift.")
                else:
                    effective_day = attendance_day(
                        active["recorded_at"].astimezone(ZoneInfo(org["timezone"])), shift
                    )
                    conflict = await one(
                        conn,
                        "SELECT 1 FROM attendances WHERE user_id=%s AND attendance_date=%s AND type='CHECK_OUT'",
                        (user["id"], effective_day),
                    )
                    att_date = None if conflict else effective_day
                scheduled_end_at = None
            else:
                att_date = today_day
                effective_day = today_day
                existing = await daily_check_in(conn, user["id"], att_date, org["timezone"], shift)
                if existing:
                    message = (
                        "You already completed attendance for today."
                        if existing["checkout_at"]
                        else "You already clocked in today. Ask your manager to record your clock out."
                    )
                    raise Problem(409, message)
                scheduled_end = scheduled_shift_end(now, shift, org["timezone"])
                scheduled_end_at = scheduled_end.astimezone(UTC) if scheduled_end else None
            if not await one(
                conn,
                """UPDATE counter_scans SET submitted=true WHERE nonce=%s
                AND employee_id=%s AND NOT submitted AND expires_at>clock_timestamp() RETURNING nonce""",
                (nonce, user["id"]),
            ):
                raise Problem(409, "Scan expired or already used. Scan the QR sticker again.")
            late = lateness(local, shift) if kind == "CHECK_IN" else 0
            try:
                row = await one(
                    conn,
                    """INSERT INTO attendances(organization_id,user_id,device_id,type,
                    recorded_at,attendance_date,scheduled_end_at,is_late,late_minutes,selfie_storage,selfie_key,selfie_mime,token_window,user_agent)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (user_id,device_id,token_window) DO NOTHING RETURNING id""",
                    (
                        org_id,
                        user["id"],
                        device["id"],
                        kind,
                        now,
                        att_date,
                        scheduled_end_at,
                        late > 0,
                        late,
                        driver,
                        saved_key,
                        saved_mime,
                        window,
                        (request.headers.get("user-agent") or "")[:512],
                    ),
                )
            except errors.UniqueViolation as exc:
                raise Problem(409, "Attendance already recorded for today.") from exc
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
        "shift": (
            shift_info(
                now,
                shift,
                org["timezone"],
                scheduled_end_at=scheduled_end_at,
                allow_fallback=False,
            )
            if kind == "CHECK_IN"
            else None
        ),
        "completed_today": kind == "CHECK_OUT" and effective_day == today_day,
        "late_minutes": late,
        "device": device["name"],
    }
