import asyncio
import re
import secrets
from datetime import time

from psycopg import sql
from robyn import Response, SubRouter

import db
from config import settings
from db import many, one
from security.auth import hash_secret, password_matches, session_cookie
from security.crypto import encrypt
from security.dependencies import Problem, endpoint, field, phone, redirect, reply, uid
from services.admin_service import accounts, audit, prepare_admin, save_admin
from services.attendance_service import MAX_SHIFT_SECONDS, shift_duration_seconds
from services.branch_service import branches, create_branch
from services.history_service import correct, search, void_shift
from services.qr_service import lan_ip, sticker
from services.report_service import export, month_for, monthly
from services.setup_service import branch_details
from services.storage_service import backend
from services.telegram_service import deliver

router = SubRouter(prefix="/api/admin")
TABLES = {"employees": "users", "shifts": "shifts", "devices": "devices"}


@router.get("/admins")
@endpoint("SUPER_ADMIN")
async def list_admins(request, conn, user, data):
    return reply(await accounts(conn, user))


@router.post("/admins")
@endpoint("SUPER_ADMIN", prepare=prepare_admin)
async def add_admin(request, conn, user, data):
    return reply(await save_admin(conn, user, data), 201)


@router.patch("/admins/:id")
@endpoint("SUPER_ADMIN", prepare=prepare_admin)
async def edit_admin(request, conn, user, data):
    return reply(await save_admin(conn, user, data, uid(request.path_params["id"])))


@router.get("/branches")
@endpoint("ADMIN")
async def list_branches(request, conn, user, data):
    return reply(await branches(conn, user))


@router.post("/branches")
@endpoint("SUPER_ADMIN")
async def add_branch(request, conn, user, data):
    try:
        details = branch_details(data.get("name"), data.get("slug"), data.get("timezone"))
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    branch = await create_branch(conn, user["id"], details)
    if not branch:
        raise Problem(409, "This branch code is already in use.")
    await audit(
        conn,
        user,
        "branch.create",
        branch["id"],
        branch["id"],
        detail=f"{branch['name']} ({branch['slug']})",
    )
    return reply(branch, 201)


async def listing(conn, org, resource):
    queries = {
        "employees": """SELECT u.id,u.name,u.phone,u.shift_id,u.is_active,s.name AS shift_name,
        u.passkey_id IS NOT NULL AS has_passkey,u.pin_login_allowed
        FROM users u LEFT JOIN shifts s ON u.shift_id=s.id WHERE u.organization_id=%s
        AND u.role='EMPLOYEE' ORDER BY u.name""",
        "devices": """SELECT id,name,device_code,local_ip,is_active,last_seen_at,
        coalesce(is_active AND last_seen_at > now()-interval '3 minutes',false) AS online
        FROM devices WHERE organization_id=%s ORDER BY name""",
        "shifts": """SELECT id,name,start_time,end_time,late_tolerance_min FROM shifts
        WHERE organization_id=%s ORDER BY start_time""",
    }
    return await many(conn, queries[resource], (org,))


def boolean(data, key):
    if not isinstance(data[key], bool):
        raise Problem(400, "Use true or false.")
    return data[key]


def integer(data, key, minimum, maximum, message):
    raw = data[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise Problem(400, message)
    if isinstance(raw, str):
        raw = raw.strip()
        if not re.fullmatch("[0-9]+", raw):
            raise Problem(400, message)
        value = int(raw)
    else:
        value = raw
    if not minimum <= value <= maximum:
        raise Problem(400, message)
    return value


async def changes(conn, org, resource, data, create):
    fields = {}
    if create or "name" in data:
        fields["name"] = field(
            data, "name", {"employees": 150, "devices": 120, "shifts": 100}[resource]
        )
    if resource != "shifts" and "is_active" in data:
        fields["is_active"] = boolean(data, "is_active")
    if resource == "employees":
        if create:
            fields["role"] = "EMPLOYEE"
        if "pin_login_allowed" in data:
            fields["pin_login_allowed"] = boolean(data, "pin_login_allowed")
        if "reset_passkey" in data and boolean(data, "reset_passkey"):
            if create or "pin" not in data:
                raise Problem(400, "Enter a new 6 digit PIN to reset the passkey.")
            fields.update(
                passkey_id=None,
                passkey_public_key=None,
                passkey_sign_count=None,
                passkey_backup_eligible=None,
            )
        if create or "phone" in data:
            fields["phone"] = phone(data)
        if "shift_id" in data:
            shift = uid(data["shift_id"]) if data["shift_id"] else None
            if shift and not await one(
                conn, "SELECT id FROM shifts WHERE id=%s AND organization_id=%s", (shift, org)
            ):
                raise Problem(400, "Unknown shift.")
            fields["shift_id"] = shift
        if create or "pin" in data:
            fields["pin_hash"] = data["pin"]
            fields.update(failed_login_attempts=0, locked_until=None)
    if resource == "devices":
        if create:
            fields["device_code"] = (
                field(data, "device_code", 64, "[A-Za-z0-9_-]+")
                if data.get("device_code")
                else secrets.token_hex(6).upper()
            )
            fields["secret_key"] = secrets.token_hex(16)
        if "local_ip" in data:
            fields["local_ip"] = lan_ip(field(data, "local_ip", 15)) if data["local_ip"] else None
    if resource == "shifts":
        for key in ("start_time", "end_time"):
            if create or key in data:
                fields[key] = time.fromisoformat(
                    field(data, key, 8, r"[0-9]{2}:[0-9]{2}(:[0-9]{2})?")
                )
        if "start_time" in fields and "end_time" in fields:
            dur = shift_duration_seconds(fields["start_time"], fields["end_time"])
            if dur is None or dur < 60 or dur > MAX_SHIFT_SECONDS:
                raise Problem(400, "Shift duration must be between 1 minute and 14 hours.")
        if "late_tolerance_min" in data:
            fields["late_tolerance_min"] = integer(
                data,
                "late_tolerance_min",
                0,
                1440,
                "Tolerance must be between 0 and 1440.",
            )
    if not fields:
        raise Problem(400, "No update submitted.")
    return fields


async def prepare_record(request, user, data):
    if request.url.path.split("/")[3] == "employees" and (
        request.method == "POST" or "pin" in data
    ):
        data["pin"] = await hash_secret(field(data, "pin", 6, "[0-9]{6}"))
    return data


@endpoint("ADMIN", prepare=prepare_record)
async def records(request, conn, user, data):
    resource = request.url.path.split("/")[3]
    org = user["organization_id"]
    table = sql.Identifier(TABLES[resource])
    method = request.method
    if method == "GET":
        return reply(await listing(conn, org, resource))
    async with conn.transaction():
        if method == "POST":
            fields = await changes(conn, org, resource, data, True)
            fields["organization_id"] = org
            stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
                table,
                sql.SQL(",").join(map(sql.Identifier, fields)),
                sql.SQL(",").join(sql.Placeholder() for _ in fields),
            )
            row = await one(conn, stmt, tuple(fields.values()))
            if resource == "devices":
                row.update(device_code=fields["device_code"], secret_key=fields["secret_key"])
            detail = (
                f"{fields['name']} ({fields['device_code']})"
                if resource == "devices"
                else fields["name"]
            )
            await audit(conn, user, resource + ".create", row["id"], detail=detail)
            if resource == "employees" and fields.get("pin_login_allowed"):
                await audit(conn, user, "pin_login.enable", row["id"], detail=fields["name"])
            return reply(row, 201)
        record_id = uid(
            request.path_params.get("id") or data.get("id") or request.query_params.get("id", "")
        )
        where = sql.SQL(" WHERE organization_id=%s AND id=%s")
        if resource == "employees":
            where += sql.SQL(" AND role='EMPLOYEE'")
        if method == "DELETE":
            if resource == "employees":
                # Serialize removal with a simultaneous clock-in before checking history.
                await one(
                    conn,
                    "SELECT id FROM users WHERE organization_id=%s AND id=%s AND role='EMPLOYEE' FOR UPDATE",
                    (org, record_id),
                )
            if resource == "employees" and await one(
                conn,
                "SELECT 1 FROM attendances WHERE organization_id=%s AND user_id=%s LIMIT 1",
                (org, record_id),
            ):
                raise Problem(409, "This employee has attendance history. Deactivate them instead.")
            if resource == "shifts":
                await one(
                    conn,
                    "SELECT id FROM shifts WHERE organization_id=%s AND id=%s FOR UPDATE",
                    (org, record_id),
                )
                if await one(
                    conn,
                    "SELECT 1 FROM users WHERE organization_id=%s AND shift_id=%s LIMIT 1",
                    (org, record_id),
                ):
                    raise Problem(
                        409,
                        "This shift is assigned to staff. Reassign them to another shift before deleting it.",
                    )
            if resource == "devices":
                await one(
                    conn,
                    "SELECT id FROM devices WHERE organization_id=%s AND id=%s FOR UPDATE",
                    (org, record_id),
                )
                if await one(
                    conn,
                    "SELECT 1 FROM attendances WHERE organization_id=%s AND device_id=%s LIMIT 1",
                    (org, record_id),
                ):
                    raise Problem(
                        409,
                        "This device has attendance history. Deactivate it instead.",
                    )
            stmt = sql.SQL("DELETE FROM {}").format(table)
            values = ()
        else:
            fields = await changes(conn, org, resource, data, False)
            if resource == "shifts" and ("start_time" in fields) != ("end_time" in fields):
                existing_shift = await one(
                    conn,
                    "SELECT start_time, end_time FROM shifts WHERE organization_id=%s AND id=%s",
                    (org, record_id),
                )
                if not existing_shift:
                    raise Problem(404, "Record not found.")
                effective_start = fields.get("start_time", existing_shift["start_time"])
                effective_end = fields.get("end_time", existing_shift["end_time"])
                dur = shift_duration_seconds(effective_start, effective_end)
                if dur is None or dur < 60 or dur > MAX_SHIFT_SECONDS:
                    raise Problem(400, "Shift duration must be between 1 minute and 14 hours.")
            pin_access_changed = False
            had_passkey = False
            if resource == "employees" and (
                "pin_login_allowed" in fields or "passkey_id" in fields
            ):
                previous = await one(
                    conn,
                    """SELECT pin_login_allowed, passkey_id IS NOT NULL AS had_passkey
                    FROM users WHERE organization_id=%s AND id=%s
                    AND role='EMPLOYEE' FOR UPDATE""",
                    (org, record_id),
                )
                if not previous:
                    raise Problem(404, "Record not found.")
                if "pin_login_allowed" in fields:
                    pin_access_changed = (
                        previous["pin_login_allowed"] != fields["pin_login_allowed"]
                    )
                had_passkey = previous["had_passkey"]
            setters = [sql.SQL("{}=%s").format(sql.Identifier(k)) for k in fields]
            if resource == "employees" and (
                "pin_hash" in fields or fields.get("is_active") is False or pin_access_changed
            ):
                setters.append(sql.SQL("session_version=session_version+1"))
            stmt = sql.SQL("UPDATE {} SET {}").format(table, sql.SQL(",").join(setters))
            values = tuple(fields.values())
        returning = (
            sql.SQL(" RETURNING name, device_code")
            if resource == "devices"
            else sql.SQL(" RETURNING name")
        )
        changed = await one(conn, stmt + where + returning, (*values, org, record_id))
        if not changed:
            raise Problem(404, "Record not found.")
        detail = (
            f"{changed['name']} ({changed['device_code']})"
            if resource == "devices"
            else changed["name"]
        )
        if resource == "employees" and method == "PATCH":
            if "passkey_id" in fields and had_passkey:
                await audit(conn, user, "passkey.reset", record_id, detail=detail)
            if pin_access_changed:
                event = "pin_login.enable" if fields["pin_login_allowed"] else "pin_login.disable"
                await audit(conn, user, event, record_id, detail=detail)
        action = (
            "delete" if method == "DELETE" else "reset_pin" if "pin_hash" in fields else "update"
        )
        await audit(conn, user, resource + "." + action, record_id, detail=detail)
        return reply({"ok": True})


for resource in TABLES:
    for register in (router.get, router.post, router.patch, router.delete):
        register("/" + resource)(records)
    for register in (router.patch, router.delete):
        register("/" + resource + "/:id")(records)


@router.post("/devices/:id/rotate-secret")
@endpoint("ADMIN")
async def rotate(request, conn, user, data):
    row = await one(
        conn,
        """UPDATE devices SET secret_key=%s,last_seen_at=NULL,heartbeat_epoch=0
        WHERE organization_id=%s AND id=%s RETURNING name,device_code,secret_key""",
        (secrets.token_hex(16), user["organization_id"], uid(request.path_params["id"])),
    )
    if not row:
        raise Problem(404, "Unknown device.")
    await audit(
        conn,
        user,
        "device.rotate",
        uid(request.path_params["id"]),
        detail=f"{row['name']} ({row['device_code']})",
    )
    return reply({"device_code": row["device_code"], "secret_key": row["secret_key"]})


@router.get("/devices/:id/qr.svg")
@endpoint("ADMIN")
async def qr(request, conn, user, data):
    row = await one(
        conn,
        "SELECT local_ip FROM devices WHERE organization_id=%s AND id=%s",
        (user["organization_id"], uid(request.path_params["id"])),
    )
    if not row or not row["local_ip"]:
        raise Problem(404, "No local IP available.")
    return Response(200, {"Content-Type": "image/svg+xml"}, sticker(row["local_ip"]))


@router.get("/selfies/:attendance_id")
@endpoint("ADMIN", detached=True)
async def photo(request, conn, user, data):
    async with db.pool.connection() as conn:
        row = await one(
            conn,
            """SELECT selfie_storage,selfie_key,selfie_mime FROM attendances
            WHERE id=%s AND organization_id=%s AND selfie_key IS NOT NULL""",
            (uid(request.path_params["attendance_id"]), user["organization_id"]),
        )
    if not row:
        raise Problem(404, "Unknown attendance.")
    store = await asyncio.to_thread(backend, row["selfie_storage"])
    if row["selfie_storage"] == "s3" and settings().s3_serve_mode == "presigned":
        return redirect(await store.presign(row["selfie_key"]))
    try:
        raw = await store.get(row["selfie_key"])
    except FileNotFoundError as exc:
        raise Problem(404, "Image unavailable.") from exc
    return Response(200, {"Content-Type": row["selfie_mime"]}, raw)


@router.get("/reports/monthly")
@endpoint("ADMIN", detached=True)
async def report(request, conn, user, data):
    month = month_for(user, request.query_params.get("month", ""))
    fmt = request.query_params.get("format", "json")
    async with db.pool.connection() as conn:
        rows = await monthly(conn, user, month)
    if fmt == "json":
        return reply(rows)
    raw, mime = await asyncio.to_thread(export, rows, fmt)
    filename = f"attendance-{user['slug']}-{month}.{fmt}"
    return Response(
        200,
        {
            "Content-Type": mime,
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
        raw,
    )


@router.patch("/settings")
@endpoint("ADMIN", branch_lock="update")
async def update_settings(request, conn, user, data):
    async with conn.transaction():
        org = await one(
            conn, "SELECT * FROM organizations WHERE id=%s FOR UPDATE", (user["organization_id"],)
        )
        before = dict(org)
        try:
            org["name"], org["slug"], org["timezone"] = branch_details(
                data.get("name", org["name"]),
                data.get("slug", org["slug"]),
                data.get("timezone", org["timezone"]),
            )
        except ValueError as exc:
            raise Problem(400, str(exc)) from exc
        for key in ("telegram_notify_enabled", "telegram_send_selfie"):
            if key in data:
                org[key] = boolean(data, key)
        selfie_changed = False
        if "selfie_required" in data:
            if user["role"] != "SUPER_ADMIN":
                raise Problem(403, "Only a Super Admin can change the selfie requirement.")
            value = boolean(data, "selfie_required")
            selfie_changed = value != org["selfie_required"]
            org["selfie_required"] = value
        scan_expiry_changed = False
        if "scan_expiry_minutes" in data:
            if user["role"] != "SUPER_ADMIN":
                raise Problem(403, "Only a Super Admin can change the QR scan expiry.")
            value = integer(
                data,
                "scan_expiry_minutes",
                1,
                30,
                "Scan expiry must be between 1 and 30 minutes.",
            )
            scan_expiry_changed = value != org["scan_expiry_minutes"]
            org["scan_expiry_minutes"] = value
        if "telegram_bot_token" in data:
            org["telegram_bot_token_enc"] = (
                encrypt(field(data, "telegram_bot_token", 180, r"[0-9]+:[A-Za-z0-9_-]+"))
                if data["telegram_bot_token"]
                else None
            )
        if "telegram_chat_id" in data:
            org["telegram_chat_id"] = (
                field(data, "telegram_chat_id", 64, "-?[0-9]+")
                if data["telegram_chat_id"]
                else None
            )
        if org["telegram_notify_enabled"] and not (
            org["telegram_bot_token_enc"] and org["telegram_chat_id"]
        ):
            raise Problem(400, "Save a bot token and chat ID first.")
        other_changed = any(
            org[k] != before[k]
            for k in (
                "name",
                "slug",
                "timezone",
                "telegram_bot_token_enc",
                "telegram_chat_id",
                "telegram_notify_enabled",
                "telegram_send_selfie",
            )
        )
        if selfie_changed or scan_expiry_changed or other_changed:
            await conn.execute(
                """UPDATE organizations SET name=%(name)s,slug=%(slug)s,timezone=%(timezone)s,
                telegram_bot_token_enc=%(telegram_bot_token_enc)s,telegram_chat_id=%(telegram_chat_id)s,
                telegram_notify_enabled=%(telegram_notify_enabled)s,telegram_send_selfie=%(telegram_send_selfie)s,
                selfie_required=%(selfie_required)s,scan_expiry_minutes=%(scan_expiry_minutes)s
                WHERE id=%(id)s""",
                org,
            )
            if selfie_changed:
                event = (
                    "selfie_required.enable"
                    if org["selfie_required"]
                    else "selfie_required.disable"
                )
                await audit(conn, user, event, org["id"], detail=org["name"])
            if scan_expiry_changed:
                await audit(
                    conn,
                    user,
                    "scan_expiry.update",
                    org["id"],
                    detail=f"{org['name']} ({org['scan_expiry_minutes']} min)",
                )
            if other_changed:
                await audit(conn, user, "settings.update", org["id"], detail=org["name"])
    return reply({"ok": True})


@router.post("/settings/telegram/test")
@endpoint("ADMIN", detached=True)
async def test_alert(request, conn, user, data):
    async with db.pool.connection() as conn:
        org = await one(conn, "SELECT * FROM organizations WHERE id=%s", (user["organization_id"],))
    if not org["telegram_bot_token_enc"] or not org["telegram_chat_id"]:
        raise Problem(400, "Save a bot token and chat ID first.")
    if not await deliver(org, "<b>Hadirkan</b> | Test alert received."):
        raise Problem(502, "Delivery failed. Check the bot and chat ID.")
    return reply({"ok": True})


@router.get("/history")
@endpoint("ADMIN")
async def attendance_history(request, conn, user, data):
    return reply(await search(conn, user, request.query_params))


@router.post("/history/:id/checkout")
@endpoint("ADMIN")
async def checkout(request, conn, user, data):
    return reply(await correct(conn, user, uid(request.path_params["id"]), data), 201)


@router.post("/history/:id/void")
@endpoint("SUPER_ADMIN", detached=True)
async def void_attendance(request, conn, user, data):
    return reply(await void_shift(user, uid(request.path_params["id"]), data))


@router.patch("/branches/:id")
@endpoint("SUPER_ADMIN", branch_lock=None)
async def archive_branch(request, conn, user, data):
    target = uid(request.path_params["id"])
    if set(data) != {"archived"}:
        raise Problem(400, "Choose a branch status.")
    archived = boolean(data, "archived")
    # Serialize concurrent closures without locking the actor against audit inserts.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(user["id"]),))
    found = await branches(conn, user, target, archived=not archived)
    if not found:
        raise Problem(404, "Branch not found.")
    if archived and len(await branches(conn, user)) <= 1:
        raise Problem(409, "Keep at least one branch open.")
    await conn.execute(
        "UPDATE organizations SET archived_at=CASE WHEN %s THEN now() ELSE NULL END WHERE id=%s",
        (archived, target),
    )
    if archived:
        await conn.execute(
            """UPDATE users SET session_version=session_version+1
            WHERE (organization_id=%s AND role='EMPLOYEE') OR
            (role='ADMIN' AND managed_by=%s AND id IN
            (SELECT admin_id FROM admin_branches WHERE organization_id=%s))""",
            (target, user["id"], target),
        )
    await audit(
        conn,
        user,
        "branch.archive" if archived else "branch.restore",
        target,
        target,
        detail=f"{found[0]['name']} ({found[0]['slug']})",
    )
    return reply({"archived": archived})


async def prepare_profile(request, user, data):
    if data.keys() - {"name", "email", "current_password", "password", "confirm_password"}:
        raise Problem(400, "Check your profile input.")
    name = field(data, "name")
    email = field(data, "email", 255, r"[^@\s]+@[^@\s]+")
    current = field(data, "current_password", 256, strip=False)
    async with db.pool.connection() as conn:
        account = await one(
            conn,
            "SELECT password_hash FROM users WHERE id=%s AND session_version=%s",
            (user["id"], user["session_version"]),
        )
    if not account or not await password_matches(account["password_hash"], current):
        raise Problem(400, "Check your current password.")
    password_hash = None
    if data.get("password") or data.get("confirm_password"):
        password = field(data, "password", 256, strip=False)
        if len(password) < 12 or password != data.get("confirm_password"):
            raise Problem(400, "Use a matching password with at least 12 characters.")
        password_hash = await hash_secret(password)
    return name, email, password_hash


@router.patch("/account")
@endpoint("ADMIN", prepare=prepare_profile)
async def account_update(request, conn, user, data):
    name, email, password_hash = data
    row = await one(
        conn,
        """UPDATE users SET name=%s,email=%s,password_hash=coalesce(%s,password_hash),
        session_version=session_version+1,failed_login_attempts=0,locked_until=NULL
        WHERE id=%s AND session_version=%s AND is_active RETURNING id,role,session_version""",
        (name, email, password_hash, user["id"], user["session_version"]),
    )
    if not row:
        raise Problem(401, "Please sign in again.")
    await audit(
        conn,
        user,
        "account.password" if password_hash else "account.profile",
        user["id"],
        detail=f"{name} ({email})",
    )
    return reply({"ok": True}, **{"Set-Cookie": session_cookie(row)})
