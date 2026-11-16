SET search_path = ev, public;
CREATE VIEW v_parking_session_metrics AS SELECT p.*,
 CASE WHEN exit_time IS NOT NULL THEN round(extract(epoch FROM(exit_time-entry_time))/60,2) END AS total_parking_duration_min
 FROM parking_sessions p;
CREATE VIEW v_charging_session_metrics AS SELECT c.*,
 meter_end_kwh-meter_start_kwh AS total_energy_kwh,
 CASE WHEN charging_completed_at IS NOT NULL AND plug_disconnected_at IS NOT NULL
 THEN round(greatest(0,extract(epoch FROM(plug_disconnected_at-charging_completed_at))/60),2) END AS idle_duration_min
 FROM charging_sessions c;
CREATE VIEW v_invoice_totals AS SELECT i.*,
 energy_charge+parking_charge+idle_penalty_charge+vat_amount AS total_payable FROM billing_invoices i;
CREATE VIEW v_tariff_policy AS SELECT t.*,15 AS grace_period_minutes FROM tariff_plans t;
CREATE VIEW v_slot_availability AS
 SELECT p.*,s.station_name,s.operational_status,c.connector_type,t.max_power_kw,
 (p.ground_sensor_status='FREE' AND s.operational_status='ONLINE'
 AND NOT EXISTS(SELECT 1 FROM parking_sessions x WHERE x.slot_id=p.slot_id AND x.exit_time IS NULL)
 AND NOT EXISTS(SELECT 1 FROM reservations r WHERE r.slot_id=p.slot_id
   AND r.booking_status IN ('PENDING','CONFIRMED','CHECKED_IN')
   AND CURRENT_TIMESTAMP>=r.scheduled_start AND CURRENT_TIMESTAMP<r.scheduled_end)) AS available_now
 FROM parking_slots p JOIN charging_stations s USING(station_id)
 LEFT JOIN ev_charging_slots c USING(slot_id) LEFT JOIN charger_tiers t USING(charger_tier);

-- Deferred cross-table checks allow parent + subtype creation in one transaction.
CREATE FUNCTION check_hierarchy() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE k text; a text; n integer;
BEGIN
 IF TG_TABLE_NAME IN ('users','ev_drivers','station_operators') THEN
  IF TG_OP='DELETE' THEN k:=OLD.user_id; ELSE k:=NEW.user_id; END IF;
  SELECT user_role INTO a FROM users WHERE user_id=k;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT (SELECT count(*) FROM ev_drivers WHERE user_id=k)+(SELECT count(*) FROM station_operators WHERE user_id=k) INTO n;
  IF (a='SYSTEM_ADMIN' AND n<>0) OR (a<>'SYSTEM_ADMIN' AND n<>1)
   OR (a='EV_DRIVER' AND NOT EXISTS(SELECT 1 FROM ev_drivers WHERE user_id=k))
   OR (a='STATION_OPERATOR' AND NOT EXISTS(SELECT 1 FROM station_operators WHERE user_id=k)) THEN
   RAISE EXCEPTION 'User subtype mismatch: %',k USING ERRCODE='23514'; END IF;
 ELSIF TG_TABLE_NAME IN ('vehicles','electric_vehicles','conventional_vehicles') THEN
  IF TG_OP='DELETE' THEN k:=OLD.vehicle_id; ELSE k:=NEW.vehicle_id; END IF;
  SELECT vehicle_category INTO a FROM vehicles WHERE vehicle_id=k;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT (SELECT count(*) FROM electric_vehicles WHERE vehicle_id=k)+(SELECT count(*) FROM conventional_vehicles WHERE vehicle_id=k) INTO n;
  IF n<>1 OR (a='ELECTRIC' AND NOT EXISTS(SELECT 1 FROM electric_vehicles WHERE vehicle_id=k))
   OR (a='CONVENTIONAL' AND NOT EXISTS(SELECT 1 FROM conventional_vehicles WHERE vehicle_id=k)) THEN
   RAISE EXCEPTION 'Vehicle subtype mismatch: %',k USING ERRCODE='23514'; END IF;
 ELSE
  IF TG_OP='DELETE' THEN k:=OLD.slot_id; ELSE k:=NEW.slot_id; END IF;
  SELECT slot_type INTO a FROM parking_slots WHERE slot_id=k;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT (SELECT count(*) FROM ev_charging_slots WHERE slot_id=k)+(SELECT count(*) FROM regular_parking_slots WHERE slot_id=k) INTO n;
  IF n<>1 OR (a='EV_CHARGING' AND NOT EXISTS(SELECT 1 FROM ev_charging_slots WHERE slot_id=k))
   OR (a='REGULAR_PARKING' AND NOT EXISTS(SELECT 1 FROM regular_parking_slots WHERE slot_id=k)) THEN
   RAISE EXCEPTION 'Slot subtype mismatch: %',k USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['users','ev_drivers','station_operators','vehicles','electric_vehicles','conventional_vehicles','parking_slots','ev_charging_slots','regular_parking_slots'] LOOP
 EXECUTE format('CREATE CONSTRAINT TRIGGER hierarchy_check AFTER INSERT OR UPDATE OR DELETE ON %I DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_hierarchy()',t);
 END LOOP;
END $$;
-- Identity keys are immutable; change display attributes instead.
CREATE FUNCTION immutable_key() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
BEGIN
 IF to_jsonb(OLD)->>TG_ARGV[0] IS DISTINCT FROM to_jsonb(NEW)->>TG_ARGV[0] THEN
 RAISE EXCEPTION 'Identifier cannot change' USING ERRCODE='23514'; END IF; RETURN NEW;
END $$;
DO $$ DECLARE t text; k text; BEGIN
 FOREACH t IN ARRAY ARRAY['users','ev_drivers','station_operators','vehicles','electric_vehicles','conventional_vehicles','charging_stations','parking_slots','ev_charging_slots','regular_parking_slots'] LOOP
 k:=CASE WHEN t IN ('users','ev_drivers','station_operators') THEN 'user_id'
 WHEN t IN ('vehicles','electric_vehicles','conventional_vehicles') THEN 'vehicle_id'
 WHEN t='charging_stations' THEN 'station_id' ELSE 'slot_id' END;
 EXECUTE format('CREATE TRIGGER immutable_id BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION immutable_key(%L)',t,k);
 END LOOP;
END $$;
-- Planned capacity reconciles with actual slots at commit (BR13).
CREATE FUNCTION check_capacity() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE k text; cap integer; actual integer;
BEGIN
 IF TG_OP='DELETE' THEN k:=OLD.station_id; ELSE k:=NEW.station_id; END IF;
 SELECT total_slots INTO cap FROM charging_stations WHERE station_id=k;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT count(*) INTO actual FROM parking_slots WHERE station_id=k;
 IF cap<>actual THEN RAISE EXCEPTION 'Station %: total_slots % differs from actual %',k,cap,actual USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='parking_slots' AND TG_OP='UPDATE' AND OLD.station_id<>NEW.station_id THEN
 IF EXISTS(SELECT 1 FROM charging_stations s WHERE s.station_id=OLD.station_id AND s.total_slots<>(SELECT count(*) FROM parking_slots p WHERE p.station_id=s.station_id)) THEN
 RAISE EXCEPTION 'Old station capacity mismatch' USING ERRCODE='23514'; END IF; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER capacity_check AFTER INSERT OR UPDATE OR DELETE ON parking_slots
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_capacity();
CREATE CONSTRAINT TRIGGER capacity_check AFTER INSERT OR UPDATE ON charging_stations
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_capacity();

CREATE FUNCTION check_session_links() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE p parking_sessions; r reservations;
BEGIN
 IF TG_TABLE_NAME='parking_sessions' THEN
  p:=NEW;
  IF p.booking_id IS NOT NULL THEN
   SELECT * INTO r FROM reservations WHERE booking_id=p.booking_id FOR UPDATE;
   IF r.user_id<>p.user_id OR r.slot_id<>p.slot_id OR r.vehicle_id<>p.vehicle_id
    OR p.entry_time<r.scheduled_start OR p.entry_time>r.scheduled_start+interval '15 minutes'
    OR (TG_OP='INSERT' AND r.booking_status NOT IN ('PENDING','CONFIRMED')) THEN
    RAISE EXCEPTION 'Booking/session mismatch or invalid check-in time' USING ERRCODE='23514'; END IF;
  END IF;
 ELSE
  SELECT * INTO STRICT p FROM parking_sessions WHERE parking_session_id=NEW.parking_session_id FOR UPDATE;
  IF TG_TABLE_NAME='charging_sessions' THEN
   IF NEW.slot_id<>p.slot_id OR NEW.plug_connected_at<p.entry_time
    OR NEW.plug_disconnected_at>p.exit_time
    OR NOT EXISTS(SELECT 1 FROM electric_vehicles WHERE vehicle_id=p.vehicle_id)
    OR NOT EXISTS(SELECT 1 FROM electric_vehicles v JOIN ev_charging_slots s ON s.slot_id=NEW.slot_id
      WHERE v.vehicle_id=p.vehicle_id AND v.connector_port_type=s.connector_type) THEN
    RAISE EXCEPTION 'Charging requires matching EV, connector, slot and interval' USING ERRCODE='23514'; END IF;
  ELSE
   IF NEW.user_id<>p.user_id OR p.exit_time IS NULL THEN
    RAISE EXCEPTION 'Invoice requires closed session and matching user' USING ERRCODE='23514'; END IF;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER session_links BEFORE INSERT OR UPDATE ON parking_sessions FOR EACH ROW EXECUTE FUNCTION check_session_links();
CREATE TRIGGER charging_links BEFORE INSERT OR UPDATE ON charging_sessions FOR EACH ROW EXECUTE FUNCTION check_session_links();
CREATE TRIGGER invoice_links BEFORE INSERT OR UPDATE ON billing_invoices FOR EACH ROW EXECUTE FUNCTION check_session_links();

CREATE FUNCTION check_closed_session() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE k text; p parking_sessions; c charging_sessions; i billing_invoices;
BEGIN
 IF TG_TABLE_NAME='parking_sessions' THEN
  IF TG_OP='DELETE' THEN k:=OLD.parking_session_id; ELSE k:=NEW.parking_session_id; END IF;
 ELSE
  IF TG_OP='DELETE' THEN k:=OLD.parking_session_id; ELSE k:=NEW.parking_session_id; END IF;
 END IF;
 SELECT * INTO p FROM parking_sessions WHERE parking_session_id=k;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO c FROM charging_sessions WHERE parking_session_id=k;
 IF (p.session_type='PARKING_AND_CHARGING')<>(c.charging_session_id IS NOT NULL) THEN
 RAISE EXCEPTION 'Session classification mismatch' USING ERRCODE='23514'; END IF;
 IF c.charging_session_id IS NOT NULL AND (c.slot_id<>p.slot_id OR c.plug_connected_at<p.entry_time OR c.plug_disconnected_at>p.exit_time
 OR NOT EXISTS(SELECT 1 FROM electric_vehicles v JOIN ev_charging_slots s ON s.slot_id=c.slot_id
 WHERE v.vehicle_id=p.vehicle_id AND v.connector_port_type=s.connector_type)) THEN
 RAISE EXCEPTION 'Charging interval/slot mismatch' USING ERRCODE='23514'; END IF;
 IF p.exit_time IS NOT NULL THEN
  SELECT * INTO i FROM billing_invoices WHERE parking_session_id=k;
  IF i.invoice_id IS NULL OR i.user_id<>p.user_id OR i.parking_charge<>p.parking_fee
   OR i.energy_charge<>coalesce(c.energy_fee,0) OR i.idle_penalty_charge<>coalesce(c.idle_penalty_fee,0)
   OR (c.charging_session_id IS NOT NULL AND c.plug_disconnected_at IS NULL) THEN
    RAISE EXCEPTION 'Closed session requires reconciled invoice and unplugged charger' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['parking_sessions','charging_sessions','billing_invoices'] LOOP
 EXECUTE format('CREATE CONSTRAINT TRIGGER closed_session_check AFTER INSERT OR UPDATE OR DELETE ON %I DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_closed_session()',t);
 END LOOP;
END $$;
-- Expiry needs a caller/scheduler: the database does not wake itself up.
CREATE FUNCTION expire_no_shows(p_now timestamptz DEFAULT CURRENT_TIMESTAMP) RETURNS integer
LANGUAGE plpgsql SET search_path=ev,public AS $$ DECLARE n integer; BEGIN
 UPDATE reservations SET booking_status='NO_SHOW' WHERE booking_status IN ('PENDING','CONFIRMED')
 AND scheduled_start+interval '15 minutes'<p_now;
 GET DIAGNOSTICS n=ROW_COUNT; RETURN n;
END $$;
-- Revalidate links in both directions, including edits to a referenced booking.
CREATE FUNCTION check_booking_links() RETURNS trigger LANGUAGE plpgsql SET search_path=ev,public AS $$
DECLARE k text; r reservations; p parking_sessions;
BEGIN
 IF TG_TABLE_NAME='reservations' THEN
  IF TG_OP='DELETE' THEN k:=OLD.booking_id; ELSE k:=NEW.booking_id; END IF;
 ELSE
  IF TG_OP='DELETE' THEN k:=OLD.booking_id; ELSE k:=NEW.booking_id; END IF;
 END IF;
 IF k IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO r FROM reservations WHERE booking_id=k;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO p FROM parking_sessions WHERE booking_id=k;
 IF p.parking_session_id IS NOT NULL THEN
  IF (p.user_id,p.slot_id,p.vehicle_id) IS DISTINCT FROM (r.user_id,r.slot_id,r.vehicle_id)
   OR p.entry_time IS DISTINCT FROM r.actual_checkin
   OR p.exit_time IS DISTINCT FROM r.actual_checkout
   OR (p.exit_time IS NULL AND r.booking_status<>'CHECKED_IN')
   OR (p.exit_time IS NOT NULL AND r.booking_status<>'COMPLETED') THEN
   RAISE EXCEPTION 'Booking and linked parking session disagree' USING ERRCODE='23514'; END IF;
 ELSIF r.booking_status IN ('CHECKED_IN','COMPLETED') THEN
  RAISE EXCEPTION 'Checked-in/completed booking requires parking session' USING ERRCODE='23514';
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER booking_link_check AFTER INSERT OR UPDATE OR DELETE ON reservations
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_booking_links();
CREATE CONSTRAINT TRIGGER booking_link_check AFTER INSERT OR UPDATE OR DELETE ON parking_sessions
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_booking_links();
CREATE TRIGGER immutable_id BEFORE UPDATE ON reservations FOR EACH ROW EXECUTE FUNCTION immutable_key('booking_id');
CREATE TRIGGER immutable_id BEFORE UPDATE ON parking_sessions FOR EACH ROW EXECUTE FUNCTION immutable_key('parking_session_id');
CREATE TRIGGER immutable_id BEFORE UPDATE ON charging_sessions FOR EACH ROW EXECUTE FUNCTION immutable_key('charging_session_id');
CREATE TRIGGER immutable_parent BEFORE UPDATE ON charging_sessions FOR EACH ROW EXECUTE FUNCTION immutable_key('parking_session_id');
CREATE TRIGGER immutable_id BEFORE UPDATE ON billing_invoices FOR EACH ROW EXECUTE FUNCTION immutable_key('invoice_id');
CREATE TRIGGER immutable_parent BEFORE UPDATE ON billing_invoices FOR EACH ROW EXECUTE FUNCTION immutable_key('parking_session_id');
CREATE TRIGGER immutable_booking BEFORE UPDATE ON parking_sessions FOR EACH ROW EXECUTE FUNCTION immutable_key('booking_id');
