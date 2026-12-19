-- Keep cross-workspace references invalid even for direct SQL clients.
ALTER TABLE users ADD COLUMN session_version integer NOT NULL DEFAULT 1,
    ADD UNIQUE (organization_id,id);
ALTER TABLE devices ADD COLUMN heartbeat_epoch bigint NOT NULL DEFAULT 0,
    ADD UNIQUE (organization_id,id);
ALTER TABLE shifts ADD UNIQUE (organization_id,id);
ALTER TABLE users ADD CONSTRAINT staff_shift_org FOREIGN KEY (organization_id,shift_id)
    REFERENCES shifts(organization_id,id) ON DELETE SET NULL (shift_id);
ALTER TABLE attendances
    ADD CONSTRAINT log_user_org FOREIGN KEY (organization_id,user_id) REFERENCES users(organization_id,id),
    ADD CONSTRAINT log_device_org FOREIGN KEY (organization_id,device_id) REFERENCES devices(organization_id,id);
