import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from scripts.migrate import migrate, migrations
from scripts.seed import seed


def test_round_trip(capsys):
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL to an isolated PostgreSQL database")
    schema = sql.Identifier("test_" + uuid4().hex)
    with (
        psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn,
        conn.transaction(force_rollback=True),
    ):
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
        migrate(conn, "up")
        migrate(conn, "status")
        assert "0001_init APPLIED" in capsys.readouterr().out
        assert seed(conn, "sample-password", "000001", "a" * 32)
        assert not seed(conn, "sample-password", "000001", "b" * 32)
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 2
        migrate(conn, "down", len(migrations()))
        assert conn.execute("SELECT to_regclass('users')").fetchone()[0] is None
        migrate(conn, "status")
        assert "0001_init PENDING" in capsys.readouterr().out
        migrate(conn, "up")
        migrate(conn, "up")
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0
