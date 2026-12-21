import asyncio
from datetime import UTC, datetime, timedelta
from http.cookies import CookieError, SimpleCookie

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from config import settings
from db import one

hasher = PasswordHasher()
dummy = hasher.hash("invalid-account")
limit = asyncio.Semaphore(4)
COOKIE = "__Host-hadirkan"
ADMIN_ROLES = {"ADMIN", "SUPER_ADMIN"}


def session_cookie(user=None):
    token = ""
    age = 0
    if user:
        cfg = settings()
        age = (
            cfg.admin_session_days if user["role"] in ADMIN_ROLES else cfg.employee_session_days
        ) * 86400
        now = datetime.now(UTC)
        token = jwt.encode(
            {
                "sub": str(user["id"]),
                "v": user["session_version"],
                "iat": now,
                "exp": now + timedelta(seconds=age),
            },
            cfg.jwt_secret,
            algorithm="HS256",
        )
    return f"{COOKIE}={token}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age={age}"


async def current(request, conn):
    try:
        cookie = SimpleCookie(request.headers.get("cookie") or "")
        claims = jwt.decode(
            cookie[COOKIE].value,
            settings().jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "iat", "v"]},
        )
    except (KeyError, CookieError, jwt.InvalidTokenError):
        return None
    return await one(
        conn,
        """SELECT u.id,u.name,u.role,u.organization_id,u.session_version,
        o.name AS shop,o.slug,o.timezone FROM users u JOIN organizations o ON u.organization_id=o.id
        WHERE u.id=%s AND u.is_active AND u.session_version=%s""",
        (claims["sub"], claims["v"]),
    )


async def login(conn, data, admin):
    async with limit, conn.transaction():
        if admin:
            user = await one(
                conn,
                """SELECT * FROM users WHERE role IN ('ADMIN','SUPER_ADMIN')
                AND lower(email)=lower(%s) AND is_active FOR UPDATE""",
                (data["email"],),
            )
        else:
            user = await one(
                conn,
                """SELECT u.* FROM users u JOIN organizations o ON o.id=u.organization_id
                WHERE u.role='EMPLOYEE' AND o.slug=%s AND u.phone=%s AND u.is_active FOR UPDATE OF u""",
                (data["slug"], data["phone"]),
            )
        now = datetime.now(UTC)
        if user and user["locked_until"] and user["locked_until"] > now:
            return None
        encoded = user["password_hash" if admin else "pin_hash"] if user else dummy
        try:
            await asyncio.to_thread(
                hasher.verify, encoded or dummy, data["password" if admin else "pin"]
            )
        except (VerificationError, InvalidHashError):
            if user:
                count = user["failed_login_attempts"] + 1
                await conn.execute(
                    """UPDATE users SET failed_login_attempts=%s, locked_until=%s
                    WHERE id=%s""",
                    (count % 5, now + timedelta(minutes=15) if count >= 5 else None, user["id"]),
                )
            return None
        if user and encoded:
            await conn.execute(
                "UPDATE users SET failed_login_attempts=0,locked_until=NULL WHERE id=%s",
                (user["id"],),
            )
            return user
        return None
