"""Teaching console: parameterized SQL + transactions; no web server required."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4
import psycopg
from db import connect

def new_id(prefix):
    return prefix + '-' + uuid4().hex[:12]

def ask(label, default=None):
    value = input(label + (f' [{default}]' if default is not None else '') + ': ').strip()
    if value:
        return value
    if default is not None:
        return str(default)
    raise ValueError('Ban chua nhap du lieu.')

def timestamp(label):
    value = ask(label + ' (YYYY-MM-DD HH:MM, gio Viet Nam; Enter = hien tai)', 'now')
    if value.lower() == 'now':
        return datetime.now().astimezone()
    d = datetime.fromisoformat(value)
    if d.tzinfo is None:
        # Fixed UTC+7; Vietnam has no daylight-saving offset in this demo.
        from datetime import timezone, timedelta
        d = d.replace(tzinfo=timezone(timedelta(hours=7)))
    return d

def show(rows):
    if not rows:
        print('(Chua co du lieu)')
        return
    headers = list(rows[0])
    values = [[str(row[k]) if row[k] is not None else '-' for k in headers] for row in rows]
    widths = [max(len(k), *(len(row[n]) for row in values)) for n, k in enumerate(headers)]
    print(' | '.join(k.ljust(widths[n]) for n, k in enumerate(headers)))
    for row in values:
        print(' | '.join(value.ljust(widths[n]) for n, value in enumerate(row)))

def command(conn, sql, params=()):
    conn.execute(sql, params)

def run_choice(conn, choice):
    if choice == '1':
        show(conn.execute('SELECT slot_id,station_name,slot_type,ground_sensor_status,connector_type,max_power_kw,available_now FROM v_slot_availability ORDER BY slot_id').fetchall())
    elif choice == '2':
        show(conn.execute('SELECT v.vehicle_id,u.full_name,v.license_plate,v.vehicle_category FROM vehicles v JOIN users u ON u.user_id=v.owner_user_id ORDER BY v.vehicle_id').fetchall())
    elif choice == '3':
        key = new_id('RSV')
        command(conn, 'SELECT book_slot(%s,%s,%s,%s,%s,%s)',
                (key, ask('Ma user', 'USR-001'), ask('Ma slot', 'SLT-001'), ask('Ma xe', 'VEH-001'), timestamp('Bat dau'), timestamp('Ket thuc')))
        print('Ma dat cho:', key)
    elif choice == '4':
        key = new_id('PKS')
        command(conn, 'SELECT arrive(%s,%s,%s,%s,%s,%s)',
                (key, ask('Ma user', 'USR-001'), ask('Ma slot', 'SLT-001'), ask('Ma xe', 'VEH-001'), input('Ma booking (Enter neu vang lai): ').strip() or None, timestamp('Gio vao')))
        print('Ma phien do:', key)
    elif choice == '5':
        key = new_id('CHG')
        command(conn, 'SELECT start_charging(%s,%s,%s,%s,%s)',
                (key, ask('Ma phien do PKS'), Decimal(ask('Cong to dau (kWh)', '100')), int(ask('SOC dau (%)', '20')), timestamp('Cam sac')))
        print('Ma phien sac:', key)
    elif choice == '6':
        command(conn, 'SELECT finish_charging(%s,%s,%s,%s,%s,%s)',
                (ask('Ma phien sac CHG'), Decimal(ask('Cong to cuoi (kWh)', '120')), int(ask('SOC cuoi (%)', '100')), timestamp('Sac xong'), timestamp('Rut sac'), ask('Ngay le? y/n', 'n').lower() == 'y'))
    elif choice == '7':
        key = new_id('INV')
        command(conn, 'SELECT checkout(%s,%s,%s,%s,%s)',
                (ask('Ma phien do PKS'), key, timestamp('Gio ra'), Decimal(ask('VAT dang thap phan, 0.10 = 10% (chi minh hoa)', '0')), ask('Ngay le? y/n', 'n').lower() == 'y'))
        print('Ma hoa don:', key)
    elif choice == '8':
        show(conn.execute('SELECT invoice_id,user_id,parking_session_id,energy_charge,parking_charge,idle_penalty_charge,vat_amount,total_payable,payment_status FROM v_invoice_totals ORDER BY issued_at DESC').fetchall())
    elif choice == '9':
        command(conn, 'SELECT pay_wallet(%s)', (ask('Ma hoa don INV'),))
    elif choice == '10':
        amount = Decimal(ask('So tien nap VND'))
        if amount <= 0:
            raise ValueError('So tien phai > 0')
        r = conn.execute('UPDATE ev_drivers SET wallet_balance=wallet_balance+%s WHERE user_id=%s RETURNING user_id,wallet_balance', (amount, ask('Ma user','USR-001'))).fetchall()
        if not r:
            raise ValueError('Khong tim thay tai xe')
        show(r)
    elif choice == '11':
        print('So booking NO_SHOW:', conn.execute('SELECT expire_no_shows() AS n').fetchone()['n'])
    elif choice == '12':
        show(conn.execute('SELECT parking_session_id,slot_id,vehicle_id,entry_time,exit_time,session_type,parking_fee FROM parking_sessions ORDER BY entry_time DESC').fetchall())
        show(conn.execute('SELECT charging_session_id,parking_session_id,total_energy_kwh,idle_duration_min,energy_fee,idle_penalty_fee FROM v_charging_session_metrics ORDER BY plug_connected_at DESC').fetchall())
    elif choice == '13':
        show(conn.execute('SELECT user_id,wallet_balance FROM ev_drivers ORDER BY user_id').fetchall())
    elif choice == '14':
        key = ask('Ma booking RSV')
        rows = conn.execute("UPDATE reservations SET booking_status='CANCELLED' WHERE booking_id=%s AND booking_status IN ('PENDING','CONFIRMED') RETURNING booking_id", (key,)).fetchall()
        if not rows:
            raise ValueError('Booking khong ton tai hoac khong the huy')
    else:
        raise ValueError('Lua chon khong hop le')

MENU = '''
SMART CITY EV CHARGING & PARKING (database demo)
1. Tram / cho do             2. Danh sach xe
3. Dat cho                  4. Xe vao (mo phien do)
5. Bat dau sac              6. Ket thuc sac + rut cap
7. Xe ra + lap hoa don      8. Danh sach hoa don
9. Thanh toan vi           10. Nap vi (mo phong)
11. Quet NO_SHOW           12. Xem phien do / sac
13. So du vi               14. Huy dat cho
0. Thoat
'''

def main():
    print('Chuong trinh quan tri demo; chua co dang nhap / cam bien / cong thanh toan that.')
    while True:
        print(MENU)
        choice = input('Chon: ').strip()
        if choice == '0':
            return
        try:
            # Each action commits atomically, including deferred integrity checks.
            with connect() as conn:
                run_choice(conn, choice)
            print('THANH CONG (da commit).')
        except (psycopg.Error, RuntimeError, ValueError, InvalidOperation) as exc:
            message = exc.diag.message_primary if isinstance(exc, psycopg.Error) else str(exc)
            print('KHONG THUC HIEN; giao dich da rollback:', message)
        except (KeyboardInterrupt, EOFError):
            print('\nDa thoat.')
            return

if __name__ == '__main__':
    main()
