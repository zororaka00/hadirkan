"""One-time owner registration. The browser must send the configured origin."""

import asyncio
import hmac

from robyn import SubRouter

from config import settings
from security.auth import session_cookie
from security.dependencies import Problem, endpoint, reply
from services.setup_service import PROVISION_LOCK, create_workspace, needs_setup, workspace_details

router = SubRouter()


@router.post("/api/setup")
@endpoint()
async def setup(request, conn, user, data):
    async with conn.transaction():
        await conn.execute(PROVISION_LOCK)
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
            raise Problem(400, "Passwords do not match.")
        try:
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
        cursor = await create_workspace(conn, details)
        owner = await cursor.fetchone()
        if not owner:
            raise Problem(409, "This workspace slug is already in use.")
        cookie = session_cookie(owner)
    return reply({"role": owner["role"]}, 201, **{"Set-Cookie": cookie})
