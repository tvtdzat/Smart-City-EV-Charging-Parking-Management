-- =============================================================================
-- PHASE 3 DELIVERABLE: 12 COMPLEX SQL QUERIES (JOINS, SUBQUERIES, CTEs, AGGREGATIONS)
-- Course: INT1313 Databases - Milestone Project Phase 3 (30%) & Individual Defense (15%)
-- Divided equally across the 3 team members for Live SQL Defense:
--   * Queries Q01 - Q04: Trần Văn Tiến Đạt (n24dece062)
--   * Queries Q05 - Q08: Phạm Khánh Duy (n24dece066)
--   * Queries Q09 - Q12: Nguyễn Khắc An (n24dece053)
-- Compatible with both PostgreSQL 15+ and SQLite 3.35+
-- =============================================================================

-- =================================================================------------
-- PART 1: TRẦN VĂN TIẾN ĐẠT (n24dece062) - QUERIES Q01 TO Q04
-- =================================================================------------

-- [Q01 - Multi-Table JOIN + Aggregation + HAVING]
-- Business Question: Find all EV drivers who have spent more than 100,000 VND in paid (PAID) settled invoices,
-- showing their membership tier, wallet balance, total paid sessions, total kWh charged, and total paid amount.
SELECT 
    u.user_id,
    u.full_name,
    ed.membership_tier,
    ed.wallet_balance,
    COUNT(DISTINCT ps.parking_session_id) AS total_sessions,
    COALESCE(SUM(cs.meter_end_kwh - cs.meter_start_kwh), 0.00) AS total_energy_kwh,
    SUM(bi.settled_total) AS total_spent_vnd
FROM users u
JOIN ev_drivers ed ON u.user_id = ed.user_id
JOIN vehicles v ON u.user_id = v.owner_user_id
JOIN parking_sessions ps ON v.vehicle_id = ps.vehicle_id
JOIN billing_invoices bi ON ps.parking_session_id = bi.parking_session_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
WHERE bi.payment_status = 'PAID'
GROUP BY u.user_id, u.full_name, ed.membership_tier, ed.wallet_balance
HAVING SUM(bi.settled_total) > 100000.00
ORDER BY total_spent_vnd DESC;

-- [Q02 - Correlated Subquery + Anti-Squatting / Non-Charging EV Audit (BR39)]
-- Business Question: Identify parking sessions at EV_CHARGING slots where an electric vehicle parked
-- without ever plugging in (no corresponding charging_session), along with the owner's name and pure parking fee charged.
SELECT 
    ps.parking_session_id,
    u.full_name AS driver_name,
    v.license_plate,
    v.brand || ' ' || v.model AS vehicle_name,
    sl.station_id,
    sl.slot_number,
    ps.entry_time,
    ps.exit_time,
    ps.parking_fee AS anti_squatting_parking_fee_vnd
FROM parking_sessions ps
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
JOIN parking_slots sl ON ps.slot_id = sl.slot_id
WHERE sl.slot_type = 'EV_CHARGING'
  AND NOT EXISTS (
      SELECT 1 
      FROM charging_sessions cs 
      WHERE cs.parking_session_id = ps.parking_session_id
  )
ORDER BY ps.parking_fee DESC;

-- [Q03 - Common Table Expression (CTE) + Multi-Segment ToU Billing Audit (BR40)]
-- Business Question: Find charging sessions that spanned across multiple Time-of-Use (ToU) tariff blocks
-- (e.g., crossing from NORMAL_HOURS to PEAK_HOURS at 17:00), showing segment count, total kWh, and weighted average rate.
WITH session_segments AS (
    SELECT 
        cbd.charging_session_id,
        COUNT(cbd.detail_id) AS segment_count,
        SUM(cbd.energy_kwh) AS total_segment_kwh,
        SUM(ROUND(cbd.energy_kwh * tp.rate_per_kwh, 2)) AS total_energy_cost_vnd,
        ROUND(SUM(cbd.energy_kwh * tp.rate_per_kwh) / NULLIF(SUM(cbd.energy_kwh), 0), 2) AS weighted_avg_rate_vnd
    FROM charging_billing_details cbd
    JOIN tariff_plans tp ON cbd.tariff_id = tp.tariff_id
    GROUP BY cbd.charging_session_id
)
SELECT 
    ss.charging_session_id,
    ps.parking_session_id,
    v.license_plate,
    ss.segment_count,
    ss.total_segment_kwh,
    ss.weighted_avg_rate_vnd,
    ss.total_energy_cost_vnd
FROM session_segments ss
JOIN charging_sessions cs ON ss.charging_session_id = cs.charging_session_id
JOIN parking_sessions ps ON cs.parking_session_id = ps.parking_session_id
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
WHERE ss.segment_count > 1
ORDER BY ss.segment_count DESC, ss.total_energy_cost_vnd DESC;

-- [Q04 - Overlapping Specialization Query (R01 & R02)]
-- Business Question: Retrieve users who simultaneously hold BOTH roles (EV Driver AND Station Operator),
-- displaying their driver license, RFID card, wallet balance, operator employee ID, certification, and assigned zone.
SELECT 
    u.user_id,
    u.full_name,
    u.email,
    ed.driver_license_no,
    ed.rfid_card_uid,
    ed.wallet_balance,
    so.employee_id,
    so.certification_level,
    so.assigned_zone
FROM users u
INNER JOIN ev_drivers ed ON u.user_id = ed.user_id
INNER JOIN station_operators so ON u.user_id = so.user_id
ORDER BY u.user_id;

-- =================================================================------------
-- PART 2: PHẠM KHÁNH DUY (n24dece066) - QUERIES Q05 TO Q08
-- =================================================================------------

-- [Q05 - LEFT JOIN + Conditional Aggregation + BR13 Station Capacity Audit]
-- Business Question: Generate a complete infrastructure report for all stations (including OFFLINE stations with 0 slots),
-- showing total bays, EV charging bays, regular bays, currently free bays, and total revenue generated per station.
SELECT 
    st.station_id,
    st.station_name,
    st.district,
    st.operational_status,
    COUNT(DISTINCT sl.slot_id) AS total_slots,
    COUNT(DISTINCT CASE WHEN sl.slot_type = 'EV_CHARGING' THEN sl.slot_id END) AS ev_slots,
    COUNT(DISTINCT CASE WHEN sl.slot_type = 'REGULAR_PARKING' THEN sl.slot_id END) AS regular_slots,
    COUNT(DISTINCT CASE WHEN sl.ground_sensor_status = 'FREE' THEN sl.slot_id END) AS available_free_slots,
    COALESCE(SUM(bi.settled_total), 0.00) AS station_settled_revenue_vnd
FROM charging_stations st
LEFT JOIN parking_slots sl ON st.station_id = sl.station_id
LEFT JOIN parking_sessions ps ON sl.slot_id = ps.slot_id
LEFT JOIN billing_invoices bi ON ps.parking_session_id = bi.parking_session_id
GROUP BY st.station_id, st.station_name, st.district, st.operational_status
ORDER BY station_settled_revenue_vnd DESC, st.station_id ASC;

-- [Q06 - Subquery in WHERE + Post-Charge Idle Overstay Penalty Analysis (BR36-BR38)]
-- Business Question: Find all charging sessions that incurred an overstay idle penalty higher than the average
-- idle penalty across all charging sessions, displaying the plug disconnect delay and applied grace period.
SELECT 
    cs.charging_session_id,
    u.full_name AS customer_name,
    v.license_plate,
    cs.charging_completed_at,
    cs.plug_disconnected_at,
    ROUND(EXTRACT(EPOCH FROM (cs.plug_disconnected_at - cs.charging_completed_at)) / 60, 2)
        AS disconnect_delay_minutes,
    CASE WHEN cs.end_soc_pct = 100 THEN tariff.grace_period_minutes ELSE 10 END AS applied_grace_minutes,
    cs.start_soc_pct,
    cs.end_soc_pct,
    cs.idle_penalty_fee,
    cs.charging_status
FROM charging_sessions cs
JOIN parking_sessions ps ON cs.parking_session_id = ps.parking_session_id
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
JOIN parking_slots sl ON sl.slot_id = ps.slot_id
LEFT JOIN LATERAL fn_tariff_at(sl.station_id, cs.charging_completed_at) tariff ON TRUE
WHERE cs.idle_penalty_fee > (
    SELECT AVG(idle_penalty_fee) FROM charging_sessions
)
ORDER BY cs.idle_penalty_fee DESC;

-- [Q07 - Window Function (RANK / DENSE_RANK) + Revenue Share Percentage]
-- Business Question: Rank all EV charging slots by total energy delivered (kWh) and compute each slot's
-- percentage contribution to total system energy delivery.
SELECT 
    sl.slot_id,
    st.station_name,
    sl.slot_number,
    ecs.charger_serial_no,
    ecs.charger_tier,
    ecs.max_power_kw,
    COALESCE(SUM(cbd.energy_kwh), 0.00) AS slot_total_kwh,
    COALESCE(ROUND(100 * SUM(cbd.energy_kwh) / NULLIF(SUM(SUM(cbd.energy_kwh)) OVER (), 0), 2), 0)
        AS pct_system_energy,
    RANK() OVER (ORDER BY COALESCE(SUM(cbd.energy_kwh), 0.00) DESC) AS energy_delivery_rank
FROM ev_charging_slots ecs
JOIN parking_slots sl ON ecs.slot_id = sl.slot_id
JOIN charging_stations st ON sl.station_id = st.station_id
LEFT JOIN parking_sessions ps ON sl.slot_id = ps.slot_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
LEFT JOIN charging_billing_details cbd ON cs.charging_session_id = cbd.charging_session_id
GROUP BY sl.slot_id, st.station_name, sl.slot_number, ecs.charger_serial_no, ecs.charger_tier, ecs.max_power_kw
ORDER BY energy_delivery_rank ASC;

-- [Q08 - Immutable Tariff Version Audit (BR25 & BR40)]
-- Business Question: Classify all tariff plans into 'LOCKED_IMMUTABLE' (used for occupancy or energy)
-- vs 'EDITABLE_UNUSED', showing how many billing segments and total VND each tariff version has billed.
SELECT 
    tp.tariff_id,
    tp.station_id,
    tp.time_block_type,
    tp.start_hour || ' - ' || tp.end_hour AS time_window,
    tp.rate_per_kwh,
    CASE 
        WHEN tp.occupancy_used OR COUNT(cbd.detail_id) > 0 THEN 'LOCKED_IMMUTABLE (BR25)'
        ELSE 'EDITABLE_UNUSED'
    END AS immutability_status,
    COUNT(cbd.detail_id) AS referenced_segment_count,
    COALESCE(SUM(ROUND(cbd.energy_kwh * tp.rate_per_kwh, 2)), 0.00) AS total_billed_vnd
FROM tariff_plans tp
LEFT JOIN charging_billing_details cbd ON tp.tariff_id = cbd.tariff_id
GROUP BY tp.tariff_id, tp.station_id, tp.time_block_type, tp.start_hour, tp.end_hour, tp.rate_per_kwh
ORDER BY referenced_segment_count DESC, tp.tariff_id ASC;

-- =================================================================------------
-- PART 3: NGUYỄN KHẮC AN (n24dece053) - QUERIES Q09 TO Q12
-- =================================================================------------

-- [Q09 - Full Invoice Snapshot vs BCNF View Reconciliation (BR41-BR44)]
-- Business Question: Reconcile every issued invoice by comparing the atomic snapshot column (settled_total)
-- against the dynamically computed BCNF Projection View (v_billing_invoices_summary), verifying zero discrepancy.
SELECT 
    v.invoice_id,
    v.parking_session_id,
    u.full_name AS customer_name,
    v.energy_charge,
    v.parking_charge,
    v.idle_penalty_charge,
    v.vat_amount,
    v.total_payable AS view_computed_total,
    v.settled_total AS snapshot_settled_total,
    (v.settled_total - v.total_payable) AS audit_discrepancy_vnd,
    v.payment_status,
    v.payment_gateway
FROM v_billing_invoices_summary v
JOIN parking_sessions ps ON v.parking_session_id = ps.parking_session_id
JOIN vehicles veh ON ps.vehicle_id = veh.vehicle_id
JOIN users u ON veh.owner_user_id = u.user_id
WHERE v.invoice_id IS NOT NULL
ORDER BY v.invoice_id;

-- [Q10 - Reservation Fulfillment & Check-In Punctuality Audit (R14)]
-- Business Question: Analyze advance reservations alongside their linked parking sessions (1:0..1 via booking_id),
-- categorizing each booking by fulfillment status and whether a charging session occurred.
SELECT 
    r.booking_id,
    u.full_name AS owner_name,
    v.license_plate,
    v.vehicle_category,
    sl.slot_number,
    sl.slot_type,
    r.scheduled_start,
    r.actual_checkin,
    r.booking_status,
    ps.parking_session_id,
    COALESCE(ps.session_type, 'NO_SESSION_YET') AS resulting_session_type
FROM reservations r
JOIN vehicles v ON r.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
JOIN parking_slots sl ON r.slot_id = sl.slot_id
LEFT JOIN parking_sessions ps ON r.booking_id = ps.booking_id
ORDER BY r.scheduled_start ASC;

-- [Q11 - Disjoint Vehicle Hierarchy & Battery Charging Efficiency (R04, R05)]
-- Business Question: Compare all registered vehicles across both disjoint subtypes (ELECTRIC vs CONVENTIONAL),
-- displaying battery capacity and average charged kWh per session for EVs, or fuel type and engine cc for ICE vehicles.
SELECT 
    v.vehicle_id,
    v.license_plate,
    v.brand || ' ' || v.model AS vehicle_model,
    v.vehicle_category,
    COALESCE(CAST(ev.battery_capacity_kwh AS TEXT) || ' kWh (' || ev.connector_port_type || ')',
             cv.fuel_type || ' (' || CAST(cv.engine_displacement_cc AS TEXT) || ' cc)') AS technical_spec,
    COUNT(DISTINCT ps.parking_session_id) AS total_parking_visits,
    COUNT(DISTINCT cs.charging_session_id) AS total_charging_sessions,
    CASE WHEN v.vehicle_category = 'ELECTRIC'
         THEN ROUND(AVG(cs.meter_end_kwh - cs.meter_start_kwh), 2)
    END AS avg_charged_kwh_per_session
FROM vehicles v
LEFT JOIN electric_vehicles ev ON v.vehicle_id = ev.vehicle_id
LEFT JOIN conventional_vehicles cv ON v.vehicle_id = cv.vehicle_id
LEFT JOIN parking_sessions ps ON v.vehicle_id = ps.vehicle_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
GROUP BY v.vehicle_id, v.license_plate, v.brand, v.model, v.vehicle_category,
         ev.battery_capacity_kwh, ev.connector_port_type, cv.fuel_type, cv.engine_displacement_cc
ORDER BY v.vehicle_id;

-- [Q12 - Revenue Breakdown by Payment Gateway & Payment Status (CTE + Aggregation)]
-- Business Question: Summarize financial collection performance across payment gateways (WALLET, VNPAY, MOMO),
-- reporting invoice count, energy revenue, parking revenue, idle penalty revenue, VAT, and paid vs unpaid totals.
WITH gateway_metrics AS (
    SELECT 
        payment_gateway,
        payment_status,
        COUNT(invoice_id) AS invoice_count,
        SUM(energy_charge) AS sum_energy,
        SUM(parking_charge) AS sum_parking,
        SUM(idle_penalty_charge) AS sum_idle,
        SUM(vat_amount) AS sum_vat,
        SUM(settled_total) AS sum_settled
    FROM v_billing_invoices_summary
    WHERE invoice_id IS NOT NULL
    GROUP BY payment_gateway, payment_status
)
SELECT 
    payment_gateway,
    payment_status,
    invoice_count,
    sum_energy,
    sum_parking,
    sum_idle,
    sum_vat,
    sum_settled,
    ROUND(sum_settled * 100.0 / (SELECT SUM(settled_total) FROM billing_invoices), 2) AS pct_of_total_revenue
FROM gateway_metrics
ORDER BY sum_settled DESC;
