"""Exercise real routes against disposable tenant data in a separate schema."""

import base64
import secrets
import time
from datetime import datetime
from datetime import time as wall
from io import BytesIO

import httpx
import pytest
from PIL import Image

from security.scans import scan_signature
from security.totp import heartbeat_signature, token_for_window
from services.attendance_service import lateness
from services.report_service import export

DEVICE_KEY = "a" * 32
EMP = {"slug": "main-street", "phone": "5550100", "pin": "012345"}
ADMIN = {"email": "admin@example.test", "password": "demo-password"}
API = "/api/admin/"


DEMO = {"device_code": "DEMO-01", "secret_key": DEVICE_KEY}


def scan_params(device=DEMO, window=None):
    if window is None:
        window = int(time.time()) // 30
    nonce = secrets.token_hex(16)
    code = device["device_code"]
    signature = scan_signature(device["secret_key"], code, window, nonce)
    return {"d": code, "n": nonce, "w": str(window), "s": signature}


class CounterSession(dict):
    """Exercise the same scan, cookie and navigation sequence as a phone."""

    def __init__(self, client, device=DEMO, session=None):
        params = scan_params(device)
        result = client.get("/scan", query_params=params, headers=session or {})
        assert result.status_code == 302, result.text
        cookie = result.headers.get("set-cookie")
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Lax" in cookie
        super().__init__(Cookie=cookie.split(";")[0])
        self.client = client
        self.scan = params["n"]
        self.token = token_for_window(device["secret_key"], int(params["w"]))
        if session:
            self["Cookie"] += "; " + session["Cookie"].split("; ")[-1]
        self.destination = result.headers.get("location")

    def page(self, path):
        return self.client.get(path, headers=self, query_params={"scan": self.scan})

    def authenticate(self, data):
        return self.client.post(
            "/api/auth/employee/login", headers=self, json_data={**data, "scan": self.scan}
        )

    def open(self):
        self.attendance = self.page("/attendance")
        assert self.attendance.status_code == 200, self.attendance.text
        return self


def login(client, data, device=DEMO):
    if "email" not in data:
        staff = CounterSession(client, device)
        response = staff.authenticate(data)
        assert response.status_code == 200, response.text
        staff["Cookie"] += "; " + response.headers.get("set-cookie").split(";")[0]
        return staff.open()
    response = client.post("/api/auth/admin/login", json_data=data)
    assert response.status_code == 200, response.text
    cookie = response.headers.get("set-cookie")
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Lax" in cookie
    return {"Cookie": cookie.split(";")[0]}


def test_pages_and_roles(portal):
    c, _ = portal
    assert c.get("/api/attendance/me").status_code == 401
    assert c.get("/attendance", query_params={"t": "123456"}).status_code == 403
    employee = login(c, EMP)
    assert c.get(API + "devices", headers=employee).status_code == 403
    assert "Clock In Now" in employee.attendance.text
    admin = login(c, ADMIN)
    for page in ("employees", "settings", "dashboard", "devices", "reports", "branches"):
        response = c.get("/admin/" + page, headers=admin)
        assert response.status_code == 200 and "Hadirkan" in response.text, (
            page,
            response.text[:120],
        )
    assert c.post("/api/auth/logout", headers=employee).ok
    assert c.get("/api/attendance/me", headers=employee).status_code == 401


def test_separate_login_pages(portal):
    client, _ = portal
    assert "Scan at the counter" in client.get("/").text
    ticket = CounterSession(client)
    assert ticket.destination == "/login?scan=" + ticket.scan
    employee_form = ticket.page("/login").text
    assert "Main Street Branch" in employee_form and "main-street" in employee_form
    assert 'name="slug"' not in employee_form
    admin_form = client.get("/admin/login").text
    assert (
        "/api/auth/employee/login" in employee_form and "/api/auth/admin/login" not in employee_form
    )
    assert "/admin/login" not in employee_form and "admin" not in employee_form.lower()
    assert "/api/auth/admin/login" in admin_form and "/api/auth/employee/login" not in admin_form
    assert 'name="password"' not in employee_form and 'name="pin"' not in admin_form
    assert (
        client.get("/admin/reports").headers.get("location")
        == "/admin/login?next=%2Fadmin%2Freports"
    )
    employee = login(client, EMP)
    for headers in ({}, employee):
        for path in ("/login", "/attendance"):
            for params in ({}, {"t": "012345"}, {"next": "/attendance?t=012345"}):
                denied = client.get(path, headers=headers, query_params=params)
                assert denied.status_code == 403 and 'name="pin"' not in denied.text
        assert "Scan at the counter" in client.get("/", headers=headers).text
    assert employee.page("/attendance").status_code == 403
    assert client.post("/api/auth/employee/login", json_data=EMP).status_code == 403
    assert client.get("/api/auth/session", headers=employee).json() == {"role": "EMPLOYEE"}
    admin = login(client, ADMIN)
    for page in ["/", "/admin/login"]:
        assert client.get(page, headers=admin).headers.get("location") == "/admin/dashboard"
    assert client.get("/admin/dashboard", headers=admin).status_code == 200
    assert client.post("/api/auth/logout", headers=admin).status_code == 200
    assert client.get("/api/auth/session", headers=admin).status_code == 401


def test_login_origin_and_role_boundaries(portal):
    client, conn = portal
    path = "/api/auth/admin/login"
    denied = client.post(path, json_data=ADMIN, headers={"Origin": "https://attendance.test:9090"})
    assert denied.status_code == 403 and denied.json()["error"] == "Unexpected request origin."
    assert not denied.headers.get("set-cookie")
    # Even matching credentials in the other role's columns cannot cross the role boundary.
    conn.execute(
        "UPDATE users SET email='worker@example.test',password_hash=(SELECT password_hash FROM users WHERE email='admin@example.test') WHERE role='EMPLOYEE'"
    )
    conn.execute(
        "UPDATE users SET pin_hash=(SELECT pin_hash FROM users WHERE role='EMPLOYEE') WHERE role='SUPER_ADMIN'"
    )
    scan = CounterSession(client)
    failures = [
        client.post(path, json_data=EMP),
        scan.authenticate(ADMIN),
        client.post(path, json_data={**ADMIN, "email": "worker@example.test"}),
        scan.authenticate({**EMP, "phone": "admin"}),
    ]
    for _ in range(5):
        failures.append(client.post(path, json_data={**ADMIN, "password": "invalid"}))
    failures.append(client.post(path, json_data=ADMIN))
    assert all(r.status_code == 401 and not r.headers.get("set-cookie") for r in failures)
    assert len({r.json()["error"] for r in failures}) == 1
    assert conn.execute("""SELECT locked_until BETWEEN now()+interval '14 minutes'
        AND now()+interval '15 minutes' FROM users WHERE email='admin@example.test'""").fetchone()[
        0
    ]


@pytest.mark.parametrize(
    "origin", ["https://attendance.test", "http://counter.test", "http://localhost:8080"]
)
def test_secure_cookie_and_dashboard(portal, monkeypatch, origin):
    from config import settings

    client, _ = portal
    monkeypatch.setattr(settings(), "public_origin", origin)
    result = client.post("/api/auth/admin/login", json_data=ADMIN, headers={"Origin": origin})
    assert result.status_code == 200 and result.json() == {"role": "SUPER_ADMIN"}
    cookie = result.headers.get("set-cookie")
    assert cookie.startswith("__Host-hadirkan=") and "Domain=" not in cookie
    assert {"Path=/", "HttpOnly", "Secure", "SameSite=Lax", "Max-Age=604800"} <= set(
        cookie.split("; ")
    )
    # Reproduce a client withholding the Secure cookie on plain HTTP outside localhost.
    jar = httpx.Cookies()
    jar.extract_cookies(
        httpx.Response(
            200,
            headers={"Set-Cookie": cookie},
            request=httpx.Request("POST", origin + "/api/auth/admin/login"),
        )
    )
    probe = httpx.Request("GET", origin + "/api/auth/session")
    jar.set_cookie_header(probe)
    if origin == "http://counter.test":
        assert "cookie" not in probe.headers
        assert client.get("/api/auth/session").status_code == 401
        assert (
            client.get("/admin/dashboard").headers.get("location")
            == "/admin/login?next=%2Fadmin%2Fdashboard"
        )
    if origin.startswith("https://"):
        assert probe.headers["cookie"] == cookie.split(";")[0]
    session = {"Cookie": cookie.split(";")[0]}
    check = client.get("/api/auth/session", headers=session)
    assert (
        check.json() == {"role": "SUPER_ADMIN"} and check.headers.get("cache-control") == "no-store"
    )
    assert client.get("/admin/dashboard", headers=session).status_code == 200


def test_attendance(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    second = login(c, {**ADMIN, "email": "second@example.test"})
    assert c.patch(API + "settings", json_data={"selfie_required": True}, headers=admin).ok
    conn.execute("UPDATE users SET shift_id=NULL WHERE role='EMPLOYEE'")
    employee = login(c, EMP)
    output = BytesIO()
    Image.new("RGB", (120, 120), "green").save(output, "JPEG")
    data = {
        "scan": employee.scan,
        "token": employee.token,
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
    assert not first.headers.get("set-cookie")
    assert c.post(path, json_data=data, headers=employee).status_code == 409
    url = API + "selfies/" + first.json()["id"]
    assert c.get(url, headers=second).status_code == 404
    assert c.get(url, headers=admin).content == output.getvalue()
    assert len(employee.page("/api/attendance/me").json()) == 1
    conn.execute(
        "UPDATE attendances SET token_window=token_window-1, recorded_at=now()-interval '8 hours'"
    )
    employee = CounterSession(c, session=employee).open()
    assert "Clock Out Now" in employee.attendance.text
    data.update(token=employee.token, scan=employee.scan)
    checkout = c.post(path, json_data=data, headers=employee)
    assert checkout.json()["type"] == "CHECK_OUT"
    assert not checkout.headers.get("set-cookie")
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
    rejected = c.post(url, json_data=body)
    assert rejected.status_code == 401 and not rejected.headers.get("x-hadirkan-branch")
    confirmed = c.post(url, json_data=body, headers=headers)
    assert confirmed.ok and confirmed.headers.get("x-hadirkan-branch") == "main-street"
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
    scan = CounterSession(c)
    for _ in range(5):
        assert scan.authenticate({**EMP, "pin": "999999"}).status_code == 401
    assert scan.authenticate(EMP).status_code == 401


def test_bad_image_rate_limit(portal):
    client, conn = portal
    user = login(client, EMP)
    data = {"scan": user.scan, "token": "100000", "selfie_base64": "QUJD"}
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
    assert client.patch(API + "settings", json_data={"selfie_required": True}, headers=admin).ok
    employee = login(client, EMP)
    output = BytesIO()
    Image.new("RGB", (200, 200), "blue").save(output, "WEBP")
    data = {
        "token": employee.token,
        "scan": employee.scan,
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
    assert renewed.page("/api/attendance/me").status_code == 200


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


def test_ui_ux_improvements(portal):
    import re

    client, _ = portal
    employee_login = CounterSession(client).page("/login").text
    admin_login = client.get("/admin/login").text
    assert "/admin/login" not in employee_login and "admin" not in employee_login.lower()
    assert "data-toggle-secret" in employee_login
    assert "data-toggle-secret" in admin_login

    # Submit one check-in so dashboard Today Activity renders a real row with mobile Card List attributes.
    employee = login(client, EMP)
    img = BytesIO()
    Image.new("RGB", (120, 120), "green").save(img, "JPEG")
    assert (
        client.post(
            "/api/attendance/submit",
            json_data={
                "token": employee.token,
                "scan": employee.scan,
                "selfie_base64": base64.b64encode(img.getvalue()).decode(),
            },
            headers=employee,
        ).status_code
        == 201
    )

    admin = login(client, ADMIN)
    for page in ("dashboard", "employees", "devices", "reports", "settings", "branches", "admins"):
        html = client.get("/admin/" + page, headers=admin).text
        assert "data-nav-toggle" in html and 'id="admin-drawer"' in html
        # Verify visible label/heading/nav/button text avoids hyphen '-'
        for match in re.findall(
            r"<(?:h1|h2|h3|th|button|a)[^>]*>([^<]+)</(?:h1|h2|h3|th|button|a)>", html
        ):
            text = match.strip()
            if text:
                assert "-" not in text, (page, text)

    for page in ("dashboard", "employees", "devices", "reports", "branches", "admins"):
        html = client.get("/admin/" + page, headers=admin).text
        assert "data-table=" in html
        assert "data-table-search" in html
        assert "data-table-filter=" in html
        assert "data-label=" in html
        for size in ("10", "25", "50", "100"):
            assert f'value="{size}"' in html

    assert "data-toggle-secret" in client.get("/admin/employees", headers=admin).text
    assert "data-toggle-secret" in client.get("/admin/settings", headers=admin).text


BRANCH = {"name": "Surabaya", "slug": "sby", "timezone": "Asia/Jakarta"}


def test_multiple_branches_one_admin(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    url = API + "branches"
    (home,) = c.get(url, headers=admin).json()
    assert home["slug"] == EMP["slug"] and home["is_home"]
    assert "Add Branch" in c.get("/admin/branches", headers=admin).text
    assert f"/admin/admins?branch={home['id']}" in c.get("/admin/branches", headers=admin).text
    created = c.post(url, headers=admin, json_data=BRANCH)
    assert created.status_code == 201, created.text
    branch = {"branch": created.json()["id"]}
    assert not created.headers.get("set-cookie")
    another = {"name": "Makassar", "slug": "mks", "timezone": "Asia/Makassar"}
    assert c.post(url, headers=admin, query_params=branch, json_data=another).status_code == 201
    assert conn.execute("SELECT count(*) FROM users WHERE role='SUPER_ADMIN'").fetchone()[0] == 2
    assert c.post("/api/setup", json_data={}).status_code == 404
    assert c.post("/api/auth/logout", headers=admin).ok
    assert c.get(url, headers=admin, query_params=branch).status_code == 401
    admin = login(c, ADMIN)
    rows = c.get(url, headers=admin).json()
    assert [b["slug"] for b in rows] == [EMP["slug"], "mks", "sby"]
    assert [b["is_home"] for b in rows] == [True, False, False]
    for row in rows:
        assert set(row) == {"id", "slug", "name", "timezone", "is_home"}
    bid = branch["branch"]
    for page in ("dashboard", "branches", "employees", "settings", "devices", "reports"):
        html = c.get("/admin/" + page, headers=admin, query_params=branch).text
        assert f'data-branch="{bid}"' in html and "data-branch-picker" in html
        assert f'value="{bid}" selected' in html
        assert f'href="/admin/branches?branch={bid}"' in html
        if page == "dashboard":
            assert f'data-dashboard="/admin/dashboard?branch={bid}"' in html
            assert f'href="/admin/devices?branch={bid}"' in html
        if page == "reports":
            assert f'name="branch" value="{bid}"' in html
            assert f"/api/admin/reports/monthly?branch={bid}&amp;month=" in html
        if page == "settings":
            assert 'value="Asia/Jakarta" selected' in html
    redirect = c.get("/admin/employees", query_params=branch)
    assert redirect.headers.get("location").endswith("%3Fbranch%3D" + bid)
    assert c.patch(
        API + "settings", headers=admin, query_params=branch, json_data={"name": "Makassar"}
    ).ok
    picker = c.get("/admin/dashboard", headers=admin).text
    assert "Makassar · sby" in picker and "Makassar · mks" in picker


def test_branch_access_and_creation_boundaries(portal):
    c, conn = portal
    url = API + "branches"
    employee = login(c, EMP)
    owner = login(c, ADMIN)
    other = login(c, {**ADMIN, "email": "second@example.test"})
    for headers, status in (({}, 401), (employee, 403)):
        assert c.get(url, headers=headers).status_code == status
        assert c.post(url, headers=headers, json_data=BRANCH).status_code == status
    for invalid in ({"name": " "}, {"slug": "bad code"}, {"timezone": "No/Such_Zone"}):
        assert c.post(url, headers=owner, json_data={**BRANCH, **invalid}).status_code == 400
    assert (
        c.post(url, headers={**owner, "Origin": "https://other.test"}, json_data=BRANCH).status_code
        == 403
    )
    assert c.post(url, headers=owner, json_data={**BRANCH, "slug": "second"}).status_code == 409
    assert conn.execute("SELECT count(*) FROM admin_branches").fetchone()[0] == 0
    created = c.post(url, headers=owner, json_data=BRANCH).json()
    assert c.post(url, headers=other, json_data=BRANCH).status_code == 409
    assert [row["slug"] for row in c.get(url, headers=other).json()] == ["second"]
    assert conn.execute("SELECT count(*) FROM organizations").fetchone()[0] == 3
    foreign = {"headers": other, "query_params": {"branch": created["id"]}}
    for path in ("/admin/dashboard", url, API + "employees", API + "reports/monthly"):
        assert c.get(path, **foreign).status_code == 404
    assert c.patch(API + "settings", json_data={"name": "Change"}, **foreign).status_code == 404
    assert c.post(API + "devices", json_data={"name": "Counter"}, **foreign).status_code == 404
    for bad in ("", "bad"):
        assert c.get(url, headers=owner, query_params={"branch": bad}).status_code == 400
    conn.execute("DELETE FROM admin_branches WHERE organization_id=%s", (created["id"],))
    assert c.get(url, headers=owner, query_params={"branch": created["id"]}).status_code == 404


def test_branch_data_and_employee_attendance(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    bid = c.post(API + "branches", headers=admin, json_data=BRANCH).json()["id"]
    tab = {"headers": admin, "query_params": {"branch": bid}}
    for resource in ("employees", "shifts", "devices", "reports/monthly"):
        assert c.get(API + resource, **tab).json() == []
        assert c.get(API + resource, headers=admin).json()
    shift = c.get(API + "shifts", headers=admin).json()[0]["id"]
    person = {"name": "Dewi", "phone": EMP["phone"], "pin": "654321", "pin_login_allowed": True}
    invalid = c.post(API + "employees", json_data={**person, "shift_id": shift}, **tab)
    assert invalid.status_code == 400
    hours = {"name": "Day", "start_time": "08:00", "end_time": "16:00"}
    local_shift = c.post(API + "shifts", json_data=hours, **tab).json()["id"]
    person["shift_id"] = local_shift
    uid = c.post(API + "employees", json_data=person, **tab).json()["id"]
    assert c.delete(API + "employees/" + uid, headers=admin).status_code == 404
    assert c.get(API + "employees", headers=admin).json()[0]["name"] == "Alex Rivera"
    assert c.get(API + "employees", **tab).json()[0]["name"] == "Dewi"
    update = {
        "name": "East",
        "telegram_chat_id": "789",
        "timezone": "Asia/Makassar",
        "selfie_required": True,
    }
    assert c.patch(API + "settings", json_data=update, **tab).ok
    assert 'value="789"' in c.get("/admin/settings", **tab).text
    assert 'value="789"' not in c.get("/admin/settings", headers=admin).text
    assert conn.execute(
        "SELECT timezone,selfie_required FROM organizations WHERE slug='main-street'"
    ).fetchone() == ("UTC", False)
    counter = {"name": "East Gate", "local_ip": "192.168.1.42"}
    device = c.post(API + "devices", json_data=counter, **tab).json()
    path = API + "devices/" + device["id"]
    assert c.get(path + "/qr.svg", **tab).ok
    assert c.get(path + "/qr.svg", headers=admin).status_code == 404
    assert c.post(path + "/rotate-secret", headers=admin).status_code == 404
    wrong = CounterSession(c, device).authenticate({**EMP, "slug": "sby"})
    assert wrong.status_code == 401
    staff = login(c, {"phone": EMP["phone"], "pin": person["pin"]}, device)
    photo = BytesIO()
    Image.new("RGB", (80, 80), "blue").save(photo, "JPEG")
    data = {
        "token": staff.token,
        "scan": staff.scan,
        "selfie_base64": base64.b64encode(photo.getvalue()).decode(),
    }
    result = c.post("/api/attendance/submit", headers=staff, json_data=data)
    assert result.status_code == 201 and result.json()["device"] == "East Gate"
    url = API + "selfies/" + result.json()["id"]
    assert c.get(url, **tab).content == photo.getvalue()
    assert c.get(url, headers=admin).status_code == 404
    home_staff = login(c, EMP)
    assert (
        c.get(
            "/api/attendance/me",
            headers=home_staff,
            query_params={"branch": bid, "scan": home_staff.scan},
        ).json()
        == []
    )
    activity = c.get(
        "/admin/dashboard", headers={**admin, "HX-Request": "true"}, query_params={"branch": bid}
    ).text
    assert "Dewi" in activity and "Front counter" not in activity
    report = c.get(
        API + "reports/monthly", headers=admin, query_params={"branch": bid, "format": "csv"}
    )
    assert "Dewi" in report.text and "Alex Rivera" not in report.text
    assert "attendance-sby-" in report.headers.get("content-disposition")
    assert c.get(API + "reports/monthly", headers=admin).json()[0]["attendance_days"] == 0


ADMINS = API + "admins"
MANAGER = {"email": "ops@example.test", "password": "example-test-only"}


def test_delegated_permissions_and_owner_directory(delegated):
    c, _, owner, admin_id, (home, east, west) = delegated
    directory = c.get(ADMINS, headers=owner, query_params={"branch": east}).json()
    assert [a["role"] for a in directory] == ["SUPER_ADMIN", "ADMIN"]
    assert set(directory[0]["branch_ids"]) == {home, east, west}
    assert set(directory[1]["branch_ids"]) == {east, west}
    assert directory[1]["id"] == admin_id
    for account in directory:
        assert set(account) == {"id", "name", "email", "role", "is_active", "branch_ids"}
    html = c.get("/admin/admins", headers=owner).text
    assert "Add Admin" in html and "Branch Manager" in html and "second@example.test" not in html
    assert html.count('name="branch_ids"') == 3 and html.count("data-toggle-secret") == 2
    assert "password_hash" not in html and MANAGER["password"] not in html
    manager = login(c, MANAGER)
    assert c.get("/api/auth/session", headers=manager).json() == {"role": "ADMIN"}
    assert c.get("/", headers=manager).headers.get("location") == "/admin/dashboard"
    assert c.get("/admin/admins", headers=manager).status_code == 403
    page = c.get("/admin/branches", headers=manager).text
    assert "Add Branch" not in page and "/admin/admins" not in page and home not in page
    assert "Surabaya" in page and "Bandung" in page
    assert [r["id"] for r in c.get(API + "branches", headers=manager).json()] == [east, west]
    for headers in (manager, login(c, EMP)):
        assert c.get(ADMINS, headers=headers).status_code == 403
        assert c.post(ADMINS, headers=headers, json_data={}).status_code == 403
        assert (
            c.patch(
                ADMINS + "/" + admin_id, headers=headers, json_data={"is_active": False}
            ).status_code
            == 403
        )
        assert c.post(API + "branches", headers=headers, json_data=BRANCH).status_code == 403
    for path in (
        "/admin/dashboard",
        API + "employees",
        API + "reports/monthly",
        API + "devices",
        API + "shifts",
    ):
        assert c.get(path, headers=manager, query_params={"branch": home}).status_code == 404
    assert (
        c.patch(
            API + "settings",
            headers=manager,
            query_params={"branch": home},
            json_data={"name": "Bad"},
        ).status_code
        == 404
    )
    # A new branch belongs to the owner, even when the manager was granted every other site.
    future = c.post(API + "branches", headers=owner, json_data={**BRANCH, "slug": "future"}).json()[
        "id"
    ]
    assert (
        c.get(API + "employees", headers=manager, query_params={"branch": future}).status_code
        == 404
    )
    assert len(c.get(API + "branches", headers=owner).json()) == 4


def test_delegation_replaces_default_and_expires_sessions(delegated):
    c, _, owner, admin_id, (home, east, west) = delegated
    path = ADMINS + "/" + admin_id
    manager = login(c, MANAGER)
    assert c.post(API + "devices", headers=manager, json_data={"name": "East"}).ok
    assert c.post(
        API + "devices", headers=manager, query_params={"branch": west}, json_data={"name": "West"}
    ).ok
    assert (
        c.get(API + "devices", headers=owner, query_params={"branch": east}).json()[0]["name"]
        == "East"
    )
    assert c.patch(path, headers=owner, json_data={"branch_ids": [west]}).ok
    assert c.get("/api/auth/session", headers=manager).status_code == 401
    assert (
        c.post(
            API + "devices",
            headers=manager,
            query_params={"branch": east},
            json_data={"name": "Stale"},
        ).status_code
        == 401
    )
    manager = login(c, MANAGER)
    assert c.get(API + "devices", headers=manager).json()[0]["name"] == "West"
    assert c.get(API + "devices", headers=manager, query_params={"branch": east}).status_code == 404
    assert c.patch(path, headers=owner, json_data={"branch_ids": [home, west]}).ok
    manager = login(c, MANAGER)
    assert (
        c.get(API + "employees", headers=manager, query_params={"branch": home}).json()[0]["name"]
        == "Alex Rivera"
    )
    assert c.get(API + "devices", headers=manager).json()[0]["name"] == "West"


def test_account_reset_disable_and_reactivate(delegated):
    c, conn, owner, admin_id, _ = delegated
    manager = login(c, MANAGER)
    path = ADMINS + "/" + admin_id
    replacement = {"email": "regional@example.test", "password": "replacement-test-only"}
    conn.execute(
        "UPDATE users SET locked_until=now()+interval '10 minutes' WHERE id=%s", (admin_id,)
    )
    assert c.patch(
        path,
        headers=owner,
        json_data={**replacement, "name": "Regional", "confirm_password": replacement["password"]},
    ).ok
    assert c.get("/api/auth/session", headers=manager).status_code == 401
    signin = "/api/auth/admin/login"
    assert c.post(signin, json_data=MANAGER).status_code == 401
    assert (
        c.post(signin, json_data={**replacement, "password": MANAGER["password"]}).status_code
        == 401
    )
    manager = login(c, replacement)
    assert c.patch(path, headers=owner, json_data={"is_active": False}).ok
    assert c.post(signin, json_data=replacement).status_code == 401
    assert c.patch(path, headers=owner, json_data={"is_active": True}).ok
    assert c.get(API + "branches", headers=manager).status_code == 401
    assert len(c.get(API + "branches", headers=login(c, replacement)).json()) == 2
    assert c.get(ADMINS, headers=owner).json()[1]["name"] == "Regional"


def test_account_validation_and_independent_owners(delegated):
    c, conn, owner, admin_id, (home, east, west) = delegated
    other = login(c, {**ADMIN, "email": "second@example.test"})
    other_id = c.get(API + "branches", headers=other).json()[0]["id"]
    (foreign,) = c.get(ADMINS, headers=other).json()
    original = c.get(ADMINS, headers=owner).json()
    employee = c.get(API + "employees", headers=owner).json()[0]
    for actor, target in (
        (other, admin_id),
        (owner, foreign["id"]),
        (owner, original[0]["id"]),
        (owner, employee["id"]),
    ):
        assert (
            c.patch(
                ADMINS + "/" + target, headers=actor, json_data={"is_active": False}
            ).status_code
            == 404
        )
    path = ADMINS + "/" + admin_id
    for invalid in (
        {"role": "SUPER_ADMIN"},
        {"managed_by": foreign["id"]},
        {"organization_id": home},
        {"branch_ids": []},
        {"branch_ids": [west, west]},
        {"branch_ids": "all"},
        {"branch_ids": ["invalid"]},
        {"is_active": "true"},
        {"email": "no email"},
        {"password": "tiny", "confirm_password": "tiny"},
        {"password": "another-password", "confirm_password": "mismatch"},
    ):
        assert c.patch(path, headers=owner, json_data=invalid).status_code == 400
    assert (
        c.patch(path, headers=owner, json_data={"branch_ids": [home, other_id]}).status_code == 404
    )
    assert (
        c.patch(
            path, headers=owner, json_data={"branch_ids": [home], "email": ADMIN["email"].upper()}
        ).status_code
        == 409
    )
    details = {
        **MANAGER,
        "confirm_password": MANAGER["password"],
        "name": "Another",
        "branch_ids": [east],
    }
    assert c.post(ADMINS, headers=owner, json_data=details).status_code == 409
    assert (
        c.post(
            ADMINS, headers=other, json_data={**details, "email": "another@example.test"}
        ).status_code
        == 404
    )
    assert c.get(ADMINS, headers=owner).json() == original
    # The effective view also checks the owner's access, including the default branch.
    manager = login(c, MANAGER)
    conn.execute(
        "DELETE FROM admin_branches WHERE admin_id=%s AND organization_id=%s",
        (original[0]["id"], east),
    )
    assert c.get(API + "devices", headers=manager).status_code == 404
    assert c.get(API + "devices", headers=manager, query_params={"branch": west}).ok


def test_rollback_never_promotes_assigned_admin(delegated):
    import psycopg

    from scripts.migrate import migrate

    c, conn, owner, admin_id, _ = delegated
    assert c.patch(ADMINS + "/" + admin_id, headers=owner, json_data={"is_active": False}).ok
    with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove operations"):
        migrate(conn, "down", 7)
    # Isolate the older rollback guard independently of 0006 audit history.
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM audit_logs")
        with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove admin roles"):
            migrate(conn, "down", 8)
    assert c.get(ADMINS, headers=owner).json()[1]["role"] == "ADMIN"
