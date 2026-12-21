"""First-owner registration through the same Robyn handlers used in production."""

import asyncio
import json

from argon2 import PasswordHasher

from scripts.migrate import migrate, migrations

OWNER = {
    "name": "Morning Market",
    "owner_name": "Morning Owner",
    "slug": "market-01",
    "email": "owner@example.test",
    "timezone": "Asia/Jakarta",
    "password": "first-test-password",
    "confirm_password": "first-test-password",
}
POST = "/api/setup"
ORIGIN = "https://attendance.test"


def test_before_and_after_setup(empty_portal):
    client, conn = empty_portal
    for path in (
        "/",
        "/login",
        "/attendance",
        "/admin/login",
        "/admin/dashboard",
        "/admin/settings",
    ):
        result = client.get(path)
        assert result.status_code == 302 and result.headers.get("location") == "/setup"
    form = client.get("/setup")
    assert form.ok and 'value="Asia/Jakarta" selected' in form.text
    assert form.text.count("data-toggle-secret") >= 2
    assert 'name="setup_token"' not in form.text
    res = client.post(POST, json_data=OWNER, headers={"Origin": ORIGIN})
    assert res.status_code == 201 and res.json() == {"role": "SUPER_ADMIN"}
    cookie = res.headers.get("set-cookie")
    assert cookie.startswith("__Host-hadirkan=") and "Secure" in cookie
    headers = {"Cookie": cookie.split(";")[0]}
    assert client.get("/api/auth/session", headers=headers).json() == {"role": "SUPER_ADMIN"}
    page = client.get("/admin/dashboard", headers=headers)
    assert page.status_code == 200 and OWNER["name"] in page.text
    assert client.get("/admin/login", headers=headers).headers.get("location") == "/admin/dashboard"
    assert client.get("/setup").status_code in (302, 404)
    assert client.get("/setup", headers=headers).status_code in (302, 404)
    other = {**OWNER, "email": "other@example.test", "slug": "other"}
    for session in ({}, headers):
        assert client.post(POST, json_data=other, headers=session).status_code == 404
    row = conn.execute("""SELECT name,slug,timezone FROM organizations""").fetchall()
    assert row == [(OWNER["name"], OWNER["slug"], OWNER["timezone"])]
    users = conn.execute("SELECT role,email,password_hash FROM users").fetchall()
    assert len(users) == 1 and users[0][:2] == ("SUPER_ADMIN", OWNER["email"])
    assert conn.execute("SELECT name FROM users").fetchone()[0] == OWNER["owner_name"]
    assert PasswordHasher().verify(users[0][2], OWNER["password"])
    conn.execute("UPDATE users SET is_active=false")
    assert client.post(POST, json_data=other).status_code == 404


def test_invalid_owner_details(empty_portal):
    client, conn = empty_portal
    for change in (
        {"name": " "},
        {"name": "a" * 151},
        {"slug": "Not-valid"},
        {"slug": "has spaces"},
        {"slug": "a" * 101},
        {"slug": ""},
        {"email": "invalid"},
        {"email": "no@space here"},
        {"password": "too-short", "confirm_password": "too-short"},
        {"confirm_password": "other-password"},
        {"timezone": "No/Such_Zone"},
        {"timezone": "../UTC"},
        {"password": None, "confirm_password": None},
        {"timezone": None},
    ):
        result = client.post(POST, json_data={**OWNER, **change})
        assert result.status_code == 400 and result.json()["error"]
    assert conn.execute("SELECT COUNT(*) FROM organizations").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_setup_token_and_origin(empty_portal, monkeypatch):
    from config import settings

    client, conn = empty_portal
    token = "private-test-value"
    monkeypatch.setattr(settings(), "setup_token", token)
    form = client.get("/setup")
    assert 'name="setup_token"' in form.text and token not in form.text
    for data in (OWNER, {**OWNER, "setup_token": "incorrect"}):
        assert client.post(POST, json_data=data, headers={"Origin": ORIGIN}).status_code == 403
    valid = {**OWNER, "setup_token": token}
    result = client.post(POST, json_data=valid, headers={"Origin": "https://unrelated.test"})
    assert result.status_code == 403 and result.json()["error"] == "Unexpected request origin."
    assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 0
    assert client.post(POST, json_data=valid, headers={"Origin": ORIGIN}).status_code == 201


def test_missing_migrations(empty_portal):
    client, conn = empty_portal
    import db

    migrate(conn, "down", 1)
    client._loop.run_until_complete(db.check_schema())
    assert "Run database migrations" in client.get("/setup").text
    migrate(conn, "down", len(migrations()))
    conn.execute("DROP TABLE schema_migrations")
    for path in ("/", "/login", "/admin/login", "/setup"):
        result = client.get(path)
        assert result.status_code == 503 and "make migrate-up" in result.text
    res = client.post(POST, json_data=OWNER)
    assert res.status_code == 503 and "Run database migrations" in res.json()["error"]
    assert conn.execute("SELECT to_regclass('users')").fetchone()[0] is None
    migrate(conn, "up")
    assert client.get("/setup").status_code == 200


def test_only_one_simultaneous_owner(empty_portal):
    client, conn = empty_portal
    # TestClient.post drives its loop synchronously. Dispatch both requests on that same loop.
    route, _ = client._http_routes["POST"].match(POST)

    async def register(data):
        request = client._build_request(
            "POST",
            POST,
            body=json.dumps(data),
            headers={"Origin": ORIGIN, "Content-Type": "application/json"},
        )
        result = await route.handler(request)
        return result.status_code

    async def race():
        return await asyncio.gather(
            register(OWNER), register({**OWNER, "slug": "other", "email": "second@example.test"})
        )

    assert sorted(client._loop.run_until_complete(race())) == [201, 404]
    assert conn.execute("SELECT count(*) FROM users WHERE role='SUPER_ADMIN'").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM organizations").fetchone()[0] == 1


def test_simultaneous_branch_creation_from_setup_session(empty_portal):
    client, conn = empty_portal
    owner = client.post(POST, json_data=OWNER)
    headers = {
        "Origin": ORIGIN,
        "Content-Type": "application/json",
        "Cookie": owner.headers.get("set-cookie").split(";")[0],
    }
    url = "/api/admin/branches"
    route, _ = client._http_routes["POST"].match(url)

    async def register():
        request = client._build_request(
            "POST",
            url,
            body=json.dumps({"name": "New", "slug": "new", "timezone": "Asia/Jayapura"}),
            headers=headers,
        )
        return (await route.handler(request)).status_code

    async def race():
        return await asyncio.gather(register(), register())

    assert sorted(client._loop.run_until_complete(race())) == [201, 409]
    assert conn.execute("SELECT count(*) FROM organizations").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM admin_branches").fetchone()[0] == 1
    assert [row["slug"] for row in client.get(url, headers=headers).json()] == ["market-01", "new"]
