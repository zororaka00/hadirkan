"""One-time owner registration. The browser must send the configured origin."""

import asyncio
import hmac

from robyn import SubRouter

import db
from config import settings
from security.auth import limit, session_cookie
from security.dependencies import Problem, endpoint, field, reply
from services.setup_service import PROVISION_LOCK, create_workspace, needs_setup, workspace_details

router = SubRouter()


@router.post("/api/setup")
@endpoint(detached=True)
async def setup(request, conn, user, data):
    async with db.pool.connection() as conn:
        if not await needs_setup(conn):
            raise Problem(404, "Setup is closed.")
    expected = settings().setup_token
    supplied = data.get("setup_token", "")
    if expected and (
        not isinstance(supplied, str)
        or not hmac.compare_digest(expected.encode(), supplied.encode())
    ):
        raise Problem(403, "Check the setup token.")
    if data.get("password") != data.get("confirm_password"):
        raise Problem(400, "Password does not match.")
    try:
        async with limit:
            details = await asyncio.to_thread(
                workspace_details,
                data.get("name"),
                data.get("slug"),
                data.get("email"),
                data.get("password"),
                data.get("timezone"),
            )
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    owner_name = field(data, "owner_name") if "owner_name" in data else "Workspace owner"
    async with db.pool.connection() as conn, conn.transaction():
        await conn.execute(PROVISION_LOCK)
        if not await needs_setup(conn):
            raise Problem(404, "Setup is closed.")
        cursor = await create_workspace(conn, details, owner_name)
        owner = await cursor.fetchone()
        if not owner:
            raise Problem(409, "This branch code is already in use.")
        cookie = session_cookie(owner)
    return reply({"role": owner["role"]}, 201, **{"Set-Cookie": cookie})
