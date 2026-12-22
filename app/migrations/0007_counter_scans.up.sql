-- A scan URL can be exchanged once, even across application workers.
CREATE TABLE counter_scans (
    nonce varchar(32) PRIMARY KEY,
    ticket_hash bytea NOT NULL UNIQUE,
    device_id uuid NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    token_window bigint NOT NULL,
    signature char(64) NOT NULL,
    expires_at timestamptz NOT NULL,
    employee_id uuid,
    expected_check_in uuid,
    opened boolean NOT NULL DEFAULT false,
    submitted boolean NOT NULL DEFAULT false
);
CREATE INDEX idx_scan_expiry ON counter_scans(expires_at);
