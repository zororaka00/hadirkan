-- One discoverable credential per employee. PINs bootstrap enrollment only,
-- unless a branch administrator explicitly grants PIN sign-in.
ALTER TABLE users
    ADD COLUMN pin_login_allowed boolean NOT NULL DEFAULT false,
    ADD COLUMN passkey_id bytea UNIQUE,
    ADD COLUMN passkey_public_key bytea,
    ADD COLUMN passkey_sign_count bigint,
    ADD COLUMN passkey_backup_eligible boolean,
    ADD CONSTRAINT employee_passkey CHECK (
        (role = 'EMPLOYEE' OR (NOT pin_login_allowed AND passkey_id IS NULL))
        AND (
          (passkey_id IS NULL AND passkey_public_key IS NULL AND passkey_sign_count IS NULL
           AND passkey_backup_eligible IS NULL)
          OR (passkey_id IS NOT NULL AND octet_length(passkey_id) BETWEEN 1 AND 1023
              AND passkey_public_key IS NOT NULL AND passkey_sign_count IS NOT NULL
              AND passkey_sign_count BETWEEN 0 AND 4294967295 AND passkey_backup_eligible IS NOT NULL)
        )
    );

-- No previous PIN session or pending scan should skip first enrollment.
UPDATE users SET session_version=session_version+1 WHERE role='EMPLOYEE';
ALTER TABLE counter_scans
    ADD COLUMN challenge bytea,
    ADD COLUMN enrollment_id uuid,
    ADD COLUMN enrollment_version integer,
    ADD CONSTRAINT scan_enrollment CHECK (
        (enrollment_id IS NULL AND enrollment_version IS NULL)
        OR (enrollment_id IS NOT NULL AND enrollment_version IS NOT NULL AND challenge IS NOT NULL)
    );
