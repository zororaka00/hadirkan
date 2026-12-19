"""Provision a demo workspace once, or bootstrap a real administrator."""

import argparse
import os
import re
import secrets
from getpass import getpass
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from argon2 import PasswordHasher
from dotenv import load_dotenv

hasher = PasswordHasher()


def seed(
    conn,
    password,
    pin,
    key,
    name="Main Street Cafe",
    slug="main-street",
    email="admin@example.test",
    timezone="UTC",
):
    ZoneInfo(timezone)
    if not name.strip() or not re.fullmatch("[a-z0-9-]{1,100}", slug):
        raise ValueError("Provide a name and a lowercase slug using letters, numbers or hyphens")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise ValueError("Provide a valid owner email")
    if len(password) < 12:
        raise ValueError("Use at least 12 characters")
    with conn.transaction():
        org = conn.execute(
            """INSERT INTO organizations(name,slug,timezone) VALUES(%s,%s,%s)
            ON CONFLICT (slug) DO NOTHING RETURNING id""",
            (name, slug, timezone),
        ).fetchone()
        if not org:
            return False
        conn.execute(
            """INSERT INTO users(organization_id,role,name,email,phone,password_hash)
                       VALUES(%s,'ADMIN','Workspace owner',%s,'admin',%s)""",
            (org[0], email, hasher.hash(password)),
        )
        if pin is not None:
            shift = conn.execute(
                """INSERT INTO shifts(organization_id,name,start_time,end_time)
                VALUES(%s,'Day','08:00','16:00'),(%s,'Night','22:00','06:00') RETURNING id""",
                (org[0], org[0]),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO users(organization_id,shift_id,role,name,phone,pin_hash)
                VALUES(%s,%s,'EMPLOYEE','Alex Rivera','5550100',%s)""",
                (org[0], shift, hasher.hash(pin)),
            )
            conn.execute(
                """INSERT INTO devices(organization_id,name,device_code,secret_key,local_ip)
                VALUES(%s,'Front counter','DEMO-01',%s,'192.168.1.250')""",
                (org[0], key),
            )
        return True


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", action="store_true", help="Create a workspace without demo data")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        if parser.parse_args().owner:
            created = seed(
                conn,
                getpass("Owner password: "),
                None,
                None,
                input("Workspace name: ").strip(),
                input("Slug: ").strip(),
                input("Owner email: ").strip(),
                input("Time zone: ").strip(),
            )
        else:
            pin = f"{secrets.randbelow(1000000):06}"
            password = secrets.token_urlsafe(18)
            key = secrets.token_hex(16)
            created = seed(conn, password, pin, key)
            if created:
                print("Demo only. Save these one-time setup details privately.")
                print(
                    "admin@example.test", password, "\nmain-street / 5550100", pin, "\nDEMO-01", key
                )
        print("Workspace created." if created else "Workspace already exists. No changes made.")
