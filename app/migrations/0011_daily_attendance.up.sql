-- 0011_daily_attendance.up.sql
-- Track each shift local date and scheduled shift end snapshot, enforce valid
-- shift durations (1 minute to 14 hours), and allow at most one check in and
-- one check out per employee per attendance day.
ALTER TABLE shifts
    ADD CONSTRAINT shifts_valid_duration CHECK (
        start_time <> end_time
        AND (
            CASE
                WHEN end_time > start_time THEN end_time - start_time
                ELSE (time '24:00:00' - start_time) + (end_time - time '00:00:00')
            END
        ) BETWEEN interval '1 minute' AND interval '14 hours'
    ) NOT VALID;

ALTER TABLE attendances
    ADD COLUMN attendance_date date,
    ADD COLUMN scheduled_end_at timestamptz;

-- Backfill existing CHECK_IN rows with their shift local date and scheduled
-- end snapshot, leaving any pre-existing historical duplicate attendance_date
-- rows NULL so upgrades never fail.
WITH shift_metrics AS (
    SELECT a.id,
           a.user_id,
           a.recorded_at,
           o.timezone,
           s.start_time,
           s.end_time,
           (a.recorded_at AT TIME ZONE o.timezone) AS local_ts,
           CASE
               WHEN s.start_time IS NULL OR s.end_time IS NULL OR s.start_time = s.end_time THEN NULL
               WHEN s.end_time > s.start_time THEN EXTRACT(EPOCH FROM (s.end_time - s.start_time))
               ELSE EXTRACT(EPOCH FROM ((time '24:00:00' - s.start_time) + (s.end_time - time '00:00:00')))
           END AS dur_sec
    FROM attendances a
    JOIN organizations o ON o.id = a.organization_id
    JOIN users u ON u.id = a.user_id
    LEFT JOIN shifts s ON s.id = u.shift_id
    WHERE a.type = 'CHECK_IN'
),
shift_cutovers AS (
    SELECT id,
           user_id,
           recorded_at,
           timezone,
           start_time,
           end_time,
           local_ts,
           dur_sec,
           EXTRACT(EPOCH FROM local_ts::time) AS local_sec,
           CASE
               WHEN dur_sec IS NULL THEN NULL
               ELSE EXTRACT(EPOCH FROM start_time)
                    - LEAST((86400.0 - dur_sec) / 2.0, GREATEST(0.0, 54000.0 - dur_sec))
           END AS cutover_sec
    FROM shift_metrics
),
ranked_check_ins AS (
    SELECT id,
           user_id,
           recorded_at,
           timezone,
           start_time,
           end_time,
           dur_sec,
           CASE
               WHEN cutover_sec IS NULL THEN local_ts::date
               WHEN cutover_sec < 0 AND local_sec >= cutover_sec + 86400.0 THEN local_ts::date + 1
               WHEN cutover_sec >= 0 AND local_sec < cutover_sec THEN local_ts::date - 1
               ELSE local_ts::date
           END AS shift_date
    FROM shift_cutovers
),
first_check_ins AS (
    SELECT id,
           shift_date,
           CASE
               WHEN dur_sec IS NULL THEN NULL
               ELSE LEAST(
                   ((shift_date + CASE WHEN end_time < start_time THEN 1 ELSE 0 END) + end_time)
                       AT TIME ZONE timezone,
                   recorded_at + interval '15 hours'
               )
           END AS scheduled_end_at,
           row_number() OVER (
               PARTITION BY user_id, shift_date
               ORDER BY recorded_at, id
           ) AS seq
    FROM ranked_check_ins
)
UPDATE attendances a
SET attendance_date = CASE WHEN f.seq = 1 THEN f.shift_date ELSE NULL END,
    scheduled_end_at = f.scheduled_end_at
FROM first_check_ins f
WHERE a.id = f.id;

-- Backfill CHECK_OUT rows with their paired CHECK_IN attendance_date.
WITH paired_check_outs AS (
    SELECT co.id,
           co.user_id,
           co.recorded_at,
           COALESCE(ci_manual.attendance_date, ci_auto.attendance_date) AS shift_date
    FROM attendances co
    LEFT JOIN attendances ci_manual
        ON ci_manual.id = co.corrected_check_in
    LEFT JOIN LATERAL (
        SELECT ci.attendance_date
        FROM attendances ci
        WHERE ci.user_id = co.user_id
          AND ci.type = 'CHECK_IN'
          AND ci.recorded_at < co.recorded_at
          AND ci.recorded_at >= co.recorded_at - interval '16 hours'
        ORDER BY ci.recorded_at DESC, ci.id DESC
        LIMIT 1
    ) ci_auto ON co.corrected_check_in IS NULL
    WHERE co.type = 'CHECK_OUT'
),
first_check_outs AS (
    SELECT id,
           shift_date,
           row_number() OVER (
               PARTITION BY user_id, shift_date
               ORDER BY recorded_at, id
           ) AS seq
    FROM paired_check_outs
    WHERE shift_date IS NOT NULL
)
UPDATE attendances a
SET attendance_date = f.shift_date
FROM first_check_outs f
WHERE a.id = f.id AND f.seq = 1;

CREATE UNIQUE INDEX uq_attendances_user_day_type
    ON attendances (user_id, attendance_date, type)
    WHERE attendance_date IS NOT NULL;
