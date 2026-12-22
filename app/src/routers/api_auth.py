from robyn import SubRouter

import db
from security import passkeys
from security.auth import login, session_cookie
from security.dependencies import Problem, endpoint, field, phone, reply
from security.scans import RESCAN, require_scan
from services.admin_service import audit

router = SubRouter(prefix="/api/auth")


INVALID_LOGIN = "Check your login info. Five failed attempts lock login for 15 minutes."


async def bind_employee(conn, scan, account):
    if not await db.one(
        conn,
        """UPDATE counter_scans SET employee_id=%s,challenge=NULL,
        enrollment_id=NULL,enrollment_version=NULL WHERE nonce=%s
        AND employee_id IS NULL AND NOT opened AND expires_at>clock_timestamp() RETURNING nonce""",
        (account["id"], scan["nonce"]),
    ):
        raise Problem(403, RESCAN)
    return reply({"role": "EMPLOYEE"}, **{"Set-Cookie": session_cookie(account)})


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
    if admin:
        return reply({"role": account["role"]}, **{"Set-Cookie": session_cookie(account)})
    async with db.pool.connection() as connection, connection.transaction():
        fresh = await require_scan(connection, request, scan["nonce"], lock=True)
        if fresh["organization_id"] != account["organization_id"] or not await db.one(
            connection,
            """SELECT id FROM users WHERE id=%s AND organization_id=%s AND is_active
            AND role='EMPLOYEE' AND session_version=%s FOR SHARE""",
            (account["id"], fresh["organization_id"], account["session_version"]),
        ):
            raise Problem(403, RESCAN)
        if not account["pin_login_allowed"]:
            return reply({"registration": await passkeys.options(connection, fresh, account)}, 202)
        await audit(
            connection, account, "employee.pin_login", account["id"], detail=account["name"]
        )
        return await bind_employee(connection, fresh, account)


router.post("/admin/login")(authenticate)
router.post("/employee/login")(authenticate)


@endpoint()
async def passkey(request, conn, user, data):
    if len(request.body) > 32768:
        raise Problem(413, "Passkey response too large.")
    registering = request.url.path.endswith("/register")
    scan = await passkeys.consume(conn, request, data.get("scan"), registering)
    credential = passkeys.parse_credential(data.get("credential"), registering)
    async with conn.transaction():
        fresh = await require_scan(conn, request, scan["nonce"], lock=True)
        if (
            fresh["employee_id"]
            or fresh["challenge"]
            or fresh["organization_id"] != scan["organization_id"]
        ):
            raise Problem(403, RESCAN)
        account = await passkeys.authenticate(conn, scan, credential)
        return await bind_employee(conn, fresh, account)


@router.post("/employee/passkey/options")
@endpoint()
async def passkey_options(request, conn, user, data):
    scan = await require_scan(conn, request, data.get("scan"))
    if scan["employee_id"] or scan["opened"]:
        raise Problem(403, RESCAN)
    return reply({"options": await passkeys.options(conn, scan)})


router.post("/employee/passkey/register")(passkey)
router.post("/employee/passkey/login")(passkey)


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
