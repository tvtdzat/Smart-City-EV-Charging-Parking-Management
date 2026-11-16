"""Real PostgreSQL integration tests. Run after setup, using a fresh sample DB.
Every test rolls back. A real connection is required; no mock database.
"""
import sys
import unittest
from pathlib import Path
from decimal import Decimal
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from db import connect
from demo import scenario

class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect()

    def tearDown(self):
        self.conn.rollback()
        self.conn.close()

    def reject(self, sql, expected):
        with self.assertRaises(psycopg.Error) as err:
            self.conn.execute(sql)
            self.conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.assertEqual(err.exception.sqlstate, expected)

    def test_01_table_count(self):
        row = self.conn.execute("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema='ev' AND table_type='BASE TABLE'").fetchone()
        self.assertEqual(row['n'],16)

    def test_02_end_to_end(self):
        self.assertEqual(scenario(self.conn)['total_payable'], Decimal('85000'))
        balance = self.conn.execute("SELECT wallet_balance FROM ev_drivers WHERE user_id='USR-001'").fetchone()
        self.assertEqual(balance['wallet_balance'],Decimal('915000'))

    def test_03_negative_wallet(self):
        self.reject("UPDATE ev_drivers SET wallet_balance=-1 WHERE user_id='USR-001'",'23514')

    def test_04_duplicate_email(self):
        self.reject("UPDATE users SET email='an@example.test' WHERE user_id='USR-002'",'23505')

    def test_05_bad_subtype(self):
        self.reject("UPDATE vehicles SET vehicle_category='CONVENTIONAL' WHERE vehicle_id='VEH-001'",'23514')

    def test_06_missing_subtype(self):
        self.reject("DELETE FROM electric_vehicles WHERE vehicle_id='VEH-001'",'23514')

    def test_07_capacity(self):
        self.reject("UPDATE charging_stations SET total_slots=4 WHERE station_id='STA-001'",'23514')

    def booking(self, key, start='10:00', end='12:00'):
        self.conn.execute("INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end,booking_status) VALUES(%s,'USR-001','SLT-001','VEH-001',%s,%s,'CONFIRMED')", (key,'2030-01-10 '+start+'+07','2030-01-10 '+end+'+07'))

    def test_08_overlap(self):
        self.booking('TEST-A')
        self.reject("INSERT INTO reservations(booking_id,user_id,slot_id,vehicle_id,scheduled_start,scheduled_end) VALUES('TEST-B','USR-001','SLT-001','VEH-001','2030-01-10 11:00+07','2030-01-10 13:00+07')",'23P01')

    def test_09_adjacent_allowed(self):
        self.booking('TEST-A')
        self.booking('TEST-B','12:00','13:00')
        self.conn.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_10_cancelled_releases(self):
        self.booking('TEST-A')
        self.conn.execute("UPDATE reservations SET booking_status='CANCELLED' WHERE booking_id='TEST-A'")
        self.booking('TEST-B')
        self.conn.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_11_no_show(self):
        self.booking('TEST-A')
        n = self.conn.execute("SELECT expire_no_shows('2030-01-10 10:16+07') AS n").fetchone()['n']
        self.assertGreaterEqual(n,1)

    def arrive(self, vehicle='VEH-001', slot='SLT-001'):
        self.conn.execute("SELECT arrive('TEST-P','USR-001',%s,%s,NULL,'2026-11-12 08:00+07')",(slot,vehicle))

    def test_12_ice_cannot_charge(self):
        self.arrive('VEH-002')
        self.reject("SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07')",'23514')

    def test_13_wrong_connector(self):
        self.arrive(slot='SLT-002')
        self.reject("SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07')",'23514')

    def test_14_duplicate_payment(self):
        scenario(self.conn)
        self.reject("SELECT pay_wallet('INV-DEMO')",'P0001')

    def test_15_insufficient_funds(self):
        self.arrive('VEH-002','SLT-003')
        self.conn.execute("SELECT checkout('TEST-P','TEST-I','2026-11-12 09:00+07')")
        self.conn.execute("UPDATE ev_drivers SET wallet_balance=0 WHERE user_id='USR-001'")
        self.reject("SELECT pay_wallet('TEST-I')",'P0001')

    def test_16_missing_invoice(self):
        self.arrive()
        self.reject("UPDATE parking_sessions SET exit_time='2026-11-12 09:00+07' WHERE parking_session_id='TEST-P'",'23514')

    def test_17_history_delete_restricted(self):
        scenario(self.conn)
        self.reject("DELETE FROM vehicles WHERE vehicle_id='VEH-001'",'23503')

    def test_18_meter_decreases(self):
        self.arrive()
        self.conn.execute("SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07')")
        self.reject("UPDATE charging_sessions SET meter_end_kwh=99 WHERE charging_session_id='TEST-C'",'23514')

    def test_19_grace_is_free(self):
        self.arrive()
        self.conn.execute("SELECT start_charging('TEST-C','TEST-P',100,20,'2026-11-12 08:00+07')")
        self.conn.execute("SELECT finish_charging('TEST-C',120,100,'2026-11-12 09:00+07','2026-11-12 09:10+07')")
        self.conn.execute("SELECT checkout('TEST-P','TEST-I','2026-11-12 09:10+07')")
        r=self.conn.execute("SELECT total_payable FROM v_invoice_totals WHERE invoice_id='TEST-I'").fetchone()
        self.assertEqual(r['total_payable'],Decimal('70000'))
        self.conn.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_20_multi_tariff_rejected(self):
        self.reject("SELECT interval_tariff('STA-001','2026-11-12 16:00+07','2026-11-12 18:00+07')",'P0001')

if __name__ == '__main__':
    unittest.main(verbosity=2)
