-- 0001_init.up.sql
-- Initial schema for Hadirkan (Multi-tenant Anti-Fake GPS Attendance System - LAN Redirect Architecture)

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- Helper trigger function for automatic updated_at timestamps
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 1. Organizations (Multi-tenant root entity for SMEs / Managed Hosting)
CREATE TABLE organizations (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name                    VARCHAR(150) NOT NULL,
    slug                    VARCHAR(100) NOT NULL UNIQUE,
    timezone                VARCHAR(64) NOT NULL DEFAULT 'UTC',
    telegram_bot_token_enc  TEXT,                       -- Fernet-encrypted Telegram Bot token
    telegram_chat_id        VARCHAR(64),                -- Owner chat ID or admin group chat ID
    telegram_notify_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    telegram_send_selfie    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_organizations_updated_at
BEFORE UPDATE ON organizations
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 2. Work Shifts (Supports daytime and cross-midnight shifts where end_time < start_time)
CREATE TABLE shifts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id     UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name                VARCHAR(100) NOT NULL,
    start_time          TIME NOT NULL,
    end_time            TIME NOT NULL,
    late_tolerance_min  SMALLINT NOT NULL DEFAULT 10 CHECK (late_tolerance_min >= 0),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_shifts_org_name UNIQUE (organization_id, name)
);

CREATE INDEX idx_shifts_org_id ON shifts (organization_id);

CREATE TRIGGER trg_shifts_updated_at
BEFORE UPDATE ON shifts
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 3. Users (Admins & Employees with brute-force lockout protection)
CREATE TABLE users (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id         UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    shift_id                UUID REFERENCES shifts(id) ON DELETE SET NULL,
    role                    VARCHAR(20) NOT NULL CHECK (role IN ('ADMIN', 'EMPLOYEE')),
    name                    VARCHAR(150) NOT NULL,
    email                   VARCHAR(255),
    phone                   VARCHAR(32) NOT NULL,
    password_hash           TEXT,                       -- Argon2 hash for ADMIN login
    pin_hash                TEXT,                       -- Argon2 hash for EMPLOYEE 6-digit PIN
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    failed_login_attempts   SMALLINT NOT NULL DEFAULT 0 CHECK (failed_login_attempts >= 0),
    locked_until            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_users_org_phone UNIQUE (organization_id, phone)
);

-- Globally unique case-insensitive email when present (Admin login requires no org slug)
CREATE UNIQUE INDEX uq_users_email
    ON users (LOWER(email))
    WHERE email IS NOT NULL;

CREATE INDEX idx_users_org_role ON users (organization_id, role);
CREATE INDEX idx_users_shift_id ON users (shift_id);

CREATE TRIGGER trg_users_updated_at
BEFORE UPDATE ON users
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 4. ESP32 Devices (Local network TOTP redirectors)
CREATE TABLE devices (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id     UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name                VARCHAR(120) NOT NULL,
    device_code         VARCHAR(64) NOT NULL UNIQUE,
    secret_key          VARCHAR(64) NOT NULL,           -- 32-char hex/UTF-8 shared secret with ESP32
    local_ip            VARCHAR(45),                    -- Static or DHCP LAN IP (e.g. 192.168.1.250) used to generate printable QR sticker
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    last_seen_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_devices_org_id ON devices (organization_id);

CREATE TRIGGER trg_devices_updated_at
BEFORE UPDATE ON devices
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 5. Attendances (Check-in / Check-out logs with Anti-Replay & Local/S3 Storage tracking)
CREATE TABLE attendances (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id     UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id           UUID NOT NULL REFERENCES devices(id) ON DELETE RESTRICT,
    type                VARCHAR(20) NOT NULL CHECK (type IN ('CHECK_IN', 'CHECK_OUT')),
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_late             BOOLEAN NOT NULL DEFAULT FALSE,
    late_minutes        INTEGER NOT NULL DEFAULT 0 CHECK (late_minutes >= 0),
    selfie_storage      VARCHAR(16) NOT NULL DEFAULT 'local' CHECK (selfie_storage IN ('local', 's3')),
    selfie_key          TEXT NOT NULL,                  -- Relative path under LOCAL_STORAGE_DIR or S3 object key
    selfie_mime         VARCHAR(32) NOT NULL DEFAULT 'image/jpeg',
    token_window        BIGINT NOT NULL,                -- floor(unix_epoch / 30) matched during validation
    user_agent          TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_attendances_anti_replay UNIQUE (user_id, device_id, token_window)
);

CREATE INDEX idx_attendances_org_recorded_at ON attendances (organization_id, recorded_at DESC);
CREATE INDEX idx_attendances_user_recorded_at ON attendances (user_id, recorded_at DESC);
CREATE INDEX idx_attendances_device_id ON attendances (device_id);
