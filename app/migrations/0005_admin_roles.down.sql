-- The older application treats every admin as an owner. Never silently
-- elevate delegated accounts, including inactive ones, during a rollback.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM users WHERE role='ADMIN') THEN
        RAISE EXCEPTION 'Cannot remove admin roles while delegated accounts exist';
    END IF;
END $$;
DROP VIEW admin_workspace_access;
ALTER TABLE users
    DROP CONSTRAINT admin_manager_check,
    DROP CONSTRAINT user_phone_check,
    DROP CONSTRAINT users_role_check,
    ALTER COLUMN phone SET NOT NULL,
    DROP COLUMN managed_by;
UPDATE users SET role='ADMIN' WHERE role='SUPER_ADMIN';
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('ADMIN','EMPLOYEE'));
