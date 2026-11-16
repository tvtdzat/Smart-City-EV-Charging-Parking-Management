SET search_path=ev,public;
CREATE FUNCTION active_driver(p_user text) RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM users u JOIN ev_drivers d USING(user_id) WHERE u.user_id=p_user AND u.account_status='ACTIVE') THEN
 RAISE EXCEPTION 'Active EV driver account required'; END IF; END $$;
CREATE FUNCTION book_slot(p_id text,p_user text,p_slot text,p_vehicle text,p_start timestamptz,p_end timestamptz)
RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$ BEGIN
 PERFORM active_driver(p_user);
 PERFORM 1 FROM parking_slots p JOIN charging_stations s USING(station_id)
 WHERE p.slot_id=p_slot AND s.operational_status='ONLINE' AND p.ground_sensor_status<>'SENSOR_FAULT' FOR UPDATE OF p;
 IF NOT FOUND THEN RAISE EXCEPTION 'Slot unavailable or station offline'; END IF;
 IF p_start<CURRENT_TIMESTAMP THEN RAISE EXCEPTION 'Booking must start in the future'; END IF;
 INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status)
 VALUES(p_id,p_user,p_slot,p_vehicle,p_start,p_end,'CONFIRMED');
END $$;
CREATE FUNCTION arrive(p_id text,p_user text,p_slot text,p_vehicle text,p_booking text DEFAULT NULL,p_at timestamptz DEFAULT CURRENT_TIMESTAMP)
RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$ BEGIN
 PERFORM active_driver(p_user);
 PERFORM 1 FROM parking_slots p JOIN charging_stations s USING(station_id)
 WHERE p.slot_id=p_slot AND s.operational_status='ONLINE' AND p.ground_sensor_status='FREE' FOR UPDATE OF p;
 IF NOT FOUND THEN RAISE EXCEPTION 'Slot occupied/faulty or station offline'; END IF;
 PERFORM expire_no_shows(p_at);
 IF EXISTS(SELECT 1 FROM reservations WHERE slot_id=p_slot AND booking_id IS DISTINCT FROM p_booking
 AND booking_status IN ('PENDING','CONFIRMED','CHECKED_IN') AND p_at>=scheduled_start AND p_at<scheduled_end) THEN
 RAISE EXCEPTION 'Slot reserved by another booking'; END IF;
 INSERT INTO parking_sessions(parking_session_id,slot_id,vehicle_id,user_id,booking_id,entry_time)
 VALUES(p_id,p_slot,p_vehicle,p_user,p_booking,p_at);
 UPDATE parking_slots SET ground_sensor_status='OCCUPIED' WHERE slot_id=p_slot;
 IF p_booking IS NOT NULL THEN UPDATE reservations SET booking_status='CHECKED_IN',actual_checkin=p_at WHERE booking_id=p_booking; END IF;
END $$;
CREATE FUNCTION start_charging(p_id text,p_parking text,p_meter numeric,p_soc integer,p_at timestamptz DEFAULT CURRENT_TIMESTAMP)
RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$ DECLARE p parking_sessions; BEGIN
 SELECT * INTO STRICT p FROM parking_sessions WHERE parking_session_id=p_parking FOR UPDATE;
 IF p.exit_time IS NOT NULL THEN RAISE EXCEPTION 'Parking session already closed'; END IF;
 PERFORM 1 FROM ev_charging_slots WHERE slot_id=p.slot_id AND plug_pilot_signal='UNPLUGGED' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Charger unavailable'; END IF;
 INSERT INTO charging_sessions(charging_session_id,parking_session_id,slot_id,plug_connected_at,charging_started_at,meter_start_kwh,start_soc_pct)
 VALUES(p_id,p_parking,p.slot_id,p_at,p_at,p_meter,p_soc);
 UPDATE parking_sessions SET session_type='PARKING_AND_CHARGING' WHERE parking_session_id=p_parking;
 UPDATE ev_charging_slots SET plug_pilot_signal='PLUGGED_CHARGING' WHERE slot_id=p.slot_id;
END $$;
-- Strict billing: one local calendar date and one tariff window. Split-meter
-- telemetry would be required to bill energy exactly across multiple windows.
CREATE FUNCTION interval_tariff(p_station text,p_start timestamptz,p_end timestamptz,p_holiday boolean DEFAULT false)
RETURNS tariff_plans LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE a timestamp; b timestamp; day_label text; t tariff_plans;
BEGIN
 a:=p_start AT TIME ZONE 'Asia/Ho_Chi_Minh'; b:=p_end AT TIME ZONE 'Asia/Ho_Chi_Minh';
 IF b<a OR a::date<>b::date THEN RAISE EXCEPTION 'Demo billing requires one local date'; END IF;
 day_label:=CASE WHEN p_holiday THEN 'PUBLIC_HOLIDAY' WHEN extract(isodow FROM a)>=6 THEN 'WEEKEND' ELSE 'WEEKDAY' END;
 SELECT * INTO t FROM tariff_plans WHERE station_id=p_station AND day_type=day_label
 AND a::time>=start_hour AND a::time<end_hour AND b::time<=end_hour;
 IF NOT FOUND THEN RAISE EXCEPTION 'No single tariff window covers interval; split-meter billing required'; END IF;
 RETURN t;
END $$;
CREATE FUNCTION finish_charging(p_id text,p_meter numeric,p_soc integer,p_completed timestamptz,p_unplugged timestamptz,p_holiday boolean DEFAULT false)
RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE c charging_sessions; p parking_sessions; t tariff_plans; station text;
BEGIN
 -- Lock parent before child, same order as checkout/payment workflow.
 SELECT x.* INTO STRICT p FROM parking_sessions x JOIN charging_sessions y USING(parking_session_id) WHERE y.charging_session_id=p_id FOR UPDATE OF x;
 SELECT * INTO STRICT c FROM charging_sessions WHERE charging_session_id=p_id FOR UPDATE;
 IF c.plug_disconnected_at IS NOT NULL OR p.exit_time IS NOT NULL THEN RAISE EXCEPTION 'Charging already finished'; END IF;
 SELECT station_id INTO station FROM parking_slots WHERE slot_id=c.slot_id;
 t:=interval_tariff(station,c.charging_started_at,p_completed,p_holiday);
 IF p_meter<c.meter_start_kwh OR p_soc<c.start_soc_pct OR p_soc>100 OR p_unplugged<p_completed THEN
 RAISE EXCEPTION 'Invalid meter/SOC/time'; END IF;
 UPDATE charging_sessions SET meter_end_kwh=p_meter,end_soc_pct=p_soc,charging_completed_at=p_completed,
 plug_disconnected_at=p_unplugged,charging_status='UNPLUGGED',
 energy_fee=round((p_meter-meter_start_kwh)*t.rate_per_kwh,2),
 idle_penalty_fee=CASE WHEN p_soc=100 THEN round(greatest(0,extract(epoch FROM(p_unplugged-p_completed))/60-15)*t.idle_penalty_per_min,2) ELSE 0 END
 WHERE charging_session_id=p_id;
 UPDATE ev_charging_slots SET plug_pilot_signal='UNPLUGGED' WHERE slot_id=c.slot_id;
END $$;
CREATE FUNCTION checkout(p_parking text,p_invoice text,p_at timestamptz DEFAULT CURRENT_TIMESTAMP,p_vat numeric DEFAULT 0,p_holiday boolean DEFAULT false)
RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE p parking_sessions; c charging_sessions; s parking_slots; t tariff_plans;
 fee numeric:=0; seconds numeric; energy numeric:=0; idle numeric:=0;
BEGIN
 SELECT * INTO STRICT p FROM parking_sessions WHERE parking_session_id=p_parking FOR UPDATE;
 IF p.exit_time IS NOT NULL OR p_at<p.entry_time OR p_vat<0 OR p_vat>1 THEN RAISE EXCEPTION 'Invalid checkout/time/VAT'; END IF;
 SELECT * INTO STRICT s FROM parking_slots WHERE slot_id=p.slot_id FOR UPDATE;
 SELECT * INTO c FROM charging_sessions WHERE parking_session_id=p_parking;
 seconds:=extract(epoch FROM(p_at-p.entry_time));
 IF c.charging_session_id IS NULL THEN
  IF s.slot_type='EV_CHARGING' THEN
   t:=interval_tariff(s.station_id,p.entry_time,p_at,p_holiday); fee:=seconds/3600*t.pure_parking_rate_per_hour;
  ELSE fee:=seconds/3600*s.base_hourly_rate; END IF;
 ELSE
  IF c.plug_disconnected_at IS NULL OR p_at<c.plug_disconnected_at THEN RAISE EXCEPTION 'Finish and unplug charger first'; END IF;
  -- Do not double-charge connected full-charge idle: grace is free,
  -- then idle_penalty_fee applies. Bill pre-charge and post-unplug parking.
  t:=interval_tariff(s.station_id,p.entry_time,p_at,p_holiday);
  fee:=(extract(epoch FROM(c.charging_started_at-p.entry_time))
    +extract(epoch FROM(p_at-c.plug_disconnected_at))
    +CASE WHEN c.end_soc_pct<100 THEN extract(epoch FROM(c.plug_disconnected_at-c.charging_completed_at)) ELSE 0 END)/3600*t.pure_parking_rate_per_hour;
  energy:=c.energy_fee; idle:=c.idle_penalty_fee;
 END IF;
 fee:=round(fee,2);
 UPDATE parking_sessions SET exit_time=p_at,parking_fee=fee WHERE parking_session_id=p_parking;
 INSERT INTO billing_invoices(invoice_id,parking_session_id,user_id,energy_charge,parking_charge,idle_penalty_charge,vat_amount)
 VALUES(p_invoice,p_parking,p.user_id,energy,fee,idle,round((energy+fee+idle)*p_vat,2));
 UPDATE parking_slots SET ground_sensor_status='FREE' WHERE slot_id=p.slot_id;
 IF p.booking_id IS NOT NULL THEN UPDATE reservations SET booking_status='COMPLETED',actual_checkout=p_at WHERE booking_id=p.booking_id; END IF;
END $$;
CREATE FUNCTION pay_wallet(p_invoice text,p_gateway text DEFAULT 'WALLET') RETURNS void LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE i v_invoice_totals;
BEGIN
 IF p_gateway NOT IN ('WALLET','RFID_PREPAID') THEN RAISE EXCEPTION 'Only local prepaid settlement implemented'; END IF;
 PERFORM 1 FROM billing_invoices WHERE invoice_id=p_invoice FOR UPDATE;
 SELECT * INTO STRICT i FROM v_invoice_totals WHERE invoice_id=p_invoice;
 IF i.payment_status='PAID' THEN RAISE EXCEPTION 'Invoice already paid'; END IF;
 IF i.payment_status NOT IN ('UNPAID','FAILED') THEN RAISE EXCEPTION 'Invoice not payable'; END IF;
 UPDATE ev_drivers SET wallet_balance=wallet_balance-i.total_payable
 WHERE user_id=i.user_id AND wallet_balance>=i.total_payable;
 IF NOT FOUND THEN RAISE EXCEPTION 'Insufficient wallet balance'; END IF;
 UPDATE billing_invoices SET payment_status='PAID',payment_gateway=p_gateway,paid_at=CURRENT_TIMESTAMP WHERE invoice_id=p_invoice;
END $$;
