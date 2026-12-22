import csv
import re
from datetime import datetime
from io import BytesIO, StringIO
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from db import many
from security.dependencies import Problem


def month_for(user, value=None):
    value = value or datetime.now(ZoneInfo(user["timezone"])).strftime("%Y-%m")
    if not re.fullmatch("[1-9][0-9]{3}-(0[1-9]|1[0-2])", value):
        raise Problem(400, "Choose a month in YYYY-MM format.")
    return value


async def monthly(conn, user, month):
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=ZoneInfo(user["timezone"]))
    end = start.replace(month=start.month % 12 + 1, year=start.year + int(start.month == 12))
    return await many(
        conn,
        """WITH ordered AS (
        SELECT user_id,recorded_at,attendance_date,scheduled_end_at,type,is_late,late_minutes,
        lead(type) OVER seq AS next_type,lead(recorded_at) OVER seq AS checkout
        FROM attendances WHERE organization_id=%s AND recorded_at>=%s
        AND recorded_at < %s::timestamptz + interval '16 hours'
        WINDOW seq AS (PARTITION BY user_id ORDER BY recorded_at,id)
    )
    SELECT u.name,u.phone,CASE WHEN u.is_active THEN 'Active' ELSE 'Inactive' END AS status,
        count(a.user_id) FILTER (
            WHERE (CASE
                WHEN a.scheduled_end_at IS NOT NULL AND a.recorded_at < a.scheduled_end_at
                THEN LEAST(a.recorded_at + interval '16 hours', a.scheduled_end_at + interval '9 hours')
                ELSE a.recorded_at + interval '16 hours'
            END) < now()
            AND (a.next_type IS DISTINCT FROM 'CHECK_OUT'
              OR a.checkout-a.recorded_at>interval '16 hours')) AS incomplete_shifts,
        count(distinct coalesce(a.attendance_date, (a.recorded_at AT TIME ZONE %s)::date)) AS attendance_days,
        count(*) FILTER (WHERE a.is_late) AS late_count,coalesce(sum(a.late_minutes),0) AS late_minutes,
        round(coalesce(sum(EXTRACT(EPOCH FROM a.checkout-a.recorded_at))
          FILTER (WHERE next_type='CHECK_OUT' AND a.checkout-a.recorded_at<=interval '16 hours'),0)/3600,2)::float8 AS worked_hours
        FROM users u LEFT JOIN ordered a ON a.user_id=u.id AND a.type='CHECK_IN' AND a.recorded_at<%s
        WHERE u.organization_id=%s AND u.role='EMPLOYEE' AND (u.is_active OR EXISTS(
            SELECT FROM attendances r WHERE r.user_id=u.id AND r.type='CHECK_IN'
              AND r.recorded_at>=%s AND r.recorded_at<%s))
            GROUP BY u.id ORDER BY u.name,u.id""",
        (
            user["organization_id"],
            start,
            end,
            user["timezone"],
            end,
            user["organization_id"],
            start,
            end,
        ),
    )


def safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export(rows, fmt):
    headers = [
        "Employee",
        "Phone",
        "Attendance days",
        "Late count",
        "Late minutes",
        "Worked hours",
        "Incomplete shifts",
        "Status",
    ]
    values = [
        [
            safe(row.get(key, "Active" if key == "status" else 0))
            for key in (
                "name",
                "phone",
                "attendance_days",
                "late_count",
                "late_minutes",
                "worked_hours",
                "incomplete_shifts",
                "status",
            )
        ]
        for row in rows
    ]
    if fmt == "csv":
        text = StringIO()
        csv.writer(text).writerows([headers, *values])
        return text.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8"
    if fmt != "xlsx":
        raise Problem(400, "Choose json, xlsx or csv.")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Attendance"
    sheet.freeze_panes = "A2"
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="125C4B")
        sheet.column_dimensions[cell.column_letter].width = 24
    for row in values:
        sheet.append(row)
    out = BytesIO()
    workbook.save(out)
    return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
