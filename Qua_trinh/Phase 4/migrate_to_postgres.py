"""Load a generated SQLite fixture into an empty PostgreSQL database."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3

for pg_bin in (Path(r"C:\PG17\bin"), Path(r"C:\Program Files\PostgreSQL\17\bin")):
    if os.name == "nt" and pg_bin.is_dir():
        pg_dll_directory = os.add_dll_directory(str(pg_bin))
        os.environ["PATH"] = str(pg_bin) + os.pathsep + os.environ.get("PATH", "")
        break

import psycopg
from psycopg import sql

SCHEMA_SQL = Path(__file__).resolve().with_name("schema_full.sql")
TABLES = (
    "users", "ev_drivers", "station_operators", "vehicles", "electric_vehicles",
    "conventional_vehicles", "charging_stations", "tariff_plans", "parking_slots",
    "ev_charging_slots", "regular_parking_slots", "reservations", "parking_sessions",
    "charging_sessions", "charging_billing_details", "billing_invoices",
)
BOOLEAN_COLUMNS = {"is_system_admin", "is_covered", "has_disabled_access"}


def migrate(source_path, dsn):
    source_uri = source_path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with psycopg.connect(dsn) as pg, pg.cursor() as cur:
            database, version = cur.execute(
                "SELECT current_database(), current_setting('server_version_num')::integer"
            ).fetchone()
            if version < 170000:
                raise ValueError("The demo requires PostgreSQL 17 or newer")
            cur.execute("SELECT pg_advisory_xact_lock(271034433)")
            if cur.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_class
                    WHERE relnamespace = 'public'::regnamespace
                      AND relkind IN ('r', 'p', 'v', 'm', 'f')
                )
            """).fetchone()[0]:
                raise ValueError(f"Database {database!r} already contains tables or views in public")

            cur.execute("SET LOCAL search_path = public, pg_catalog")
            cur.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
            cur.execute(SCHEMA_SQL.read_text(encoding="utf-8-sig"))
            online_stations = []
            loaded = 0
            for table in TABLES:
                columns = [row[1] for row in source.execute(f'PRAGMA table_info("{table}")')]
                if not columns:
                    raise ValueError(f"Missing table {table!r} in the SQLite fixture")
                rows = []
                for row in source.execute(f'SELECT * FROM "{table}"'):
                    values = dict(zip(columns, row))
                    for name in BOOLEAN_COLUMNS.intersection(values):
                        if values[name] not in (0, 1):
                            raise ValueError(f"Invalid boolean {table}.{name}: {values[name]!r}")
                        values[name] = bool(values[name])
                    if table == "charging_stations" and values["operational_status"] == "ONLINE":
                        online_stations.append(values["station_id"])
                        values["operational_status"] = "OFFLINE"
                    rows.append(tuple(values.values()))
                insert = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join([sql.Placeholder()] * len(columns)),
                )
                cur.executemany(insert, rows)
                loaded += len(rows)
                print(f"{table:<26} {len(rows):>7,}")

            cur.execute(
                "UPDATE charging_stations SET operational_status = 'ONLINE' WHERE station_id = ANY(%s)",
                (online_stations,),
            )
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
            invoices, mismatches = cur.execute("""
                SELECT count(*), count(*) FILTER (WHERE settled_total IS DISTINCT FROM total_payable)
                FROM v_billing_invoices_summary
                WHERE invoice_id IS NOT NULL
            """).fetchone()
            orphans = cur.execute("SELECT count(*) FROM v_orphan_specialization_audit").fetchone()[0]
            if invoices == 0 or mismatches or orphans:
                raise ValueError(f"Audit failed: {invoices=}, {mismatches=}, {orphans=}")

    print(f"Loaded {loaded:,} rows into {database}. {invoices:,} invoices reconciled, no orphan subtypes.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Generated SQLite fixture")
    args = parser.parse_args()
    dsn = os.environ.get("PG_DSN")
    if not dsn:
        parser.error("Set PG_DSN for a new, empty PostgreSQL database")
    try:
        migrate(args.source, dsn)
    except (OSError, ValueError, sqlite3.Error, psycopg.Error) as error:
        parser.exit(1, f"Import failed: {error}\n")


if __name__ == "__main__":
    main()
