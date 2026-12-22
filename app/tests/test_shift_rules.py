"""Verify shift end time enforcement, cutover geometry, snapshots, daily uniqueness and voiding."""

import base64
from datetime import UTC, datetime
from datetime import time as wall
from io import BytesIO
from zoneinfo import ZoneInfo

import psycopg
import pytest
from PIL import Image
from test_app import ADMIN, API, EMP, MANAGER, CounterSession, login

from routers import pages
from scripts.migrate import migrate
from services import attendance_service
from services.storage_service import backend

SUBMIT = "/api/attendance/submit"


def freeze(monkeypatch, instant):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(attendance_service, "datetime", FixedClock)
    monkeypatch.setattr(pages, "datetime", FixedClock)


def submit_scan(client, conn, employee, *, bump_window=False, selfie=None):
    if bump_window:
        conn.execute("DELETE FROM submission_limits")
        conn.execute(
            """WITH base AS (
                SELECT COALESCE(MAX(token_window), 0) AS top
                FROM attendances WHERE token_window < 1000000
            ),
            pending AS (
                SELECT id, row_number() OVER (ORDER BY recorded_at, id) AS seq
                FROM attendances WHERE token_window >= 1000000
            )
            UPDATE attendances a SET token_window = base.top + pending.seq
            FROM base, pending WHERE a.id = pending.id"""
        )
    session = CounterSession(client, session=employee).open()
    body = {"token": session.token, "scan": session.scan}
    if selfie is not None:
        body["selfie_base64"] = selfie
    response = client.post(SUBMIT, headers=session, json_data=body)
    return session, response


def test_shift_validation_duration_limits_and_assigned_delete_guard(portal):
    c, conn = portal
    admin = login(c, ADMIN)
    for bad_shift in (
        {"name": "Zero", "start_time": "08:00", "end_time": "08:00"},
        {"name": "SubMinute", "start_time": "08:00:00", "end_time": "08:00:30"},
        {"name": "TooLongDay", "start_time": "07:00", "end_time": "21:01"},
        {"name": "TooLongNight", "start_time": "07:00", "end_time": "01:00"},
        {"name": "Almost24h", "start_time": "08:00", "end_time": "07:59"},
    ):
        res = c.post(API + "shifts", headers=admin, json_data=bad_shift)
        assert res.status_code == 400, (bad_shift, res.text)
        assert "14 hours" in res.json()["error"].lower()

    # Valid edge durations: 1 minute, 14 hours daytime, 14 hours overnight, midnight start/end.
    for ok_shift in (
        {"name": "OneMin", "start_time": "08:00", "end_time": "08:01"},
        {"name": "LongDay", "start_time": "07:00", "end_time": "21:00"},
        {"name": "LongNight", "start_time": "19:00", "end_time": "09:00"},
        {"name": "Closing", "start_time": "16:00", "end_time": "00:00"},
        {"name": "EarlyMorning", "start_time": "00:00", "end_time": "08:00"},
    ):
        created = c.post(API + "shifts", headers=admin, json_data=ok_shift)
        assert created.status_code == 201, (ok_shift, created.text)
        assert c.delete(API + "shifts/" + created.json()["id"], headers=admin).ok

    # Partial PATCH validation rejects equal or >14h effective duration.
    created = c.post(
        API + "shifts",
        headers=admin,
        json_data={"name": "Office", "start_time": "08:00", "end_time": "17:00"},
    )
    assert created.status_code == 201
    path = API + "shifts/" + created.json()["id"]
    assert c.patch(path, headers=admin, json_data={"end_time": "08:00"}).status_code == 400
    assert c.patch(path, headers=admin, json_data={"start_time": "17:00"}).status_code == 400
    assert c.patch(path, headers=admin, json_data={"end_time": "23:00"}).status_code == 400
    assert c.patch(path, headers=admin, json_data={"start_time": "22:00", "end_time": "06:00"}).ok

    # Database CHECK constraint also blocks invalid durations directly.
    org_id = conn.execute("SELECT id FROM organizations WHERE slug='main-street'").fetchone()[0]
    with conn.transaction(force_rollback=True), pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO shifts(organization_id,name,start_time,end_time) VALUES(%s,'BadSQL','07:00','01:00')",
            (org_id,),
        )

    # Deleting a shift still assigned to staff is refused until staff are reassigned.
    day_id = conn.execute("SELECT id FROM shifts WHERE name='Day'").fetchone()[0]
    blocked_delete = c.delete(API + "shifts/" + str(day_id), headers=admin)
    assert blocked_delete.status_code == 409
    assert "assigned" in blocked_delete.json()["error"].lower()


def test_daytime_shift_blocks_early_checkout_and_same_day_duplicate(portal, monkeypatch):
    c, conn = portal
    admin = login(c, ADMIN)
    assert c.patch(API + "settings", headers=admin, json_data={"timezone": "Asia/Jakarta"}).ok
    zone = ZoneInfo("Asia/Jakarta")
    # Seeded Day shift is 08:00 to 16:00 (cutover at 01:00).
    employee = login(c, EMP)

    # 01:23 WIB clock in (early arrival).
    freeze(monkeypatch, datetime(2025, 6, 15, 1, 23, tzinfo=zone))
    _, check_in = submit_scan(c, conn, employee)
    assert check_in.status_code == 201, check_in.text
    assert check_in.json()["type"] == "CHECK_IN"
    assert check_in.json()["completed_today"] is False

    # 01:24 WIB clock out attempt -> blocked with early_checkout code and scan left unused.
    freeze(monkeypatch, datetime(2025, 6, 15, 1, 24, tzinfo=zone))
    early_scan, early = submit_scan(c, conn, employee, bump_window=True)
    assert early.status_code == 409
    assert early.json()["code"] == "early_checkout"
    assert "16:00" in early.json()["error"]
    assert early.json()["scheduled"].startswith("2025-06-15T16:00:00+07:00")
    assert not conn.execute(
        "SELECT submitted FROM counter_scans WHERE nonce=%s", (early_scan.scan,)
    ).fetchone()[0]

    # 15:59:59 WIB -> still blocked; reusing the SAME scan at 16:00:00 succeeds without rescanning!
    freeze(monkeypatch, datetime(2025, 6, 15, 15, 59, 59, tzinfo=zone))
    skew_scan, still_early = submit_scan(c, conn, employee, bump_window=True)
    assert still_early.status_code == 409
    assert still_early.json()["code"] == "early_checkout"

    freeze(monkeypatch, datetime(2025, 6, 15, 16, 0, 0, tzinfo=zone))
    check_out = c.post(
        SUBMIT,
        headers=skew_scan,
        json_data={"token": skew_scan.token, "scan": skew_scan.scan},
    )
    assert check_out.status_code == 201, check_out.text
    assert check_out.json()["type"] == "CHECK_OUT"
    assert check_out.json()["completed_today"] is True

    # Same day 16:05 WIB -> attendance page shows Done Today and submit is rejected.
    freeze(monkeypatch, datetime(2025, 6, 15, 16, 5, tzinfo=zone))
    repeat_page, repeat = submit_scan(c, conn, employee, bump_window=True)
    assert "Done Today" in repeat_page.attendance.text
    assert "Attendance complete" in repeat_page.attendance.text
    assert 'data-done="true"' in repeat_page.attendance.text
    assert 'data-token=""' in repeat_page.attendance.text
    assert repeat.status_code == 409
    assert "already completed" in repeat.json()["error"].lower()
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 2

    # Next day 08:00 WIB -> new check in succeeds.
    freeze(monkeypatch, datetime(2025, 6, 16, 8, 0, tzinfo=zone))
    _, next_day = submit_scan(c, conn, employee, bump_window=True)
    assert next_day.status_code == 201, next_day.text
    assert next_day.json()["type"] == "CHECK_IN"
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 3


def test_overnight_closing_and_midnight_start_shifts_have_no_deadlock_or_instant_duplicate(
    portal, monkeypatch
):
    c, conn = portal
    admin = login(c, ADMIN)
    assert c.patch(API + "settings", headers=admin, json_data={"timezone": "Asia/Jakarta"}).ok
    zone = ZoneInfo("Asia/Jakarta")
    night_id = conn.execute("SELECT id FROM shifts WHERE name='Night'").fetchone()[0]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (night_id,))
    employee = login(c, EMP)

    # 1. Night shift 22:00 to 06:00 (cutover 15:00).
    freeze(monkeypatch, datetime(2025, 6, 15, 22, 5, tzinfo=zone))
    _, first_in = submit_scan(c, conn, employee)
    assert first_in.status_code == 201

    freeze(monkeypatch, datetime(2025, 6, 16, 5, 59, tzinfo=zone))
    _, early = submit_scan(c, conn, employee, bump_window=True)
    assert early.status_code == 409
    assert "06:00" in early.json()["error"]

    # Checkout at 06:05 stays Done Today (no 1ms cliff) and blocks accidental rescan at 06:06!
    freeze(monkeypatch, datetime(2025, 6, 16, 6, 5, tzinfo=zone))
    _, first_out = submit_scan(c, conn, employee, bump_window=True)
    assert first_out.status_code == 201
    assert first_out.json()["completed_today"] is True

    freeze(monkeypatch, datetime(2025, 6, 16, 6, 6, tzinfo=zone))
    accidental_page, accidental = submit_scan(c, conn, employee, bump_window=True)
    assert "Done Today" in accidental_page.attendance.text
    assert accidental.status_code == 409

    # Night 2 at 22:00 WIB (past 15:00 cutover) opens cleanly!
    freeze(monkeypatch, datetime(2025, 6, 16, 22, 0, tzinfo=zone))
    _, second_in = submit_scan(c, conn, employee, bump_window=True)
    assert second_in.status_code == 201

    freeze(monkeypatch, datetime(2025, 6, 17, 6, 0, tzinfo=zone))
    _, second_out = submit_scan(c, conn, employee, bump_window=True)
    assert second_out.status_code == 201
    assert second_out.json()["completed_today"] is True

    # 2. Closing shift 16:00 to 00:00 (cutover 09:00): post-midnight rescan is blocked, next day works.
    closing_id = c.post(
        API + "shifts",
        headers=admin,
        json_data={"name": "Closing", "start_time": "16:00", "end_time": "00:00"},
    ).json()["id"]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (closing_id,))
    freeze(monkeypatch, datetime(2025, 6, 18, 16, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 18, 23, 59, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 409
    freeze(monkeypatch, datetime(2025, 6, 19, 0, 5, tzinfo=zone))
    close_out = submit_scan(c, conn, employee, bump_window=True)[1]
    assert close_out.status_code == 201 and close_out.json()["completed_today"] is True
    freeze(monkeypatch, datetime(2025, 6, 19, 0, 6, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 409
    freeze(monkeypatch, datetime(2025, 6, 19, 16, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 20, 0, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # 3. Midnight-start shift 00:00 to 08:00 (cutover 17:00 prev day): arriving 5 min early at 23:55
    # maps to tomorrow's shift with 0 lateness and enforces 08:00 end time!
    early_id = c.post(
        API + "shifts",
        headers=admin,
        json_data={"name": "Early", "start_time": "00:00", "end_time": "08:00"},
    ).json()["id"]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (early_id,))
    freeze(monkeypatch, datetime(2025, 6, 21, 0, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 21, 8, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    freeze(monkeypatch, datetime(2025, 6, 21, 23, 55, tzinfo=zone))
    _, early_arrival = submit_scan(c, conn, employee, bump_window=True)
    assert early_arrival.status_code == 201, early_arrival.text
    assert early_arrival.json()["late_minutes"] == 0
    assert early_arrival.json()["shift"]["scheduled"] == "2025-06-22T08:00:00+07:00"

    freeze(monkeypatch, datetime(2025, 6, 21, 23, 56, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 409
    freeze(monkeypatch, datetime(2025, 6, 22, 8, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201


def test_evening_shift_14h_shift_snapshot_immunity_and_forgotten_checkout(portal, monkeypatch):
    c, conn = portal
    admin = login(c, ADMIN)
    assert c.patch(API + "settings", headers=admin, json_data={"timezone": "Asia/Jakarta"}).ok
    zone = ZoneInfo("Asia/Jakarta")
    employee = login(c, EMP)

    # 1. Evening shift 14:00 to 22:00 (cutover 07:00): earliest check in at 07:00 never deadlocks!
    evening_id = c.post(
        API + "shifts",
        headers=admin,
        json_data={"name": "Evening", "start_time": "14:00", "end_time": "22:00"},
    ).json()["id"]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (evening_id,))
    freeze(monkeypatch, datetime(2025, 6, 10, 7, 0, tzinfo=zone))
    _, ev_in = submit_scan(c, conn, employee)
    assert ev_in.status_code == 201
    assert ev_in.json()["shift"]["scheduled"] == "2025-06-10T22:00:00+07:00"
    assert ev_in.json()["shift"]["deadline"] == "2025-06-10T16:00:00+00:00"  # 23:00 WIB (1h margin)
    freeze(monkeypatch, datetime(2025, 6, 10, 22, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # 2. Forgotten evening checkout does NOT hijack next morning clock in (past 07:00 cutover).
    freeze(monkeypatch, datetime(2025, 6, 11, 17, 0, tzinfo=zone))
    _, forgotten = submit_scan(c, conn, employee, bump_window=True)
    assert forgotten.status_code == 201
    # Next morning 08:00 (15h later, but past 07:00 cutover -> 10h past 22:00 shift end):
    # starts Jun 12 CHECK_IN instead of logging a bogus 15h CHECK_OUT for Jun 11!
    freeze(monkeypatch, datetime(2025, 6, 12, 8, 0, tzinfo=zone))
    _, next_in = submit_scan(c, conn, employee, bump_window=True)
    assert next_in.status_code == 201
    assert next_in.json()["type"] == "CHECK_IN"
    # Manager can still add the actual 22:00 manual checkout for Jun 11 cleanly.
    fix = c.post(
        API + "history/" + forgotten.json()["id"] + "/checkout",
        headers=admin,
        json_data={"checkout": "2025-06-11T22:00", "reason": "Forgot to clock out"},
    )
    assert fix.status_code == 201, fix.text
    freeze(monkeypatch, datetime(2025, 6, 12, 22, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # 3. 14-hour shift 07:00 to 21:00 (cutover 06:00): arriving 1h early still leaves 1h to clock out.
    long_id = c.post(
        API + "shifts",
        headers=admin,
        json_data={"name": "Long14", "start_time": "07:00", "end_time": "21:00"},
    ).json()["id"]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (long_id,))
    freeze(monkeypatch, datetime(2025, 6, 13, 6, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 13, 21, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # 4. Mid-shift reassignment (Day -> Night and Night -> Day) uses check-in snapshot!
    day_id = conn.execute("SELECT id FROM shifts WHERE name='Day'").fetchone()[0]
    night_id = conn.execute("SELECT id FROM shifts WHERE name='Night'").fetchone()[0]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (day_id,))
    freeze(monkeypatch, datetime(2025, 6, 14, 8, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    # Switch employee to Night shift mid-day for tomorrow -> 16:00 checkout still succeeds (no deadlock)!
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (night_id,))
    freeze(monkeypatch, datetime(2025, 6, 14, 16, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # Night shift check-in -> switch to Day shift mid-night -> 02:00 early checkout STILL blocked!
    freeze(monkeypatch, datetime(2025, 6, 15, 22, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (day_id,))
    freeze(monkeypatch, datetime(2025, 6, 16, 2, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 409
    freeze(monkeypatch, datetime(2025, 6, 16, 6, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201


def test_monthly_report_uses_attendance_date_and_dst_gap_resolves_cleanly(portal, monkeypatch):
    c, conn = portal
    admin = login(c, ADMIN)
    assert c.patch(API + "settings", headers=admin, json_data={"timezone": "Asia/Jakarta"}).ok
    zone = ZoneInfo("Asia/Jakarta")
    night_id = conn.execute("SELECT id FROM shifts WHERE name='Night'").fetchone()[0]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (night_id,))
    employee = login(c, EMP)

    # Night 1: late check in after midnight (Jun 16 00:10 -> attendance_date Jun 15).
    freeze(monkeypatch, datetime(2025, 6, 16, 0, 10, tzinfo=zone))
    assert submit_scan(c, conn, employee)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 16, 6, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    # Night 2: on-time check in same calendar date (Jun 16 22:00 -> attendance_date Jun 16).
    freeze(monkeypatch, datetime(2025, 6, 16, 22, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 17, 6, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True)[1].status_code == 201

    report = c.get(
        API + "reports/monthly", headers=admin, query_params={"month": "2025-06", "format": "json"}
    ).json()
    assert report[0]["attendance_days"] == 2

    # DST spring-forward gap in America/New_York (2026-03-08 skips 02:00 to 03:00):
    # scheduled_shift_end formats the real resolved wall time (03:30 EDT), not skipped 02:30.
    ny = ZoneInfo("America/New_York")
    gap_shift = {"start_time": wall(22, 0), "end_time": wall(2, 30)}
    resolved = attendance_service.scheduled_shift_end(
        datetime(2026, 3, 7, 22, 0, tzinfo=ny), gap_shift, "America/New_York"
    )
    assert resolved.strftime("%H:%M") == "03:30"
    assert resolved.astimezone(UTC) == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)


def test_super_admin_void_shift_permissions_cleanup_and_reopen(delegated, monkeypatch):
    c, conn, owner, manager_id, (home, east, _) = delegated
    assert c.patch(
        API + "admins/" + manager_id, headers=owner, json_data={"branch_ids": [home, east]}
    ).ok
    assert c.patch(API + "settings", headers=owner, json_data={"selfie_required": True}).ok
    manager = login(c, MANAGER)
    foreign = login(c, {**ADMIN, "email": "second@example.test"})
    zone = ZoneInfo("UTC")

    img = BytesIO()
    Image.new("RGB", (64, 64), "green").save(img, "JPEG")
    selfie = base64.b64encode(img.getvalue()).decode()

    employee = login(c, EMP)
    freeze(monkeypatch, datetime(2025, 6, 15, 8, 0, tzinfo=zone))
    _, check_in = submit_scan(c, conn, employee, selfie=selfie)
    assert check_in.status_code == 201
    check_in_id = check_in.json()["id"]
    manual = c.post(
        API + "history/" + check_in_id + "/checkout",
        headers=owner,
        json_data={"checkout": "2025-06-15T10:00", "reason": "Wrong scan"},
    )
    assert manual.status_code == 201

    # Employee is now blocked for Jun 15, and regular manager / employee / foreign owner cannot void.
    freeze(monkeypatch, datetime(2025, 6, 15, 11, 0, tzinfo=zone))
    assert submit_scan(c, conn, employee, bump_window=True, selfie=selfie)[1].status_code == 409
    void_path = API + "history/" + check_in_id + "/void"
    assert c.post(void_path, headers=employee).status_code == 403
    assert c.post(void_path, headers=manager, query_params={"branch": home}).status_code == 403
    assert c.post(void_path, headers=foreign, json_data={"reason": "Wrong scan"}).status_code == 404

    # History page shows Void Shift only to Super Admin, not regular branch manager.
    history_params = {"branch": home, "from": "2025-06-15", "to": "2025-06-15"}
    assert "Void Shift" in c.get("/admin/history", headers=owner, query_params=history_params).text
    assert (
        "Void Shift"
        not in c.get("/admin/history", headers=manager, query_params=history_params).text
    )

    # Super Admin voids the shift: requires reason, deletes both rows, cleans up selfie,
    # writes readable audit log detail, and reopens the day.
    assert c.post(void_path, headers=owner, json_data={}).status_code == 400
    assert c.post(void_path, headers=owner, json_data={"reason": "   "}).status_code == 400
    store = backend("local")
    assert list(store.root.rglob("*.jpg"))
    voided = c.post(void_path, headers=owner, json_data={"reason": "Wrong scan"})
    assert voided.status_code == 200 and voided.json() == {"ok": True, "removed": 2}
    assert conn.execute("SELECT count(*) FROM attendances").fetchone()[0] == 0
    assert not list(store.root.rglob("*.jpg"))
    audit_row = conn.execute(
        "SELECT detail FROM audit_logs WHERE action='attendance.void' AND target_id=%s",
        (check_in_id,),
    ).fetchone()
    assert audit_row and "Alex Rivera" in audit_row[0] and "Wrong scan" in audit_row[0]
    audit_page = c.get("/admin/audit", headers=owner, query_params={"search": "Wrong scan"}).text
    assert "Alex Rivera" in audit_page and "Wrong scan" in audit_page

    # Employee can now clock in cleanly for Jun 15!
    _, reopened = submit_scan(c, conn, employee, selfie=selfie)
    assert reopened.status_code == 201
    assert reopened.json()["type"] == "CHECK_IN"


def test_unassigned_shift_manager_early_checkout_and_missed_checkout_block_same_day_duplicate(
    portal, monkeypatch
):
    c, conn = portal
    admin = login(c, ADMIN)
    zone = ZoneInfo("UTC")

    # 1. Manager manual checkout before shift end is allowed, and blocks a second clock in today.
    employee = login(c, EMP)
    freeze(monkeypatch, datetime(2025, 6, 15, 8, 5, tzinfo=zone))
    _, check_in = submit_scan(c, conn, employee)
    assert check_in.status_code == 201
    manual = c.post(
        API + "history/" + check_in.json()["id"] + "/checkout",
        headers=admin,
        json_data={"checkout": "2025-06-15T11:00", "reason": "Approved medical leave"},
    )
    assert manual.status_code == 201

    freeze(monkeypatch, datetime(2025, 6, 15, 13, 0, tzinfo=zone))
    _, duplicate_after_manual = submit_scan(c, conn, employee, bump_window=True)
    assert duplicate_after_manual.status_code == 409

    # 2. Missed clock out (>16h old) still prevents a second check in on the same day.
    freeze(monkeypatch, datetime(2025, 6, 16, 1, 0, tzinfo=zone))
    _, early_in = submit_scan(c, conn, employee, bump_window=True)
    assert early_in.status_code == 201
    freeze(monkeypatch, datetime(2025, 6, 16, 18, 0, tzinfo=zone))
    missed_page, missed_dup = submit_scan(c, conn, employee, bump_window=True)
    assert "Missed Clock Out" in missed_page.attendance.text
    assert "Clock in already recorded" in missed_page.attendance.text
    assert missed_dup.status_code == 409
    assert "already clocked in today" in missed_dup.json()["error"].lower()

    # 3. Unassigned shift allows immediate checkout (even if assigned a shift mid-shift!), then blocks duplicate.
    conn.execute("UPDATE users SET shift_id=NULL WHERE role='EMPLOYEE'")
    freeze(monkeypatch, datetime(2025, 6, 17, 1, 23, tzinfo=zone))
    _, free_in = submit_scan(c, conn, employee, bump_window=True)
    assert free_in.status_code == 201
    day_id = conn.execute("SELECT id FROM shifts WHERE name='Day'").fetchone()[0]
    conn.execute("UPDATE users SET shift_id=%s WHERE role='EMPLOYEE'", (day_id,))
    freeze(monkeypatch, datetime(2025, 6, 17, 1, 24, tzinfo=zone))
    _, free_out = submit_scan(c, conn, employee, bump_window=True)
    assert free_out.status_code == 201
    assert free_out.json()["completed_today"] is True
    freeze(monkeypatch, datetime(2025, 6, 17, 1, 25, tzinfo=zone))
    _, free_dup = submit_scan(c, conn, employee, bump_window=True)
    assert free_dup.status_code == 409


def test_db_unique_index_and_dirty_upgrade_migration_edge_cases(portal, monkeypatch):
    c, conn = portal
    emp_id, org_id, dev_id = conn.execute(
        """SELECT u.id, u.organization_id, d.id FROM users u
        JOIN devices d ON d.organization_id=u.organization_id
        WHERE u.role='EMPLOYEE'"""
    ).fetchone()

    # Database unique index directly rejects duplicate (user_id, attendance_date, type).
    with conn.transaction(force_rollback=True):
        conn.execute(
            """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,token_window)
            VALUES(%s,%s,%s,'CHECK_IN','2025-06-20T08:00Z','2025-06-20',10)""",
            (org_id, emp_id, dev_id),
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,token_window)
                VALUES(%s,%s,%s,'CHECK_IN','2025-06-20T09:00Z','2025-06-20',11)""",
                (org_id, emp_id, dev_id),
            )

    # Case A: Upgrade mid-day when employee had an earlier completed pair (01:23 -> 01:24)
    # AND an open 2nd check-in (08:00) -> 2nd check-in can still self clock out at 16:00!
    migrate(conn, "down", 2)
    for idx, (kind, ts) in enumerate(
        [
            ("CHECK_IN", datetime(2025, 6, 20, 1, 23, tzinfo=UTC)),
            ("CHECK_OUT", datetime(2025, 6, 20, 1, 24, tzinfo=UTC)),
            ("CHECK_IN", datetime(2025, 6, 20, 8, 0, tzinfo=UTC)),
        ],
        start=1,
    ):
        conn.execute(
            """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,token_window)
            VALUES(%s,%s,%s,%s,%s,%s)""",
            (org_id, emp_id, dev_id, kind, ts, idx),
        )
    migrate(conn, "up")
    backfilled = conn.execute(
        "SELECT type, attendance_date IS NOT NULL, scheduled_end_at IS NOT NULL FROM attendances ORDER BY recorded_at"
    ).fetchall()
    assert backfilled == [
        ("CHECK_IN", True, True),
        ("CHECK_OUT", True, False),
        ("CHECK_IN", False, True),
    ]

    freeze(monkeypatch, datetime(2025, 6, 20, 16, 0, tzinfo=UTC))
    employee = login(c, EMP)
    assert "Clock Out Now" in employee.attendance.text
    _, second_out = submit_scan(c, conn, employee, bump_window=True)
    assert second_out.status_code == 201, second_out.text
    assert second_out.json()["type"] == "CHECK_OUT"
    assert second_out.json()["completed_today"] is True

    # After closing, employee cannot clock in again on Jun 20.
    freeze(monkeypatch, datetime(2025, 6, 20, 16, 5, tzinfo=UTC))
    _, dup = submit_scan(c, conn, employee, bump_window=True)
    assert dup.status_code == 409

    # Case B: Pre-upgrade night-shift duplicate at Jun 22 01:00 (NULL attendance_date, belongs to Jun 21)
    # must NOT falsely block Jun 22 22:00 check in!
    night_id = conn.execute("SELECT id FROM shifts WHERE name='Night'").fetchone()[0]
    conn.execute("UPDATE users SET shift_id=%s WHERE id=%s", (night_id, emp_id))
    conn.execute(
        """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,token_window)
        VALUES
        (%s,%s,%s,'CHECK_IN','2025-06-21T22:00Z','2025-06-21',100),
        (%s,%s,%s,'CHECK_OUT','2025-06-21T22:05Z','2025-06-21',101),
        (%s,%s,%s,'CHECK_IN','2025-06-22T01:00Z',NULL,102),
        (%s,%s,%s,'CHECK_OUT','2025-06-22T06:00Z',NULL,103)""",
        (org_id, emp_id, dev_id) * 4,
    )
    freeze(monkeypatch, datetime(2025, 6, 22, 22, 0, tzinfo=UTC))
    _, night_next = submit_scan(c, conn, employee, bump_window=True)
    assert night_next.status_code == 201, night_next.text
    assert night_next.json()["type"] == "CHECK_IN"


def test_history_report_deadline_parity_upload_clock_and_shift_404_codes(portal, monkeypatch):
    c, conn = portal
    admin = login(c, ADMIN)
    org_id, emp_id, dev_id = conn.execute(
        """SELECT u.organization_id, u.id, d.id FROM users u
        JOIN devices d ON d.organization_id=u.organization_id WHERE u.role='EMPLOYEE'"""
    ).fetchone()

    # 1. History & Report classify scheduled shift as Incomplete once scheduled_end + 9h passes
    # even before recorded_at + 16h!
    conn.execute(
        """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,scheduled_end_at,token_window)
        VALUES(%s,%s,%s,'CHECK_IN',now()-interval '13 hours',current_date-1,now()-interval '10 hours',50)""",
        (org_id, emp_id, dev_id),
    )
    today = datetime.now(UTC).date()
    hist = c.get(
        API + "history",
        headers=admin,
        query_params={
            "from": (today.replace(day=1)).isoformat() if today.day > 2 else "2020-01-01",
            "to": today.isoformat(),
        },
    )
    # Use a 3-day range around today so it works even on day 1 of a month.
    from datetime import timedelta

    hist = c.get(
        API + "history",
        headers=admin,
        query_params={
            "from": (today - timedelta(days=2)).isoformat(),
            "to": today.isoformat(),
        },
    ).json()
    rec = hist["records"][0]
    assert rec["incomplete"] is True and rec["in_progress"] is False
    assert rec["max_checkout"] is not None
    check_in_month = (datetime.now(UTC) - timedelta(hours=13)).strftime("%Y-%m")
    rep = c.get(
        API + "reports/monthly", headers=admin, query_params={"month": check_in_month}
    ).json()
    assert rep[0]["incomplete_shifts"] == 1

    # 2. Inactive employee with ONLY a cross-month CHECK_OUT in March does NOT appear in March report.
    conn.execute("DELETE FROM attendances")
    conn.execute(
        """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,token_window)
        VALUES
        (%s,%s,%s,'CHECK_IN','2025-02-28T22:00Z','2025-02-28',60),
        (%s,%s,%s,'CHECK_OUT','2025-03-01T06:00Z','2025-02-28',61)""",
        (org_id, emp_id, dev_id) * 2,
    )
    conn.execute("UPDATE users SET is_active=false WHERE id=%s", (emp_id,))
    assert (
        c.get(API + "reports/monthly", headers=admin, query_params={"month": "2025-03"}).json()
        == []
    )
    feb = c.get(API + "reports/monthly", headers=admin, query_params={"month": "2025-02"}).json()
    assert len(feb) == 1 and feb[0]["worked_hours"] == 8

    # 3. /api/attendance/shift distinguishes shift_expired vs shift_voided.
    conn.execute("UPDATE users SET is_active=true WHERE id=%s", (emp_id,))
    old_id = conn.execute("SELECT id FROM attendances WHERE type='CHECK_IN' LIMIT 1").fetchone()[0]
    employee = login(c, EMP)
    expired = c.get(
        "/api/attendance/shift", headers=employee, query_params={"check_in": str(old_id)}
    )
    assert expired.status_code == 404 and expired.json()["code"] == "shift_expired"
    assert expired.json()["server_now"]
    missing = c.get(
        "/api/attendance/shift",
        headers=employee,
        query_params={"check_in": "00000000-0000-0000-0000-000000000000"},
    )
    assert missing.status_code == 404 and missing.json()["code"] == "shift_voided"

    # 4. Pre-upload early checkout check avoids uploading selfie to storage.
    conn.execute("DELETE FROM attendances")
    assert c.patch(API + "settings", headers=admin, json_data={"selfie_required": True}).ok
    img = BytesIO()
    Image.new("RGB", (64, 64), "green").save(img, "JPEG")
    selfie = base64.b64encode(img.getvalue()).decode()
    zone = ZoneInfo("UTC")
    with monkeypatch.context() as mp:
        freeze(mp, datetime(2025, 6, 15, 8, 0, tzinfo=zone))
        assert submit_scan(c, conn, employee, bump_window=True, selfie=selfie)[1].status_code == 201

        store = backend("local")
        before_files = set(store.root.rglob("*.jpg"))
        put_calls = 0
        real_put = store.put

        async def tracked_put(key, data, mime):
            nonlocal put_calls
            put_calls += 1
            await real_put(key, data, mime)

        mp.setattr(store, "put", tracked_put)
        freeze(mp, datetime(2025, 6, 15, 10, 0, tzinfo=zone))
        _, early = submit_scan(c, conn, employee, bump_window=True, selfie=selfie)
        assert early.status_code == 409 and early.json()["code"] == "early_checkout"
        assert put_calls == 0 and set(store.root.rglob("*.jpg")) == before_files

    # 5. Dashboard Today Activity includes active overnight check-in from yesterday.
    conn.execute("DELETE FROM attendances")
    # Choose an IANA Etc/GMT offset where local wall time is currently 01:xx so a check-in
    # 3 hours ago is always both prior_day (yesterday 22:xx) and in_progress.
    offset = (1 - datetime.now(UTC).hour) % 24
    if offset > 14:
        offset -= 24
    tz_name = "Etc/GMT" if offset == 0 else f"Etc/GMT{-offset:+d}"
    assert c.patch(API + "settings", headers=admin, json_data={"timezone": tz_name}).ok
    conn.execute(
        """INSERT INTO attendances(organization_id,user_id,device_id,type,recorded_at,attendance_date,scheduled_end_at,token_window)
        VALUES(%s,%s,%s,'CHECK_IN',now()-interval '3 hours',current_date-1,now()+interval '5 hours',77)""",
        (org_id, emp_id, dev_id),
    )
    dash = c.get("/admin/dashboard", headers=admin).text
    assert "Alex Rivera" in dash and "In Progress" in dash
