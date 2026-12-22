"""Interactive recovery for an existing administrator, without changing access."""

import os
from getpass import getpass
from pathlib import Path

import psycopg
from argon2 import PasswordHasher
from dotenv import load_dotenv


def reset(conn, email, password, confirm):
    if not 12 <= len(password) <= 256 or password != confirm:
        raise ValueError("Use matching passwords with 12 to 256 characters.")
    encoded = PasswordHasher().hash(password)
    with conn.transaction():
        row = conn.execute(
            """UPDATE users SET password_hash=%s,session_version=session_version+1,
            failed_login_attempts=0,locked_until=NULL WHERE lower(email)=lower(%s)
            AND role IN ('ADMIN','SUPER_ADMIN') RETURNING id,organization_id,name,email""",
            (encoded, email.strip()),
        ).fetchone()
        if not row:
            raise ValueError("Administrator not found.")
        conn.execute(
            "INSERT INTO audit_logs(target_id,organization_id,action,detail) VALUES(%s,%s,'account.recovery',%s)",
            (row[0], row[1], f"{row[2]} ({row[3]})"),
        )


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    email = input("Admin email: ")
    password = getpass("New password: ")
    confirm = getpass("Confirm password: ")
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            reset(conn, email, password, confirm)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("Password updated. Previous sessions expired.")
