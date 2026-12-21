-- Before this migration each admin owned an independent collection of branches.
-- Keep those collections separate, even when several owners use one deployment.
ALTER TABLE users DROP CONSTRAINT users_role_check;
UPDATE users SET role='SUPER_ADMIN' WHERE role='ADMIN';
ALTER TABLE users
    ADD COLUMN managed_by uuid REFERENCES users(id) ON DELETE RESTRICT,
    ALTER COLUMN phone DROP NOT NULL,
    ADD CONSTRAINT users_role_check CHECK (role IN ('SUPER_ADMIN', 'ADMIN', 'EMPLOYEE')),
    ADD CONSTRAINT admin_manager_check CHECK (
        (role='ADMIN') = (managed_by IS NOT NULL) AND managed_by IS DISTINCT FROM id
    ),
    ADD CONSTRAINT user_phone_check CHECK (role='ADMIN' OR phone IS NOT NULL);
CREATE INDEX idx_managed_admin ON users(managed_by) WHERE managed_by IS NOT NULL;

-- The default branch is implicit only for an owner. An assigned admin must
-- have an explicit grant, even when opening the default branch without a URL id.
CREATE VIEW admin_workspace_access AS
WITH owned AS NOT MATERIALIZED (
    SELECT id AS admin_id, organization_id FROM users WHERE role='SUPER_ADMIN'
    UNION
    SELECT b.admin_id, b.organization_id FROM admin_branches b
    JOIN users u ON u.id=b.admin_id WHERE u.role='SUPER_ADMIN'
)
SELECT admin_id, organization_id FROM owned
UNION ALL
SELECT u.id, b.organization_id
FROM users u
JOIN admin_branches b ON b.admin_id=u.id
JOIN owned o ON o.admin_id=u.managed_by AND o.organization_id=b.organization_id
WHERE u.role='ADMIN';
