from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import unquote_plus, urlencode
from zoneinfo import ZoneInfo, available_timezones

from robyn import Response, SubRouter
from robyn.templating import JinjaTemplate

from config import settings
from db import many, one
from routers.api_admin import listing
from security import passkeys
from security.auth import ADMIN_ROLES, EMPLOYEE_SESSION_MINUTES
from security.dependencies import Problem, asset, endpoint, redirect
from security.scans import RESCAN, exchange, require_scan, same_branch
from security.totp import token_for_window
from services.admin_service import accounts
from services.attendance_service import (
    active_check_in,
    attendance_day,
    daily_check_in,
    history,
    shift_info,
    user_shift,
)
from services.branch_service import branches
from services.history_service import search
from services.report_service import month_for, monthly

router = SubRouter()
templates = JinjaTemplate(str(Path(__file__).resolve().parents[1] / "templates"))
templates.env.policies["json.dumps_kwargs"] = {"default": str, "sort_keys": True}


templates.env.globals["asset"] = asset
templates.env.globals["employee_session_minutes"] = EMPLOYEE_SESSION_MINUTES
render = templates.render_template
PAGE_TITLES = {
    "history": "Attendance History",
    "account": "My Account",
    "audit": "Audit Log",
    "dashboard": "Overview",
    "branches": "Branch",
    "admins": "Admin",
    "employees": "Employee",
    "devices": "Device",
    "reports": "Report",
    "settings": "Setting",
}


@router.get("/")
@endpoint(page=True)
async def home(request, conn, user, data):
    if user and user["role"] in ADMIN_ROLES:
        return redirect("/admin/dashboard")
    return render("auth/scan.html", title="Scan at the counter")


@router.get("/setup")
@endpoint(page=True)
async def setup(request, conn, user, data):
    return render(
        "auth/setup.html",
        title="Create Workspace",
        zones=sorted(available_timezones()),
        token_required=bool(settings().setup_token),
    )


def counter_page(handler):
    @endpoint(page=True)
    @wraps(handler)
    async def guarded(request, conn, user, data):
        try:
            return await handler(request, conn, user, data)
        except Problem as exc:
            if exc.status != 403:
                raise
            html = templates.env.get_template("auth/scan.html").render(
                title="Scan required", denied=True
            )
            return Response(403, {"Content-Type": "text/html; charset=utf-8"}, html)

    return guarded


@router.get("/scan")
@counter_page
async def scan(request, conn, user, data):
    return await exchange(conn, request.query_params, user)


@router.get("/login")
@counter_page
async def login(request, conn, user, data):
    ticket = await require_scan(conn, request, request.query_params.get("scan", ""))
    if ticket["employee_id"]:
        if same_branch(user, ticket) and user["id"] == ticket["employee_id"]:
            return redirect("/attendance?scan=" + ticket["nonce"])
        raise Problem(403, RESCAN)
    branch = {k: ticket[k] for k in ("name", "slug", "nonce", "selfie_required")}
    return render(
        "auth/login.html",
        title="Employee Login",
        branch=branch,
        passkey_options=await passkeys.options(conn, ticket),
        expires=ticket["expires_at"].isoformat(),
        now=datetime.now(UTC).isoformat(),
    )


@router.get("/admin/login")
@endpoint(page=True)
async def admin_login(request, conn, user, data):
    if user and user["role"] in ADMIN_ROLES:
        return redirect("/admin/dashboard")
    return render("auth/admin_login.html", title="Admin Login")


@router.get("/attendance")
@counter_page
async def attendance(request, conn, user, data):
    ticket = await require_scan(conn, request, request.query_params.get("scan", ""))
    if not ticket["employee_id"]:
        return redirect("/login?scan=" + ticket["nonce"])
    if not same_branch(user, ticket) or user["id"] != ticket["employee_id"]:
        raise Problem(403, RESCAN)
    now = datetime.now(UTC)
    active = await active_check_in(conn, user["id"], now, user["timezone"])
    done_entry = None
    if not active:
        shift_row = await user_shift(conn, user["id"], user["organization_id"])
        today_day = attendance_day(now.astimezone(ZoneInfo(user["timezone"])), shift_row)
        done_entry = await daily_check_in(conn, user["id"], today_day, user["timezone"], shift_row)
    opened = await one(
        conn,
        """UPDATE counter_scans SET opened=true,expected_check_in=%s
        WHERE nonce=%s AND employee_id=%s AND NOT opened AND expires_at>clock_timestamp() RETURNING nonce""",
        (active["id"] if active else None, ticket["nonce"], user["id"]),
    )
    if not opened:
        raise Problem(403, RESCAN)
    action = "CHECK_OUT" if active else "DONE" if done_entry else "CHECK_IN"
    return render(
        "employee/attendance.html",
        user=user,
        title="Attendance",
        action=action,
        done_entry=done_entry,
        scan=ticket["nonce"],
        token="" if done_entry else token_for_window(ticket["secret_key"], ticket["token_window"]),
        selfie_required=ticket["selfie_required"],
        expires=ticket["expires_at"].isoformat(),
        now=now.isoformat(),
        shift=(
            shift_info(
                active["recorded_at"],
                active,
                user["timezone"],
                scheduled_end_at=active["scheduled_end_at"],
                allow_fallback=active["attendance_date"] is None,
            )
            if active
            else None
        ),
        check_in=active["id"] if active else None,
        rows=(await history(conn, user))[:10],
    )


async def admin(request, conn, user, data):
    page = request.url.path.rsplit("/", 1)[1]
    org = user["organization_id"]
    now = datetime.now(ZoneInfo(user["timezone"]))
    context = {"user": user, "page": page, "title": PAGE_TITLES[page], "now": now}
    if page in ("dashboard", "devices"):
        context["devices"] = await listing(conn, org, "devices")
    if page in ("employees", "settings"):
        context["shifts"] = await listing(conn, org, "shifts")
    if page == "employees":
        context["employees"] = await listing(conn, org, "employees")
    if page == "dashboard":
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        context["since_yesterday"] = (today - timedelta(days=1)).date().isoformat()
        context["metrics"] = await one(
            conn,
            """SELECT count(*) FILTER(WHERE type='CHECK_IN') AS arrivals,
            count(*) FILTER(WHERE type='CHECK_OUT') AS departures,count(*) FILTER(WHERE is_late) AS late
            FROM attendances WHERE organization_id=%s AND recorded_at>=%s""",
            (org, today),
        )
        context["rows"] = await many(
            conn,
            """WITH ordered AS (
                SELECT a.id,a.user_id,a.device_id,a.type,a.recorded_at,a.scheduled_end_at,
                    a.late_minutes,a.manual_entry,
                    a.selfie_key IS NOT NULL AS has_photo,
                    a.selfie_deleted_at IS NOT NULL AS photo_expired,
                    lead(a.type) OVER seq AS next_type,
                    lead(a.recorded_at) OVER seq AS next_at
                FROM attendances a
                WHERE a.organization_id=%(org)s AND a.recorded_at>=%(since)s
                WINDOW seq AS (PARTITION BY a.user_id ORDER BY a.recorded_at,a.id)
            ), classified AS (
                SELECT *,
                    type='CHECK_IN'
                    AND (next_type IS DISTINCT FROM 'CHECK_OUT'
                         OR next_at>recorded_at+interval '16 hours')
                    AND (CASE
                        WHEN scheduled_end_at IS NOT NULL AND recorded_at < scheduled_end_at
                        THEN LEAST(recorded_at + interval '16 hours', scheduled_end_at + interval '9 hours')
                        ELSE recorded_at + interval '16 hours'
                    END) >= now() AS in_progress
                FROM ordered
            )
            SELECT c.id,u.name,c.type,c.late_minutes,c.device_id,c.manual_entry,
                c.has_photo,c.photo_expired,c.in_progress,
                c.recorded_at < %(today)s AS prior_day,
                c.recorded_at AT TIME ZONE %(zone)s AS recorded_at,d.name AS device
            FROM classified c JOIN users u ON c.user_id=u.id JOIN devices d ON c.device_id=d.id
            WHERE c.recorded_at>=%(today)s OR c.in_progress
            ORDER BY c.recorded_at DESC,c.id DESC""",
            {
                "org": org,
                "zone": user["timezone"],
                "today": today,
                "since": today - timedelta(hours=16),
            },
        )
        context["open_shifts"] = sum(1 for row in context["rows"] if row["in_progress"])
        if request.headers.get("hx-request") == "true" or request.headers.get("x-dashboard") == "1":
            return render("admin/activity.html", **context)
    context["branches"] = await branches(conn, user, include_policy=page == "branches")
    names = Counter(b["name"].lower() for b in context["branches"])
    for branch in context["branches"]:
        branch["label"] = branch["name"]
        if names[branch["name"].lower()] > 1:
            branch["label"] += " · " + branch["slug"]
    if page == "admins":
        context["accounts"] = await accounts(conn, user)
        for row in context["accounts"]:
            row["membership"] = set(row["branch_ids"])
            row["record"] = {k: v for k, v in row.items() if k != "membership"}
    if page in ("branches", "admins") and user["role"] == "SUPER_ADMIN":
        context["archived"] = await branches(conn, user, archived=True)
    if page == "history":
        context["employees"] = await listing(conn, org, "employees")
        context["devices"] = await listing(conn, org, "devices")
        result = await search(conn, user, request.query_params)
        context["result"] = result
        context["query"] = urlencode({"branch": org, **result["filters"]})
    if page == "audit":
        number = int(request.query_params.get("page", "1"))
        size = int(request.query_params.get("size", "10"))
        search_term = unquote_plus(request.query_params.get("search", "")).strip()
        action = unquote_plus(request.query_params.get("action", "")).strip()
        if (
            not 1 <= number <= 10000000
            or size not in (10, 25, 50, 100)
            or len(search_term) > 150
            or len(action) > 64
        ):
            raise ValueError
        entries = await many(
            conn,
            """SELECT l.recorded_at AT TIME ZONE %(zone)s AS stamp,
            u.name,l.action,l.target_id,l.detail FROM audit_logs l LEFT JOIN users u ON u.id=l.actor_id
            WHERE l.organization_id=%(org)s AND (%(action)s='' OR l.action=%(action)s)
              AND (%(term)s='' OR strpos(lower(coalesce(u.name,'Server')),lower(%(term)s))>0
                OR strpos(lower(coalesce(l.detail,'')),lower(%(term)s))>0
                OR strpos(l.target_id::text,lower(%(term)s))>0)
            ORDER BY l.recorded_at DESC,l.id DESC LIMIT %(limit)s OFFSET %(offset)s""",
            {
                "zone": user["timezone"],
                "org": org,
                "term": search_term,
                "action": action,
                "limit": size + 1,
                "offset": (number - 1) * size,
            },
        )
        actions = await many(
            conn,
            "SELECT DISTINCT action FROM audit_logs WHERE organization_id=%s ORDER BY action",
            (org,),
        )
        filters = {"size": size, "search": search_term, "action": action}
        context.update(
            entries=entries[:size],
            number=number,
            more=len(entries) > size,
            filters=filters,
            actions=actions,
            query=urlencode({"branch": org, **filters}),
        )
    if page == "settings" or (page == "branches" and user["role"] == "SUPER_ADMIN"):
        context["zones"] = sorted(available_timezones())
    if page == "settings":
        context["org"] = await one(
            conn,
            """SELECT telegram_bot_token_enc IS NOT NULL AS configured,
            telegram_chat_id,telegram_notify_enabled,telegram_send_selfie,
            selfie_required,scan_expiry_minutes
            FROM organizations WHERE id=%s""",
            (org,),
        )
    if page == "reports":
        context["month"] = month_for(user, request.query_params.get("month", ""))
        context["rows"] = await monthly(conn, user, context["month"])
    return render("admin/" + page + ".html", **context)


for page in PAGE_TITLES:
    required_role = "SUPER_ADMIN" if page in ("admins", "audit") else "ADMIN"
    router.get("/admin/" + page)(endpoint(required_role, page=True)(admin))
