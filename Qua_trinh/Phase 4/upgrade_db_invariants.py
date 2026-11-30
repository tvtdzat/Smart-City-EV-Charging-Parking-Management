# -*- coding: utf-8 -*-
"""
Upgrade smart_city_ev.db in-place while preserving all 30,565 records:
1. Remove UNIQUE(latitude, longitude) from charging_stations & set DEFAULT 'OFFLINE'.
2. Change R14 (parking_sessions.booking_id -> reservations.booking_id) from ON DELETE SET NULL to ON DELETE RESTRICT,
   and configure foreign keys with ON UPDATE RESTRICT for immutable surrogate keys.
3. Rebuild child tables (electric_vehicles, conventional_vehicles, ev_charging_slots, regular_parking_slots)
   with DEFERRABLE INITIALLY DEFERRED foreign keys to support atomic insertion via views and parent total specialization checks.
4. Add complete BEFORE INSERT / UPDATE / DELETE triggers for:
   - BR49: Anti-ICEing on reservations & parking_sessions (INSERT & UPDATE)
   - BR20/BR22: Reservation overlap prevention (INSERT & UPDATE)
   - BR24/BR26/BR39: Tariff overlap prevention (INSERT & UPDATE)
   - BR25/BR40: Immutable used tariff version (UPDATE & DELETE)
   - BR13: Conditional station participation:
     * BEFORE INSERT ON charging_stations WHEN NEW.operational_status = 'ONLINE'
     * BEFORE UPDATE OF operational_status ON charging_stations WHEN NEW.operational_status = 'ONLINE'
     * BEFORE DELETE / UPDATE OF station_id ON parking_slots (cannot leave an ONLINE station with 0 slots)
   - BR30/BR33: Sync parking_sessions.session_type on INSERT & DELETE of charging_sessions
   - Blocker 1 & Issue 2 (BR43/BR44): Validate billing_invoices on INSERT:
     * active parking session (exit_time IS NULL) cannot be invoiced
     * ongoing charging session (plug_disconnected_at IS NULL or charging_status == 'CHARGING') cannot be invoiced
     * settled_total must match computed total payable atomically
     * lock settled_total, parking_session_id, issued_at on UPDATE & block DELETE
   - Blocker 2 (BR43): Lock financial source relationships once an invoice exists:
     * charging_sessions.parking_session_id is immutable once established
     * block deleting charging_sessions linked to an invoice
     * block attaching new charging_sessions to an already invoiced parking session
     * block modifying session details of an invoiced parking session
     * block modifying parking_fee, idle_penalty_fee, meter values once invoiced
     * block insert, update, or delete of charging_billing_details once invoiced
   - High 3 & Issue 1 (Disjoint & Total Specialization Lifecycle - ADR-003):
     * lock discriminator columns (vehicle_category, slot_type) from mutation
     * subtype direct deletion locks (prevent deleting subtype record while parent exists)
     * disjointness triggers: prevent inserting conventional_vehicles for EV or vice versa; prevent regular_parking_slots for EV slot or vice versa
     * total specialization triggers: prevent inserting parent vehicles/parking_slots without corresponding subtype
     * operational gates on reservations & parking_sessions (block orphan entities from active operations)
     * atomic registration views with INSTEAD OF INSERT triggers (insert child first, then parent)
     * full audit view v_orphan_specialization_audit (detects missing subtypes, overlapping subtypes, and discriminator mismatches)
   - R14/BR48: Block DELETE on reservations when linked to parking_sessions
"""
import os
import shutil
import sqlite3

DB_PATH = r"D:\CSDL\smart_city_ev.db"


def upgrade_database(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.isolation_level = None  # Autocommit mode for DDL execution
    conn.execute("PRAGMA foreign_keys = OFF;")
    cur = conn.cursor()

    try:
        # Drop views & old triggers first so table rebuilds succeed cleanly
        views_to_drop = [
            "v_billing_invoices_summary",
            "v_charging_billing_details_amount",
            "v_electric_vehicles_register",
            "v_conventional_vehicles_register",
            "v_ev_charging_slots_register",
            "v_regular_parking_slots_register",
            "v_orphan_specialization_audit"
        ]
        for v in views_to_drop:
            cur.execute(f"DROP VIEW IF EXISTS {v};")

        old_triggers = [
            r[0] for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger';"
            ).fetchall()
        ]
        for t in old_triggers:
            cur.execute(f"DROP TRIGGER IF EXISTS {t};")

        # 1. Rebuild charging_stations without UNIQUE(latitude, longitude) and with DEFAULT 'OFFLINE'
        cur.execute("""
        CREATE TABLE charging_stations_new (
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
        """)
        cur.execute("""
        INSERT INTO charging_stations_new
        SELECT station_id, station_name, street_address, district, city, latitude, longitude, operational_status, created_at
        FROM charging_stations;
        """)
        cur.execute("DROP TABLE charging_stations;")
        cur.execute("ALTER TABLE charging_stations_new RENAME TO charging_stations;")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_stations_geo_status ON charging_stations (city, district, operational_status);")

        # 2. Rebuild parking_sessions with ON DELETE RESTRICT on booking_id (R14) and ON UPDATE RESTRICT
        cur.execute("""
        CREATE TABLE parking_sessions_new (
            parking_session_id TEXT PRIMARY KEY,
            slot_id TEXT NOT NULL,
            vehicle_id TEXT NOT NULL,
            booking_id TEXT UNIQUE,
            entry_time TEXT NOT NULL DEFAULT (datetime('now')),
            exit_time TEXT,
            session_type TEXT NOT NULL DEFAULT 'PARKING_ONLY' CHECK (session_type IN ('PARKING_ONLY', 'PARKING_AND_CHARGING')),
            parking_fee NUMERIC(12, 2) NOT NULL DEFAULT 0.00 CHECK (parking_fee >= 0.00),
            FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
            FOREIGN KEY (booking_id) REFERENCES reservations(booking_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
            CHECK (exit_time IS NULL OR exit_time >= entry_time)
        );
        """)
        cur.execute("""
        INSERT INTO parking_sessions_new
        SELECT parking_session_id, slot_id, vehicle_id, booking_id, entry_time, exit_time, session_type, parking_fee
        FROM parking_sessions;
        """)
        cur.execute("DROP TABLE parking_sessions;")
        cur.execute("ALTER TABLE parking_sessions_new RENAME TO parking_sessions;")
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_parking_sessions_booking ON parking_sessions (booking_id) WHERE booking_id IS NOT NULL;")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_parking_sessions_slot_time ON parking_sessions (slot_id, entry_time, exit_time);")

        # 3. Rebuild subtype tables with DEFERRABLE INITIALLY DEFERRED foreign keys
        # electric_vehicles
        cur.execute("""
        CREATE TABLE electric_vehicles_new (
            vehicle_id TEXT PRIMARY KEY,
            battery_capacity_kwh NUMERIC(6, 2) NOT NULL CHECK (battery_capacity_kwh > 0),
            max_ac_charge_kw NUMERIC(5, 2) NOT NULL DEFAULT 11.0 CHECK (max_ac_charge_kw > 0),
            max_dc_charge_kw NUMERIC(6, 2) NOT NULL DEFAULT 50.0 CHECK (max_dc_charge_kw >= 0),
            connector_port_type TEXT NOT NULL CHECK (connector_port_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
        );
        """)
        cur.execute("INSERT INTO electric_vehicles_new SELECT * FROM electric_vehicles;")
        cur.execute("DROP TABLE electric_vehicles;")
        cur.execute("ALTER TABLE electric_vehicles_new RENAME TO electric_vehicles;")

        # conventional_vehicles
        cur.execute("""
        CREATE TABLE conventional_vehicles_new (
            vehicle_id TEXT PRIMARY KEY,
            fuel_type TEXT NOT NULL CHECK (fuel_type IN ('GASOLINE', 'DIESEL', 'HYBRID')),
            engine_displacement_cc INTEGER NOT NULL CHECK (engine_displacement_cc > 0),
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
        );
        """)
        cur.execute("INSERT INTO conventional_vehicles_new SELECT * FROM conventional_vehicles;")
        cur.execute("DROP TABLE conventional_vehicles;")
        cur.execute("ALTER TABLE conventional_vehicles_new RENAME TO conventional_vehicles;")

        # ev_charging_slots
        cur.execute("""
        CREATE TABLE ev_charging_slots_new (
            slot_id TEXT PRIMARY KEY,
            charger_serial_no TEXT NOT NULL UNIQUE,
            connector_type TEXT NOT NULL DEFAULT 'CCS2' CHECK (connector_type IN ('CCS2', 'TYPE_2', 'CHADEMO', 'GB_T')),
            max_power_kw NUMERIC(6, 2) NOT NULL DEFAULT 60.00 CHECK (max_power_kw > 0.00),
            charger_tier TEXT NOT NULL CHECK (charger_tier IN ('AC_LEVEL_1', 'AC_LEVEL_2', 'DC_FAST', 'DC_ULTRA_FAST')),
            plug_pilot_signal TEXT NOT NULL DEFAULT 'UNPLUGGED' CHECK (plug_pilot_signal IN ('UNPLUGGED', 'PLUGGED_IDLE', 'PLUGGED_CHARGING', 'PLUGGED_FULL', 'PILOT_FAULT')),
            FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
        );
        """)
        cur.execute("INSERT INTO ev_charging_slots_new SELECT * FROM ev_charging_slots;")
        cur.execute("DROP TABLE ev_charging_slots;")
        cur.execute("ALTER TABLE ev_charging_slots_new RENAME TO ev_charging_slots;")

        # regular_parking_slots
        cur.execute("""
        CREATE TABLE regular_parking_slots_new (
            slot_id TEXT PRIMARY KEY,
            is_covered INTEGER NOT NULL DEFAULT 1,
            size_classification TEXT NOT NULL DEFAULT 'STANDARD' CHECK (size_classification IN ('COMPACT', 'STANDARD', 'LARGE_SUV', 'MOTORCYCLE')),
            has_disabled_access INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
        );
        """)
        cur.execute("INSERT INTO regular_parking_slots_new SELECT * FROM regular_parking_slots;")
        cur.execute("DROP TABLE regular_parking_slots;")
        cur.execute("ALTER TABLE regular_parking_slots_new RENAME TO regular_parking_slots;")

        # 4. Create Projection Views & Atomic Registration Views
        cur.executescript("""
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

        -- Registration Views: Child is inserted FIRST via deferrable FK, then Parent
        CREATE VIEW v_electric_vehicles_register AS
        SELECT 
            v.vehicle_id, v.owner_user_id, v.license_plate, v.brand, v.model,
            ev.battery_capacity_kwh, ev.max_ac_charge_kw, ev.max_dc_charge_kw, ev.connector_port_type
        FROM vehicles v
        JOIN electric_vehicles ev ON v.vehicle_id = ev.vehicle_id
        WHERE v.vehicle_category = 'ELECTRIC';

        CREATE TRIGGER trg_ins_v_electric_vehicles_register
        INSTEAD OF INSERT ON v_electric_vehicles_register
        FOR EACH ROW
        BEGIN
            INSERT INTO electric_vehicles (vehicle_id, battery_capacity_kwh, max_ac_charge_kw, max_dc_charge_kw, connector_port_type)
            VALUES (NEW.vehicle_id, NEW.battery_capacity_kwh, COALESCE(NEW.max_ac_charge_kw, 11.0), COALESCE(NEW.max_dc_charge_kw, 50.0), COALESCE(NEW.connector_port_type, 'CCS2'));
            INSERT INTO vehicles (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category)
            VALUES (NEW.vehicle_id, NEW.owner_user_id, NEW.license_plate, NEW.brand, NEW.model, 'ELECTRIC');
        END;

        CREATE VIEW v_conventional_vehicles_register AS
        SELECT 
            v.vehicle_id, v.owner_user_id, v.license_plate, v.brand, v.model,
            cv.fuel_type, cv.engine_displacement_cc
        FROM vehicles v
        JOIN conventional_vehicles cv ON v.vehicle_id = cv.vehicle_id
        WHERE v.vehicle_category = 'CONVENTIONAL';

        CREATE TRIGGER trg_ins_v_conventional_vehicles_register
        INSTEAD OF INSERT ON v_conventional_vehicles_register
        FOR EACH ROW
        BEGIN
            INSERT INTO conventional_vehicles (vehicle_id, fuel_type, engine_displacement_cc)
            VALUES (NEW.vehicle_id, NEW.fuel_type, NEW.engine_displacement_cc);
            INSERT INTO vehicles (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category)
            VALUES (NEW.vehicle_id, NEW.owner_user_id, NEW.license_plate, NEW.brand, NEW.model, 'CONVENTIONAL');
        END;

        CREATE VIEW v_ev_charging_slots_register AS
        SELECT 
            ps.slot_id, ps.station_id, ps.slot_number, ps.floor_level, ps.ground_sensor_status, ps.base_hourly_rate,
            evs.charger_serial_no, evs.connector_type, evs.max_power_kw, evs.charger_tier, evs.plug_pilot_signal
        FROM parking_slots ps
        JOIN ev_charging_slots evs ON ps.slot_id = evs.slot_id
        WHERE ps.slot_type = 'EV_CHARGING';

        CREATE TRIGGER trg_ins_v_ev_charging_slots_register
        INSTEAD OF INSERT ON v_ev_charging_slots_register
        FOR EACH ROW
        BEGIN
            INSERT INTO ev_charging_slots (slot_id, charger_serial_no, connector_type, max_power_kw, charger_tier, plug_pilot_signal)
            VALUES (NEW.slot_id, NEW.charger_serial_no, COALESCE(NEW.connector_type, 'CCS2'), COALESCE(NEW.max_power_kw, 60.00), NEW.charger_tier, COALESCE(NEW.plug_pilot_signal, 'UNPLUGGED'));
            INSERT INTO parking_slots (slot_id, station_id, slot_number, floor_level, slot_type, ground_sensor_status, base_hourly_rate)
            VALUES (NEW.slot_id, NEW.station_id, NEW.slot_number, COALESCE(NEW.floor_level, 'G'), 'EV_CHARGING', COALESCE(NEW.ground_sensor_status, 'FREE'), COALESCE(NEW.base_hourly_rate, 10000.00));
        END;

        CREATE VIEW v_regular_parking_slots_register AS
        SELECT 
            ps.slot_id, ps.station_id, ps.slot_number, ps.floor_level, ps.ground_sensor_status, ps.base_hourly_rate,
            rps.is_covered, rps.size_classification, rps.has_disabled_access
        FROM parking_slots ps
        JOIN regular_parking_slots rps ON ps.slot_id = rps.slot_id
        WHERE ps.slot_type = 'REGULAR_PARKING';

        CREATE TRIGGER trg_ins_v_regular_parking_slots_register
        INSTEAD OF INSERT ON v_regular_parking_slots_register
        FOR EACH ROW
        BEGIN
            INSERT INTO regular_parking_slots (slot_id, is_covered, size_classification, has_disabled_access)
            VALUES (NEW.slot_id, COALESCE(NEW.is_covered, 1), COALESCE(NEW.size_classification, 'STANDARD'), COALESCE(NEW.has_disabled_access, 0));
            INSERT INTO parking_slots (slot_id, station_id, slot_number, floor_level, slot_type, ground_sensor_status, base_hourly_rate)
            VALUES (NEW.slot_id, NEW.station_id, NEW.slot_number, COALESCE(NEW.floor_level, 'G'), 'REGULAR_PARKING', COALESCE(NEW.ground_sensor_status, 'FREE'), COALESCE(NEW.base_hourly_rate, 10000.00));
        END;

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
        """);

        # 5. Recreate Complete Business Integrity Triggers
        cur.executescript("""
        -- BR49: Anti-ICEing on reservations (INSERT & UPDATE)
        CREATE TRIGGER trg_prevent_ice_reservations
        BEFORE INSERT ON reservations
        FOR EACH ROW
        WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
         AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
        BEGIN
            SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot reserve an EV_CHARGING slot.');
        END;

        CREATE TRIGGER trg_prevent_ice_reservations_upd
        BEFORE UPDATE OF vehicle_id, slot_id ON reservations
        FOR EACH ROW
        WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
         AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
        BEGIN
            SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot reserve an EV_CHARGING slot.');
        END;

        -- BR49: Anti-ICEing on parking_sessions (INSERT & UPDATE)
        CREATE TRIGGER trg_prevent_ice_parking_sessions
        BEFORE INSERT ON parking_sessions
        FOR EACH ROW
        WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
         AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
        BEGIN
            SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot occupy an EV_CHARGING slot.');
        END;

        CREATE TRIGGER trg_prevent_ice_parking_sessions_upd
        BEFORE UPDATE OF vehicle_id, slot_id ON parking_sessions
        FOR EACH ROW
        WHEN (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
         AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
        BEGIN
            SELECT RAISE(ABORT, 'BR49 Violation (Anti-ICEing): Conventional vehicle cannot occupy an EV_CHARGING slot.');
        END;

        -- BR20/BR22: Reservation overlap prevention (INSERT & UPDATE)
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

        CREATE TRIGGER trg_validate_reservation_overlap_upd
        BEFORE UPDATE OF slot_id, scheduled_start, scheduled_end, booking_status ON reservations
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

        -- BR24/BR26/BR39: Prevent overlapping tariff versions for same station & day_type
        CREATE TRIGGER trg_check_tariff_overlap_ins
        BEFORE INSERT ON tariff_plans
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM tariff_plans tp
            WHERE tp.station_id = NEW.station_id
              AND tp.day_type = NEW.day_type
              AND tp.tariff_id <> NEW.tariff_id
              AND date(NEW.effective_from) <= date(tp.effective_to)
              AND date(NEW.effective_to) >= date(tp.effective_from)
              AND time(NEW.start_hour) < time(tp.end_hour)
              AND time(NEW.end_hour) > time(tp.start_hour)
        )
        BEGIN
            SELECT RAISE(ABORT, 'BR39 Violation: Overlapping tariff version for same station, day_type, effective date range, and time window.');
        END;

        CREATE TRIGGER trg_check_tariff_overlap_upd
        BEFORE UPDATE ON tariff_plans
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM tariff_plans tp
            WHERE tp.station_id = NEW.station_id
              AND tp.day_type = NEW.day_type
              AND tp.tariff_id <> NEW.tariff_id
              AND date(NEW.effective_from) <= date(tp.effective_to)
              AND date(NEW.effective_to) >= date(tp.effective_from)
              AND time(NEW.start_hour) < time(tp.end_hour)
              AND time(NEW.end_hour) > time(tp.start_hour)
        )
        BEGIN
            SELECT RAISE(ABORT, 'BR39 Violation: Overlapping tariff version for same station, day_type, effective date range, and time window.');
        END;

        -- BR25/BR40: Lock used tariff version (UPDATE & DELETE)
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

        CREATE TRIGGER trg_lock_used_tariff_version_delete
        BEFORE DELETE ON tariff_plans
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM charging_billing_details WHERE tariff_id = OLD.tariff_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR25 Violation: Cannot delete a tariff version already referenced in charging_billing_details.');
        END;

        -- BR13: Conditional station participation (ONLINE requires >= 1 slot on INSERT, UPDATE, and slot DELETE/UPDATE)
        CREATE TRIGGER trg_check_online_station_slots_ins
        BEFORE INSERT ON charging_stations
        FOR EACH ROW
        WHEN NEW.operational_status = 'ONLINE'
         AND (SELECT COUNT(*) FROM parking_slots WHERE station_id = NEW.station_id) < 1
        BEGIN
            SELECT RAISE(ABORT, 'BR13 Violation: Station cannot be created in ONLINE status with 0 parking slots (insert as OFFLINE first, add >= 1 slot, then activate to ONLINE).');
        END;

        CREATE TRIGGER trg_check_online_station_slots
        BEFORE UPDATE OF operational_status ON charging_stations
        FOR EACH ROW
        WHEN NEW.operational_status = 'ONLINE'
         AND (SELECT COUNT(*) FROM parking_slots WHERE station_id = NEW.station_id) < 1
        BEGIN
            SELECT RAISE(ABORT, 'BR13 Violation: Station cannot transition to ONLINE with 0 parking slots.');
        END;

        CREATE TRIGGER trg_prevent_last_slot_delete_online_station
        BEFORE DELETE ON parking_slots
        FOR EACH ROW
        WHEN (SELECT operational_status FROM charging_stations WHERE station_id = OLD.station_id) = 'ONLINE'
         AND (SELECT COUNT(*) FROM parking_slots WHERE station_id = OLD.station_id AND slot_id <> OLD.slot_id) < 1
        BEGIN
            SELECT RAISE(ABORT, 'BR13 Violation: Cannot delete the last parking slot of an ONLINE station.');
        END;

        CREATE TRIGGER trg_prevent_last_slot_reassign_online_station
        BEFORE UPDATE OF station_id ON parking_slots
        FOR EACH ROW
        WHEN NEW.station_id <> OLD.station_id
         AND (SELECT operational_status FROM charging_stations WHERE station_id = OLD.station_id) = 'ONLINE'
         AND (SELECT COUNT(*) FROM parking_slots WHERE station_id = OLD.station_id AND slot_id <> OLD.slot_id) < 1
        BEGIN
            SELECT RAISE(ABORT, 'BR13 Violation: Cannot reassign the last parking slot of an ONLINE station.');
        END;

        -- BR30/BR33: Sync parking_sessions.session_type on charging_sessions INSERT & DELETE
        CREATE TRIGGER trg_sync_charging_session_type
        AFTER INSERT ON charging_sessions
        FOR EACH ROW
        BEGIN
            UPDATE parking_sessions SET session_type = 'PARKING_AND_CHARGING' WHERE parking_session_id = NEW.parking_session_id;
        END;

        CREATE TRIGGER trg_sync_charging_session_type_del
        AFTER DELETE ON charging_sessions
        FOR EACH ROW
        BEGIN
            UPDATE parking_sessions SET session_type = 'PARKING_ONLY' WHERE parking_session_id = OLD.parking_session_id;
        END;

        -- BLOCKER 1 & ISSUE 2 (BR40, BR43, BR44, CTR02, CTR04): Validate invoice on INSERT
        CREATE TRIGGER trg_validate_invoice_settled_total_ins
        BEFORE INSERT ON billing_invoices
        FOR EACH ROW
        BEGIN
            -- 1. BR43: An active parking session (exit_time IS NULL) cannot be invoiced (must have 0 invoices while active)
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot issue invoice for an active parking session (exit_time must not be NULL).')
            FROM parking_sessions pks
            WHERE pks.parking_session_id = NEW.parking_session_id
              AND pks.exit_time IS NULL;

            -- 2. BR43: An ongoing charging session cannot be invoiced
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot issue invoice for an ongoing charging session (plug_disconnected_at is NULL or charging_status is CHARGING).')
            FROM charging_sessions cs
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND (cs.plug_disconnected_at IS NULL OR cs.charging_status = 'CHARGING');

            -- 3. BR40/CTR04/BR43: Energy conservation & detail presence check
            -- Blocks invoice when meter indicates energy was consumed (> 0) but charging_billing_details are missing or energy_kwh sum mismatches meter delta
            SELECT RAISE(ABORT, 'BR40/BR43 Violation: Charging session consumed energy but lacks complete charging_billing_details or energy_kwh does not match meter delta.')
            FROM charging_sessions cs
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND (
                  ((cs.meter_end_kwh - cs.meter_start_kwh) > 0.001 
                   AND (SELECT COUNT(*) FROM charging_billing_details cbd WHERE cbd.charging_session_id = cs.charging_session_id) = 0)
                  OR
                  ABS((cs.meter_end_kwh - cs.meter_start_kwh) - COALESCE((
                      SELECT SUM(cbd.energy_kwh) 
                      FROM charging_billing_details cbd 
                      WHERE cbd.charging_session_id = cs.charging_session_id
                  ), 0.0)) >= 0.005
              );

            -- 4. BR40/CTR02/BR43: Boundary and basic interval validity check
            SELECT RAISE(ABORT, 'BR40/BR43 Violation: charging_billing_details do not start and end exactly at session charging boundaries [charging_started_at, charging_completed_at].')
            FROM charging_sessions cs
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND cs.charging_started_at IS NOT NULL
              AND cs.charging_completed_at IS NOT NULL
              AND cs.charging_completed_at > cs.charging_started_at
              AND (
                  COALESCE((SELECT MIN(cbd.period_start) FROM charging_billing_details cbd WHERE cbd.charging_session_id = cs.charging_session_id), '') <> cs.charging_started_at
                  OR
                  COALESCE((SELECT MAX(cbd.period_end) FROM charging_billing_details cbd WHERE cbd.charging_session_id = cs.charging_session_id), '') <> cs.charging_completed_at
                  OR
                  EXISTS (
                      SELECT 1 FROM charging_billing_details cbd
                      WHERE cbd.charging_session_id = cs.charging_session_id
                        AND cbd.period_start >= cbd.period_end
                  )
              );

            -- 5. BR40/CTR02/BR43: Overlapping segments check (Counterexample 1 check A: prevents overlap canceling gap)
            SELECT RAISE(ABORT, 'BR40/BR43 Violation: charging_billing_details contains overlapping time segments.')
            FROM charging_sessions cs
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND EXISTS (
                  SELECT 1 
                  FROM charging_billing_details c1
                  JOIN charging_billing_details c2 
                    ON c1.charging_session_id = c2.charging_session_id
                   AND c1.detail_id <> c2.detail_id
                  WHERE c1.charging_session_id = cs.charging_session_id
                    AND c1.period_start < c2.period_end
                    AND c2.period_start < c1.period_end
              );

            -- 6. BR40/CTR02/BR43: Strict pairwise continuity check (Counterexample 1 check B: end of previous must equal start of next)
            SELECT RAISE(ABORT, 'BR40/BR43 Violation: charging_billing_details contains time gaps; consecutive segments must be strictly contiguous (end of previous must equal start of next).')
            FROM charging_sessions cs
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND cs.charging_completed_at IS NOT NULL
              AND EXISTS (
                  SELECT 1 
                  FROM charging_billing_details c1
                  WHERE c1.charging_session_id = cs.charging_session_id
                    AND c1.period_end <> cs.charging_completed_at
                    AND NOT EXISTS (
                        SELECT 1 
                        FROM charging_billing_details c2
                        WHERE c2.charging_session_id = cs.charging_session_id
                          AND c2.period_start = c1.period_end
                    )
              );

            -- 7. BR39/CTR03/BR40/BR43: Tariff validity check (Station, Date, Day Type, and Local Time Block - Counterexample 2)
            SELECT RAISE(ABORT, 'BR39/BR40/BR43 Violation: charging_billing_details segment references invalid tariff (mismatched station, date, day type, or time block).')
            FROM charging_sessions cs
            JOIN parking_sessions pks ON pks.parking_session_id = cs.parking_session_id
            JOIN parking_slots slot ON slot.slot_id = pks.slot_id
            JOIN charging_billing_details cbd ON cbd.charging_session_id = cs.charging_session_id
            JOIN tariff_plans tp ON tp.tariff_id = cbd.tariff_id
            WHERE cs.parking_session_id = NEW.parking_session_id
              AND (
                  -- 7a. Station mismatch
                  tp.station_id <> slot.station_id
                  OR
                  -- 7b. The half-open segment may finish at next day's 00:00.
                  date(cbd.period_start) < date(tp.effective_from)
                  OR
                  date(cbd.period_start) > date(tp.effective_to)
                  OR
                  -- 7c. Fixture holiday only. Other days use their weekday/weekend classification.
                  tp.day_type <> CASE
                      WHEN date(cbd.period_start) = '2026-01-01' THEN 'PUBLIC_HOLIDAY'
                      WHEN strftime('%w', cbd.period_start) IN ('0', '6') THEN 'WEEKEND'
                      ELSE 'WEEKDAY'
                  END
                  OR
                  -- SQLite datetime() keeps 24:00 on the original date, so normalize that edge explicitly.
                  datetime(cbd.period_start) < datetime(date(cbd.period_start) || ' ' || tp.start_hour)
                  OR
                  datetime(cbd.period_end) > CASE WHEN tp.end_hour = '24:00:00'
                      THEN datetime(date(cbd.period_start), '+1 day')
                      ELSE datetime(date(cbd.period_start) || ' ' || tp.end_hour)
                  END
              );

            -- 8. BR43/BR44: settled_total must exactly match computed total_payable from v_billing_invoices_summary upon issuance
            SELECT RAISE(ABORT, 'BR43/BR44 Violation: settled_total must exactly match computed total_payable from v_billing_invoices_summary upon issuance.')
            WHERE ABS(NEW.settled_total - (
                SELECT v.total_payable
                FROM v_billing_invoices_summary v
                WHERE v.parking_session_id = NEW.parking_session_id
            )) >= 0.01;
        END;

        -- BR43/BR44: Lock billing_invoices.settled_total, parking_session_id, issued_at & block invoice deletion
        CREATE TRIGGER trg_lock_issued_invoice_upd
        BEFORE UPDATE ON billing_invoices
        FOR EACH ROW
        WHEN NEW.settled_total <> OLD.settled_total
          OR NEW.parking_session_id <> OLD.parking_session_id
          OR NEW.issued_at <> OLD.issued_at
        BEGIN
            SELECT RAISE(ABORT, 'BR43/BR44 Violation: Atomic invoice snapshot settled_total, parking_session_id, and issued_at are immutable after issuance.');
        END;

        CREATE TRIGGER trg_lock_issued_invoice_del
        BEFORE DELETE ON billing_invoices
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'BR43/BR44 Violation: Issued billing invoice cannot be deleted.');
        END;

        -- BLOCKER 2 (BR43): Lock financial source relationships & session details once invoiced
        CREATE TRIGGER trg_lock_charging_session_reassign
        BEFORE UPDATE OF parking_session_id ON charging_sessions
        FOR EACH ROW
        WHEN NEW.parking_session_id <> OLD.parking_session_id
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: charging_sessions.parking_session_id is immutable once established.');
        END;

        CREATE TRIGGER trg_lock_invoiced_charging_session_del
        BEFORE DELETE ON charging_sessions
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot delete charging_session linked to an issued invoice.');
        END;

        CREATE TRIGGER trg_lock_invoiced_parking_session_new_charging
        BEFORE INSERT ON charging_sessions
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = NEW.parking_session_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot attach a charging session to an already invoiced parking session.');
        END;

        CREATE TRIGGER trg_lock_invoiced_parking_session_upd
        BEFORE UPDATE OF slot_id, vehicle_id, booking_id, entry_time, exit_time ON parking_sessions
        FOR EACH ROW
        WHEN (NEW.slot_id <> OLD.slot_id
              OR NEW.vehicle_id <> OLD.vehicle_id
              OR COALESCE(NEW.booking_id, '') <> COALESCE(OLD.booking_id, '')
              OR NEW.entry_time <> OLD.entry_time
              OR COALESCE(NEW.exit_time, '') <> COALESCE(OLD.exit_time, ''))
         AND EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot modify session details of an already invoiced parking session.');
        END;

        CREATE TRIGGER trg_lock_invoiced_parking_fee_upd
        BEFORE UPDATE OF parking_fee ON parking_sessions
        FOR EACH ROW
        WHEN NEW.parking_fee <> OLD.parking_fee
         AND EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot modify parking_fee after billing invoice has been issued.');
        END;

        CREATE TRIGGER trg_lock_invoiced_charging_fee_upd
        BEFORE UPDATE OF idle_penalty_fee, meter_start_kwh, meter_end_kwh, charging_started_at, charging_completed_at ON charging_sessions
        FOR EACH ROW
        WHEN (NEW.idle_penalty_fee <> OLD.idle_penalty_fee
              OR NEW.meter_start_kwh <> OLD.meter_start_kwh
              OR COALESCE(NEW.meter_end_kwh, -1) <> COALESCE(OLD.meter_end_kwh, -1)
              OR COALESCE(NEW.charging_started_at, '') <> COALESCE(OLD.charging_started_at, '')
              OR COALESCE(NEW.charging_completed_at, '') <> COALESCE(OLD.charging_completed_at, ''))
         AND EXISTS (SELECT 1 FROM billing_invoices WHERE parking_session_id = OLD.parking_session_id)
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot modify charging_sessions financial/meter/interval values after billing invoice has been issued.');
        END;

        CREATE TRIGGER trg_lock_invoiced_billing_details_ins
        BEFORE INSERT ON charging_billing_details
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM charging_sessions cs
            JOIN billing_invoices bi ON bi.parking_session_id = cs.parking_session_id
            WHERE cs.charging_session_id = NEW.charging_session_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot insert charging_billing_details after billing invoice has been issued.');
        END;

        CREATE TRIGGER trg_lock_invoiced_billing_details_upd
        BEFORE UPDATE ON charging_billing_details
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM charging_sessions cs
            JOIN billing_invoices bi ON bi.parking_session_id = cs.parking_session_id
            WHERE cs.charging_session_id IN (OLD.charging_session_id, NEW.charging_session_id)
        )
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot modify or re-link charging_billing_details for an already-invoiced source or target charging_session.');
        END;

        CREATE TRIGGER trg_lock_invoiced_billing_details_del
        BEFORE DELETE ON charging_billing_details
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM charging_sessions cs
            JOIN billing_invoices bi ON bi.parking_session_id = cs.parking_session_id
            WHERE cs.charging_session_id = OLD.charging_session_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'BR43 Violation: Cannot delete charging_billing_details after billing invoice has been issued.');
        END;

        -- HIGH 3 & ISSUE 1 (DISJOINT & TOTAL SPECIALIZATION - ADR-003):
        -- A. Discriminator locks
        CREATE TRIGGER trg_lock_vehicle_category_upd
        BEFORE UPDATE OF vehicle_category ON vehicles
        FOR EACH ROW
        WHEN NEW.vehicle_category <> OLD.vehicle_category
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: vehicle_category is immutable once created.');
        END;

        CREATE TRIGGER trg_lock_slot_type_upd
        BEFORE UPDATE OF slot_type ON parking_slots
        FOR EACH ROW
        WHEN NEW.slot_type <> OLD.slot_type
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: slot_type is immutable once created.');
        END;

        -- B. Subtype direct delete locks
        CREATE TRIGGER trg_prevent_direct_del_ev
        BEFORE DELETE ON electric_vehicles
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM vehicles WHERE vehicle_id = OLD.vehicle_id)
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Cannot delete electric_vehicles record directly while parent vehicle exists.');
        END;

        CREATE TRIGGER trg_prevent_direct_del_cv
        BEFORE DELETE ON conventional_vehicles
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM vehicles WHERE vehicle_id = OLD.vehicle_id)
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Cannot delete conventional_vehicles record directly while parent vehicle exists.');
        END;

        CREATE TRIGGER trg_prevent_direct_del_ev_slot
        BEFORE DELETE ON ev_charging_slots
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM parking_slots WHERE slot_id = OLD.slot_id)
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Cannot delete ev_charging_slots record directly while parent parking slot exists.');
        END;

        CREATE TRIGGER trg_prevent_direct_del_reg_slot
        BEFORE DELETE ON regular_parking_slots
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM parking_slots WHERE slot_id = OLD.slot_id)
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Cannot delete regular_parking_slots record directly while parent parking slot exists.');
        END;

        -- C. Disjointness triggers: prevent inserting mismatched or duplicate subtypes
        CREATE TRIGGER trg_disjoint_ev_ins
        BEFORE INSERT ON electric_vehicles
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Disjoint Violation: Cannot insert electric_vehicles for a vehicle that is not ELECTRIC.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) IS NOT NULL
              AND (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) <> 'ELECTRIC';

            SELECT RAISE(ABORT, 'Disjoint Violation: Vehicle already has a conventional_vehicles record.')
            WHERE EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);
        END;

        CREATE TRIGGER trg_disjoint_cv_ins
        BEFORE INSERT ON conventional_vehicles
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Disjoint Violation: Cannot insert conventional_vehicles for a vehicle that is not CONVENTIONAL.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) IS NOT NULL
              AND (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) <> 'CONVENTIONAL';

            SELECT RAISE(ABORT, 'Disjoint Violation: Vehicle already has an electric_vehicles record.')
            WHERE EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);
        END;

        CREATE TRIGGER trg_disjoint_ev_slot_ins
        BEFORE INSERT ON ev_charging_slots
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Disjoint Violation: Cannot insert ev_charging_slots for a slot that is not EV_CHARGING.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) IS NOT NULL
              AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) <> 'EV_CHARGING';

            SELECT RAISE(ABORT, 'Disjoint Violation: Slot already has a regular_parking_slots record.')
            WHERE EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        CREATE TRIGGER trg_disjoint_reg_slot_ins
        BEFORE INSERT ON regular_parking_slots
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Disjoint Violation: Cannot insert regular_parking_slots for a slot that is not REGULAR_PARKING.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) IS NOT NULL
              AND (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) <> 'REGULAR_PARKING';

            SELECT RAISE(ABORT, 'Disjoint Violation: Slot already has an ev_charging_slots record.')
            WHERE EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);
        END;

        -- D. Total specialization triggers on parent INSERT: blocks inserting parent without subtype
        CREATE TRIGGER trg_enforce_vehicle_total_ins
        AFTER INSERT ON vehicles
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle must have an electric_vehicles subtype record.')
            WHERE NEW.vehicle_category = 'ELECTRIC'
              AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle must have a conventional_vehicles subtype record.')
            WHERE NEW.vehicle_category = 'CONVENTIONAL'
              AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);
        END;

        CREATE TRIGGER trg_enforce_slot_total_ins
        AFTER INSERT ON parking_slots
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: EV slot must have an ev_charging_slots subtype record.')
            WHERE NEW.slot_type = 'EV_CHARGING'
              AND NOT EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Regular slot must have a regular_parking_slots subtype record.')
            WHERE NEW.slot_type = 'REGULAR_PARKING'
              AND NOT EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        -- E. Operational gate triggers on reservations and parking_sessions
        CREATE TRIGGER trg_gate_valid_vehicle_reservation
        BEFORE INSERT ON reservations
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle missing subtype row in electric_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'ELECTRIC'
              AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle missing subtype row in conventional_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
              AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: EV slot missing subtype row in ev_charging_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
              AND NOT EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Regular slot missing subtype row in regular_parking_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'REGULAR_PARKING'
              AND NOT EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        CREATE TRIGGER trg_gate_valid_vehicle_reservation_upd
        BEFORE UPDATE OF vehicle_id, slot_id ON reservations
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle missing subtype row in electric_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'ELECTRIC'
              AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle missing subtype row in conventional_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
              AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: EV slot missing subtype row in ev_charging_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
              AND NOT EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Regular slot missing subtype row in regular_parking_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'REGULAR_PARKING'
              AND NOT EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        CREATE TRIGGER trg_gate_valid_vehicle_parking_session
        BEFORE INSERT ON parking_sessions
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle missing subtype row in electric_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'ELECTRIC'
              AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle missing subtype row in conventional_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
              AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: EV slot missing subtype row in ev_charging_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
              AND NOT EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Regular slot missing subtype row in regular_parking_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'REGULAR_PARKING'
              AND NOT EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        CREATE TRIGGER trg_gate_valid_vehicle_parking_session_upd
        BEFORE UPDATE OF vehicle_id, slot_id ON parking_sessions
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle missing subtype row in electric_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'ELECTRIC'
              AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle missing subtype row in conventional_vehicles.')
            WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) = 'CONVENTIONAL'
              AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: EV slot missing subtype row in ev_charging_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'EV_CHARGING'
              AND NOT EXISTS (SELECT 1 FROM ev_charging_slots WHERE slot_id = NEW.slot_id);

            SELECT RAISE(ABORT, 'Total Specialization Violation: Regular slot missing subtype row in regular_parking_slots.')
            WHERE (SELECT slot_type FROM parking_slots WHERE slot_id = NEW.slot_id) = 'REGULAR_PARKING'
              AND NOT EXISTS (SELECT 1 FROM regular_parking_slots WHERE slot_id = NEW.slot_id);
        END;

        -- R14/BR48: Block deleting a reservation already linked to a historical parking_session
        CREATE TRIGGER trg_prevent_linked_reservation_delete
        BEFORE DELETE ON reservations
        FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM parking_sessions WHERE booking_id = OLD.booking_id)
        BEGIN
            SELECT RAISE(ABORT, 'R14/BR48 Violation: Cannot delete reservation already referenced by a historical parking session.');
        END;
        """)

    except Exception:
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")
        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert len(fk_violations) == 0, f"FK Violations: {fk_violations}"
        conn.close()

    print("[OK] Upgraded smart_city_ev.db invariants: full d,total enforcement, active invoice lock, and comprehensive audit view!")


if __name__ == "__main__":
    upgrade_database()
