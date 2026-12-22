from robyn import SubRouter

import db
from security.auth import login, session_cookie
from security.dependencies import Problem, endpoint, field, phone, reply
from security.scans import RESCAN, require_scan

router = SubRouter(prefix="/api/auth")


INVALID_LOGIN = "Check your login info. Five failed attempts lock login for 15 minutes."


@endpoint(detached=True)
async def authenticate(request, conn, user, data):
    admin = request.url.path.endswith("/admin/login")
    keys = ("email", "password") if admin else ("phone", "pin")
    if not admin:
        async with db.pool.connection() as connection:
            scan = await require_scan(connection, request, data.get("scan"))
        if scan["employee_id"] or ("slug" in data and data["slug"] != scan["slug"]):
            raise Problem(403, RESCAN)
    try:
        credentials = {k: field(data, k, 256, strip=k != "password") for k in keys}
        if not admin:
            credentials["phone"] = phone(credentials)
            credentials["organization_id"] = scan["organization_id"]
    except Problem as exc:
        raise Problem(401, INVALID_LOGIN) from exc
    account = await login(credentials, admin)
    if not account:
        raise Problem(401, INVALID_LOGIN)
    if not admin:
        async with db.pool.connection() as connection:
            fresh = await require_scan(connection, request, scan["nonce"])
            if fresh["organization_id"] != account["organization_id"] or not await db.one(
                connection,
                """UPDATE counter_scans SET employee_id=%s WHERE nonce=%s
                AND employee_id IS NULL AND expires_at>clock_timestamp() RETURNING nonce""",
                (account["id"], scan["nonce"]),
            ):
                raise Problem(403, RESCAN)
    return reply({"role": account["role"]}, **{"Set-Cookie": session_cookie(account)})


router.post("/admin/login")(authenticate)
router.post("/employee/login")(authenticate)


@router.get("/session")
@endpoint()
async def session(request, conn, user, data):
    if not user:
        raise Problem(401, "Please sign in again.")
    return reply({"role": user["role"]})


@router.post("/logout")
@endpoint()
async def logout(request, conn, user, data):
    if user:
        await conn.execute(
            "UPDATE users SET session_version=session_version+1 WHERE id=%s", (user["id"],)
        )
    return reply({"ok": True}, **{"Set-Cookie": session_cookie()})
