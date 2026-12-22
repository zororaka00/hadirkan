"""Branch local dates, with pairing done before filtering or pagination."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from db import many, one
from security.dependencies import Problem, field, uid
from services.admin_service import audit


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
        SELECT id,user_id,device_id,type,recorded_at,late_minutes,manual_entry,manual_reason,
            recorded_by,selfie_key IS NOT NULL AS has_photo,
            selfie_deleted_at IS NOT NULL AS photo_expired,
            lead(type) OVER seq AS next_type, lead(recorded_at) OVER seq AS next_at
        FROM attendances WHERE organization_id=%(org)s AND recorded_at>=%(start)s
          AND recorded_at<%(end)s::timestamptz+interval '16 hours'
          AND (%(employee)s::uuid IS NULL OR user_id=%(employee)s)
        WINDOW seq AS (PARTITION BY user_id ORDER BY recorded_at,id)
    ), paired AS (
        SELECT *,type='CHECK_IN' AND (next_type IS DISTINCT FROM 'CHECK_OUT' OR
            next_at>recorded_at+interval '16 hours') AS unpaired
        FROM ordered WHERE recorded_at<%(end)s
    ), classified AS (
        SELECT *, unpaired AND recorded_at+interval '16 hours'>=now() AS in_progress,
            unpaired AND recorded_at+interval '16 hours'<now() AS incomplete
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
        """SELECT a.user_id,a.recorded_at,a.device_id FROM attendances a
        JOIN users u ON u.id=a.user_id WHERE a.id=%s AND a.organization_id=%s
        AND a.type='CHECK_IN' FOR UPDATE OF u""",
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
    row = await one(
        conn,
        """INSERT INTO attendances(organization_id,user_id,device_id,type,
        recorded_at,manual_entry,manual_reason,recorded_by,corrected_check_in)
        VALUES(%s,%s,%s,'CHECK_OUT',%s,true,%s,%s,%s) RETURNING id,manual_entry""",
        (org, original["user_id"], original["device_id"], stamp, reason, user["id"], check_in),
    )
    await audit(conn, user, "attendance.manual_checkout", row["id"])
    return row
