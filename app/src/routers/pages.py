from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, available_timezones

from robyn import SubRouter
from robyn.templating import JinjaTemplate

from config import settings
from db import many, one
from routers.api_admin import listing
from security.auth import ADMIN_ROLES
from security.dependencies import endpoint, redirect
from services.admin_service import accounts
from services.attendance_service import history, next_action
from services.branch_service import branches
from services.history_service import search
from services.report_service import month_for, monthly

router = SubRouter()
templates = JinjaTemplate(str(Path(__file__).resolve().parents[1] / "templates"))
templates.env.policies["json.dumps_kwargs"] = {"default": str, "sort_keys": True}


@lru_cache
def asset(path):
    file = Path(__file__).resolve().parents[1] / "static" / path
    return "/static/" + path + "?v=" + sha256(file.read_bytes()).hexdigest()[:12]


templates.env.globals["asset"] = asset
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
    if user:
        return redirect("/admin/dashboard" if user["role"] in ADMIN_ROLES else "/attendance")
    return redirect("/login")


@router.get("/setup")
@endpoint(page=True)
async def setup(request, conn, user, data):
    return render(
        "auth/setup.html",
        title="Create Workspace",
        zones=sorted(available_timezones()),
        token_required=bool(settings().setup_token),
    )


@router.get("/login")
@endpoint(page=True)
async def login(request, conn, user, data):
    if user and user["role"] == "EMPLOYEE":
        return redirect("/attendance")
    return render("auth/login.html", title="Employee Login")


@router.get("/admin/login")
@endpoint(page=True)
async def admin_login(request, conn, user, data):
    if user and user["role"] in ADMIN_ROLES:
        return redirect("/admin/dashboard")
    return render("auth/admin_login.html", title="Admin Login")


@router.get("/attendance")
@endpoint("EMPLOYEE", page=True)
async def attendance(request, conn, user, data):
    return render(
        "employee/attendance.html",
        user=user,
        title="Attendance",
        action=await next_action(conn, user["id"], datetime.now(UTC)),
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
        context["metrics"] = await one(
            conn,
            """SELECT count(*) FILTER(WHERE type='CHECK_IN') AS arrivals,
            count(*) FILTER(WHERE type='CHECK_OUT') AS departures,count(*) FILTER(WHERE is_late) AS late
            FROM attendances WHERE organization_id=%s AND recorded_at>=%s""",
            (org, today),
        )
        context["rows"] = await many(
            conn,
            """SELECT a.id,u.name,a.type,a.late_minutes,a.device_id,a.manual_entry,a.selfie_key IS NOT NULL AS has_photo,
            a.recorded_at AT TIME ZONE %s AS recorded_at,d.name AS device
            FROM attendances a JOIN users u ON a.user_id=u.id JOIN devices d ON a.device_id=d.id
            WHERE a.organization_id=%s AND a.recorded_at>=%s ORDER BY a.recorded_at DESC,a.id DESC""",
            (user["timezone"], org, today),
        )
        if request.headers.get("hx-request") == "true" or request.headers.get("x-dashboard") == "1":
            return render("admin/activity.html", **context)
    context["branches"] = await branches(conn, user)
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
        search_term = request.query_params.get("search", "").strip()
        action = request.query_params.get("action", "")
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
            u.name,l.action,l.target_id FROM audit_logs l LEFT JOIN users u ON u.id=l.actor_id
            WHERE l.organization_id=%(org)s AND (%(action)s='' OR l.action=%(action)s)
              AND (%(term)s='' OR strpos(lower(coalesce(u.name,'Server')),lower(%(term)s))>0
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
            telegram_chat_id,telegram_notify_enabled,telegram_send_selfie FROM organizations WHERE id=%s""",
            (org,),
        )
    if page == "reports":
        context["month"] = month_for(user, request.query_params.get("month", ""))
        context["rows"] = await monthly(conn, user, context["month"])
    return render("admin/" + page + ".html", **context)


for page in PAGE_TITLES:
    required_role = "SUPER_ADMIN" if page in ("admins", "audit") else "ADMIN"
    router.get("/admin/" + page)(endpoint(required_role, page=True)(admin))
