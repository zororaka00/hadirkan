import asyncio
import logging
import os
from pathlib import Path

from robyn import Robyn

import db
from config import settings
from routers import api_admin, api_attendance, api_auth, api_devices, api_setup, pages
from security.dependencies import endpoint, reply
from services import retention, telegram_service

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
app = Robyn(__file__)
app.config.disable_openapi = True
app.serve_directory("/static", str(Path(__file__).parent.resolve() / "static"))
for module in (pages, api_auth, api_attendance, api_admin, api_devices, api_setup):
    app.include_router(module.router)


cleanup = None


@app.get("/health")
@endpoint()
async def health(request, conn, user, data):
    await db.one(conn, "SELECT 1")
    return reply({"status": "ok"})


async def startup():
    global cleanup
    await db.start()
    await telegram_service.start()
    if days := settings().selfie_retention_days:
        cleanup = asyncio.create_task(retention.worker(days))


async def shutdown():
    if cleanup:
        cleanup.cancel()
        await asyncio.gather(cleanup, return_exceptions=True)
    await telegram_service.stop()
    await db.stop()


app.startup_handler(startup)
app.shutdown_handler(shutdown)

if __name__ == "__main__":
    app.start(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8080")))
