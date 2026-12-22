import asyncio
from datetime import UTC, datetime, timedelta
from http.cookies import CookieError, SimpleCookie

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

import db
from config import settings
from db import one

hasher = PasswordHasher()
dummy = hasher.hash("invalid-account")
limit = asyncio.Semaphore(4)
COOKIE = "__Host-hadirkan"
ADMIN_ROLES = {"ADMIN", "SUPER_ADMIN"}
EMPLOYEE_SESSION_MINUTES = 30
EMPLOYEE_SESSION_SECONDS = EMPLOYEE_SESSION_MINUTES * 60


def session_cookie(user=None):
    token = ""
    age = 0
    if user:
        cfg = settings()
        age = (
            cfg.admin_session_days * 86400
            if user["role"] in ADMIN_ROLES
            else EMPLOYEE_SESSION_SECONDS
        )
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
    user = await one(
        conn,
        """SELECT u.id,u.name,u.email,u.role,u.organization_id,u.session_version,
        u.pin_login_allowed AND u.passkey_id IS NULL AS reuse_pin_session,
        o.name AS branch_name,o.slug,o.timezone,o.archived_at FROM users u JOIN organizations o ON u.organization_id=o.id
        WHERE u.id=%s AND u.is_active AND u.session_version=%s AND (u.role!='EMPLOYEE' OR o.archived_at IS NULL)""",
        (claims["sub"], claims["v"]),
    )
    if user and user["role"] == "EMPLOYEE":
        # Older releases renewed multi-day cookies on attendance. Require a fresh login.
        issued, expires = claims["iat"], claims["exp"]
        if not isinstance(issued, int) or not isinstance(expires, int):
            return None
        if not 0 < expires - issued <= EMPLOYEE_SESSION_SECONDS:
            return None
        user["session_expires_at"] = datetime.fromtimestamp(expires, UTC)
    return user


async def password_matches(encoded, value):
    try:
        async with limit:
            await asyncio.to_thread(hasher.verify, encoded or dummy, value)
        return bool(encoded)
    except (VerificationError, InvalidHashError):
        return False


async def hash_secret(value):
    async with limit:
        return await asyncio.to_thread(hasher.hash, value)


async def login(data, admin):
    if admin:
        query = """SELECT u.* FROM users u WHERE u.role IN ('ADMIN','SUPER_ADMIN')
        AND lower(u.email)=lower(%s) AND u.is_active AND EXISTS (
            SELECT FROM admin_workspace_access a JOIN organizations o ON o.id=a.organization_id
            WHERE a.admin_id=u.id AND o.archived_at IS NULL)"""
        args = (data["email"],)
    else:
        query = """SELECT u.* FROM users u JOIN organizations o ON o.id=u.organization_id
        WHERE u.role='EMPLOYEE' AND o.id=%s AND o.archived_at IS NULL AND u.phone=%s AND u.is_active
        AND (u.pin_login_allowed OR u.passkey_id IS NULL)"""
        args = (data["organization_id"], data["phone"])
    async with db.pool.connection() as conn:
        user = await one(conn, query, args)
    if user and user["locked_until"] and user["locked_until"] > datetime.now(UTC):
        return None
    key = "password_hash" if admin else "pin_hash"
    encoded = user[key] if user else None
    valid = await password_matches(encoded, data["password" if admin else "pin"])
    if not user:
        return None
    # Recheck identity, credentials and lock under a short row lock. Parallel
    # failures must count individually and cannot overwrite a new password.
    async with db.pool.connection() as conn, conn.transaction():
        fresh = await one(conn, query + " FOR UPDATE OF u", args)
        now = datetime.now(UTC)
        if (
            not fresh
            or fresh["id"] != user["id"]
            or fresh[key] != encoded
            or fresh["session_version"] != user["session_version"]
            or (fresh["locked_until"] and fresh["locked_until"] > now)
        ):
            return None
        count = 0 if valid else fresh["failed_login_attempts"] + 1
        await conn.execute(
            "UPDATE users SET failed_login_attempts=%s, locked_until=%s WHERE id=%s",
            (count % 5, now + timedelta(minutes=15) if count >= 5 else None, fresh["id"]),
        )
        return fresh if valid else None
