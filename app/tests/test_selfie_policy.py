"""Super Admin per-branch selfie policy defaults, permissions, submission and races."""

import base64
import re
import time
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

import psycopg
import pytest
from PIL import Image
from test_app import ADMIN, API, EMP, MANAGER, CounterSession, login, scan_params

from scripts.migrate import migrate
from services import attendance_service
from services.retention import purge
from services.storage_service import backend


def sample_jpeg():
    output = BytesIO()
    Image.new("RGB", (64, 64), "teal").save(output, "JPEG")
    return output.getvalue(), base64.b64encode(output.getvalue()).decode()


def test_selfie_policy_defaults_and_super_admin_only(delegated):
    c, conn, owner, _, (home, east, _) = delegated
    manager = login(c, MANAGER)
    employee = login(c, EMP)

    assert conn.execute("SELECT count(*) FROM organizations WHERE selfie_required").fetchone() == (
        0,
    )

    owner_page = c.get("/admin/settings", headers=owner).text
    assert "Attendance Policy" in owner_page
    assert 'name="selfie_required"' in owner_page
    assert 'name="selfie_required" checked' not in owner_page
    assert 'name="scan_expiry_minutes"' in owner_page
    assert 'value="5"' in owner_page
    assert "Attendance selfie is currently off for this branch" in owner_page
    assert 'name="telegram_send_selfie" checked disabled' in owner_page

    manager_page = c.get("/admin/settings", headers=manager, query_params={"branch": east}).text
    assert "Attendance Policy" not in manager_page
    assert 'name="selfie_required"' not in manager_page
    assert 'name="scan_expiry_minutes"' not in manager_page
    assert "Attendance selfie is currently off for this branch" in manager_page
    assert 'name="telegram_send_selfie" checked disabled' in manager_page

    branches_page = c.get("/admin/branches", headers=owner).text
    assert "No selfie" in branches_page and "5 min scan" in branches_page
    assert 'data-table-filter="selfie"' in branches_page

    employees_page = c.get("/admin/employees", headers=owner).text
    assert 'data-table-filter="access"' in employees_page
    assert 'data-access="PIN only"' in employees_page
    assert "pin only" in employees_page.lower()

    # Only Super Admin can change selfie_required; regular admins keep other settings access.
    for value in (True, False):
        assert (
            c.patch(
                API + "settings",
                headers=manager,
                query_params={"branch": east},
                json_data={"selfie_required": value},
            ).status_code
            == 403
        )
    assert (
        c.patch(
            API + "settings",
            headers=employee,
            json_data={"selfie_required": True},
        ).status_code
        == 403
    )
    assert c.patch(
        API + "settings",
        headers=manager,
        query_params={"branch": east},
        json_data={"timezone": "Asia/Jakarta"},
    ).ok

    for invalid in ("true", 1, None):
        assert (
            c.patch(
                API + "settings",
                headers=owner,
                json_data={"selfie_required": invalid},
            ).status_code
            == 400
        )

    # Enabling on home leaves east off; saving unrelated settings preserves the toggle.
    assert c.patch(API + "settings", headers=owner, json_data={"selfie_required": True}).ok
    assert c.patch(API + "settings", headers=owner, json_data={"selfie_required": True}).ok
    assert c.patch(API + "settings", headers=owner, json_data={"name": "Main Updated"}).ok
    assert conn.execute(
        "SELECT selfie_required FROM organizations WHERE id=%s", (home,)
    ).fetchone() == (True,)
    assert conn.execute(
        "SELECT selfie_required FROM organizations WHERE id=%s", (east,)
    ).fetchone() == (False,)

    enabled_page = c.get("/admin/settings", headers=owner).text
    assert 'name="selfie_required" checked' in enabled_page
    assert "Attendance selfie is currently off for this branch" not in enabled_page
    assert 'name="telegram_send_selfie" checked disabled' not in enabled_page
    assert "Selfie on" in c.get("/admin/branches", headers=owner).text

    assert c.patch(API + "settings", headers=owner, json_data={"selfie_required": False}).ok
    assert conn.execute(
        "SELECT selfie_required FROM organizations WHERE id=%s", (home,)
    ).fetchone() == (False,)

    events = [
        r[0]
        for r in conn.execute(
            """SELECT action FROM audit_logs WHERE organization_id=%s
            AND action IN ('selfie_required.enable','selfie_required.disable','settings.update')
            ORDER BY id""",
            (home,),
        )
    ]
    assert events == ["selfie_required.enable", "settings.update", "selfie_required.disable"]
    audit_html = c.get("/admin/audit", headers=owner).text
    assert "Selfie Required · Enable" in audit_html
    assert "Selfie Required · Disable" in audit_html


def test_optional_selfie_off_skips_camera_storage_and_sends_text_telegram(portal):
    c, conn = portal
    owner = login(c, ADMIN)
    assert c.patch(
        API + "settings",
        headers=owner,
        json_data={
            "telegram_bot_token": "123:sample",
            "telegram_chat_id": "123",
            "telegram_notify_enabled": True,
            "telegram_send_selfie": True,
        },
    ).ok

    ticket = CounterSession(c)
    login_html = ticket.page("/login").text
    assert "confirm your shift" in login_html
    assert 'data-selfie-required="false"' in login_html

    conn.execute("UPDATE users SET shift_id=NULL WHERE role='EMPLOYEE'")
    employee = login(c, EMP)
    assert 'data-selfie-required="false"' in employee.attendance.text
    assert "<video" not in employee.attendance.text
    assert 'id="retry"' not in employee.attendance.text

    sent = []
    with patch(
        "services.attendance_service.notify",
        side_effect=lambda org, text, photo, mime: sent.append((org, text, photo, mime)),
    ):
        first = c.post(
            "/api/attendance/submit",
            headers=employee,
            json_data={"token": employee.token, "scan": employee.scan},
        )
        assert first.status_code == 201, first.text
        # Even if a modified client uploads a JPEG while disabled, it is ignored and never stored.
        conn.execute(
            "UPDATE attendances SET token_window=token_window-1, recorded_at=now()-interval '2 hours'"
        )
        second_scan = CounterSession(c, session=employee).open()
        _, encoded = sample_jpeg()
        second = c.post(
            "/api/attendance/submit",
            headers=second_scan,
            json_data={
                "token": second_scan.token,
                "scan": second_scan.scan,
                "selfie_base64": encoded,
            },
        )
        assert second.status_code == 201, second.text

    assert len(sent) == 2 and all(photo is None for _, _, photo, _ in sent)
    assert not list(backend("local").root.rglob("*"))
    rows = conn.execute(
        "SELECT selfie_key, selfie_deleted_at FROM attendances ORDER BY recorded_at"
    ).fetchall()
    assert rows == [(None, None), (None, None)]
    assert c.get(API + "selfies/" + first.json()["id"], headers=owner).status_code == 404

    dashboard_html = c.get("/admin/dashboard", headers=owner).text
    assert "No selfie" in dashboard_html
    assert "data-photo=" not in dashboard_html
    assert "Expired" not in dashboard_html

    history_html = c.get("/admin/history", headers=owner).text
    assert "No selfie" in history_html
    assert "Photo expired" not in history_html

    # Retention never touches attendance recorded without a selfie.
    conn.execute("UPDATE attendances SET recorded_at=now()-interval '90 days'")
    assert c._loop.run_until_complete(purge(30, apply=True)) == (0, 0)
    assert conn.execute(
        "SELECT count(*) FROM attendances WHERE selfie_deleted_at IS NOT NULL"
    ).fetchone() == (0,)

    with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove optional selfie"):
        migrate(conn, "down", 3)


def test_selfie_policy_enabled_and_concurrent_switch(portal, monkeypatch):
    c, conn = portal
    owner = login(c, ADMIN)

    # Race 1: opened while off, Super Admin enables selfie before submit.
    employee_off = login(c, EMP)
    assert c.patch(API + "settings", headers=owner, json_data={"selfie_required": True}).ok
    denied = c.post(
        "/api/attendance/submit",
        headers=employee_off,
        json_data={"token": employee_off.token, "scan": employee_off.scan},
    )
    assert denied.status_code == 400
    assert "selfie is required" in denied.json()["error"].lower()

    # Enabled flow: login/attendance show camera, empty selfie rejected, valid selfie saved.
    ticket = CounterSession(c)
    login_html = ticket.page("/login").text
    assert "take a quick selfie" in login_html
    assert 'data-selfie-required="true"' in login_html

    conn.execute("UPDATE users SET shift_id=NULL WHERE role='EMPLOYEE'")
    employee_on = login(c, EMP)
    assert 'data-selfie-required="true"' in employee_on.attendance.text
    assert "<video" in employee_on.attendance.text
    assert 'id="retry"' in employee_on.attendance.text

    assert (
        c.post(
            "/api/attendance/submit",
            headers=employee_on,
            json_data={"token": employee_on.token, "scan": employee_on.scan, "selfie_base64": ""},
        ).status_code
        == 400
    )

    raw, encoded = sample_jpeg()
    sent = []
    with patch(
        "services.attendance_service.notify",
        side_effect=lambda org, text, photo, mime: sent.append((photo, mime)),
    ):
        saved = c.post(
            "/api/attendance/submit",
            headers=employee_on,
            json_data={
                "token": employee_on.token,
                "scan": employee_on.scan,
                "selfie_base64": encoded,
            },
        )
    assert saved.status_code == 201, saved.text
    assert sent == [(raw, "image/jpeg")]
    assert c.get(API + "selfies/" + saved.json()["id"], headers=owner).content == raw
    assert "data-photo=" in c.get("/admin/dashboard", headers=owner).text
    assert "data-photo=" in c.get("/admin/history", headers=owner).text

    # Race 2: opened while on, Super Admin disables selfie during upload -> cleans up unused file.
    conn.execute("UPDATE attendances SET token_window=token_window-1")
    employee_race = CounterSession(c, session=employee_on).open()
    store = attendance_service.backend("local")
    before_files = set(store.root.rglob("*.jpg"))
    real_put = store.put

    async def flip_off_during_upload(key, data, mime):
        await real_put(key, data, mime)
        conn.execute("UPDATE organizations SET selfie_required=false WHERE slug='main-street'")

    monkeypatch.setattr(store, "put", flip_off_during_upload)
    res = c.post(
        "/api/attendance/submit",
        headers=employee_race,
        json_data={
            "token": employee_race.token,
            "scan": employee_race.scan,
            "selfie_base64": encoded,
        },
    )
    assert res.status_code == 201, res.text
    assert conn.execute(
        "SELECT selfie_key FROM attendances WHERE id=%s", (res.json()["id"],)
    ).fetchone() == (None,)
    assert set(store.root.rglob("*.jpg")) == before_files


def test_scan_expiry_policy_defaults_permissions_and_window(delegated):
    c, conn, owner, _, (home, east, _) = delegated
    manager = login(c, MANAGER)
    employee = login(c, EMP)

    assert conn.execute(
        "SELECT scan_expiry_minutes FROM organizations WHERE id=%s", (home,)
    ).fetchone() == (5,)

    # Only Super Admin can change scan_expiry_minutes.
    assert (
        c.patch(
            API + "settings",
            headers=manager,
            query_params={"branch": east},
            json_data={"scan_expiry_minutes": 10},
        ).status_code
        == 403
    )
    assert (
        c.patch(
            API + "settings",
            headers=employee,
            json_data={"scan_expiry_minutes": 10},
        ).status_code
        == 403
    )
    for invalid in (0, -5, 31, True, False, 5.5, "0", "31", "5.5", "abc", "", None):
        assert (
            c.patch(
                API + "settings",
                headers=owner,
                json_data={"scan_expiry_minutes": invalid},
            ).status_code
            == 400
        )

    # Default 5-minute ticket lasts ~300s from scan exchange.
    default_scan = CounterSession(c)
    default_login = default_scan.page("/login").text
    exp = datetime.fromisoformat(re.search(r'data-expires="([^"]+)"', default_login)[1])
    now = datetime.fromisoformat(re.search(r'data-now="([^"]+)"', default_login)[1])
    assert 285 <= (exp - now).total_seconds() <= 305

    # Updating on home accepts string form values, isolates east, and logs only scan_expiry.update.
    assert c.patch(API + "settings", headers=owner, json_data={"scan_expiry_minutes": "10"}).ok
    assert c.patch(API + "settings", headers=owner, json_data={"scan_expiry_minutes": 10}).ok
    assert conn.execute(
        "SELECT scan_expiry_minutes FROM organizations WHERE id=%s", (home,)
    ).fetchone() == (10,)
    assert conn.execute(
        "SELECT scan_expiry_minutes FROM organizations WHERE id=%s", (east,)
    ).fetchone() == (5,)
    assert "10 min scan" in c.get("/admin/branches", headers=owner).text
    assert [
        r[0]
        for r in conn.execute(
            """SELECT action FROM audit_logs WHERE organization_id=%s
            AND action IN ('scan_expiry.update','settings.update') ORDER BY id""",
            (home,),
        )
    ] == ["scan_expiry.update"]

    ten_min_scan = CounterSession(c)
    ten_min_login = ten_min_scan.page("/login").text
    exp10 = datetime.fromisoformat(re.search(r'data-expires="([^"]+)"', ten_min_login)[1])
    now10 = datetime.fromisoformat(re.search(r'data-now="([^"]+)"', ten_min_login)[1])
    assert 585 <= (exp10 - now10).total_seconds() <= 605

    # Initial /scan redirect STILL enforces fresh 30-60s ESP32 window.
    stale_window = int(time.time()) // 30 - 4
    assert c.get("/scan", query_params=scan_params(window=stale_window)).status_code == 403

    # Once exchanged, a ticket stays usable past 60s (e.g. after 2 minutes of passkey setup)
    # until its configured expires_at elapses.
    active = login(c, EMP)
    from security.scans import scan_signature
    from security.totp import token_for_window

    old_window = int(time.time()) // 30 - 4
    old_sig = scan_signature("a" * 32, "DEMO-01", old_window, active.scan)
    conn.execute(
        "UPDATE counter_scans SET token_window=%s, signature=%s WHERE nonce=%s",
        (old_window, old_sig, active.scan),
    )
    old_token = token_for_window("a" * 32, old_window)
    assert (
        c.post(
            "/api/attendance/submit",
            headers=active,
            json_data={"token": old_token, "scan": active.scan},
        ).status_code
        == 201
    )

    # An expired ticket is still refused.
    expired = login(c, EMP)
    conn.execute(
        "UPDATE counter_scans SET expires_at=now()-interval '1 second' WHERE nonce=%s",
        (expired.scan,),
    )
    assert (
        c.post(
            "/api/attendance/submit",
            headers=expired,
            json_data={"token": expired.token, "scan": expired.scan},
        ).status_code
        == 403
    )
