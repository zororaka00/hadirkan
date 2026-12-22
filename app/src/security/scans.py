"""Exchange a signed counter redirect once for a short-lived browser cookie."""

import hmac
import re
import secrets
import time
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie

from db import one
from security.dependencies import Problem, redirect
from security.totp import STEP, token_for_window

COOKIE = "__Host-hadirkan-scan"
RESCAN = "Connect to your workplace WiFi and scan the QR sticker on the counter again."


def scan_signature(secret, code, window, nonce):
    token = token_for_window(secret, window)
    payload = f"scan-v1\n{code}\n{window}\n{nonce}\n{token}".encode()
    return hmac.digest(secret.encode(), payload, "sha256").hex()


async def exchange(conn, params, user):
    fields = {
        "d": "[A-Za-z0-9_-]{1,64}",
        "w": "[1-9][0-9]{0,9}",
        "n": "[a-f0-9]{32}",
        "s": "[a-f0-9]{64}",
    }
    for key, pattern in fields.items():
        if not re.fullmatch(pattern, params.get(key, "")) or len(params.get_all(key)) != 1:
            raise Problem(403, RESCAN)
    code, stamp, nonce, signature = (params.get(k, "") for k in fields)
    window = int(stamp)
    now = int(time.time())
    if now // STEP - window not in (0, 1):
        raise Problem(403, RESCAN)
    device = await one(
        conn,
        """SELECT d.id,d.organization_id,d.secret_key,o.scan_expiry_minutes FROM devices d
        JOIN organizations o ON o.id=d.organization_id
        WHERE d.device_code=%s AND d.is_active AND o.archived_at IS NULL""",
        (code,),
    )
    if not device or not hmac.compare_digest(
        scan_signature(device["secret_key"], code, window, nonce), signature
    ):
        raise Problem(403, RESCAN)
    ticket = secrets.token_hex(32)
    expiry = now + device["scan_expiry_minutes"] * 60
    # Only PIN-only accounts may reuse a session for another attendance page.
    session_end = int(user["session_expires_at"].timestamp()) if user else 0
    employee_id = (
        user["id"]
        if same_branch(user, device) and user["reuse_pin_session"] and session_end > now + 5
        else None
    )
    if employee_id:
        expiry = min(expiry, session_end)
    await conn.execute("DELETE FROM counter_scans WHERE expires_at < now() - interval '1 minute'")
    if not await one(
        conn,
        """INSERT INTO counter_scans(nonce,ticket_hash,device_id,token_window,signature,expires_at,employee_id)
        VALUES(%s,%s,%s,%s,%s,to_timestamp(%s),%s) ON CONFLICT DO NOTHING RETURNING nonce""",
        (
            nonce,
            sha256(ticket.encode()).digest(),
            device["id"],
            window,
            signature,
            expiry,
            employee_id,
        ),
    ):
        raise Problem(403, RESCAN)
    path = "/attendance" if employee_id else "/login"
    result = redirect(f"{path}?scan={nonce}")
    result.headers.set(
        "Set-Cookie",
        f"{COOKIE}={ticket}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age={max(1, expiry - now)}",
    )
    return result


def same_branch(user, scan):
    return (
        user and user["role"] == "EMPLOYEE" and user["organization_id"] == scan["organization_id"]
    )


async def require_scan(conn, request, nonce, *, employee=None, lock=False):
    try:
        ticket = SimpleCookie(request.headers.get("cookie") or "")[COOKIE].value
    except (KeyError, CookieError):
        raise Problem(403, RESCAN) from None
    if not isinstance(nonce, str) or not re.fullmatch("[a-f0-9]{32}", nonce):
        raise Problem(403, RESCAN)
    row = await one(
        conn,
        """SELECT s.*,d.organization_id,d.device_code,d.secret_key,o.name,o.slug,o.selfie_required
        FROM counter_scans s JOIN devices d ON d.id=s.device_id
        JOIN organizations o ON d.organization_id=o.id
        WHERE s.nonce=%s AND s.ticket_hash=%s AND s.expires_at>clock_timestamp()
          AND d.is_active AND o.archived_at IS NULL"""
        + (" FOR SHARE OF o,d FOR UPDATE OF s" if lock else ""),
        (nonce, sha256(ticket.encode()).digest()),
    )
    if not row or not hmac.compare_digest(
        scan_signature(row["secret_key"], row["device_code"], row["token_window"], nonce),
        row["signature"],
    ):
        raise Problem(403, RESCAN)
    if employee:
        if (
            not row["opened"]
            or not same_branch(employee, row)
            or row["employee_id"] != employee["id"]
        ):
            raise Problem(403, RESCAN)
    elif row["opened"]:
        raise Problem(403, RESCAN)
    return row
