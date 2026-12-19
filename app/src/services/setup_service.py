"""Shared workspace provisioning for the website and the command line."""

import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from argon2 import PasswordHasher

hasher = PasswordHasher()
# Serialize setup with the migration runner as well as other provisioning requests.
PROVISION_LOCK = "SELECT pg_advisory_xact_lock(72139512)"
MIGRATIONS = sorted(
    p.name.removesuffix(".up.sql")
    for p in (Path(__file__).resolve().parents[2] / "migrations").glob("*.up.sql")
)


class MigrationRequired(Exception):
    pass


async def needs_setup(conn):
    cursor = await conn.execute("""
        SELECT NOT EXISTS (SELECT 1 FROM users WHERE role='ADMIN') AS required,
               ARRAY(SELECT version FROM schema_migrations ORDER BY version) AS versions
    """)
    row = await cursor.fetchone()
    if row["versions"] != MIGRATIONS:
        raise MigrationRequired
    return row["required"]


def workspace_details(name, slug, email, password, timezone):
    if any(not isinstance(v, str) or "\0" in v for v in (name, slug, email, password, timezone)):
        raise ValueError("Fill in all workspace and owner details.")
    name, slug, email, timezone = name.strip(), slug.strip(), email.strip(), timezone.strip()
    if not 1 <= len(name) <= 150:
        raise ValueError("Use a workspace name with 1 to 150 characters.")
    if not re.fullmatch("[a-z0-9-]{1,100}", slug):
        raise ValueError("Use 1 to 100 lowercase letters, numbers or hyphens for the slug.")
    if len(email) > 255 or not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise ValueError("Provide a valid owner email.")
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password with 12 to 256 characters.")
    if len(timezone) > 64:
        raise ValueError("Choose a valid IANA time zone.")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose a valid IANA time zone.") from exc
    return name, slug, timezone, email, hasher.hash(password)


def create_workspace(conn, details):
    """Return the psycopg execution result, awaitable on an async connection."""
    return conn.execute(
        """WITH workspace AS (
            INSERT INTO organizations(name,slug,timezone) VALUES(%s,%s,%s)
            ON CONFLICT (slug) DO NOTHING RETURNING id
        )
        INSERT INTO users(organization_id,role,name,email,phone,password_hash)
        SELECT id,'ADMIN','Workspace owner',%s,'admin',%s FROM workspace
        RETURNING organization_id,id,role,session_version""",
        details,
    )
