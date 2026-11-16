-- Optional. Execute as postgres AFTER setup_db.py. Group roles have NOLOGIN.
-- This file grants database roles, not application user/password authentication.
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='ev_driver_reader') THEN CREATE ROLE ev_driver_reader NOLOGIN; END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='ev_station_operator') THEN CREATE ROLE ev_station_operator NOLOGIN; END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='ev_system_admin') THEN CREATE ROLE ev_system_admin NOLOGIN; END IF;
END $$;
REVOKE ALL ON SCHEMA ev FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA ev FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ev FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA ev REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
GRANT USAGE ON SCHEMA ev TO ev_driver_reader,ev_station_operator,ev_system_admin;
GRANT SELECT ON ev.v_slot_availability,ev.v_tariff_policy TO ev_driver_reader;
GRANT SELECT ON ev.v_slot_availability TO ev_station_operator;
GRANT SELECT(station_id,station_name,operational_status),UPDATE(operational_status) ON ev.charging_stations TO ev_station_operator;
GRANT ALL ON ALL TABLES IN SCHEMA ev TO ev_system_admin;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA ev TO ev_system_admin;
-- To test: BEGIN; SET LOCAL ROLE ev_driver_reader;
-- SELECT * FROM ev.v_slot_availability; -- allowed
-- SELECT * FROM ev.users; -- permission denied; ROLLBACK after the error.
-- For a real SQL login: CREATE ROLE my_reader LOGIN PASSWORD 'your-private-password';
-- GRANT ev_driver_reader TO my_reader;
-- No per-driver private history access is claimed here; that requires an
-- authenticated application/RLS mapping. CLI uses a trusted local admin account.
