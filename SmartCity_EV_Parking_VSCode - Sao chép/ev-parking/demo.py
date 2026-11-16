"""Fixed, reproducible scenario. Roll back by default; --save to keep demo rows."""
import sys
from db import connect

def scenario(conn):
    conn.execute("SELECT arrive('PKS-DEMO','USR-001','SLT-001','VEH-001',NULL,'2026-11-12 08:00+07')")
    conn.execute("SELECT start_charging('CHG-DEMO','PKS-DEMO',100,20,'2026-11-12 08:00+07')")
    conn.execute("SELECT finish_charging('CHG-DEMO',120,100,'2026-11-12 09:00+07','2026-11-12 09:30+07')")
    conn.execute("SELECT checkout('PKS-DEMO','INV-DEMO','2026-11-12 09:30+07',0)")
    conn.execute("SELECT pay_wallet('INV-DEMO')")
    conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
    return conn.execute("SELECT total_payable,payment_status FROM v_invoice_totals WHERE invoice_id='INV-DEMO'").fetchone()

def main():
    conn = connect()
    try:
        result = scenario(conn)
        print(dict(result))
        assert result['total_payable'] == 85000 and result['payment_status'] == 'PAID'
        print('20 kWh x 3,500 + (30-15) min x 1,000 = 85,000 VND; parking=0; VAT=0.')
        if '--save' in sys.argv:
            conn.commit()
            print('Da luu demo. Chi chay --save mot lan tren database moi.')
        else:
            conn.rollback()
            print('Demo thanh cong; da rollback de ban co the chay lai.')
    finally:
        conn.close()

if __name__ == '__main__':
    main()
