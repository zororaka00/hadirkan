from robyn import SubRouter

from db import one
from security.dependencies import Problem, endpoint, field, reply, uid
from security.scans import require_scan
from services.attendance_service import history, submit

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
        """SELECT now() AS server_now,b.recorded_at AS checkout,b.manual_entry
        FROM attendances a LEFT JOIN LATERAL (
          SELECT recorded_at,manual_entry FROM attendances
          WHERE user_id=a.user_id AND type='CHECK_OUT' AND recorded_at>a.recorded_at
            AND recorded_at<=a.recorded_at+interval '16 hours' ORDER BY recorded_at LIMIT 1
        ) b ON true WHERE a.id=%s AND a.organization_id=%s AND a.user_id=%s
        AND a.type='CHECK_IN' AND a.recorded_at>=now()-interval '16 hours 1 minute'""",
        (uid(request.query_params.get("check_in", "")), user["organization_id"], user["id"]),
    )
    if not row:
        raise Problem(404, "Shift not found.")
    return reply({k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in row.items()})
