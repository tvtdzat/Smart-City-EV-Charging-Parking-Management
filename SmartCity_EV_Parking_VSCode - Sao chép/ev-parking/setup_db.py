"""Create only in a fresh database; never delete existing student data."""
from db import connect, ROOT
import psycopg

def main():
    with connect() as conn:
        if conn.execute("SELECT 1 FROM pg_namespace WHERE nspname='ev'").fetchone():
            raise RuntimeError('Schema ev da ton tai. Setup khong xoa du lieu. Dung database moi de cai lai.')
        for name in ['01_schema.sql','02_logic.sql','03_workflows.sql','04_seed.sql']:
            conn.execute((ROOT / 'sql' / name).read_text(encoding='utf-8'))
            print('OK:', name)
        # Deferred checks run at COMMIT; every script is one atomic setup transaction.
    print('Database da san sang. Chay: python app.py')

if __name__ == '__main__':
    try:
        main()
    except (psycopg.Error, RuntimeError) as exc:
        print('SETUP FAILED:', exc)
        raise SystemExit(1)
