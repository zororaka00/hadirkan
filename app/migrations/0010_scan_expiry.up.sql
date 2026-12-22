-- Let a Super Admin configure how many minutes a verified QR scan remains open
-- for passkey setup, sign-in and attendance confirmation (default 5 minutes).
ALTER TABLE organizations
    ADD COLUMN scan_expiry_minutes smallint NOT NULL DEFAULT 5
    CHECK (scan_expiry_minutes BETWEEN 1 AND 30);
