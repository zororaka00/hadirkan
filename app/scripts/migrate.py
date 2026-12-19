"""Run paired SQL migrations. Run from app/."""

import argparse
import os
import re
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def migrations():
    files = sorted((ROOT / "migrations").glob("*.up.sql"))
    names = [path.name.removesuffix(".up.sql") for path in files]
    if not files or any(not re.fullmatch(rf"{i:04}_\w+", name) for i, name in enumerate(names, 1)):
        raise ValueError("Migration numbers must be consecutive from 0001")
    if set((ROOT / "migrations").glob("*.down.sql")) != {
        ROOT / "migrations" / f"{name}.down.sql" for name in names
    }:
        raise ValueError("Up and down migrations must be paired")
    return names


def migrate(conn, command, steps=1):
    if command not in ("up", "down", "status") or steps < 1:
        raise ValueError("Invalid migration command or step count")
    names = migrations()
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(72139512)")
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(255) PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        done = [
            row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        if names[: len(done)] != done:
            raise RuntimeError("Database migration history differs from this checkout")
        if command == "status":
            for name in names:
                print(name, "APPLIED" if name in done else "PENDING")
            return
        selected = names[len(done) :] if command == "up" else list(reversed(done[-steps:]))
        for name in selected:
            with conn.transaction():
                conn.execute(
                    (ROOT / "migrations" / f"{name}.{command}.sql").read_text(encoding="utf-8")
                )
                if command == "up":
                    conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (name,))
                else:
                    conn.execute("DELETE FROM schema_migrations WHERE version=%s", (name,))
                print(command, name)


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="command", required=True)
    actions.add_parser("up")
    actions.add_parser("status")
    options = actions.add_parser("down").add_mutually_exclusive_group()
    options.add_argument("--steps", type=int, default=1)
    options.add_argument("--all", action="store_true")
    args = parser.parse_args()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        migrate(
            conn,
            args.command,
            len(migrations()) if getattr(args, "all", False) else getattr(args, "steps", 1),
        )
