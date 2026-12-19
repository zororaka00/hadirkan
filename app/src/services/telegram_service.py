import asyncio
import logging
from html import escape

import httpx

from security.crypto import decrypt

log = logging.getLogger(__name__)
jobs = set()


def caption(kind, shop, employee, when, device, late):
    status = f"Late by {late} minutes" if late else "On time"
    if kind == "CHECK_OUT":
        status = "Shift closed"
    return (
        f"✅ <b>{kind.replace('_', '-')} | {escape(shop)}</b>\n"
        f"👤 Employee: {escape(employee)}\n🕒 Time: {when:%H:%M (%b %d, %Y)}\n"
        f"📍 Device: {escape(device)}\nStatus: {status}"
    )


async def deliver(org, text, photo=None, mime="image/jpeg"):
    try:
        token = decrypt(org["telegram_bot_token_enc"])
        data = {"chat_id": org["telegram_chat_id"], "parse_mode": "HTML"}
        files = None
        if photo and org["telegram_send_selfie"]:
            method = "sendPhoto"
            ext = "webp" if mime == "image/webp" else "jpg"
            files = {"photo": (f"attendance.{ext}", photo, mime)}
            data["caption"] = text
        else:
            method = "sendMessage"
            data["text"] = text
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{token}/{method}", data=data, files=files
            )
            response.raise_for_status()
            if not response.json().get("ok"):
                raise ValueError("Delivery refused")
        return True
    except Exception:
        # Exception messages can contain the bot credential in the URL.
        log.warning("Telegram alert could not be delivered")
        return False


def notify(org, *args):
    if org["telegram_notify_enabled"]:
        task = asyncio.create_task(deliver(org, *args))
        jobs.add(task)
        task.add_done_callback(jobs.discard)
