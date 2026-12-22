import asyncio
import logging
import mimetypes
import os
from hashlib import sha256
from pathlib import Path

from robyn import Response, Robyn

import db
from config import settings
from routers import api_admin, api_attendance, api_auth, api_devices, api_setup, pages
from security.dependencies import STATIC_DIR, endpoint, reply
from services import retention, telegram_service

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
app = Robyn(__file__)
app.config.disable_openapi = True

STATIC_MIME = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".txt": "text/plain; charset=utf-8",
}
_static_root = STATIC_DIR.resolve()
_static_cache: dict[Path, tuple[int, int, bytes, str]] = {}


def _read_static(path: Path) -> tuple[bytes, str]:
    stat = path.stat()
    cached = _static_cache.get(path)
    if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        return cached[2], cached[3]
    data = path.read_bytes()
    digest = sha256(data).hexdigest()[:12]
    _static_cache[path] = (stat.st_mtime_ns, stat.st_size, data, digest)
    return data, digest


@app.get("/static/*path")
async def serve_static(request):
    rel = request.path_params.get("path", "")
    if (
        not rel
        or "\\" in rel
        or "\0" in rel
        or any(part in ("", ".", "..") for part in rel.split("/"))
    ):
        return Response(
            404,
            {"Content-Type": "text/plain; charset=utf-8", "X-Content-Type-Options": "nosniff"},
            "Not found",
        )
    target = (_static_root / rel).resolve()
    if not target.is_relative_to(_static_root) or not target.is_file():
        return Response(
            404,
            {"Content-Type": "text/plain; charset=utf-8", "X-Content-Type-Options": "nosniff"},
            "Not found",
        )
    data, digest = await asyncio.to_thread(_read_static, target)
    mime = (
        STATIC_MIME.get(target.suffix.lower())
        or mimetypes.guess_type(target.name)[0]
        or "application/octet-stream"
    )
    version = request.query_params.get("v", "")
    cache = (
        "public, max-age=31536000, immutable"
        if version and version == digest
        else "public, max-age=3600"
    )
    headers = {
        "Content-Type": mime,
        "Cache-Control": cache,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    if settings().public_origin.startswith("https://"):
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return Response(200, headers, data)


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
