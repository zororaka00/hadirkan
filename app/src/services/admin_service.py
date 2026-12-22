"""Manage delegated administrators within a single owner's branch collection."""

from psycopg import errors

from db import many, one
from security.auth import hash_secret
from security.dependencies import Problem, field, uid
from services.branch_service import branches


async def accounts(conn, owner):
    # Include the owner as a read-only row. Never serialize authentication data.
    return await many(
        conn,
        """SELECT u.id, u.name, u.email, u.role, u.is_active,
                  ARRAY(SELECT a.organization_id FROM admin_workspace_access a
                        WHERE a.admin_id=u.id ORDER BY a.organization_id) AS branch_ids
           FROM users u
           WHERE (u.id=%(owner)s AND u.role='SUPER_ADMIN')
              OR (u.managed_by=%(owner)s AND u.role='ADMIN')
           ORDER BY (u.id=%(owner)s) DESC, lower(u.name), u.id""",
        {"owner": owner["id"]},
    )


def account_fields(data, creating):
    accepted = {"name", "email", "password", "confirm_password", "is_active", "branch_ids"}
    if not data or data.keys() - accepted:
        raise Problem(400, "Check the admin input.")
    fields = {}
    if creating or "name" in data:
        fields["name"] = field(data, "name")
    if creating or "email" in data:
        fields["email"] = field(data, "email", 255, r"[^@\s]+@[^@\s]+")
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise Problem(400, "Choose an account status.")
        fields["is_active"] = data["is_active"]
    if creating or "password" in data or "confirm_password" in data:
        password = field(data, "password", 256, strip=False)
        if len(password) < 12:
            raise Problem(400, "Use a password with 12 to 256 characters.")
        if password != data.get("confirm_password"):
            raise Problem(400, "Password does not match.")
    return fields


async def assigned_branches(conn, owner, raw, admin_id=None):
    if not isinstance(raw, list) or not raw or not all(isinstance(i, str) for i in raw):
        raise Problem(400, "Select at least one branch.")
    ids = [uid(i) for i in raw]
    if len(set(ids)) != len(ids):
        raise Problem(400, "Select each branch only once.")
    allowed = {row["id"] for row in await branches(conn, owner)}
    if admin_id:
        retained = await many(
            conn,
            """SELECT a.organization_id FROM admin_workspace_access a
            JOIN organizations o ON o.id=a.organization_id
            WHERE a.admin_id=%s AND o.archived_at IS NOT NULL""",
            (admin_id,),
        )
        allowed.update(b["organization_id"] for b in retained)
    if not allowed.issuperset(ids):
        raise Problem(404, "Branch not found.")
    return ids


async def audit(conn, user, action, target, org=None, detail=None):
    text = detail.strip()[:600] if isinstance(detail, str) and detail.strip() else None
    await conn.execute(
        """INSERT INTO audit_logs(organization_id,actor_id,action,target_id,detail)
        VALUES(%s,%s,%s,%s,%s)""",
        (org or user["organization_id"], user["id"], action, target, text),
    )


async def prepare_admin(request, user, data):
    fields = account_fields(data, request.method == "POST")
    password_hash = await hash_secret(data["password"]) if "password" in data else None
    return fields, password_hash, data


async def save_admin(conn, owner, prepared, admin_id=None):
    creating = admin_id is None
    fields, password_hash, data = prepared
    try:
        async with conn.transaction():
            if creating:
                account = {"is_active": True}
            else:
                account = await one(
                    conn,
                    """SELECT name, email, is_active, organization_id FROM users
                       WHERE id=%s AND role='ADMIN' AND managed_by=%s FOR UPDATE""",
                    (admin_id, owner["id"]),
                )
                if not account:
                    raise Problem(404, "Admin not found.")
            account.update(fields)
            ids = None
            if creating or "branch_ids" in data:
                ids = await assigned_branches(conn, owner, data.get("branch_ids"), admin_id)
                if account.get("organization_id") not in ids:
                    account["organization_id"] = ids[0]
            account.update(owner=owner["id"], id=admin_id, password_hash=password_hash)
            if creating:
                row = await one(
                    conn,
                    """INSERT INTO users
                       (role, managed_by, organization_id, name, email, password_hash, is_active)
                       VALUES ('ADMIN', %(owner)s, %(organization_id)s, %(name)s, %(email)s,
                               %(password_hash)s, %(is_active)s) RETURNING id""",
                    account,
                )
                admin_id = row["id"]
            else:
                # A password or assignment change must also invalidate old tabs
                # and cookies. Reactivation never restores a previous session.
                await conn.execute(
                    """UPDATE users SET name=%(name)s, email=%(email)s, is_active=%(is_active)s,
                       organization_id=%(organization_id)s, session_version=session_version+1,
                       password_hash=COALESCE(%(password_hash)s, password_hash),
                       failed_login_attempts=CASE WHEN %(password_hash)s::text IS NULL
                           THEN failed_login_attempts ELSE 0 END,
                       locked_until=CASE WHEN %(password_hash)s::text IS NULL
                           THEN locked_until ELSE NULL END
                       WHERE id=%(id)s AND role='ADMIN' AND managed_by=%(owner)s""",
                    account,
                )
            if ids is not None:
                await conn.execute("DELETE FROM admin_branches WHERE admin_id=%s", (admin_id,))
                await conn.execute(
                    """INSERT INTO admin_branches(admin_id, organization_id)
                       SELECT %s, unnest(%s::uuid[])""",
                    (admin_id, ids),
                )
    except errors.UniqueViolation as exc:
        raise Problem(409, "This email is already in use.") from exc
    await audit(
        conn,
        owner,
        "admin.create" if creating else "admin.reset_password" if password_hash else "admin.update",
        admin_id,
        detail=f"{account['name']} ({account['email']})",
    )
    return {"id": admin_id}
