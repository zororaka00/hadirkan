"""Run web tests against a fresh, isolated PostgreSQL schema."""

import os
from uuid import uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet
from psycopg import sql
from psycopg.conninfo import make_conninfo

from scripts.migrate import migrate


@pytest.fixture
def empty_portal(tmp_path, monkeypatch):
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("Set TEST_DATABASE_URL to a disposable database")
    from robyn.testing import TestClient

    import db
    from config import settings
    from main import app

    schema = "test_" + uuid4().hex
    dsn = os.environ["TEST_DATABASE_URL"]
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        try:
            migrate(conn, "up")
            monkeypatch.setenv("PUBLIC_ORIGIN", "https://attendance.test")
            monkeypatch.setenv("SETUP_TOKEN", "")
            monkeypatch.setenv(
                "DATABASE_URL", make_conninfo(dsn, options="-csearch_path=" + schema)
            )
            monkeypatch.setenv("JWT_SECRET", "t" * 48)
            monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
            monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
            monkeypatch.setenv("STORAGE_DRIVER", "local")
            from services.storage_service import backend

            backend.cache_clear()
            settings.cache_clear()
            client = TestClient(app)
            client._loop.run_until_complete(db.start())
            try:
                yield client, conn
            finally:
                client._loop.run_until_complete(db.stop())
                client._loop.close()
                settings.cache_clear()
                backend.cache_clear()
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
