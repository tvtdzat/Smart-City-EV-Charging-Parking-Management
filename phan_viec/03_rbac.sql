-- 11. ROLE-BASED ACCESS CONTROL (RBAC) & SECURITY (Lab 2 Part A)
-- -----------------------------------------------------------------------------

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_system_admin') THEN
        CREATE ROLE role_system_admin;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_station_operator') THEN
        CREATE ROLE role_station_operator;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_ev_driver_app') THEN
        CREATE ROLE role_ev_driver_app;
    END IF;
END
$$;

-- System Admin: Full CRUD privileges across tables & views (still bound by triggers & FK RESTRICT)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO role_system_admin;

-- Station Operator: Read infrastructure/tariffs; update slot sensor status & session telemetry
GRANT SELECT ON charging_stations, tariff_plans, parking_slots, ev_charging_slots, regular_parking_slots, reservations TO role_station_operator;
GRANT SELECT, INSERT, UPDATE ON parking_sessions, charging_sessions TO role_station_operator;
GRANT UPDATE (ground_sensor_status) ON parking_slots TO role_station_operator;
GRANT UPDATE (plug_pilot_signal, max_power_kw) ON ev_charging_slots TO role_station_operator;
REVOKE DELETE ON parking_sessions, charging_sessions, billing_invoices FROM role_station_operator;

-- EV Driver Application: Browse stations/slots/tariffs, manage own reservations, view invoices
GRANT SELECT ON charging_stations, tariff_plans, parking_slots, ev_charging_slots, regular_parking_slots TO role_ev_driver_app;
GRANT SELECT, INSERT, UPDATE (booking_status, actual_checkin, actual_checkout) ON reservations TO role_ev_driver_app;
GRANT SELECT ON v_charging_billing_details_amount, v_billing_invoices_summary, v_electric_vehicles_register, v_conventional_vehicles_register, v_ev_charging_slots_register, v_regular_parking_slots_register TO role_ev_driver_app;
REVOKE INSERT, UPDATE, DELETE ON tariff_plans, charging_billing_details, billing_invoices FROM role_ev_driver_app;
