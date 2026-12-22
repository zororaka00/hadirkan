from zoneinfo import ZoneInfo

from robyn import SubRouter

from db import one
from security.dependencies import Problem, endpoint, field, reply, uid
from security.scans import require_scan
from services.attendance_service import attendance_day, history, shift_info, submit

router = SubRouter(prefix="/api/attendance")


@router.post("/submit")
@endpoint("EMPLOYEE", detached=True)
async def record(request, conn, user, data):
    raw_selfie = data.get("selfie_base64")
    if raw_selfie is not None:
        if not isinstance(raw_selfie, str) or "\0" in raw_selfie or len(raw_selfie) > 204800:
            raise Problem(400, "Check selfie base64.")
        raw_selfie = raw_selfie.strip() or None
    result = await submit(
        user,
        field(data, "token", 6, "[0-9]{6}"),
        raw_selfie,
        request,
        data.get("scan"),
    )
    return reply(result, 201)


@router.get("/me")
@endpoint("EMPLOYEE")
async def mine(request, conn, user, data):
    await require_scan(conn, request, request.query_params.get("scan", ""), employee=user)
    return reply(await history(conn, user))


@router.get("/shift")
@endpoint("EMPLOYEE")
async def shift_status(request, conn, user, data):
    # Only update a receipt the employee already has. Never list shifts here.
    row = await one(
        conn,
        """SELECT now() AS server_now,
        a.recorded_at < now() - interval '16 hours 1 minute' AS expired,
        b.recorded_at AS checkout,b.manual_entry,
        a.recorded_at AS check_in_at,a.attendance_date,a.scheduled_end_at,s.start_time,s.end_time
        FROM attendances a JOIN users u ON u.id=a.user_id LEFT JOIN shifts s ON s.id=u.shift_id
        LEFT JOIN LATERAL (
          SELECT recorded_at,manual_entry FROM attendances b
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
          ORDER BY b.recorded_at,b.id LIMIT 1
        ) b ON true WHERE a.id=%s AND a.organization_id=%s AND a.user_id=%s
        AND a.type='CHECK_IN'""",
        (uid(request.query_params.get("check_in", "")), user["organization_id"], user["id"]),
    )
    if not row:
        raise Problem(404, "Shift not found.", code="shift_voided")
    if row["expired"]:
        raise Problem(
            404,
            "The clock out window for this shift has closed.",
            code="shift_expired",
            server_now=row["server_now"].isoformat(),
        )
    zone = ZoneInfo(user["timezone"])
    att_date = row["attendance_date"] or attendance_day(row["check_in_at"].astimezone(zone), row)
    today_day = attendance_day(row["server_now"].astimezone(zone), row)
    info = shift_info(
        row["check_in_at"],
        row,
        user["timezone"],
        scheduled_end_at=row["scheduled_end_at"],
        allow_fallback=row["attendance_date"] is None,
    )
    return reply(
        {
            "server_now": row["server_now"].isoformat(),
            "checkout": row["checkout"].isoformat() if row["checkout"] else None,
            "manual_entry": row["manual_entry"],
            "completed_today": bool(row["checkout"] and att_date == today_day),
            "scheduled": info["scheduled"],
            "deadline": info["deadline"],
        }
    )
