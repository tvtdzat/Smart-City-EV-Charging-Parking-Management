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

