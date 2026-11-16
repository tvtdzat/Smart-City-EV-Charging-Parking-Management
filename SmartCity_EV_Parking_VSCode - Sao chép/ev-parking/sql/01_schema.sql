-- PostgreSQL 16+; fresh database only; no DROP statements.
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE SCHEMA ev;
SET search_path = ev, public;
CREATE TABLE users (
 user_id varchar(20) PRIMARY KEY, email varchar(100) NOT NULL UNIQUE,
 phone_number varchar(20) NOT NULL UNIQUE, full_name varchar(100) NOT NULL,
 password_hash varchar(255) NOT NULL,
 user_role varchar(20) NOT NULL CHECK(user_role IN ('EV_DRIVER','STATION_OPERATOR','SYSTEM_ADMIN')),
 account_status varchar(20) NOT NULL DEFAULT 'ACTIVE' CHECK(account_status IN ('ACTIVE','SUSPENDED','PENDING_VERIFICATION')),
 created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE ev_drivers (
 user_id varchar(20) PRIMARY KEY REFERENCES users ON DELETE CASCADE,
 driver_license_no varchar(30) NOT NULL UNIQUE, rfid_card_uid varchar(50) UNIQUE,
 wallet_balance numeric(12,2) NOT NULL DEFAULT 0 CHECK(wallet_balance>=0),
 membership_tier varchar(20) NOT NULL DEFAULT 'STANDARD' CHECK(membership_tier IN ('STANDARD','SILVER','GOLD','PLATINUM'))
);
CREATE TABLE station_operators (
 user_id varchar(20) PRIMARY KEY REFERENCES users ON DELETE CASCADE,
 employee_id varchar(30) NOT NULL UNIQUE,
 certification_level varchar(30) NOT NULL CHECK(certification_level IN ('LEVEL_1_BASIC','LEVEL_2_HVAC_DC','MASTER_TECHNICIAN')),
 assigned_zone varchar(50) NOT NULL, emergency_contact varchar(20) NOT NULL
);
CREATE TABLE vehicles (
 vehicle_id varchar(20) PRIMARY KEY, owner_user_id varchar(20) NOT NULL REFERENCES users ON DELETE RESTRICT,
 license_plate varchar(20) NOT NULL UNIQUE, brand varchar(50) NOT NULL, model varchar(50) NOT NULL,
 vehicle_category varchar(20) NOT NULL CHECK(vehicle_category IN ('ELECTRIC','CONVENTIONAL'))
);
CREATE TABLE electric_vehicles (
 vehicle_id varchar(20) PRIMARY KEY REFERENCES vehicles ON DELETE CASCADE,
 battery_capacity_kwh numeric(6,2) NOT NULL CHECK(battery_capacity_kwh>0),
 max_ac_charge_kw numeric(5,2) NOT NULL DEFAULT 11 CHECK(max_ac_charge_kw>0),
 max_dc_charge_kw numeric(6,2) NOT NULL DEFAULT 50 CHECK(max_dc_charge_kw>=0),
 connector_port_type varchar(20) NOT NULL CHECK(connector_port_type IN ('CCS2','TYPE_2','CHADEMO','GB_T'))
);
CREATE TABLE conventional_vehicles (
 vehicle_id varchar(20) PRIMARY KEY REFERENCES vehicles ON DELETE CASCADE,
 fuel_type varchar(20) NOT NULL CHECK(fuel_type IN ('GASOLINE','DIESEL','HYBRID')),
 engine_displacement_cc integer NOT NULL CHECK(engine_displacement_cc>0)
);
CREATE TABLE charging_stations (
 station_id varchar(20) PRIMARY KEY, station_name varchar(100) NOT NULL,
 street_address varchar(255) NOT NULL, district varchar(50) NOT NULL,
 city varchar(50) NOT NULL DEFAULT 'Ho Chi Minh City',
 latitude numeric(10,7) NOT NULL CHECK(latitude BETWEEN -90 AND 90),
 longitude numeric(10,7) NOT NULL CHECK(longitude BETWEEN -180 AND 180),
 total_slots integer NOT NULL CHECK(total_slots>0),
 operational_status varchar(20) NOT NULL DEFAULT 'ONLINE' CHECK(operational_status IN ('ONLINE','OFFLINE','MAINTENANCE','RESTRICTED'))
);
CREATE TABLE tariff_plans (
 tariff_id varchar(20) PRIMARY KEY, station_id varchar(20) NOT NULL REFERENCES charging_stations ON DELETE CASCADE,
 time_block_type varchar(20) NOT NULL CHECK(time_block_type IN ('PEAK_HOURS','OFF_PEAK_HOURS','NORMAL_HOURS')),
 day_type varchar(20) NOT NULL CHECK(day_type IN ('WEEKDAY','WEEKEND','PUBLIC_HOLIDAY')),
 start_hour time NOT NULL, end_hour time NOT NULL CHECK(end_hour>start_hour),
 rate_per_kwh numeric(10,2) NOT NULL CHECK(rate_per_kwh>=0),
 pure_parking_rate_per_hour numeric(10,2) NOT NULL CHECK(pure_parking_rate_per_hour>=0),
 idle_penalty_per_min numeric(10,2) NOT NULL DEFAULT 1000 CHECK(idle_penalty_per_min>=0),
 EXCLUDE USING gist (station_id WITH =, day_type WITH =,
 numrange(extract(epoch FROM start_hour),extract(epoch FROM end_hour),'[)') WITH &&)
);
CREATE TABLE parking_slots (
 slot_id varchar(20) PRIMARY KEY, station_id varchar(20) NOT NULL REFERENCES charging_stations ON DELETE CASCADE,
 slot_number varchar(10) NOT NULL, floor_level varchar(10) NOT NULL DEFAULT 'G',
 slot_type varchar(20) NOT NULL CHECK(slot_type IN ('EV_CHARGING','REGULAR_PARKING')),
 ground_sensor_status varchar(20) NOT NULL DEFAULT 'FREE' CHECK(ground_sensor_status IN ('FREE','OCCUPIED','SENSOR_FAULT')),
 base_hourly_rate numeric(10,2) NOT NULL DEFAULT 10000 CHECK(base_hourly_rate>=0),
 UNIQUE(station_id,slot_number)
);
CREATE TABLE charger_tiers (
 charger_tier varchar(20) PRIMARY KEY, max_power_kw numeric(6,2) NOT NULL CHECK(max_power_kw>0)
);
CREATE TABLE ev_charging_slots (
 slot_id varchar(20) PRIMARY KEY REFERENCES parking_slots ON DELETE CASCADE,
 charger_serial_no varchar(50) NOT NULL UNIQUE,
 connector_type varchar(20) NOT NULL CHECK(connector_type IN ('CCS2','TYPE_2','CHADEMO','GB_T')),
 charger_tier varchar(20) NOT NULL REFERENCES charger_tiers,
 plug_pilot_signal varchar(20) NOT NULL DEFAULT 'UNPLUGGED' CHECK(plug_pilot_signal IN ('UNPLUGGED','PLUGGED_IDLE','PLUGGED_CHARGING','PLUGGED_FULL','PILOT_FAULT'))
);
CREATE TABLE regular_parking_slots (
 slot_id varchar(20) PRIMARY KEY REFERENCES parking_slots ON DELETE CASCADE,
 is_covered boolean NOT NULL DEFAULT true,
 size_classification varchar(20) NOT NULL DEFAULT 'STANDARD' CHECK(size_classification IN ('COMPACT','STANDARD','LARGE_SUV','MOTORCYCLE')),
 has_disabled_access boolean NOT NULL DEFAULT false
);
CREATE TABLE reservations (
 booking_id varchar(20) PRIMARY KEY, user_id varchar(20) NOT NULL REFERENCES users ON DELETE RESTRICT,
 slot_id varchar(20) NOT NULL REFERENCES parking_slots ON DELETE RESTRICT,
 vehicle_id varchar(20) NOT NULL REFERENCES vehicles ON DELETE RESTRICT,
 scheduled_start timestamptz NOT NULL, scheduled_end timestamptz NOT NULL CHECK(scheduled_end>scheduled_start),
 actual_checkin timestamptz, actual_checkout timestamptz,
 booking_status varchar(20) NOT NULL DEFAULT 'PENDING' CHECK(booking_status IN ('PENDING','CONFIRMED','CHECKED_IN','COMPLETED','CANCELLED','NO_SHOW')),
 CHECK(actual_checkout>=actual_checkin),
 CONSTRAINT no_overlapping_bookings EXCLUDE USING gist
 (slot_id WITH =,tstzrange(scheduled_start,scheduled_end,'[)') WITH &&)
 WHERE (booking_status IN ('PENDING','CONFIRMED','CHECKED_IN'))
);
CREATE TABLE parking_sessions (
 parking_session_id varchar(20) PRIMARY KEY, slot_id varchar(20) NOT NULL REFERENCES parking_slots ON DELETE RESTRICT,
 vehicle_id varchar(20) NOT NULL REFERENCES vehicles ON DELETE RESTRICT,
 user_id varchar(20) NOT NULL REFERENCES users ON DELETE RESTRICT,
 booking_id varchar(20) UNIQUE REFERENCES reservations ON DELETE RESTRICT,
 entry_time timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP, exit_time timestamptz CHECK(exit_time>=entry_time),
 session_type varchar(20) NOT NULL DEFAULT 'PARKING_ONLY' CHECK(session_type IN ('PARKING_ONLY','PARKING_AND_CHARGING')),
 parking_fee numeric(12,2) NOT NULL DEFAULT 0 CHECK(parking_fee>=0),
 EXCLUDE USING gist(slot_id WITH =,tstzrange(entry_time,exit_time,'[)') WITH &&),
 EXCLUDE USING gist(vehicle_id WITH =,tstzrange(entry_time,exit_time,'[)') WITH &&)
);
CREATE TABLE charging_sessions (
 charging_session_id varchar(20) PRIMARY KEY,
 parking_session_id varchar(20) NOT NULL UNIQUE REFERENCES parking_sessions ON DELETE RESTRICT,
 slot_id varchar(20) NOT NULL REFERENCES ev_charging_slots ON DELETE RESTRICT,
 plug_connected_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP, plug_disconnected_at timestamptz,
 charging_started_at timestamptz, charging_completed_at timestamptz,
 meter_start_kwh numeric(10,2) NOT NULL CHECK(meter_start_kwh>=0),
 meter_end_kwh numeric(10,2) CHECK(meter_end_kwh>=meter_start_kwh),
 start_soc_pct integer NOT NULL CHECK(start_soc_pct BETWEEN 0 AND 100),
 end_soc_pct integer CHECK(end_soc_pct BETWEEN start_soc_pct AND 100),
 idle_penalty_fee numeric(12,2) NOT NULL DEFAULT 0 CHECK(idle_penalty_fee>=0),
 energy_fee numeric(12,2) NOT NULL DEFAULT 0 CHECK(energy_fee>=0),
 charging_status varchar(20) NOT NULL DEFAULT 'CHARGING' CHECK(charging_status IN ('CHARGING','COMPLETED_FULL','UNPLUGGED','OVERSTAY_IDLE')),
 CHECK(charging_started_at>=plug_connected_at),
 CHECK(charging_completed_at>=coalesce(charging_started_at,plug_connected_at)),
 CHECK(plug_disconnected_at>=coalesce(charging_completed_at,charging_started_at,plug_connected_at)),
 CHECK(plug_disconnected_at IS NULL OR (charging_completed_at IS NOT NULL AND meter_end_kwh IS NOT NULL AND end_soc_pct IS NOT NULL))
);
CREATE TABLE billing_invoices (
 invoice_id varchar(20) PRIMARY KEY,
 parking_session_id varchar(20) NOT NULL UNIQUE REFERENCES parking_sessions ON DELETE RESTRICT,
 user_id varchar(20) NOT NULL REFERENCES users ON DELETE RESTRICT,
 energy_charge numeric(12,2) NOT NULL DEFAULT 0 CHECK(energy_charge>=0),
 parking_charge numeric(12,2) NOT NULL DEFAULT 0 CHECK(parking_charge>=0),
 idle_penalty_charge numeric(12,2) NOT NULL DEFAULT 0 CHECK(idle_penalty_charge>=0),
 vat_amount numeric(12,2) NOT NULL DEFAULT 0 CHECK(vat_amount>=0),
 payment_status varchar(20) NOT NULL DEFAULT 'UNPAID' CHECK(payment_status IN ('UNPAID','PAID','REFUNDED','FAILED')),
 payment_gateway varchar(30) NOT NULL DEFAULT 'WALLET' CHECK(payment_gateway IN ('WALLET','RFID_PREPAID','VNPAY','MOMO','CREDIT_CARD')),
 issued_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP, paid_at timestamptz,
 CHECK((payment_status='PAID') = (paid_at IS NOT NULL))
);
CREATE INDEX reservations_user_idx ON reservations(user_id,scheduled_start);
CREATE INDEX parking_user_idx ON parking_sessions(user_id,entry_time DESC);
CREATE INDEX slots_station_idx ON parking_slots(station_id);
CREATE INDEX invoices_status_idx ON billing_invoices(payment_status,issued_at);
