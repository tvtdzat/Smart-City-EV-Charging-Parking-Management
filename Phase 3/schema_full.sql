-- =============================================================================
-- SMART CITY EV CHARGING & PARKING MANAGEMENT DATABASE SYSTEM
-- Relational Database Management System Specification (PostgreSQL 17)
-- Canonical 16-Table Relational Schema in Pure Boyce-Codd Normal Form (BCNF)
-- Phase 1 - Phase 4 Integrated Milestone Project & Lab 01 / Lab 02 Production Specification
-- Fully Verified with 18 Foreign Keys, Exclusion Constraints (GiST), Deferrable Triggers & RBAC
-- Install once on a fresh PostgreSQL database using psql -1 with ON_ERROR_STOP.
-- =============================================================================

-- Enable PostgreSQL extensions for GiST exclusion constraints & UUIDs
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- -----------------------------------------------------------------------------
-- 1. USER ACCOUNT HIERARCHY (EER Specialization: Overlapping, Partial - R01, R02)
-- BR02: Overlapping roles allowed (a user can be both EV driver & Station operator).
-- All primary keys are immutable surrogate keys (ON UPDATE RESTRICT).
-- -----------------------------------------------------------------------------

CREATE TABLE users (
    user_id VARCHAR(20) PRIMARY KEY,                    -- PK: Unique surrogate ID (e.g., 'USR-00001')
    full_name VARCHAR(100) NOT NULL,                    -- Full legal name
    email VARCHAR(100) NOT NULL UNIQUE,                 -- AK: Unique email address
    phone_number VARCHAR(20) NOT NULL UNIQUE,           -- AK: Unique mobile number
    password_hash VARCHAR(255) NOT NULL,                -- Argon2id / bcrypt salted hash
    is_system_admin BOOLEAN NOT NULL DEFAULT FALSE,     -- Administrative privilege flag (BR01)
    account_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (account_status IN ('ACTIVE', 'SUSPENDED', 'PENDING_VERIFICATION')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL
);

CREATE TABLE ev_drivers (
    user_id VARCHAR(20) PRIMARY KEY,                    -- PK, FK -> users(user_id) (R01)
    driver_license_no VARCHAR(30) NOT NULL UNIQUE,      -- AK: Unique national driver license number
    rfid_card_uid VARCHAR(50) UNIQUE,                   -- AK (Partial on IS NOT NULL): Physical RFID card UID (BR05)
    wallet_balance NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (wallet_balance >= 0.00),
    membership_tier VARCHAR(20) NOT NULL DEFAULT 'STANDARD'
        CHECK (membership_tier IN ('STANDARD', 'SILVER', 'GOLD', 'PLATINUM')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE ON UPDATE RESTRICT
);

CREATE TABLE station_operators (
    user_id VARCHAR(20) PRIMARY KEY,                    -- PK, FK -> users(user_id) (R02)
    employee_id VARCHAR(30) NOT NULL UNIQUE,            -- AK: Unique operator employee code (BR07)
    certification_level VARCHAR(30) NOT NULL
        CHECK (certification_level IN ('LEVEL_1_BASIC', 'LEVEL_2_HVAC_DC', 'MASTER_TECHNICIAN')),
    assigned_zone VARCHAR(50) NOT NULL,                 -- Assigned operational district/zone
    emergency_contact VARCHAR(20) NOT NULL,             -- 24/7 emergency hotline number
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE ON UPDATE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 2. VEHICLE HIERARCHY (EER Specialization: Disjoint, Total - R03, R04, R05)
-- Total & Disjoint specialization enforced via Deferrable Constraint Triggers (ADR-003, BR08).
-- Subtype foreign keys use DEFERRABLE INITIALLY DEFERRED to support atomic creation.
-- -----------------------------------------------------------------------------

CREATE TABLE vehicles (
    vehicle_id VARCHAR(20) PRIMARY KEY,                 -- PK: Unique vehicle identifier (e.g., 'VEH-00001')
    owner_user_id VARCHAR(20) NOT NULL,                 -- FK -> users(user_id) (R03, BR09)
    license_plate VARCHAR(20) NOT NULL UNIQUE,          -- AK: Unique national license plate (BR08)
    brand VARCHAR(50) NOT NULL,                         -- Vehicle manufacturer
    model VARCHAR(50) NOT NULL,                         -- Vehicle model name
    vehicle_category VARCHAR(20) NOT NULL               -- Discriminator: ELECTRIC vs CONVENTIONAL (BR10)
        CHECK (vehicle_category IN ('ELECTRIC', 'CONVENTIONAL')),
    FOREIGN KEY (owner_user_id) REFERENCES users(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE TABLE electric_vehicles (
    vehicle_id VARCHAR(20) PRIMARY KEY,                 -- PK, FK -> vehicles(vehicle_id) (R04)
    battery_capacity_kwh NUMERIC(6, 2) NOT NULL CHECK (battery_capacity_kwh > 0),
    max_ac_charge_kw NUMERIC(5, 2) NOT NULL DEFAULT 11.0 CHECK (max_ac_charge_kw > 0),
    max_dc_charge_kw NUMERIC(6, 2) NOT NULL DEFAULT 50.0 CHECK (max_dc_charge_kw >= 0),
    connector_port_type VARCHAR(20) NOT NULL
        CHECK (connector_port_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE conventional_vehicles (
    vehicle_id VARCHAR(20) PRIMARY KEY,                 -- PK, FK -> vehicles(vehicle_id) (R05)
    fuel_type VARCHAR(20) NOT NULL CHECK (fuel_type IN ('GASOLINE', 'DIESEL', 'HYBRID')),
    engine_displacement_cc INTEGER NOT NULL CHECK (engine_displacement_cc > 0),
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
);

-- -----------------------------------------------------------------------------
-- 3. CHARGING STATION & DYNAMIC TARIFF PLANS (R06)
-- total_slots is omitted (computed dynamically via COUNT(parking_slots)).
-- R06 uses ON DELETE RESTRICT to preserve historical station & tariff records.
-- -----------------------------------------------------------------------------

CREATE TABLE charging_stations (
    station_id VARCHAR(20) PRIMARY KEY,                 -- PK: Unique station identifier (e.g., 'STA-00001')
    station_name VARCHAR(100) NOT NULL,                 -- Display name of charging facility
    street_address VARCHAR(255) NOT NULL,               -- Street address
    district VARCHAR(50) NOT NULL,                      -- Administrative district
    city VARCHAR(50) NOT NULL DEFAULT 'Ho Chi Minh City',
    latitude NUMERIC(10, 7) NOT NULL CHECK (latitude BETWEEN -90.0 AND 90.0),
    longitude NUMERIC(10, 7) NOT NULL CHECK (longitude BETWEEN -180.0 AND 180.0),
    operational_status VARCHAR(20) NOT NULL DEFAULT 'OFFLINE'
        CHECK (operational_status IN ('ONLINE', 'OFFLINE', 'MAINTENANCE', 'RESTRICTED')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL
    -- Note: (latitude, longitude) is NOT a candidate key (descriptive physical coordinates)
);

CREATE TABLE tariff_plans (
    tariff_id VARCHAR(20) PRIMARY KEY,                  -- PK: Unique tariff version ID (e.g., 'TAR-00001')
    station_id VARCHAR(20) NOT NULL,                    -- FK -> charging_stations(station_id) (R06)
    time_block_type VARCHAR(20) NOT NULL
        CHECK (time_block_type IN ('PEAK_HOURS', 'OFF_PEAK_HOURS', 'NORMAL_HOURS')),
    day_type VARCHAR(20) NOT NULL
        CHECK (day_type IN ('WEEKDAY', 'WEEKEND', 'PUBLIC_HOLIDAY')),
    start_hour TIME NOT NULL,                           -- Half-open interval start [start_hour, end_hour)
    end_hour TIME NOT NULL,                             -- Half-open interval end (BR23, BR39)
    rate_per_kwh NUMERIC(10, 2) NOT NULL CHECK (rate_per_kwh >= 0.00),
    pure_parking_rate_per_hour NUMERIC(10, 2) NOT NULL CHECK (pure_parking_rate_per_hour >= 0.00),
    idle_penalty_per_min NUMERIC(10, 2) NOT NULL DEFAULT 1000.00 CHECK (idle_penalty_per_min >= 0.00),
    grace_period_minutes INTEGER NOT NULL DEFAULT 15 CHECK (grace_period_minutes >= 0),
    effective_from DATE NOT NULL DEFAULT ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + 1),
    effective_to DATE NOT NULL DEFAULT '2099-12-31' CHECK (effective_to >= effective_from),
    occupancy_used BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (station_id) REFERENCES charging_stations(station_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_tariff_hours CHECK (end_hour > start_hour),
    -- BR39: Prevent overlapping tariff versions for the same (station_id, day_type) across effective dates and time blocks
    CONSTRAINT excl_tariff_plans_no_overlap
        EXCLUDE USING GIST (
            station_id WITH =,
            day_type WITH =,
            daterange(effective_from, effective_to, '[]') WITH &&,
            tsrange('2000-01-01'::timestamp + start_hour, '2000-01-01'::timestamp + end_hour, '[)') WITH &&
        )
);

-- -----------------------------------------------------------------------------
-- 4. PARKING SLOT HIERARCHY (EER Specialization: Disjoint, Total - R07, R08, R09)
-- Conditional Participation (BR13): OFFLINE station >= 0 slots, ONLINE >= 1 slot.
-- R07 uses ON DELETE RESTRICT to protect physical slot & session history.
-- -----------------------------------------------------------------------------

CREATE TABLE parking_slots (
    slot_id VARCHAR(20) PRIMARY KEY,                    -- PK: Unique slot identifier (e.g., 'SLT-00001')
    station_id VARCHAR(20) NOT NULL,                    -- FK -> charging_stations(station_id) (R07, BR13)
    slot_number VARCHAR(10) NOT NULL,                   -- Local bay number within station (BR14)
    floor_level VARCHAR(10) NOT NULL DEFAULT 'G',       -- Floor level ('G', 'B1', 'B2')
    slot_type VARCHAR(20) NOT NULL                      -- Discriminator: EV_CHARGING vs REGULAR_PARKING (BR16)
        CHECK (slot_type IN ('EV_CHARGING', 'REGULAR_PARKING')),
    ground_sensor_status VARCHAR(20) NOT NULL DEFAULT 'FREE'
        CHECK (ground_sensor_status IN ('FREE', 'OCCUPIED', 'SENSOR_FAULT')),
    base_hourly_rate NUMERIC(10, 2) NOT NULL DEFAULT 10000.00 CHECK (base_hourly_rate >= 0.00),
    FOREIGN KEY (station_id) REFERENCES charging_stations(station_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    UNIQUE (station_id, slot_number)
);

CREATE TABLE ev_charging_slots (
    slot_id VARCHAR(20) PRIMARY KEY,                    -- PK, FK -> parking_slots(slot_id) (R08)
    charger_serial_no VARCHAR(50) NOT NULL UNIQUE,      -- AK: Unique hardware charger serial number (BR17)
    connector_type VARCHAR(20) NOT NULL DEFAULT 'CCS2'
        CHECK (connector_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
    max_power_kw NUMERIC(6, 2) NOT NULL DEFAULT 60.00 CHECK (max_power_kw > 0.00),
    charger_tier VARCHAR(20) NOT NULL
        CHECK (charger_tier IN ('AC_LEVEL_1', 'AC_LEVEL_2', 'DC_FAST', 'DC_ULTRA_FAST')),
    plug_pilot_signal VARCHAR(20) NOT NULL DEFAULT 'UNPLUGGED'
        CHECK (plug_pilot_signal IN ('UNPLUGGED', 'PLUGGED_IDLE', 'PLUGGED_CHARGING', 'PLUGGED_FULL', 'PILOT_FAULT')),
    FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE regular_parking_slots (
    slot_id VARCHAR(20) PRIMARY KEY,                    -- PK, FK -> parking_slots(slot_id) (R09)
    is_covered BOOLEAN NOT NULL DEFAULT TRUE,
    size_classification VARCHAR(20) NOT NULL DEFAULT 'STANDARD'
        CHECK (size_classification IN ('COMPACT', 'STANDARD', 'LARGE_SUV', 'MOTORCYCLE')),
    has_disabled_access BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
);

-- -----------------------------------------------------------------------------
-- 5. ADVANCE RESERVATIONS (Clean BCNF - R10, R11)
-- user_id removed to eliminate transitive dependency booking_id -> vehicle_id -> owner_user_id.
-- GiST Exclusion Constraint prevents temporal overlapping active bookings (BR22).
-- -----------------------------------------------------------------------------

CREATE TABLE reservations (
    booking_id VARCHAR(20) PRIMARY KEY,                 -- PK: Unique reservation ID (e.g., 'RSV-00001')
    slot_id VARCHAR(20) NOT NULL,                       -- FK -> parking_slots(slot_id) (R10)
    vehicle_id VARCHAR(20) NOT NULL,                    -- FK -> vehicles(vehicle_id) (R11)
    scheduled_start TIMESTAMP WITH TIME ZONE NOT NULL,
    scheduled_end TIMESTAMP WITH TIME ZONE NOT NULL,
    actual_checkin TIMESTAMP WITH TIME ZONE,
    actual_checkout TIMESTAMP WITH TIME ZONE,
    booking_status VARCHAR(20) NOT NULL DEFAULT 'PENDING'
        CHECK (booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'COMPLETED', 'CANCELLED', 'NO_SHOW')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
    FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_reservation_time CHECK (scheduled_end > scheduled_start),
    CONSTRAINT uq_reservation_booking_slot_vehicle UNIQUE (booking_id, slot_id, vehicle_id),
    CONSTRAINT excl_reservations_no_overlap
        EXCLUDE USING GIST (
            slot_id WITH =,
            tstzrange(scheduled_start, scheduled_end, '[)') WITH &&
        ) WHERE (booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN'))
);

-- -----------------------------------------------------------------------------
-- 6. PARKING SESSIONS & CHARGING SESSIONS (Dual-Mode 1:0..1 Architecture - R12–R15)
-- -----------------------------------------------------------------------------

CREATE TABLE parking_sessions (
    parking_session_id VARCHAR(20) PRIMARY KEY,         -- PK: Unique parking session ID (e.g., 'PKS-00001')
    slot_id VARCHAR(20) NOT NULL,                       -- FK -> parking_slots(slot_id) (R12)
    vehicle_id VARCHAR(20) NOT NULL,                    -- FK -> vehicles(vehicle_id) (R13)
    booking_id VARCHAR(20) UNIQUE,                      -- R14 optional booking; slot and vehicle must also match
    entry_time TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    exit_time TIMESTAMP WITH TIME ZONE,
    session_type VARCHAR(20) NOT NULL DEFAULT 'PARKING_ONLY'
        CHECK (session_type IN ('PARKING_ONLY', 'PARKING_AND_CHARGING')),
    parking_fee NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (parking_fee >= 0.00),
    FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT fk_parking_session_reservation
        FOREIGN KEY (booking_id, slot_id, vehicle_id)
        REFERENCES reservations(booking_id, slot_id, vehicle_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_parking_times CHECK (exit_time IS NULL OR exit_time >= entry_time)
);

CREATE TABLE charging_sessions (
    charging_session_id VARCHAR(20) PRIMARY KEY,        -- PK: Unique charging session ID (e.g., 'CHG-00001')
    parking_session_id VARCHAR(20) NOT NULL UNIQUE,     -- FK, AK -> parking_sessions(parking_session_id) (R15)
    plug_connected_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    plug_disconnected_at TIMESTAMP WITH TIME ZONE,
    charging_started_at TIMESTAMP WITH TIME ZONE,
    charging_completed_at TIMESTAMP WITH TIME ZONE,
    meter_start_kwh NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (meter_start_kwh >= 0.00),
    meter_end_kwh NUMERIC(10, 2) CHECK (meter_end_kwh >= meter_start_kwh),
    start_soc_pct INTEGER NOT NULL CHECK (start_soc_pct BETWEEN 0 AND 100),
    end_soc_pct INTEGER CHECK (end_soc_pct BETWEEN start_soc_pct AND 100),
    idle_penalty_fee NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (idle_penalty_fee >= 0.00),
    charging_status VARCHAR(20) NOT NULL DEFAULT 'CHARGING'
        CHECK (charging_status IN ('CHARGING', 'COMPLETED_FULL', 'UNPLUGGED', 'OVERSTAY_IDLE')),
    FOREIGN KEY (parking_session_id) REFERENCES parking_sessions(parking_session_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    CONSTRAINT chk_charging_times CHECK (plug_disconnected_at IS NULL OR plug_disconnected_at >= plug_connected_at)
);

-- -----------------------------------------------------------------------------
-- 7. CHARGING BILLING DETAILS (Pure BCNF Time-of-Use Segments - R16, R17)
-- Retains tariff_id (immutable version) and energy_kwh. Segment amount is projected.
-- -----------------------------------------------------------------------------

CREATE TABLE charging_billing_details (
    detail_id VARCHAR(20) PRIMARY KEY,                  -- PK: Unique billing detail ID (e.g., 'CBD-00001')
    charging_session_id VARCHAR(20) NOT NULL,           -- FK -> charging_sessions(charging_session_id) (R16)
    tariff_id VARCHAR(20) NOT NULL,                     -- FK -> tariff_plans(tariff_id) (R17, BR25, BR40)
    period_start TIMESTAMP WITH TIME ZONE NOT NULL,
    period_end TIMESTAMP WITH TIME ZONE NOT NULL,
    energy_kwh NUMERIC(8, 2) NOT NULL CHECK (energy_kwh >= 0.00),
    FOREIGN KEY (charging_session_id) REFERENCES charging_sessions(charging_session_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    FOREIGN KEY (tariff_id) REFERENCES tariff_plans(tariff_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT chk_billing_period CHECK (period_end > period_start)
);

-- -----------------------------------------------------------------------------
-- 8. BILLING INVOICES (Strict Pure BCNF: Transaction & Payment Settlement - R18)
-- BR43: settled_total is an atomic snapshot validated upon issuance to match total payable.
-- Cannot issue an invoice for an active parking session (exit_time IS NULL).
-- Financial breakdown & VAT 10% are projected via v_billing_invoices_summary.
-- -----------------------------------------------------------------------------

CREATE TABLE billing_invoices (
    invoice_id VARCHAR(20) PRIMARY KEY,                 -- PK: Unique invoice ID (e.g., 'INV-00001')
    parking_session_id VARCHAR(20) NOT NULL UNIQUE,     -- FK, AK -> parking_sessions(parking_session_id) (R18)
    payment_status VARCHAR(20) NOT NULL DEFAULT 'UNPAID'
        CHECK (payment_status IN ('UNPAID', 'PAID', 'REFUNDED', 'FAILED')),
    payment_gateway VARCHAR(30) NOT NULL DEFAULT 'WALLET'
        CHECK (payment_gateway IN ('WALLET', 'RFID_PREPAID', 'VNPAY', 'MOMO', 'CREDIT_CARD')),
    issued_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
    paid_at TIMESTAMP WITH TIME ZONE,
    settled_total NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (settled_total >= 0.00),
    FOREIGN KEY (parking_session_id) REFERENCES parking_sessions(parking_session_id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

-- -----------------------------------------------------------------------------
-- 8.1 PROJECTION VIEWS & REGISTRATION VIEWS (BR40–BR44, ADR-003)
-- -----------------------------------------------------------------------------

CREATE VIEW v_charging_billing_details_amount AS
SELECT 
    cbd.detail_id,
    cbd.charging_session_id,
    cbd.tariff_id,
    cbd.period_start,
    cbd.period_end,
    cbd.energy_kwh,
    tp.rate_per_kwh,
    ROUND(cbd.energy_kwh * tp.rate_per_kwh, 2) AS amount
FROM charging_billing_details cbd
JOIN tariff_plans tp ON cbd.tariff_id = tp.tariff_id;

-- BR44: Anchored on parking_sessions (LEFT JOIN billing_invoices) so total_payable is available
-- BOTH prior to invoice issuance (for pre-issuance preview & trigger validation) AND after issuance (for audit reconciliation).
CREATE VIEW v_billing_invoices_summary AS
SELECT 
    inv.invoice_id,
    pks.parking_session_id,
    COALESCE(cbd.total_energy_charge, 0.00) AS energy_charge,
    pks.parking_fee AS parking_charge,
    COALESCE(cs.idle_penalty_fee, 0.00) AS idle_penalty_charge,
    ROUND((COALESCE(cbd.total_energy_charge, 0.00) + pks.parking_fee + COALESCE(cs.idle_penalty_fee, 0.00)) * 0.10, 2) AS vat_amount,
    ROUND((COALESCE(cbd.total_energy_charge, 0.00) + pks.parking_fee + COALESCE(cs.idle_penalty_fee, 0.00)) * 1.10, 2) AS total_payable,
    inv.settled_total,
    inv.payment_status,
    inv.payment_gateway,
    inv.issued_at,
    inv.paid_at
FROM parking_sessions pks
LEFT JOIN billing_invoices inv ON inv.parking_session_id = pks.parking_session_id
LEFT JOIN charging_sessions cs ON cs.parking_session_id = pks.parking_session_id
LEFT JOIN (
    SELECT cbd_inner.charging_session_id, SUM(ROUND(cbd_inner.energy_kwh * tp.rate_per_kwh, 2)) AS total_energy_charge
    FROM charging_billing_details cbd_inner
    JOIN tariff_plans tp ON cbd_inner.tariff_id = tp.tariff_id
    GROUP BY cbd_inner.charging_session_id
) cbd ON cbd.charging_session_id = cs.charging_session_id;

CREATE VIEW v_electric_vehicles_register AS
SELECT 
    v.vehicle_id, v.owner_user_id, v.license_plate, v.brand, v.model,
    ev.battery_capacity_kwh, ev.max_ac_charge_kw, ev.max_dc_charge_kw, ev.connector_port_type
FROM vehicles v
JOIN electric_vehicles ev ON v.vehicle_id = ev.vehicle_id
WHERE v.vehicle_category = 'ELECTRIC';

CREATE VIEW v_conventional_vehicles_register AS
SELECT 
    v.vehicle_id, v.owner_user_id, v.license_plate, v.brand, v.model,
    cv.fuel_type, cv.engine_displacement_cc
FROM vehicles v
JOIN conventional_vehicles cv ON v.vehicle_id = cv.vehicle_id
WHERE v.vehicle_category = 'CONVENTIONAL';

CREATE VIEW v_ev_charging_slots_register AS
SELECT 
    ps.slot_id, ps.station_id, ps.slot_number, ps.floor_level, ps.ground_sensor_status, ps.base_hourly_rate,
    evs.charger_serial_no, evs.connector_type, evs.max_power_kw, evs.charger_tier, evs.plug_pilot_signal
FROM parking_slots ps
JOIN ev_charging_slots evs ON ps.slot_id = evs.slot_id
WHERE ps.slot_type = 'EV_CHARGING';

CREATE VIEW v_regular_parking_slots_register AS
SELECT 
    ps.slot_id, ps.station_id, ps.slot_number, ps.floor_level, ps.ground_sensor_status, ps.base_hourly_rate,
    rps.is_covered, rps.size_classification, rps.has_disabled_access
FROM parking_slots ps
JOIN regular_parking_slots rps ON ps.slot_id = rps.slot_id
WHERE ps.slot_type = 'REGULAR_PARKING';

-- Comprehensive Specialization Audit View: checks Missing, Overlapping, and Discriminator Mismatch
CREATE VIEW v_orphan_specialization_audit AS
SELECT 'vehicles' AS supertype_table, vehicle_id AS entity_id, vehicle_category AS category_discriminator, 'ORPHAN_SUPERTYPE_NO_SUBTYPE' AS audit_status
FROM vehicles v
WHERE (v.vehicle_category = 'ELECTRIC' AND NOT EXISTS (SELECT 1 FROM electric_vehicles ev WHERE ev.vehicle_id = v.vehicle_id))
   OR (v.vehicle_category = 'CONVENTIONAL' AND NOT EXISTS (SELECT 1 FROM conventional_vehicles cv WHERE cv.vehicle_id = v.vehicle_id))
UNION ALL
SELECT 'parking_slots' AS supertype_table, slot_id AS entity_id, slot_type AS category_discriminator, 'ORPHAN_SUPERTYPE_NO_SUBTYPE' AS audit_status
FROM parking_slots ps
WHERE (ps.slot_type = 'EV_CHARGING' AND NOT EXISTS (SELECT 1 FROM ev_charging_slots evs WHERE evs.slot_id = ps.slot_id))
   OR (ps.slot_type = 'REGULAR_PARKING' AND NOT EXISTS (SELECT 1 FROM regular_parking_slots rps WHERE rps.slot_id = ps.slot_id))
UNION ALL
SELECT 'vehicles' AS supertype_table, v.vehicle_id AS entity_id, v.vehicle_category AS category_discriminator, 'OVERLAPPING_DISJOINT_VIOLATION' AS audit_status
FROM vehicles v
WHERE EXISTS (SELECT 1 FROM electric_vehicles ev WHERE ev.vehicle_id = v.vehicle_id)
  AND EXISTS (SELECT 1 FROM conventional_vehicles cv WHERE cv.vehicle_id = v.vehicle_id)
UNION ALL
SELECT 'parking_slots' AS supertype_table, ps.slot_id AS entity_id, ps.slot_type AS category_discriminator, 'OVERLAPPING_DISJOINT_VIOLATION' AS audit_status
FROM parking_slots ps
WHERE EXISTS (SELECT 1 FROM ev_charging_slots evs WHERE evs.slot_id = ps.slot_id)
  AND EXISTS (SELECT 1 FROM regular_parking_slots rps WHERE rps.slot_id = ps.slot_id)
UNION ALL
SELECT 'vehicles' AS supertype_table, v.vehicle_id AS entity_id, v.vehicle_category AS category_discriminator, 'DISCRIMINATOR_MISMATCH' AS audit_status
FROM vehicles v
WHERE (v.vehicle_category = 'ELECTRIC' AND EXISTS (SELECT 1 FROM conventional_vehicles cv WHERE cv.vehicle_id = v.vehicle_id))
   OR (v.vehicle_category = 'CONVENTIONAL' AND EXISTS (SELECT 1 FROM electric_vehicles ev WHERE ev.vehicle_id = v.vehicle_id))
UNION ALL
SELECT 'parking_slots' AS supertype_table, ps.slot_id AS entity_id, ps.slot_type AS category_discriminator, 'DISCRIMINATOR_MISMATCH' AS audit_status
FROM parking_slots ps
WHERE (ps.slot_type = 'EV_CHARGING' AND EXISTS (SELECT 1 FROM regular_parking_slots rps WHERE rps.slot_id = ps.slot_id))
   OR (ps.slot_type = 'REGULAR_PARKING' AND EXISTS (SELECT 1 FROM ev_charging_slots evs WHERE evs.slot_id = ps.slot_id));

-- -----------------------------------------------------------------------------
-- 9. PERFORMANCE INDEXES (Optimized B-Tree Indexes for Query Latency < 60ms)
-- -----------------------------------------------------------------------------

CREATE INDEX idx_stations_geo_status ON charging_stations (city, district, operational_status);
CREATE INDEX idx_slots_station_status ON parking_slots (station_id, slot_type, ground_sensor_status);
CREATE INDEX idx_tariffs_station_active ON tariff_plans (station_id, effective_from, effective_to);
CREATE INDEX idx_reservations_temporal ON reservations (slot_id, scheduled_start, scheduled_end);
CREATE INDEX idx_parking_sessions_slot_time ON parking_sessions (slot_id, entry_time, exit_time);
CREATE INDEX idx_charging_sessions_parking ON charging_sessions (parking_session_id);
CREATE INDEX idx_billing_details_session ON charging_billing_details (charging_session_id);
CREATE INDEX idx_invoices_parking_status ON billing_invoices (parking_session_id, payment_status);

-- -----------------------------------------------------------------------------
-- 10. ADVANCED STORED PROCEDURES & BUSINESS INTEGRITY TRIGGERS
-- -----------------------------------------------------------------------------

-- 10.1 Trigger: Prevent Conventional Vehicle from Reserving or Occupying EV Charging Slot (Anti-ICEing - BR49)
CREATE OR REPLACE FUNCTION fn_prevent_ice_ev_slot()
RETURNS TRIGGER AS $$
DECLARE
    v_cat VARCHAR(20);
    s_type VARCHAR(20);
BEGIN
    SELECT vehicle_category INTO v_cat FROM vehicles WHERE vehicle_id = NEW.vehicle_id;
    SELECT slot_type INTO s_type FROM parking_slots WHERE slot_id = NEW.slot_id;

    IF v_cat = 'CONVENTIONAL' AND s_type = 'EV_CHARGING' THEN
        RAISE EXCEPTION 'BR49 Violation (Anti-ICEing): Conventional vehicle (%) cannot occupy or reserve EV charging slot (%).', NEW.vehicle_id, NEW.slot_id;
    END IF;
    
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_prevent_ice_reservations
BEFORE INSERT OR UPDATE OF vehicle_id, slot_id
ON reservations
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_ice_ev_slot();

CREATE TRIGGER trg_prevent_ice_parking_sessions
BEFORE INSERT OR UPDATE OF vehicle_id, slot_id
ON parking_sessions
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_ice_ev_slot();

-- BR22 is enforced by excl_reservations_no_overlap, including concurrent writes.

-- 10.3a Trigger: Prevent Overlapping Tariff Versions on Same Station & Day Type (BR24, BR26, BR39)
CREATE OR REPLACE FUNCTION fn_check_tariff_overlap()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM tariff_plans tp
        WHERE tp.station_id = NEW.station_id
          AND tp.day_type = NEW.day_type
          AND tp.tariff_id <> COALESCE(NEW.tariff_id, '')
          AND NEW.effective_from <= tp.effective_to
          AND NEW.effective_to >= tp.effective_from
          AND NEW.start_hour < tp.end_hour
          AND NEW.end_hour > tp.start_hour
    ) THEN
        RAISE EXCEPTION 'BR39 Violation: Tariff plan (%) overlaps an existing tariff version for station (%), day_type (%) in effective date range [% .. %] and time window [% .. %).',
            NEW.tariff_id, NEW.station_id, NEW.day_type, NEW.effective_from, NEW.effective_to, NEW.start_hour, NEW.end_hour;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_check_tariff_overlap
BEFORE INSERT OR UPDATE
ON tariff_plans
FOR EACH ROW
EXECUTE FUNCTION fn_check_tariff_overlap();

-- 10.3b Trigger: Lock Used Dynamic Tariff Version (BR25, BR40)
CREATE OR REPLACE FUNCTION fn_lock_used_tariff_version()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.occupancy_used OR EXISTS (SELECT 1 FROM charging_billing_details WHERE tariff_id = OLD.tariff_id) THEN
            RAISE EXCEPTION 'BR25 Violation: Cannot delete tariff plan (%) used in historical billing.', OLD.tariff_id;
        END IF;
        RETURN OLD;
    ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.occupancy_used AND NOT NEW.occupancy_used THEN
            RAISE EXCEPTION 'BR25 Violation: Cannot clear occupancy use of tariff plan (%).', OLD.tariff_id;
        END IF;
        IF OLD.occupancy_used OR NEW.occupancy_used OR EXISTS (SELECT 1 FROM charging_billing_details WHERE tariff_id = OLD.tariff_id) THEN
            IF NEW.tariff_id <> OLD.tariff_id
               OR NEW.station_id <> OLD.station_id
               OR NEW.day_type <> OLD.day_type
               OR NEW.time_block_type <> OLD.time_block_type
               OR NEW.start_hour <> OLD.start_hour
               OR NEW.end_hour <> OLD.end_hour
               OR NEW.rate_per_kwh <> OLD.rate_per_kwh
               OR NEW.pure_parking_rate_per_hour <> OLD.pure_parking_rate_per_hour
               OR NEW.idle_penalty_per_min <> OLD.idle_penalty_per_min
               OR NEW.grace_period_minutes <> OLD.grace_period_minutes
               OR NEW.effective_from <> OLD.effective_from
               OR NEW.effective_to <> OLD.effective_to THEN
                RAISE EXCEPTION 'BR25/BR40 Violation: Financial parameters and effective dates of used tariff plan (%) are immutable.', OLD.tariff_id;
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_lock_used_tariff_version
BEFORE UPDATE OR DELETE
ON tariff_plans
FOR EACH ROW
EXECUTE FUNCTION fn_lock_used_tariff_version();

-- 10.4 Trigger: Enforce Conditional Participation for ONLINE Charging Stations (BR13)
CREATE OR REPLACE FUNCTION fn_enforce_online_station_participation()
RETURNS TRIGGER AS $$
DECLARE
    v_slot_count INTEGER;
    v_st_id VARCHAR(20);
BEGIN
    IF TG_TABLE_NAME = 'charging_stations' THEN
        IF NEW.operational_status = 'ONLINE' THEN
            SELECT COUNT(*) INTO v_slot_count FROM parking_slots WHERE station_id = NEW.station_id;
            IF v_slot_count < 1 THEN
                RAISE EXCEPTION 'BR13 Violation: Charging station (%) cannot transition to ONLINE with 0 parking slots (must have >= 1 slot).', NEW.station_id;
            END IF;
        END IF;
        RETURN NEW;
    ELSIF TG_TABLE_NAME = 'parking_slots' THEN
        v_st_id := OLD.station_id;
        IF (SELECT operational_status FROM charging_stations WHERE station_id = v_st_id) = 'ONLINE' THEN
            SELECT COUNT(*) INTO v_slot_count FROM parking_slots WHERE station_id = v_st_id AND slot_id <> OLD.slot_id;
            IF v_slot_count < 1 THEN
                RAISE EXCEPTION 'BR13 Violation: Cannot delete or reassign last parking slot (%) from an ONLINE station (%).', OLD.slot_id, v_st_id;
            END IF;
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_enforce_online_station_status
BEFORE INSERT OR UPDATE OF operational_status
ON charging_stations
FOR EACH ROW
EXECUTE FUNCTION fn_enforce_online_station_participation();

CREATE TRIGGER trg_enforce_online_station_slots
BEFORE DELETE OR UPDATE OF station_id
ON parking_slots
FOR EACH ROW
EXECUTE FUNCTION fn_enforce_online_station_participation();

-- 10.5 Trigger: Synchronize parking_sessions.session_type on charging_sessions creation/deletion (BR30, BR33)
CREATE OR REPLACE FUNCTION fn_sync_parking_session_type()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        UPDATE parking_sessions 
        SET session_type = 'PARKING_AND_CHARGING' 
        WHERE parking_session_id = NEW.parking_session_id;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        UPDATE parking_sessions 
        SET session_type = 'PARKING_ONLY' 
        WHERE parking_session_id = OLD.parking_session_id;
        RETURN OLD;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_sync_charging_session_type
AFTER INSERT OR DELETE
ON charging_sessions
FOR EACH ROW
EXECUTE FUNCTION fn_sync_parking_session_type();

-- Helper function: Classify date into PUBLIC_HOLIDAY, WEEKEND, or WEEKDAY in 'Asia/Ho_Chi_Minh' timezone (BR38, BR39, BR40)
CREATE OR REPLACE FUNCTION fn_vn_day_type(p_ts TIMESTAMP WITH TIME ZONE)
RETURNS VARCHAR(20) AS $$
DECLARE
    v_local_date DATE;
BEGIN
    v_local_date := (p_ts AT TIME ZONE 'Asia/Ho_Chi_Minh')::date;
    -- This fixed date is an academic test fixture, not a national holiday calendar.
    IF v_local_date = DATE '2026-01-01' THEN
        RETURN 'PUBLIC_HOLIDAY';
    ELSIF EXTRACT(ISODOW FROM v_local_date) IN (6, 7) THEN
        RETURN 'WEEKEND';
    ELSE
        RETURN 'WEEKDAY';
    END IF;
END;
$$ LANGUAGE plpgsql IMMUTABLE STRICT;

-- BR39: GiST makes the matching tariff unambiguous at each local instant.
CREATE OR REPLACE FUNCTION fn_tariff_at(p_station_id VARCHAR, p_at TIMESTAMPTZ)
RETURNS SETOF tariff_plans AS $$
    SELECT tariff.*
    FROM tariff_plans tariff
    CROSS JOIN LATERAL (SELECT p_at AT TIME ZONE 'Asia/Ho_Chi_Minh' AS local_at) clock
    WHERE tariff.station_id = p_station_id
      AND tariff.day_type = fn_vn_day_type(p_at)
      AND clock.local_at::date BETWEEN tariff.effective_from AND tariff.effective_to
      AND clock.local_at::time >= tariff.start_hour
      AND clock.local_at::time < tariff.end_hour;
$$ LANGUAGE sql STABLE STRICT;

-- Set the persistent use flag while holding a lock on the exact tariff version.
CREATE FUNCTION fn_record_occupancy_tariff(p_station_id VARCHAR, p_at TIMESTAMPTZ)
RETURNS tariff_plans AS $$
DECLARE
    applied tariff_plans%ROWTYPE;
BEGIN
    SELECT t.* INTO applied
    FROM tariff_plans t
    WHERE t.tariff_id = (SELECT a.tariff_id FROM fn_tariff_at(p_station_id, p_at) a)
    FOR NO KEY UPDATE;
    IF NOT FOUND OR NOT EXISTS (
        SELECT 1 FROM fn_tariff_at(p_station_id, p_at) a WHERE a.tariff_id = applied.tariff_id
    ) THEN
        RAISE EXCEPTION 'BR39/BR43 Violation: Missing occupancy tariff for station (%) at local time %.',
            p_station_id, p_at AT TIME ZONE 'Asia/Ho_Chi_Minh';
    END IF;
    IF NOT applied.occupancy_used THEN
        UPDATE tariff_plans SET occupancy_used = TRUE WHERE tariff_id = applied.tariff_id;
    END IF;
    RETURN applied;
END;
$$ LANGUAGE plpgsql;

-- BR37 / BR42: round the actual time charge of each tariff segment to cents.
-- A fixed rate is VND per minute for idle time. With NULL, use the segment's VND per hour.
CREATE OR REPLACE FUNCTION fn_tou_occupancy_fee(
    p_station_id VARCHAR, p_start TIMESTAMPTZ, p_end TIMESTAMPTZ, p_idle_rate NUMERIC
)
RETURNS NUMERIC AS $$
DECLARE
    v_start TIMESTAMPTZ := p_start;
    v_end TIMESTAMPTZ;
    v_tariff tariff_plans%ROWTYPE;
    v_fee NUMERIC := 0;
    v_seconds NUMERIC;
BEGIN
    WHILE v_start < p_end LOOP
        v_tariff := fn_record_occupancy_tariff(p_station_id, v_start);

        -- DATE + TIME '24:00' becomes next-day midnight without losing a second.
        v_end := LEAST(p_end, (((v_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + v_tariff.end_hour)
                              AT TIME ZONE 'Asia/Ho_Chi_Minh'));
        v_seconds := EXTRACT(EPOCH FROM (v_end - v_start));
        IF p_idle_rate IS NULL THEN
            v_fee := v_fee + ROUND(v_seconds * v_tariff.pure_parking_rate_per_hour / 3600, 2);
        ELSE
            v_fee := v_fee + ROUND(v_seconds * p_idle_rate / 60, 2);
        END IF;
        v_start := v_end;
    END LOOP;
    RETURN v_fee;
END;
$$ LANGUAGE plpgsql STABLE;

-- BR43: all settlement writes use the parking session row as their common lock.
-- Keep a row version so a concurrent writer at REPEATABLE READ also fails safely.
CREATE OR REPLACE FUNCTION fn_serialize_settlement(p_parking_session_id VARCHAR)
RETURNS VOID AS $$
    UPDATE parking_sessions SET parking_fee = parking_fee
    WHERE parking_session_id = p_parking_session_id;
$$ LANGUAGE sql;

-- 10.6 BLOCKER 1 & ISSUE 2 (BR39, BR40, BR43, BR44, CTR02, CTR03, CTR04): Validate Atomic Invoice Snapshot & Strict Tariff / Continuous Segments Coverage on INSERT
CREATE OR REPLACE FUNCTION fn_validate_invoice_settled_total_insert()
RETURNS TRIGGER AS $$
DECLARE
    v_computed_total NUMERIC(12, 2);
    v_exit_time TIMESTAMP WITH TIME ZONE;
    v_charging_ongoing BOOLEAN;
    v_cs RECORD;
    v_detail_kwh NUMERIC(12, 3);
    v_detail_cnt INT;
    v_min_start TIMESTAMP WITH TIME ZONE;
    v_max_end TIMESTAMP WITH TIME ZONE;
    v_overlap_exists BOOLEAN;
    v_gap_exists BOOLEAN;
    v_invalid_tariff_exists BOOLEAN;
    v_slot_station_id VARCHAR(20);
    v_slot_type VARCHAR(20);
    v_base_hourly_rate NUMERIC;
    v_entry_time TIMESTAMPTZ;
    v_parking_fee NUMERIC;
    v_expected_parking NUMERIC;
    v_expected_idle NUMERIC;
    v_completion_tariff tariff_plans%ROWTYPE;
BEGIN
    PERFORM fn_serialize_settlement(NEW.parking_session_id);

    -- 1. BR43: An active parking session (exit_time IS NULL) cannot be invoiced
    SELECT pks.entry_time, pks.exit_time, pks.parking_fee, slot.station_id, slot.slot_type, slot.base_hourly_rate
    INTO v_entry_time, v_exit_time, v_parking_fee, v_slot_station_id, v_slot_type, v_base_hourly_rate
    FROM parking_sessions pks
    JOIN parking_slots slot ON slot.slot_id = pks.slot_id
    WHERE pks.parking_session_id = NEW.parking_session_id;

    IF v_exit_time IS NULL THEN
        RAISE EXCEPTION 'BR43 Violation: Cannot issue invoice for an active parking session (%) - exit_time must not be NULL.', NEW.parking_session_id;
    END IF;

    -- 2. BR43: An ongoing charging session cannot be invoiced
    SELECT EXISTS (
        SELECT 1 FROM charging_sessions 
        WHERE parking_session_id = NEW.parking_session_id 
          AND (plug_disconnected_at IS NULL OR charging_status = 'CHARGING')
    ) INTO v_charging_ongoing;
    IF v_charging_ongoing THEN
        RAISE EXCEPTION 'BR43 Violation: Cannot issue invoice for an ongoing charging session (plug_disconnected_at is NULL or charging_status is CHARGING).';
    END IF;

    IF v_slot_type <> 'EV_CHARGING' THEN
        v_expected_parking := ROUND(EXTRACT(EPOCH FROM (v_exit_time - v_entry_time)) * v_base_hourly_rate / 3600, 2);
    END IF;

    -- 3. BR40/CTR04/BR43: Energy conservation & tariff segment coverage
    FOR v_cs IN 
        SELECT charging_session_id, plug_connected_at, plug_disconnected_at, charging_started_at, charging_completed_at,
               meter_start_kwh, meter_end_kwh, end_soc_pct, idle_penalty_fee
        FROM charging_sessions
        WHERE parking_session_id = NEW.parking_session_id
    LOOP
        -- Check kWh conservation
        SELECT COALESCE(SUM(energy_kwh), 0.0), COUNT(*), MIN(period_start), MAX(period_end)
        INTO v_detail_kwh, v_detail_cnt, v_min_start, v_max_end
        FROM charging_billing_details
        WHERE charging_session_id = v_cs.charging_session_id;

        IF (v_cs.meter_end_kwh - v_cs.meter_start_kwh) > 0.001 AND v_detail_cnt = 0 THEN
            RAISE EXCEPTION 'BR40/BR43 Violation: Charging session % consumed % kWh but has no charging_billing_details records.', v_cs.charging_session_id, (v_cs.meter_end_kwh - v_cs.meter_start_kwh);
        END IF;

        IF ABS((v_cs.meter_end_kwh - v_cs.meter_start_kwh) - v_detail_kwh) >= 0.005 THEN
            RAISE EXCEPTION 'BR40/CTR04 Violation: Charging session % meter delta (%) does not match billing details sum (%).', v_cs.charging_session_id, (v_cs.meter_end_kwh - v_cs.meter_start_kwh), v_detail_kwh;
        END IF;

        -- Check time coverage and continuity if charging interval is defined
        IF v_cs.charging_started_at IS NOT NULL AND v_cs.charging_completed_at IS NOT NULL AND v_cs.charging_completed_at > v_cs.charging_started_at THEN
            IF v_min_start IS NULL OR v_min_start <> v_cs.charging_started_at OR v_max_end <> v_cs.charging_completed_at THEN
                RAISE EXCEPTION 'BR40/CTR02/BR43 Violation: Charging details interval [%, %] does not match charging session boundaries [%, %].', v_min_start, v_max_end, v_cs.charging_started_at, v_cs.charging_completed_at;
            END IF;

            -- Check for overlapping segments (Counterexample 1A: prevents overlap canceling gap)
            SELECT EXISTS (
                SELECT 1 
                FROM charging_billing_details c1
                JOIN charging_billing_details c2 
                  ON c1.charging_session_id = c2.charging_session_id
                 AND c1.detail_id <> c2.detail_id
                WHERE c1.charging_session_id = v_cs.charging_session_id
                  AND c1.period_start < c2.period_end
                  AND c2.period_start < c1.period_end
            ) INTO v_overlap_exists;
            IF v_overlap_exists THEN
                RAISE EXCEPTION 'BR40/CTR02/BR43 Violation: charging_billing_details contains overlapping time segments.';
            END IF;

            -- Check for gaps / strict pairwise continuity (Counterexample 1B: end of previous must equal start of next)
            SELECT EXISTS (
                SELECT 1 
                FROM charging_billing_details c1
                WHERE c1.charging_session_id = v_cs.charging_session_id
                  AND c1.period_end <> v_cs.charging_completed_at
                  AND NOT EXISTS (
                      SELECT 1 
                      FROM charging_billing_details c2
                      WHERE c2.charging_session_id = v_cs.charging_session_id
                        AND c2.period_start = c1.period_end
                  )
            ) INTO v_gap_exists;
            IF v_gap_exists THEN
                RAISE EXCEPTION 'BR40/CTR02/BR43 Violation: charging_billing_details contains time gaps; consecutive segments must be strictly contiguous.';
            END IF;
        END IF;

        -- Tariff validity check for each segment in explicit 'Asia/Ho_Chi_Minh' timezone
        -- Validates Station, Calendar Day Continuity, Effective Date Range, Day Type (WEEKDAY / WEEKEND / PUBLIC_HOLIDAY), and Local Time Block [start_hour, end_hour)
        SELECT EXISTS (
            SELECT 1
            FROM charging_billing_details cbd
            JOIN tariff_plans tp ON tp.tariff_id = cbd.tariff_id
            WHERE cbd.charging_session_id = v_cs.charging_session_id
              AND (
                  tp.station_id <> v_slot_station_id
                  OR (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date <> (
                      CASE
                          WHEN (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::time = '00:00:00'::time
                           AND (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::date = (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + 1
                          THEN (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
                          ELSE (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
                      END
                  )
                  OR (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date < tp.effective_from
                  OR (
                      CASE
                          WHEN (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::time = '00:00:00'::time
                           AND (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::date = (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + 1
                          THEN (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
                          ELSE (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
                      END
                  ) > tp.effective_to
                  OR tp.day_type <> fn_vn_day_type(cbd.period_start)
                  OR (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::time < tp.start_hour
                  OR (
                      CASE
                          WHEN (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::time = '00:00:00'::time
                           AND (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::date = (cbd.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + 1
                          THEN '24:00:00'::time
                          ELSE (cbd.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh')::time
                      END
                  ) > tp.end_hour
              )
        ) INTO v_invalid_tariff_exists;
        IF v_invalid_tariff_exists THEN
            RAISE EXCEPTION 'BR39/BR40/BR43 Violation: charging_billing_details segment references invalid tariff (mismatched station, date, day type, or time block in Asia/Ho_Chi_Minh).';
        END IF;

        IF v_slot_type <> 'EV_CHARGING' OR v_cs.plug_connected_at < v_entry_time
           OR v_cs.plug_disconnected_at > v_exit_time
           OR (v_cs.charging_started_at IS NULL) <> (v_cs.charging_completed_at IS NULL)
           OR (v_cs.charging_started_at IS NOT NULL AND (
               v_cs.charging_started_at < v_cs.plug_connected_at
               OR v_cs.charging_completed_at < v_cs.charging_started_at
               OR (v_cs.charging_completed_at = v_cs.charging_started_at AND
                   (v_detail_cnt > 0 OR v_cs.meter_end_kwh > v_cs.meter_start_kwh))
               OR v_cs.charging_completed_at > v_cs.plug_disconnected_at
               OR v_cs.meter_end_kwh IS NULL OR v_cs.end_soc_pct IS NULL
           )) OR (v_cs.charging_started_at IS NULL AND (v_detail_cnt > 0
              OR v_cs.end_soc_pct = 100 OR v_cs.meter_end_kwh > v_cs.meter_start_kwh)) THEN
            RAISE EXCEPTION 'BR31/BR35/BR43 Violation: Charging telemetry must describe an ordered, closed session inside the EV parking interval.';
        END IF;

        v_expected_idle := 0;
        IF v_cs.charging_started_at IS NOT NULL THEN
            v_expected_parking := fn_tou_occupancy_fee(v_slot_station_id, v_entry_time, v_cs.charging_started_at, NULL)
                + fn_tou_occupancy_fee(v_slot_station_id, v_cs.plug_disconnected_at, v_exit_time, NULL);

            IF v_cs.end_soc_pct = 100 OR v_cs.plug_disconnected_at > v_cs.charging_completed_at THEN
                v_completion_tariff := fn_record_occupancy_tariff(v_slot_station_id, v_cs.charging_completed_at);
                v_expected_idle := fn_tou_occupancy_fee(v_slot_station_id,
                    v_cs.charging_completed_at + make_interval(mins =>
                        CASE WHEN v_cs.end_soc_pct = 100 THEN v_completion_tariff.grace_period_minutes ELSE 10 END),
                    v_cs.plug_disconnected_at, v_completion_tariff.idle_penalty_per_min);
            END IF;
        END IF;

        IF v_cs.idle_penalty_fee <> v_expected_idle THEN
            RAISE EXCEPTION 'BR36/BR37 Violation: idle_penalty_fee (%) must equal the tariff-based idle charge (%) for charging session (%).',
                v_cs.idle_penalty_fee, v_expected_idle, v_cs.charging_session_id;
        END IF;
    END LOOP;

    IF v_expected_parking IS NULL THEN
        v_expected_parking := fn_tou_occupancy_fee(v_slot_station_id, v_entry_time, v_exit_time, NULL);
    END IF;
    IF v_parking_fee <> v_expected_parking THEN
        RAISE EXCEPTION 'BR42 Violation: parking_fee (%) must equal the applicable parking charge (%) for session (%).',
            v_parking_fee, v_expected_parking, NEW.parking_session_id;
    END IF;

    -- 4. BR43/BR44: settled_total must match computed total_payable from v_billing_invoices_summary upon issuance
    SELECT v.total_payable
    INTO v_computed_total
    FROM v_billing_invoices_summary v
    WHERE v.parking_session_id = NEW.parking_session_id;

    IF v_computed_total IS NULL OR ABS(NEW.settled_total - v_computed_total) >= 0.01 THEN
        RAISE EXCEPTION 'BR43/BR44 Violation: settled_total (%) must exactly match computed total_payable (%) from v_billing_invoices_summary upon issuance.', NEW.settled_total, v_computed_total;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_validate_invoice_settled_total_ins
BEFORE INSERT ON billing_invoices
FOR EACH ROW
EXECUTE FUNCTION fn_validate_invoice_settled_total_insert();

-- 10.7 Trigger: Immutable Atomic Invoice Snapshot settled_total on UPDATE & block DELETE (BR43, BR44)
CREATE OR REPLACE FUNCTION fn_lock_issued_invoice_snapshot()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'BR43/BR44 Violation: Issued billing invoice (%) is an immutable financial record and cannot be deleted.', OLD.invoice_id;
    END IF;
    IF NEW.settled_total <> OLD.settled_total
       OR NEW.parking_session_id <> OLD.parking_session_id
       OR NEW.issued_at <> OLD.issued_at THEN
        RAISE EXCEPTION 'BR43/BR44 Violation: Atomic snapshot settled_total (%), parking_session_id, and issued_at of invoice (%) are immutable after issuance.', OLD.settled_total, OLD.invoice_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_lock_issued_invoice_snapshot
BEFORE UPDATE OR DELETE
ON billing_invoices
FOR EACH ROW
EXECUTE FUNCTION fn_lock_issued_invoice_snapshot();

-- 10.8 BLOCKER 2 (BR43): Lock Financial Sources & Relationships Once Invoiced
CREATE OR REPLACE FUNCTION fn_lock_charging_session_sources()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM fn_serialize_settlement(NEW.parking_session_id);
        IF EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = NEW.parking_session_id) THEN
            RAISE EXCEPTION 'BR43 Violation: Cannot attach charging_session to an already invoiced parking session (%).', NEW.parking_session_id;
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        IF NEW.parking_session_id <> OLD.parking_session_id THEN
            RAISE EXCEPTION 'BR43 Violation: charging_sessions.parking_session_id is immutable once established.';
        END IF;
        PERFORM fn_serialize_settlement(OLD.parking_session_id);
        IF EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id) THEN
            IF NEW.idle_penalty_fee <> OLD.idle_penalty_fee 
               OR NEW.meter_start_kwh <> OLD.meter_start_kwh 
               OR NEW.meter_end_kwh IS DISTINCT FROM OLD.meter_end_kwh
               OR NEW.plug_connected_at <> OLD.plug_connected_at
               OR NEW.plug_disconnected_at IS DISTINCT FROM OLD.plug_disconnected_at
               OR NEW.charging_started_at IS DISTINCT FROM OLD.charging_started_at
               OR NEW.charging_completed_at IS DISTINCT FROM OLD.charging_completed_at
               OR NEW.start_soc_pct <> OLD.start_soc_pct
               OR NEW.end_soc_pct IS DISTINCT FROM OLD.end_soc_pct
               OR NEW.charging_status <> OLD.charging_status THEN
                RAISE EXCEPTION 'BR43 Violation: Cannot modify financial, meter, or charging interval values of charging_session (%) after invoice issuance.', OLD.charging_session_id;
            END IF;
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM fn_serialize_settlement(OLD.parking_session_id);
        IF EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id) THEN
            RAISE EXCEPTION 'BR43 Violation: Cannot delete charging_session (%) linked to an issued invoice.', OLD.charging_session_id;
        END IF;
        RETURN OLD;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_lock_charging_session_sources
BEFORE INSERT OR UPDATE OR DELETE ON charging_sessions
FOR EACH ROW
EXECUTE FUNCTION fn_lock_charging_session_sources();

CREATE OR REPLACE FUNCTION fn_lock_invoiced_parking_session()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id) THEN
            RAISE EXCEPTION 'BR43 Violation: Cannot delete parking_session (%) after invoice issuance.', OLD.parking_session_id;
        END IF;
        RETURN OLD;
    ELSIF TG_OP = 'UPDATE' THEN
        IF EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id) THEN
            IF NEW.slot_id <> OLD.slot_id
               OR NEW.vehicle_id <> OLD.vehicle_id
               OR NEW.booking_id IS DISTINCT FROM OLD.booking_id
               OR NEW.entry_time <> OLD.entry_time
               OR NEW.exit_time IS DISTINCT FROM OLD.exit_time
               OR NEW.session_type <> OLD.session_type
               OR NEW.parking_fee <> OLD.parking_fee THEN
                RAISE EXCEPTION 'BR43 Violation: Cannot modify session details or parking_fee of parking_session (%) after invoice issuance.', OLD.parking_session_id;
            END IF;
        END IF;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_lock_invoiced_parking_session
BEFORE UPDATE OR DELETE ON parking_sessions
FOR EACH ROW
EXECUTE FUNCTION fn_lock_invoiced_parking_session();

CREATE OR REPLACE FUNCTION fn_lock_invoiced_billing_details()
RETURNS TRIGGER AS $$
DECLARE
    v_old_charging_id VARCHAR(20);
    v_new_charging_id VARCHAR(20);
    v_parking_id VARCHAR(20);
BEGIN
    IF TG_OP <> 'INSERT' THEN v_old_charging_id := OLD.charging_session_id; END IF;
    IF TG_OP <> 'DELETE' THEN v_new_charging_id := NEW.charging_session_id; END IF;

    -- Moving a segment between sessions holds both parking rows in a fixed order.
    FOR v_parking_id IN
        SELECT parking_session_id FROM charging_sessions
        WHERE charging_session_id IN (v_old_charging_id, v_new_charging_id)
        ORDER BY parking_session_id
    LOOP
        PERFORM fn_serialize_settlement(v_parking_id);
    END LOOP;

    -- Check source charging_session on UPDATE and DELETE (prevents detaching/re-linking segments from an already-invoiced session)
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        IF EXISTS (
            SELECT 1 FROM charging_sessions cs
            JOIN billing_invoices bi ON bi.parking_session_id = cs.parking_session_id
            WHERE cs.charging_session_id = OLD.charging_session_id
        ) THEN
            RAISE EXCEPTION 'BR43 Violation: Cannot update, re-link, or delete charging_billing_details for already-invoiced source charging_session (%).', OLD.charging_session_id;
        END IF;
    END IF;

    -- Check target charging_session on INSERT and UPDATE (prevents attaching segments to an already-invoiced session)
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        IF EXISTS (
            SELECT 1 FROM charging_sessions cs
            JOIN billing_invoices bi ON bi.parking_session_id = cs.parking_session_id
            WHERE cs.charging_session_id = NEW.charging_session_id
        ) THEN
            RAISE EXCEPTION 'BR43 Violation: Cannot insert or update charging_billing_details for already-invoiced target charging_session (%).', NEW.charging_session_id;
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_lock_invoiced_billing_details
BEFORE INSERT OR UPDATE OR DELETE
ON charging_billing_details
FOR EACH ROW
EXECUTE FUNCTION fn_lock_invoiced_billing_details();

-- 10.9 Trigger: Protect Historical Reservation Link in parking_sessions (R14, BR48)
CREATE OR REPLACE FUNCTION fn_prevent_linked_reservation_delete()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM parking_sessions WHERE booking_id = OLD.booking_id) THEN
        RAISE EXCEPTION 'R14/BR48 Violation: Cannot delete reservation (%) because it is referenced by a historical parking session.', OLD.booking_id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_prevent_linked_reservation_delete
BEFORE DELETE
ON reservations
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_linked_reservation_delete();

CREATE FUNCTION fn_prevent_discriminator_change()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'ADR-003 Violation: The specialization discriminator on % is immutable.', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_immutable_vehicle_category
BEFORE UPDATE OF vehicle_category ON vehicles
FOR EACH ROW WHEN (OLD.vehicle_category IS DISTINCT FROM NEW.vehicle_category)
EXECUTE FUNCTION fn_prevent_discriminator_change();

CREATE TRIGGER trg_immutable_slot_type
BEFORE UPDATE OF slot_type ON parking_slots
FOR EACH ROW WHEN (OLD.slot_type IS DISTINCT FROM NEW.slot_type)
EXECUTE FUNCTION fn_prevent_discriminator_change();

-- CTR05: Gate WALLET selections. Atomic debit and sufficient funds belong to payment execution.
CREATE FUNCTION fn_check_wallet_eligibility()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.payment_gateway = 'WALLET' AND NOT EXISTS (
        SELECT 1 FROM parking_sessions p
        JOIN vehicles v ON v.vehicle_id = p.vehicle_id
        JOIN ev_drivers d ON d.user_id = v.owner_user_id
        WHERE p.parking_session_id = NEW.parking_session_id
    ) THEN
        RAISE EXCEPTION 'CTR05 Violation: WALLET requires a driver wallet for the vehicle owner.';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_wallet_eligibility
BEFORE INSERT OR UPDATE OF payment_gateway, payment_status ON billing_invoices
FOR EACH ROW EXECUTE FUNCTION fn_check_wallet_eligibility();

-- 10.10 HIGH 3 & ISSUE 1 (DISJOINT & TOTAL SPECIALIZATION - ADR-003): Commit-Time Deferrable Constraint Triggers across Parent & Children
CREATE OR REPLACE FUNCTION fn_check_vehicle_total_specialization()
RETURNS TRIGGER AS $$
DECLARE
    v_id VARCHAR(20);
    v_cat VARCHAR(20);
    v_ev_count INTEGER;
    v_cv_count INTEGER;
BEGIN
    v_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.vehicle_id ELSE NEW.vehicle_id END;
    
    -- If parent vehicle does not exist (e.g. parent deleted in this transaction), check succeeds
    SELECT vehicle_category INTO v_cat FROM vehicles WHERE vehicle_id = v_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT COUNT(*) INTO v_ev_count FROM electric_vehicles WHERE vehicle_id = v_id;
    SELECT COUNT(*) INTO v_cv_count FROM conventional_vehicles WHERE vehicle_id = v_id;

    -- Enforce Disjointness (d)
    IF v_ev_count > 0 AND v_cv_count > 0 THEN
        RAISE EXCEPTION 'Disjoint Specialization Violation (BR08): Vehicle (%) cannot have both electric and conventional records simultaneously.', v_id;
    END IF;

    -- Enforce Total Specialization (total)
    IF v_cat = 'ELECTRIC' THEN
        IF v_ev_count <> 1 OR v_cv_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR08): Vehicle (%) is categorized as ELECTRIC but must have exactly 1 electric_vehicles record and 0 conventional records (found ev=%, cv=%).', v_id, v_ev_count, v_cv_count;
        END IF;
    ELSIF v_cat = 'CONVENTIONAL' THEN
        IF v_cv_count <> 1 OR v_ev_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR08): Vehicle (%) is categorized as CONVENTIONAL but must have exactly 1 conventional_vehicles record and 0 electric records (found ev=%, cv=%).', v_id, v_ev_count, v_cv_count;
        END IF;
    END IF;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_defer_check_vehicle_specialization
AFTER INSERT OR UPDATE OF vehicle_category ON vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_ev_specialization
AFTER INSERT OR UPDATE OR DELETE ON electric_vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_cv_specialization
AFTER INSERT OR UPDATE OR DELETE ON conventional_vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();

CREATE OR REPLACE FUNCTION fn_check_parking_slot_total_specialization()
RETURNS TRIGGER AS $$
DECLARE
    v_id VARCHAR(20);
    v_type VARCHAR(20);
    v_evs_count INTEGER;
    v_rps_count INTEGER;
BEGIN
    v_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.slot_id ELSE NEW.slot_id END;
    
    SELECT slot_type INTO v_type FROM parking_slots WHERE slot_id = v_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT COUNT(*) INTO v_evs_count FROM ev_charging_slots WHERE slot_id = v_id;
    SELECT COUNT(*) INTO v_rps_count FROM regular_parking_slots WHERE slot_id = v_id;

    -- Enforce Disjointness (d)
    IF v_evs_count > 0 AND v_rps_count > 0 THEN
        RAISE EXCEPTION 'Disjoint Specialization Violation (BR15): Parking slot (%) cannot have both ev_charging_slots and regular_parking_slots records simultaneously.', v_id;
    END IF;

    -- Enforce Total Specialization (total)
    IF v_type = 'EV_CHARGING' THEN
        IF v_evs_count <> 1 OR v_rps_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR15): Parking slot (%) is EV_CHARGING but must have exactly 1 ev_charging_slots record and 0 regular slot records (found ev=%, reg=%).', v_id, v_evs_count, v_rps_count;
        END IF;
    ELSIF v_type = 'REGULAR_PARKING' THEN
        IF v_rps_count <> 1 OR v_evs_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR15): Parking slot (%) is REGULAR_PARKING but must have exactly 1 regular_parking_slots record and 0 EV slot records (found ev=%, reg=%).', v_id, v_evs_count, v_rps_count;
        END IF;
    END IF;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER trg_defer_check_slot_specialization
AFTER INSERT OR UPDATE OF slot_type ON parking_slots
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_parking_slot_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_ev_slot_specialization
AFTER INSERT OR UPDATE OR DELETE ON ev_charging_slots
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_parking_slot_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_reg_slot_specialization
AFTER INSERT OR UPDATE OR DELETE ON regular_parking_slots
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_parking_slot_total_specialization();

-- -----------------------------------------------------------------------------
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
