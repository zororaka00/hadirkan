DO $$
BEGIN
    IF EXISTS (
        SELECT FROM attendances
        WHERE NOT manual_entry AND selfie_key IS NULL AND selfie_deleted_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Cannot remove optional selfie support while attendance records without selfies exist';
    END IF;
END $$;

ALTER TABLE attendances
    DROP CONSTRAINT attendance_source,
    ADD CONSTRAINT attendance_source CHECK (
        (manual_entry AND type='CHECK_OUT' AND recorded_by IS NOT NULL
         AND corrected_check_in IS NOT NULL AND manual_reason IS NOT NULL
         AND length(trim(manual_reason)) BETWEEN 1 AND 500
         AND token_window IS NULL AND selfie_key IS NULL AND selfie_deleted_at IS NULL)
        OR (NOT manual_entry AND token_window IS NOT NULL AND recorded_by IS NULL
            AND manual_reason IS NULL AND corrected_check_in IS NULL AND
            ((selfie_deleted_at IS NULL) = (selfie_key IS NOT NULL)))
    );

ALTER TABLE organizations
    DROP COLUMN selfie_required;
