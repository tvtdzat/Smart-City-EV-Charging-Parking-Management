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

