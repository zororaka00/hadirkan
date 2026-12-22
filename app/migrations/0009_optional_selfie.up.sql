-- Let a Super Admin decide per branch whether attendance requires a selfie.
-- Defaults to false so passkey or approved PIN sign-in works without a camera.
ALTER TABLE organizations
    ADD COLUMN selfie_required boolean NOT NULL DEFAULT false;

ALTER TABLE attendances
    DROP CONSTRAINT attendance_source,
    ADD CONSTRAINT attendance_source CHECK (
        (manual_entry AND type='CHECK_OUT' AND recorded_by IS NOT NULL
         AND corrected_check_in IS NOT NULL AND manual_reason IS NOT NULL
         AND length(trim(manual_reason)) BETWEEN 1 AND 500
         AND token_window IS NULL AND selfie_key IS NULL AND selfie_deleted_at IS NULL)
        OR (NOT manual_entry AND token_window IS NOT NULL AND recorded_by IS NULL
            AND manual_reason IS NULL AND corrected_check_in IS NULL
            AND (selfie_deleted_at IS NULL OR selfie_key IS NULL))
    );
