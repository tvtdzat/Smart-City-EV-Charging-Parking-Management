-- Optional benchmark; run only in a disposable copy, using psql -f.
-- Uses 20,000 NON-overlapping reservations and rolls them back.
SET search_path=ev,public;
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status)
SELECT 'BENCH-'||n,'USR-001','SLT-001','VEH-001',
 timestamptz '2040-01-01 08:00+07'+n*interval '1 day',
 timestamptz '2040-01-01 09:00+07'+n*interval '1 day','CONFIRMED'
FROM generate_series(1,20000) AS n;
ANALYZE reservations;
-- A: let the planner choose, normally a range index scan.
EXPLAIN (ANALYZE,BUFFERS)
SELECT * FROM reservations WHERE user_id='USR-001'
AND scheduled_start>='2080-01-01 00:00+07' AND scheduled_start<'2080-01-02 00:00+07';
-- B: compare with a forced sequential scan on the SAME data.
SET LOCAL enable_indexscan=off;
SET LOCAL enable_indexonlyscan=off;
SET LOCAL enable_bitmapscan=off;
EXPLAIN (ANALYZE,BUFFERS)
SELECT * FROM reservations WHERE user_id='USR-001'
AND scheduled_start>='2080-01-01 00:00+07' AND scheduled_start<'2080-01-02 00:00+07';
ROLLBACK;
ANALYZE ev.reservations;
