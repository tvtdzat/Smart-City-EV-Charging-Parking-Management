"""Replay a parking or charging scenario and settle it in one PostgreSQL transaction."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import re
import secrets


LOCAL_TIME = timezone(timedelta(hours=7))
POWER_KW = Decimal('12')
CENT = Decimal('0.01')
DEMO_STATION = 'STA-00001'
DEMO_VEHICLE = 'VEH-00001'
ACTIVE_BOOKINGS = "('PENDING', 'CONFIRMED', 'CHECKED_IN')"


class DemoError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _minutes(payload, field):
    value = payload.get(field, 0)
    if type(value) is not int or not 0 <= value <= 1440:
        raise DemoError('Thời lượng phải là số nguyên từ 0 đến 1.440 phút.')
    return value


def _local_start(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', value):
        raise DemoError('Chọn ngày giờ bắt đầu cho phiếu mẫu (giờ Việt Nam).')
    try:
        return datetime.fromisoformat(value).replace(tzinfo=LOCAL_TIME)
    except ValueError as error:
        raise DemoError('Ngày giờ bắt đầu không hợp lệ.') from error


def _lock_vehicle(cur, vehicle_id):
    row = cur.execute("""
        SELECT v.vehicle_category, e.battery_capacity_kwh, d.user_id AS wallet_owner
        FROM vehicles v
        LEFT JOIN electric_vehicles e USING (vehicle_id)
        LEFT JOIN ev_drivers d ON d.user_id = v.owner_user_id
        WHERE v.vehicle_id = ? FOR UPDATE OF v
    """, (vehicle_id,)).fetchone()
    if not row:
        raise DemoError('Không tìm thấy phương tiện cho phiên mô phỏng.', 404)
    return row


def _find_demo_slot(cur, needs_charger, start, end, district):
    slot_type = 'EV_CHARGING' if needs_charger else 'REGULAR_PARKING'
    return cur.execute(f"""
        SELECT p.slot_id
        FROM parking_slots p JOIN charging_stations s USING (station_id)
        WHERE p.slot_type = ? AND s.operational_status = 'ONLINE'
          AND coalesce(s.district = ?, s.station_id = ?)
          AND NOT EXISTS (
              SELECT 1 FROM reservations r WHERE r.slot_id = p.slot_id
                AND r.booking_status IN {ACTIVE_BOOKINGS}
                AND r.scheduled_start < ? AND r.scheduled_end > ?
          ) AND NOT EXISTS (
              SELECT 1 FROM parking_sessions ps WHERE ps.slot_id = p.slot_id
                AND ps.entry_time < ? AND COALESCE(ps.exit_time, 'infinity') > ?
          )
        ORDER BY (s.station_id = ?) DESC, p.slot_id LIMIT 1
    """, (slot_type, district, DEMO_STATION, end, start, end, start, DEMO_STATION)).fetchone()


def _check_overlap(cur, booking_id, vehicle_id, slot_id, start, end):
    conflict = cur.execute(f"""
        SELECT EXISTS (
            SELECT 1 FROM reservations WHERE booking_id IS DISTINCT FROM ?
              AND (slot_id = ? OR vehicle_id = ?) AND booking_status IN {ACTIVE_BOOKINGS}
              AND scheduled_start < ? AND scheduled_end > ?
        ) OR EXISTS (
            SELECT 1 FROM parking_sessions WHERE (slot_id = ? OR vehicle_id = ?)
              AND entry_time < ? AND COALESCE(exit_time, 'infinity') > ?
        ) AS conflict
    """, (booking_id, slot_id, vehicle_id, end, start, slot_id, vehicle_id, end, start)).fetchone()
    if conflict['conflict']:
        raise DemoError('Ô đỗ hoặc phương tiện đã có lịch/phiên đỗ trùng. Hãy chọn khung giờ khác.', 409)


def _energy_at(start, end):
    seconds = Decimal(str((end - start).total_seconds()))
    return (seconds * POWER_KW / 3600).quantize(CENT, rounding=ROUND_HALF_UP)


def _add_energy_segments(cur, charge_id, station_id, start, end):
    cursor = start
    while cursor < end:
        tariff = cur.execute("""
            SELECT t.tariff_id, ((timezone('Asia/Ho_Chi_Minh', ?::timestamptz)::date + t.end_hour)
                    AT TIME ZONE 'Asia/Ho_Chi_Minh') AS ends_at
            FROM fn_tariff_at(?, ?) t
        """, (cursor, station_id, cursor)).fetchone()
        if not tariff:
            raise DemoError(f'Trạm thiếu biểu giá sạc tại {cursor:%d/%m/%Y %H:%M}.', 409)
        edge = min(tariff['ends_at'], end)
        energy = _energy_at(start, edge) - _energy_at(start, cursor)
        cur.execute("""
            INSERT INTO charging_billing_details
                (detail_id, charging_session_id, tariff_id, period_start, period_end, energy_kwh)
            VALUES (?, ?, ?, ?, ?, ?)
        """, ('CBD-SIM-' + secrets.token_hex(6), charge_id, tariff['tariff_id'], cursor, edge, energy))
        cursor = edge


def _occupancy_fee(cur, station_id, start, end, rate=None):
    if start >= end:
        return Decimal('0')
    return cur.execute('SELECT fn_tou_occupancy_fee(?, ?, ?, ?) AS fee',
                       (station_id, start, end, rate)).fetchone()['fee']


def _write_charge(cur, charge_id, parking_id, slot, vehicle, start, stop, unplug, full):
    energy = _energy_at(start, stop)
    capacity = vehicle['battery_capacity_kwh']
    gained_pct = round(energy * 100 / capacity)
    if energy > capacity or (not full and gained_pct >= 100):
        raise DemoError('Điện năng mô phỏng vượt dung lượng pin. Hãy giảm thời gian sạc.')
    initial_soc = max(0, 100 - gained_pct) if full else min(20, 99 - gained_pct)
    final_soc = 100 if full else initial_soc + gained_pct
    idle_fee = Decimal('0')
    grace = None
    if full or unplug > stop:
        tariff = cur.execute("""
            SELECT grace_period_minutes, idle_penalty_per_min FROM fn_tariff_at(?, ?)
        """, (slot['station_id'], stop)).fetchone()
        if not tariff:
            raise DemoError(f'Trạm thiếu biểu giá tại thời điểm ngừng sạc {stop:%d/%m/%Y %H:%M}.', 409)
        grace = tariff['grace_period_minutes'] if full else 10
        idle_fee = _occupancy_fee(cur, slot['station_id'], stop + timedelta(minutes=grace),
                                  unplug, tariff['idle_penalty_per_min'])
    cur.execute("""
        INSERT INTO charging_sessions (charging_session_id, parking_session_id, plug_connected_at,
            plug_disconnected_at, charging_started_at, charging_completed_at, meter_start_kwh,
            meter_end_kwh, start_soc_pct, end_soc_pct, idle_penalty_fee, charging_status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (charge_id, parking_id, start, unplug, start, stop, 1000, 1000 + energy,
          initial_soc, final_soc, idle_fee, 'OVERSTAY_IDLE' if idle_fee > 0 else 'UNPLUGGED'))
    _add_energy_segments(cur, charge_id, slot['station_id'], start, stop)


def _receipt(cur, invoice_id):
    row = cur.execute("""
        SELECT i.*, r.booking_id, r.booking_status, r.scheduled_start, r.scheduled_end,
               p.slot_id, l.slot_number, s.station_name, s.district, v.license_plate, p.entry_time, p.exit_time,
               c.charging_session_id, c.charging_started_at, c.charging_completed_at,
               c.plug_disconnected_at, c.meter_start_kwh, c.meter_end_kwh,
               c.meter_end_kwh - c.meter_start_kwh AS energy_kwh, c.start_soc_pct, c.end_soc_pct,
               CASE WHEN c.end_soc_pct = 100 THEN a.grace_period_minutes
                    WHEN c.charging_session_id IS NOT NULL THEN 10 END AS grace_minutes,
               ROUND(EXTRACT(EPOCH FROM (p.exit_time - p.entry_time)) / 60, 2) AS parking_minutes,
               ROUND(EXTRACT(EPOCH FROM (c.charging_completed_at - c.charging_started_at)) / 60, 2) AS charging_minutes
        FROM v_billing_invoices_summary i
        JOIN parking_sessions p USING (parking_session_id)
        JOIN reservations r USING (booking_id)
        JOIN parking_slots l ON l.slot_id = p.slot_id
        JOIN charging_stations s ON s.station_id = l.station_id
        JOIN vehicles v ON v.vehicle_id = p.vehicle_id
        LEFT JOIN charging_sessions c USING (parking_session_id)
        LEFT JOIN LATERAL fn_tariff_at(l.station_id, c.charging_completed_at) a ON c.end_soc_pct = 100
        WHERE i.invoice_id = ?
    """, (invoice_id,)).fetchone()
    if not row:
        return None
    receipt = dict(row)
    receipt['segments'] = [dict(item) for item in cur.execute("""
        SELECT tariff_id, period_start, period_end, energy_kwh, rate_per_kwh, amount
        FROM v_charging_billing_details_amount WHERE charging_session_id = ? ORDER BY period_start
    """, (receipt['charging_session_id'],)).fetchall()]
    return receipt


def _parking_only_fee(cur, slot, start, end):
    if slot['slot_type'] == 'EV_CHARGING':
        return _occupancy_fee(cur, slot['station_id'], start, end)
    seconds = Decimal(str((end - start).total_seconds()))
    return (slot['base_hourly_rate'] * seconds / 3600).quantize(CENT, rounding=ROUND_HALF_UP)


def _close_parking(cur, parking_id, booking_id, invoice_id, end, parking_fee, wallet_owner):
    cur.execute('UPDATE parking_sessions SET exit_time = ?, parking_fee = ? WHERE parking_session_id = ?',
                (end, parking_fee, parking_id))
    if booking_id:
        cur.execute("UPDATE reservations SET actual_checkout = ?, booking_status = 'COMPLETED' WHERE booking_id = ?",
                    (end, booking_id))
    cur.execute("""
        INSERT INTO billing_invoices (invoice_id, parking_session_id, payment_gateway, issued_at, settled_total)
        SELECT ?, parking_session_id, ?, ?, total_payable FROM v_billing_invoices_summary
        WHERE parking_session_id = ?
    """, (invoice_id, 'WALLET' if wallet_owner else 'VNPAY', end, parking_id))


def _lock_slot(cur, slot_id, district):
    slot = cur.execute("""
        SELECT p.slot_type, p.station_id, p.base_hourly_rate, s.district, s.operational_status
        FROM parking_slots p JOIN charging_stations s USING (station_id)
        WHERE p.slot_id = ? FOR UPDATE OF p FOR SHARE OF s
    """, (slot_id,)).fetchone()
    if not slot:
        raise DemoError('Không tìm thấy ô đỗ.', 404)
    if district is not None and district != slot['district']:
        raise DemoError('Trạm không thuộc khu vực bạn phụ trách.', 403)
    return slot


def apply_parking_sensor(cur, slot_id, status, license_plate, district):
    """Record a manually simulated ground sensor event in one transaction."""
    slot = _lock_slot(cur, slot_id, district)
    now = datetime.now(LOCAL_TIME)
    active = cur.execute("""
        SELECT ps.parking_session_id, ps.vehicle_id, ps.booking_id, ps.entry_time,
               ps.session_type, ed.user_id AS wallet_owner
        FROM parking_sessions ps JOIN vehicles v USING (vehicle_id)
        LEFT JOIN ev_drivers ed ON ed.user_id = v.owner_user_id
        WHERE ps.slot_id = ? AND ps.exit_time IS NULL FOR UPDATE OF ps
    """, (slot_id,)).fetchall()
    if len(active) > 1:
        raise DemoError('Ô có nhiều phiên đỗ đang mở. Hãy kiểm tra dữ liệu phiên đỗ.', 409)
    session = active[0] if active else None
    result = {'message': 'Đã cập nhật trạng thái cảm biến.'}
    if status == 'OCCUPIED':
        if slot['operational_status'] != 'ONLINE':
            raise DemoError('Trạm đang ngừng nhận xe.', 409)
        plate = re.sub(r'[\s.-]', '', license_plate.upper()) if isinstance(license_plate, str) else ''
        if not re.fullmatch(r'[A-Z0-9]{5,20}', plate):
            raise DemoError('Nhập biển số xe để ghi nhận giờ vào.')
        vehicles = cur.execute("""
            SELECT vehicle_id FROM vehicles WHERE TRANSLATE(UPPER(license_plate), ' .-', '') = ?
        """, (plate,)).fetchall()
        if not vehicles:
            raise DemoError('Chưa tìm thấy xe. Hãy đăng ký xe với tài khoản chủ xe trước.', 404)
        if len(vehicles) != 1:
            raise DemoError('Biển số khớp nhiều xe. Hãy kiểm tra danh mục xe.', 409)
        vehicle_id = vehicles[0]['vehicle_id']
        vehicle = _lock_vehicle(cur, vehicle_id)
        if vehicle['vehicle_category'] == 'CONVENTIONAL' and slot['slot_type'] == 'EV_CHARGING':
            raise DemoError('Xe xăng không được đỗ ở ô sạc EV (BR49).')
        if session and session['vehicle_id'] != vehicle_id:
            raise DemoError('Ô đang có phiên đỗ của xe khác.', 409)
        if session:
            result = {'message': 'Xe đã check-in vào ô này.', 'parking_session_id': session['parking_session_id']}
        else:
            booking = cur.execute("""
                SELECT booking_id FROM reservations
                WHERE slot_id = ? AND vehicle_id = ? AND booking_status = 'CONFIRMED'
                  AND actual_checkin IS NULL AND scheduled_start <= ? AND scheduled_end > ?
                  AND scheduled_start > ?
                FOR UPDATE
            """, (slot_id, vehicle_id, now, now, now - timedelta(minutes=15))).fetchone()
            booking_id = booking['booking_id'] if booking else None
            _check_overlap(cur, booking_id, vehicle_id, slot_id, now, now + timedelta(microseconds=1))
            parking_id = 'PKS-SEN-' + secrets.token_hex(6)
            cur.execute("""
                INSERT INTO parking_sessions (parking_session_id, slot_id, vehicle_id, booking_id, entry_time)
                VALUES (?, ?, ?, ?, ?)
            """, (parking_id, slot_id, vehicle_id, booking_id, now))
            if booking_id:
                cur.execute("UPDATE reservations SET booking_status = 'CHECKED_IN', actual_checkin = ? WHERE booking_id = ?",
                            (now, booking_id))
            result = {'message': f'Đã ghi nhận xe đến. Phiên đỗ {parking_id}.', 'parking_session_id': parking_id}
    elif status == 'FREE' and session:
        if session['session_type'] != 'PARKING_ONLY':
            raise DemoError('Hãy kết thúc phiên sạc trước khi ghi nhận xe ra.', 409)
        fee = _parking_only_fee(cur, slot, session['entry_time'], now)
        invoice_id = 'INV-SEN-' + secrets.token_hex(6)
        _close_parking(cur, session['parking_session_id'], session['booking_id'], invoice_id, now, fee,
                       session['wallet_owner'])
        result = {'message': f'Đã ghi nhận xe ra và phát hành hóa đơn {invoice_id}.', 'invoice_id': invoice_id}
    cur.execute('UPDATE parking_slots SET ground_sensor_status = ? WHERE slot_id = ?', (status, slot_id))
    return result


def run_scenario(cur, payload, *, district=None):
    """Replay the chosen timeline atomically. The caller commits on success."""
    run_id = payload.get('run_id')
    if not isinstance(run_id, str) or not re.fullmatch(r'[\da-f]{12}', run_id, re.ASCII):
        raise DemoError('Mã mô phỏng phải gồm 12 ký tự hex viết thường.')
    before, charge, hold, after = (_minutes(payload, field) for field in
        ('parking_before', 'charging', 'plug_hold', 'parking_after'))
    full = payload.get('full_charge', False)
    if type(full) is not bool or (not charge and (hold or after or full)):
        raise DemoError('Chỉ mô phỏng rút súng, đỗ sau sạc và pin đầy khi có thời gian sạc.')
    duration = before + charge + hold + after
    if not 1 <= duration <= 1440:
        raise DemoError('Tổng thời lượng phải từ 1 phút đến 24 giờ.')
    requested = payload.get('booking_id', '')
    if not isinstance(requested, str) or len(requested.strip()) > 20:
        raise DemoError('Mã phiếu đặt chỗ không hợp lệ.')
    requested = requested.strip()
    booking_id = requested or 'RSV-SIM-' + run_id
    invoice_id = 'INV-SIM-' + run_id
    parking_id = 'PKS-SIM-' + run_id
    charge_id = 'CHG-SIM-' + run_id

    # Serialize retries of the same request before touching the booking or its resources.
    cur.execute('SELECT pg_advisory_xact_lock(?) AS locked', ((1 << 50) + int(run_id, 16),))
    previous = _receipt(cur, invoice_id)
    if previous:
        if district is not None and previous['district'] != district:
            raise DemoError('Trạm không thuộc khu vực bạn phụ trách.', 403)
        expected_start = previous['entry_time'] if requested else _local_start(payload.get('start_at'))
        expected_charge = expected_start + timedelta(minutes=before) if charge else None
        expected_stop = expected_charge + timedelta(minutes=charge) if charge else None
        expected_unplug = expected_stop + timedelta(minutes=hold) if charge else None
        if (previous['booking_id'] != booking_id or previous['entry_time'] != expected_start
                or previous['exit_time'] != expected_start + timedelta(minutes=duration)
                or (previous['charging_started_at'], previous['charging_completed_at'],
                    previous['plug_disconnected_at']) != (expected_charge, expected_stop, expected_unplug)
                or (previous['end_soc_pct'] == 100) != full):
            raise DemoError('Mã mô phỏng đã dùng cho kịch bản khác.', 409)
        return previous, False

    if requested:
        booking = cur.execute("""
            SELECT r.vehicle_id, r.slot_id, r.scheduled_start, r.scheduled_end, r.booking_status,
                   r.actual_checkin, s.district FROM reservations r
            JOIN parking_slots p ON p.slot_id = r.slot_id JOIN charging_stations s USING (station_id)
            WHERE r.booking_id = ? FOR UPDATE OF r
        """, (booking_id,)).fetchone()
        if not booking:
            raise DemoError('Không tìm thấy phiếu đặt chỗ.', 404)
        if district is not None and booking['district'] != district:
            raise DemoError('Trạm không thuộc khu vực bạn phụ trách.', 403)
        if booking['booking_status'] != 'CONFIRMED' or booking['actual_checkin'] is not None:
            raise DemoError('Phiếu phải đang CONFIRMED và chưa check-in.', 409)
        start = booking['scheduled_start']
        if start <= datetime.now(LOCAL_TIME) - timedelta(minutes=15):
            raise DemoError('Phiếu đã quá thời gian nhận chỗ 15 phút.', 409)
        vehicle_id, slot_id = booking['vehicle_id'], booking['slot_id']
        vehicle = _lock_vehicle(cur, vehicle_id)
    else:
        start = _local_start(payload.get('start_at'))
        vehicle_id = DEMO_VEHICLE
        vehicle = _lock_vehicle(cur, vehicle_id)
        candidate = _find_demo_slot(cur, charge > 0, start, start + timedelta(minutes=duration), district)
        if not candidate:
            raise DemoError('Trạm mẫu chưa có ô phù hợp trong khung giờ này. Hãy đổi ngày giờ hoặc chọn phiếu khác.', 409)
        slot_id = candidate['slot_id']

    end = start + timedelta(minutes=duration)
    if requested and end > booking['scheduled_end']:
        available = (booking['scheduled_end'] - start).total_seconds() / 60
        raise DemoError(f'Phiếu có {available:g} phút, mô phỏng cần {duration} phút. Hãy giảm {duration - available:g} phút.', 409)
    if requested and cur.execute('SELECT 1 FROM parking_sessions WHERE booking_id = ?', (booking_id,)).fetchone():
        raise DemoError('Phiếu này đã có phiên đỗ.', 409)
    slot = _lock_slot(cur, slot_id, district)
    if slot['operational_status'] != 'ONLINE':
        raise DemoError('Ô mô phỏng phải thuộc một trạm ONLINE.', 409)
    if charge and (vehicle['vehicle_category'] != 'ELECTRIC' or slot['slot_type'] != 'EV_CHARGING'):
        raise DemoError('Kịch bản sạc yêu cầu xe điện và ô sạc EV.', 409)
    _check_overlap(cur, booking_id, vehicle_id, slot_id, start, end)

    if not requested:
        cur.execute("""
            INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
            VALUES (?, ?, ?, ?, ?, 'CONFIRMED')
        """, (booking_id, slot_id, vehicle_id, start, end))
    cur.execute("UPDATE reservations SET actual_checkin = ?, booking_status = 'CHECKED_IN' WHERE booking_id = ?",
                (start, booking_id))
    cur.execute("""
        INSERT INTO parking_sessions (parking_session_id, slot_id, vehicle_id, booking_id, entry_time)
        VALUES (?, ?, ?, ?, ?)
    """, (parking_id, slot_id, vehicle_id, booking_id, start))

    if charge:
        charging_start = start + timedelta(minutes=before)
        charging_stop = charging_start + timedelta(minutes=charge)
        unplug = charging_stop + timedelta(minutes=hold)
        parking_fee = _occupancy_fee(cur, slot['station_id'], start, charging_start)
        parking_fee += _occupancy_fee(cur, slot['station_id'], unplug, end)
        _write_charge(cur, charge_id, parking_id, slot, vehicle, charging_start, charging_stop, unplug, full)
    else:
        parking_fee = _parking_only_fee(cur, slot, start, end)

    _close_parking(cur, parking_id, booking_id, invoice_id, end, parking_fee, vehicle['wallet_owner'])
    return _receipt(cur, invoice_id), True
