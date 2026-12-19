"""Exercise real routes against disposable tenant data in a separate schema."""

import base64
import os
import time
from datetime import datetime
from datetime import time as wall
from io import BytesIO
from uuid import uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet
from PIL import Image
from psycopg import sql
from psycopg.conninfo import make_conninfo

from scripts.migrate import migrate
from scripts.seed import seed
from security.totp import heartbeat_signature, token_for_window
from services.attendance_service import lateness
from services.report_service import export

DEVICE_KEY = "a" * 32
EMP = {"slug": "main-street", "phone": "5550100", "pin": "012345"}
ADMIN = {"email": "admin@example.test", "password": "demo-password"}
API = "/api/admin/"


@pytest.fixture
def portal(tmp_path, monkeypatch):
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
            seed(conn, ADMIN["password"], EMP["pin"], DEVICE_KEY)
            seed(conn, ADMIN["password"], None, None, slug="second", email="second@example.test")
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


def login(client, data):
    kind = "admin" if "email" in data else "employee"
    response = client.post(f"/api/auth/{kind}/login", json_data=data)
    assert response.status_code == 200, response.text
    cookie = response.headers.get("set-cookie")
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Lax" in cookie
    return {"Cookie": cookie.split(";")[0]}


def test_pages_and_roles(portal):
    c, _ = portal
    assert c.get("/api/attendance/me").status_code == 401
    assert "123456" in c.get("/attendance", query_params={"t": "123456"}).headers.get("location")
    employee = login(c, EMP)
    assert c.get(API + "devices", headers=employee).status_code == 403
    assert "Clock In Now" in c.get("/attendance", headers=employee).text
    admin = login(c, ADMIN)
    for page in ("employees", "settings", "dashboard", "devices", "reports"):
        response = c.get("/admin/" + page, headers=admin)
        assert response.status_code == 200 and "Hadirkan" in response.text, (
            page,
            response.text[:120],
        )
    assert c.post("/api/auth/logout", headers=employee).ok
    assert c.get("/api/attendance/me", headers=employee).status_code == 401


def test_attendance(portal):
    c, conn = portal
    employee = login(c, EMP)
    admin = login(c, ADMIN)
    second = login(c, {**ADMIN, "email": "second@example.test"})
    output = BytesIO()
    Image.new("RGB", (120, 120), "green").save(output, "JPEG")
    window = int(time.time()) // 30
    data = {
        "token": token_for_window(DEVICE_KEY, window),
        "selfie_base64": base64.b64encode(output.getvalue()).decode(),
    }
    path = "/api/attendance/submit"
    assert (
        c.post(path, json_data={**data, "selfie_base64": "abc"}, headers=employee).status_code
        == 400
    )
    first = c.post(path, json_data=data, headers=employee)
    assert first.status_code == 201, first.text
    assert first.json()["type"] == "CHECK_IN"
    assert "Max-Age=7776000" in first.headers.get("set-cookie")
    assert c.post(path, json_data=data, headers=employee).status_code == 409
    url = API + "selfies/" + first.json()["id"]
    assert c.get(url, headers=second).status_code == 404
    assert c.get(url, headers=admin).content == output.getvalue()
    assert len(c.get("/api/attendance/me", headers=employee).json()) == 1
    assert "Clock Out Now" in c.get("/attendance", headers=employee).text
    conn.execute(
        "UPDATE attendances SET token_window=token_window-1, recorded_at=now()-interval '8 hours'"
    )
    data["token"] = token_for_window(DEVICE_KEY, int(time.time()) // 30)
    assert c.post(path, json_data=data, headers=employee).json()["type"] == "CHECK_OUT"
    month = conn.execute(
        "SELECT to_char(min(recorded_at) AT TIME ZONE 'UTC','YYYY-MM') FROM attendances"
    ).fetchone()[0]
    for fmt in ("json", "xlsx", "csv"):
        res = c.get(
            API + "reports/monthly", query_params={"month": month, "format": fmt}, headers=admin
        )
        assert res.ok, res.text[:150]
        if fmt == "json":
            assert res.json()[0]["worked_hours"] == 8
        else:
            assert res.content.startswith(b"PK" if fmt == "xlsx" else b"\xef\xbb\xbf")


def test_device_and_crud(portal):
    c, _ = portal
    admin = login(c, ADMIN)
    stamp = int(time.time())
    ip = "192.168.1.42"
    headers = {
        "X-Timestamp": str(stamp),
        "X-Signature": heartbeat_signature(DEVICE_KEY, "DEMO-01", ip, stamp),
    }
    body = {"device_code": "DEMO-01", "local_ip": ip}
    url = "/api/devices/heartbeat"
    assert c.post(url, json_data=body).status_code == 401
    assert c.post(url, json_data=body, headers=headers).ok
    assert c.post(url, json_data=body, headers=headers).status_code == 409
    row = c.get(API + "devices", headers=admin).json()[0]
    assert "secret_key" not in row and row["online"] and row["local_ip"] == ip
    assert b"<svg" in c.get(API + "devices/" + row["id"] + "/qr.svg", headers=admin).content
    for resource, extra in (
        ("shifts", {"start_time": "23:00", "end_time": "07:00"}),
        ("employees", {"phone": "123456", "pin": "123456"}),
        ("devices", {}),
    ):
        response = c.post(API + resource, json_data={"name": "Test", **extra}, headers=admin)
        assert response.status_code == 201, response.text
        path = API + resource + "/" + response.json()["id"]
        assert c.patch(path, json_data={"name": "Updated"}, headers=admin).ok
        if resource == "devices":
            assert (
                c.post(path + "/rotate-secret", headers=admin).json()["secret_key"]
                != response.json()["secret_key"]
            )
        assert c.delete(path, headers=admin).ok


def test_settings_and_lockout(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    data = {
        "telegram_bot_token": "123:fake",
        "telegram_chat_id": "-100",
        "timezone": "Asia/Jakarta",
    }
    assert c.patch(API + "settings", json_data=data, headers=admin).ok
    assert "123:fake" not in c.get("/admin/settings", headers=admin).text
    assert (
        conn.execute(
            "SELECT telegram_bot_token_enc FROM organizations WHERE slug='main-street'"
        ).fetchone()[0]
        != "123:fake"
    )
    for _ in range(5):
        assert (
            c.post("/api/auth/employee/login", json_data={**EMP, "pin": "999999"}).status_code
            == 401
        )
    assert c.post("/api/auth/employee/login", json_data=EMP).status_code == 401


def test_bad_image_rate_limit(portal):
    client, conn = portal
    user = login(client, EMP)
    data = {"token": "100000", "selfie_base64": "QUJD"}
    for _ in range(12):
        assert (
            client.post("/api/attendance/submit", json_data=data, headers=user).status_code == 400
        )
    conn.execute("UPDATE submission_limits SET attempts=12,minute=date_trunc('minute',now())")
    assert client.post("/api/attendance/submit", json_data=data, headers=user).status_code == 429
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 0


def test_rollback_and_backend_switch(portal, monkeypatch):
    from unittest.mock import AsyncMock, patch

    from config import settings
    from services.storage_service import LocalStorage

    client, conn = portal
    admin = login(client, ADMIN)
    employee = login(client, EMP)
    output = BytesIO()
    Image.new("RGB", (200, 200), "blue").save(output, "WEBP")
    data = {
        "token": token_for_window(DEVICE_KEY, int(time.time()) // 30),
        "selfie_base64": base64.b64encode(output.getvalue()).decode(),
    }
    with patch.object(LocalStorage, "put", side_effect=OSError("Disk full")):
        assert (
            client.post("/api/attendance/submit", headers=employee, json_data=data).status_code
            == 503
        )
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 0
    response = client.post("/api/attendance/submit", headers=employee, json_data=data)
    assert response.status_code == 201
    path = API + "selfies/" + response.json()["id"]
    monkeypatch.setattr(settings(), "storage_driver", "s3")
    assert client.get(path, headers=admin).content == output.getvalue()
    conn.execute("UPDATE attendances SET selfie_storage='s3'")
    monkeypatch.setattr(settings(), "storage_driver", "local")
    with patch("routers.api_admin.backend") as select:
        select.return_value.presign = AsyncMock(return_value="https://example.test/private")
        select.return_value.get = AsyncMock(return_value=output.getvalue())
        monkeypatch.setattr(settings(), "s3_serve_mode", "presigned")
        redirect = client.get(path, headers=admin)
        assert (
            redirect.status_code == 302
            and redirect.headers.get("location") == "https://example.test/private"
        )
        select.assert_called_with("s3")
        monkeypatch.setattr(settings(), "s3_serve_mode", "proxy")
        assert client.get(path, headers=admin).content == output.getvalue()


def test_pin_and_tenant_boundaries(portal):
    c, _ = portal
    admin = login(c, ADMIN)
    employee = login(c, EMP)
    other = login(c, {**ADMIN, "email": "second@example.test"})
    row = c.get(API + "employees", headers=admin).json()[0]
    path = API + "employees/" + row["id"]
    assert c.patch(path, json_data={"name": "Different"}, headers=other).status_code == 404
    assert (
        c.patch(
            path,
            json_data={"name": "Different"},
            headers={**admin, "Origin": "https://unrelated.test"},
        ).status_code
        == 403
    )
    assert c.patch(path, json_data={"pin": "123456"}, headers=admin).ok
    assert c.get("/api/attendance/me", headers=employee).status_code == 401
    renewed = login(c, {**EMP, "pin": "123456"})
    assert c.get("/api/attendance/me", headers=renewed).status_code == 200


def test_overnight_lateness():
    shift = {"start_time": wall(22), "end_time": wall(6), "late_tolerance_min": 10}
    assert lateness(datetime(2026, 12, 19, 22, 10), shift) == 0
    assert lateness(datetime(2026, 12, 20, 0, 5), shift) == 125


def test_formula_escape():
    data = [
        dict(
            name="=2+2",
            phone="+12345",
            attendance_days=0,
            late_count=0,
            late_minutes=0,
            worked_hours=0,
        )
    ]
    assert b"'=2+2,'+12345" in export(data, "csv")[0]
