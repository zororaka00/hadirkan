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


def test_upgrade_keeps_existing_workspaces_separate(empty_portal):
    client, conn = empty_portal
    assert seed(conn, "sample-password", "000001", "a" * 32)
    assert seed(conn, "other-password", None, None, slug="other", email="other@example.test")
    migrate(conn, "down", 9)
    assert conn.execute("SELECT to_regclass('admin_branches')").fetchone()[0] is None
    assert conn.execute("SELECT count(*) FROM users WHERE role='ADMIN'").fetchone()[0] == 2
    from security.auth import session_cookie

    legacy_id, version = conn.execute(
        "SELECT id,session_version FROM users WHERE email='admin@example.test'"
    ).fetchone()
    cookie = session_cookie({"id": legacy_id, "role": "ADMIN", "session_version": version})
    before = conn.execute("SELECT id,organization_id FROM users ORDER BY id").fetchall()
    migrate(conn, "up")
    legacy = {"Cookie": cookie.split(";")[0]}
    assert client.get("/api/auth/session", headers=legacy).json() == {"role": "SUPER_ADMIN"}
    login = client.post(
        "/api/auth/admin/login",
        json_data={"email": "admin@example.test", "password": "sample-password"},
    )
    headers = {"Cookie": login.headers.get("set-cookie").split(";")[0]}
    assert conn.execute("SELECT count(*) FROM users WHERE role='SUPER_ADMIN'").fetchone()[0] == 2
    assert conn.execute("SELECT id,organization_id FROM users ORDER BY id").fetchall() == before
    assert conn.execute("SELECT count(*) FROM admin_branches").fetchone()[0] == 0
    (branch,) = client.get("/api/admin/branches", headers=headers).json()
    assert branch["is_home"] and branch["slug"] == "main-street"
    assert client.get("/api/admin/devices", headers=headers).json()[0]["device_code"] == "DEMO-01"
    assert client.get("/api/admin/employees", headers=headers).json()[0]["phone"] == "5550100"
    created = client.post(
        "/api/admin/branches",
        json_data={"name": "Central", "slug": "central", "timezone": "UTC"},
        headers=headers,
    )
    assert created.status_code == 201
    with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove operations"):
        migrate(conn, "down", 8)
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM audit_logs")
        with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove branch access"):
            migrate(conn, "down", 9)
        migrate(conn, "down", 8)
        assert conn.execute("SELECT count(*) FROM admin_branches").fetchone()[0] == 1
    assert len(client.get("/api/admin/branches", headers=headers).json()) == 2
    assert conn.execute("SELECT count(*) FROM admin_branches").fetchone()[0] == 1
    migrate(conn, "up")
    assert len(client.get("/api/admin/branches", headers=headers).json()) == 2
    assert client.get("/api/auth/session", headers=headers).json() == {"role": "SUPER_ADMIN"}
