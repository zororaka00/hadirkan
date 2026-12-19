ALTER TABLE attendances DROP CONSTRAINT log_user_org, DROP CONSTRAINT log_device_org;
ALTER TABLE users DROP CONSTRAINT staff_shift_org, DROP CONSTRAINT users_organization_id_id_key,
    DROP COLUMN session_version;
ALTER TABLE shifts DROP CONSTRAINT shifts_organization_id_id_key;
ALTER TABLE devices DROP CONSTRAINT devices_organization_id_id_key, DROP COLUMN heartbeat_epoch;
