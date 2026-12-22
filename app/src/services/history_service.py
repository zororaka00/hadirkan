"""Branch local dates, with pairing done before filtering or pagination."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg import errors

import db
from db import many, one
from security.dependencies import Problem, field, uid
from services.admin_service import audit
from services.attendance_service import attendance_day
from services.storage_service import backend


async def search(conn, user, params):
    zone = ZoneInfo(user["timezone"])
    today = datetime.now(zone).date()
    start = date.fromisoformat(params.get("from", "") or today.replace(day=1).isoformat())
    end = date.fromisoformat(params.get("to", "") or today.isoformat())
    size = int(params.get("size", "10"))
    page = int(params.get("page", "1"))
    status = params.get("status", "")
    if (
        not 0 <= (end - start).days <= 365
        or size not in (10, 25, 50, 100)
        or not 1 <= page <= 10000000
        or status not in ("", "late", "ontime", "in_progress", "incomplete", "manual")
    ):
        raise Problem(400, "Choose a valid period of up to 366 days and a valid filter.")
    employee = params.get("employee", "")
    device = params.get("device", "")
    args = {
        "org": user["organization_id"],
        "zone": user["timezone"],
        "start": datetime.combine(start, datetime.min.time(), zone),
        "end": datetime.combine(end + timedelta(days=1), datetime.min.time(), zone),
        "employee": uid(employee) if employee else None,
        "device": uid(device) if device else None,
        "status": status,
        "size": size,
        "offset": (page - 1) * size,
    }
    rows = await many(
        conn,
        """WITH ordered AS (
        SELECT id,user_id,device_id,type,recorded_at,scheduled_end_at,late_minutes,manual_entry,manual_reason,
            recorded_by,selfie_key IS NOT NULL AS has_photo,
            selfie_deleted_at IS NOT NULL AS photo_expired,
            lead(type) OVER seq AS next_type, lead(recorded_at) OVER seq AS next_at
        FROM attendances WHERE organization_id=%(org)s AND recorded_at>=%(start)s
          AND recorded_at<%(end)s::timestamptz+interval '16 hours'
          AND (%(employee)s::uuid IS NULL OR user_id=%(employee)s)
        WINDOW seq AS (PARTITION BY user_id ORDER BY recorded_at,id)
    ), paired AS (
        SELECT *,
            type='CHECK_IN' AND (next_type IS DISTINCT FROM 'CHECK_OUT' OR
                next_at>recorded_at+interval '16 hours') AS unpaired,
            CASE
                WHEN scheduled_end_at IS NOT NULL AND recorded_at < scheduled_end_at
                THEN LEAST(recorded_at + interval '16 hours', scheduled_end_at + interval '9 hours')
                ELSE recorded_at + interval '16 hours'
            END AS deadline
        FROM ordered WHERE recorded_at<%(end)s
    ), classified AS (
        SELECT *, unpaired AND deadline>=now() AS in_progress,
            unpaired AND deadline<now() AS incomplete
        FROM paired
    ), filtered AS (
        SELECT * FROM classified WHERE (%(device)s::uuid IS NULL OR device_id=%(device)s)
          AND CASE %(status)s WHEN 'late' THEN late_minutes>0 WHEN 'manual' THEN manual_entry
              WHEN 'ontime' THEN type='CHECK_IN' AND late_minutes=0
              WHEN 'in_progress' THEN in_progress WHEN 'incomplete' THEN incomplete ELSE true END
    ), batch AS (
        SELECT * FROM filtered ORDER BY recorded_at DESC,id DESC LIMIT %(size)s OFFSET %(offset)s
    )
    SELECT t.total,b.id,b.type,b.recorded_at AT TIME ZONE %(zone)s AS recorded_at,
        LEAST(now(), b.recorded_at + interval '16 hours') AT TIME ZONE %(zone)s AS max_checkout,
        b.late_minutes,b.has_photo,b.photo_expired,b.manual_entry,b.manual_reason,b.in_progress,b.incomplete,u.name,d.name AS device,
        actor.name AS author
    FROM (SELECT count(*) AS total FROM filtered) t LEFT JOIN batch b ON true
    LEFT JOIN users u ON u.id=b.user_id LEFT JOIN devices d ON d.id=b.device_id
    LEFT JOIN users actor ON actor.id=b.recorded_by ORDER BY b.recorded_at DESC,b.id DESC""",
        args,
    )
    total = rows[0]["total"]
    records = [{k: v for k, v in row.items() if k != "total"} for row in rows if row["id"]]
    return {
        "records": records,
        "total": total,
        "page": page,
        "size": size,
        "pages": max(1, (total + size - 1) // size),
        "filters": {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "employee": employee,
            "device": device,
            "status": status,
            "size": size,
        },
    }


async def correct(conn, user, check_in, data):
    reason = field(data, "reason", 500)
    value = field(data, "checkout", 16)
    if value == "now":
        stamp = datetime.now(UTC)
    else:
        local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        zone = ZoneInfo(user["timezone"])
        stamp = local.replace(tzinfo=zone).astimezone(UTC)
        if (
            stamp.astimezone(zone).replace(tzinfo=None) != local
            or local.replace(tzinfo=zone, fold=1).astimezone(UTC) != stamp
        ):
            raise Problem(400, "Choose an unambiguous time in this branch.")
    org = user["organization_id"]
    original = await one(
        conn,
        """SELECT a.user_id,a.recorded_at,a.device_id,a.attendance_date,u.name AS employee_name,s.start_time,s.end_time
        FROM attendances a JOIN users u ON u.id=a.user_id LEFT JOIN shifts s ON s.id=u.shift_id
        WHERE a.id=%s AND a.organization_id=%s AND a.type='CHECK_IN' FOR UPDATE OF u""",
        (check_in, org),
    )
    if not original:
        raise Problem(404, "Clock in not found.")
    start = original["recorded_at"]
    if not start < stamp <= min(datetime.now(UTC), start + timedelta(hours=16)):
        raise Problem(
            400, "Clock out must follow clock in by up to 16 hours and cannot be in the future."
        )
    following = await one(
        conn,
        """SELECT type,recorded_at FROM attendances
        WHERE user_id=%s AND recorded_at>%s ORDER BY recorded_at,id LIMIT 1""",
        (original["user_id"], start),
    )
    if following and (
        stamp >= following["recorded_at"]
        or (
            following["type"] == "CHECK_OUT"
            and following["recorded_at"] <= start + timedelta(hours=16)
        )
    ):
        raise Problem(409, "This shift is closed or the time overlaps the next shift.")
    att_date = original["attendance_date"]
    if att_date is None:
        candidate_day = attendance_day(start.astimezone(ZoneInfo(user["timezone"])), original)
        conflict = await one(
            conn,
            "SELECT 1 FROM attendances WHERE user_id=%s AND attendance_date=%s AND type='CHECK_OUT'",
            (original["user_id"], candidate_day),
        )
        if not conflict:
            att_date = candidate_day
    try:
        row = await one(
            conn,
            """INSERT INTO attendances(organization_id,user_id,device_id,type,
            recorded_at,attendance_date,manual_entry,manual_reason,recorded_by,corrected_check_in)
            VALUES(%s,%s,%s,'CHECK_OUT',%s,%s,true,%s,%s,%s) RETURNING id,manual_entry""",
            (
                org,
                original["user_id"],
                original["device_id"],
                stamp,
                att_date,
                reason,
                user["id"],
                check_in,
            ),
        )
    except errors.UniqueViolation as exc:
        raise Problem(409, "This shift is closed or already has a clock out for this day.") from exc
    local_out = stamp.astimezone(ZoneInfo(user["timezone"]))
    await audit(
        conn,
        user,
        "attendance.manual_checkout",
        row["id"],
        detail=f"{original['employee_name']} · {local_out:%d %b %Y %H:%M} · {reason}",
    )
    return row


async def void_shift(user, check_in, data):
    reason = field(data, "reason", 500)
    org = user["organization_id"]
    photos = []
    async with db.pool.connection() as conn, conn.transaction():
        branch = await one(
            conn,
            "SELECT id,timezone FROM organizations WHERE id=%s AND archived_at IS NULL FOR SHARE",
            (org,),
        )
        if not branch:
            raise Problem(404, "Branch not found.")
        original = await one(
            conn,
            """SELECT a.id,a.user_id,a.recorded_at,a.selfie_storage,a.selfie_key,u.name AS employee_name
            FROM attendances a JOIN users u ON u.id=a.user_id
            WHERE a.id=%s AND a.organization_id=%s AND a.type='CHECK_IN' FOR UPDATE OF u""",
            (check_in, org),
        )
        if not original:
            raise Problem(404, "Clock in not found.")
        checkout = await one(
            conn,
            """SELECT id,selfie_storage,selfie_key FROM attendances
            WHERE organization_id=%s AND user_id=%s AND type='CHECK_OUT'
              AND (corrected_check_in=%s
                   OR (corrected_check_in IS NULL
                       AND recorded_at>%s
                       AND recorded_at<=%s+interval '16 hours'
                       AND NOT EXISTS (
                           SELECT 1 FROM attendances mid
                           WHERE mid.user_id=%s AND mid.recorded_at>%s
                             AND mid.recorded_at<attendances.recorded_at
                       )))
            ORDER BY recorded_at,id LIMIT 1""",
            (
                org,
                original["user_id"],
                check_in,
                original["recorded_at"],
                original["recorded_at"],
                original["user_id"],
                original["recorded_at"],
            ),
        )
        if checkout:
            await conn.execute("DELETE FROM attendances WHERE id=%s", (checkout["id"],))
            if checkout["selfie_key"]:
                photos.append((checkout["selfie_storage"], checkout["selfie_key"]))
        await conn.execute("DELETE FROM attendances WHERE id=%s", (check_in,))
        if original["selfie_key"]:
            photos.append((original["selfie_storage"], original["selfie_key"]))
        local_start = original["recorded_at"].astimezone(ZoneInfo(branch["timezone"]))
        scope = " (check in and clock out)" if checkout else " (check in)"
        await audit(
            conn,
            user,
            "attendance.void",
            check_in,
            detail=f"{original['employee_name']} · {local_start:%d %b %Y %H:%M}{scope} · {reason}",
        )
    for driver, key in photos:
        try:
            store = await asyncio.to_thread(backend, driver)
            await store.delete(key)
        except Exception:
            logging.getLogger(__name__).warning("Could not delete voided selfie %s", key)
    return {"ok": True, "removed": 2 if checkout else 1}
