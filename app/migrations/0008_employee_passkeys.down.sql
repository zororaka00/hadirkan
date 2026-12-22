DO $$
BEGIN
    IF EXISTS (SELECT FROM users WHERE passkey_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Cannot remove passkeys while employees have registered credentials';
    END IF;
END $$;

ALTER TABLE counter_scans DROP COLUMN challenge, DROP COLUMN enrollment_id,
    DROP COLUMN enrollment_version;
ALTER TABLE users DROP COLUMN pin_login_allowed, DROP COLUMN passkey_id,
    DROP COLUMN passkey_public_key, DROP COLUMN passkey_sign_count,
    DROP COLUMN passkey_backup_eligible;
