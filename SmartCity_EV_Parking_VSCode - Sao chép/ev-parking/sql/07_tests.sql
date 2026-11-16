-- Run on freshly seeded database. All test mutations are rolled back.
SET search_path=ev,public;
CREATE OR REPLACE FUNCTION pg_temp.expect_error(q text,wanted text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE caught text;
BEGIN
 BEGIN
  EXECUTE q;
  SET CONSTRAINTS ALL IMMEDIATE;
 EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS caught=RETURNED_SQLSTATE;
 END;
 IF caught IS DISTINCT FROM wanted THEN
  RAISE EXCEPTION 'Expected SQLSTATE %, got % for %',wanted,coalesce(caught,'SUCCESS'),q;
 END IF;
END $$;

-- 01 sixteen base tables
BEGIN;
DO $$ BEGIN IF NOT ((SELECT count(*)=16 FROM information_schema.tables WHERE table_schema='ev' AND table_type='BASE TABLE')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 01 sixteen base tables'; END $$;

-- 02 full EV invoice and wallet
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:30+07',0);SELECT pay_wallet('TEST-I');DO $$ BEGIN IF NOT ((SELECT total_payable=85000 AND payment_status='PAID' FROM v_invoice_totals WHERE invoice_id='TEST-I')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;DO $$ BEGIN IF NOT ((SELECT wallet_balance=915000 FROM ev_drivers WHERE user_id='USR-001')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 02 full EV invoice and wallet'; END $$;

-- 03 wallet nonnegative
BEGIN;
SELECT pg_temp.expect_error($bad$UPDATE ev_drivers SET wallet_balance=-1 WHERE user_id='USR-001'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 03 wallet nonnegative'; END $$;

-- 04 email unique
BEGIN;
SELECT pg_temp.expect_error($bad$UPDATE users SET email='an@example.test' WHERE user_id='USR-002'$bad$,'23505');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 04 email unique'; END $$;

-- 05 hierarchy disjoint
BEGIN;
SELECT pg_temp.expect_error($bad$UPDATE vehicles SET vehicle_category='CONVENTIONAL' WHERE vehicle_id='VEH-001'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 05 hierarchy disjoint'; END $$;

-- 06 hierarchy total
BEGIN;
SELECT pg_temp.expect_error($bad$DELETE FROM electric_vehicles WHERE vehicle_id='VEH-001'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 06 hierarchy total'; END $$;

-- 07 station capacity
BEGIN;
SELECT pg_temp.expect_error($bad$UPDATE charging_stations SET total_slots=4 WHERE station_id='STA-001'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 07 station capacity'; END $$;

-- 08 overlapping booking
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');SELECT pg_temp.expect_error($bad$INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-B','USR-001','SLT-001','VEH-001','2030-01-10 11:00+07','2030-01-10 12:00+07','CONFIRMED');$bad$,'23P01');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 08 overlapping booking'; END $$;

-- 09 adjacent bookings
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-B','USR-001','SLT-001','VEH-001','2030-01-10 12:00+07','2030-01-10 13:00+07','CONFIRMED');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 09 adjacent bookings'; END $$;

-- 10 cancel releases slot
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');UPDATE reservations SET booking_status='CANCELLED' WHERE booking_id='TEST-A';INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-B','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 10 cancel releases slot'; END $$;

-- 11 no show expiry
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');SELECT expire_no_shows('2030-01-10 10:16+07');DO $$ BEGIN IF NOT ((SELECT booking_status='NO_SHOW' FROM reservations WHERE booking_id='TEST-A')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 11 no show expiry'; END $$;

-- 12 conventional vehicle cannot charge
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-002',NULL,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 12 conventional vehicle cannot charge'; END $$;

-- 13 incompatible connector
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-002','VEH-001',NULL,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 13 incompatible connector'; END $$;

-- 14 double payment
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:30+07',0);SELECT pay_wallet('TEST-I');SELECT pg_temp.expect_error($bad$SELECT pay_wallet('TEST-I')$bad$,'P0001');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 14 double payment'; END $$;

-- 15 insufficient wallet
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:30+07',0);UPDATE ev_drivers SET wallet_balance=0 WHERE user_id='USR-001';SELECT pg_temp.expect_error($bad$SELECT pay_wallet('TEST-I')$bad$,'P0001');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 15 insufficient wallet'; END $$;

-- 16 closed session needs invoice
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$UPDATE parking_sessions SET exit_time='2026-11-12 09:00+07' WHERE parking_session_id='TEST-P'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 16 closed session needs invoice'; END $$;

-- 17 historical vehicle deletion
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:30+07',0);SELECT pg_temp.expect_error($bad$DELETE FROM vehicles WHERE vehicle_id='VEH-001'$bad$,'23503');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 17 historical vehicle deletion'; END $$;

-- 18 decreasing meter
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$UPDATE charging_sessions SET meter_end_kwh=99 WHERE charging_session_id='TEST-C'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 18 decreasing meter'; END $$;

-- 19 grace period free
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:10+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:10+07');DO $$ BEGIN IF NOT ((SELECT total_payable=70000 FROM v_invoice_totals WHERE invoice_id='TEST-I')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 19 grace period free'; END $$;

-- 20 cross-tariff rejected
BEGIN;
SELECT pg_temp.expect_error($bad$SELECT interval_tariff('STA-001','2026-11-12 16:00+07','2026-11-12 18:00+07')$bad$,'P0001');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 20 cross-tariff rejected'; END $$;

-- 21 regular parking charge
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-003','VEH-002',NULL,'2026-11-12 08:00+07');SELECT checkout('TEST-P','TEST-I','2026-11-12 09:00+07');DO $$ BEGIN IF NOT ((SELECT total_payable=10000 FROM v_invoice_totals WHERE invoice_id='TEST-I')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 21 regular parking charge'; END $$;

-- 22 anti squatting charge
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-002',NULL,'2026-11-12 08:00+07');SELECT checkout('TEST-P','TEST-I','2026-11-12 10:00+07');DO $$ BEGIN IF NOT ((SELECT total_payable=60000 FROM v_invoice_totals WHERE invoice_id='TEST-I')) THEN RAISE EXCEPTION 'Assertion failed'; END IF; END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 22 anti squatting charge'; END $$;

-- 23 invalid SOC
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$UPDATE charging_sessions SET end_soc_pct=101 WHERE charging_session_id='TEST-C'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 23 invalid SOC'; END $$;

-- 24 charging wrong parent slot
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$UPDATE charging_sessions SET slot_id='SLT-002' WHERE charging_session_id='TEST-C'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 24 charging wrong parent slot'; END $$;

-- 25 simultaneous active occupancy
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$SELECT arrive('TEST-Q','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');$bad$,'P0001');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 25 simultaneous active occupancy'; END $$;

-- 26 reservation checkin match
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');SELECT pg_temp.expect_error($bad$SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001','TEST-A','2026-11-12 08:00+07');$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 26 reservation checkin match'; END $$;

-- 27 referenced booking edit rejected
BEGIN;
INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES('TEST-A','USR-001','SLT-001','VEH-001','2030-01-10 10:00+07','2030-01-10 12:00+07','CONFIRMED');SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001','TEST-A','2030-01-10 10:00+07');SELECT pg_temp.expect_error($bad$UPDATE reservations SET vehicle_id='VEH-002' WHERE booking_id='TEST-A'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 27 referenced booking edit rejected'; END $$;

-- 28 user subtype matches role
BEGIN;
SELECT pg_temp.expect_error($bad$UPDATE users SET user_role='SYSTEM_ADMIN' WHERE user_id='USR-001'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 28 user subtype matches role'; END $$;

-- 29 invoice account mismatch
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07');SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07'); SELECT checkout('TEST-P','TEST-I','2026-11-12 09:30+07',0);SELECT pg_temp.expect_error($bad$UPDATE billing_invoices SET user_id='USR-002' WHERE invoice_id='TEST-I'$bad$,'23514');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 29 invoice account mismatch'; END $$;

-- 30 same vehicle two slots
BEGIN;
SELECT arrive('TEST-P','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07');SELECT pg_temp.expect_error($bad$SELECT arrive('TEST-Q','USR-001','SLT-003','VEH-001',NULL,'2026-11-12 08:00+07');$bad$,'23P01');
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
DO $$ BEGIN RAISE NOTICE 'PASS 30 same vehicle two slots'; END $$;
