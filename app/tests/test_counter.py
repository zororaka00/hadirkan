"""The counter supplies the branch and access to the employee screen."""

import base64
import re
import time
from datetime import UTC, datetime, timedelta
from datetime import time as wall
from io import BytesIO
from uuid import uuid4

import jwt.api_jwt
from PIL import Image
from test_app import API, EMP, MANAGER, CounterSession, login, scan_params

from security import auth
from security.scans import scan_signature
from services import attendance_service
from services.attendance_service import shift_info


def frame(session):
    output = BytesIO()
    Image.new("RGB", (20, 20), "green").save(output, "JPEG")
    return {
        "token": session.token,
        "scan": session.scan,
        "selfie_base64": base64.b64encode(output.getvalue()).decode(),
    }


def test_firmware_scan_vector():
    signature = scan_signature(
        "12345678901234567890123456789012", "TEST-01", 2000000000 // 30, "0123456789abcdef" * 2
    )
    assert signature == "9796dc4e0accc6a406e450161cf4d613fa4f416b3f1911250533d55fe94dd7f1"


def test_redirect_is_single_use_and_bound_to_browser(portal):
    client, conn = portal
    params = scan_params()
    for bad in (
        {},
        {**params, "s": "0" * 64},
        {**params, "d": "OTHER"},
        scan_params(window=int(time.time()) // 30 - 2),
    ):
        denied = client.get("/scan", query_params=bad)
        assert denied.status_code == 403 and not denied.headers.get("set-cookie")
    assert client.get("/scan", query_params=params).status_code == 302
    assert client.get("/scan", query_params=params).status_code == 403
    assert client.get("/login", query_params={"scan": params["n"]}).status_code == 403
    ticket = CounterSession(client)
    assert ticket.authenticate({**EMP, "slug": "second"}).status_code == 403
    assert ticket.page("/login").ok
    conn.execute("UPDATE counter_scans SET expires_at=now()")
    assert ticket.page("/login").status_code == 403
    assert ticket.authenticate(EMP).status_code == 403
    ticket = CounterSession(client)
    conn.execute("UPDATE devices SET secret_key=%s", ("b" * 32,))
    assert ticket.authenticate(EMP).status_code == 403
    assert ticket.page("/login").status_code == 403
    conn.execute("UPDATE devices SET is_active=false,secret_key=%s", ("a" * 32,))
    assert client.get("/scan", query_params=scan_params()).status_code == 403


def test_only_one_successful_sign_in_per_scan(portal):
    client, _ = portal
    ticket = CounterSession(client)
    assert ticket.authenticate({**EMP, "pin": "999999"}).status_code == 401
    signed_in = ticket.authenticate(EMP)
    assert signed_in.ok
    assert ticket.authenticate(EMP).status_code == 403
    assert ticket.page("/login").status_code == 403
    ticket["Cookie"] += "; " + signed_in.headers.get("set-cookie").split(";")[0]
    assert ticket.page("/api/attendance/me").status_code == 403
    ticket.open()
    assert ticket.page("/attendance").status_code == 403


def test_session_and_six_digits_are_not_an_entry_pass(portal):
    c, _ = portal
    staff = login(c, {"phone": EMP["phone"], "pin": EMP["pin"]})
    bare = {"Cookie": staff["Cookie"].split("; ")[-1]}
    assert c.get("/api/auth/session", headers=bare).ok
    assert c.get("/api/attendance/me", headers=bare).status_code == 403
    for path in ("/login", "/attendance"):
        result = c.get(path, headers=bare, query_params={"scan": staff.scan, "t": staff.token})
        assert result.status_code == 403
    assert c.post("/api/attendance/submit", headers=bare, json_data=frame(staff)).status_code == 403
    assert (
        c.post(
            "/api/attendance/submit", headers=staff, json_data={**frame(staff), "scan": "invalid"}
        ).status_code
        == 403
    )
    assert "Enter Counter Code" not in staff.attendance.text


def test_employee_session_expires_at_30_minutes_and_requires_fresh_login(portal, monkeypatch):
    c, conn = portal
    ticket = CounterSession(c)
    assert "30 minutes" in ticket.page("/login").text
    signed_in = ticket.authenticate(EMP)
    cookie = signed_in.headers.get("set-cookie")
    assert "Max-Age=1800" in cookie
    ticket["Cookie"] += "; " + cookie.split(";")[0]
    ticket.open()
    expiry = re.search(r'data-session-expires="([^"]+)"', ticket.attendance.text)[1]
    assert "30 minutes from sign in" in ticket.attendance.text
    submit = "/api/attendance/submit"
    first = c.post(submit, headers=ticket, json_data=frame(ticket))
    assert first.status_code == 201 and not first.headers.get("set-cookie")
    shift = {"check_in": first.json()["id"]}

    # Simulate a second scan just before expiry, while the scan itself is still valid.
    instant = datetime.fromisoformat(expiry) - timedelta(seconds=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    with monkeypatch.context() as patch:
        patch.setattr(jwt.api_jwt, "datetime", Clock)
        assert c.get("/api/auth/session", headers=ticket).ok
        pending = CounterSession(c, session=ticket).open()
        assert pending.destination == "/attendance?scan=" + pending.scan
        assert f'data-session-expires="{expiry}"' in pending.attendance.text
        assert c.get("/api/attendance/shift", headers=pending, query_params=shift).ok
        instant += timedelta(seconds=1)
        assert c.get("/api/auth/session", headers=pending).status_code == 401
        assert (
            c.get("/api/attendance/shift", headers=pending, query_params=shift).status_code == 401
        )
        assert c.post(submit, headers=pending, json_data=frame(pending)).status_code == 401
        assert pending.authenticate(EMP).status_code == 403
        again = CounterSession(c, session=ticket)
        assert again.destination == "/login?scan=" + again.scan
        assert 'name="pin"' in again.page("/login").text
        assert again.page("/attendance").headers.get("location") == again.destination

    assert conn.execute("SELECT type FROM attendances").fetchall() == [("CHECK_IN",)]
    signed_in = again.authenticate(EMP)
    assert signed_in.ok and "Max-Age=1800" in signed_in.headers.get("set-cookie")
    again["Cookie"] = (
        again["Cookie"].split(";")[0] + "; " + signed_in.headers.get("set-cookie").split(";")[0]
    )
    assert "Clock Out Now" in again.open().attendance.text


def test_rescan_in_last_seconds_is_capped_at_existing_session_end(portal, monkeypatch):
    c, conn = portal

    class Earlier(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(minutes=29, seconds=45)

    with monkeypatch.context() as patch:
        patch.setattr(auth, "datetime", Earlier)
        employee = login(c, EMP)
    pending = CounterSession(c, session=employee).open()
    expiry = re.search(r'data-session-expires="([^"]+)"', employee.attendance.text)[1]
    scan_expiry = re.search(r'data-expires="([^"]+)"', pending.attendance.text)[1]
    assert datetime.fromisoformat(scan_expiry) == datetime.fromisoformat(expiry)
    deadline = conn.execute(
        "SELECT expires_at FROM counter_scans WHERE nonce=%s", (pending.scan,)
    ).fetchone()[0]
    assert deadline == datetime.fromisoformat(expiry)

    # A PIN-only session with <= 5 seconds left redirects to /login instead of issuing an expired scan.
    class AlmostExpired(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(minutes=29, seconds=58)

    with monkeypatch.context() as patch:
        patch.setattr(auth, "datetime", AlmostExpired)
        near_end = login(c, EMP)
    fresh = CounterSession(c, session=near_end)
    assert fresh.destination == "/login?scan=" + fresh.scan
    assert fresh.page("/login").status_code == 200


def test_long_employee_cookies_from_previous_release_are_retired(portal, monkeypatch):
    c, _ = portal
    with monkeypatch.context() as patch:
        patch.setattr(auth, "EMPLOYEE_SESSION_SECONDS", 90 * 86400)
        previous = login(c, EMP)
    assert c.get("/api/auth/session", headers=previous).status_code == 401
    assert previous.page("/api/attendance/me").status_code == 401
    assert CounterSession(c, session=previous).destination.startswith("/login?scan=")


def test_session_ending_during_upload_blocks_recording(portal, monkeypatch):
    c, conn = portal
    conn.execute("UPDATE organizations SET selfie_required=true")
    employee = login(c, EMP)
    store = attendance_service.backend("local")
    put = store.put

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=30)

    async def slow_upload(*args):
        await put(*args)
        monkeypatch.setattr(attendance_service, "datetime", Later)

    monkeypatch.setattr(store, "put", slow_upload)
    result = c.post("/api/attendance/submit", headers=employee, json_data=frame(employee))
    assert result.status_code == 401
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 0
    assert not conn.execute("SELECT submitted FROM counter_scans").fetchone()[0]
    assert not list(store.root.rglob("*.jpg"))


def test_shift_times():
    start = datetime(2026, 12, 22, 15, tzinfo=UTC)
    night = {"start_time": wall(22), "end_time": wall(6)}
    on_time = shift_info(start, night, "Asia/Jakarta")
    assert on_time["scheduled"] == "2026-12-23T06:00:00+07:00"
    assert datetime.fromisoformat(on_time["deadline"]) - start == timedelta(hours=16)
    # Checking in 3 hours late still closes at 15:00 WIB (9 hours after shift end, before next shift day).
    late_stamp = start + timedelta(hours=3)
    late = shift_info(late_stamp, night, "Asia/Jakarta")
    assert late["scheduled"] == "2026-12-23T06:00:00+07:00"
    assert datetime.fromisoformat(late["deadline"]) == datetime(2026, 12, 23, 8, tzinfo=UTC)
    assert shift_info(start, {"end_time": None}, "UTC")["scheduled"] is None
    day = {"start_time": wall(8), "end_time": wall(17)}
    assert shift_info(start, day, "UTC")["scheduled"] == "2026-12-22T17:00:00+00:00"


def test_early_departure_and_stale_employee_screen(delegated):
    c, conn, owner, manager_id, (home, east, _) = delegated
    manager = login(c, MANAGER)
    staff = login(c, EMP)
    submit = "/api/attendance/submit"
    first = c.post(submit, headers=staff, json_data=frame(staff))
    assert first.status_code == 201 and first.json()["shift"]["deadline"]
    check_in = first.json()["id"]
    path = API + "history/" + check_in + "/checkout"
    correction = {"checkout": "now", "reason": "Early departure confirmed by supervisor"}
    assert c.post(path, headers=manager, json_data=correction).status_code == 404
    assert c.post(path, headers=staff, json_data=correction).status_code == 403
    assert c.patch(
        API + "admins/" + manager_id, headers=owner, json_data={"branch_ids": [home, east]}
    ).ok
    tab = {"headers": login(c, MANAGER), "query_params": {"branch": home}}
    assert "Help Clock Out" in c.get("/admin/dashboard", **tab).text
    progress = {
        "branch": home,
        "from": (datetime.now(UTC) - timedelta(days=1)).date().isoformat(),
        "status": "in_progress",
    }
    result = c.get(API + "history", headers=tab["headers"], query_params=progress).json()
    assert result["total"] == 1 and not result["records"][0]["incomplete"]
    assert c.get(API + "reports/monthly", **tab).json()[0]["incomplete_shifts"] == 0
    assert c.post(path, **tab, json_data={**correction, "reason": " "}).status_code == 400
    assert (
        c.post(
            API + "history/" + str(uuid4()) + "/checkout", **tab, json_data=correction
        ).status_code
        == 404
    )
    conn.execute("UPDATE attendances SET token_window=token_window-1")
    pending = CounterSession(c, session=staff).open()
    assert pending.destination.startswith("/attendance?scan=")
    assert (
        "Clock Out Now" in pending.attendance.text and 'id="shift-time"' in pending.attendance.text
    )
    saved = c.post(path, **tab, json_data=correction)
    assert saved.status_code == 201 and saved.json()["manual_entry"]
    assert c.post(path, **tab, json_data=correction).status_code == 409
    assert c.post(submit, headers=pending, json_data=frame(pending)).status_code == 409
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 2
    status = c.get(
        "/api/attendance/shift", headers=staff, query_params={"check_in": check_in}
    ).json()
    assert status["checkout"] and status["manual_entry"]
    assert conn.execute(
        """SELECT a.manual_reason FROM attendances a JOIN audit_logs l
        ON l.target_id=a.id AND l.actor_id=a.recorded_by WHERE a.corrected_check_in=%s
        AND a.recorded_by=%s AND l.action='attendance.manual_checkout'""",
        (check_in, manager_id),
    ).fetchone() == (correction["reason"],)
    assert (
        c.get(API + "history", headers=tab["headers"], query_params=progress).json()["total"] == 0
    )
