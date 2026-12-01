"""Verify Phase 3 against a seeded, disposable PostgreSQL database.

Set PG_TEST_DSN to a database named smart_city_ev_phase3_<label> and run this
file with Python and psycopg 3. Use schema_full.sql with the small SQL seed or
with the generated demo data. Test fixtures are rolled back, except for the
rows needed across concurrent transactions, which are committed and removed.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import os
from pathlib import Path
import re
from time import monotonic, sleep
from uuid import uuid4


if os.name == "nt":
    pg_bin_paths = (
        os.environ.get("PG_BIN"),
        r"C:\PG17\bin",
        r"C:\Program Files\PostgreSQL\17\bin",
    )
    for pg_bin in pg_bin_paths:
        if pg_bin and Path(pg_bin, "libpq.dll").is_file():
            pg_dll_directory = os.add_dll_directory(pg_bin)
            os.environ["PATH"] = pg_bin + os.pathsep + os.environ.get("PATH", "")
            break

import psycopg


ROOT = Path(__file__).resolve().parent
LOCAL = timezone(timedelta(hours=7))
INSERT_BOOKING = """
    INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start,
                              scheduled_end, booking_status)
    VALUES (%s, %s, %s, %s, %s, %s)
"""


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def expect_error(conn, label, state, sql, params=(), *, constraint=None, message=None):
    try:
        with conn.transaction():
            conn.execute(sql, params)
    except psycopg.Error as error:
        require(error.sqlstate == state, f"{label}: wanted {state}, got {error.sqlstate}: {error}")
        if constraint:
            require(error.diag.constraint_name == constraint,
                    f"{label}: expected {constraint}, got {error.diag.constraint_name}")
        if message:
            require(message in error.diag.message_primary, f"{label}: unexpected detail: {error}")
        return error.sqlstate
    raise AssertionError(f"{label}: PostgreSQL accepted the statement")


def audit_database(conn):
    counts = conn.execute("""
        SELECT (SELECT count(*) FROM pg_tables WHERE schemaname = 'public'),
               count(*) FILTER (WHERE contype = 'f'),
               count(*) FILTER (WHERE contype = 'x')
        FROM pg_constraint WHERE connamespace = 'public'::regnamespace
    """).fetchone()
    require(counts == (16, 18, 2), f"Unexpected table/FK/exclusion counts: {counts}")
    invoice_count, difference_count = conn.execute("""
        SELECT count(invoice_id), count(*) FILTER (
            WHERE invoice_id IS NOT NULL AND settled_total IS DISTINCT FROM total_payable
        ) FROM v_billing_invoices_summary
    """).fetchone()
    require(invoice_count > 0, "Load mock data before running Phase 3 verification")
    require(difference_count == 0, f"{difference_count} unsettled snapshot differences")
    require(conn.execute("SELECT count(*) FROM v_orphan_specialization_audit").fetchone()[0] == 0,
            "Subtype audit found invalid rows")
    with conn.transaction():
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        segments, wrong = conn.execute("""
            WITH segment AS (
                SELECT p.station_id AS actual_station, t.*,
                       d.period_start AT TIME ZONE 'Asia/Ho_Chi_Minh' AS local_start,
                       d.period_end AT TIME ZONE 'Asia/Ho_Chi_Minh' AS local_end,
                       fn_vn_day_type(d.period_start) AS actual_day
                FROM charging_billing_details d JOIN tariff_plans t USING (tariff_id)
                JOIN charging_sessions c USING (charging_session_id)
                JOIN parking_sessions k USING (parking_session_id) JOIN parking_slots p USING (slot_id)
            )
            SELECT count(*), count(*) FILTER (WHERE station_id <> actual_station OR day_type <> actual_day
                OR local_start::date NOT BETWEEN effective_from AND effective_to
                OR local_start < local_start::date + start_hour
                OR local_end > local_start::date + end_hour)
            FROM segment
        """).fetchone()
    require(segments > 0 and wrong == 0, f"Invalid tariff segments under UTC: {wrong}/{segments}")
    bad_grace, = conn.execute("""
        SELECT count(*) FILTER (WHERE c.charging_completed_at IS NOT NULL AND (
                   ((c.end_soc_pct = 100 OR c.plug_disconnected_at > c.charging_completed_at) AND t.tariff_id IS NULL)
                   OR (c.idle_penalty_fee <> 0 AND c.plug_disconnected_at <= c.charging_completed_at
                       + make_interval(mins => CASE WHEN c.end_soc_pct = 100 THEN t.grace_period_minutes ELSE 10 END))))
        FROM billing_invoices i JOIN charging_sessions c USING (parking_session_id)
        JOIN parking_sessions p USING (parking_session_id) JOIN parking_slots s USING (slot_id)
        LEFT JOIN LATERAL fn_tariff_at(s.station_id, c.charging_completed_at) t ON TRUE
    """).fetchone()
    require(bad_grace == 0, f"Grace/coverage issues on {bad_grace} invoices")
    require(conn.execute("""
        SELECT NOT EXISTS (
            SELECT 1 FROM billing_invoices i JOIN parking_sessions p USING (parking_session_id)
            JOIN vehicles v USING (vehicle_id) LEFT JOIN ev_drivers d ON d.user_id = v.owner_user_id
            WHERE i.payment_gateway = 'WALLET' AND d.user_id IS NULL
        )
    """).fetchone()[0], "Dataset contains an invoice assigned to an ineligible wallet")
    print(f"[PASS] 16 tables, 18 FKs, 2 exclusions, {invoice_count} invoices reconciled, "
          f"{segments} tariff segments valid under UTC, 0 subtype or grace violations")


def complete_blocked_write(connection_a, connection_b, sql, params):
    """Observe B blocked on A, then let PostgreSQL resolve it after A commits."""
    def compete():
        try:
            connection_b.execute(sql, params)
        except psycopg.Error as error:
            return error.sqlstate, error.diag.constraint_name, error.diag.message_primary
        finally:
            connection_b.rollback()
        return None

    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(compete)
        try:
            deadline = monotonic() + 5
            while monotonic() < deadline and not result.done():
                blockers = connection_a.execute("SELECT pg_blocking_pids(%s)",
                    (connection_b.info.backend_pid,)).fetchone()[0]
                if connection_a.info.backend_pid in blockers:
                    break
                sleep(0.05)
            else:
                raise AssertionError("Transaction B did not wait on transaction A")
            connection_a.commit()
            return result.result(timeout=10)
        finally:
            connection_a.rollback()


def booking_race(dsn, conn, token):
    slot, vehicle = conn.execute("""
        SELECT p.slot_id, v.vehicle_id FROM ev_charging_slots p
        CROSS JOIN electric_vehicles v ORDER BY p.slot_id, v.vehicle_id LIMIT 1
    """).fetchone()
    winner, loser = f"RA-{token}", f"RB-{token}"
    base = datetime(2098, 9, 7, 12, tzinfo=LOCAL)
    # A future date avoids seeded bookings. Both transactions use the same slot.
    def reservation(booking, minutes, length=60, state="CONFIRMED"):
        start = base + timedelta(minutes=minutes)
        return (booking, slot, vehicle, start, start + timedelta(minutes=length), state)

    with psycopg.connect(dsn, connect_timeout=5) as connection_a:
        with psycopg.connect(dsn, connect_timeout=5,
                             options="-c statement_timeout=12000") as connection_b:
            connection_a.execute(INSERT_BOOKING, reservation(winner, 0))
            try:
                error = complete_blocked_write(connection_a, connection_b, INSERT_BOOKING, reservation(loser, 30))
                require(error is not None and error[:2] == ("23P01", "excl_reservations_no_overlap"),
                        f"Competing booking did not fail on the named GiST exclusion: {error}")
                with conn.transaction(force_rollback=True):
                    conn.execute(INSERT_BOOKING, reservation(f"RC-{token}", 60))
                    cancelled = f"RD-{token}"
                    conn.execute(INSERT_BOOKING, reservation(cancelled, 30, state="CANCELLED"))
                    expect_error(conn, "CANCELLED to CONFIRMED", "23P01",
                        "UPDATE reservations SET booking_status = 'CONFIRMED' WHERE booking_id = %s",
                        (cancelled,), constraint="excl_reservations_no_overlap")
            finally:
                conn.execute("DELETE FROM reservations WHERE booking_id IN (%s, %s)", (winner, loser))
    print("[PASS] Booking B waited on A; A committed; B rejected with 23P01 "
          "(excl_reservations_no_overlap); touching bookings accepted; overlapping activation rejected")


def settlement_race(dsn, conn, token, vehicle):
    slot, hourly_rate = conn.execute("""SELECT slot_id, base_hourly_rate FROM parking_slots
        WHERE slot_type = 'REGULAR_PARKING' AND base_hourly_rate > 0 ORDER BY slot_id LIMIT 1""").fetchone()
    parking_id, invoice_id = f"PR-{token}", f"IR-{token}"
    start = datetime(2026, 1, 2, 11, tzinfo=LOCAL)
    def cents(value):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    initial_rate = cents(hourly_rate / 2)
    issue = """INSERT INTO billing_invoices (invoice_id, parking_session_id, settled_total)
        VALUES (%s, %s, %s)"""
    conn.execute("""INSERT INTO parking_sessions
        (parking_session_id, slot_id, vehicle_id, entry_time, exit_time, parking_fee)
        VALUES (%s, %s, %s, %s, %s, %s)""",
        (parking_id, slot, vehicle, start, start + timedelta(minutes=30), initial_rate))
    try:
        with psycopg.connect(dsn, connect_timeout=5) as connection_a:
            with psycopg.connect(dsn, connect_timeout=5,
                                 options="-c statement_timeout=12000") as connection_b:
                connection_a.execute("""UPDATE parking_sessions SET exit_time = %s, parking_fee = %s
                    WHERE parking_session_id = %s""", (start + timedelta(hours=1), hourly_rate, parking_id))
                error = complete_blocked_write(connection_a, connection_b, issue,
                    (invoice_id, parking_id, cents(initial_rate * Decimal("1.10"))))
                require(error is not None and error[0] == "P0001" and "BR43/BR44" in error[2],
                        f"Concurrent invoice did not reject the obsolete total: {error}")
        with conn.transaction(force_rollback=True):
            conn.execute(issue, (invoice_id, parking_id, cents(hourly_rate * Decimal("1.10"))))
    finally:
        conn.execute("DELETE FROM parking_sessions WHERE parking_session_id = %s", (parking_id,))
    print("[PASS] Invoice waited for concurrent fee edit, rejected stale total, accepted amended total")


def specialization_at_commit(conn, token, owner):
    orphan_id = f"VO-{token}"
    inserted = False
    try:
        with conn.transaction():
            conn.execute("""INSERT INTO vehicles
                (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category)
                VALUES (%s, %s, %s, 'Test', 'Fixture', 'ELECTRIC')""",
                (orphan_id, owner, orphan_id))
            inserted = True
    except psycopg.Error as error:
        require(inserted and error.sqlstate == "P0001" and "BR08" in error.diag.message_primary,
                f"Expected deferred subtype failure at COMMIT, got {error}")
    else:
        conn.execute("DELETE FROM vehicles WHERE vehicle_id = %s", (orphan_id,))
        raise AssertionError("COMMIT accepted a vehicle without its mandatory subtype")
    require(conn.execute("SELECT 1 FROM vehicles WHERE vehicle_id = %s", (orphan_id,)).fetchone() is None,
            "Failed subtype COMMIT left a row")
    print("[PASS] Subtype violation rejected at COMMIT; attempted parent rolled back")


def billing_cases(conn, token, vehicle):
    station, other_station, slot = f"ST-{token}", f"SX-{token}", f"SL-{token}"
    morning, later, holiday, wrong = [f"T{kind}-{token}" for kind in ("M", "L", "H", "W")]
    start = datetime(2026, 1, 2, 10, tzinfo=LOCAL)
    finish = start + timedelta(hours=1)
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        days = conn.execute("""
            SELECT fn_vn_day_type('2025-12-31 17:00:00+00'),
                   fn_vn_day_type('2027-01-01 00:00:00+07'),
                   fn_vn_day_type('2026-01-03 00:00:00+07')
        """).fetchone()
        require(days == ("PUBLIC_HOLIDAY", "WEEKDAY", "WEEKEND"), f"Unexpected day types: {days}")
        conn.execute("""INSERT INTO charging_stations
            (station_id, station_name, street_address, district, latitude, longitude)
            VALUES (%s, 'Test station', 'Fixture', 'Fixture', 10, 106),
                   (%s, 'Other test station', 'Fixture', 'Fixture', 10, 106)""", (station, other_station))
        conn.execute("""INSERT INTO parking_slots (slot_id, station_id, slot_number, slot_type)
            VALUES (%s, %s, 'A1', 'EV_CHARGING')""", (slot, station))
        conn.execute("""INSERT INTO ev_charging_slots (slot_id, charger_serial_no, charger_tier)
            VALUES (%s, %s, 'DC_FAST')""", (slot, slot))
        conn.execute("UPDATE charging_stations SET operational_status='ONLINE' WHERE station_id=%s", (station,))

        insert_tariff = """INSERT INTO tariff_plans (tariff_id, station_id, time_block_type, day_type,
            start_hour, end_hour, rate_per_kwh, pure_parking_rate_per_hour,
            idle_penalty_per_min, grace_period_minutes, effective_from, effective_to)
            VALUES (%s,%s,'NORMAL_HOURS',%s,%s,%s,%s,30000,%s,15,'2025-01-01','2027-12-31')"""
        for row in ((morning, station, "WEEKDAY", "00:00", "11:10", 3500, 1000),
                    (later, station, "WEEKDAY", "11:10", "24:00", 4500, 2000),
                    (holiday, station, "PUBLIC_HOLIDAY", "00:00", "24:00", 2500, 700),
                    (wrong, other_station, "WEEKDAY", "00:00", "24:00", 3500, 1000)):
            conn.execute(insert_tariff, row)

        # GiST is independently checked in booking_race. For tariffs the BR39
        # trigger may provide the first, more helpful rejection message.
        try:
            with conn.transaction():
                conn.execute(insert_tariff, (f"TO-{token}", station, "WEEKDAY", "10:00", "12:00", 4000, 900))
        except psycopg.Error as error:
            require((error.sqlstate == "P0001" and "BR39" in error.diag.message_primary)
                    or (error.sqlstate == "23P01" and error.diag.constraint_name == "excl_tariff_plans_no_overlap"),
                    f"Unexpected tariff overlap rejection: {error}")
        else:
            raise AssertionError("Overlapping tariff for same station/day/time accepted")

        def seed_charge(label, charge_start, charge_finish, disconnect, idle, segments, *, full=True):
            parking_id, charging_id, invoice_id = (f"{prefix}{label}-{token}" for prefix in ("P", "C", "I"))
            conn.execute("""INSERT INTO parking_sessions
                (parking_session_id, slot_id, vehicle_id, entry_time, exit_time, parking_fee)
                VALUES (%s,%s,%s,%s,%s,0)""", (parking_id, slot, vehicle, charge_start, disconnect))
            conn.execute("""INSERT INTO charging_sessions (charging_session_id, parking_session_id,
                plug_connected_at, plug_disconnected_at, charging_started_at, charging_completed_at,
                meter_start_kwh, meter_end_kwh, start_soc_pct, end_soc_pct, idle_penalty_fee, charging_status)
                VALUES (%s,%s,%s,%s,%s,%s,100,102,20,%s,%s,%s)""",
                (charging_id, parking_id, charge_start, disconnect, charge_start, charge_finish,
                 100 if full else 80, idle, "OVERSTAY_IDLE" if idle else "UNPLUGGED"))
            for index, (tariff, line_start, line_end, kwh) in enumerate(segments):
                conn.execute("""INSERT INTO charging_billing_details
                    (detail_id, charging_session_id, tariff_id, period_start, period_end, energy_kwh)
                    VALUES (%s,%s,%s,%s,%s,%s)""",
                    (f"D{label}{index}-{token}", charging_id, tariff, line_start, line_end, kwh))
            return parking_id, charging_id, invoice_id

        issue = """INSERT INTO billing_invoices (invoice_id, parking_session_id, settled_total)
                   VALUES (%s,%s,%s)"""
        parking_only_id = f"PO-{token}"
        conn.execute("""INSERT INTO parking_sessions
            (parking_session_id, slot_id, vehicle_id, entry_time, exit_time, parking_fee)
            VALUES (%s,%s,%s,%s,%s,30000)""", (parking_only_id, slot, vehicle, start, finish))
        conn.execute(issue, (f"IO-{token}", parking_only_id, Decimal("33000.00")))
        require(conn.execute("SELECT occupancy_used FROM tariff_plans WHERE tariff_id = %s",
                             (morning,)).fetchone()[0], "Parking-only invoice did not record tariff use")
        expect_error(conn, "Modify parking-only tariff", "P0001",
                     "UPDATE tariff_plans SET pure_parking_rate_per_hour = 1 WHERE tariff_id = %s",
                     (morning,), message="BR25")
        expect_error(conn, "Delete parking-only tariff", "P0001",
                     "DELETE FROM tariff_plans WHERE tariff_id = %s", (morning,), message="BR25")
        approved = []
        for label, seconds, idle, total in (("A", 899, 0, "7700.00"),
                                             ("B", 900, 0, "7700.00"),
                                             ("C", 930, 500, "8250.00"),
                                             ("H", 599, 0, "7700.00"),
                                             ("I", 600, 0, "7700.00"),
                                             ("J", 630, 500, "8250.00")):
            parking_id, _, invoice_id = seed_charge(label, start, finish,
                finish + timedelta(seconds=seconds), idle, [(morning, start, finish, 2)],
                full=label in {"A", "B", "C"})
            expected = Decimal(total)
            preview = conn.execute("""SELECT invoice_id, idle_penalty_charge, total_payable
                FROM v_billing_invoices_summary WHERE parking_session_id = %s""", (parking_id,)).fetchone()
            require(preview == (None, Decimal(idle), expected), f"Incorrect pre-issuance preview: {preview}")
            conn.execute(issue, (invoice_id, parking_id, expected))
            approved.append(invoice_id)

        # The provisional view includes the fee supplied by the caller. It can
        # add up exactly and still must not permit an invoice that violates BR36.
        parking_id, _, invoice_id = seed_charge("D", start, finish,
            finish + timedelta(minutes=5), 15000, [(morning, start, finish, 2)])
        expect_error(conn, "Penalty during grace", "P0001", issue,
            (invoice_id, parking_id, Decimal("24200.00")), message="BR36")

        parking_id, _, invoice_id = seed_charge("K", start, finish,
            finish + timedelta(minutes=11), 0, [(morning, start, finish, 2)], full=False)
        expect_error(conn, "Missing idle after 10-minute grace", "P0001", issue,
            (invoice_id, parking_id, Decimal("7700.00")), message="BR36")

        parking_id, different_session, invoice_id = seed_charge("E", start, finish,
            finish + timedelta(minutes=5), 0, [(wrong, start, finish, 2)])
        expect_error(conn, "Foreign station tariff", "P0001", issue,
            (invoice_id, parking_id, Decimal("7700.00")), message="BR39")
        expect_error(conn, "Move issued source detail", "P0001", """
            UPDATE charging_billing_details SET charging_session_id = %s WHERE detail_id = %s
        """, (different_session, f"DA0-{token}"), message="already-invoiced source")

        midnight = datetime(2026, 1, 1, tzinfo=LOCAL)
        before, after = midnight - timedelta(minutes=30), midnight + timedelta(minutes=30)
        parking_id, _, invoice_id = seed_charge("F", before, after, after, 0,
            [(later, before, midnight, 1), (holiday, midnight, after, 1)], full=False)
        conn.execute(issue, (invoice_id, parking_id, Decimal("7700.00")))
        approved.append(invoice_id)

        parking_id, _, invoice_id = seed_charge("G", start, finish,
            finish + timedelta(minutes=5), 0, [(morning, start, finish, 2)])
        conn.execute("UPDATE parking_sessions SET parking_fee = 1000 WHERE parking_session_id = %s", (parking_id,))
        expect_error(conn, "Parking during grace", "P0001", issue,
            (invoice_id, parking_id, Decimal("8800.00")), message="BR42")

        mismatch_count = conn.execute("""SELECT count(*) FROM v_billing_invoices_summary
            WHERE invoice_id = ANY(%s) AND settled_total = total_payable""", (approved,)).fetchone()[0]
        require(mismatch_count == len(approved), "Test invoices failed to reconcile")
    print("[PASS] Holiday fixture, weekday/weekend, tariff overlap and midnight under UTC, "
          "preview, full-charge idle boundaries, early-stop idle 09:59/10:00/10:30, "
          "missing idle rejected, no parking during grace, wrong tariff, immutable source")


def linked_data_cases(conn, token, vehicle):
    with conn.transaction(force_rollback=True):
        slot, = conn.execute("SELECT slot_id FROM regular_parking_slots ORDER BY slot_id LIMIT 1").fetchone()
        other_vehicle, = conn.execute("SELECT vehicle_id FROM conventional_vehicles ORDER BY vehicle_id LIMIT 1").fetchone()
        booking, parking = f"BR-{token}", f"PL-{token}"
        conn.execute("""INSERT INTO reservations
            (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
            VALUES (%s,%s,%s,'2026-07-01 10:00+07','2026-07-01 11:00+07','CANCELLED')""",
                     (booking, slot, vehicle))
        insert = """INSERT INTO parking_sessions (parking_session_id, slot_id, vehicle_id, booking_id)
                    VALUES (%s,%s,%s,%s)"""
        expect_error(conn, "CTR01 mismatched vehicle", "23503", insert, (parking, slot, other_vehicle, booking),
                     constraint="fk_parking_session_reservation")
        conn.execute(insert, (parking, slot, vehicle, booking))
        expect_error(conn, "CTR01 changed parking session", "23503",
                     "UPDATE parking_sessions SET vehicle_id = %s WHERE parking_session_id = %s",
                     (other_vehicle, parking), constraint="fk_parking_session_reservation")
        # PostgreSQL 18 reports RESTRICT separately from other foreign-key violations.
        restrict_state = "23001" if conn.info.server_version >= 180000 else "23503"
        expect_error(conn, "CTR01 changed booking", restrict_state,
                     "UPDATE reservations SET vehicle_id = %s WHERE booking_id = %s",
                     (other_vehicle, booking), constraint="fk_parking_session_reservation")
        expect_error(conn, "ADR-003 vehicle type", "P0001",
                     "UPDATE vehicles SET vehicle_category = 'CONVENTIONAL' WHERE vehicle_id = %s",
                     (vehicle,), message="immutable")
        expect_error(conn, "ADR-003 slot type", "P0001",
                     "UPDATE parking_slots SET slot_type = 'EV_CHARGING' WHERE slot_id = %s",
                     (slot,), message="immutable")
        owner, = conn.execute("SELECT owner_user_id FROM vehicles WHERE vehicle_id = %s", (vehicle,)).fetchone()
        no_wallet = f"UW-{token}"
        conn.execute("""INSERT INTO users (user_id, full_name, email, phone_number, password_hash)
                        VALUES (%s, 'Fixture', %s, %s, 'test-only')""",
                     (no_wallet, f"{token}@test.invalid", token))
        conn.execute("UPDATE vehicles SET owner_user_id = %s WHERE vehicle_id = %s", (no_wallet, vehicle))
        conn.execute("UPDATE parking_sessions SET exit_time = entry_time WHERE parking_session_id = %s", (parking,))
        expect_error(conn, "CTR05 missing wallet", "P0001",
                     "INSERT INTO billing_invoices (invoice_id, parking_session_id) VALUES (%s,%s)",
                     (f"IW-{token}", parking), message="CTR05")
        conn.execute("UPDATE vehicles SET owner_user_id = %s WHERE vehicle_id = %s", (owner, vehicle))
    print("[PASS] CTR01 rejects mismatched links and later edits, ADR-003 locks both categories, CTR05 gates WALLET")


def verify_queries(conn):
    sql = (ROOT / "phase3_complex_queries.sql").read_text(encoding="utf-8-sig")
    require(re.findall(r"^-- \[(Q\d\d)\b", sql, re.MULTILINE) == [f"Q{i:02}" for i in range(1, 13)],
            "Query labels are out of order or incomplete")
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        cursor = conn.execute(sql, prepare=False)
        result_count = 0
        while True:
            require(cursor.description is not None, "A Phase 3 query returned no result set")
            rows = cursor.fetchall()
            result_count += 1
            if result_count == 1:
                paid_total_by_driver = dict(conn.execute("""
                    SELECT v.owner_user_id, sum(i.settled_total)
                    FROM billing_invoices i JOIN parking_sessions p USING (parking_session_id)
                    JOIN vehicles v USING (vehicle_id) JOIN ev_drivers d ON d.user_id = v.owner_user_id
                    WHERE i.payment_status = 'PAID' GROUP BY v.owner_user_id
                    HAVING sum(i.settled_total) > 100000
                """).fetchall())
                require({row[0]: row[-1] for row in rows} == paid_total_by_driver,
                        "Q01 did not return paid-only totals")
            if not cursor.nextset():
                break
    require(result_count == 12, f"Expected 12 query results, found {result_count}")
    print("[PASS] Q01–Q12 executed read-only; Q01 totals match independent paid-only totals")


def main():
    dsn = os.environ.get("PG_TEST_DSN")
    if not dsn:
        raise SystemExit("Set PG_TEST_DSN to a seeded disposable smart_city_ev_phase3_<label> database.")
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        database, version = conn.execute("SELECT current_database(), current_setting('server_version')").fetchone()
        if not re.fullmatch(r"smart_city_ev_phase3_[a-z0-9_]+", database):
            raise SystemExit(f"Refusing write tests on {database!r}; use smart_city_ev_phase3_<label>.")
        print(f"PostgreSQL {version} | disposable database {database}")
        token = uuid4().hex[:10]
        audit_database(conn)
        vehicle, owner = conn.execute("""SELECT v.vehicle_id, v.owner_user_id
            FROM vehicles v JOIN electric_vehicles e USING (vehicle_id) ORDER BY v.vehicle_id LIMIT 1""").fetchone()
        booking_race(dsn, conn, token)
        specialization_at_commit(conn, token, owner)
        billing_cases(conn, token, vehicle)
        linked_data_cases(conn, token, vehicle)
        settlement_race(dsn, conn, token, vehicle)
        verify_queries(conn)


if __name__ == "__main__":
    main()
