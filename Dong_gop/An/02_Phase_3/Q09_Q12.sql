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
