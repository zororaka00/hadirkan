import asyncio
import logging
import os
from pathlib import Path

from robyn import Robyn

import db
from routers import api_admin, api_attendance, api_auth, api_devices, api_setup, pages
from services.telegram_service import jobs

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
app = Robyn(__file__)
app.config.disable_openapi = True
app.serve_directory("/static", str(Path(__file__).parent.resolve() / "static"))
for module in (pages, api_auth, api_attendance, api_admin, api_devices, api_setup):
    app.include_router(module.router)


async def shutdown():
    if jobs:
        await asyncio.gather(*jobs, return_exceptions=True)
    await db.stop()


app.startup_handler(db.start)
app.shutdown_handler(shutdown)

if __name__ == "__main__":
    app.start(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8080")))
