"""Provision a demo workspace once, or bootstrap a real administrator."""

import argparse
import os
import secrets
import sys
from getpass import getpass
from pathlib import Path

import psycopg
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from services.setup_service import PROVISION_LOCK, create_workspace, hasher, workspace_details


def seed(
    conn,
    password,
    pin,
    key,
    name="Main Street Branch",
    slug="main-street",
    email="admin@example.test",
    timezone="UTC",
    owner_name="Workspace owner",
):
    details = workspace_details(name, slug, email, password, timezone)
    with conn.transaction():
        conn.execute(PROVISION_LOCK)
        owner = create_workspace(conn, details, owner_name).fetchone()
        if not owner:
            return False
        org_id = owner[0]
        if pin is not None:
            shift = conn.execute(
                """INSERT INTO shifts(organization_id,name,start_time,end_time)
                VALUES(%s,'Day','08:00','16:00'),(%s,'Night','22:00','06:00') RETURNING id""",
                (org_id, org_id),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO users(organization_id,shift_id,role,name,phone,pin_hash)
                VALUES(%s,%s,'EMPLOYEE','Alex Rivera','5550100',%s)""",
                (org_id, shift, hasher.hash(pin)),
            )
            conn.execute(
                """INSERT INTO devices(organization_id,name,device_code,secret_key,local_ip)
                VALUES(%s,'Front counter','DEMO-01',%s,'192.168.1.250')""",
                (org_id, key),
            )
        return True


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", action="store_true", help="Create a workspace without demo data")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        if parser.parse_args().owner:
            password = getpass("Owner password: ")
            confirm = getpass("Confirm owner password: ")
            if password != confirm:
                raise SystemExit("Password does not match.")
            created = seed(
                conn,
                password,
                None,
                None,
                input("Workspace name: ").strip(),
                input("Slug: ").strip(),
                input("Owner email: ").strip(),
                input("Time zone: ").strip(),
                input("Owner name: ").strip() or "Workspace owner",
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
