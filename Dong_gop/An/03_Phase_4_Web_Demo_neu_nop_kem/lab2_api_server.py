"""
LAB 02 PART B & PART C - REST API SERVER & AUTOMATED API TEST SUITE
Smart City EV Charging & Parking Management System
--------------------------------------------------------------------
- Zero external pip dependencies required (uses Python stdlib http.server + sqlite3 + json).
- Interactive Swagger UI available at: http://127.0.0.1:8000/docs
- OpenAPI 3.0 JSON spec (for Postman / Apidog import): http://127.0.0.1:8000/openapi.json
- Run automated API tests: python lab2_api_server.py --test
"""

import datetime
import decimal
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import urlparse, parse_qs

from charging_demo import DemoError, LOCAL_TIME, apply_parking_sensor, run_scenario

ACTIVE_SESSIONS = {}  # token -> user_id
REDEEMED_POINTS = {}  # user_id -> int (1 point = 1,000 VND)

MAX_VEHICLES_PER_USER = 5
ALLOWED_BRANDS = {
    "vinfast": "VinFast",
    "tesla": "Tesla",
    "hyundai": "Hyundai",
    "kia": "Kia",
    "byd": "BYD",
    "toyota": "Toyota",
    "honda": "Honda",
    "mazda": "Mazda",
    "bmw": "BMW",
    "mercedes-benz": "Mercedes-Benz",
    "mercedes": "Mercedes-Benz",
    "ford": "Ford",
    "porsche": "Porsche",
    "audi": "Audi",
    "lexus": "Lexus",
    "mitsubishi": "Mitsubishi",
    "nissan": "Nissan",
    "volvo": "Volvo",
    "peugeot": "Peugeot",
    "mg": "MG",
    "subaru": "Subaru",
}


def _normalize_brand(raw_brand):
    key = re.sub(r"\s+", " ", (raw_brand or "").strip()).lower()
    return ALLOWED_BRANDS.get(key)


def _normalize_name(raw_name):
    name = " ".join(unicodedata.normalize("NFC", raw_name).split())
    if not 2 <= len(name) <= 80 or any(not word.isalpha() for word in name.split()):
        return None
    return " ".join(word[:1].upper() + word[1:].lower() for word in name.split())


def _operating_district(profile):
    if profile["is_system_admin"]:
        return None
    return (profile["assigned_zone"] or "").split(" - ", 1)[0].strip()


def _integer_input(value):
    if type(value) is int or (isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value.strip())):
        return int(value)
    raise ValueError("Expected an integer")


def _compute_loyalty(cur, user_id):
    cur.execute("""
        SELECT COALESCE(SUM(bi.settled_total), 0.00) AS paid_spend
        FROM billing_invoices bi
        JOIN parking_sessions ps ON bi.parking_session_id = ps.parking_session_id
        JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
        WHERE v.owner_user_id = ? AND bi.payment_status = 'PAID'
    """, (user_id,))
    paid_spend = float(cur.fetchone()[0] or 0.0)
    if paid_spend >= 5000000:
        tier, rate, nxt, nxt_rem = "PLATINUM", 3.0, None, 0.0
    elif paid_spend >= 2000000:
        tier, rate, nxt, nxt_rem = "GOLD", 1.5, "PLATINUM", round(5000000 - paid_spend, 2)
    elif paid_spend >= 500000:
        tier, rate, nxt, nxt_rem = "SILVER", 1.0, "GOLD", round(2000000 - paid_spend, 2)
    else:
        tier, rate, nxt, nxt_rem = "STANDARD", 0.5, "SILVER", round(500000 - paid_spend, 2)
    earned_pts = int((paid_spend * (rate / 100.0)) // 1000)
    redeemed_pts = int(REDEEMED_POINTS.get(user_id, 0))
    avail_pts = max(0, earned_pts - redeemed_pts)
    return {
        "paid_spend_vnd": round(paid_spend, 2),
        "computed_tier": tier,
        "earn_rate_pct": rate,
        "next_tier": nxt,
        "next_tier_remaining_vnd": nxt_rem,
        "total_earned_points": earned_pts,
        "redeemed_points": redeemed_pts,
        "available_points": avail_pts,
        "available_discount_vnd": avail_pts * 1000,
    }


def _hash_password(raw_password):
    return "sha256$" + hashlib.sha256(("evcity_salt:" + raw_password).encode("utf-8")).hexdigest()


def _verify_password(raw_password, stored_hash):
    if not raw_password:
        return False
    if stored_hash and stored_hash.startswith("sha256$"):
        return stored_hash == _hash_password(raw_password)
    # Seeded demo accounts use placeholder bcrypt hashes ($2b$12$hash...); allow demo password '123456'
    return raw_password in ("123456", "demo")


def _fetch_user_profile(cur, user_id):
    cur.execute("""
        SELECT u.user_id, u.full_name, u.email, u.phone_number, u.is_system_admin, u.account_status,
               ed.user_id AS driver_uid, ed.driver_license_no, ed.rfid_card_uid, ed.wallet_balance, ed.membership_tier,
               so.user_id AS operator_uid, so.employee_id, so.certification_level, so.assigned_zone, so.emergency_contact
        FROM users u
        LEFT JOIN ev_drivers ed ON u.user_id = ed.user_id
        LEFT JOIN station_operators so ON u.user_id = so.user_id
        WHERE u.user_id = ?
    """, (user_id,))
    row = cur.fetchone()
    if not row:
        return None
    d = dict(row)
    return {
        "user_id": d["user_id"],
        "full_name": d["full_name"],
        "email": d["email"],
        "phone_number": d["phone_number"],
        "account_status": d["account_status"],
        "is_system_admin": bool(d["is_system_admin"]),
        "is_ev_driver": d["driver_uid"] is not None,
        "is_station_operator": d["operator_uid"] is not None,
        "driver_license_no": d["driver_license_no"],
        "rfid_card_uid": d["rfid_card_uid"],
        "wallet_balance": float(d["wallet_balance"]) if d["wallet_balance"] is not None else None,
        "membership_tier": d["membership_tier"],
        "employee_id": d["employee_id"],
        "certification_level": d["certification_level"],
        "assigned_zone": d["assigned_zone"],
        "emergency_contact": d["emergency_contact"],
    }

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smart_city_ev.db")
USE_PG = ("--pg" in sys.argv) or (os.environ.get("USE_POSTGRES") == "1")
PG_DSN = os.environ.get("PG_DSN", "postgresql://postgres:123456@127.0.0.1:5432/smart_city_ev_phase3_review")

psycopg = None
PG_ERROR_CLS = Exception
if USE_PG:
    for pg_bin in (r"C:\PG17\bin", r"C:\Program Files\PostgreSQL\17\bin", r"C:\Program Files\PostgreSQL\16\bin"):
        if os.path.isdir(pg_bin):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(pg_bin)
            os.environ["PATH"] = pg_bin + os.pathsep + os.environ.get("PATH", "")
            break
    import psycopg as _psycopg
    from psycopg.rows import dict_row as _pg_dict_row
    psycopg = _psycopg
    PG_ERROR_CLS = _psycopg.Error


class PgRow(dict):
    """Row wrapper supporting both dict['col'] and tuple[0] indexing."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class PgCursorWrapper:
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=None):
        if params is not None:
            sql = sql.replace("?", "%s")
            self._cur.execute(sql, params)
        else:
            self._cur.execute(sql)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return PgRow(row) if row is not None else None

    def fetchall(self):
        return [PgRow(r) for r in self._cur.fetchall()]


class PgConnWrapper:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return PgCursorWrapper(self._conn.cursor(row_factory=_pg_dict_row))

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def _json_default(obj):
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def get_db_connection():
    """Step 1 (Lab 2 Part B): Establish database connection with Foreign Keys & Triggers enabled."""
    if USE_PG:
        conn = psycopg.connect(PG_DSN)
        with conn.cursor() as c:
            c.execute("SET TIME ZONE 'Asia/Ho_Chi_Minh';")
        conn.commit()
        return PgConnWrapper(conn)
    if not os.path.exists(DB_PATH):
        from run_smart_city_ev_simulation import init_database, populate_mock_data
        conn_init = init_database()
        populate_mock_data(conn_init)
        conn_init.close()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


class SmartCityEVServer(HTTPServer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.next_no_show_check = 0

    def service_actions(self):
        now = monotonic()
        if now < self.next_no_show_check:
            return
        self.next_no_show_check = now + 10
        conn = None
        try:
            conn = get_db_connection()
            cutoff = (datetime.datetime.now(LOCAL_TIME) - datetime.timedelta(minutes=15))
            if not USE_PG:
                cutoff = cutoff.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
            conn.cursor().execute("""
                UPDATE reservations SET booking_status = 'NO_SHOW'
                WHERE booking_status IN ('PENDING', 'CONFIRMED')
                  AND actual_checkin IS NULL AND scheduled_start <= ?
                  AND NOT EXISTS (SELECT 1 FROM parking_sessions ps WHERE ps.booking_id = reservations.booking_id)
            """, (cutoff,))
            conn.commit()
        except (sqlite3.Error, PG_ERROR_CLS) as error:
            print(f"Không thể cập nhật phiếu vắng mặt: {type(error).__name__}", file=sys.stderr)
        finally:
            if conn is not None:
                conn.close()


def parse_pagination(query, default_limit=50, max_limit=500):
    """Safely parse limit and offset from query parameters for large datasets."""
    try:
        limit = min(int(query.get("limit", [default_limit])[0]), max_limit)
        if limit <= 0:
            limit = default_limit
    except (ValueError, TypeError):
        limit = default_limit

    try:
        offset = max(int(query.get("offset", [0])[0]), 0)
    except (ValueError, TypeError):
        offset = 0

    return limit, offset


OPENAPI_SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "Smart City EV Charging & Parking Management API",
        "description": (
            "Production RESTful API connected to 16-Table Pure BCNF PostgreSQL 17 Database (18 FKs, 2 GiST Exclusions, 30,533 records) enforcing 49 Business Rules, CTR01–CTR05 & Atomic Wallet Payment."
            if USE_PG else
            "High-Performance RESTful API connected to 16-Table BCNF SQLite Database (30,500+ records) enforcing 49 Business Rules and Triggers. Developed for Database Lab 02 Part C at PTIT HCM."
        ),
        "version": "3.0.0",
        "contact": {
            "name": "Smart City EV Project Team (Nhóm #01)",
            "email": "n24dece062@student.ptithcm.edu.vn"
        }
    },
    "tags": [
        {"name": "System Statistics", "description": "Database audit and 16-table record counters (30,500+ records)"},
        {"name": "Phase 3 SQL Defense (Q01-Q12)", "description": "Execute the 12 complex SQL queries assigned to Đạt (Q01-Q04), Duy (Q05-Q08), and An (Q09-Q12)"},
        {"name": "Charging Stations", "description": "Stations and parking slot capacity management (BR13)"},
        {"name": "Tariff Plans", "description": "Time-of-Use dynamic tariffs and immutable locks (BR23–BR26)"},
        {"name": "User Management", "description": "EV drivers, station operators, and customer billing profiles (R01, R02)"},
        {"name": "Reservations", "description": "Slot booking with BR20 overlap prevention and BR49 anti-ICEing triggers"},
        {"name": "Billing & Invoices", "description": "Settled total reconciliation snapshots with BCNF views (BR40–BR44)"}
    ],
    "paths": {
        "/api/stats": {
            "get": {
                "tags": ["System Statistics"],
                "summary": "Get system overview and record counts for all 16 tables (>30,000 records)",
                "description": "Returns exact live row counts across all 16 BCNF tables and high-level business KPIs (energy delivered kWh, settled revenue VND, active stations).",
                "responses": {
                    "200": {"description": "Database statistics successfully retrieved"}
                }
            }
        },
        "/api/queries": {
            "get": {
                "tags": ["Phase 3 SQL Defense (Q01-Q12)"],
                "summary": "List all 12 Phase 3 complex SQL queries & student assignments",
                "description": "Returns metadata and SQL source code for Q01-Q12 divided across Trần Văn Tiến Đạt (Q01-Q04), Phạm Khánh Duy (Q05-Q08), and Nguyễn Khắc An (Q09-Q12).",
                "responses": {
                    "200": {"description": "Catalog of 12 complex SQL queries"}
                }
            }
        },
        "/api/queries/{query_id}": {
            "get": {
                "tags": ["Phase 3 SQL Defense (Q01-Q12)"],
                "summary": "Execute a specific Phase 3 complex SQL query (Q01 to Q12) live on 30,565 records",
                "parameters": [
                    {"name": "query_id", "in": "path", "required": True, "description": "Query code from Q01 to Q12 (e.g. Q01, Q05, Q09)", "schema": {"type": "string", "example": "Q01"}},
                    {"name": "limit", "in": "query", "description": "Max result rows to display (default: 20)", "schema": {"type": "integer", "default": 20}}
                ],
                "responses": {
                    "200": {"description": "Query execution results, timing in ms, and SQL code"},
                    "404": {"description": "Query ID not found"}
                }
            }
        },
        "/api/stations": {
            "get": {
                "tags": ["Charging Stations"],
                "summary": "List charging stations with slot capacities (BR13)",
                "parameters": [
                    {"name": "limit", "in": "query", "description": "Max records to return (default: 50, max: 500)", "schema": {"type": "integer", "default": 50}},
                    {"name": "offset", "in": "query", "description": "Pagination offset (default: 0)", "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "List of stations with slot counts"}}
            }
        },
        "/api/tariffs": {
            "get": {
                "tags": ["Tariff Plans"],
                "summary": "List Time-of-Use (ToU) tariffs and immutable lock status (BR39/R17)",
                "parameters": [
                    {"name": "limit", "in": "query", "description": "Max records to return (default: 50, max: 500)", "schema": {"type": "integer", "default": 50}},
                    {"name": "offset", "in": "query", "description": "Pagination offset (default: 0)", "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "List of tariff versions"}}
            },
            "post": {
                "tags": ["Tariff Plans"],
                "summary": "Create a new Time-of-Use tariff plan (Admin only; enforces GiST BR39 anti-overlap)",
                "responses": {"201": {"description": "Tariff plan created"}, "400": {"description": "Overlap or validation error"}, "403": {"description": "Admin required"}}
            }
        },
        "/api/users": {
            "get": {
                "tags": ["User Management"],
                "summary": "List users with role specializations (EV Driver, Operator)",
                "parameters": [
                    {"name": "tier", "in": "query", "description": "Filter by membership tier (STANDARD, SILVER, GOLD, PLATINUM)", "schema": {"type": "string"}},
                    {"name": "limit", "in": "query", "description": "Max records to return (default: 50, max: 500)", "schema": {"type": "integer", "default": 50}},
                    {"name": "offset", "in": "query", "description": "Pagination offset (default: 0)", "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "List of users with specialized profile attributes"}}
            }
        },
        "/api/users/{user_id}": {
            "get": {
                "tags": ["User Management"],
                "summary": "Get single user profile & settled billing metrics (Lab 1 C.8 fn_get_user_details)",
                "parameters": [
                    {"name": "user_id", "in": "path", "required": True, "description": "User identifier", "schema": {"type": "string", "example": "USR-00001"}}
                ],
                "responses": {
                    "200": {"description": "Comprehensive customer profile and aggregate revenue"},
                    "404": {"description": "User not found"}
                }
            }
        },
        "/api/reservations": {
            "get": {
                "tags": ["Reservations"],
                "summary": "List advance slot reservations with pagination & status filter",
                "parameters": [
                    {"name": "status", "in": "query", "description": "Filter by booking status (CONFIRMED, COMPLETED, CANCELLED)", "schema": {"type": "string"}},
                    {"name": "limit", "in": "query", "description": "Max records to return (default: 50, max: 500)", "schema": {"type": "integer", "default": 50}},
                    {"name": "offset", "in": "query", "description": "Pagination offset (default: 0)", "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "List of reservations"}}
            },
            "post": {
                "tags": ["Reservations"],
                "summary": "Create a reservation with booking overlap and anti-ICEing checks",
                "description": "An overlapping active booking is rejected by the PostgreSQL exclusion constraint (BR22). A conventional vehicle booking an EV charging slot is rejected by the BR49 trigger.",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["booking_id", "slot_id", "vehicle_id", "scheduled_start", "scheduled_end"],
                                "properties": {
                                    "booking_id": {"type": "string", "example": "RSV-DEMO-999"},
                                    "slot_id": {"type": "string", "example": "SLT-00001"},
                                    "vehicle_id": {"type": "string", "example": "VEH-00001"},
                                    "scheduled_start": {"type": "string", "example": "2027-01-01 08:00:00"},
                                    "scheduled_end": {"type": "string", "example": "2027-01-01 10:00:00"},
                                    "booking_status": {"type": "string", "example": "CONFIRMED"}
                                }
                            }
                        }
                    }
                },
                "responses": {
                    "201": {"description": "Reservation created successfully"},
                    "400": {"description": "Database Trigger violation (BR20 overlap or BR49 anti-ICEing)"}
                }
            }
        },
        "/api/invoices": {
            "get": {
                "tags": ["Billing & Invoices"],
                "summary": "List invoices and verify snapshot reconciliation (BR40–BR44)",
                "description": "Compares settled_total snapshot against dynamic recalculation view (reconciliation_diff = 0 VND).",
                "parameters": [
                    {"name": "status", "in": "query", "description": "Filter by payment status (PAID, UNPAID, REFUNDED)", "schema": {"type": "string"}},
                    {"name": "limit", "in": "query", "description": "Max records to return (default: 50, max: 500)", "schema": {"type": "integer", "default": 50}},
                    {"name": "offset", "in": "query", "description": "Pagination offset (default: 0)", "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "Invoice reconciliation list"}}
            }
        },
        "/api/invoices/{invoice_id}/pay": {
            "post": {
                "tags": ["Billing & Invoices"],
                "summary": "Execute atomic invoice payment & wallet debit (CTR05 & BR46)",
                "description": "Locks the invoice and (for WALLET) locks the EV driver's wallet row, verifies sufficient funds, debits settled_total, and marks the invoice PAID inside a single atomic transaction.",
                "parameters": [
                    {"name": "invoice_id", "in": "path", "required": True, "description": "Invoice identifier (e.g. INV-00003)", "schema": {"type": "string", "example": "INV-00003"}}
                ],
                "requestBody": {
                    "required": False,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "payment_gateway": {"type": "string", "example": "WALLET"}
                                }
                            }
                        }
                    }
                },
                "responses": {
                    "200": {"description": "Invoice settled and paid atomically"},
                    "400": {"description": "CTR05/BR46 wallet eligibility, insufficient balance, or already paid"},
                    "403": {"description": "Forbidden — only invoice owner or Admin can pay"},
                    "404": {"description": "Invoice not found"}
                }
            }
        },
        "/api/auth/login": {
            "post": {
                "tags": ["User Management"],
                "summary": "Authenticate user and issue X-Session-Token",
                "responses": {"200": {"description": "Authenticated"}, "401": {"description": "Invalid credentials"}}
            }
        },
        "/api/auth/logout": {
            "post": {
                "tags": ["User Management"],
                "summary": "Revoke active X-Session-Token on server",
                "responses": {"200": {"description": "Logged out"}}
            }
        },
        "/api/auth/register": {
            "post": {
                "tags": ["User Management"],
                "summary": "Register new user + EV driver wallet + first vehicle atomically (ADR-003)",
                "responses": {"201": {"description": "Account & vehicle created"}, "400": {"description": "Validation or constraint error"}}
            }
        },
        "/api/me/dashboard": {
            "get": {
                "tags": ["User Management"],
                "summary": "Get authenticated user's profile, vehicles, reservations, and invoices",
                "responses": {"200": {"description": "User-scoped dashboard"}, "401": {"description": "Unauthorized"}}
            }
        },
        "/api/vehicles": {
            "post": {
                "tags": ["User Management"],
                "summary": "Add a new EV or Conventional vehicle to authenticated user's account (ADR-003)",
                "responses": {"201": {"description": "Vehicle added"}, "400": {"description": "Validation error"}, "401": {"description": "Unauthorized"}}
            }
        },
        "/api/wallet/topup": {
            "post": {
                "tags": ["User Management"],
                "summary": "Top up authenticated EV driver's wallet (10,000 - 50,000,000 VND, multiple of 1,000)",
                "responses": {"200": {"description": "Wallet topped up"}, "400": {"description": "Validation error"}, "401": {"description": "Unauthorized"}}
            }
        },
        "/api/stations/{station_id}/slots": {
            "get": {
                "tags": ["Charging Stations"],
                "summary": "List all EV and regular parking slots for a station",
                "responses": {"200": {"description": "Station slots"}}
            }
        },
        "/api/stations/{station_id}/detail": {
            "get": {
                "tags": ["Charging Stations"],
                "summary": "Admin deep-dive detail for a station (KPIs, slots, sensors, ToU tariffs)",
                "responses": {"200": {"description": "Station detail"}, "403": {"description": "Admin required"}, "404": {"description": "Station not found"}}
            }
        },
        "/api/stations/{station_id}/status": {
            "post": {
                "tags": ["Charging Stations"],
                "summary": "Update station operational_status (Operator/Admin only; enforces BR13)",
                "responses": {"200": {"description": "Status updated"}, "400": {"description": "BR13 violation"}, "403": {"description": "Operator/Admin required"}}
            }
        },
        "/api/stations/{station_id}/impact": {
            "get": {
                "tags": ["Charging Stations"],
                "summary": "Check occupied slots and upcoming reservations before station maintenance/shutdown",
                "responses": {"200": {"description": "Impact counts"}, "403": {"description": "Operator/Admin required"}}
            }
        },
        "/api/slots/{slot_id}/sensor": {
            "post": {
                "tags": ["Charging Stations"],
                "summary": "Record a ground sensor event and open or close a parking session (assigned operators or admins)",
                "responses": {"200": {"description": "Sensor updated"}, "403": {"description": "Operator/Admin required"}}
            }
        },
        "/api/simulations/bookings": {
            "get": {
                "tags": ["Charging Stations"],
                "summary": "Find confirmed bookings by license plate (Operator/Admin, PostgreSQL)",
                "parameters": [
                    {"name": "X-Session-Token", "in": "header", "required": True, "schema": {"type": "string"}},
                    {"name": "plate", "in": "query", "required": True, "schema": {"type": "string"}}
                ],
                "responses": {"200": {"description": "Matching bookings"}, "400": {"description": "Invalid plate"},
                              "401": {"description": "Sign in required"}, "403": {"description": "Operator/Admin required"},
                              "409": {"description": "PostgreSQL required"}}
            }
        },
        "/api/simulations": {
            "post": {
                "tags": ["Charging Stations"],
                "summary": "Replay a parking/charging scenario and issue an unpaid invoice (PostgreSQL)",
                "parameters": [{"name": "X-Session-Token", "in": "header", "required": True,
                                "schema": {"type": "string"}}],
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"type": "object", "required": ["run_id"], "properties": {
                        "run_id": {"type": "string", "pattern": "^[0-9a-f]{12}$"},
                        "booking_id": {"type": "string", "description": "Optional CONFIRMED booking"},
                        "start_at": {"type": "string", "description": "Vietnam local YYYY-MM-DDTHH:MM for a new demo booking"},
                        "parking_before": {"type": "integer", "minimum": 0, "maximum": 1440},
                        "charging": {"type": "integer", "minimum": 0, "maximum": 1440},
                        "plug_hold": {"type": "integer", "minimum": 0, "maximum": 1440},
                        "parking_after": {"type": "integer", "minimum": 0, "maximum": 1440},
                        "full_charge": {"type": "boolean"}
                    }},
                    "example": {"run_id": "64bed013a328", "start_at": "2026-11-26T16:45", "charging": 30}
                }}},
                "responses": {"201": {"description": "Invoice issued"}, "200": {"description": "Existing invoice for the same request"},
                              "400": {"description": "Invalid scenario"}, "403": {"description": "Operator/Admin required"},
                              "409": {"description": "Incompatible booking, resource, tariff or run identifier"}}
            }
        },
        "/api/reservations/{booking_id}/cancel": {
            "post": {
                "tags": ["Reservations"],
                "summary": "Cancel a PENDING/CONFIRMED reservation (Owner or Admin only; frees GiST BR22)",
                "responses": {"200": {"description": "Cancelled"}, "403": {"description": "Owner/Admin required"}, "404": {"description": "Not found"}}
            }
        }
    }
}

PHASE3_QUERIES = {
    "Q01": {
        "query_id": "Q01",
        "student": "Trần Văn Tiến Đạt (n24dece062)",
        "technique": "Multi-Table JOIN + GROUP BY + HAVING",
        "title": "Lọc tài xế EV có tổng chi tiêu thực trả (PAID) > 100.000 VND kèm tổng kWh sạc",
        "sql": """SELECT u.user_id, u.full_name, ed.membership_tier, ed.wallet_balance,
       COUNT(DISTINCT ps.parking_session_id) AS total_sessions,
       COALESCE(ROUND(SUM(cs.meter_end_kwh - cs.meter_start_kwh), 2), 0.00) AS total_energy_kwh,
       ROUND(SUM(bi.settled_total), 0) AS total_spent_vnd
FROM users u
JOIN ev_drivers ed ON u.user_id = ed.user_id
JOIN vehicles v ON u.user_id = v.owner_user_id
JOIN parking_sessions ps ON v.vehicle_id = ps.vehicle_id
JOIN billing_invoices bi ON ps.parking_session_id = bi.parking_session_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
WHERE bi.payment_status = 'PAID'
GROUP BY u.user_id, u.full_name, ed.membership_tier, ed.wallet_balance
HAVING SUM(bi.settled_total) > 100000.00
ORDER BY total_spent_vnd DESC"""
    },
    "Q02": {
        "query_id": "Q02",
        "student": "Trần Văn Tiến Đạt (n24dece062)",
        "technique": "Correlated Subquery (NOT EXISTS) — BR39 Anti-Squatting",
        "title": "Phát hiện xe điện đỗ chiếm chỗ tại ô sạc EV_CHARGING nhưng không cắm sạc",
        "sql": """SELECT ps.parking_session_id, u.full_name AS driver_name, v.license_plate,
       v.brand || ' ' || v.model AS vehicle_name, sl.station_id, sl.slot_number,
       ps.entry_time, ps.exit_time, ps.parking_fee AS anti_squatting_parking_fee_vnd
FROM parking_sessions ps
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
JOIN parking_slots sl ON ps.slot_id = sl.slot_id
WHERE sl.slot_type = 'EV_CHARGING'
  AND NOT EXISTS (
      SELECT 1 FROM charging_sessions cs WHERE cs.parking_session_id = ps.parking_session_id
  )
ORDER BY ps.parking_fee DESC"""
    },
    "Q03": {
        "query_id": "Q03",
        "student": "Trần Văn Tiến Đạt (n24dece062)",
        "technique": "Common Table Expression (CTE WITH) + Weighted Average — BR40",
        "title": "Phân tích phiên sạc qua nhiều khung giờ ToU và tính đơn giá bình quân gia quyền",
        "sql": """WITH session_segments AS (
    SELECT cbd.charging_session_id, COUNT(cbd.detail_id) AS segment_count,
           ROUND(SUM(cbd.energy_kwh), 2) AS total_segment_kwh,
           ROUND(SUM(cbd.energy_kwh * tp.rate_per_kwh), 0) AS total_energy_cost_vnd,
           ROUND(SUM(cbd.energy_kwh * tp.rate_per_kwh) / NULLIF(SUM(cbd.energy_kwh), 0), 0) AS weighted_avg_rate_vnd
    FROM charging_billing_details cbd
    JOIN tariff_plans tp ON cbd.tariff_id = tp.tariff_id
    GROUP BY cbd.charging_session_id
)
SELECT ss.charging_session_id, ps.parking_session_id, v.license_plate,
       ss.segment_count, ss.total_segment_kwh, ss.weighted_avg_rate_vnd, ss.total_energy_cost_vnd
FROM session_segments ss
JOIN charging_sessions cs ON ss.charging_session_id = cs.charging_session_id
JOIN parking_sessions ps ON cs.parking_session_id = ps.parking_session_id
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
WHERE ss.segment_count >= 1
ORDER BY ss.segment_count DESC, ss.total_energy_cost_vnd DESC"""
    },
    "Q04": {
        "query_id": "Q04",
        "student": "Trần Văn Tiến Đạt (n24dece062)",
        "technique": "Double INNER JOIN trên Subtypes — R01 & R02 Overlapping",
        "title": "Truy xuất người dùng kiêm nhiệm đồng thời cả 2 vai trò Tài xế EV & Kỹ thuật viên trạm",
        "sql": """SELECT u.user_id, u.full_name, u.email, ed.driver_license_no, ed.rfid_card_uid,
       ed.wallet_balance, so.employee_id, so.certification_level, so.assigned_zone
FROM users u
INNER JOIN ev_drivers ed ON u.user_id = ed.user_id
INNER JOIN station_operators so ON u.user_id = so.user_id
ORDER BY u.user_id"""
    },
    "Q05": {
        "query_id": "Q05",
        "student": "Phạm Khánh Duy (n24dece066)",
        "technique": "LEFT JOIN + Conditional Aggregation — BR13 Station Capacity",
        "title": "Báo cáo hạ tầng toàn bộ trạm sạc (kể cả trạm OFFLINE 0 ô đỗ) & tổng doanh thu",
        "sql": """SELECT st.station_id, st.station_name, st.district, st.operational_status,
       COUNT(DISTINCT sl.slot_id) AS total_slots,
       COUNT(DISTINCT CASE WHEN sl.slot_type = 'EV_CHARGING' THEN sl.slot_id END) AS ev_slots,
       COUNT(DISTINCT CASE WHEN sl.slot_type = 'REGULAR_PARKING' THEN sl.slot_id END) AS regular_slots,
       COUNT(DISTINCT CASE WHEN sl.ground_sensor_status = 'FREE' THEN sl.slot_id END) AS available_free_slots,
       COALESCE(ROUND(SUM(bi.settled_total), 0), 0) AS station_settled_revenue_vnd
FROM charging_stations st
LEFT JOIN parking_slots sl ON st.station_id = sl.station_id
LEFT JOIN parking_sessions ps ON sl.slot_id = ps.slot_id
LEFT JOIN billing_invoices bi ON ps.parking_session_id = bi.parking_session_id
GROUP BY st.station_id, st.station_name, st.district, st.operational_status
ORDER BY station_settled_revenue_vnd DESC, st.station_id ASC"""
    },
    "Q06": {
        "query_id": "Q06",
        "student": "Phạm Khánh Duy (n24dece066)",
        "technique": "Scalar Subquery in WHERE — BR36–BR38 Idle Overstay Penalty",
        "title": "Tìm các phiên sạc bị phạt chiếm ô quá giờ (idle_penalty_fee) cao hơn trung bình hệ thống",
        "sql": """SELECT cs.charging_session_id, u.full_name AS customer_name, v.license_plate,
       cs.charging_completed_at, cs.plug_disconnected_at,
       cs.start_soc_pct, cs.end_soc_pct, cs.idle_penalty_fee, cs.charging_status
FROM charging_sessions cs
JOIN parking_sessions ps ON cs.parking_session_id = ps.parking_session_id
JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
WHERE cs.idle_penalty_fee > (SELECT AVG(idle_penalty_fee) FROM charging_sessions)
ORDER BY cs.idle_penalty_fee DESC"""
    },
    "Q07": {
        "query_id": "Q07",
        "student": "Phạm Khánh Duy (n24dece066)",
        "technique": "Window Function RANK() OVER — Slot Energy Ranking",
        "title": "Xếp hạng các trụ sạc EV theo tổng sản lượng điện năng cung cấp (kWh)",
        "sql": """SELECT sl.slot_id, st.station_name, sl.slot_number, ecs.charger_serial_no,
       ecs.charger_tier, ecs.max_power_kw,
       COALESCE(ROUND(SUM(cbd.energy_kwh), 2), 0.00) AS slot_total_kwh,
       RANK() OVER (ORDER BY COALESCE(SUM(cbd.energy_kwh), 0.00) DESC) AS energy_delivery_rank
FROM ev_charging_slots ecs
JOIN parking_slots sl ON ecs.slot_id = sl.slot_id
JOIN charging_stations st ON sl.station_id = st.station_id
LEFT JOIN parking_sessions ps ON sl.slot_id = ps.slot_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
LEFT JOIN charging_billing_details cbd ON cs.charging_session_id = cbd.charging_session_id
GROUP BY sl.slot_id, st.station_name, sl.slot_number, ecs.charger_serial_no, ecs.charger_tier, ecs.max_power_kw
ORDER BY energy_delivery_rank ASC"""
    },
    "Q08": {
        "query_id": "Q08",
        "student": "Phạm Khánh Duy (n24dece066)",
        "technique": "CASE WHEN + LEFT JOIN + GROUP BY — BR25 & BR40 Immutable Tariff",
        "title": "Kiểm toán trạng thái khóa bất biến của từng phiên bản biểu phí (LOCKED vs EDITABLE)",
        "sql": """SELECT tp.tariff_id, tp.station_id, tp.time_block_type,
       tp.start_hour || ' - ' || tp.end_hour AS time_window, tp.rate_per_kwh,
       CASE WHEN COUNT(cbd.detail_id) > 0 THEN 'LOCKED_IMMUTABLE (BR25)' ELSE 'EDITABLE_UNUSED' END AS immutability_status,
       COUNT(cbd.detail_id) AS referenced_segment_count,
       COALESCE(ROUND(SUM(cbd.energy_kwh * tp.rate_per_kwh), 0), 0) AS total_billed_vnd
FROM tariff_plans tp
LEFT JOIN charging_billing_details cbd ON tp.tariff_id = cbd.tariff_id
GROUP BY tp.tariff_id, tp.station_id, tp.time_block_type, tp.start_hour, tp.end_hour, tp.rate_per_kwh
ORDER BY referenced_segment_count DESC, tp.tariff_id ASC"""
    },
    "Q09": {
        "query_id": "Q09",
        "student": "Nguyễn Khắc An (n24dece053)",
        "technique": "BCNF Projection View Reconciliation — BR41–BR44",
        "title": "Đối soát toàn bộ hóa đơn giữa cột snapshot settled_total và View v_billing_invoices_summary",
        "sql": """SELECT v.invoice_id, v.parking_session_id, u.full_name AS customer_name,
       v.energy_charge, v.parking_charge, v.idle_penalty_charge, v.vat_amount,
       v.total_payable AS view_computed_total, v.settled_total AS snapshot_settled_total,
       (v.settled_total - v.total_payable) AS audit_discrepancy_vnd,
       v.payment_status, v.payment_gateway
FROM v_billing_invoices_summary v
JOIN parking_sessions ps ON v.parking_session_id = ps.parking_session_id
JOIN vehicles veh ON ps.vehicle_id = veh.vehicle_id
JOIN users u ON veh.owner_user_id = u.user_id
WHERE v.invoice_id IS NOT NULL
ORDER BY v.invoice_id"""
    },
    "Q10": {
        "query_id": "Q10",
        "student": "Nguyễn Khắc An (n24dece053)",
        "technique": "Multi-JOIN + COALESCE (1:0..1 Relationship R14)",
        "title": "Kiểm toán tỷ lệ hoàn thành đặt chỗ trước sang phiên đỗ thực tế (reservations -> parking_sessions)",
        "sql": """SELECT r.booking_id, u.full_name AS owner_name, v.license_plate, v.vehicle_category,
       sl.slot_number, sl.slot_type, r.scheduled_start, r.actual_checkin, r.booking_status,
       COALESCE(ps.parking_session_id, 'NO_SESSION') AS parking_session_id,
       COALESCE(ps.session_type, 'NO_SESSION_YET') AS resulting_session_type
FROM reservations r
JOIN vehicles v ON r.vehicle_id = v.vehicle_id
JOIN users u ON v.owner_user_id = u.user_id
JOIN parking_slots sl ON r.slot_id = sl.slot_id
LEFT JOIN parking_sessions ps ON r.booking_id = ps.booking_id
ORDER BY r.scheduled_start DESC"""
    },
    "Q11": {
        "query_id": "Q11",
        "student": "Nguyễn Khắc An (n24dece053)",
        "technique": "Disjoint Subtype Polymorphic Join — R04 & R05",
        "title": "Tổng hợp thông số kỹ thuật đội xe lưỡng phân (ELECTRIC vs CONVENTIONAL) & tần suất sạc",
        "sql": """SELECT v.vehicle_id, v.license_plate, v.brand || ' ' || v.model AS vehicle_model,
       v.vehicle_category,
       COALESCE(CAST(ev.battery_capacity_kwh AS TEXT) || ' kWh (' || ev.connector_port_type || ')',
                cv.fuel_type || ' (' || CAST(cv.engine_displacement_cc AS TEXT) || ' cc)') AS technical_spec,
       COUNT(DISTINCT ps.parking_session_id) AS total_parking_visits,
       COUNT(DISTINCT cs.charging_session_id) AS total_charging_sessions
FROM vehicles v
LEFT JOIN electric_vehicles ev ON v.vehicle_id = ev.vehicle_id
LEFT JOIN conventional_vehicles cv ON v.vehicle_id = cv.vehicle_id
LEFT JOIN parking_sessions ps ON v.vehicle_id = ps.vehicle_id
LEFT JOIN charging_sessions cs ON ps.parking_session_id = cs.parking_session_id
GROUP BY v.vehicle_id, v.license_plate, v.brand, v.model, v.vehicle_category,
         ev.battery_capacity_kwh, ev.connector_port_type, cv.fuel_type, cv.engine_displacement_cc
ORDER BY total_charging_sessions DESC, v.vehicle_id ASC"""
    },
    "Q12": {
        "query_id": "Q12",
        "student": "Nguyễn Khắc An (n24dece053)",
        "technique": "CTE (WITH) + Revenue Share Percentage across Gateways",
        "title": "Phân tích hiệu quả thu ngân theo cổng thanh toán (WALLET, VNPAY, MOMO) & tỷ trọng doanh thu",
        "sql": """WITH gateway_metrics AS (
    SELECT payment_gateway, payment_status, COUNT(invoice_id) AS invoice_count,
           ROUND(SUM(energy_charge), 0) AS sum_energy,
           ROUND(SUM(parking_charge), 0) AS sum_parking,
           ROUND(SUM(idle_penalty_charge), 0) AS sum_idle,
           ROUND(SUM(vat_amount), 0) AS sum_vat,
           ROUND(SUM(settled_total), 0) AS sum_settled
    FROM v_billing_invoices_summary
    WHERE invoice_id IS NOT NULL
    GROUP BY payment_gateway, payment_status
)
SELECT payment_gateway, payment_status, invoice_count, sum_energy, sum_parking,
       sum_idle, sum_vat, sum_settled,
       ROUND(sum_settled * 100.0 / (SELECT SUM(settled_total) FROM billing_invoices), 2) AS pct_of_total_revenue
FROM gateway_metrics
ORDER BY sum_settled DESC"""
    }
}

if USE_PG:
    # The demo and the SQL deliverable use the same PostgreSQL query definitions.
    query_blocks = re.split(
        r"^-- \[(Q\d\d)\b[^\n]*\n",
        Path(__file__).with_name("phase3_complex_queries.sql").read_text(encoding="utf-8-sig"),
        flags=re.MULTILINE,
    )
    for query_id, block in zip(query_blocks[1::2], query_blocks[2::2]):
        if query_id in {"Q03", "Q06", "Q07", "Q08", "Q11"}:
            statement = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("--"))
            PHASE3_QUERIES[query_id]["sql"] = statement.strip().removesuffix(";")

FRONTEND_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <title>Smart City EV Charging & Parking — Phase 4 Web Dashboard</title>
  <style>
    * { box-sizing: border-box; font-family: 'Segoe UI', Arial, sans-serif; }
    body { margin: 0; background: #f1f5f9; color: #0f172a; }
    header { background: linear-gradient(135deg, #0f172a, #1e3a8a, #2563eb); color: #fff; padding: 16px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px; box-shadow: 0 4px 12px rgba(0,0,0,0.15); }
    header h1 { margin: 0; font-size: 20px; line-height: 1.3; }
    header .links { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    header .links a { color: #fff; background: rgba(255,255,255,0.12); margin-left: 0; text-decoration: none; font-weight: 600; font-size: 13px; border: 1px solid #60a5fa; padding: 7px 14px; border-radius: 6px; transition: 0.2s; white-space: nowrap; display: inline-block; }
    header .links a:hover { background: #2563eb; }
    .container { max-width: 1340px; margin: 20px auto; padding: 0 20px; display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
    .kpi-grid { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
    @media (max-width: 1100px) {
      .kpi-grid { grid-template-columns: repeat(2, 1fr); gap: 14px; }
    }
    @media (max-width: 880px) {
      header { flex-direction: column; align-items: flex-start; }
      header .links { width: 100%; justify-content: flex-start; }
      .container { grid-template-columns: 1fr; padding: 0 14px; }
      .kpi-grid { grid-template-columns: repeat(2, 1fr); }
    }
    @media (max-width: 580px) {
      .kpi-grid { grid-template-columns: 1fr; }
      header h1 { font-size: 17px; }
    }
    .kpi-card { background: #fff; border-radius: 10px; padding: 16px 20px; border-left: 5px solid #2563eb; box-shadow: 0 2px 8px rgba(15,23,42,0.06); }
    .kpi-card .kpi-label { font-size: 12px; font-weight: 700; color: #64748b; text-transform: uppercase; }
    .kpi-card .kpi-val { font-size: 24px; font-weight: 800; color: #1e3a8a; margin-top: 6px; }
    .kpi-card .kpi-sub { font-size: 12px; color: #059669; font-weight: 600; margin-top: 4px; }
    .card { background: #fff; border-radius: 10px; padding: 18px; box-shadow: 0 2px 8px rgba(15,23,42,0.07); border: 1px solid #e2e8f0; }
    .card.full { grid-column: 1 / -1; }
    h2 { margin: 0 0 12px 0; font-size: 16px; color: #1e3a8a; border-bottom: 2px solid #dbeafe; padding-bottom: 8px; display: flex; justify-content: space-between; align-items: center; }
    table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #e2e8f0; }
    th { background: #f8fafc; color: #334155; font-weight: 700; position: sticky; top: 0; }
    .table-scroll { max-height: 290px; overflow-y: auto; border: 1px solid #e2e8f0; border-radius: 6px; }
    .badge { padding: 3px 8px; border-radius: 12px; font-size: 11px; font-weight: 700; }
    .ONLINE, .PAID, .COMPLETED, .CONFIRMED { background: #dcfce7; color: #166534; }
    .OFFLINE, .UNPAID, .PENDING { background: #fef3c7; color: #92400e; }
    .form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: flex-end; }
    .form-group { display: flex; flex-direction: column; font-size: 12px; font-weight: 600; color: #334155; }
    .form-group input, .form-group select { padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; margin-top: 4px; font-size: 13px; }
    button { background: #2563eb; color: #fff; border: none; padding: 8px 16px; border-radius: 6px; font-weight: 700; cursor: pointer; transition: 0.15s; }
    button:hover { background: #1d4ed8; }
    .preset-row { display: flex; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
    .btn-preset { font-size: 12px; padding: 6px 12px; border-radius: 6px; font-weight: 700; }
    .btn-p1 { background: #16a34a; } .btn-p1:hover { background: #15803d; }
    .btn-p2 { background: #dc2626; } .btn-p2:hover { background: #b91c1c; }
    .btn-p3 { background: #d97706; } .btn-p3:hover { background: #b45309; }
    #alertBox { margin-top: 12px; padding: 10px 14px; border-radius: 6px; font-size: 13px; font-weight: 600; display: none; }
    pre.sql-box { background: #0f172a; color: #38bdf8; padding: 12px 14px; border-radius: 6px; font-size: 12px; overflow-x: auto; margin: 10px 0; font-family: Consolas, monospace; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>⚡ Smart City EV Charging & Parking Management — Phase 3 & Phase 4 Live System</h1>
      <div style="font-size:12px;color:#bfdbfe;margin-top:4px;">Nhóm #01 (Hội Người Cao Tuổi): Trần Văn Tiến Đạt • Phạm Khánh Duy • Nguyễn Khắc An | 16 BCNF Tables | 18 FKs | 2 GiST Exclusions | <span id="db_engine_badge" style="color:#fde047;font-weight:700;">Connecting...</span></div>
    </div>
    <div class="links">
      <a href="/slides" target="_blank">🖥️ Slide Thuyết Trình Nhóm (/slides)</a>
      <a href="/docs" target="_blank">📄 Swagger UI (/docs)</a>
      <a href="/openapi.json" target="_blank">⚙️ OpenAPI JSON</a>
    </div>
  </header>

  <div class="container">
    <!-- 4 KPI CARDS -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Tổng Bản Ghi CSDL (16 Bảng BCNF)</div>
        <div class="kpi-val" id="kpi_records">...</div>
        <div class="kpi-sub">✓ 18 Khóa ngoại R01–R18 &amp; 2 GiST</div>
      </div>
      <div class="kpi-card" style="border-left-color:#16a34a;">
        <div class="kpi-label">Trạm Sạc Đang Hoạt Động</div>
        <div class="kpi-val" id="kpi_stations">...</div>
        <div class="kpi-sub">✓ Tuân thủ BR13 Conditional Slot</div>
      </div>
      <div class="kpi-card" style="border-left-color:#d97706;">
        <div class="kpi-label">Tổng Sản Lượng Điện Đã Cấp</div>
        <div class="kpi-val" id="kpi_energy">...</div>
        <div class="kpi-sub">✓ Bóc tách theo khung giờ ToU (BR40)</div>
      </div>
      <div class="kpi-card" style="border-left-color:#7c3aed;">
        <div class="kpi-label">Tổng Doanh Thu Đã Quyết Toán (PAID)</div>
        <div class="kpi-val" id="kpi_revenue">...</div>
        <div class="kpi-sub">✓ Đối soát Snapshot lệch 0 VND (BR44)</div>
      </div>
    </div>

    <!-- INTERACTIVE TRIGGER DEMO CARD -->
    <div class="card full">
      <h2>
        <span>📅 Demo Đặt chỗ & Kiểm thử Trực tiếp Triggers CSDL (BR20 Chống Trùng lịch & BR49 Chống Xe xăng ICEing)</span>
        <span style="font-size:12px;color:#64748b;font-weight:normal;">Bấm nút Kịch bản mẫu bên dưới để tự động điền và test ngay</span>
      </h2>
      <div class="preset-row">
        <button class="btn-preset btn-p1" onclick="runPreset(1)">🟢 Kịch bản 1: Đặt chỗ Xe Điện Hợp lệ (HTTP 201 Created)</button>
        <button class="btn-preset btn-p2" onclick="runPreset(2)">🔴 Kịch bản 2: Xe Xăng đặt Ô Sạc EV ➔ Trigger BR49 Chặn (HTTP 400)</button>
        <button class="btn-preset btn-p3" onclick="runPreset(3)">🟠 Kịch bản 3: Đặt Trùng Giờ Ô SLT-00003 ➔ Trigger BR20 Chặn (HTTP 400)</button>
      </div>
      <div class="form-row">
        <div class="form-group"><label>Mã Đặt chỗ (booking_id)</label><input id="f_id" value="RSV-DEMO-01" /></div>
        <div class="form-group"><label>Ô Đỗ / Sạc (slot_id)</label>
          <select id="f_slot">
            <option value="SLT-00001">SLT-00001 (EV_CHARGING - Saigon Centre)</option>
            <option value="SLT-00002">SLT-00002 (EV_CHARGING - Saigon Centre)</option>
            <option value="SLT-00003">SLT-00003 (REGULAR_PARKING - Saigon Centre)</option>
            <option value="SLT-00004">SLT-00004 (EV_CHARGING - Sala Thu Thiem)</option>
          </select>
        </div>
        <div class="form-group"><label>Phương tiện (vehicle_id)</label>
          <select id="f_veh">
            <option value="VEH-00001">VEH-00001 (51K-888.88 - VinFast VF8 - ELECTRIC)</option>
            <option value="VEH-00002">VEH-00002 (51K-999.99 - Hyundai Ioniq 5 - ELECTRIC)</option>
            <option value="VEH-00003">VEH-00003 (51G-123.45 - Mazda CX-5 - CONVENTIONAL / XE XĂNG)</option>
            <option value="VEH-00004">VEH-00004 (51K-777.77 - Tesla Model Y - ELECTRIC)</option>
          </select>
        </div>
        <div class="form-group"><label>Bắt đầu (scheduled_start)</label><input id="f_start" value="2026-09-01 08:00:00" /></div>
        <div class="form-group"><label>Kết thúc (scheduled_end)</label><input id="f_end" value="2026-09-01 10:00:00" /></div>
        <button onclick="createReservation()">+ Thực thi Đặt chỗ</button>
      </div>
      <div id="alertBox"></div>
    </div>

    <!-- PHASE 3: 12 COMPLEX SQL QUERIES RUNNER -->
    <div class="card full">
      <h2>
        <span>📊 Phase 3 & Bảo vệ Cá nhân (Individual SQL Defense 15%): Thực thi Trực tiếp 12 Câu Truy vấn Phức tạp (Q01–Q12)</span>
        <span id="q_timing" class="badge ONLINE">Sẵn sàng trên 30,565 bản ghi</span>
      </h2>
      <div class="form-row" style="margin-bottom:10px;">
        <div class="form-group" style="flex:1;">
          <label>Chọn Câu Truy vấn Bảo vệ theo Thành viên Phân công:</label>
          <select id="q_select" onchange="runSelectedQuery()" style="font-weight:700;color:#1e3a8a;">
            <optgroup label="1. Trần Văn Tiến Đạt (n24dece062) — Q01 đến Q04">
              <option value="Q01">Q01 [Đạt]: Multi-JOIN + GROUP BY + HAVING — Lọc tài xế EV chi tiêu > 100k VND & tổng kWh</option>
              <option value="Q02">Q02 [Đạt]: Correlated Subquery (NOT EXISTS) — Phát hiện xe điện đỗ ô sạc nhưng không cắm sạc (BR39)</option>
              <option value="Q03">Q03 [Đạt]: CTE (WITH) + Weighted Average — Phân tích phiên sạc qua nhiều khung giờ ToU (BR40)</option>
              <option value="Q04">Q04 [Đạt]: Double INNER JOIN Subtypes — Người dùng kiêm nhiệm Tài xế EV & Kỹ thuật viên (R01, R02)</option>
            </optgroup>
            <optgroup label="2. Phạm Khánh Duy (n24dece066) — Q05 đến Q08">
              <option value="Q05">Q05 [Duy]: LEFT JOIN + Conditional Aggregation — Báo cáo hạ tầng trạm (kể cả OFFLINE 0 ô - BR13)</option>
              <option value="Q06">Q06 [Duy]: Scalar Subquery in WHERE — Phiên sạc bị phạt chiếm ô (idle_penalty) > trung bình (BR36)</option>
              <option value="Q07">Q07 [Duy]: Window Function RANK() OVER — Xếp hạng trụ sạc theo tổng sản lượng điện năng (kWh)</option>
              <option value="Q08">Q08 [Duy]: CASE WHEN + LEFT JOIN — Kiểm toán khóa bất biến biểu phí (LOCKED_IMMUTABLE BR25)</option>
            </optgroup>
            <optgroup label="3. Nguyễn Khắc An (n24dece053) — Q09 đến Q12">
              <option value="Q09">Q09 [An]: View Reconciliation Audit — Đối soát settled_total vs View v_billing_invoices_summary (BR44)</option>
              <option value="Q10">Q10 [An]: Multi-JOIN + COALESCE (1:0..1) — Kiểm toán tỷ lệ hoàn thành đặt chỗ sang phiên đỗ (R14)</option>
              <option value="Q11">Q11 [An]: Disjoint Polymorphic Join — Tổng hợp thông số đội xe ELECTRIC vs CONVENTIONAL (R04, R05)</option>
              <option value="Q12">Q12 [An]: CTE + Revenue Share % — Hiệu quả thu ngân theo cổng thanh toán (WALLET, VNPAY, MOMO)</option>
            </optgroup>
          </select>
        </div>
        <button onclick="runSelectedQuery()">▶ Chạy Truy vấn SQL</button>
      </div>
      <div style="font-size:12.5px;color:#334155;margin-bottom:6px;">
        <b>Phụ trách bảo vệ:</b> <span id="q_student" style="color:#1d4ed8;font-weight:700;"></span> |
        <b>Kỹ thuật SQL:</b> <span id="q_tech" style="color:#047857;font-weight:700;"></span>
      </div>
      <pre class="sql-box" id="q_sql"></pre>
      <div class="table-scroll">
        <table id="tblQueryResult"><thead></thead><tbody></tbody></table>
      </div>
    </div>

    <div class="card">
      <h2>🏢 Danh sách Trạm sạc & Sức chứa Ô đỗ (BR13)</h2>
      <div class="table-scroll">
        <table id="tblStations"><thead><tr><th>Mã Trạm</th><th>Tên Trạm</th><th>Quận</th><th>Trạng thái</th><th>Tổng Ô</th><th>EV / Thường</th></tr></thead><tbody></tbody></table>
      </div>
    </div>

    <div class="card">
      <h2>⚡ Biểu phí Động Time-of-Use & Khóa Bất biến (BR25)</h2>
      <div class="table-scroll">
        <table id="tblTariffs"><thead><tr><th>Mã Giá</th><th>Trạm</th><th>Khung Giờ</th><th>Giá kWh</th><th>Phạt Idle/p</th><th>Trạng thái Khóa</th></tr></thead><tbody></tbody></table>
      </div>
    </div>

    <div class="card full">
      <h2>
        <span>🧾 Đối soát Hóa đơn Snapshot (settled_total) &amp; Thanh toán Nguyên tử Ví (CTR05 &amp; BR46)</span>
        <span style="display:flex;gap:8px;align-items:center;">
          <select id="inv_status_filter" onchange="loadDashboard()" style="padding:4px 8px;border:1px solid #cbd5e1;border-radius:6px;font-size:12px;">
            <option value="">Tất cả trạng thái</option>
            <option value="UNPAID">Chỉ hóa đơn CHƯA TRẢ (UNPAID)</option>
            <option value="PAID">Chỉ hóa đơn ĐÃ TRẢ (PAID)</option>
          </select>
        </span>
      </h2>
      <div id="payAlertBox" style="display:none;margin-bottom:10px;padding:10px 14px;border-radius:6px;font-size:13px;font-weight:600;"></div>
      <div class="table-scroll">
        <table id="tblInvoices"><thead><tr><th>Mã HĐ</th><th>Khách hàng</th><th>Biển số</th><th>Tiền Điện</th><th>Tiền Đỗ</th><th>Phạt Idle</th><th>VAT 10%</th><th>Tổng View</th><th>Snapshot Chốt</th><th>Lệch</th><th>Trạng thái</th><th>Thanh toán (CTR05/BR46)</th></tr></thead><tbody></tbody></table>
      </div>
    </div>

    <div class="card full">
      <h2>📋 Danh sách Phiếu Đặt chỗ Gần nhất (reservations)</h2>
      <div class="table-scroll">
        <table id="tblReservations"><thead><tr><th>Mã Đặt</th><th>Ô Đỗ</th><th>Loại Ô</th><th>Biển số</th><th>Loại Xe</th><th>Bắt đầu</th><th>Kết thúc</th><th>Trạng thái</th></tr></thead><tbody></tbody></table>
      </div>
    </div>
  </div>

  <script>
    async function loadDashboard() {
      const invStatus = document.getElementById('inv_status_filter')?.value || '';
      const invUrl = invStatus ? `/api/invoices?limit=25&status=${encodeURIComponent(invStatus)}` : '/api/invoices?limit=25';
      const [statRes, stRes, tarRes, invRes, rsvRes] = await Promise.all([
        fetch('/api/stats').then(r => r.json()),
        fetch('/api/stations?limit=20').then(r => r.json()),
        fetch('/api/tariffs?limit=20').then(r => r.json()),
        fetch(invUrl).then(r => r.json()),
        fetch('/api/reservations?limit=20').then(r => r.json())
      ]);
      if (statRes.status === 'success') {
        document.getElementById('db_engine_badge').textContent = statRes.database;
        document.getElementById('kpi_records').textContent = Number(statRes.total_synthetic_records).toLocaleString();
        document.getElementById('kpi_stations').textContent = statRes.business_kpis.active_stations_online + ' / ' + statRes.table_breakdown.charging_stations;
        document.getElementById('kpi_energy').textContent = Number(statRes.business_kpis.total_energy_delivered_kwh).toLocaleString() + ' kWh';
        document.getElementById('kpi_revenue').textContent = (statRes.business_kpis.total_settled_revenue_vnd / 1e6).toFixed(2) + ' Tr VND';
      }
      document.querySelector('#tblStations tbody').innerHTML = stRes.data.map(s =>
        `<tr><td><b>${s.station_id}</b></td><td>${s.station_name}</td><td>${s.district}</td><td><span class="badge ${s.operational_status}">${s.operational_status}</span></td><td><b>${s.total_slots}</b></td><td>${s.ev_charging_slots || 0} EV / ${s.regular_parking_slots || 0} Reg</td></tr>`
      ).join('');
      document.querySelector('#tblTariffs tbody').innerHTML = tarRes.data.map(t =>
        `<tr><td><b>${t.tariff_id}</b></td><td>${t.station_id}</td><td>${t.start_hour}–${t.end_hour} (${t.time_block_type})</td><td>${Number(t.rate_per_kwh).toLocaleString()} đ</td><td>${Number(t.idle_penalty_per_min).toLocaleString()} đ</td><td><span class="badge ${t.is_locked_immutable ? 'ONLINE' : 'OFFLINE'}">${t.is_locked_immutable ? 'LOCKED (BR25)' : 'EDITABLE'}</span></td></tr>`
      ).join('');
      document.querySelector('#tblInvoices tbody').innerHTML = invRes.data.map(i => {
        const payAction = i.payment_status === 'UNPAID'
          ? `<button class="btn-preset btn-p1" style="padding:4px 8px;font-size:11px;margin-right:4px;" onclick="payInvoice('${i.invoice_id}','WALLET')">💳 Trả Ví</button><button class="btn-preset" style="padding:4px 8px;font-size:11px;" onclick="payInvoice('${i.invoice_id}','VNPAY')">🏦 VNPAY</button>`
          : `<span style="color:#059669;font-weight:700;font-size:11.5px;">✓ Đã quyết toán</span>`;
        return `<tr><td><b>${i.invoice_id}</b></td><td>${i.customer_name}</td><td>${i.license_plate}</td><td>${Number(i.energy_charge).toLocaleString()} đ</td><td>${Number(i.parking_charge).toLocaleString()} đ</td><td>${Number(i.idle_penalty_charge).toLocaleString()} đ</td><td>${Number(i.vat_amount).toLocaleString()} đ</td><td><b>${Number(i.total_payable).toLocaleString()} đ</b></td><td><b>${Number(i.settled_total).toLocaleString()} đ</b></td><td>${i.reconciliation_diff} đ</td><td><span class="badge ${i.payment_status}">${i.payment_status} (${i.payment_gateway})</span></td><td>${payAction}</td></tr>`;
      }).join('');
      document.querySelector('#tblReservations tbody').innerHTML = rsvRes.data.map(r =>
        `<tr><td><b>${r.booking_id}</b></td><td>${r.slot_id} (${r.slot_number})</td><td>${r.slot_type}</td><td>${r.license_plate}</td><td>${r.vehicle_category}</td><td>${r.scheduled_start}</td><td>${r.scheduled_end}</td><td><span class="badge ${r.booking_status}">${r.booking_status}</span></td></tr>`
      ).join('');
    }

    async function payInvoice(invoiceId, gateway) {
      const box = document.getElementById('payAlertBox');
      const resp = await fetch(`/api/invoices/${encodeURIComponent(invoiceId)}/pay`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ payment_gateway: gateway })
      });
      const data = await resp.json();
      box.style.display = 'block';
      if (resp.status === 200) {
        box.style.background = '#dcfce7'; box.style.color = '#166534';
        const balInfo = data.remaining_wallet_balance !== null && data.remaining_wallet_balance !== undefined
          ? ` | Số dư ví còn lại: ${Number(data.remaining_wallet_balance).toLocaleString()} VND`
          : '';
        box.textContent = `✅ Thanh toán thành công (HTTP 200): ${data.invoice_id} (${Number(data.settled_total).toLocaleString()} VND qua ${data.payment_gateway})${balInfo}`;
        loadDashboard();
      } else {
        box.style.background = '#fee2e2'; box.style.color = '#991b1b';
        box.textContent = `⛔ Từ chối thanh toán (HTTP ${resp.status}): ` + (data.rule_violation || data.message);
      }
    }

    async function runSelectedQuery() {
      const qid = document.getElementById('q_select').value;
      const res = await fetch('/api/queries/' + qid + '?limit=20').then(r => r.json());
      if (res.status === 'success') {
        document.getElementById('q_student').textContent = res.student;
        document.getElementById('q_tech').textContent = res.technique;
        document.getElementById('q_sql').textContent = res.sql;
        document.getElementById('q_timing').textContent = `⚡ ${res.total_rows.toLocaleString()} dòng kết quả (Hiển thị top ${res.count}) — Thực thi: ${res.execution_time_ms} ms`;
        const thead = document.querySelector('#tblQueryResult thead');
        const tbody = document.querySelector('#tblQueryResult tbody');
        if (res.data.length > 0) {
          const cols = Object.keys(res.data[0]);
          thead.innerHTML = '<tr>' + cols.map(c => `<th>${c}</th>`).join('') + '</tr>';
          tbody.innerHTML = res.data.map(row =>
            '<tr>' + cols.map(c => `<td>${row[c] !== null ? row[c] : '<i>NULL</i>'}</td>`).join('') + '</tr>'
          ).join('');
        } else {
          thead.innerHTML = '';
          tbody.innerHTML = '<tr><td>Không có bản ghi nào.</td></tr>';
        }
      }
    }

    function runPreset(mode) {
      const suffix = Math.floor(100 + Math.random() * 899);
      if (mode === 1) {
        const day = String(Math.floor(10 + Math.random() * 18)).padStart(2, '0');
        const hr = String(Math.floor(8 + Math.random() * 10)).padStart(2, '0');
        const hrEnd = String(Number(hr) + 1).padStart(2, '0');
        document.getElementById('f_id').value = 'RSV-EV-' + suffix;
        document.getElementById('f_slot').value = 'SLT-00001';
        document.getElementById('f_veh').value = 'VEH-00001';
        document.getElementById('f_start').value = `2027-11-${day} ${hr}:00:00`;
        document.getElementById('f_end').value = `2027-11-${day} ${hrEnd}:00:00`;
      } else if (mode === 2) {
        document.getElementById('f_id').value = 'RSV-ICE-' + suffix;
        document.getElementById('f_slot').value = 'SLT-00001';
        document.getElementById('f_veh').value = 'VEH-00003';
        document.getElementById('f_start').value = '2026-11-16 08:00:00';
        document.getElementById('f_end').value = '2026-11-16 10:00:00';
      } else if (mode === 3) {
        document.getElementById('f_id').value = 'RSV-OVP-' + suffix;
        document.getElementById('f_slot').value = 'SLT-00003';
        document.getElementById('f_veh').value = 'VEH-00002';
        document.getElementById('f_start').value = '2025-03-12 14:30:00';
        document.getElementById('f_end').value = '2025-03-12 16:30:00';
      }
      createReservation();
    }

    async function createReservation() {
      const box = document.getElementById('alertBox');
      const body = {
        booking_id: document.getElementById('f_id').value,
        slot_id: document.getElementById('f_slot').value,
        vehicle_id: document.getElementById('f_veh').value,
        scheduled_start: document.getElementById('f_start').value,
        scheduled_end: document.getElementById('f_end').value,
        booking_status: 'CONFIRMED'
      };
      const resp = await fetch('/api/reservations', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
      const data = await resp.json();
      box.style.display = 'block';
      if (resp.status === 201) {
        box.style.background = '#dcfce7'; box.style.color = '#166534';
        box.textContent = '✅ Thành công (HTTP 201 Created): ' + data.message;
        loadDashboard();
      } else {
        box.style.background = '#fee2e2'; box.style.color = '#991b1b';
        box.textContent = '⛔ Bị chặn bởi Trigger CSDL (HTTP 400 Bad Request): ' + (data.rule_violation || data.message);
      }
    }
    loadDashboard();
    runSelectedQuery();
  </script>
</body>
</html>
"""

SWAGGER_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Smart City EV API - Swagger UI (Lab 02 Part C)</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css" />
  <style>
    body { margin: 0; background: #fafafa; font-family: sans-serif; }
    #offline-fallback { display: none; max-width: 1100px; margin: 30px auto; padding: 24px; background: #fff; border-radius: 8px; box-shadow: 0 2px 12px rgba(0,0,0,0.1); }
    .ep-card { border: 1px solid #e2e8f0; border-radius: 6px; margin-bottom: 14px; overflow: hidden; }
    .ep-head { display: flex; align-items: center; padding: 12px 16px; cursor: pointer; background: #f8fafc; }
    .m-badge { font-weight: 700; font-size: 13px; padding: 4px 10px; border-radius: 4px; color: #fff; margin-right: 12px; }
    .m-get { background: #2563eb; }
    .m-post { background: #16a34a; }
    .ep-path { font-family: monospace; font-size: 15px; font-weight: 600; flex: 1; }
    .ep-summary { color: #64748b; font-size: 13px; }
    .ep-body { padding: 16px; border-top: 1px solid #e2e8f0; display: none; background: #fff; }
    .ep-body.open { display: block; }
    .btn-exec { background: #0f172a; color: #fff; border: none; padding: 8px 18px; border-radius: 4px; font-weight: 600; cursor: pointer; }
    .btn-exec:hover { background: #1e293b; }
    pre.res-box { background: #0f172a; color: #38bdf8; padding: 14px; border-radius: 6px; font-size: 12px; max-height: 350px; overflow: auto; margin-top: 12px; }
  </style>
</head>
<body>
  <div id="swagger-ui"></div>
  <div id="offline-fallback">
    <div style="background:#e0f2fe;color:#0369a1;padding:12px 16px;border-radius:6px;margin-bottom:20px;font-size:14px;font-weight:600;">
      ⚡ <b>Offline Mode Active</b>: Loading directly from local OpenAPI 3.0 specification.
    </div>
    <h2>⚡ Smart City EV Charging & Parking Management API (Lab 02 Part C)</h2>
    <p style="color:#64748b;">16 Pure BCNF Tables | 30,500+ Synthetic Records | Enforcing BR01–BR49 & Triggers</p>
    <div id="ep-list"></div>
  </div>

  <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js" onerror="renderOfflineUI()"></script>
  <script>
    let swaggerLoaded = false;
    window.onload = () => {
      if (typeof SwaggerUIBundle !== 'undefined') {
        swaggerLoaded = true;
        window.ui = SwaggerUIBundle({
          url: '/openapi.json',
          dom_id: '#swagger-ui',
        });
      } else {
        renderOfflineUI();
      }
    };
    setTimeout(() => { if (!swaggerLoaded && typeof SwaggerUIBundle === 'undefined') renderOfflineUI(); }, 2000);

    async function renderOfflineUI() {
      document.getElementById('swagger-ui').style.display = 'none';
      const fallback = document.getElementById('offline-fallback');
      fallback.style.display = 'block';
      const res = await fetch('/openapi.json');
      const spec = await res.json();
      const list = document.getElementById('ep-list');
      list.innerHTML = '';

      for (const [path, methods] of Object.entries(spec.paths)) {
        for (const [method, details] of Object.entries(methods)) {
          const mUpper = method.toUpperCase();
          const card = document.createElement('div');
          card.className = 'ep-card';
          card.innerHTML = `
            <div class="ep-head" onclick="this.nextElementSibling.classList.toggle('open')">
              <span class="m-badge m-${method}">${mUpper}</span>
              <span class="ep-path">${path}</span>
              <span class="ep-summary">${details.summary || ''}</span>
            </div>
            <div class="ep-body">
              <p>${details.description || details.summary || ''}</p>
              ${mUpper === 'POST' ? '<textarea id="post_payload" style="width:100%;height:100px;font-family:monospace;padding:8px;border:1px solid #cbd5e1;border-radius:4px;margin-bottom:10px;">' + JSON.stringify(details.requestBody.content['application/json'].schema.properties, null, 2) + '</textarea>' : ''}
              <button class="btn-exec" onclick="execEndpoint(this, '${mUpper}', '${path}')">Execute (Try it out)</button>
              <pre class="res-box" style="display:none;"></pre>
            </div>
          `;
          list.appendChild(card);
        }
      }
    }

    async function execEndpoint(btn, method, path) {
      const parent = btn.parentElement;
      const pre = parent.querySelector('pre.res-box');
      pre.style.display = 'block';
      pre.textContent = 'Executing request...';
      try {
        let url = path.replace('{user_id}', 'USR-00001');
        let options = { method: method };
        if (method === 'POST') {
          const val = parent.querySelector('textarea').value;
          options.headers = { 'Content-Type': 'application/json' };
          options.body = val;
        }
        const t0 = performance.now();
        const resp = await fetch(url, options);
        const data = await resp.json();
        const dt = (performance.now() - t0).toFixed(2);
        pre.textContent = `HTTP ${resp.status} (Response time: ${dt} ms):\n\n` + JSON.stringify(data, null, 2);
      } catch (e) {
        pre.textContent = 'Error: ' + e.message;
      }
    }
  </script>
</body>
</html>
"""


class SmartCityEVAPIHandler(BaseHTTPRequestHandler):
    def _send_json(self, status_code, payload):
        body = json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status_code, html_text):
        body = html_text.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        # Keep console output clean
        pass

    def _get_auth(self, cur, query=None):
        token = self.headers.get("X-Session-Token")
        if not token and query:
            token = query.get("token", [None])[0]
        uid = ACTIVE_SESSIONS.get(token) if token else None
        if not uid:
            return None, None
        profile = _fetch_user_profile(cur, uid)
        if not profile or profile.get("account_status") != "ACTIVE":
            return None, None
        return uid, profile

    def _require_admin(self, cur, query=None):
        uid, profile = self._get_auth(cur, query)
        if not uid:
            self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để truy cập tài nguyên này."})
            return None, None
        if not profile.get("is_system_admin"):
            self._send_json(403, {"status": "error", "message": "Không đủ quyền: Chỉ Quản trị viên (Admin) mới được phép truy cập."})
            return None, None
        return uid, profile

    def _require_operator_or_admin(self, cur, query=None):
        uid, profile = self._get_auth(cur, query)
        if not uid:
            self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để thực hiện thao tác vận hành."})
            return None, None
        if not (profile.get("is_station_operator") or profile.get("is_system_admin")):
            self._send_json(403, {"status": "error", "message": "Không đủ quyền: Chỉ Kỹ thuật viên (Operator) hoặc Admin mới được thao tác."})
            return None, None
        return uid, profile

    def _require_driver(self, cur):
        uid, profile = self._get_auth(cur)
        if not uid:
            self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để tiếp tục."})
            return None
        if not profile["is_ev_driver"]:
            self._send_json(403, {"status": "error", "message": "Thao tác này dành cho tài khoản tài xế."})
            return None
        return uid

    def _require_station_scope(self, cur, profile, station_id):
        station = cur.execute("SELECT district FROM charging_stations WHERE station_id = ?", (station_id,)).fetchone()
        if not station:
            self._send_json(404, {"status": "error", "message": "Không tìm thấy trạm."})
            return False
        district = _operating_district(profile)
        if district is not None and station["district"] != district:
            self._send_json(403, {"status": "error", "message": "Trạm không thuộc khu vực bạn phụ trách."})
            return False
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/":
            portal_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_portal.html")
            if os.path.exists(portal_path):
                with open(portal_path, "r", encoding="utf-8") as pf:
                    return self._send_html(200, pf.read())
            return self._send_html(200, FRONTEND_DASHBOARD_HTML)
        if path == "/docs":
            return self._send_html(200, SWAGGER_UI_HTML)
        if path == "/openapi.json":
            return self._send_json(200, OPENAPI_SPEC)
        if path == "/slides":
            slides_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Slide_Bao_Ve_Do_An_Nhom_01.html")
            if os.path.exists(slides_path):
                with open(slides_path, "r", encoding="utf-8") as sf:
                    return self._send_html(200, sf.read())
            return self._send_html(404, "<h1>Slides file not found</h1>")
        if path in ("/eer_diagram.png", "/relational_schema.png"):
            img_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path.lstrip("/"))
            if os.path.exists(img_path):
                with open(img_path, "rb") as imgf:
                    data = imgf.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        conn = get_db_connection()
        try:
            cur = conn.cursor()

            if path == "/api/health":
                db_label = "smart_city_ev.db (16 Pure BCNF Tables)"
                if USE_PG:
                    cur.execute("SELECT current_database()")
                    pg_db_name = cur.fetchone()[0]
                    db_label = f"PostgreSQL 17 ({pg_db_name} — 16 Pure BCNF Tables)"
                return self._send_json(200, {"status": "success", "database": db_label})

            if path == "/api/simulations/bookings":
                uid, profile = self._require_operator_or_admin(cur)
                if not uid:
                    return
                if not USE_PG:
                    return self._send_json(409, {"status": "error", "message": "Mô phỏng cần chạy máy chủ với PostgreSQL (--pg)."})
                plate = re.sub(r"[\s.-]", "", query.get("plate", [""])[0].upper())
                if not re.fullmatch(r"[A-Z0-9]{1,20}", plate):
                    return self._send_json(400, {"status": "error", "message": "Biển số xe không hợp lệ."})
                cur.execute("""
                    SELECT r.booking_id, v.license_plate, s.station_name, p.slot_number,
                           r.scheduled_start, r.scheduled_end
                    FROM reservations r
                    JOIN vehicles v ON v.vehicle_id = r.vehicle_id
                    JOIN parking_slots p ON p.slot_id = r.slot_id
                    JOIN charging_stations s ON s.station_id = p.station_id
                    WHERE TRANSLATE(UPPER(v.license_plate), ' .-', '') = ?
                      AND s.district = COALESCE(?, s.district)
                      AND s.operational_status = 'ONLINE'
                      AND r.booking_status = 'CONFIRMED'
                      AND r.actual_checkin IS NULL
                      AND r.scheduled_start > CURRENT_TIMESTAMP - INTERVAL '15 minutes'
                      AND NOT EXISTS (SELECT 1 FROM parking_sessions ps WHERE ps.booking_id = r.booking_id)
                    ORDER BY r.scheduled_start DESC, r.booking_id
                """, (plate, _operating_district(profile)))
                return self._send_json(200, {"status": "success", "data": [dict(row) for row in cur.fetchall()]})

            elif path == "/api/queries":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                return self._send_json(200, {
                    "status": "success",
                    "total_queries": len(PHASE3_QUERIES),
                    "data": list(PHASE3_QUERIES.values())
                })

            elif path.startswith("/api/queries/"):
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                import time
                qid = path.split("/api/queries/")[1].upper()
                if qid not in PHASE3_QUERIES:
                    return self._send_json(404, {"status": "error", "message": f"Query {qid} not found (use Q01 to Q12)"})
                qinfo = PHASE3_QUERIES[qid]
                limit, offset = parse_pagination(query, default_limit=20, max_limit=200)
                t0 = time.perf_counter()
                cur.execute(qinfo["sql"])
                all_rows = [dict(r) for r in cur.fetchall()]
                dt_ms = round((time.perf_counter() - t0) * 1000, 2)
                sliced = all_rows[offset:offset + limit]
                return self._send_json(200, {
                    "status": "success",
                    "query_id": qid,
                    "student": qinfo["student"],
                    "technique": qinfo["technique"],
                    "title": qinfo["title"],
                    "sql": qinfo["sql"],
                    "execution_time_ms": dt_ms,
                    "total_rows": len(all_rows),
                    "count": len(sliced),
                    "data": sliced
                })

            elif path == "/api/stats":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                tables = [
                    "charging_stations", "parking_slots", "ev_charging_slots", "regular_parking_slots",
                    "tariff_plans", "users", "ev_drivers", "station_operators",
                    "vehicles", "electric_vehicles", "conventional_vehicles",
                    "reservations", "parking_sessions", "charging_sessions",
                    "charging_billing_details", "billing_invoices"
                ]
                table_counts = {}
                total_records = 0
                for tbl in tables:
                    cur.execute(f"SELECT COUNT(*) FROM {tbl}")
                    cnt = cur.fetchone()[0]
                    table_counts[tbl] = cnt
                    total_records += cnt

                cur.execute("SELECT COALESCE(SUM(energy_kwh), 0.0) FROM charging_billing_details")
                total_energy = round(cur.fetchone()[0], 2)

                cur.execute("SELECT COALESCE(SUM(settled_total), 0.0) FROM billing_invoices WHERE payment_status = 'PAID'")
                total_revenue = round(cur.fetchone()[0], 2)

                cur.execute("SELECT COUNT(*) FROM charging_stations WHERE operational_status = 'ONLINE'")
                active_stations = cur.fetchone()[0]

                db_label = "smart_city_ev.db (16 Pure BCNF Tables)"
                if USE_PG:
                    cur.execute("SELECT current_database()")
                    pg_db_name = cur.fetchone()[0]
                    db_label = f"PostgreSQL 17 ({pg_db_name} — 16 Pure BCNF Tables)"

                return self._send_json(200, {
                    "status": "success",
                    "system": "Smart City EV Charging & Parking Management API",
                    "database": db_label,
                    "total_synthetic_records": total_records,
                    "table_breakdown": table_counts,
                    "business_kpis": {
                        "active_stations_online": active_stations,
                        "total_energy_delivered_kwh": total_energy,
                        "total_settled_revenue_vnd": total_revenue
                    }
                })

            elif path == "/api/me/dashboard":
                token = self.headers.get("X-Session-Token") or query.get("token", [None])[0]
                user_id = ACTIVE_SESSIONS.get(token) if token else None
                if not user_id:
                    return self._send_json(401, {"status": "error", "message": "Chưa đăng nhập hoặc phiên đã hết hạn."})
                profile = _fetch_user_profile(cur, user_id)
                if not profile:
                    return self._send_json(404, {"status": "error", "message": "Không tìm thấy tài khoản."})

                cur.execute("""
                    SELECT v.vehicle_id, v.license_plate, v.brand, v.model, v.vehicle_category,
                           ev.battery_capacity_kwh, ev.max_ac_charge_kw, ev.max_dc_charge_kw, ev.connector_port_type,
                           cv.fuel_type, cv.engine_displacement_cc
                    FROM vehicles v
                    LEFT JOIN electric_vehicles ev ON v.vehicle_id = ev.vehicle_id
                    LEFT JOIN conventional_vehicles cv ON v.vehicle_id = cv.vehicle_id
                    WHERE v.owner_user_id = ?
                    ORDER BY v.vehicle_id DESC
                """, (user_id,))
                my_vehicles = [dict(r) for r in cur.fetchall()]

                cur.execute("""
                    SELECT r.booking_id, r.slot_id, r.vehicle_id, r.scheduled_start, r.scheduled_end,
                           r.actual_checkin, r.booking_status,
                           v.license_plate, v.brand, v.model, v.vehicle_category,
                           sl.slot_number, sl.floor_level, sl.slot_type,
                           st.station_id, st.station_name
                    FROM reservations r
                    JOIN vehicles v ON r.vehicle_id = v.vehicle_id
                    JOIN parking_slots sl ON r.slot_id = sl.slot_id
                    JOIN charging_stations st ON sl.station_id = st.station_id
                    WHERE v.owner_user_id = ?
                    ORDER BY r.created_at DESC, r.booking_id DESC
                    LIMIT 30
                """, (user_id,))
                my_reservations = [dict(r) for r in cur.fetchall()]

                cur.execute("""
                    SELECT vis.invoice_id, vis.parking_session_id,
                           vis.energy_charge, vis.parking_charge, vis.idle_penalty_charge,
                           vis.vat_amount, vis.total_payable, vis.settled_total,
                           (vis.settled_total - vis.total_payable) AS reconciliation_diff,
                           vis.payment_status, vis.payment_gateway, vis.issued_at, vis.paid_at,
                           veh.license_plate, veh.brand, veh.model,
                           st.station_name, sl.slot_number
                    FROM v_billing_invoices_summary vis
                    JOIN parking_sessions ps ON vis.parking_session_id = ps.parking_session_id
                    JOIN vehicles veh ON ps.vehicle_id = veh.vehicle_id
                    JOIN parking_slots sl ON ps.slot_id = sl.slot_id
                    JOIN charging_stations st ON sl.station_id = st.station_id
                    WHERE vis.invoice_id IS NOT NULL AND veh.owner_user_id = ?
                    ORDER BY vis.issued_at DESC, vis.invoice_id DESC
                    LIMIT 30
                """, (user_id,))
                my_invoices = [dict(r) for r in cur.fetchall()]

                loyalty = _compute_loyalty(cur, user_id)
                if profile.get("is_ev_driver"):
                    profile["membership_tier"] = loyalty["computed_tier"]

                return self._send_json(200, {
                    "status": "success",
                    "profile": profile,
                    "loyalty": loyalty,
                    "vehicles": my_vehicles,
                    "reservations": my_reservations,
                    "invoices": my_invoices
                })

            elif path.startswith("/api/stations/") and path.endswith("/impact"):
                uid, profile = self._require_operator_or_admin(cur, query)
                if not uid:
                    return
                station_id = path.split("/api/stations/")[1][:-len("/impact")].strip("/")
                if not self._require_station_scope(cur, profile, station_id):
                    return
                cur.execute("""
                    SELECT
                        COALESCE(SUM(CASE WHEN ps.ground_sensor_status = 'OCCUPIED' THEN 1 ELSE 0 END), 0) AS occupied_slots,
                        (SELECT COUNT(*) FROM parking_sessions pks
                         JOIN parking_slots sl2 ON pks.slot_id = sl2.slot_id
                         WHERE sl2.station_id = ? AND pks.exit_time IS NULL) AS active_sessions,
                        (SELECT COUNT(*) FROM reservations r
                         JOIN parking_slots sl3 ON r.slot_id = sl3.slot_id
                         WHERE sl3.station_id = ? AND r.booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN')) AS upcoming_bookings
                    FROM parking_slots ps
                    WHERE ps.station_id = ?
                """, (station_id, station_id, station_id))
                imp = dict(cur.fetchone())
                return self._send_json(200, {"status": "success", "station_id": station_id, **imp})

            elif path.startswith("/api/stations/") and path.endswith("/detail"):
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                station_id = path.split("/api/stations/")[1][:-len("/detail")].strip("/")
                cur.execute("""
                    SELECT cs.station_id, cs.station_name, cs.street_address, cs.district, cs.city,
                           cs.operational_status,
                           COUNT(ps.slot_id) AS total_slots,
                           SUM(CASE WHEN ps.slot_type = 'EV_CHARGING' THEN 1 ELSE 0 END) AS ev_charging_slots,
                           SUM(CASE WHEN ps.slot_type = 'REGULAR_PARKING' THEN 1 ELSE 0 END) AS regular_parking_slots,
                           SUM(CASE WHEN ps.ground_sensor_status = 'FREE' THEN 1 ELSE 0 END) AS free_slots,
                           SUM(CASE WHEN ps.ground_sensor_status = 'OCCUPIED' THEN 1 ELSE 0 END) AS occupied_slots,
                           SUM(CASE WHEN ps.ground_sensor_status = 'SENSOR_FAULT' THEN 1 ELSE 0 END) AS fault_slots
                    FROM charging_stations cs
                    LEFT JOIN parking_slots ps ON cs.station_id = ps.station_id
                    WHERE cs.station_id = ?
                    GROUP BY cs.station_id
                """, (station_id,))
                st_row = cur.fetchone()
                if not st_row:
                    return self._send_json(404, {"status": "error", "message": f"Không tìm thấy trạm {station_id}."})

                cur.execute("""
                    SELECT
                        COUNT(DISTINCT pk.parking_session_id) AS total_parking_sessions,
                        COUNT(DISTINCT ch.charging_session_id) AS total_charging_sessions,
                        COALESCE((
                            SELECT ROUND(SUM(cbd.energy_kwh), 2)
                            FROM charging_billing_details cbd
                            JOIN charging_sessions ch2 ON cbd.charging_session_id = ch2.charging_session_id
                            JOIN parking_sessions pk2 ON ch2.parking_session_id = pk2.parking_session_id
                            JOIN parking_slots sl2 ON pk2.slot_id = sl2.slot_id
                            WHERE sl2.station_id = ?
                        ), 0) AS total_energy_kwh,
                        COALESCE(SUM(CASE WHEN bi.payment_status = 'PAID' THEN bi.settled_total ELSE 0 END), 0) AS paid_revenue_vnd,
                        SUM(CASE WHEN bi.payment_status = 'UNPAID' THEN 1 ELSE 0 END) AS unpaid_invoices_count
                    FROM parking_slots sl
                    LEFT JOIN parking_sessions pk ON sl.slot_id = pk.slot_id
                    LEFT JOIN charging_sessions ch ON pk.parking_session_id = ch.parking_session_id
                    LEFT JOIN billing_invoices bi ON pk.parking_session_id = bi.parking_session_id
                    WHERE sl.station_id = ?
                """, (station_id, station_id))
                metrics = dict(cur.fetchone())

                cur.execute("""
                    SELECT ps.slot_id, ps.slot_number, ps.floor_level,
                           ps.slot_type, ps.ground_sensor_status, ps.base_hourly_rate,
                           ecs.charger_serial_no, ecs.connector_type, ecs.max_power_kw, ecs.charger_tier,
                           rps.is_covered, rps.size_classification
                    FROM parking_slots ps
                    LEFT JOIN ev_charging_slots ecs ON ps.slot_id = ecs.slot_id
                    LEFT JOIN regular_parking_slots rps ON ps.slot_id = rps.slot_id
                    WHERE ps.station_id = ?
                    ORDER BY ps.slot_type, ps.slot_number
                """, (station_id,))
                slots = [dict(r) for r in cur.fetchall()]

                if USE_PG:
                    cur.execute("""
                        SELECT tp.tariff_id, tp.time_block_type, tp.day_type,
                               tp.start_hour::text AS start_hour,
                               tp.end_hour::text AS end_hour,
                               tp.rate_per_kwh, tp.pure_parking_rate_per_hour,
                               tp.idle_penalty_per_min, tp.grace_period_minutes,
                               (tp.occupancy_used OR EXISTS(SELECT 1 FROM charging_billing_details cbd WHERE cbd.tariff_id = tp.tariff_id)) AS is_locked_immutable
                        FROM tariff_plans tp
                        WHERE tp.station_id = ?
                        ORDER BY tp.day_type, tp.start_hour
                    """, (station_id,))
                else:
                    cur.execute("""
                        SELECT tp.tariff_id, tp.time_block_type, tp.day_type,
                               tp.start_hour, tp.end_hour,
                               tp.rate_per_kwh, tp.pure_parking_rate_per_hour,
                               tp.idle_penalty_per_min, tp.grace_period_minutes,
                               EXISTS(SELECT 1 FROM charging_billing_details cbd WHERE cbd.tariff_id = tp.tariff_id) AS is_locked_immutable
                        FROM tariff_plans tp
                        WHERE tp.station_id = ?
                        ORDER BY tp.day_type, tp.start_hour
                    """, (station_id,))
                tariffs = [dict(r) for r in cur.fetchall()]

                return self._send_json(200, {
                    "status": "success",
                    "station": dict(st_row),
                    "metrics": metrics,
                    "slots": slots,
                    "tariffs": tariffs
                })

            elif path.startswith("/api/stations/") and path.endswith("/slots"):
                station_id = path.split("/api/stations/")[1][:-len("/slots")].strip("/")
                q_start = (query.get("start", [""])[0] or "").replace("T", " ").strip()
                q_end = (query.get("end", [""])[0] or "").replace("T", " ").strip()
                if len(q_start) == 16:
                    q_start += ":00"
                if len(q_end) == 16:
                    q_end += ":00"

                cur.execute("""
                    SELECT ps.slot_id, ps.station_id, ps.slot_number, ps.floor_level,
                           ps.slot_type, ps.ground_sensor_status, ps.base_hourly_rate,
                           ecs.charger_serial_no, ecs.connector_type, ecs.max_power_kw,
                           ecs.charger_tier, ecs.plug_pilot_signal,
                           rps.is_covered, rps.size_classification, rps.has_disabled_access
                    FROM parking_slots ps
                    LEFT JOIN ev_charging_slots ecs ON ps.slot_id = ecs.slot_id
                    LEFT JOIN regular_parking_slots rps ON ps.slot_id = rps.slot_id
                    WHERE ps.station_id = ?
                    ORDER BY ps.slot_type, ps.slot_number
                """, (station_id,))
                rows = [dict(r) for r in cur.fetchall()]

                conflict_ids = set()
                if q_start and q_end:
                    try:
                        dt_s = datetime.datetime.fromisoformat(q_start)
                        dt_e = datetime.datetime.fromisoformat(q_end)
                        if dt_e > dt_s:
                            cur.execute("""
                                SELECT DISTINCT r.slot_id
                                FROM reservations r
                                JOIN parking_slots ps ON r.slot_id = ps.slot_id
                                WHERE ps.station_id = ?
                                  AND r.booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN')
                                  AND r.scheduled_start < ? AND r.scheduled_end > ?
                            """, (station_id, q_end, q_start))
                            conflict_ids = {r[0] for r in cur.fetchall()}
                    except ValueError:
                        pass
                for r in rows:
                    r["is_booked_conflict"] = r["slot_id"] in conflict_ids
                return self._send_json(200, {"status": "success", "station_id": station_id, "count": len(rows), "data": rows})

            elif path == "/api/stations":
                limit, offset = parse_pagination(query, default_limit=50)
                district = None
                if query.get("scope") == ["operator"]:
                    uid, profile = self._require_operator_or_admin(cur)
                    if not uid:
                        return
                    district = _operating_district(profile)
                cur.execute("SELECT COUNT(*) FROM charging_stations WHERE district = COALESCE(?, district)", (district,))
                total_records = cur.fetchone()[0]

                cur.execute("""
                    SELECT cs.station_id, cs.station_name, cs.street_address, cs.district, cs.city,
                           cs.operational_status,
                           COUNT(ps.slot_id) AS total_slots,
                           SUM(CASE WHEN ps.slot_type = 'EV_CHARGING' THEN 1 ELSE 0 END) AS ev_charging_slots,
                           SUM(CASE WHEN ps.slot_type = 'REGULAR_PARKING' THEN 1 ELSE 0 END) AS regular_parking_slots
                    FROM charging_stations cs
                    LEFT JOIN parking_slots ps ON cs.station_id = ps.station_id
                    WHERE cs.district = COALESCE(?, cs.district)
                    GROUP BY cs.station_id
                    ORDER BY cs.station_id
                    LIMIT ? OFFSET ?
                """, (district, limit, offset))
                rows = [dict(r) for r in cur.fetchall()]
                return self._send_json(200, {
                    "status": "success",
                    "total_records": total_records,
                    "limit": limit,
                    "offset": offset,
                    "count": len(rows),
                    "data": rows
                })

            elif path == "/api/tariffs":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                limit, offset = parse_pagination(query, default_limit=50)
                cur.execute("SELECT COUNT(*) FROM tariff_plans")
                total_records = cur.fetchone()[0]

                if USE_PG:
                    cur.execute("""
                        SELECT tp.tariff_id, tp.station_id, tp.time_block_type, tp.day_type,
                               tp.start_hour::text AS start_hour,
                               tp.end_hour::text AS end_hour,
                               tp.rate_per_kwh, tp.pure_parking_rate_per_hour,
                               tp.idle_penalty_per_min, tp.grace_period_minutes,
                               tp.effective_from, tp.effective_to, tp.occupancy_used,
                               (tp.occupancy_used OR EXISTS(SELECT 1 FROM charging_billing_details cbd WHERE cbd.tariff_id = tp.tariff_id)) AS is_locked_immutable
                        FROM tariff_plans tp
                        ORDER BY tp.tariff_id
                        LIMIT ? OFFSET ?
                    """, (limit, offset))
                else:
                    cur.execute("""
                        SELECT tp.*,
                               EXISTS(SELECT 1 FROM charging_billing_details cbd WHERE cbd.tariff_id = tp.tariff_id) AS is_locked_immutable
                        FROM tariff_plans tp
                        ORDER BY tp.tariff_id
                        LIMIT ? OFFSET ?
                    """, (limit, offset))
                rows = [dict(r) for r in cur.fetchall()]
                return self._send_json(200, {
                    "status": "success",
                    "total_records": total_records,
                    "limit": limit,
                    "offset": offset,
                    "count": len(rows),
                    "data": rows
                })

            elif path == "/api/users":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                limit, offset = parse_pagination(query, default_limit=50)
                tier_filter = query.get("tier", [None])[0]

                if tier_filter:
                    cur.execute("SELECT COUNT(*) FROM users u JOIN ev_drivers ed ON u.user_id = ed.user_id WHERE ed.membership_tier = ?", (tier_filter,))
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT u.user_id, u.full_name, u.email, u.phone_number, u.is_system_admin, u.account_status,
                               ed.membership_tier, ed.wallet_balance,
                               so.employee_id, so.certification_level, so.assigned_zone
                        FROM users u
                        LEFT JOIN ev_drivers ed ON u.user_id = ed.user_id
                        LEFT JOIN station_operators so ON u.user_id = so.user_id
                        WHERE ed.membership_tier = ?
                        ORDER BY u.user_id
                        LIMIT ? OFFSET ?
                    """, (tier_filter, limit, offset))
                else:
                    cur.execute("SELECT COUNT(*) FROM users")
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT u.user_id, u.full_name, u.email, u.phone_number, u.is_system_admin, u.account_status,
                               ed.membership_tier, ed.wallet_balance,
                               so.employee_id, so.certification_level, so.assigned_zone
                        FROM users u
                        LEFT JOIN ev_drivers ed ON u.user_id = ed.user_id
                        LEFT JOIN station_operators so ON u.user_id = so.user_id
                        ORDER BY u.user_id
                        LIMIT ? OFFSET ?
                    """, (limit, offset))

                rows = [dict(r) for r in cur.fetchall()]
                return self._send_json(200, {
                    "status": "success",
                    "total_records": total_records,
                    "limit": limit,
                    "offset": offset,
                    "count": len(rows),
                    "data": rows
                })

            elif path.startswith("/api/users/"):
                uid, prof = self._get_auth(cur, query)
                if not uid:
                    return self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để xem hồ sơ người dùng."})
                user_id = path.split("/api/users/")[1]
                if not prof.get("is_system_admin") and uid != user_id:
                    return self._send_json(403, {"status": "error", "message": "Không đủ quyền: Bạn chỉ được xem hồ sơ của chính mình."})
                cur.execute("""
                    SELECT u.user_id, u.full_name, u.email, u.phone_number, u.account_status,
                           COALESCE(ed.membership_tier, 'NONE') AS membership_tier,
                           COALESCE(ed.wallet_balance, 0.0) AS wallet_balance,
                           COUNT(DISTINCT v.vehicle_id) AS vehicle_count,
                           COALESCE(SUM(bi.settled_total), 0.0) AS total_settled_vnd
                    FROM users u
                    LEFT JOIN ev_drivers ed ON u.user_id = ed.user_id
                    LEFT JOIN vehicles v ON u.user_id = v.owner_user_id
                    LEFT JOIN parking_sessions ps ON v.vehicle_id = ps.vehicle_id
                    LEFT JOIN billing_invoices bi ON ps.parking_session_id = bi.parking_session_id
                    WHERE u.user_id = ?
                    GROUP BY u.user_id, ed.membership_tier, ed.wallet_balance
                """, (user_id,))
                row = cur.fetchone()
                if not row:
                    return self._send_json(404, {"status": "error", "message": f"User {user_id} not found"})
                return self._send_json(200, {"status": "success", "data": dict(row)})

            elif path == "/api/reservations":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                limit, offset = parse_pagination(query, default_limit=50)
                status_filter = query.get("status", [None])[0]

                if status_filter:
                    cur.execute("SELECT COUNT(*) FROM reservations WHERE booking_status = ?", (status_filter,))
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT r.*, v.license_plate, v.vehicle_category, ps.slot_number, ps.slot_type
                        FROM reservations r
                        JOIN vehicles v ON r.vehicle_id = v.vehicle_id
                        JOIN parking_slots ps ON r.slot_id = ps.slot_id
                        WHERE r.booking_status = ?
                        ORDER BY r.booking_id DESC
                        LIMIT ? OFFSET ?
                    """, (status_filter, limit, offset))
                else:
                    cur.execute("SELECT COUNT(*) FROM reservations")
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT r.*, v.license_plate, v.vehicle_category, ps.slot_number, ps.slot_type
                        FROM reservations r
                        JOIN vehicles v ON r.vehicle_id = v.vehicle_id
                        JOIN parking_slots ps ON r.slot_id = ps.slot_id
                        ORDER BY r.booking_id DESC
                        LIMIT ? OFFSET ?
                    """, (limit, offset))

                rows = [dict(r) for r in cur.fetchall()]
                return self._send_json(200, {
                    "status": "success",
                    "total_records": total_records,
                    "limit": limit,
                    "offset": offset,
                    "count": len(rows),
                    "data": rows
                })

            elif path == "/api/invoices":
                uid, _ = self._require_admin(cur, query)
                if not uid:
                    return
                limit, offset = parse_pagination(query, default_limit=50)
                status_filter = query.get("status", [None])[0]

                if status_filter:
                    cur.execute("SELECT COUNT(*) FROM billing_invoices WHERE payment_status = ?", (status_filter,))
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT v.*, u.full_name AS customer_name, veh.license_plate,
                               (v.settled_total - v.total_payable) AS reconciliation_diff
                        FROM v_billing_invoices_summary v
                        JOIN parking_sessions ps ON v.parking_session_id = ps.parking_session_id
                        JOIN vehicles veh ON ps.vehicle_id = veh.vehicle_id
                        JOIN users u ON veh.owner_user_id = u.user_id
                        WHERE v.payment_status = ?
                        ORDER BY v.invoice_id
                        LIMIT ? OFFSET ?
                    """, (status_filter, limit, offset))
                else:
                    cur.execute("SELECT COUNT(*) FROM billing_invoices")
                    total_records = cur.fetchone()[0]
                    cur.execute("""
                        SELECT v.*, u.full_name AS customer_name, veh.license_plate,
                               (v.settled_total - v.total_payable) AS reconciliation_diff
                        FROM v_billing_invoices_summary v
                        JOIN parking_sessions ps ON v.parking_session_id = ps.parking_session_id
                        JOIN vehicles veh ON ps.vehicle_id = veh.vehicle_id
                        JOIN users u ON veh.owner_user_id = u.user_id
                        WHERE v.invoice_id IS NOT NULL
                        ORDER BY v.invoice_id
                        LIMIT ? OFFSET ?
                    """, (limit, offset))

                rows = [dict(r) for r in cur.fetchall()]
                return self._send_json(200, {
                    "status": "success",
                    "total_records": total_records,
                    "limit": limit,
                    "offset": offset,
                    "count": len(rows),
                    "data": rows
                })

            else:
                return self._send_json(404, {"status": "error", "message": f"Endpoint {path} not found"})
        finally:
            conn.close()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError:
            return self._send_json(400, {"status": "error", "message": "Invalid JSON body"})
        if not isinstance(payload, dict):
            return self._send_json(400, {"status": "error", "message": "Dữ liệu gửi lên phải là một đối tượng JSON."})

        conn = get_db_connection()
        try:
            cur = conn.cursor()
            if path == "/api/auth/login":
                email = (payload.get("email") or "").strip().lower()
                password = payload.get("password") or ""
                if not email:
                    return self._send_json(400, {"status": "error", "message": "Vui lòng nhập email."})
                cur.execute("SELECT user_id, password_hash, account_status FROM users WHERE LOWER(email) = ?", (email,))
                row = cur.fetchone()
                if not row:
                    return self._send_json(401, {"status": "error", "message": "Email hoặc mật khẩu không đúng (tài khoản mẫu dùng mật khẩu: 123456)."})
                if row["account_status"] != "ACTIVE":
                    return self._send_json(403, {"status": "error", "message": f"Tài khoản đang ở trạng thái {row['account_status']}."})
                if not _verify_password(password, row["password_hash"]):
                    return self._send_json(401, {"status": "error", "message": "Email hoặc mật khẩu không đúng (tài khoản mẫu dùng mật khẩu: 123456)."})
                token = secrets.token_hex(24)
                ACTIVE_SESSIONS[token] = row["user_id"]
                profile = _fetch_user_profile(cur, row["user_id"])
                return self._send_json(200, {"status": "success", "token": token, "profile": profile})

            elif path == "/api/auth/logout":
                token = self.headers.get("X-Session-Token") or payload.get("token")
                if token and token in ACTIVE_SESSIONS:
                    del ACTIVE_SESSIONS[token]
                return self._send_json(200, {"status": "success", "message": "Đã đăng xuất."})

            elif path == "/api/auth/register":
                raw_name = payload.get("full_name")
                full_name = _normalize_name(raw_name) if isinstance(raw_name, str) else None
                email = (payload.get("email") or "").strip().lower()
                phone = (payload.get("phone_number") or "").strip()
                password = payload.get("password") or ""
                license_no = (payload.get("driver_license_no") or "").strip()
                vehicle_cat = (payload.get("vehicle_category") or "ELECTRIC").upper()
                license_plate = re.sub(r"\s+", "", (payload.get("license_plate") or "").strip().upper())
                brand = re.sub(r"\s+", " ", (payload.get("brand") or "").strip())
                model = re.sub(r"\s+", " ", (payload.get("model") or "").strip())

                if not full_name:
                    return self._send_json(400, {"status": "error", "message": "Họ và tên không hợp lệ (2–80 ký tự, không chứa số hoặc ký tự đặc biệt)."})
                if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$", email):
                    return self._send_json(400, {"status": "error", "message": "Email không đúng định dạng (VD: ten@gmail.com)."})
                if not re.fullmatch(r"0[35789][0-9]{8}", phone):
                    return self._send_json(400, {"status": "error", "message": "Số điện thoại phải gồm đúng 10 chữ số VN (bắt đầu bằng 03, 05, 07, 08 hoặc 09; không chứa chữ hay ký tự khác)."})
                if not isinstance(password, str) or len(password) < 6 or re.search(r"\s", password):
                    return self._send_json(400, {"status": "error", "message": "Mật khẩu tối thiểu 6 ký tự và không chứa khoảng trắng."})
                if vehicle_cat not in ("ELECTRIC", "CONVENTIONAL"):
                    return self._send_json(400, {"status": "error", "message": "Loại xe phải là ELECTRIC hoặc CONVENTIONAL."})
                norm_brand = _normalize_brand(brand)
                if not norm_brand:
                    return self._send_json(400, {"status": "error", "message": "Hãng xe phải thuộc danh mục hãng xe hợp lệ (VinFast, Tesla, Hyundai, Kia, BYD, Toyota, Honda, Mazda, BMW, Mercedes-Benz, Ford, Porsche...)."})
                brand = norm_brand
                if not model or len(model) < 1 or len(model) > 50 or not re.match(r"^[A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s\-/.+]*$", model):
                    return self._send_json(400, {"status": "error", "message": "Dòng xe không hợp lệ (1–50 ký tự chữ/số, VD: VF 8 Plus, CX-5, Civic)."})
                if license_plate and not re.match(r"^[0-9]{2}[A-Z][A-Z0-9]?-[0-9]{3}\.?[0-9]{2}$|^[0-9]{2}[A-Z][A-Z0-9]?-[0-9]{4,5}$", license_plate):
                    return self._send_json(400, {"status": "error", "message": "Biển số xe sai định dạng VN (VD: 51K-888.88, 51A-12345, 79N1-98765)."})

                try:
                    if vehicle_cat == "ELECTRIC":
                        raw_batt = payload.get("battery_capacity_kwh")
                        batt_kwh = 75.0 if (raw_batt is None or raw_batt == "") else float(raw_batt)
                        if not 10 <= batt_kwh <= 250:
                            return self._send_json(400, {"status": "error", "message": "Dung lượng pin xe điện phải từ 10 đến 250 kWh."})
                        conn_port = (payload.get("connector_port_type") or "CCS2").strip().upper().replace(" ", "_")
                        if conn_port not in ("CCS2", "TYPE_2", "CHADEMO", "GB_T"):
                            return self._send_json(400, {"status": "error", "message": "Chuẩn cổng sạc phải là CCS2, TYPE_2, CHADEMO hoặc GB_T."})
                    else:
                        fuel_type = (payload.get("fuel_type") or "GASOLINE").upper()
                        if fuel_type not in ("GASOLINE", "DIESEL", "HYBRID"):
                            return self._send_json(400, {"status": "error", "message": "Loại nhiên liệu phải là GASOLINE, DIESEL hoặc HYBRID."})
                        raw_cc = payload.get("engine_displacement_cc")
                        eng_cc = 1998 if (raw_cc is None or raw_cc == "") else _integer_input(raw_cc)
                        if eng_cc < 500 or eng_cc > 8000:
                            return self._send_json(400, {"status": "error", "message": "Dung tích xi-lanh phải từ 500 đến 8000 cc."})
                except (ValueError, TypeError):
                    return self._send_json(400, {"status": "error", "message": "Thông số kỹ thuật xe phải là số hợp lệ."})

                uid = "USR-" + secrets.token_hex(4).upper()
                if not license_no:
                    license_no = "79" + str(secrets.randbelow(8999999999) + 1000000000)
                vid = "VEH-" + secrets.token_hex(4).upper()
                if not license_plate:
                    license_plate = f"51K-{secrets.randbelow(899) + 100}.{secrets.randbelow(89) + 10}"

                try:
                    cur.execute("""
                        INSERT INTO users (user_id, full_name, email, phone_number, password_hash, is_system_admin, account_status)
                        VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE')
                    """, (uid, full_name, email, phone, _hash_password(password), False))
                    cur.execute("""
                        INSERT INTO ev_drivers (user_id, driver_license_no, rfid_card_uid, wallet_balance, membership_tier)
                        VALUES (?, ?, NULL, 0.00, 'STANDARD')
                    """, (uid, license_no))
                    # Atomic parent + subtype insert (enforces ADR-003 DEFERRABLE Total Specialization at COMMIT!)
                    cur.execute("""
                        INSERT INTO vehicles (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (vid, uid, license_plate, brand, model, vehicle_cat))
                    if vehicle_cat == "ELECTRIC":
                        cur.execute("""
                            INSERT INTO electric_vehicles (vehicle_id, battery_capacity_kwh, max_ac_charge_kw, max_dc_charge_kw, connector_port_type)
                            VALUES (?, ?, 11.00, 150.00, ?)
                        """, (vid, batt_kwh, conn_port))
                    else:
                        cur.execute("""
                            INSERT INTO conventional_vehicles (vehicle_id, fuel_type, engine_displacement_cc)
                            VALUES (?, ?, ?)
                        """, (vid, fuel_type, eng_cc))
                    conn.commit()
                    token = secrets.token_hex(24)
                    ACTIVE_SESSIONS[token] = uid
                    profile = _fetch_user_profile(cur, uid)
                    return self._send_json(201, {
                        "status": "created",
                        "message": f"Đăng ký thành công! Đã tạo tài khoản (số dư ví: 0 đ) và đăng ký xe {brand} {model} ({license_plate}).",
                        "token": token,
                        "profile": profile
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    conn.rollback()
                    return self._send_json(400, {"status": "error", "rule_violation": str(e).splitlines()[0]})

            elif path == "/api/vehicles":
                uid = self._require_driver(cur)
                if not uid:
                    return
                vehicle_cat = (payload.get("vehicle_category") or "ELECTRIC").upper()
                license_plate = re.sub(r"\s+", "", (payload.get("license_plate") or "").strip().upper())
                brand = re.sub(r"\s+", " ", (payload.get("brand") or "").strip())
                model = re.sub(r"\s+", " ", (payload.get("model") or "").strip())
                if vehicle_cat not in ("ELECTRIC", "CONVENTIONAL"):
                    return self._send_json(400, {"status": "error", "message": "Loại xe phải là ELECTRIC hoặc CONVENTIONAL."})
                cur.execute("SELECT COUNT(*) FROM vehicles WHERE owner_user_id = ?", (uid,))
                if cur.fetchone()[0] >= MAX_VEHICLES_PER_USER:
                    return self._send_json(400, {"status": "error", "message": f"Mỗi tài khoản chỉ được đăng ký tối đa {MAX_VEHICLES_PER_USER} phương tiện."})
                norm_brand = _normalize_brand(brand)
                if not norm_brand:
                    return self._send_json(400, {"status": "error", "message": "Hãng xe phải thuộc danh mục hãng xe hợp lệ (VinFast, Tesla, Hyundai, Kia, BYD, Toyota, Honda, Mazda, BMW, Mercedes-Benz, Ford, Porsche...)."})
                brand = norm_brand
                if not model or len(model) < 1 or len(model) > 50 or not re.match(r"^[A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s\-/.+]*$", model):
                    return self._send_json(400, {"status": "error", "message": "Dòng xe không hợp lệ (1–50 ký tự chữ/số, VD: VF 9, CX-5, Ioniq 5)."})
                if not license_plate or not re.match(r"^[0-9]{2}[A-Z][A-Z0-9]?-[0-9]{3}\.?[0-9]{2}$|^[0-9]{2}[A-Z][A-Z0-9]?-[0-9]{4,5}$", license_plate):
                    return self._send_json(400, {"status": "error", "message": "Biển số xe sai định dạng VN (VD: 51K-123.99, 51A-12345, 79N1-98765)."})
                try:
                    if vehicle_cat == "ELECTRIC":
                        raw_batt = payload.get("battery_capacity_kwh")
                        batt_kwh = 75.0 if (raw_batt is None or raw_batt == "") else float(raw_batt)
                        if not 10 <= batt_kwh <= 250:
                            return self._send_json(400, {"status": "error", "message": "Dung lượng pin xe điện phải từ 10 đến 250 kWh."})
                        conn_port = (payload.get("connector_port_type") or "CCS2").strip().upper().replace(" ", "_")
                        if conn_port not in ("CCS2", "TYPE_2", "CHADEMO", "GB_T"):
                            return self._send_json(400, {"status": "error", "message": "Chuẩn cổng sạc phải là CCS2, TYPE_2, CHADEMO hoặc GB_T."})
                    else:
                        fuel_type = (payload.get("fuel_type") or "GASOLINE").upper()
                        if fuel_type not in ("GASOLINE", "DIESEL", "HYBRID"):
                            return self._send_json(400, {"status": "error", "message": "Nhiên liệu phải là GASOLINE, DIESEL hoặc HYBRID."})
                        raw_cc = payload.get("engine_displacement_cc")
                        eng_cc = 1998 if (raw_cc is None or raw_cc == "") else _integer_input(raw_cc)
                        if eng_cc < 500 or eng_cc > 8000:
                            return self._send_json(400, {"status": "error", "message": "Dung tích xi-lanh phải từ 500 đến 8000 cc."})
                except (ValueError, TypeError):
                    return self._send_json(400, {"status": "error", "message": "Thông số kỹ thuật xe phải là số hợp lệ."})

                vid = "VEH-" + secrets.token_hex(4).upper()
                try:
                    cur.execute("""
                        INSERT INTO vehicles (vehicle_id, owner_user_id, license_plate, brand, model, vehicle_category)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (vid, uid, license_plate, brand, model, vehicle_cat))
                    if vehicle_cat == "ELECTRIC":
                        cur.execute("""
                            INSERT INTO electric_vehicles (vehicle_id, battery_capacity_kwh, max_ac_charge_kw, max_dc_charge_kw, connector_port_type)
                            VALUES (?, ?, 11.00, 150.00, ?)
                        """, (vid, batt_kwh, conn_port))
                    else:
                        cur.execute("""
                            INSERT INTO conventional_vehicles (vehicle_id, fuel_type, engine_displacement_cc)
                            VALUES (?, ?, ?)
                        """, (vid, fuel_type, eng_cc))
                    conn.commit()
                    return self._send_json(201, {
                        "status": "created",
                        "message": f"Đã thêm phương tiện {brand} {model} ({license_plate}) thành công (tuân thủ ADR-003).",
                        "vehicle_id": vid
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    conn.rollback()
                    return self._send_json(400, {"status": "error", "rule_violation": str(e).splitlines()[0]})

            elif path == "/api/wallet/topup":
                uid = self._require_driver(cur)
                if not uid:
                    return
                raw_val = payload.get("amount")
                if isinstance(raw_val, bool) or isinstance(raw_val, float) or raw_val is None:
                    return self._send_json(400, {"status": "error", "message": "Số tiền nạp phải là số nguyên dương (không nhận số thập phân hoặc kiểu dữ liệu sai)."})
                if isinstance(raw_val, int):
                    amount = decimal.Decimal(raw_val)
                elif isinstance(raw_val, str):
                    s_amt = raw_val.strip()
                    if re.match(r"^\d+$", s_amt):
                        amount = decimal.Decimal(s_amt)
                    elif re.match(r"^\d{1,3}(\.\d{3})+$", s_amt):
                        amount = decimal.Decimal(s_amt.replace(".", ""))
                    else:
                        return self._send_json(400, {"status": "error", "message": "Số tiền nạp chỉ được chứa chữ số nguyên dương (VD: 100000 hoặc 100.000)."})
                else:
                    return self._send_json(400, {"status": "error", "message": "Số tiền nạp không hợp lệ."})
                if amount < decimal.Decimal("10000") or amount > decimal.Decimal("50000000"):
                    return self._send_json(400, {"status": "error", "message": "Số tiền nạp phải từ 10.000 đ đến 50.000.000 đ."})
                if amount % decimal.Decimal("1000") != 0:
                    return self._send_json(400, {"status": "error", "message": "Số tiền nạp phải là bội số của 1.000 đ (VD: 50.000, 150.000)."})
                cur.execute("SELECT wallet_balance FROM ev_drivers WHERE user_id = ?", (uid,))
                drv = cur.fetchone()
                if not drv:
                    return self._send_json(400, {"status": "error", "rule_violation": "CTR05: Tài khoản này chưa có hồ sơ ví Tài xế EV."})
                cur.execute("UPDATE ev_drivers SET wallet_balance = wallet_balance + ? WHERE user_id = ?",
                            (amount if USE_PG else float(amount), uid))
                conn.commit()
                cur.execute("SELECT wallet_balance FROM ev_drivers WHERE user_id = ?", (uid,))
                new_bal = float(cur.fetchone()["wallet_balance"])
                return self._send_json(200, {
                    "status": "success",
                    "message": f"Đã nạp {float(amount):,.0f} VND thành công! Số dư mới: {new_bal:,.0f} VND.",
                    "wallet_balance": new_bal
                })

            elif path.startswith("/api/reservations/") and path.endswith("/cancel"):
                uid, prof = self._get_auth(cur)
                if not uid:
                    return self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để hủy phiếu đặt chỗ."})
                booking_id = path.split("/api/reservations/")[1][:-len("/cancel")].strip("/")
                cur.execute("""
                    SELECT r.booking_status, v.owner_user_id
                    FROM reservations r
                    JOIN vehicles v ON r.vehicle_id = v.vehicle_id
                    WHERE r.booking_id = ?
                """, (booking_id,))
                row = cur.fetchone()
                if not row:
                    return self._send_json(404, {"status": "error", "message": f"Không tìm thấy phiếu đặt chỗ {booking_id}."})
                if not prof.get("is_system_admin") and row["owner_user_id"] != uid:
                    return self._send_json(403, {"status": "error", "message": "Không đủ quyền: Bạn chỉ được hủy phiếu đặt chỗ của chính mình."})
                if row["booking_status"] not in ("PENDING", "CONFIRMED"):
                    return self._send_json(400, {"status": "error", "rule_violation": f"BR23: Không thể hủy phiếu đang ở trạng thái {row['booking_status']}."})
                cur.execute("""
                    UPDATE reservations SET booking_status = 'CANCELLED'
                    WHERE booking_id = ? AND booking_status IN ('PENDING', 'CONFIRMED')
                    RETURNING booking_id
                """, (booking_id,))
                if not cur.fetchone():
                    return self._send_json(409, {"status": "error", "message": "Trạng thái phiếu đã đổi. Hãy tải lại danh sách."})
                conn.commit()
                return self._send_json(200, {
                    "status": "cancelled",
                    "message": f"Đã hủy phiếu {booking_id}. Ô đỗ đã được giải phóng ngay lập tức (BR22).",
                    "booking_id": booking_id
                })

            elif path.startswith("/api/stations/") and path.endswith("/status"):
                uid, profile = self._require_operator_or_admin(cur)
                if not uid:
                    return
                station_id = path.split("/api/stations/")[1][:-len("/status")].strip("/")
                if not self._require_station_scope(cur, profile, station_id):
                    return
                new_status = (payload.get("operational_status") or "").upper()
                if new_status not in ("ONLINE", "OFFLINE", "MAINTENANCE", "RESTRICTED"):
                    return self._send_json(400, {"status": "error", "message": "Trạng thái trạm không hợp lệ."})
                try:
                    cur.execute("UPDATE charging_stations SET operational_status = ? WHERE station_id = ?", (new_status, station_id))
                    conn.commit()
                    return self._send_json(200, {
                        "status": "updated",
                        "message": f"Đã chuyển trạm {station_id} sang trạng thái {new_status}."
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    conn.rollback()
                    return self._send_json(400, {"status": "error", "rule_violation": str(e).splitlines()[0]})

            elif path.startswith("/api/slots/") and path.endswith("/sensor"):
                uid, profile = self._require_operator_or_admin(cur)
                if not uid:
                    return
                slot_id = path.split("/api/slots/")[1][:-len("/sensor")].strip("/")
                new_sensor = (payload.get("ground_sensor_status") or "").upper()
                if new_sensor not in ("FREE", "OCCUPIED", "SENSOR_FAULT"):
                    return self._send_json(400, {"status": "error", "message": "Trạng thái cảm biến không hợp lệ."})
                if not USE_PG:
                    return self._send_json(409, {"status": "error", "message": "Mô phỏng phiên đỗ cần chạy PostgreSQL."})
                try:
                    result = apply_parking_sensor(cur, slot_id, new_sensor, payload.get("license_plate"), _operating_district(profile))
                    conn.commit()
                    return self._send_json(200, {"status": "updated", **result})
                except DemoError as error:
                    conn.rollback()
                    return self._send_json(error.status, {"status": "error", "message": str(error)})
                except PG_ERROR_CLS as error:
                    conn.rollback()
                    return self._send_json(409, {"status": "error", "message": "Không thể ghi sự kiện ô đỗ. Kiểm tra lịch, phiên đang mở và biểu giá rồi thử lại."})

            elif path == "/api/simulations":
                uid, profile = self._require_operator_or_admin(cur)
                if not uid:
                    return
                if not USE_PG:
                    return self._send_json(409, {"status": "error", "message": "Mô phỏng cần chạy máy chủ với PostgreSQL (--pg)."})
                try:
                    receipt, created = run_scenario(cur, payload, district=_operating_district(profile))
                    conn.commit()
                    return self._send_json(201 if created else 200, {"status": "success", "data": receipt})
                except DemoError as error:
                    conn.rollback()
                    return self._send_json(error.status, {"status": "error", "message": str(error)})
                except OverflowError:
                    conn.rollback()
                    return self._send_json(400, {"status": "error", "message": "Khung giờ mô phỏng vượt phạm vi ngày giờ hỗ trợ."})
                except PG_ERROR_CLS as error:
                    conn.rollback()
                    if error.sqlstate in {"23P01", "23505", "40001", "40P01"}:
                        return self._send_json(409, {"status": "error", "message": "CSDL phát hiện xung đột. Hãy kiểm tra lịch và thử lại."})
                    if error.sqlstate == "P0001" or (error.sqlstate or "").startswith("23"):
                        return self._send_json(400, {"status": "error", "rule_violation": error.diag.message_primary})
                    self.log_error("Simulation database error: %s", error)
                    return self._send_json(500, {"status": "error", "message": "Chưa thể lưu kịch bản vào PostgreSQL."})

            elif path == "/api/reservations":
                uid = self._require_driver(cur)
                if not uid:
                    return
                booking_id = (payload.get("booking_id") or "").strip() or ("RSV-" + secrets.token_hex(4).upper())
                payload["booking_id"] = booking_id
                required = ("slot_id", "vehicle_id", "scheduled_start", "scheduled_end")
                for field in required:
                    if not payload.get(field):
                        return self._send_json(400, {"status": "error", "message": f"Missing required field: {field}"})
                if not USE_PG:
                    cur.execute("BEGIN IMMEDIATE")
                # Serialize bookings for the same vehicle before checking different slots.
                lock_vehicle = " FOR UPDATE" if USE_PG else ""
                cur.execute("SELECT owner_user_id FROM vehicles WHERE vehicle_id = ?" + lock_vehicle, (payload["vehicle_id"],))
                v_row = cur.fetchone()
                if not v_row:
                    return self._send_json(404, {"status": "error", "message": f"Không tìm thấy phương tiện {payload['vehicle_id']}."})
                if v_row["owner_user_id"] != uid:
                    return self._send_json(403, {"status": "error", "message": "Không đủ quyền: Bạn chỉ được đặt chỗ bằng phương tiện thuộc tài khoản của mình."})

                start_val = str(payload["scheduled_start"]).replace("T", " ").strip()
                end_val = str(payload["scheduled_end"]).replace("T", " ").strip()
                if len(start_val) == 16:
                    start_val += ":00"
                if len(end_val) == 16:
                    end_val += ":00"
                try:
                    dt_start = datetime.datetime.fromisoformat(start_val)
                    dt_end = datetime.datetime.fromisoformat(end_val)
                except ValueError:
                    return self._send_json(400, {"status": "error", "message": "Định dạng thời gian đặt chỗ không hợp lệ (YYYY-MM-DD HH:MM:SS)."})
                dt_start = dt_start.astimezone(LOCAL_TIME) if dt_start.tzinfo else dt_start.replace(tzinfo=LOCAL_TIME)
                dt_end = dt_end.astimezone(LOCAL_TIME) if dt_end.tzinfo else dt_end.replace(tzinfo=LOCAL_TIME)
                if dt_end <= dt_start:
                    return self._send_json(400, {"status": "error", "rule_violation": "BR20: Thời gian kết thúc phải lớn hơn thời gian bắt đầu."})
                now_local = datetime.datetime.now(LOCAL_TIME)
                if dt_start < now_local - datetime.timedelta(minutes=2):
                    return self._send_json(400, {"status": "error", "rule_violation": "BR20: Không thể đặt chỗ ở thời điểm trong quá khứ."})
                if (dt_end - dt_start).total_seconds() > 24 * 3600:
                    return self._send_json(400, {"status": "error", "rule_violation": "BR20: Thời lượng đặt chỗ tối đa là 24 giờ."})
                status = payload.get("booking_status", "CONFIRMED")
                if status not in ("CONFIRMED", "PENDING"):
                    return self._send_json(400, {"status": "error", "message": "Phiếu mới chỉ được ở trạng thái chờ xác nhận hoặc đã xác nhận."})
                lock_station = " FOR SHARE OF s" if USE_PG else ""
                cur.execute("""
                    SELECT s.operational_status FROM parking_slots p
                    JOIN charging_stations s USING (station_id) WHERE p.slot_id = ?
                """ + lock_station, (payload["slot_id"],))
                station = cur.fetchone()
                if not station:
                    return self._send_json(404, {"status": "error", "message": "Không tìm thấy ô đỗ."})
                if station["operational_status"] != "ONLINE":
                    return self._send_json(409, {"status": "error", "message": "Trạm này đang ngừng nhận đặt chỗ. Hãy chọn trạm khác."})
                start_val = dt_start if USE_PG else dt_start.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
                end_val = dt_end if USE_PG else dt_end.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
                cur.execute("""
                    SELECT 1 FROM reservations WHERE vehicle_id = ? AND slot_id <> ?
                    AND booking_status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN')
                    AND scheduled_start < ? AND scheduled_end > ?
                    LIMIT 1
                """, (payload["vehicle_id"], payload["slot_id"], end_val, start_val))
                if cur.fetchone():
                    return self._send_json(409, {"status": "error", "message": "Xe này đã có lịch đặt ở ô khác trong khung giờ đã chọn. Hãy đổi giờ, đổi xe hoặc hủy lịch cũ."})
                try:
                    cur.execute("""
                        INSERT INTO reservations (booking_id, slot_id, vehicle_id, scheduled_start, scheduled_end, booking_status)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        booking_id,
                        payload["slot_id"],
                        payload["vehicle_id"],
                        start_val,
                        end_val,
                        status
                    ))
                    conn.commit()
                    return self._send_json(201, {
                        "status": "created",
                        "message": f"Reservation {booking_id} created successfully.",
                        "data": payload
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    if USE_PG:
                        conn.rollback()
                    if (
                        USE_PG
                        and getattr(e, "sqlstate", None) == "23P01"
                        and e.diag.constraint_name == "excl_reservations_no_overlap"
                    ):
                        return self._send_json(400, {
                            "status": "error",
                            "rule_violation": "BR20/BR22: Ô đỗ này đã có lịch đặt trùng khung giờ. Vui lòng chọn khung giờ hoặc ô khác."
                        })
                    return self._send_json(400, {
                        "status": "error",
                        "rule_violation": str(e).splitlines()[0]
                    })
            elif path == "/api/tariffs":
                uid, _ = self._require_admin(cur)
                if not uid:
                    return
                station_id = (payload.get("station_id") or "").strip()
                time_block = (payload.get("time_block_type") or "NORMAL_HOURS").upper()
                day_type = (payload.get("day_type") or "WEEKDAY").upper()
                start_hour = (payload.get("start_hour") or "").strip()
                end_hour = (payload.get("end_hour") or "").strip()
                eff_from = (payload.get("effective_from") or "").strip()
                eff_to = (payload.get("effective_to") or "2099-12-31").strip()
                if not station_id or not start_hour or not end_hour or not eff_from:
                    return self._send_json(400, {"status": "error", "message": "Vui lòng nhập đầy đủ Trạm, Khung giờ bắt đầu/kết thúc và Ngày hiệu lực."})
                if len(start_hour) == 5:
                    start_hour += ":00"
                if len(end_hour) == 5:
                    end_hour += ":00"
                try:
                    rate_kwh = float(payload.get("rate_per_kwh", 0))
                    park_hr = float(payload.get("pure_parking_rate_per_hour", 25000))
                    idle_min = float(payload.get("idle_penalty_per_min", 1000))
                    grace_min = _integer_input(payload.get("grace_period_minutes", 15))
                except (ValueError, TypeError):
                    return self._send_json(400, {"status": "error", "message": "Tham số giá điện, phí đỗ, phạt idle và phút ân hạn phải là số hợp lệ."})
                if any(not math.isfinite(rate) or rate < 0 for rate in (rate_kwh, park_hr, idle_min)) or grace_min < 0:
                    return self._send_json(400, {"status": "error", "message": "Các tham số cước phí và ân hạn không được âm."})
                tid = "TAR-" + secrets.token_hex(4).upper()
                try:
                    cur.execute("""
                        INSERT INTO tariff_plans (
                            tariff_id, station_id, time_block_type, day_type,
                            start_hour, end_hour, rate_per_kwh, pure_parking_rate_per_hour,
                            idle_penalty_per_min, grace_period_minutes, effective_from, effective_to
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (tid, station_id, time_block, day_type, start_hour, end_hour,
                          rate_kwh, park_hr, idle_min, grace_min, eff_from, eff_to))
                    conn.commit()
                    return self._send_json(201, {
                        "status": "created",
                        "message": f"Đã thêm biểu giá mới {tid} cho trạm {station_id} ({day_type} {start_hour}–{end_hour}).",
                        "tariff_id": tid
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    conn.rollback()
                    if USE_PG and getattr(e, "sqlstate", None) == "23P01":
                        return self._send_json(400, {"status": "error", "rule_violation": "BR39 (GiST Exclusion): Khung giờ và ngày hiệu lực biểu giá mới bị chồng lấn với một biểu giá đã tồn tại của trạm này."})
                    return self._send_json(400, {"status": "error", "rule_violation": str(e).splitlines()[0]})

            elif path.startswith("/api/invoices/") and path.endswith("/pay"):
                uid, prof = self._get_auth(cur)
                if not uid:
                    return self._send_json(401, {"status": "error", "message": "Vui lòng đăng nhập để thanh toán hóa đơn."})
                invoice_id = path.split("/api/invoices/")[1][:-len("/pay")].strip("/")
                if not invoice_id:
                    return self._send_json(400, {"status": "error", "message": "Missing invoice_id in URL"})

                valid_gateways = ("WALLET", "RFID_PREPAID", "VNPAY", "MOMO", "CREDIT_CARD")
                requested_gw = payload.get("payment_gateway")
                if requested_gw is not None and requested_gw not in valid_gateways:
                    return self._send_json(400, {
                        "status": "error",
                        "rule_violation": f"BR45 Violation: Invalid payment_gateway '{requested_gw}'. Must be one of {valid_gateways}."
                    })

                try:
                    if USE_PG:
                        cur.execute("""
                            SELECT bi.invoice_id, bi.payment_status, bi.payment_gateway, bi.settled_total,
                                   v.owner_user_id
                            FROM billing_invoices bi
                            JOIN parking_sessions ps ON bi.parking_session_id = ps.parking_session_id
                            JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
                            WHERE bi.invoice_id = ?
                            FOR UPDATE OF bi
                        """, (invoice_id,))
                    else:
                        cur.execute("""
                            SELECT bi.invoice_id, bi.payment_status, bi.payment_gateway, bi.settled_total,
                                   v.owner_user_id
                            FROM billing_invoices bi
                            JOIN parking_sessions ps ON bi.parking_session_id = ps.parking_session_id
                            JOIN vehicles v ON ps.vehicle_id = v.vehicle_id
                            WHERE bi.invoice_id = ?
                        """, (invoice_id,))

                    inv = cur.fetchone()
                    if not inv:
                        conn.rollback()
                        return self._send_json(404, {"status": "error", "message": f"Invoice {invoice_id} not found"})

                    # Strict owner-only settlement: even Admin cannot debit another customer's wallet or pay on their behalf
                    if inv["owner_user_id"] != uid:
                        conn.rollback()
                        return self._send_json(403, {"status": "error", "message": "Không đủ quyền: Chỉ chính chủ hóa đơn mới được thanh toán từ tài khoản của mình."})

                    if inv["payment_status"] != "UNPAID":
                        conn.rollback()
                        return self._send_json(400, {
                            "status": "error",
                            "rule_violation": f"BR47 Violation: Invoice {invoice_id} is already {inv['payment_status']} and cannot be paid again."
                        })

                    gateway = requested_gw or inv["payment_gateway"]
                    settled_total = decimal.Decimal(str(inv["settled_total"]))
                    owner_id = inv["owner_user_id"]
                    remaining_balance = None
                    use_points = bool(payload.get("use_points", False))
                    points_used = 0
                    points_discount_vnd = decimal.Decimal("0.00")

                    if use_points:
                        loy_before = _compute_loyalty(cur, owner_id)
                        max_pts_for_inv = int(settled_total // decimal.Decimal("1000"))
                        points_used = min(loy_before["available_points"], max_pts_for_inv)
                        points_discount_vnd = decimal.Decimal(points_used * 1000)

                    net_payable = max(decimal.Decimal("0.00"), settled_total - points_discount_vnd)

                    if gateway == "WALLET":
                        if USE_PG:
                            cur.execute("SELECT wallet_balance FROM ev_drivers WHERE user_id = ? FOR UPDATE", (owner_id,))
                        else:
                            cur.execute("SELECT wallet_balance FROM ev_drivers WHERE user_id = ?", (owner_id,))
                        drv = cur.fetchone()
                        if not drv:
                            conn.rollback()
                            return self._send_json(400, {
                                "status": "error",
                                "rule_violation": f"CTR05 Violation: Owner {owner_id} has no ev_drivers wallet profile for WALLET payment."
                            })
                        current_balance = decimal.Decimal(str(drv["wallet_balance"]))
                        if current_balance < net_payable:
                            conn.rollback()
                            return self._send_json(400, {
                                "status": "error",
                                "rule_violation": f"BR46/CTR05 Violation: Insufficient wallet balance ({current_balance:,.2f} VND < {net_payable:,.2f} VND)."
                            })
                        cur.execute(
                            "UPDATE ev_drivers SET wallet_balance = wallet_balance - ? WHERE user_id = ?",
                            (net_payable if USE_PG else float(net_payable), owner_id)
                        )
                        remaining_balance = current_balance - net_payable

                    cur.execute("""
                        UPDATE billing_invoices
                        SET payment_status = 'PAID',
                            payment_gateway = ?,
                            paid_at = CURRENT_TIMESTAMP
                        WHERE invoice_id = ?
                    """, (gateway, invoice_id))

                    if points_used > 0:
                        REDEEMED_POINTS[owner_id] = REDEEMED_POINTS.get(owner_id, 0) + points_used

                    # Auto-upgrade membership tier based on cumulative PAID spend
                    loy_after = _compute_loyalty(cur, owner_id)
                    cur.execute("UPDATE ev_drivers SET membership_tier = ? WHERE user_id = ?", (loy_after["computed_tier"], owner_id))
                    conn.commit()
                    return self._send_json(200, {
                        "status": "paid",
                        "message": f"Invoice {invoice_id} paid atomically via {gateway}.",
                        "invoice_id": invoice_id,
                        "payment_status": "PAID",
                        "payment_gateway": gateway,
                        "settled_total": settled_total,
                        "points_used": points_used,
                        "points_discount_vnd": points_discount_vnd,
                        "net_charged_vnd": net_payable,
                        "new_membership_tier": loy_after["computed_tier"],
                        "remaining_wallet_balance": remaining_balance
                    })
                except (sqlite3.IntegrityError, PG_ERROR_CLS) as e:
                    conn.rollback()
                    return self._send_json(400, {
                        "status": "error",
                        "rule_violation": str(e).splitlines()[0]
                    })
            else:
                return self._send_json(404, {"status": "error", "message": f"POST {path} not supported"})
        finally:
            conn.close()


def run_automated_api_tests():
    """Start server on an ephemeral port and execute Lab 2 Part C end-to-end API tests (Non-Destructive)."""
    global DB_PATH
    # Ensure database exists without wiping 30k records
    if not os.path.exists(DB_PATH):
        from run_smart_city_ev_simulation import init_database, populate_mock_data
        conn = init_database()
        populate_mock_data(conn)
        conn.close()

    server = HTTPServer(("127.0.0.1", 0), SmartCityEVAPIHandler)
    port = server.server_port
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    print("\n" + "=" * 88)
    print(f"LAB 02 PART C - REST API SERVER & AUTOMATED TEST SUITE ({base_url})")
    print("=" * 88)

    def request_json(method, endpoint, body=None, token=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = {"Content-Type": "application/json"}
        if token:
            hdrs["X-Session-Token"] = token
        req = urllib.request.Request(
            f"{base_url}{endpoint}",
            data=data,
            headers=hdrs,
            method=method
        )
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))
        except urllib.error.URLError:
            # Fallback in-memory HTTP dispatch when outbound socket connect is restricted in sandbox
            import io
            handler = SmartCityEVAPIHandler.__new__(SmartCityEVAPIHandler)
            handler.path = endpoint
            handler.headers = {"Content-Length": str(len(data)) if data else "0"}
            if token:
                handler.headers["X-Session-Token"] = token
            handler.rfile = io.BytesIO(data or b"")
            handler.wfile = io.BytesIO()
            status_holder = [200]
            handler.send_response = lambda code, msg=None: status_holder.__setitem__(0, code)
            handler.send_header = lambda k, v: None
            handler.end_headers = lambda: None
            if method == "GET":
                handler.do_GET()
            elif method == "POST":
                handler.do_POST()
            return status_holder[0], json.loads(handler.wfile.getvalue().decode("utf-8"))

    import shutil
    import tempfile
    orig_db_path = DB_PATH
    tmp_db_path = None
    if not USE_PG:
        tmp_fd, tmp_db_path = tempfile.mkstemp(suffix="_smart_city_ev_test.db")
        os.close(tmp_fd)
        shutil.copyfile(orig_db_path, tmp_db_path)
        DB_PATH = tmp_db_path
    else:
        c = get_db_connection()
        c.cursor().execute("DELETE FROM reservations WHERE booking_id LIKE 'RSV-API-TEST-%'")
        c.commit()
        c.close()

    try:
        # Authenticate as Admin & Driver for RBAC-protected endpoints
        st_adm, res_adm = request_json("POST", "/api/auth/login", {"email": "dung.pham@evcity.vn", "password": "123456"})
        assert st_adm == 200 and res_adm.get("token"), f"Admin login failed: {st_adm} {res_adm}"
        adm_tok = res_adm["token"]

        st_drv, res_drv = request_json("POST", "/api/auth/login", {"email": "an.nguyen@gmail.com", "password": "123456"})
        assert st_drv == 200 and res_drv.get("token"), f"Driver login failed: {st_drv} {res_drv}"
        drv_tok = res_drv["token"]

        # Test 1: GET /api/stats (Demonstrate 30,000+ synthetic records audit)
        status, res = request_json("GET", "/api/stats", token=adm_tok)
        assert status == 200 and res.get("total_synthetic_records", 0) > 0
        total_recs = res["total_synthetic_records"]
        print(f"  [PASS 1] GET /api/stats -> HTTP {status} (Live audit across 16 tables: {total_recs:,} records)")

        # Test 2: GET /api/stations & GET /api/tariffs (including PostgreSQL TIME '24:00:00' serialization)
        status, res = request_json("GET", "/api/stations?limit=5")
        assert status == 200 and len(res["data"]) > 0
        status_t, res_t = request_json("GET", "/api/tariffs?limit=25", token=adm_tok)
        assert status_t == 200 and len(res_t["data"]) > 0
        print(f"  [PASS 2] GET /api/stations & /api/tariffs -> HTTP {status}/{status_t} (Stations: {res['total_records']}, Tariffs: {res_t['total_records']})")

        # Test 3: GET /api/users/USR-00001 (Lab 1 C.8 fn_get_user_details equivalent)
        status, res = request_json("GET", "/api/users/USR-00001", token=drv_tok)
        assert status == 200 and "full_name" in res["data"]
        print(f"  [PASS 3] GET /api/users/USR-00001 -> HTTP {status} (Customer: {res['data']['full_name']}, Total Settled: {res['data']['total_settled_vnd']:,.0f} VND)")

        # Test 4: GET /api/invoices (BR41–BR44 Invoice Reconciliation)
        status, res = request_json("GET", "/api/invoices?limit=50", token=adm_tok)
        assert status == 200 and all(r["reconciliation_diff"] == 0 for r in res["data"])
        print(f"  [PASS 4] GET /api/invoices -> HTTP {status} (Total invoices: {res['total_records']:,}; all sample rows reconciled with 0 VND discrepancy)")

        # Test 5: POST /api/reservations (Valid EV reservation)
        test_rsv_id = "RSV-API-TEST-001"
        status, res = request_json("POST", "/api/reservations", {
            "booking_id": test_rsv_id,
            "slot_id": "SLT-00001",
            "vehicle_id": "VEH-00001",
            "scheduled_start": "2029-01-01 08:00:00",
            "scheduled_end": "2029-01-01 10:00:00",
            "booking_status": "CONFIRMED"
        }, token=drv_tok)
        assert status == 201, f"Expected 201, got {status}: {res}"
        print(f"  [PASS 5] POST /api/reservations (Valid EV) -> HTTP {status}: {res['message']}")

        # Test 6: POST /api/reservations (BR49 Anti-ICEing Trigger Rejection)
        ice_login, ice_account = request_json("POST", "/api/auth/login", {"email": "cuong.le@yahoo.com", "password": "123456"})
        assert ice_login == 200 and ice_account.get("token")
        status, res = request_json("POST", "/api/reservations", {
            "booking_id": "RSV-API-TEST-ICE",
            "slot_id": "SLT-00001",
            "vehicle_id": "VEH-00003",
            "scheduled_start": "2029-02-01 08:00:00",
            "scheduled_end": "2029-02-01 10:00:00",
            "booking_status": "CONFIRMED"
        }, token=ice_account["token"])
        assert status == 400 and "BR49" in res.get("rule_violation", ""), f"Expected 400 BR49, got {status}: {res}"
        print(f"  [PASS 6] POST /api/reservations (ICEing Attempt) -> HTTP {status} Rejected: {res['rule_violation']}")

        # Test 7: POST /api/reservations (BR20 Overlap Trigger Rejection)
        overlap_login, overlap_account = request_json("POST", "/api/auth/login", {"email": "binh.tran@evcity.vn", "password": "123456"})
        assert overlap_login == 200 and overlap_account.get("token")
        status, res = request_json("POST", "/api/reservations", {
            "booking_id": "RSV-API-TEST-OVERLAP",
            "slot_id": "SLT-00001",
            "vehicle_id": "VEH-00002",
            "scheduled_start": "2029-01-01 09:00:00",
            "scheduled_end": "2029-01-01 11:00:00",
            "booking_status": "CONFIRMED"
        }, token=overlap_account["token"])
        assert status == 400 and "BR20" in res.get("rule_violation", ""), f"Expected 400 BR20, got {status}: {res}"
        print(f"  [PASS 7] POST /api/reservations (Overlap Attempt) -> HTTP {status} Rejected: {res['rule_violation']}")

        # Test 8: GET /api/queries/Q01 (Phase 3 SQL Defense Runner)
        status, res = request_json("GET", "/api/queries/Q01?limit=5", token=adm_tok)
        assert status == 200 and res.get("total_rows", 0) > 0
        print(f"  [PASS 8] GET /api/queries/Q01 -> HTTP {status} ({res['total_rows']:,} rows matched in {res['execution_time_ms']} ms)")

        # Test 9: POST /api/invoices/INV-00001/pay (BR47 Reject already-PAID invoice by owner USR-00001)
        status, res = request_json("POST", "/api/invoices/INV-00001/pay", {"payment_gateway": "WALLET"}, token=drv_tok)
        assert status == 400 and "BR47" in res.get("rule_violation", ""), f"Expected 400 BR47, got {status}: {res}"
        print(f"  [PASS 9] POST /api/invoices/INV-00001/pay (Already PAID) -> HTTP {status} Rejected: {res['rule_violation']}")

        # Test 10 & 11: Atomic WALLET payment (CTR05 & BR46) on INV-00003 (33,000 VND, owned by USR-00005 em.hoang@outlook.com)
        st_u5, res_u5 = request_json("POST", "/api/auth/login", {"email": "em.hoang@outlook.com", "password": "123456"})
        assert st_u5 == 200 and res_u5.get("token"), f"USR-00005 login failed: {st_u5} {res_u5}"
        u5_tok = res_u5["token"]

        c_pay = get_db_connection()
        cur_pay = c_pay.cursor()
        cur_pay.execute("SELECT payment_status, payment_gateway, paid_at, settled_total FROM billing_invoices WHERE invoice_id = ?", ("INV-00003",))
        orig_inv3 = dict(cur_pay.fetchone())
        cur_pay.execute("SELECT wallet_balance, membership_tier FROM ev_drivers WHERE user_id = ?", ("USR-00005",))
        orig_u5 = dict(cur_pay.fetchone())
        try:
            # Test 10: Insufficient balance (set wallet to 10,000 < 33,000) -> must reject BR46/CTR05
            cur_pay.execute("UPDATE billing_invoices SET payment_status = 'UNPAID', paid_at = NULL WHERE invoice_id = ?", ("INV-00003",))
            cur_pay.execute("UPDATE ev_drivers SET wallet_balance = 10000.00 WHERE user_id = ?", ("USR-00005",))
            c_pay.commit()
            status, res = request_json("POST", "/api/invoices/INV-00003/pay", {"payment_gateway": "WALLET"}, token=u5_tok)
            assert status == 400 and "BR46/CTR05" in res.get("rule_violation", ""), f"Expected 400 BR46/CTR05, got {status}: {res}"
            print(f"  [PASS 10] POST /api/invoices/INV-00003/pay (Insufficient Balance) -> HTTP {status} Rejected: {res['rule_violation']}")

            # Test 11: Sufficient balance (200,000 >= 33,000) -> atomic debit to 167,000 & mark PAID
            cur_pay.execute("UPDATE ev_drivers SET wallet_balance = 200000.00 WHERE user_id = ?", ("USR-00005",))
            c_pay.commit()
            status, res = request_json("POST", "/api/invoices/INV-00003/pay", {"payment_gateway": "WALLET"}, token=u5_tok)
            assert status == 200 and res.get("payment_status") == "PAID" and abs(float(res.get("remaining_wallet_balance")) - 167000.0) < 0.01, f"Expected 200 PAID bal=167000, got {status}: {res}"
            print(f"  [PASS 11] POST /api/invoices/INV-00003/pay (Atomic WALLET Debit) -> HTTP {status} Paid 33,000 VND (Remaining: {res['remaining_wallet_balance']:,.2f} VND)")
        finally:
            cur_pay.execute("UPDATE billing_invoices SET payment_status = ?, payment_gateway = ?, paid_at = ? WHERE invoice_id = ?",
                            (orig_inv3["payment_status"], orig_inv3["payment_gateway"], orig_inv3["paid_at"], "INV-00003"))
            cur_pay.execute("UPDATE ev_drivers SET wallet_balance = ?, membership_tier = ? WHERE user_id = ?",
                            (orig_u5["wallet_balance"], orig_u5["membership_tier"], "USR-00005"))
            c_pay.commit()
            c_pay.close()

        # Test 12: RBAC & IDOR Protection (Driver blocked from Admin/Operator APIs; Admin also blocked from paying another customer's invoice!)
        s_adm_block, _ = request_json("GET", "/api/stats", token=drv_tok)
        s_op_block, _ = request_json("POST", "/api/stations/STA-00001/status", {"operational_status": "ONLINE"}, token=drv_tok)
        s_idor_user, _ = request_json("GET", "/api/users/USR-00002", token=drv_tok)
        s_adm_pay_other, _ = request_json("POST", "/api/invoices/INV-00003/pay", {"payment_gateway": "WALLET"}, token=adm_tok)
        assert s_adm_block == 403 and s_op_block == 403 and s_idor_user == 403 and s_adm_pay_other == 403, (s_adm_block, s_op_block, s_idor_user, s_adm_pay_other)
        print("  [PASS 12] RBAC & IDOR Guard -> HTTP 403 (Driver blocked from Admin/Operator APIs & Admin blocked from paying customer's wallet)")

        print("=" * 88)
        print("ALL 12 REST API, RBAC/IDOR, ATOMIC PAYMENT & PHASE 3/4 DEFENSE TESTS PASSED PERFECTLY!")
        print("=" * 88)
    finally:
        DB_PATH = orig_db_path
        server.shutdown()
        if USE_PG:
            try:
                c = get_db_connection()
                c.cursor().execute("DELETE FROM reservations WHERE booking_id LIKE 'RSV-API-TEST-%'")
                c.commit()
                c.close()
            except Exception:
                pass
        try:
            if tmp_db_path and os.path.exists(tmp_db_path):
                os.remove(tmp_db_path)
        except Exception:
            pass


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_automated_api_tests()
    else:
        port = 8000
        server = SmartCityEVServer(("127.0.0.1", port), SmartCityEVAPIHandler)
        mode_lbl = f"PostgreSQL 17 ({PG_DSN.rsplit('/', 1)[-1]})" if USE_PG else "SQLite (smart_city_ev.db)"
        print(f"Database Engine Mode:              {mode_lbl}")
        print(f"Smart City EV Live Web Dashboard:  http://127.0.0.1:{port}/")
        print(f"Group Presentation Slide Deck:     http://127.0.0.1:{port}/slides")
        print(f"Interactive Swagger UI Docs:       http://127.0.0.1:{port}/docs")
        print(f"OpenAPI 3.0 Spec (Postman/Apidog): http://127.0.0.1:{port}/openapi.json")
        print("Press Ctrl+C to stop.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
