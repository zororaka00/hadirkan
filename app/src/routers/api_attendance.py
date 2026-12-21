from robyn import SubRouter

from security.auth import session_cookie
from security.dependencies import endpoint, field, reply
from services.attendance_service import history, submit

router = SubRouter(prefix="/api/attendance")


@router.post("/submit")
@endpoint("EMPLOYEE", detached=True)
async def record(request, conn, user, data):
    result = await submit(
        user,
        field(data, "token", 6, "[0-9]{6}"),
        field(data, "selfie_base64", 204800),
        request.headers.get("user-agent") or "",
    )
    return reply(result, 201, **{"Set-Cookie": session_cookie(user)})


@router.get("/me")
@endpoint("EMPLOYEE")
async def mine(request, conn, user, data):
    return reply(await history(conn, user))
