"""Connections use local config.ini (never put real passwords in submitted code)."""
import configparser
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
ROOT = Path(__file__).resolve().parent

def connect():
    # EV_TEST_DSN is useful for integration tests; ordinary students use config.ini.
    dsn = os.environ.get('EV_TEST_DSN')
    if dsn:
        conn = psycopg.connect(dsn, row_factory=dict_row)
    else:
        config = configparser.ConfigParser(interpolation=None)
        if not config.read(ROOT / 'config.ini', encoding='utf-8'):
            raise RuntimeError('Chua co config.ini. Copy config.example.ini thanh config.ini va sua mat khau.')
        conn = psycopg.connect(**dict(config['database']), row_factory=dict_row)
    conn.execute("SET search_path=ev,public")
    conn.execute("SET TIME ZONE 'Asia/Ho_Chi_Minh'")
    conn.commit()
    return conn
