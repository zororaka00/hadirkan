"""Real WebAuthn signatures against the portal and an isolated PostgreSQL schema."""

import json
import re
import secrets
from hashlib import sha256

import cbor2
import psycopg
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from test_app import ADMIN, API, BRANCH, EMP, CounterSession, login
from webauthn.helpers import bytes_to_base64url as encode

from scripts.migrate import migrate
from scripts.seed import seed

BASE = "/api/auth/employee/passkey/"


class Authenticator:
    """Disposable discoverable ES256 credential, including a zero-counter sync mode."""

    def __init__(self):
        self.secret = ec.generate_private_key(ec.SECP256R1())
        self.id = secrets.token_bytes(32)

    def response(
        self,
        options,
        *,
        flags=13,
        count=0,
        origin="https://attendance.test",
        rp="attendance.test",
        cross_origin=False,
    ):
        creating = "user" in options
        client = json.dumps(
            {
                "type": "webauthn.create" if creating else "webauthn.get",
                "challenge": options["challenge"],
                "origin": origin,
                "crossOrigin": cross_origin,
            }
        ).encode()
        auth = sha256(rp.encode()).digest() + bytes([flags | (64 if creating else 0)])
        auth += count.to_bytes(4, "big")
        response = {"clientDataJSON": encode(client)}
        if creating:
            self.handle = options["user"]["id"]
            point = self.secret.public_key().public_numbers()
            key = {
                1: 2,
                3: -7,
                -1: 1,
                -2: point.x.to_bytes(32, "big"),
                -3: point.y.to_bytes(32, "big"),
            }
            auth += bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cbor2.dumps(key)
            response["attestationObject"] = encode(
                cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth})
            )
        else:
            signature = self.secret.sign(auth + sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
            response.update(
                authenticatorData=encode(auth), signature=encode(signature), userHandle=self.handle
            )
        return {
            "id": encode(self.id),
            "rawId": encode(self.id),
            "type": "public-key",
            "response": response,
        }


def options(ticket):
    page = ticket.page("/login")
    assert page.ok and "passkeys.js?v=" in page.text
    result = json.loads(re.search(r"data-options='([^']+)'", page.text)[1])
    assert result["rpId"] == "attendance.test" and result["userVerification"] == "required"
    assert not result.get("allowCredentials") and "user" not in result
    return result


def post(ticket, credential, action="login", **headers):
    return ticket.client.post(
        BASE + action,
        headers={**ticket, **headers},
        json_data={"credential": credential, "scan": ticket.scan},
    )


def signed_in(ticket, response):
    assert response.status_code == 200 and response.json() == {"role": "EMPLOYEE"}, response.text
    cookie = response.headers.get("set-cookie")
    assert "Max-Age=1800" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    ticket["Cookie"] = ticket["Cookie"].split(";")[0] + "; " + cookie.split(";")[0]
    return ticket.open()


@pytest.fixture
def staff(empty_portal):
    client, conn = empty_portal
    seed(conn, ADMIN["password"], EMP["pin"], "a" * 32)
    return client, conn, Authenticator()


def enroll(client, key, **kwargs):
    ticket = CounterSession(client)
    options(ticket)
    start = ticket.authenticate(EMP)
    assert start.status_code == 202 and not start.headers.get("set-cookie")
    creation = start.json()["registration"]
    assert creation["rp"]["id"] == "attendance.test"
    assert creation["authenticatorSelection"] == {
        "authenticatorAttachment": "platform",
        "residentKey": "required",
        "requireResidentKey": True,
        "userVerification": "required",
    }
    credential = key.response(creation, **kwargs)
    return signed_in(ticket, post(ticket, credential, "register"))


def test_passkey_attendance_and_repeat_scan(staff):
    client, conn, key = staff
    first = enroll(client, key)
    submit = "/api/attendance/submit"
    assert "<video" not in first.attendance.text
    assert (
        client.post(
            submit, headers=first, json_data={"token": first.token, "scan": first.scan}
        ).status_code
        == 201
    )
    again = CounterSession(client, session=first)
    assert again.destination.startswith("/login?")
    assert again.authenticate(EMP).status_code == 401
    assert again.page("/attendance").headers.get("location") == again.destination
    credential = key.response(options(again))
    signed_in(again, post(again, credential))
    assert "Clock Out Now" in again.attendance.text
    assert post(again, credential).status_code == 403
    # The passkey alone, a stale signature, or another browser cannot sign in.
    ticket = CounterSession(client)
    fresh = key.response(options(ticket))
    assert post(ticket, fresh, Cookie=first["Cookie"]).status_code == 403
    assert post(ticket, fresh, Origin="https://other.test").status_code == 403
    assert post(ticket, credential).status_code == 401
    assert post(ticket, fresh).status_code == 403
    assert conn.execute("SELECT count(*) FROM attendances WHERE selfie_key IS NULL").fetchone() == (
        1,
    )
    with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove optional selfie"):
        migrate(conn, "down", 4)
    with conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM attendances")
        with pytest.raises(psycopg.errors.RaiseException, match="Cannot remove passkeys"):
            migrate(conn, "down", 5)


def test_enrollment_requires_pin_and_live_ticket(staff):
    client, conn, key = staff
    ticket = CounterSession(client)
    options(ticket)
    assert post(ticket, {}, "register").status_code == 403
    assert ticket.authenticate({**EMP, "pin": "999999"}).status_code == 401
    pending = ticket.authenticate(EMP).json()["registration"]
    assert ticket.page("/attendance").headers.get("location") == ticket.destination
    assert client.get("/api/auth/session", headers=ticket).status_code == 401
    assert post(ticket, key.response(pending), "login").status_code == 403
    # Oversized payloads fail with 413 before consuming the pending challenge.
    assert post(ticket, {"padding": "x" * 33000}, "register").status_code == 413
    assert post(ticket, key.response(pending, flags=1), "register").status_code == 401
    assert post(ticket, key.response(pending), "register").status_code == 403
    pending = ticket.authenticate(EMP).json()["registration"]
    conn.execute("UPDATE counter_scans SET expires_at=now()")
    assert post(ticket, key.response(pending), "register").status_code == 403
    assert conn.execute("SELECT count(*) FROM users WHERE passkey_id IS NOT NULL").fetchone() == (
        0,
    )


def test_registration_races_and_reset_during_setup(staff):
    client, conn, key = staff
    owner = login(client, ADMIN)
    row = client.get(API + "employees", headers=owner).json()[0]
    path = API + "employees/" + row["id"]
    ticket = CounterSession(client)
    pending = ticket.authenticate(EMP).json()["registration"]
    assert client.patch(path, headers=owner, json_data={"pin": EMP["pin"]}).ok
    assert post(ticket, key.response(pending), "register").status_code == 401
    second = CounterSession(client)
    pending = second.authenticate(EMP).json()["registration"]
    other = Authenticator()
    enroll(client, key)
    assert post(second, other.response(pending), "register").status_code == 401
    assert conn.execute("SELECT passkey_id FROM users WHERE role='EMPLOYEE'").fetchone() == (
        key.id,
    )


def test_reject_invalid_assertions_and_inactive_accounts(staff):
    client, conn, key = staff
    enroll(client, key, count=1)
    for changes in (
        {"flags": 9},
        {"flags": 12},
        {"flags": 5},
        {"origin": "https://other.test"},
        {"rp": "other.test"},
        {"cross_origin": True},
        {"count": 1},
    ):
        ticket = CounterSession(client)
        result = post(ticket, key.response(options(ticket), **{"count": 2, **changes}))
        assert result.status_code == 401 and not result.headers.get("set-cookie")
    for field in ("userHandle", "signature", "clientDataJSON"):
        ticket = CounterSession(client)
        credential = key.response(options(ticket), count=2)
        credential["response"][field] = encode(b"wrong")
        assert post(ticket, credential).status_code == 401
    ticket = CounterSession(client)
    signed_in(ticket, post(ticket, key.response(options(ticket), count=2)))
    assert conn.execute(
        "SELECT passkey_sign_count FROM users WHERE role='EMPLOYEE'"
    ).fetchone() == (2,)
    for change in ("locked_until=now()+interval '5 minutes'", "locked_until=NULL,is_active=false"):
        ticket = CounterSession(client)
        credential = key.response(options(ticket), count=3)
        conn.execute("UPDATE users SET " + change + " WHERE role='EMPLOYEE'")
        assert post(ticket, credential).status_code == 401


def test_admin_controls_fallback_and_recovery(staff):
    client, conn, key = staff
    first = enroll(client, key)
    owner = login(client, ADMIN)
    row = client.get(API + "employees", headers=owner).json()[0]
    assert row["has_passkey"] and not row["pin_login_allowed"]
    assert not {"passkey_id", "passkey_public_key", "pin_hash"} & row.keys()
    assert "Allow PIN sign in" in client.get("/admin/employees", headers=owner).text
    path = API + "employees/" + row["id"]
    reset = {"reset_passkey": True, "pin": "345678"}
    assert client.patch(path, headers=first, json_data=reset).status_code == 403
    assert client.patch(path, headers=owner, json_data={"reset_passkey": True}).status_code == 400
    assert (
        client.patch(path, headers=owner, json_data={"pin_login_allowed": "true"}).status_code
        == 400
    )
    assert client.patch(path, headers=owner, json_data={"pin_login_allowed": True}).ok
    assert client.get("/api/auth/session", headers=first).status_code == 401
    fallback = login(client, EMP)
    assert client.patch(path, headers=owner, json_data={"pin_login_allowed": False}).ok
    assert client.get("/api/auth/session", headers=fallback).status_code == 401
    ticket = CounterSession(client)
    assertion = key.response(options(ticket))
    assert client.patch(path, headers=owner, json_data=reset).ok
    assert post(ticket, assertion).status_code == 401
    # Repeating reset_passkey when no passkey exists must not create a false audit entry.
    assert client.patch(path, headers=owner, json_data={"reset_passkey": True, "pin": "456789"}).ok
    assert conn.execute(
        "SELECT count(*) FROM audit_logs WHERE action='passkey.reset'"
    ).fetchone() == (1,)
    ticket = CounterSession(client)
    assert ticket.authenticate(EMP).status_code == 401
    assert ticket.authenticate({**EMP, "pin": "456789"}).status_code == 202
    actions = {r[0] for r in conn.execute("SELECT action FROM audit_logs")}
    assert {
        "passkey.register",
        "passkey.reset",
        "pin_login.enable",
        "pin_login.disable",
        "employee.pin_login",
    } <= actions


def test_passkeys_cannot_cross_branches(staff):
    client, _, key = staff
    enroll(client, key)
    owner = login(client, ADMIN)
    branch = client.post(API + "branches", headers=owner, json_data=BRANCH).json()["id"]
    tab = {"headers": owner, "query_params": {"branch": branch}}
    device = client.post(API + "devices", json_data={"name": "East"}, **tab).json()
    ticket = CounterSession(client, device)
    assert post(ticket, key.response(options(ticket))).status_code == 401
    employee = client.get(API + "employees", headers=owner).json()[0]
    assert (
        client.patch(
            API + "employees/" + employee["id"],
            json_data={"reset_passkey": True, "pin": "654321"},
            **tab,
        ).status_code
        == 404
    )


def test_passkey_options_refresh_allows_retry_on_same_scan(staff):
    client, _, key = staff
    enroll(client, key)
    other_key = Authenticator()
    other_key.handle = encode(b"other-user-handle")
    ticket = CounterSession(client)
    first_opts = options(ticket)
    # Wrong passkey fails 401 and consumes the first challenge.
    wrong = other_key.response(first_opts)
    assert post(ticket, wrong).status_code == 401
    # Requesting fresh options on the same live scan succeeds and lets the real passkey sign in.
    refreshed = client.post(BASE + "options", headers=ticket, json_data={"scan": ticket.scan})
    assert refreshed.status_code == 200
    next_opts = refreshed.json()["options"]
    assert next_opts["challenge"] != first_opts["challenge"]
    signed_in(ticket, post(ticket, key.response(next_opts)))
    # Once claimed/opened, requesting fresh options is rejected.
    assert (
        client.post(BASE + "options", headers=ticket, json_data={"scan": ticket.scan}).status_code
        == 403
    )
