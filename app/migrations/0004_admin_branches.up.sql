-- The original users.organization_id remains the home branch. Only additional
-- branches need a grant, so existing workspaces stay separate on upgrade.
CREATE TABLE admin_branches (
    admin_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    PRIMARY KEY (admin_id, organization_id)
);
CREATE INDEX idx_admin_branches_org ON admin_branches (organization_id);
