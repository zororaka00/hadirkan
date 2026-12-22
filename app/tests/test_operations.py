"""End to end checks against a disposable schema."""

import asyncio
import base64
import json
from datetime import datetime
from datetime import time as clock
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook
from PIL import Image
from test_app import ADMIN, API, EMP, MANAGER, login

import db
from config import Settings, settings
from scripts.reset_password import reset
from security import auth, throttle
from services.attendance_service import lateness
from services.retention import purge
from services.storage_service import backend


def test_session_and_request_guards(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    assert c.get("/health").json() == {"status": "ok"}
    for header in [{"HX-Request": "true"}, {"X-Dashboard": "1"}]:
        result = c.get("/admin/dashboard", headers=header)
        assert result.status_code == 401
        assert result.headers.get("hx-redirect").startswith("/admin/login?next=")
    result = c.get("/admin/history", headers=admin, query_params={"from": "no"})
    assert result.status_code == 400 and result.headers.get("content-type").startswith("text/html")
    assert 'class="phone"' in result.text and 'class="button primary mt-4"' in result.text
    assert 'href="/admin/dashboard"' in result.text and "logo-mark.png?v=" in result.text
    assert "script-src 'self'" in result.headers.get("content-security-policy")
    assert result.headers.get("strict-transport-security") and result.headers.get("x-request-id")
    from security.dependencies import asset

    css_url = asset("css/app.css")
    path, ver = css_url.split("?v=", 1)
    cached = c.get(path, query_params={"v": ver})
    assert cached.status_code == 200
    assert cached.headers.get("x-content-type-options") == "nosniff"
    assert cached.headers.get("cache-control") == "public, max-age=31536000, immutable"
    unversioned = c.get(path)
    assert unversioned.status_code == 200
    assert unversioned.headers.get("cache-control") == "public, max-age=3600"
    assert c.get("/static/../config.py").status_code == 404
    c.same_origin = False
    assert c.post("/api/auth/logout", headers=admin).status_code == 403
    assert c.post("/api/auth/logout", headers={**admin, "Sec-Fetch-Site": "same-origin"}).ok
    assert c.post("/api/auth/admin/login", json_data=ADMIN).status_code == 403
    assert (
        c.post(
            "/api/auth/admin/login",
            json_data=ADMIN,
            headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"},
        ).status_code
        == 403
    )
    for _ in range(181):
        result = c.get("/api/auth/session")
    assert result.status_code == 429
    assert c.get("/health").ok


def test_ip_limits_only_trust_configured_proxy(empty_portal, monkeypatch):
    req = SimpleNamespace(ip_addr="10.0.0.1", url=SimpleNamespace(path="/api/setup"), headers={})
    for i in range(20):
        req.headers["x-real-ip"] = f"192.0.2.{i}"
        assert throttle.allow(req)
    assert not throttle.allow(req)
    monkeypatch.setattr(settings(), "trusted_proxies", "10.0.0.1")
    assert throttle.allow(req)
    # IPv4-mapped IPv6 proxy peers match IPv4 trusted proxy entries.
    mapped = SimpleNamespace(
        ip_addr="::ffff:10.0.0.1",
        url=SimpleNamespace(path="/api/setup"),
        headers={"x-real-ip": "::ffff:198.51.100.7"},
    )
    assert throttle.allow(mapped)
    req.url.path = "/api/devices/heartbeat"
    for _ in range(180):
        assert throttle.allow(req)
    assert not throttle.allow(req)


def test_origin_and_dst(empty_portal, caplog):
    for origin in (
        "ftp://example.org",
        "http://",
        "https://host/foo",
        "https://user@host",
        "https://ex ample.org",
    ):
        with pytest.raises(ValueError):
            Settings(public_origin=origin)
    Settings(public_origin="http://example.test")
    assert "needs HTTPS" in caplog.text
    Settings(public_origin="https://192.168.1.10")
    assert "WebAuthn passkeys" in caplog.text
    zone = ZoneInfo("America/New_York")
    shift = {"start_time": clock(1), "end_time": clock(8), "late_tolerance_min": 0}
    assert lateness(datetime(2026, 3, 8, 3, 10, tzinfo=zone), shift) == 70
    assert lateness(datetime(2026, 11, 1, 2, 10, tzinfo=zone), shift) == 130


def test_profile_recovery_and_audit(delegated):
    c, conn, owner, _, _ = delegated
    for initial in (MANAGER, ADMIN):
        headers = login(c, initial)
        assert "My Account" in c.get("/admin/account", headers=headers).text
        if initial == MANAGER:
            assert c.get("/admin/audit", headers=headers).status_code == 403
        body = {
            "name": "New Name",
            "email": "new" + initial["email"],
            "current_password": "wrong",
            "password": "changed-password",
            "confirm_password": "changed-password",
        }
        url = API + "account"
        assert c.patch(url, json_data=body, headers=headers).status_code == 400
        body["current_password"] = initial["password"]
        assert (
            c.patch(url, json_data={**body, "role": "SUPER_ADMIN"}, headers=headers).status_code
            == 400
        )
        result = c.patch(url, json_data=body, headers=headers)
        assert result.ok
        assert c.get("/api/auth/session", headers=headers).status_code == 401
        renewed = {"Cookie": result.headers.get("set-cookie").split(";")[0]}
        assert "New Name" in c.get("/admin/account", headers=renewed).text
        new = login(c, {"email": body["email"], "password": body["password"]})
        reset(conn, body["email"], "another-password", "another-password")
        assert c.get("/api/auth/session", headers=new).status_code == 401
        login(c, {"email": body["email"], "password": "another-password"})
    assert (
        conn.execute("SELECT count(*) FROM audit_logs WHERE action='account.recovery'").fetchone()[
            0
        ]
        == 2
    )
    assert "changed-password" not in str(conn.execute("SELECT * FROM audit_logs").fetchall())


def test_archive_and_restore(delegated):
    c, conn, owner, manager_id, (home, east, west) = delegated
    url = API + "branches/"
    manager = login(c, MANAGER)
    staff = login(c, EMP)
    close = {"archived": True}
    other = login(c, {**ADMIN, "email": "second@example.test"})
    assert c.patch(url + east, headers=manager, json_data=close).status_code == 403
    assert c.patch(url + east, headers=other, json_data=close).status_code == 404
    assert c.patch(url + east, headers=owner, json_data=close).ok
    assert c.get("/api/auth/session", headers=manager).status_code == 401
    manager = login(c, MANAGER)
    assert [r["id"] for r in c.get(API + "branches", headers=manager).json()] == [west]
    assert (
        c.get("/admin/dashboard", headers=owner, query_params={"branch": east}).status_code == 404
    )
    assert "Archived" in c.get("/admin/admins", headers=owner).text
    admin_url = API + "admins/" + manager_id
    assert c.patch(
        admin_url, headers=owner, json_data={"branch_ids": [east, west], "name": "Manager"}
    ).ok
    assert c.patch(url + home, headers=owner, json_data=close).ok
    assert (
        c.patch(admin_url, headers=owner, json_data={"branch_ids": [home, west]}).status_code == 404
    )
    assert c.get("/api/attendance/me", headers=staff).status_code == 401
    assert c.post("/api/auth/employee/login", json_data=EMP).status_code == 403
    assert c.patch(url + west, headers=owner, json_data=close).status_code == 409
    assert "Restore" in c.get("/admin/branches", headers=owner).text
    assert c.patch(url + home, headers=owner, json_data={"archived": False}).ok
    assert c.get("/api/attendance/me", headers=staff).status_code == 401
    login(c, EMP)
    assert c.patch(url + east, headers=owner, json_data={"archived": False}).ok
    manager = login(c, MANAGER)
    assert {b["id"] for b in c.get(API + "branches", headers=manager).json()} == {east, west}
    assert "Branch · Restore" in c.get("/admin/audit", headers=owner).text


def test_history_correction_reports_retention(portal):
    c, conn = portal
    owner = login(c, ADMIN)
    foreign = login(c, {**ADMIN, "email": "second@example.test"})
    check_in, person, device = (
        conn.execute("""INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,selfie_key,token_window,late_minutes,is_late)
        SELECT u.organization_id,u.id,d.id,'CHECK_IN','2025-01-31T22:00Z','sample.jpg',42,15,true
        FROM users u JOIN devices d ON u.organization_id=d.organization_id WHERE u.role='EMPLOYEE'
        RETURNING id,user_id,device_id""").fetchone()
    )
    run = c._loop.run_until_complete
    run(backend("local").put("sample.jpg", b"photo", "image/jpeg"))
    url = API + "history"
    filters = {
        "from": "2025-01-31",
        "to": "2025-02-01",
        "employee": str(person),
        "device": str(device),
        "status": "late",
    }
    query = {"headers": owner, "query_params": filters}
    result = c.get(url, **query)
    assert result.ok, result.text
    assert result.json()["records"][0]["incomplete"]
    assert c.get(url, headers=foreign, query_params=filters).json()["total"] == 0
    assert "Add Clock Out" in c.get("/admin/history", **query).text
    photo = API + "selfies/" + str(check_in)
    assert c.get(photo, headers=owner).content == b"photo"
    assert c.get(photo, headers=foreign).status_code == 404
    monthly = API + "reports/monthly"

    def report(fmt="json"):
        return c.get(monthly, headers=owner, query_params={"month": "2025-01", "format": fmt})

    assert report().json()[0]["incomplete_shifts"] == 1
    assert "Incomplete shifts" in report("csv").text
    assert load_workbook(BytesIO(report("xlsx").content)).active["G2"].value == 1
    path = url + "/" + str(check_in) + "/checkout"
    data = {"reason": "Missed clock out", "checkout": "2025-02-01T06:00"}
    assert c.post(path, headers=foreign, json_data=data).status_code == 404
    for changes in (
        {"reason": "  "},
        {"checkout": "2025-02-02T06:00"},
        {"checkout": "2025-01-31T21:00"},
    ):
        assert c.post(path, headers=owner, json_data={**data, **changes}).status_code == 400
    saved = c.post(path, headers=owner, json_data=data)
    assert saved.status_code == 201 and saved.json()["manual_entry"]
    assert c.post(path, headers=owner, json_data=data).status_code == 409
    assert c.get(API + "selfies/" + saved.json()["id"], headers=owner).status_code == 404
    assert report().json()[0]["incomplete_shifts"] == 0
    assert report().json()[0]["worked_hours"] == 8
    filters.update(status="manual")
    assert "Missed clock out" in c.get("/admin/history", **query).text
    filters.update(to="2025-01-31", status="incomplete")
    assert c.get(url, **query).json()["total"] == 0
    conn.execute("UPDATE users SET is_active=false WHERE id=%s", (person,))
    assert report().json()[0]["status"] == "Inactive"
    assert c.get(monthly, headers=owner, query_params={"month": "2025-03"}).json() == []
    assert run(purge(30)) == (1, 0)
    assert c.get(photo, headers=owner).ok
    with patch.object(backend("local"), "delete", side_effect=OSError):
        assert run(purge(30, apply=True)) == (0, 1)
    assert run(purge(30, apply=True)) == (1, 0)
    assert run(purge(30, apply=True)) == (0, 0)
    assert c.get(photo, headers=owner).status_code == 404
    assert report().json()[0]["worked_hours"] == 8


def test_history_pagination_and_assets(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    conn.execute("""INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,selfie_key,token_window)
        SELECT u.organization_id,u.id,d.id,'CHECK_IN','2025-01-01T00:00Z'::timestamptz+interval '1 second'*n,'sample.jpg',n
        FROM users u JOIN devices d ON u.organization_id=d.organization_id CROSS JOIN generate_series(1,511) AS n WHERE u.role='EMPLOYEE'""")
    url = API + "history"
    filters = {"from": "2025-01-01", "to": "2025-01-31"}
    assert len(c.get(url, headers=admin, query_params=filters).json()["records"]) == 10
    results = c.get(url, headers=admin, query_params={**filters, "page": "6", "size": "100"}).json()
    assert results["total"] == 511 and len(results["records"]) == 11
    for param in ({"page": "0"}, {"size": "9999"}, {"to": "2024-01-01"}, {"status": "bad"}):
        assert c.get(url, headers=admin, query_params={**filters, **param}).status_code == 400
    staff = login(c, {**EMP, "phone": " 55 5-01 00 "})
    html = staff.attendance.text
    assert "core.js?v=" in html and "camera.js?v=" in html
    assert all(key not in html for key in ("admin.js", "alpine.js", "htmx.js"))
    assert c.post(
        API + "employees",
        headers=admin,
        json_data={"name": "Test", "phone": " 123-45 67", "pin": "012345"},
    ).ok
    assert "1234567" in c.get(API + "employees", headers=admin).text


def test_busy_pool_and_slow_upload(portal, monkeypatch):
    c, conn = portal
    conn.execute("UPDATE organizations SET selfie_required=true")
    staff = login(c, EMP)
    image = BytesIO()
    Image.new("RGB", (10, 10)).save(image, "JPEG")
    payload = {
        "token": staff.token,
        "scan": staff.scan,
        "selfie_base64": base64.b64encode(image.getvalue()).decode(),
    }

    async def post(path, body, headers):
        route, _ = c._http_routes["POST"].match(path)
        req = c._build_request(
            "POST",
            path,
            body=json.dumps(body),
            headers={
                "Origin": settings().public_origin,
                "Content-Type": "application/json",
                **headers,
            },
        )
        return (await route.handler(req)).status_code

    async def exercise():
        await db.pool.resize(1, 2)
        waiting = asyncio.Event()
        release = asyncio.Event()
        count = 0

        async def pause(*args):
            nonlocal count
            count += 1
            if count == 15:
                waiting.set()
            await release.wait()
            return True

        async def probe():
            async with db.pool.connection(timeout=1) as connection, connection.transaction():
                await connection.execute("SET LOCAL lock_timeout='500ms'")
                await connection.execute("UPDATE devices SET last_seen_at=now()")

        monkeypatch.setattr(auth, "password_matches", pause)
        group = asyncio.gather(*(post("/api/auth/admin/login", ADMIN, {}) for _ in range(15)))
        try:
            await asyncio.wait_for(waiting.wait(), 5)
            await probe()
        finally:
            release.set()
        assert await group == [200] * 15
        waiting.clear()
        release.clear()

        async def slow(*args):
            waiting.set()
            await release.wait()

        store = AsyncMock()
        store.put.side_effect = slow
        store.delete.side_effect = OSError("Cleanup unavailable")
        monkeypatch.setattr(settings(), "storage_driver", "s3")
        with patch("services.attendance_service.backend", return_value=store):
            submit = asyncio.create_task(post("/api/attendance/submit", payload, staff))
            try:
                await asyncio.wait_for(waiting.wait(), 5)
                assert db.pool.get_stats()["pool_available"] == db.pool.get_stats()["pool_size"]
                await probe()
                conn.execute("UPDATE devices SET is_active=false")
            finally:
                release.set()
            assert await submit == 409
            store.delete.assert_awaited_once()

    c._loop.run_until_complete(asyncio.wait_for(exercise(), 15))


def test_settings_removal_and_redacted_errors(portal, caplog):
    c, conn = portal
    owner = login(c, ADMIN)
    path = API + "settings"
    assert c.patch(
        path,
        headers=owner,
        json_data={
            "telegram_bot_token": "123:sample",
            "telegram_chat_id": "123",
            "telegram_notify_enabled": True,
        },
    ).ok
    page = c.get("/admin/settings", headers=owner)
    assert "Remove Token" in page.text and "123:sample" not in page.text
    assert c.patch(
        path,
        headers=owner,
        json_data={"telegram_bot_token": None, "telegram_notify_enabled": False},
    ).ok
    # No-op settings submissions must not create duplicate audit log entries.
    assert c.patch(path, headers=owner, json_data={"telegram_notify_enabled": False}).ok
    assert "Remove Token" not in c.get("/admin/settings", headers=owner).text
    audit = c.get(
        "/admin/audit", headers=owner, query_params={"action": "settings.update", "size": "10"}
    )
    assert audit.text.count("<tr data-row>") == 2
    assert (
        "No recorded activity"
        in c.get("/admin/audit", headers=owner, query_params={"search": "no such person"}).text
    )
    assert (
        "Main Street Branch"
        in c.get(
            "/admin/audit", headers=owner, query_params={"search": "Main+Street%20Branch"}
        ).text
    )
    assert c.get("/admin/audit", headers=owner, query_params={"size": "0"}).status_code == 400
    assert conn.execute(
        "SELECT telegram_bot_token_enc,telegram_notify_enabled FROM organizations WHERE slug='main-street'"
    ).fetchone() == (None, False)
    assert (
        c.post(
            API + "shifts",
            headers=owner,
            json_data={
                "name": "Test",
                "start_time": "08:00",
                "end_time": "18:00",
                "late_tolerance_min": None,
            },
        ).status_code
        == 400
    )
    for bad_tol in (True, -1, "1.5", "abc"):
        assert (
            c.post(
                API + "shifts",
                headers=owner,
                json_data={
                    "name": "BadTol",
                    "start_time": "08:00",
                    "end_time": "16:00",
                    "late_tolerance_min": bad_tol,
                },
            ).status_code
            == 400
        )
    # Deleting a device with attendance history returns a specific 409 message.
    dev_id = conn.execute("SELECT id FROM devices WHERE device_code='DEMO-01'").fetchone()[0]
    conn.execute(
        """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,token_window)
        SELECT u.organization_id,u.id,%s,'CHECK_IN',now(),999 FROM users u WHERE u.role='EMPLOYEE'""",
        (dev_id,),
    )
    del_dev = c.delete(API + "devices/" + str(dev_id), headers=owner)
    assert del_dev.status_code == 409
    assert "attendance history" in del_dev.json()["error"].lower()
    private = "for-log-test-only"
    with patch("routers.pages.search", side_effect=RuntimeError(private)):
        response = c.get("/admin/history", headers=owner)
    assert response.status_code == 503
    request_id = response.headers.get("x-request-id")
    assert request_id and request_id in caplog.text and request_id in response.text
    assert "Traceback" in caplog.text and private not in caplog.text + response.text
