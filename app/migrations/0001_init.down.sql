-- 0001_init.down.sql
-- Rollback initial schema for Hadirkan

DROP TABLE IF EXISTS attendances;
DROP TABLE IF EXISTS devices;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS shifts;
DROP TABLE IF EXISTS organizations;

DROP FUNCTION IF EXISTS set_updated_at();
