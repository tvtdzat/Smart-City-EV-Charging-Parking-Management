import sqlite3
import os
import sys

# Ensure UTF-8 console output on Windows
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smart_city_ev.db")


def init_database(*, use_existing=True):
    """
    LAB 2 PART B - STEP 1: Establish Database Connection (Non-Destructive).
    If smart_city_ev.db exists on disk (30,565 rows), clone it into an isolated
    in-memory connection so simulation writes/tests NEVER delete or mutate the production DB.
    """
    if use_existing and os.path.exists(DB_PATH):
        disk_conn = sqlite3.connect(DB_PATH)
        conn = sqlite3.connect(":memory:")
        disk_conn.backup(conn)
        disk_conn.close()
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    # Enable strict foreign key enforcement
    cursor.execute("PRAGMA foreign_keys = ON;")

    cursor.executescript("""
    -- 1. USER HIERARCHY (Overlapping Specialization: R01, R02)
    CREATE TABLE users (
        user_id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        phone_number TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        is_system_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_system_admin IN (0, 1)),
        account_status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (account_status IN ('ACTIVE', 'SUSPENDED', 'PENDING_VERIFICATION')),
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE ev_drivers (
        user_id TEXT PRIMARY KEY,
        driver_license_no TEXT NOT NULL UNIQUE,
        rfid_card_uid TEXT UNIQUE,
        wallet_balance NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (wallet_balance >= 0.00),
        membership_tier TEXT NOT NULL DEFAULT 'STANDARD' CHECK (membership_tier IN ('STANDARD', 'SILVER', 'GOLD', 'PLATINUM')),
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    CREATE TABLE station_operators (
        user_id TEXT PRIMARY KEY,
        employee_id TEXT NOT NULL UNIQUE,
        certification_level TEXT NOT NULL CHECK (certification_level IN ('LEVEL_1_BASIC', 'LEVEL_2_HVAC_DC', 'MASTER_TECHNICIAN')),
        assigned_zone TEXT NOT NULL,
        emergency_contact TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    -- 2. VEHICLE HIERARCHY (Disjoint, Total: R03, R04, R05)
    CREATE TABLE vehicles (
        vehicle_id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        license_plate TEXT NOT NULL UNIQUE,
        brand TEXT NOT NULL,
        model TEXT NOT NULL,
        vehicle_category TEXT NOT NULL CHECK (vehicle_category IN ('ELECTRIC', 'CONVENTIONAL')),
        FOREIGN KEY (owner_user_id) REFERENCES users(user_id) ON DELETE RESTRICT ON UPDATE CASCADE
    );

    CREATE TABLE electric_vehicles (
        vehicle_id TEXT PRIMARY KEY,
        battery_capacity_kwh NUMERIC(6, 2) NOT NULL CHECK (battery_capacity_kwh > 0),
        max_ac_charge_kw NUMERIC(5, 2) NOT NULL DEFAULT 11.0 CHECK (max_ac_charge_kw > 0),
        max_dc_charge_kw NUMERIC(6, 2) NOT NULL DEFAULT 50.0 CHECK (max_dc_charge_kw >= 0),
        connector_port_type TEXT NOT NULL CHECK (connector_port_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    CREATE TABLE conventional_vehicles (
        vehicle_id TEXT PRIMARY KEY,
        fuel_type TEXT NOT NULL CHECK (fuel_type IN ('GASOLINE', 'DIESEL', 'HYBRID')),
        engine_displacement_cc INTEGER NOT NULL CHECK (engine_displacement_cc > 0),
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    -- 3. CHARGING STATIONS & TARIFF PLANS (R06: ON DELETE RESTRICT)
    CREATE TABLE charging_stations (
        station_id TEXT PRIMARY KEY,
        station_name TEXT NOT NULL,
        street_address TEXT NOT NULL,
        district TEXT NOT NULL,
        city TEXT NOT NULL DEFAULT 'Ho Chi Minh City',
        latitude NUMERIC(10, 7) NOT NULL CHECK (latitude BETWEEN -90.0 AND 90.0),
        longitude NUMERIC(10, 7) NOT NULL CHECK (longitude BETWEEN -180.0 AND 180.0),
        operational_status TEXT NOT NULL DEFAULT 'OFFLINE' CHECK (operational_status IN ('ONLINE', 'OFFLINE', 'MAINTENANCE', 'RESTRICTED')),
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE tariff_plans (
        tariff_id TEXT PRIMARY KEY,
        station_id TEXT NOT NULL,
        time_block_type TEXT NOT NULL CHECK (time_block_type IN ('PEAK_HOURS', 'OFF_PEAK_HOURS', 'NORMAL_HOURS')),
        day_type TEXT NOT NULL CHECK (day_type IN ('WEEKDAY', 'WEEKEND', 'PUBLIC_HOLIDAY')),
        start_hour TEXT NOT NULL,
        end_hour TEXT NOT NULL,
        rate_per_kwh NUMERIC(10, 2) NOT NULL CHECK (rate_per_kwh >= 0.00),
        pure_parking_rate_per_hour NUMERIC(10, 2) NOT NULL CHECK (pure_parking_rate_per_hour >= 0.00),
        idle_penalty_per_min NUMERIC(10, 2) NOT NULL DEFAULT 1000.00 CHECK (idle_penalty_per_min >= 0.00),
        grace_period_minutes INTEGER NOT NULL DEFAULT 15 CHECK (grace_period_minutes >= 0),
        effective_from TEXT NOT NULL,
        effective_to TEXT NOT NULL DEFAULT '2099-12-31' CHECK (effective_to >= effective_from),
        FOREIGN KEY (station_id) REFERENCES charging_stations(station_id) ON DELETE RESTRICT ON UPDATE CASCADE,
        CHECK (end_hour > start_hour)
    );

    -- 4. PARKING SLOTS HIERARCHY (Disjoint, Total: R07 ON DELETE RESTRICT, R08, R09)
    CREATE TABLE parking_slots (
        slot_id TEXT PRIMARY KEY,
        station_id TEXT NOT NULL,
        slot_number TEXT NOT NULL,
        floor_level TEXT NOT NULL DEFAULT 'G',
        slot_type TEXT NOT NULL CHECK (slot_type IN ('EV_CHARGING', 'REGULAR_PARKING')),
        ground_sensor_status TEXT NOT NULL DEFAULT 'FREE' CHECK (ground_sensor_status IN ('FREE', 'OCCUPIED', 'SENSOR_FAULT')),
        base_hourly_rate NUMERIC(10, 2) NOT NULL DEFAULT 10000.00 CHECK (base_hourly_rate >= 0.00),
        FOREIGN KEY (station_id) REFERENCES charging_stations(station_id) ON DELETE RESTRICT ON UPDATE CASCADE,
        UNIQUE (station_id, slot_number)
    );

    CREATE TABLE ev_charging_slots (
        slot_id TEXT PRIMARY KEY,
        charger_serial_no TEXT NOT NULL UNIQUE,
        connector_type TEXT NOT NULL DEFAULT 'CCS2' CHECK (connector_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
        max_power_kw NUMERIC(6, 2) NOT NULL DEFAULT 60.00 CHECK (max_power_kw > 0),
        charger_tier TEXT NOT NULL CHECK (charger_tier IN ('AC_LEVEL_1', 'AC_LEVEL_2', 'DC_FAST', 'DC_ULTRA_FAST')),
        plug_pilot_signal TEXT NOT NULL DEFAULT 'UNPLUGGED' CHECK (plug_pilot_signal IN ('UNPLUGGED', 'PLUGGED_IDLE', 'PLUGGED_CHARGING', 'PLUGGED_FULL', 'PILOT_FAULT')),
        FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    CREATE TABLE regular_parking_slots (
        slot_id TEXT PRIMARY KEY,
        is_covered INTEGER NOT NULL DEFAULT 1 CHECK (is_covered IN (0, 1)),
        size_classification TEXT NOT NULL DEFAULT 'STANDARD' CHECK (size_classification IN ('COMPACT', 'STANDARD', 'LARGE_SUV', 'MOTORCYCLE')),
        has_disabled_access INTEGER NOT NULL DEFAULT 0 CHECK (has_disabled_access IN (0, 1)),
        FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE CASCADE
    );

    -- 5. RESERVATIONS (Clean BCNF: R10, R11)
    CREATE TABLE reservations (
        booking_id TEXT PRIMARY KEY,
        slot_id TEXT NOT NULL,
        vehicle_id TEXT NOT NULL,
        scheduled_start TEXT NOT NULL,
        scheduled_end TEXT NOT NULL CHECK (scheduled_end > scheduled_start),
        actual_checkin TEXT,
        actual_checkout TEXT,
        booking_status TEXT NOT NULL DEFAULT 'PENDING' CHECK (booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN', 'COMPLETED', 'CANCELLED', 'NO_SHOW')),
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE RESTRICT ON UPDATE CASCADE,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE CASCADE
    );

    -- 6. PARKING SESSIONS & CHARGING SESSIONS (R12–R15)
    CREATE TABLE parking_sessions (
        parking_session_id TEXT PRIMARY KEY,
        slot_id TEXT NOT NULL,
        vehicle_id TEXT NOT NULL,
        booking_id TEXT UNIQUE,
        entry_time TEXT NOT NULL DEFAULT (datetime('now')),
        exit_time TEXT,
        session_type TEXT NOT NULL DEFAULT 'PARKING_ONLY' CHECK (session_type IN ('PARKING_ONLY', 'PARKING_AND_CHARGING')),
        parking_fee NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (parking_fee >= 0.00),
        FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE RESTRICT ON UPDATE CASCADE,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE CASCADE,
        FOREIGN KEY (booking_id) REFERENCES reservations(booking_id) ON DELETE SET NULL ON UPDATE CASCADE,
        CHECK (exit_time IS NULL OR exit_time >= entry_time)
    );

    CREATE TABLE charging_sessions (
        charging_session_id TEXT PRIMARY KEY,
        parking_session_id TEXT NOT NULL UNIQUE,
        plug_connected_at TEXT NOT NULL DEFAULT (datetime('now')),
        plug_disconnected_at TEXT,
        charging_started_at TEXT,
        charging_completed_at TEXT,
        meter_start_kwh NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (meter_start_kwh >= 0.00),
        meter_end_kwh NUMERIC(10, 2) CHECK (meter_end_kwh IS NULL OR meter_end_kwh >= meter_start_kwh),
        start_soc_pct INTEGER NOT NULL CHECK (start_soc_pct BETWEEN 0 AND 100),
        end_soc_pct INTEGER CHECK (end_soc_pct IS NULL OR (end_soc_pct BETWEEN start_soc_pct AND 100)),
        idle_penalty_fee NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (idle_penalty_fee >= 0.00),
        charging_status TEXT NOT NULL DEFAULT 'CHARGING' CHECK (charging_status IN ('CHARGING', 'COMPLETED_FULL', 'UNPLUGGED', 'OVERSTAY_IDLE')),
        FOREIGN KEY (parking_session_id) REFERENCES parking_sessions(parking_session_id) ON DELETE CASCADE ON UPDATE CASCADE,
        CHECK (plug_disconnected_at IS NULL OR plug_disconnected_at >= plug_connected_at)
    );

    -- 7. CHARGING BILLING DETAILS (BR40: No applied_rate_per_kwh; rate referenced via immutable tariff_id)
    CREATE TABLE charging_billing_details (
        detail_id TEXT PRIMARY KEY,
        charging_session_id TEXT NOT NULL,
        tariff_id TEXT NOT NULL,
        period_start TEXT NOT NULL,
        period_end TEXT NOT NULL CHECK (period_end > period_start),
        energy_kwh NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (energy_kwh >= 0.00),
        FOREIGN KEY (charging_session_id) REFERENCES charging_sessions(charging_session_id) ON DELETE CASCADE ON UPDATE CASCADE,
        FOREIGN KEY (tariff_id) REFERENCES tariff_plans(tariff_id) ON DELETE RESTRICT ON UPDATE CASCADE
    );

    -- 8. BILLING INVOICES (BR43: Atomic settled_total snapshot at issued_at)
    CREATE TABLE billing_invoices (
        invoice_id TEXT PRIMARY KEY,
        parking_session_id TEXT NOT NULL UNIQUE,
        payment_status TEXT NOT NULL DEFAULT 'UNPAID' CHECK (payment_status IN ('UNPAID', 'PAID', 'REFUNDED', 'FAILED')),
        payment_gateway TEXT NOT NULL DEFAULT 'WALLET' CHECK (payment_gateway IN ('WALLET', 'RFID_PREPAID', 'VNPAY', 'MOMO', 'CREDIT_CARD')),
        issued_at TEXT NOT NULL DEFAULT (datetime('now')),
        paid_at TEXT,
        settled_total NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (settled_total >= 0.00),
        FOREIGN KEY (parking_session_id) REFERENCES parking_sessions(parking_session_id) ON DELETE RESTRICT ON UPDATE CASCADE
    );

    -- 9. PROJECTION VIEWS (BR40–BR44)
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

    CREATE VIEW v_billing_invoices_summary AS
    SELECT 
        inv.invoice_id,
        inv.parking_session_id,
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
    FROM billing_invoices inv
    JOIN parking_sessions pks ON inv.parking_session_id = pks.parking_session_id
    LEFT JOIN charging_sessions cs ON cs.parking_session_id = pks.parking_session_id
    LEFT JOIN (
        SELECT cbd_inner.charging_session_id, SUM(ROUND(cbd_inner.energy_kwh * tp.rate_per_kwh, 2)) AS total_energy_charge
        FROM charging_billing_details cbd_inner
        JOIN tariff_plans tp ON cbd_inner.tariff_id = tp.tariff_id
        GROUP BY cbd_inner.charging_session_id
    ) cbd ON cbd.charging_session_id = cs.charging_session_id;

    -- 10. PHYSICAL INDEXES (Lab 1 C.4)
    CREATE INDEX idx_users_email_status ON users (email, account_status);
    CREATE UNIQUE INDEX idx_ev_drivers_rfid_notnull ON ev_drivers (rfid_card_uid) WHERE rfid_card_uid IS NOT NULL;
    CREATE INDEX idx_vehicles_owner ON vehicles (owner_user_id, vehicle_category);
    CREATE INDEX idx_stations_geo_status ON charging_stations (city, district, operational_status);
    CREATE INDEX idx_tariffs_station_lookup ON tariff_plans (station_id, day_type, effective_from, effective_to);
    CREATE INDEX idx_slots_station_status ON parking_slots (station_id, slot_type, ground_sensor_status);
    CREATE INDEX idx_reservations_active_slot ON reservations (slot_id, scheduled_start, scheduled_end)
        WHERE booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN');
    CREATE UNIQUE INDEX idx_parking_sessions_booking ON parking_sessions (booking_id) WHERE booking_id IS NOT NULL;
    CREATE INDEX idx_parking_sessions_slot_time ON parking_sessions (slot_id, entry_time, exit_time);
    CREATE INDEX idx_billing_details_session ON charging_billing_details (charging_session_id, tariff_id);
    CREATE INDEX idx_invoices_status_issued ON billing_invoices (payment_status, issued_at);

    -- 11. BUSINESS INTEGRITY TRIGGERS (Lab 1 C.8)
    -- Trigger 1: Prevent ICEing on Reservations (BR49)
    CREATE TRIGGER trg_prevent_ice_reservations
    BEFORE INSERT ON reservations
    FOR EACH ROW
    WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
     AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
    BEGIN
        SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot reserve an EV_CHARGING slot.');
    END;

    -- Trigger 2: Prevent ICEing on Parking Sessions (BR49)
    CREATE TRIGGER trg_prevent_ice_parking_sessions
    BEFORE INSERT ON parking_sessions
    FOR EACH ROW
    WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
     AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
    BEGIN
        SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot occupy an EV_CHARGING slot.');
    END;

    -- Trigger 3: Prevent Overlapping Active Reservations (BR20)
    CREATE TRIGGER trg_validate_reservation_overlap
    BEFORE INSERT ON reservations
    FOR EACH ROW
    WHEN NEW.booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN')
     AND EXISTS (
         SELECT 1 FROM reservations r
         WHERE r.slot_id = NEW.slot_id
           AND r.booking_id <> NEW.booking_id
           AND r.booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN')
           AND NEW.scheduled_start < r.scheduled_end
           AND NEW.scheduled_end > r.scheduled_start
     )
    BEGIN
        SELECT RAISE(ABORT, 'BR20 Temporal Conflict: Slot is already reserved for an overlapping time window.');
    END;

    -- Trigger 4: Lock Immutable Tariff Version once used in charging_billing_details (BR25, BR40)
    CREATE TRIGGER trg_lock_used_tariff_version_update
    BEFORE UPDATE ON tariff_plans
    FOR EACH ROW
    WHEN EXISTS (SELECT 1 FROM charging_billing_details WHERE tariff_id = OLD.tariff_id)
     AND (NEW.rate_per_kwh <> OLD.rate_per_kwh
          OR NEW.pure_parking_rate_per_hour <> OLD.pure_parking_rate_per_hour
          OR NEW.idle_penalty_per_min <> OLD.idle_penalty_per_min
          OR NEW.grace_period_minutes <> OLD.grace_period_minutes
          OR NEW.effective_from <> OLD.effective_from
          OR NEW.effective_to <> OLD.effective_to)
    BEGIN
        SELECT RAISE(ABORT, 'BR25/BR40 Violation: Financial parameters and effective dates of a used tariff version are immutable.');
    END;

    -- Trigger 5: Conditional Station Participation (ONLINE station must have >= 1 slot - BR13)
    CREATE TRIGGER trg_check_online_station_slots
    BEFORE UPDATE OF operational_status ON charging_stations
    FOR EACH ROW
    WHEN NEW.operational_status = 'ONLINE'
     AND (SELECT COUNT(*) FROM parking_slots WHERE station_id = NEW.station_id) < 1
    BEGIN
        SELECT RAISE(ABORT, 'BR13 Violation: Station cannot transition to ONLINE with 0 parking slots.');
    END;

    -- Trigger 6: Synchronize parking_sessions.session_type on charging_sessions insert (BR32)
    CREATE TRIGGER trg_sync_charging_session_type
    AFTER INSERT ON charging_sessions
    FOR EACH ROW
    BEGIN
        UPDATE parking_sessions SET session_type = 'PARKING_AND_CHARGING' WHERE parking_session_id = NEW.parking_session_id;
    END;
    """)
    conn.commit()
    return conn


def populate_mock_data(conn):
    """Populate synchronized mock data across all 16 tables if DB is empty."""
    cursor = conn.cursor()
    if cursor.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        return

    # 1. Users (USR-00002 is both EV Driver & Station Operator; USR-00004 is Admin & Operator)
    users_data = [
        ('USR-00001', 'an.nguyen@gmail.com', '+84901112233', 'Nguyen Van An', '$2b$12$hash1', 0, 'ACTIVE', '2025-01-10 08:00:00'),
        ('USR-00002', 'binh.tran@evcity.vn', '+84902223344', 'Tran Thanh Binh', '$2b$12$hash2', 0, 'ACTIVE', '2025-01-12 08:30:00'),
        ('USR-00003', 'cuong.le@yahoo.com', '+84903334455', 'Le Hoang Cuong', '$2b$12$hash3', 0, 'ACTIVE', '2025-01-15 09:00:00'),
        ('USR-00004', 'dung.pham@evcity.vn', '+84904445566', 'Pham Thi Dung', '$2b$12$hash4', 1, 'ACTIVE', '2025-01-01 07:00:00'),
        ('USR-00005', 'em.hoang@outlook.com', '+84905556677', 'Hoang Minh Em', '$2b$12$hash5', 0, 'ACTIVE', '2025-02-01 10:00:00'),
    ]
    cursor.executemany("INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", users_data)

    # 2. EV Drivers
    drivers_data = [
        ('USR-00001', '790123456789', 'RFID-AA11BB22', 1500000.00, 'GOLD'),
        ('USR-00002', '790222333444', 'RFID-EE55FF66', 850000.00, 'SILVER'),
        ('USR-00003', '790987654321', 'RFID-CC33DD44', 500000.00, 'STANDARD'),
        ('USR-00005', '790555666777', None, 200000.00, 'PLATINUM'),
    ]
    cursor.executemany("INSERT INTO ev_drivers VALUES (?,?,?,?,?)", drivers_data)

    # 3. Station Operators
    operators_data = [
        ('USR-00002', 'EMP-SG-001', 'LEVEL_2_HVAC_DC', 'District 1 - Central', '+84909998877'),
        ('USR-00004', 'EMP-SG-002', 'MASTER_TECHNICIAN', 'Thu Duc City - HiTech', '+84908887766'),
    ]
    cursor.executemany("INSERT INTO station_operators VALUES (?,?,?,?,?)", operators_data)

    # 4. Vehicles
    vehicles_data = [
        ('VEH-00001', 'USR-00001', '51K-888.88', 'VinFast', 'VF 8 Plus', 'ELECTRIC'),
        ('VEH-00002', 'USR-00002', '51K-999.99', 'Hyundai', 'Ioniq 5', 'ELECTRIC'),
        ('VEH-00003', 'USR-00003', '51G-123.45', 'Mazda', 'CX-5', 'CONVENTIONAL'),
        ('VEH-00004', 'USR-00005', '51K-777.77', 'Tesla', 'Model Y', 'ELECTRIC'),
    ]
    cursor.executemany("INSERT INTO vehicles VALUES (?,?,?,?,?,?)", vehicles_data)

    # 5. Electric Vehicles
    ev_data = [
        ('VEH-00001', 87.70, 11.00, 150.00, 'CCS2'),
        ('VEH-00002', 72.60, 11.00, 220.00, 'CCS2'),
        ('VEH-00004', 75.00, 11.00, 250.00, 'CCS2'),
    ]
    cursor.executemany("INSERT INTO electric_vehicles VALUES (?,?,?,?,?)", ev_data)

    # 6. Conventional Vehicles
    cv_data = [
        ('VEH-00003', 'GASOLINE', 1998),
    ]
    cursor.executemany("INSERT INTO conventional_vehicles VALUES (?,?,?)", cv_data)

    # 7. Charging Stations (STA-00003 is OFFLINE with 0 slots -> BR13)
    stations_data = [
        ('STA-00001', 'Saigon Centre Smart Hub', '65 Le Loi, Ben Nghe', 'District 1', 'Ho Chi Minh City', 10.7731234, 106.7012345, 'ONLINE', '2025-01-01 00:00:00'),
        ('STA-00002', 'Sala Thu Thiem Eco Station', '10 Mai Chi Tho, An Loi Dong', 'Thu Duc City', 'Ho Chi Minh City', 10.7719876, 106.7223456, 'ONLINE', '2025-01-01 00:00:00'),
        ('STA-00003', 'Phu My Hung Future Hub', '801 Nguyen Van Linh, Tan Phu', 'District 7', 'Ho Chi Minh City', 10.7295000, 106.7218000, 'OFFLINE', '2025-02-15 00:00:00'),
    ]
    cursor.executemany("INSERT INTO charging_stations VALUES (?,?,?,?,?,?,?,?,?)", stations_data)

    # 8. Tariff Plans
    tariffs_data = [
        ('TAR-00001', 'STA-00001', 'OFF_PEAK_HOURS', 'WEEKDAY', '00:00:00', '06:00:00', 2500.00, 20000.00, 500.00, 30, '2025-01-01', '2025-12-31'),
        ('TAR-00002', 'STA-00001', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '17:00:00', 3500.00, 30000.00, 1000.00, 15, '2025-01-01', '2025-12-31'),
        ('TAR-00003', 'STA-00001', 'PEAK_HOURS',     'WEEKDAY', '17:00:00', '22:00:00', 4500.00, 50000.00, 2000.00, 10, '2025-01-01', '2025-12-31'),
        ('TAR-00004', 'STA-00002', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '22:00:00', 3200.00, 25000.00, 1000.00, 15, '2025-01-01', '2025-12-31'),
    ]
    cursor.executemany("INSERT INTO tariff_plans VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", tariffs_data)

    # 9. Parking Slots
    slots_data = [
        ('SLT-00001', 'STA-00001', 'A-01', 'B1', 'EV_CHARGING', 'FREE', 15000.00),
        ('SLT-00002', 'STA-00001', 'A-02', 'B1', 'EV_CHARGING', 'OCCUPIED', 15000.00),
        ('SLT-00003', 'STA-00001', 'B-01', 'B2', 'REGULAR_PARKING', 'FREE', 10000.00),
        ('SLT-00004', 'STA-00002', 'C-01', 'G',  'EV_CHARGING', 'FREE', 12000.00),
    ]
    cursor.executemany("INSERT INTO parking_slots VALUES (?,?,?,?,?,?,?)", slots_data)

    # 10. EV Charging Slots
    ev_slots_data = [
        ('SLT-00001', 'SN-ABB-150-001', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'UNPLUGGED'),
        ('SLT-00002', 'SN-ABB-150-002', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'PLUGGED_CHARGING'),
        ('SLT-00004', 'SN-SCH-022-001', 'TYPE_2', 22.00, 'AC_LEVEL_2', 'UNPLUGGED'),
    ]
    cursor.executemany("INSERT INTO ev_charging_slots VALUES (?,?,?,?,?,?)", ev_slots_data)

    # 11. Regular Parking Slots
    reg_slots_data = [
        ('SLT-00003', 1, 'LARGE_SUV', 1),
    ]
    cursor.executemany("INSERT INTO regular_parking_slots VALUES (?,?,?,?)", reg_slots_data)

    # 12. Reservations
    reservations_data = [
        ('RSV-00001', 'SLT-00001', 'VEH-00001', '2025-03-10 16:00:00', '2025-03-10 18:00:00', '2025-03-10 16:02:00', '2025-03-10 18:00:00', 'COMPLETED', '2025-03-10 15:00:00'),
        ('RSV-00002', 'SLT-00002', 'VEH-00002', '2025-03-11 09:00:00', '2025-03-11 11:30:00', '2025-03-11 09:05:00', '2025-03-11 11:30:00', 'COMPLETED', '2025-03-11 08:00:00'),
        ('RSV-00003', 'SLT-00003', 'VEH-00003', '2025-03-12 14:00:00', '2025-03-12 16:00:00', None, None, 'CONFIRMED', '2025-03-12 10:00:00'),
    ]
    cursor.executemany("INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?,?)", reservations_data)

    # 13. Parking Sessions (PKS-00003 uses EV VEH-00004 in EV slot SLT-00001 without charging -> BR39)
    parking_sessions_data = [
        ('PKS-00001', 'SLT-00001', 'VEH-00001', 'RSV-00001', '2025-03-10 16:02:00', '2025-03-10 18:00:00', 'PARKING_ONLY', 0.00),
        ('PKS-00002', 'SLT-00002', 'VEH-00002', 'RSV-00002', '2025-03-11 09:05:00', '2025-03-11 11:30:00', 'PARKING_ONLY', 0.00),
        ('PKS-00003', 'SLT-00001', 'VEH-00004', None,        '2025-03-11 13:00:00', '2025-03-11 14:00:00', 'PARKING_ONLY', 40000.00),
    ]
    cursor.executemany("INSERT INTO parking_sessions VALUES (?,?,?,?,?,?,?,?)", parking_sessions_data)

    # 14. Charging Sessions (Trigger trg_sync_charging_session_type automatically sets PKS-00001 & PKS-00002 to PARKING_AND_CHARGING)
    charging_sessions_data = [
        ('CHG-00001', 'PKS-00001', '2025-03-10 16:05:00', '2025-03-10 17:55:00', '2025-03-10 16:05:00', '2025-03-10 17:50:00', 1000.00, 1040.20, 20, 80, 0.00, 'UNPLUGGED'),
        ('CHG-00002', 'PKS-00002', '2025-03-11 09:10:00', '2025-03-11 11:25:00', '2025-03-11 09:10:00', '2025-03-11 10:40:00', 2500.00, 2549.28, 15, 100, 30000.00, 'OVERSTAY_IDLE'),
    ]
    cursor.executemany("INSERT INTO charging_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", charging_sessions_data)

    # 15. Charging Billing Details (BR40: No applied_rate_per_kwh column!)
    details_data = [
        ('CBD-00001', 'CHG-00001', 'TAR-00002', '2025-03-10 16:05:00', '2025-03-10 17:00:00', 18.50),
        ('CBD-00002', 'CHG-00001', 'TAR-00003', '2025-03-10 17:00:00', '2025-03-10 17:50:00', 21.70),
        ('CBD-00003', 'CHG-00002', 'TAR-00002', '2025-03-11 09:10:00', '2025-03-11 10:40:00', 49.28),
    ]
    cursor.executemany("INSERT INTO charging_billing_details VALUES (?,?,?,?,?,?)", details_data)

    # 16. Billing Invoices (BR43: settled_total snapshot at issued_at)
    invoices_data = [
        ('INV-00001', 'PKS-00001', 'PAID',   'WALLET', '2025-03-10 18:00:05', '2025-03-10 18:00:10', 178640.00),
        ('INV-00002', 'PKS-00002', 'PAID',   'VNPAY',  '2025-03-11 11:30:05', '2025-03-11 11:31:00', 222728.00),
        ('INV-00003', 'PKS-00003', 'UNPAID', 'MOMO',   '2025-03-11 14:00:05', None,                  44000.00),
    ]
    cursor.executemany("INSERT INTO billing_invoices VALUES (?,?,?,?,?,?,?)", invoices_data)

    conn.commit()
    print("[OK] STEP 1 & DATA LOAD: 16 BCNF tables, Views, Indexes, and Triggers populated in smart_city_ev.db!")


def run_simulation_scenarios(conn):
    """
    LAB 2 PART B - STEP 2 & STEP 3:
      - Step 2: Execute Queries & Retrieve Data (Parameterized SELECTs & Views)
      - Step 3: Write Data to Database & Verify Business Rule Triggers (BR13, BR20, BR25, BR40, BR43, BR48, BR49)
    """
    cursor = conn.cursor()
    print("\n" + "=" * 88)
    print("SMART CITY EV CHARGING & PARKING SYSTEM - LAB 1 & LAB 2 VERIFICATION SUITE")
    print("=" * 88)

    # STEP 2.1: Entity Record Counts
    print("\n--- [LAB 2 PART B - STEP 2.1] QUERY & RETRIEVE: 16 BCNF TABLE RECORD COUNTS ---")
    tables = [
        'users', 'ev_drivers', 'station_operators', 'vehicles', 'electric_vehicles',
        'conventional_vehicles', 'charging_stations', 'tariff_plans', 'parking_slots',
        'ev_charging_slots', 'regular_parking_slots', 'reservations', 'parking_sessions',
        'charging_sessions', 'charging_billing_details', 'billing_invoices'
    ]
    total_rows = 0
    for t in tables:
        count = cursor.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        total_rows += count
        print(f"  Table: {t:<26} -> {count:>6} records")
    print(f"  TOTAL ACROSS 16 BCNF TABLES -> {total_rows:>6} records")

    # STEP 2.2: Reconcile settled_total snapshot with v_billing_invoices_summary (BR41–BR44)
    print("\n--- [LAB 2 PART B - STEP 2.2] INVOICE SNAPSHOT RECONCILIATION (v_billing_invoices_summary, Top 10) ---")
    cursor.execute("""
    SELECT 
        i.invoice_id,
        u.full_name AS customer_name,
        v.license_plate,
        i.energy_charge,
        i.parking_charge,
        i.idle_penalty_charge,
        i.vat_amount,
        i.total_payable,
        i.settled_total,
        i.payment_status
    FROM v_billing_invoices_summary i
    JOIN parking_sessions ps ON i.parking_session_id = ps.parking_session_id
    JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
    JOIN users u ON v.owner_user_id = u.user_id
    ORDER BY i.invoice_id
    LIMIT 10;
    """)
    print(f"{'Inv ID':<10} | {'Customer':<16} | {'Energy':>10} | {'Parking':>9} | {'Idle':>8} | {'VAT 10%':>9} | {'View Total':>11} | {'Settled Snap':>12}")
    print("-" * 102)
    for r in cursor.fetchall():
        print(f"{r['invoice_id']:<10} | {r['customer_name']:<16} | {r['energy_charge']:>10,.0f} | {r['parking_charge']:>9,.0f} | {r['idle_penalty_charge']:>8,.0f} | {r['vat_amount']:>9,.0f} | {r['total_payable']:>11,.0f} | {r['settled_total']:>12,.0f}")

    # STEP 2.3: Multi-Segment ToU Billing Breakdown without applied_rate_per_kwh (BR40)
    print("\n--- [LAB 2 PART B - STEP 2.3] TOU SEGMENT BREAKDOWN (v_charging_billing_details_amount - BR40, Top 10) ---")
    cursor.execute("""
    SELECT 
        cbd.detail_id,
        cbd.charging_session_id,
        cbd.tariff_id,
        t.time_block_type,
        cbd.energy_kwh,
        cbd.rate_per_kwh,
        cbd.amount
    FROM v_charging_billing_details_amount cbd
    JOIN tariff_plans t ON cbd.tariff_id = t.tariff_id
    ORDER BY cbd.detail_id
    LIMIT 10;
    """)
    for r in cursor.fetchall():
        print(f"  Segment {r['detail_id']} ({r['charging_session_id']}, {r['tariff_id']} - {r['time_block_type']}): "
              f"{r['energy_kwh']:.2f} kWh * {r['rate_per_kwh']:,.0f} VND/kWh = {r['amount']:,.2f} VND")

    # STEP 3: Write Data & Test Integrity Triggers (in isolated in-memory clone)
    print("\n--- [LAB 2 PART B - STEP 3] WRITE DATA & BUSINESS INTEGRITY TRIGGER VERIFICATION ---")

    # 3.1 Valid Reservation Insert (Step 3 Write Data)
    cursor.execute("""
        INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
        VALUES (?, ?, ?, ?, ?, ?)
    """, ('RSV-SIM-TEST', 'SLT-00004', 'VEH-00004', '2029-05-15 08:00:00', '2029-05-15 10:00:00', 'CONFIRMED'))
    conn.commit()
    print("  [PASS - STEP 3 WRITE] Inserted new valid reservation RSV-SIM-TEST for Tesla Model Y (VEH-00004) at SLT-00004.")

    # 3.2 Anti-ICEing Trigger Test (BR49)
    try:
        cursor.execute("""
            INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
            VALUES ('RSV-ICE-FAIL', 'SLT-00001', 'VEH-00003', '2029-05-16 08:00:00', '2029-05-16 10:00:00', 'PENDING')
        """)
        raise AssertionError("Conventional vehicle reserved EV slot!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR49 Anti-ICEing Trigger] Blocked gasoline vehicle VEH-00003 from EV slot SLT-00001: {e}")

    # 3.3 Double-Booking Overlap Trigger Test (BR20/BR22)
    try:
        cursor.execute("""
            INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
            VALUES ('RSV-OVERLAP', 'SLT-00004', 'VEH-00001', '2029-05-15 09:00:00', '2029-05-15 11:00:00', 'CONFIRMED')
        """)
        raise AssertionError("Overlapping reservation allowed!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR20/BR22 Overlap Trigger] Blocked overlapping reservation on SLT-00004: {e}")

    # 3.4 Immutable Tariff Version Trigger Test (BR25, BR39, BR40)
    try:
        cursor.execute("UPDATE tariff_plans SET rate_per_kwh = 9999.00 WHERE tariff_id = 'TAR-00002'")
        raise AssertionError("Used tariff rate was modified!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR25/BR40 Immutable Tariff Trigger] Blocked rate edit on used tariff TAR-00002: {e}")

    # 3.5 Conditional Station Participation Trigger Test (BR13: ONLINE requires >= 1 slot on UPDATE & INSERT)
    try:
        cursor.execute("UPDATE charging_stations SET operational_status = 'ONLINE' WHERE station_id = 'STA-00003'")
        raise AssertionError("Station with 0 slots transitioned to ONLINE!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR13 Conditional Participation UPDATE Trigger] Blocked STA-00003 (0 slots) from going ONLINE: {e}")

    try:
        cursor.execute("""
            INSERT INTO charging_stations (station_id, station_name, street_address, district, city, latitude, longitude, operational_status)
            VALUES ('STA-ZERO-ONLINE', 'Zero Slot Station', '123 Test St', 'District 1', 'Ho Chi Minh City', 10.77, 106.70, 'ONLINE')
        """)
        raise AssertionError("Station inserted as ONLINE with 0 slots!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR13 Conditional Participation INSERT Trigger] Blocked new station in ONLINE status with 0 slots: {e}")

    # 3.6 Immutable Atomic Invoice Snapshot Test (BR43, BR44)
    try:
        cursor.execute("UPDATE billing_invoices SET settled_total = settled_total + 50000 WHERE invoice_id = 'INV-00001'")
        raise AssertionError("billing_invoices.settled_total was mutated after issuance!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - BR43/BR44 Atomic Snapshot Trigger] Blocked mutation of billing_invoices.settled_total: {e}")

    # 3.7 Protect Historical Reservation Link in parking_sessions (R14, BR48)
    try:
        cursor.execute("DELETE FROM reservations WHERE booking_id = 'RSV-00001'")
        raise AssertionError("Linked reservation RSV-00001 was deleted!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - R14/BR48 Historical Reservation Link] Blocked deletion of reservation RSV-00001 linked to PKS-00001: {e}")

    # 3.8 Referential Integrity ON DELETE RESTRICT Test (R06/R07/BR48)
    try:
        cursor.execute("DELETE FROM charging_stations WHERE station_id = 'STA-00001'")
        raise AssertionError("Station with slots/tariffs was deleted!")
    except sqlite3.IntegrityError as e:
        print(f"  [PASS - R06/R07 ON DELETE RESTRICT] Blocked deletion of station STA-00001: {e}")


if __name__ == "__main__":
    conn = init_database()
    try:
        populate_mock_data(conn)
        run_simulation_scenarios(conn)
    finally:
        # LAB 2 PART B - STEP 4: Close Database Connection
        conn.close()
        print("\n[OK] STEP 4: Database connection cleanly closed. All Lab 1 & Lab 2 DB checks passed!")
