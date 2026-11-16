SET search_path=ev,public;
-- Q1: available bays, including charger capacity from normalized tier.
SELECT slot_id,station_name,slot_type,connector_type,max_power_kw FROM v_slot_availability WHERE available_now;
-- Q2: a driver's history (JOIN).
SELECT p.parking_session_id,v.license_plate,p.entry_time,p.exit_time,i.total_payable,i.payment_status
FROM parking_sessions p JOIN vehicles v USING(vehicle_id)
LEFT JOIN v_invoice_totals i USING(parking_session_id) WHERE p.user_id='USR-001' ORDER BY p.entry_time DESC;
-- Q3: financial totals, not counting unpaid invoices as revenue.
SELECT s.station_id,s.station_name,count(*) AS invoices,
 coalesce(sum(i.total_payable) FILTER(WHERE i.payment_status='PAID'),0) AS paid_revenue
FROM v_invoice_totals i JOIN parking_sessions p USING(parking_session_id)
JOIN parking_slots b ON b.slot_id=p.slot_id JOIN charging_stations s ON s.station_id=b.station_id
GROUP BY s.station_id,s.station_name;
-- Q4: ranking of stations by delivered kWh (CTE + window function).
WITH usage AS (
 SELECT b.station_id,sum(c.total_energy_kwh) AS kwh
 FROM v_charging_session_metrics c JOIN parking_slots b USING(slot_id) GROUP BY b.station_id
) SELECT *,dense_rank() OVER(ORDER BY kwh DESC) AS energy_rank FROM usage;
-- Q5: conflicting requested interval (NOT EXISTS).
SELECT s.slot_id FROM parking_slots s WHERE NOT EXISTS (
 SELECT 1 FROM reservations r WHERE r.slot_id=s.slot_id
 AND r.booking_status IN ('PENDING','CONFIRMED','CHECKED_IN')
 AND tstzrange(r.scheduled_start,r.scheduled_end,'[)') &&
 tstzrange(CURRENT_TIMESTAMP+interval '1 day',CURRENT_TIMESTAMP+interval '1 day 2 hours','[)'));
-- Q6: unpaid debt per account (HAVING).
SELECT user_id,count(*) AS unpaid_count,sum(total_payable) AS debt
FROM v_invoice_totals WHERE payment_status='UNPAID' GROUP BY user_id HAVING sum(total_payable)>0;
-- Q7: inspect plan; tiny sample data often makes Seq Scan cheaper than Index Scan.
EXPLAIN (ANALYZE,BUFFERS) SELECT * FROM parking_sessions WHERE user_id='USR-001' ORDER BY entry_time DESC;
