"""One workspace per branch. Access follows the signed in administrator."""

from db import many, one


async def branches(conn, user, branch_id=None, archived=False, *, include_policy=False):
    """Use the same access rule for the picker and individual admin requests."""
    extra = ", o.selfie_required, o.scan_expiry_minutes" if include_policy else ""
    return await many(
        conn,
        f"""SELECT o.id, o.name, o.slug, o.timezone, o.id = %(home)s AS is_home{extra}
           FROM admin_workspace_access a JOIN organizations o ON a.organization_id=o.id
           JOIN users u ON u.id=a.admin_id
           WHERE a.admin_id=%(admin)s AND u.is_active AND u.session_version=%(version)s
           AND (o.archived_at IS NOT NULL)=%(archived)s AND (%(branch)s::uuid IS NULL OR o.id = %(branch)s)
           ORDER BY is_home DESC, lower(o.name), o.slug""",
        {
            "admin": user["id"],
            "home": user["home_id"],
            "branch": branch_id,
            "archived": archived,
            "version": user["session_version"],
        },
    )


async def create_branch(conn, admin_id, details):
    # Only a freshly inserted workspace can receive a grant. A slug conflict
    # returns no row and cannot attach another owner's workspace.
    return await one(
        conn,
        """WITH branch AS (
               INSERT INTO organizations(name, slug, timezone) VALUES (%s, %s, %s)
               ON CONFLICT (slug) DO NOTHING RETURNING id, name, slug, timezone
           ), assigned AS (
               INSERT INTO admin_branches(admin_id, organization_id)
               SELECT %s, id FROM branch RETURNING organization_id
           )
           SELECT branch.* FROM branch JOIN assigned ON assigned.organization_id = branch.id""",
        (*details, admin_id),
    )
