"""One boundary for input validation, role checks and private responses."""

import json
import logging
import re
from functools import lru_cache
from hashlib import sha256
from html import escape
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid4

import psycopg
from robyn import Response

import db
from config import settings
from security.auth import ADMIN_ROLES, current
from security.throttle import allow
from services.branch_service import branches
from services.setup_service import MigrationRequired, needs_setup

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


@lru_cache
def asset(path):
    file = STATIC_DIR / path
    return "/static/" + path + "?v=" + sha256(file.read_bytes()).hexdigest()[:12]


class Problem(Exception):
    def __init__(self, status, message, **extra):
        self.status = status
        self.extra = extra
        super().__init__(message)


def reply(data, status=200, **headers):
    return Response(
        status, {"Content-Type": "application/json", **headers}, json.dumps(data, default=str)
    )


def redirect(url):
    return Response(302, {"Location": url}, "")


def field(data, key, maximum=150, pattern=None, strip=True):
    value = data.get(key)
    if isinstance(value, str):
        value = value.strip() if strip else value
        if (
            value
            and "\0" not in value
            and len(value) <= maximum
            and (not pattern or re.fullmatch(pattern, value))
        ):
            return value
    raise Problem(400, f"Check {key.replace('_', ' ')}.")


def uid(value):
    return UUID(str(value))


def requested_branch(request):
    values = request.query_params.get_all("branch")
    if not values:
        return None
    if len(values) != 1:
        raise Problem(400, "Choose one branch.")
    return uid(values[0])


async def admin_context(request, conn, user):
    # Scope this request only. Switching tabs must never retarget an open form.
    home = user["organization_id"]
    user["home_id"] = home
    branch_id = requested_branch(request)
    if not branch_id and not user["archived_at"]:
        branch_id = home
    allowed = await branches(conn, user, branch_id)
    if not allowed:
        raise Problem(404, "Branch not found.")
    branch = allowed[0]
    user.update(
        organization_id=branch["id"],
        branch_name=branch["name"],
        slug=branch["slug"],
        timezone=branch["timezone"],
    )


def read_body(request):
    if request.method == "GET":
        return {}
    origin = request.headers.get("origin")
    if request.url.path != "/api/devices/heartbeat" and (
        origin != settings().public_origin
        if origin is not None
        else request.headers.get("sec-fetch-site") != "same-origin"
    ):
        raise Problem(403, "Unexpected request origin.")
    if len(request.body) > 210000:
        raise Problem(413, "Request too large.")
    if not request.body:
        return {}
    if (request.headers.get("content-type") or "").split(";")[0].lower() != "application/json":
        raise Problem(415, "Send JSON.")
    payload = json.loads(request.body)
    if not isinstance(payload, dict):
        raise Problem(400, "Expected an object.")
    return payload


async def page_redirect(request, conn, user, role):
    path = request.url.path
    if not user or user["role"] not in ADMIN_ROLES:
        if await needs_setup(conn):
            return None if path == "/setup" else redirect("/setup")
    if path == "/setup":
        return redirect("/")
    if role in ADMIN_ROLES and (not user or user["role"] not in ADMIN_ROLES):
        if branch_id := requested_branch(request):
            path += "?branch=" + str(branch_id)
        target = "/admin/login?next=" + quote(path, safe="")
        if request.headers.get("hx-request") == "true" or request.headers.get("x-dashboard") == "1":
            return reply({"error": "Please sign in again."}, 401, **{"HX-Redirect": target})
        return redirect(target)
    return None


def phone(data):
    raw = field(data, "phone", 80)
    return field({"phone": re.sub(r"[\s-]+", "", raw)}, "phone", 32, r"\+?[0-9]{3,31}")


def error_response(page, status, message, request_id, extra=None, *, admin_route=False):
    if not page:
        return reply({"error": message, **(extra or {})}, status)
    home_href = "/admin/dashboard" if admin_route else "/"
    home_label = "Return to dashboard" if admin_route else "Return home"
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
    <meta name="theme-color" content="#123b34">
    <title>Hadirkan | {status}</title>
    <link rel="icon" type="image/png" sizes="64x64" href="{asset("img/favicon.png")}">
    <link rel="icon" type="image/svg+xml" href="{asset("img/favicon.svg")}">
    <link rel="stylesheet" href="{asset("css/app.css")}">
    </head><body><main class="phone">
    <header class="att-head"><a class="brand" href="{home_href}" aria-label="Hadirkan home">
    <img class="brand-mark" src="{asset("img/logo-mark.png")}" width="36" height="36" alt="">Hadirkan</a></header>
    <section class="panel mt-5" role="alert"><p class="eyebrow">Status {status}</p>
    <h2>Unable to complete request</h2><p class="my-3">{escape(message)}</p>
    <p class="sub">Request {request_id}</p>
    <a class="button primary mt-4" href="{home_href}">{home_label}</a></section>
    </main></body></html>"""
    return Response(status, {"Content-Type": "text/html; charset=utf-8"}, html)


async def authorize(request, conn, role, page):
    user = await current(request, conn)
    if page and (response := await page_redirect(request, conn, user, role)) is not None:
        return user, response
    if role and not user:
        if role == "EMPLOYEE":
            raise Problem(401, "Scan the counter QR and sign in again.")
        raise Problem(401, "Please sign in again.")
    if role and user["role"] != role and not (role == "ADMIN" and user["role"] == "SUPER_ADMIN"):
        raise Problem(403, "Access denied.")
    if role in ADMIN_ROLES:
        await admin_context(request, conn, user)
    return user, None


def endpoint(role=None, page=False, *, detached=False, prepare=None, branch_lock="share"):
    # Detached handlers acquire their own short connections around queries.
    # prepare runs expensive password work between two access checks.
    def decorate(handler):
        async def run(request):
            if not allow(request):
                raise Problem(429, "Too many requests. Try again in a minute.")
            data = read_body(request)
            if not db.ready and not await db.check_schema():
                raise MigrationRequired
            if detached or (prepare and request.method != "GET"):
                user = None
                if role:
                    async with db.pool.connection() as conn:
                        user, _ = await authorize(request, conn, role, False)
                if detached:
                    return await handler(request, None, user, data)
                data = await prepare(request, user, data)
            async with db.pool.connection() as conn:
                user, response = await authorize(request, conn, role, page)
                if response is not None:
                    return response
                if role in ADMIN_ROLES and request.method != "GET":
                    async with conn.transaction():
                        # Serialize branch closure with mutations. Settings and archive
                        # take their own exclusive lock instead of upgrading one.
                        if branch_lock:
                            lock = "FOR UPDATE" if branch_lock == "update" else "FOR SHARE"
                            if not await db.one(
                                conn,
                                "SELECT id FROM organizations WHERE id=%s AND archived_at IS NULL "
                                + lock,
                                (user["organization_id"],),
                            ):
                                raise Problem(404, "Branch not found.")
                        return await handler(request, conn, user, data)
                return await handler(request, conn, user, data)

        async def guarded(request):
            request_id = uuid4().hex
            admin_route = request.url.path.startswith("/admin")
            try:
                result = await run(request)
            except (
                MigrationRequired,
                psycopg.errors.UndefinedTable,
                psycopg.errors.UndefinedColumn,
            ):
                db.ready = False
                result = error_response(
                    page,
                    503,
                    "Run database migrations first. Run make migrate-up from the project root.",
                    request_id,
                    admin_route=admin_route,
                )
            except Problem as exc:
                result = error_response(
                    page, exc.status, str(exc), request_id, exc.extra, admin_route=admin_route
                )
            except (psycopg.errors.ForeignKeyViolation, psycopg.errors.UniqueViolation):
                result = error_response(
                    page,
                    409,
                    "Already in use. Check the input or deactivate this record instead.",
                    request_id,
                    admin_route=admin_route,
                )
            except (ValueError, OverflowError, psycopg.DataError, psycopg.errors.CheckViolation):
                result = error_response(
                    page,
                    400,
                    "Check the submitted input.",
                    request_id,
                    admin_route=admin_route,
                )
            except Exception as exc:
                # Preserve stack frames, never interpolate SQL details, URLs or credentials.
                log.exception(
                    "Request %s failed in %s (%s)",
                    request_id,
                    handler.__name__,
                    type(exc).__name__,
                    exc_info=(RuntimeError, RuntimeError("Redacted"), exc.__traceback__),
                )
                result = error_response(
                    page,
                    503,
                    "Service unavailable. Please try again.",
                    request_id,
                    admin_route=admin_route,
                )
            if not result.headers.get("cache-control"):
                result.headers.set("Cache-Control", "no-store")
            result.headers.set("X-Request-ID", request_id)
            result.headers.set(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
            if settings().public_origin.startswith("https://"):
                result.headers.set("Strict-Transport-Security", "max-age=31536000")
            result.headers.set("Referrer-Policy", "no-referrer")
            result.headers.set("X-Content-Type-Options", "nosniff")
            result.headers.set("X-Frame-Options", "DENY")
            result.headers.set("Permissions-Policy", "camera=(self), geolocation=(), microphone=()")
            return result

        guarded.__name__ = handler.__name__
        return guarded

    return decorate
