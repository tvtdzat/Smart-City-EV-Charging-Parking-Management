-- =============================================================================
-- SMART CITY EV CHARGING & PARKING MANAGEMENT SYSTEM - MOCK DATA & LAB 2 QUERIES
-- Synchronized with 16-Table Pure BCNF Schema (BR01–BR49 & Lab 01 / Lab 02)
-- =============================================================================

BEGIN;
SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh';

-- 1. USERS (Overlapping Specialization: Drivers, Operators, or Both + Admin Flag)
INSERT INTO users (user_id, email, phone_number, full_name, password_hash, is_system_admin, account_status) VALUES
('USR-00001', 'an.nguyen@gmail.com', '+84901112233', 'Nguyen Van An', '$2b$12$hash1', FALSE, 'ACTIVE'),
('USR-00002', 'binh.tran@evcity.vn', '+84902223344', 'Tran Thanh Binh', '$2b$12$hash2', FALSE, 'ACTIVE'), -- Both Operator AND EV Driver (R01, R02)
('USR-00003', 'cuong.le@yahoo.com', '+84903334455', 'Le Hoang Cuong', '$2b$12$hash3', FALSE, 'ACTIVE'),
('USR-00004', 'dung.pham@evcity.vn', '+84904445566', 'Pham Thi Dung', '$2b$12$hash4', TRUE, 'ACTIVE'),  -- System Admin & Operator (BR03)
('USR-00005', 'em.hoang@outlook.com', '+84905556677', 'Hoang Minh Em', '$2b$12$hash5', FALSE, 'ACTIVE');

-- 2. EV DRIVERS (USR-00002 is both an Operator and an EV Driver)
INSERT INTO ev_drivers (user_id, driver_license_no, rfid_card_uid, wallet_balance, membership_tier) VALUES
('USR-00001', '790123456789', 'RFID-AA11BB22', 1500000.00, 'GOLD'),
('USR-00002', '790222333444', 'RFID-EE55FF66', 850000.00, 'SILVER'),
('USR-00003', '790987654321', 'RFID-CC33DD44', 500000.00, 'STANDARD'),
('USR-00005', '790555666777', NULL, 200000.00, 'PLATINUM');

-- 3. STATION OPERATORS
INSERT INTO station_operators (user_id, employee_id, certification_level, assigned_zone, emergency_contact) VALUES
('USR-00002', 'EMP-SG-001', 'LEVEL_2_HVAC_DC', 'District 1 - Central', '+84909998877'),
('USR-00004', 'EMP-SG-002', 'MASTER_TECHNICIAN', 'Thu Duc City - HiTech', '+84908887766');

-- 4. VEHICLES (Disjoint Total: ELECTRIC vs CONVENTIONAL)
INSERT INTO vehicles (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category) VALUES
('VEH-00001', 'USR-00001', '51K-888.88', 'VinFast', 'VF 8 Plus', 'ELECTRIC'),
('VEH-00002', 'USR-00002', '51K-999.99', 'Hyundai', 'Ioniq 5', 'ELECTRIC'),
('VEH-00003', 'USR-00003', '51G-123.45', 'Mazda', 'CX-5', 'CONVENTIONAL'),
('VEH-00004', 'USR-00005', '51K-777.77', 'Tesla', 'Model Y', 'ELECTRIC');

-- 5. ELECTRIC VEHICLES
INSERT INTO electric_vehicles (vehicle_id, battery_capacity_kwh, max_ac_charge_kw, max_dc_charge_kw, connector_port_type) VALUES
('VEH-00001', 87.70, 11.00, 150.00, 'CCS2'),
('VEH-00002', 72.60, 11.00, 220.00, 'CCS2'),
('VEH-00004', 75.00, 11.00, 250.00, 'CCS2');

-- 6. CONVENTIONAL VEHICLES
INSERT INTO conventional_vehicles (vehicle_id, fuel_type, engine_displacement_cc) VALUES
('VEH-00003', 'GASOLINE', 1998);

-- 7. CHARGING STATIONS (BR13: Created as OFFLINE first; STA-00001 & STA-00002 transition to ONLINE after slots are inserted)
INSERT INTO charging_stations (station_id, station_name, street_address, district, city, latitude, longitude, operational_status) VALUES
('STA-00001', 'Saigon Centre Smart Hub', '65 Le Loi, Ben Nghe', 'District 1', 'Ho Chi Minh City', 10.7731234, 106.7012345, 'OFFLINE'),
('STA-00002', 'Sala Thu Thiem Eco Station', '10 Mai Chi Tho, An Loi Dong', 'Thu Duc City', 'Ho Chi Minh City', 10.7719876, 106.7223456, 'OFFLINE'),
('STA-00003', 'Phu My Hung Future Hub', '801 Nguyen Van Linh, Tan Phu', 'District 7', 'Ho Chi Minh City', 10.7295000, 106.7218000, 'OFFLINE');

-- 8. TARIFF PLANS (Half-open intervals [start_hour, end_hour), Immutable once used - BR23–BR26)
INSERT INTO tariff_plans (tariff_id, station_id, time_block_type, day_type, start_hour, end_hour, rate_per_kwh, pure_parking_rate_per_hour, idle_penalty_per_min, grace_period_minutes, effective_from, effective_to) VALUES
('TAR-00001', 'STA-00001', 'OFF_PEAK_HOURS', 'WEEKDAY', '00:00:00', '06:00:00', 2500.00, 20000.00, 500.00, 30, '2025-01-01', '2025-12-31'),
('TAR-00002', 'STA-00001', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '17:00:00', 3500.00, 30000.00, 1000.00, 15, '2025-01-01', '2025-12-31'),
('TAR-00003', 'STA-00001', 'PEAK_HOURS',     'WEEKDAY', '17:00:00', '22:00:00', 4500.00, 50000.00, 2000.00, 10, '2025-01-01', '2025-12-31'),
('TAR-00004', 'STA-00002', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '22:00:00', 3200.00, 25000.00, 1000.00, 15, '2025-01-01', '2025-12-31');

-- Cover both demo stations and the 2026-01-01 holiday fixture without changing the original tariffs.
WITH bands(station_id, block, start_hour, end_hour, rate, parking, idle, grace, fills_2025_gap) AS (
    VALUES
    ('STA-00001', 'OFF_PEAK_HOURS', TIME '00:00', TIME '06:00', 2500, 20000, 500, 30, FALSE),
    ('STA-00001', 'NORMAL_HOURS', TIME '06:00', TIME '17:00', 3500, 30000, 1000, 15, FALSE),
    ('STA-00001', 'PEAK_HOURS', TIME '17:00', TIME '22:00', 4500, 50000, 2000, 10, FALSE),
    ('STA-00001', 'OFF_PEAK_HOURS', TIME '22:00', TIME '24:00', 2500, 20000, 500, 30, TRUE),
    ('STA-00002', 'OFF_PEAK_HOURS', TIME '00:00', TIME '06:00', 2500, 20000, 500, 30, TRUE),
    ('STA-00002', 'NORMAL_HOURS', TIME '06:00', TIME '22:00', 3200, 25000, 1000, 15, FALSE),
    ('STA-00002', 'OFF_PEAK_HOURS', TIME '22:00', TIME '24:00', 2500, 20000, 500, 30, TRUE)
), calendar(day_type, first_day, last_day) AS (
    VALUES ('WEEKDAY', DATE '2026-01-01', DATE '2099-12-31'),
           ('WEEKEND', DATE '2025-01-01', DATE '2099-12-31'),
           ('PUBLIC_HOLIDAY', DATE '2026-01-01', DATE '2026-01-01')
)
INSERT INTO tariff_plans (tariff_id, station_id, time_block_type, day_type, start_hour, end_hour,
    rate_per_kwh, pure_parking_rate_per_hour, idle_penalty_per_min, grace_period_minutes, effective_from, effective_to)
SELECT 'TAR-DEMO-' || row_number() OVER (ORDER BY station_id, day_type, start_hour),
    station_id, block, day_type, start_hour, end_hour, rate, parking, idle, grace,
    CASE WHEN day_type = 'WEEKDAY' AND fills_2025_gap THEN DATE '2025-01-01' ELSE first_day END, last_day
FROM bands CROSS JOIN calendar;

-- 9. PARKING SLOTS (BR15: Individual base_hourly_rate per physical bay)
INSERT INTO parking_slots (slot_id, station_id, slot_number, floor_level, slot_type, ground_sensor_status, base_hourly_rate) VALUES
('SLT-00001', 'STA-00001', 'A-01', 'B1', 'EV_CHARGING', 'FREE', 15000.00),
('SLT-00002', 'STA-00001', 'A-02', 'B1', 'EV_CHARGING', 'OCCUPIED', 15000.00),
('SLT-00003', 'STA-00001', 'B-01', 'B2', 'REGULAR_PARKING', 'FREE', 10000.00),
('SLT-00004', 'STA-00002', 'C-01', 'G',  'EV_CHARGING', 'FREE', 12000.00);

-- 10. EV CHARGING SLOTS
INSERT INTO ev_charging_slots (slot_id, charger_serial_no, connector_type, max_power_kw, charger_tier, plug_pilot_signal) VALUES
('SLT-00001', 'SN-ABB-150-001', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'UNPLUGGED'),
('SLT-00002', 'SN-ABB-150-002', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'PLUGGED_CHARGING'),
('SLT-00004', 'SN-SCH-022-001', 'TYPE_2', 22.00, 'AC_LEVEL_2', 'UNPLUGGED');

-- 11. REGULAR PARKING SLOTS
INSERT INTO regular_parking_slots (slot_id, is_covered, size_classification, has_disabled_access) VALUES
('SLT-00003', TRUE, 'LARGE_SUV', TRUE);

-- Transition stations with >= 1 slot to ONLINE (BR13)
UPDATE charging_stations SET operational_status = 'ONLINE' WHERE station_id IN ('STA-00001', 'STA-00002');

-- 12. RESERVATIONS (Clean BCNF: user_id omitted, vehicle_id determines owner)
INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, actual_checkin, actual_checkout, booking_status) VALUES
('RSV-00001', 'SLT-00001', 'VEH-00001', '2025-03-10 16:00:00+07', '2025-03-10 18:00:00+07', '2025-03-10 16:02:00+07', '2025-03-10 18:00:00+07', 'COMPLETED'),
('RSV-00002', 'SLT-00002', 'VEH-00002', '2025-03-11 09:00:00+07', '2025-03-11 11:30:00+07', '2025-03-11 09:05:00+07', '2025-03-11 11:30:00+07', 'COMPLETED'),
('RSV-00003', 'SLT-00003', 'VEH-00003', '2025-03-12 14:00:00+07', '2025-03-12 16:00:00+07', NULL, NULL, 'CONFIRMED');

-- 13. PARKING SESSIONS (BR42)
-- PKS-00001: 3 min at 30,000/hour before charging, 10 min at 50,000/hour after unplugging.
-- PKS-00002: 5 min at 30,000/hour before charging and 5 min after unplugging.
-- PKS-00003: only parks for one hour in the 30,000/hour block.
INSERT INTO parking_sessions (parking_session_id, slot_id, vehicle_id, booking_id, entry_time, exit_time, session_type, parking_fee) VALUES
('PKS-00001', 'SLT-00001', 'VEH-00001', 'RSV-00001', '2025-03-10 16:02:00+07', '2025-03-10 18:00:00+07', 'PARKING_AND_CHARGING', 9833.33),
('PKS-00002', 'SLT-00002', 'VEH-00002', 'RSV-00002', '2025-03-11 09:05:00+07', '2025-03-11 11:30:00+07', 'PARKING_AND_CHARGING', 5000.00),
('PKS-00003', 'SLT-00001', 'VEH-00004', NULL,        '2025-03-11 13:00:00+07', '2025-03-11 14:00:00+07', 'PARKING_ONLY', 30000.00);

-- 14. CHARGING SESSIONS
INSERT INTO charging_sessions (charging_session_id, parking_session_id, plug_connected_at, plug_disconnected_at, charging_started_at, charging_completed_at, meter_start_kwh, meter_end_kwh, start_soc_pct, end_soc_pct, idle_penalty_fee, charging_status) VALUES
('CHG-00001', 'PKS-00001', '2025-03-10 16:05:00+07', '2025-03-10 17:50:00+07', '2025-03-10 16:05:00+07', '2025-03-10 17:50:00+07', 1000.00, 1040.20, 20, 80, 0.00, 'UNPLUGGED'),
('CHG-00002', 'PKS-00002', '2025-03-11 09:10:00+07', '2025-03-11 11:25:00+07', '2025-03-11 09:10:00+07', '2025-03-11 10:40:00+07', 2500.00, 2549.28, 15, 100, 30000.00, 'OVERSTAY_IDLE');

-- 15. CHARGING BILLING DETAILS (BR40: No applied_rate_per_kwh column; historical rate referenced from immutable tariff_id)
-- CHG-00001 crosses 17:00 boundary: 18.50 kWh * 3500 (TAR-00002) = 64750 VND; 21.70 kWh * 4500 (TAR-00003) = 97650 VND => Total Energy = 162400 VND
INSERT INTO charging_billing_details (detail_id, charging_session_id, tariff_id, period_start, period_end, energy_kwh) VALUES
('CBD-00001', 'CHG-00001', 'TAR-00002', '2025-03-10 16:05:00+07', '2025-03-10 17:00:00+07', 18.50),
('CBD-00002', 'CHG-00001', 'TAR-00003', '2025-03-10 17:00:00+07', '2025-03-10 17:50:00+07', 21.70),
('CBD-00003', 'CHG-00002', 'TAR-00002', '2025-03-11 09:10:00+07', '2025-03-11 10:40:00+07', 49.28);

-- 16. BILLING INVOICES (BR43: settled_total snapshot captured at issued_at)
-- INV-00001: Energy 162,400 + Parking 9,833.33 + Idle 0 + VAT 17,223.33 = 189,456.66 VND
-- INV-00002: Energy 172,480 + Parking 5,000 + Idle 30,000 + VAT 20,748 = 228,228.00 VND
-- INV-00003: Energy 0 + Parking 30,000 + Idle 0 + VAT 3,000 = 33,000.00 VND
INSERT INTO billing_invoices (invoice_id, parking_session_id, payment_status, payment_gateway, issued_at, paid_at, settled_total) VALUES
('INV-00001', 'PKS-00001', 'PAID', 'WALLET',     '2025-03-10 18:00:05+07', '2025-03-10 18:00:10+07', 189456.66),
('INV-00002', 'PKS-00002', 'PAID', 'VNPAY',      '2025-03-11 11:30:05+07', '2025-03-11 11:31:00+07', 228228.00),
('INV-00003', 'PKS-00003', 'UNPAID', 'MOMO',     '2025-03-11 14:00:05+07', NULL,                     33000.00);

COMMIT;

-- =============================================================================
-- LAB 2 PART A: ANALYTICAL & VERIFICATION QUERIES (Q&A SESSION PREPARATION)
-- =============================================================================

-- Query 1: Reconcile Atomic Invoice Snapshot (settled_total) against Projection View v_billing_invoices_summary (BR41–BR44)
SELECT 
    invoice_id,
    parking_session_id,
    energy_charge,
    parking_charge,
    idle_penalty_charge,
    vat_amount,
    total_payable,
    settled_total,
    (settled_total - total_payable) AS reconciliation_diff,
    payment_status
FROM v_billing_invoices_summary
WHERE invoice_id IS NOT NULL
ORDER BY invoice_id;

-- Query 2: Verify Multi-Segment ToU Billing Decomposition (BR40)
SELECT 
    detail_id,
    charging_session_id,
    tariff_id,
    energy_kwh,
    rate_per_kwh,
    amount
FROM v_charging_billing_details_amount
ORDER BY detail_id;

-- Query 3: Station Utilization & Conditional Participation Audit (BR13: ONLINE >= 1 slot, OFFLINE >= 0 slots)
SELECT 
    cs.station_id,
    cs.station_name,
    cs.operational_status,
    COUNT(ps.slot_id) AS total_slots,
    SUM(CASE WHEN ps.slot_type = 'EV_CHARGING' THEN 1 ELSE 0 END) AS ev_slots,
    SUM(CASE WHEN ps.slot_type = 'REGULAR_PARKING' THEN 1 ELSE 0 END) AS regular_slots
FROM charging_stations cs
LEFT JOIN parking_slots ps ON cs.station_id = ps.station_id
GROUP BY cs.station_id, cs.station_name, cs.operational_status
ORDER BY cs.station_id;
