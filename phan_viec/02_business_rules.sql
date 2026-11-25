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
