DROP INDEX IF EXISTS uq_attendances_user_day_type;
ALTER TABLE attendances
    DROP COLUMN IF EXISTS scheduled_end_at,
    DROP COLUMN IF EXISTS attendance_date;
ALTER TABLE shifts
    DROP CONSTRAINT IF EXISTS shifts_valid_duration;
