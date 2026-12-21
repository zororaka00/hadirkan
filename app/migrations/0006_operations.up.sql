ALTER TABLE organizations ADD COLUMN archived_at timestamptz;

ALTER TABLE attendances
    ADD COLUMN manual_entry boolean NOT NULL DEFAULT false,
    ADD COLUMN manual_reason text,
    ADD COLUMN recorded_by uuid REFERENCES users(id) ON DELETE RESTRICT,
    ADD COLUMN corrected_check_in uuid UNIQUE,
    ADD CONSTRAINT source_record UNIQUE (organization_id, user_id, device_id, id),
    ADD CONSTRAINT correction_source FOREIGN KEY (organization_id, user_id, device_id, corrected_check_in)
        REFERENCES attendances(organization_id, user_id, device_id, id) ON DELETE RESTRICT,
    ADD COLUMN selfie_deleted_at timestamptz,
    ALTER COLUMN selfie_key DROP NOT NULL,
    ALTER COLUMN token_window DROP NOT NULL,
    ADD CONSTRAINT attendance_source CHECK (
        (manual_entry AND type='CHECK_OUT' AND recorded_by IS NOT NULL
         AND corrected_check_in IS NOT NULL AND manual_reason IS NOT NULL
         AND length(trim(manual_reason)) BETWEEN 1 AND 500
         AND token_window IS NULL AND selfie_key IS NULL AND selfie_deleted_at IS NULL)
        OR (NOT manual_entry AND token_window IS NOT NULL AND recorded_by IS NULL
            AND manual_reason IS NULL AND corrected_check_in IS NULL AND
            ((selfie_deleted_at IS NULL) = (selfie_key IS NOT NULL)))
    );
CREATE INDEX idx_selfie_retention ON attendances(recorded_at, id) WHERE selfie_key IS NOT NULL;

CREATE TABLE audit_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    actor_id uuid REFERENCES users(id) ON DELETE SET NULL,
    action varchar(64) NOT NULL,
    target_id uuid,
    recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_branch ON audit_logs(organization_id, recorded_at DESC, id DESC);
