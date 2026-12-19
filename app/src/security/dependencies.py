"""One boundary for input validation, role checks and private responses."""

import json
import logging
import re
from urllib.parse import quote
from uuid import UUID

import psycopg
from robyn import Response

import db
from config import settings
from security.auth import current
from services.setup_service import MigrationRequired, needs_setup

log = logging.getLogger(__name__)


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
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


def read_body(request):
    if request.method == "GET":
        return {}
    origin = request.headers.get("origin")
    if origin and origin != settings().public_origin.rstrip("/"):
        raise Problem(403, "Unexpected request origin.")
    if len(request.body) > 210000:
        raise Problem(413, "Request too large.")
    if not request.body:
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise Problem(403, "Unexpected request origin.")
        return {}
    if (request.headers.get("content-type") or "").split(";")[0].lower() != "application/json":
        raise Problem(415, "Send JSON.")
    payload = json.loads(request.body)
    if not isinstance(payload, dict):
        raise Problem(400, "Expected an object.")
    return payload


async def page_redirect(request, conn, user, role):
    path = request.url.path
    if not user or user["role"] != "ADMIN":
        if await needs_setup(conn):
            return None if path == "/setup" else redirect("/setup")
    if path == "/setup":
        return redirect("/")
    if role and (not user or user["role"] != role):
        token = request.query_params.get("t", "")
        if path == "/attendance" and re.fullmatch("[0-9]{6}", token):
            path += "?t=" + token
        login = "/admin/login" if role == "ADMIN" else "/login"
        return redirect(login + "?next=" + quote(path, safe=""))
    return None


def endpoint(role=None, page=False):
    def decorate(handler):
        async def guarded(request):
            try:
                data = read_body(request)
                async with db.pool.connection() as conn:
                    user = await current(request, conn)
                    result = await page_redirect(request, conn, user, role) if page else None
                    if result is None:
                        if role and not user:
                            raise Problem(401, "Please sign in again.")
                        if role and user["role"] != role:
                            raise Problem(403, "Access denied.")
                        result = await handler(request, conn, user, data)
            except (
                MigrationRequired,
                psycopg.errors.UndefinedTable,
                psycopg.errors.UndefinedColumn,
            ):
                message = (
                    "Run database migrations first. Run make migrate-up from the project root."
                )
                result = (
                    Response(503, {"Content-Type": "text/plain; charset=utf-8"}, message)
                    if page
                    else reply({"error": message}, 503)
                )
            except Problem as exc:
                result = reply({"error": str(exc)}, exc.status)
            except (psycopg.errors.ForeignKeyViolation, psycopg.errors.UniqueViolation):
                result = reply(
                    {
                        "error": "Already in use. Check the details or deactivate this record instead."
                    },
                    409,
                )
            except (
                ValueError,
                TypeError,
                OverflowError,
                psycopg.DataError,
                psycopg.errors.CheckViolation,
            ):
                result = reply({"error": "Check the submitted values."}, 400)
            except Exception as exc:
                log.error("Request failed in %s (%s)", handler.__name__, type(exc).__name__)
                result = reply({"error": "Service unavailable. Please try again."}, 503)
            if not result.headers.get("cache-control"):
                result.headers.set("Cache-Control", "no-store")
            result.headers.set("Referrer-Policy", "no-referrer")
            result.headers.set("X-Content-Type-Options", "nosniff")
            result.headers.set("X-Frame-Options", "DENY")
            result.headers.set("Permissions-Policy", "camera=(self), geolocation=(), microphone=()")
            return result

        guarded.__name__ = handler.__name__
        return guarded

    return decorate
