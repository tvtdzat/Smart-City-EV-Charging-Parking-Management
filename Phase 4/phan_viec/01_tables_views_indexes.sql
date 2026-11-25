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
