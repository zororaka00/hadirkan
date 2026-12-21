DO $$
BEGIN
    IF EXISTS (SELECT FROM audit_logs)
       OR EXISTS (SELECT FROM organizations WHERE archived_at IS NOT NULL)
       OR EXISTS (SELECT FROM attendances WHERE manual_entry OR selfie_deleted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Cannot remove operations with audit, archive, correction or retention data. Restore a backup instead.';
    END IF;
END $$;
DROP TABLE audit_logs;
DROP INDEX idx_selfie_retention;
ALTER TABLE attendances DROP CONSTRAINT correction_source;
ALTER TABLE attendances DROP CONSTRAINT source_record, DROP CONSTRAINT attendance_source,
    ALTER COLUMN selfie_key SET NOT NULL, ALTER COLUMN token_window SET NOT NULL,
    DROP COLUMN manual_entry, DROP COLUMN manual_reason, DROP COLUMN recorded_by,
    DROP COLUMN corrected_check_in, DROP COLUMN selfie_deleted_at;
ALTER TABLE organizations DROP COLUMN archived_at;
