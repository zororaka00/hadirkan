import hmac
import time

from robyn import SubRouter

from db import one
from security.dependencies import Problem, endpoint, field, reply
from security.totp import heartbeat_signature
from services.qr_service import lan_ip

router = SubRouter(prefix="/api/devices")


@router.post("/heartbeat")
@endpoint()
async def heartbeat(request, conn, user, data):
    code = field(data, "device_code", 64, r"[A-Za-z0-9_-]+")
    ip = lan_ip(field(data, "local_ip", 15))
    stamp = int(request.headers.get("x-timestamp") or 0)
    signature = request.headers.get("x-signature") or ""
    async with conn.transaction():
        device = await one(
            conn,
            """SELECT d.*,o.slug AS branch_code FROM devices d JOIN organizations o ON d.organization_id=o.id
            WHERE device_code=%s AND d.is_active AND o.archived_at IS NULL FOR UPDATE OF d FOR SHARE OF o""",
            (code,),
        )
        if (
            not device
            or abs(time.time() - stamp) > 90
            or not signature.isascii()
            or not hmac.compare_digest(
                heartbeat_signature(device["secret_key"], code, ip, stamp), signature
            )
        ):
            raise Problem(401, "Invalid heartbeat.")
        if stamp <= device["heartbeat_epoch"]:
            raise Problem(409, "Heartbeat already received.")
        await conn.execute(
            "UPDATE devices SET last_seen_at=now(),local_ip=%s,heartbeat_epoch=%s WHERE id=%s",
            (ip, stamp, device["id"]),
        )
    return reply({"ok": True}, **{"X-Hadirkan-Branch": device["branch_code"]})
