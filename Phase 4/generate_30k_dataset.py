"""
SMART CITY EV CHARGING & PARKING SYSTEM
Deterministic synthetic fixtures for the Smart City EV database.
Generate a fresh SQLite source for the PostgreSQL import.
"""

import argparse
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from random import Random

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

CENT = Decimal("0.01")
HOLIDAY_FIXTURE = date(2026, 1, 1)
TIMESTAMP = "%Y-%m-%d %H:%M:%S"
TABLES = (
    "users", "ev_drivers", "station_operators", "vehicles", "electric_vehicles",
    "conventional_vehicles", "charging_stations", "tariff_plans", "parking_slots",
    "ev_charging_slots", "regular_parking_slots", "reservations", "parking_sessions",
    "charging_sessions", "charging_billing_details", "billing_invoices",
)

FIRST_NAMES = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng", "Bùi", "Đỗ", "Hồ", "Ngô", "Dương"]
MIDDLE_NAMES = ["Văn", "Thị", "Đức", "Minh", "Quốc", "Thanh", "Hoàng", "Ngọc", "Kim", "Hữu", "Đình", "Anh"]
LAST_NAMES = ["An", "Bình", "Cường", "Dung", "Em", "Giang", "Huy", "Khoa", "Long", "Nam", "Phúc", "Quang", "Sơn", "Tuấn", "Vy"]

DISTRICTS = ["Quận 1", "Quận 3", "Quận 7", "TP. Thủ Đức", "Bình Thạnh", "Phú Nhuận", "Tân Bình", "Gò Vấp", "Quận 10"]
STREETS = ["Nguyễn Huệ", "Lê Lợi", "Hai Bà Trưng", "Nam Kỳ Khởi Nghĩa", "Điện Biên Phủ", "Mai Chí Thọ", "Nguyễn Văn Linh", "Võ Văn Kiệt", "Cách Mạng Tháng 8"]

EV_MODELS = [
    ("VinFast", "VF 8 Plus", 87.7, 11.0, 150.0, "CCS2"),
    ("VinFast", "VF 9 Eco", 123.0, 11.0, 250.0, "CCS2"),
    ("VinFast", "VF e34", 42.0, 7.4, 60.0, "CCS2"),
    ("Tesla", "Model 3 Long Range", 75.0, 11.0, 250.0, "CCS2"),
    ("Tesla", "Model Y", 75.0, 11.0, 250.0, "CCS2"),
    ("Hyundai", "Ioniq 5", 72.6, 11.0, 220.0, "CCS2"),
    ("Kia", "EV6 GT-Line", 77.4, 11.0, 240.0, "CCS2"),
    ("Porsche", "Taycan 4S", 93.4, 22.0, 270.0, "CCS2"),
]

ICE_MODELS = [
    ("Toyota", "Vios G", "GASOLINE", 1496),
    ("Toyota", "Camry 2.5Q", "GASOLINE", 2487),
    ("Honda", "City RS", "GASOLINE", 1498),
    ("Honda", "CR-V", "GASOLINE", 1498),
    ("Mazda", "CX-5 Premium", "GASOLINE", 1998),
    ("Ford", "Ranger Wildtrak", "DIESEL", 1996),
    ("Hyundai", "Santa Fe", "DIESEL", 2151),
]

def round_money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def day_type(day):
    if day == HOLIDAY_FIXTURE:
        return "PUBLIC_HOLIDAY"
    return "WEEKEND" if day.weekday() >= 5 else "WEEKDAY"


def boundary(day, clock):
    if clock == "24:00:00":
        return datetime.combine(day + timedelta(days=1), time.min)
    return datetime.combine(day, time.fromisoformat(clock))


def tariff_at(tariffs_by_station, station_id, instant):
    day = instant.date()
    matches = [
        tariff for tariff in tariffs_by_station[station_id, day_type(day)]
        if tariff[10] <= day.isoformat() <= tariff[11]
        and boundary(day, tariff[4]) <= instant < boundary(day, tariff[5])
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one tariff for {station_id} at {instant}; found {len(matches)}")
    return matches[0]


def tariff_segments(tariffs_by_station, station_id, start, end):
    while start < end:
        tariff = tariff_at(tariffs_by_station, station_id, start)
        stop = min(end, boundary(start.date(), tariff[5]))
        yield start, stop, tariff
        start = stop


def decimal_seconds(start, end):
    elapsed = end - start
    return Decimal(elapsed.days * 86400 + elapsed.seconds) + Decimal(elapsed.microseconds) / 1000000


def premium_parking(tariffs_by_station, station_id, start, end):
    return sum((
        round_money(decimal_seconds(a, b) * Decimal(str(rate[7])) / 3600)
        for a, b, rate in tariff_segments(tariffs_by_station, station_id, start, end)
    ), Decimal(0))


def idle_penalty(tariffs_by_station, station_id, completed, unplugged, end_soc_pct):
    if unplugged <= completed:
        return Decimal(0)
    tariff = tariff_at(tariffs_by_station, station_id, completed)
    grace_minutes = tariff[9] if end_soc_pct == 100 else 10
    start = completed + timedelta(minutes=grace_minutes)
    rate = Decimal(str(tariff[8]))
    return sum((
        round_money(decimal_seconds(a, b) * rate / 60)
        for a, b, _ in tariff_segments(tariffs_by_station, station_id, start, unplugged)
    ), Decimal(0))


def generate_bulk_data(conn, *, seed=1313):
    random = Random(seed)
    cursor = conn.cursor()
    
    print("\n" + "=" * 80)
    print("STARTING BULK DATA GENERATION: TARGETING >25,000 TOTAL RECORDS...")
    print("=" * 80)

    # 1. GENERATE STATIONS (50 stations)
    print("Generating 50 charging stations...")
    stations = [
        ('STA-00001', 'Trạm Sạc Saigon Centre', '65 Lê Lợi, Bến Nghé', 'Quận 1', 'TP. Hồ Chí Minh', 10.7731234, 106.7012345, 'ONLINE', '2025-01-01 00:00:00'),
        ('STA-00002', 'Trạm Sạc Sala Thủ Thiêm', '10 Mai Chí Thọ, An Lợi Đông', 'TP. Thủ Đức', 'TP. Hồ Chí Minh', 10.7719876, 106.7223456, 'ONLINE', '2025-01-01 00:00:00'),
        ('STA-00003', 'Trạm Sạc Phú Mỹ Hưng (Dự án)', '801 Nguyễn Văn Linh, Tân Phú', 'Quận 7', 'TP. Hồ Chí Minh', 10.7295000, 106.7218000, 'OFFLINE', '2025-02-15 00:00:00'),
    ]
    for i in range(4, 51):
        s_id = f"STA-{i:05d}"
        dist = random.choice(DISTRICTS)
        street = f"{random.randint(10, 999)} {random.choice(STREETS)}"
        name = f"Trạm Sạc {dist} #{i}"
        lat = round(10.70 + random.uniform(0.01, 0.20), 7)
        lon = round(106.60 + random.uniform(0.01, 0.20), 7)
        status = 'OFFLINE' if i in (49, 50) else ('MAINTENANCE' if i == 48 else 'ONLINE')
        stations.append((s_id, name, street, dist, 'TP. Hồ Chí Minh', lat, lon, status, '2025-01-01 00:00:00'))
    cursor.executemany("INSERT INTO charging_stations VALUES (?,?,?,?,?,?,?,?,?)", stations)

    # 2. Generate a complete local-day schedule for every station with slots.
    print("Generating Time-of-Use tariff plans...")
    tariffs = [
        ('TAR-00001', 'STA-00001', 'OFF_PEAK_HOURS', 'WEEKDAY', '00:00:00', '06:00:00', 2500.00, 20000.00, 500.00, 30, '2025-01-01', '2099-12-31'),
        ('TAR-00002', 'STA-00001', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '17:00:00', 3500.00, 30000.00, 1000.00, 15, '2025-01-01', '2099-12-31'),
        ('TAR-00003', 'STA-00001', 'PEAK_HOURS',     'WEEKDAY', '17:00:00', '22:00:00', 4500.00, 50000.00, 2000.00, 10, '2025-01-01', '2099-12-31'),
        ('TAR-00004', 'STA-00002', 'NORMAL_HOURS',   'WEEKDAY', '06:00:00', '17:00:00', 3200.00, 25000.00, 1000.00, 15, '2025-01-01', '2099-12-31'),
        ('TAR-00005', 'STA-00001', 'OFF_PEAK_HOURS', 'WEEKDAY', '22:00:00', '24:00:00', 2700.00, 20000.00, 600.00, 20, '2025-01-01', '2099-12-31'),
        ('TAR-00006', 'STA-00002', 'OFF_PEAK_HOURS', 'WEEKDAY', '00:00:00', '06:00:00', 2400.00, 18000.00, 500.00, 25, '2025-01-01', '2099-12-31'),
        ('TAR-00007', 'STA-00002', 'PEAK_HOURS',     'WEEKDAY', '17:00:00', '22:00:00', 4200.00, 40000.00, 1500.00, 10, '2025-01-01', '2099-12-31'),
        ('TAR-00008', 'STA-00002', 'OFF_PEAK_HOURS', 'WEEKDAY', '22:00:00', '24:00:00', 2600.00, 18000.00, 600.00, 20, '2025-01-01', '2099-12-31'),
    ]
    t_idx = 9
    for s in stations:
        if s[0] in ('STA-00001', 'STA-00002', 'STA-00003', 'STA-00049', 'STA-00050'):
            continue
        tariffs.append((f"TAR-{t_idx:05d}", s[0], 'OFF_PEAK_HOURS', 'WEEKDAY', '00:00:00', '06:00:00', 2600.00, 20000.00, 600.00, 20, '2025-01-01', '2099-12-31'))
        t_idx += 1
        tariffs.append((f"TAR-{t_idx:05d}", s[0], 'NORMAL_HOURS', 'WEEKDAY', '06:00:00', '17:00:00', 3600.00, 30000.00, 1200.00, 15, '2025-01-01', '2099-12-31'))
        t_idx += 1
        tariffs.append((f"TAR-{t_idx:05d}", s[0], 'PEAK_HOURS', 'WEEKDAY', '17:00:00', '22:00:00', 4600.00, 45000.00, 1800.00, 10, '2025-01-01', '2099-12-31'))
        t_idx += 1
        tariffs.append((f"TAR-{t_idx:05d}", s[0], 'OFF_PEAK_HOURS', 'WEEKDAY', '22:00:00', '24:00:00', 2800.00, 20000.00, 800.00, 15, '2025-01-01', '2099-12-31'))
        t_idx += 1
    weekend_blocks = (
        ('OFF_PEAK_HOURS', '00:00:00', '06:00:00', 2400.00, 18000.00, 500.00, 25),
        ('NORMAL_HOURS', '06:00:00', '17:00:00', 3300.00, 25000.00, 1000.00, 15),
        ('PEAK_HOURS', '17:00:00', '22:00:00', 4300.00, 40000.00, 1500.00, 10),
        ('OFF_PEAK_HOURS', '22:00:00', '24:00:00', 2600.00, 18000.00, 600.00, 20),
    )
    billable_station_ids = sorted({row[1] for row in tariffs})
    for st_id in billable_station_ids:
        for kind, first, last in (
            ('WEEKEND', '2025-01-01', '2099-12-31'),
            ('PUBLIC_HOLIDAY', HOLIDAY_FIXTURE.isoformat(), HOLIDAY_FIXTURE.isoformat()),
        ):
            for block, start, end, energy, parking, idle, grace in weekend_blocks:
                tariffs.append((f"TAR-{t_idx:05d}", st_id, block, kind, start, end,
                                energy, parking, idle, grace, first, last))
                t_idx += 1
    tariffs_by_station = defaultdict(list)
    for tariff in tariffs:
        tariffs_by_station[tariff[1], tariff[3]].append(tariff)
    cursor.executemany("INSERT INTO tariff_plans VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", tariffs)

    # 3. Generate slots and hardware without skipping any ONLINE station.
    print("Generating parking bays & charger hardware specs...")
    slots = [
        ('SLT-00001', 'STA-00001', 'A-01', 'B1', 'EV_CHARGING', 'FREE', 15000.00),
        ('SLT-00002', 'STA-00001', 'A-02', 'B1', 'EV_CHARGING', 'OCCUPIED', 15000.00),
        ('SLT-00003', 'STA-00001', 'B-01', 'B2', 'REGULAR_PARKING', 'FREE', 10000.00),
        ('SLT-00004', 'STA-00002', 'C-01', 'B1', 'EV_CHARGING', 'FREE', 12000.00),
    ]
    ev_slots = [
        ('SLT-00001', 'SN-ABB-150-001', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'UNPLUGGED'),
        ('SLT-00002', 'SN-ABB-150-002', 'CCS2', 150.00, 'DC_ULTRA_FAST', 'PLUGGED_CHARGING'),
        ('SLT-00004', 'SN-SCH-022-001', 'TYPE_2', 22.00, 'AC_LEVEL_2', 'UNPLUGGED'),
    ]
    reg_slots = [
        ('SLT-00003', 1, 'LARGE_SUV', 1),
    ]

    slot_count = 5
    # Skip STA-00003 and last 2 stations to satisfy BR13 (OFFLINE stations have 0 slots)
    active_stations = [s for s in stations if s[0] not in ('STA-00003', 'STA-00049', 'STA-00050')]
    for st in active_stations:
        num_slots = 20 if st[0] in ('STA-00001', 'STA-00002') else random.randint(15, 24)
        start_bay = 3 if st[0] == 'STA-00001' else (2 if st[0] == 'STA-00002' else 1)
        for b in range(start_bay, num_slots + 1):
            s_id = f"SLT-{slot_count:05d}"
            bay_no = f"P-{b:02d}"
            floor = random.choice(['B1', 'B2'])
            is_ev = (random.random() < 0.70)
            stype = 'EV_CHARGING' if is_ev else 'REGULAR_PARKING'
            sensor = random.choice(['FREE', 'FREE', 'OCCUPIED', 'FREE'])
            rate = 15000.00 if is_ev else 10000.00
            slots.append((s_id, st[0], bay_no, floor, stype, sensor, rate))

            if is_ev:
                tier = random.choice(['DC_ULTRA_FAST', 'DC_FAST', 'AC_LEVEL_2'])
                kw = 180.0 if tier == 'DC_ULTRA_FAST' else (60.0 if tier == 'DC_FAST' else 22.0)
                conn_type = 'CCS2' if 'DC' in tier else 'TYPE_2'
                pilot = 'PLUGGED_CHARGING' if sensor == 'OCCUPIED' else 'UNPLUGGED'
                ev_slots.append((s_id, f"SN-CHG-{slot_count:05d}", conn_type, kw, tier, pilot))
            else:
                cov = random.choice([1, 1, 0])
                sz = random.choice(['STANDARD', 'COMPACT', 'LARGE_SUV'])
                dis = random.choice([0, 0, 0, 1])
                reg_slots.append((s_id, cov, sz, dis))

            slot_count += 1

    cursor.executemany("INSERT INTO parking_slots VALUES (?,?,?,?,?,?,?)", slots)
    cursor.executemany("INSERT INTO ev_charging_slots VALUES (?,?,?,?,?,?)", ev_slots)
    cursor.executemany("INSERT INTO regular_parking_slots VALUES (?,?,?,?)", reg_slots)
    slot_by_id = {row[0]: row for row in slots}

    # 4. GENERATE USERS, DRIVERS & OPERATORS (5,000 users)
    print("Generating 5,000 user accounts & role profiles...")
    users = [
        ('USR-00001', 'an.nguyen@gmail.com', '+84901112233', 'Nguyễn Văn An', '$2b$12$hash1', 0, 'ACTIVE', '2025-01-10 08:00:00'),
        ('USR-00002', 'binh.tran@evcity.vn', '+84902223344', 'Trần Thanh Bình', '$2b$12$hash2', 0, 'ACTIVE', '2025-01-12 08:30:00'),
        ('USR-00003', 'cuong.le@yahoo.com', '+84903334455', 'Lê Hoàng Cường', '$2b$12$hash3', 0, 'ACTIVE', '2025-01-15 09:00:00'),
        ('USR-00004', 'dung.pham@evcity.vn', '+84904445566', 'Phạm Thị Dung', '$2b$12$hash4', 1, 'ACTIVE', '2025-01-01 07:00:00'),
        ('USR-00005', 'em.hoang@outlook.com', '+84905556677', 'Hoàng Minh Em', '$2b$12$hash5', 0, 'ACTIVE', '2025-02-01 10:00:00'),
        ('USR-00006', 'khoa.vo@evcity.vn', '+84906667788', 'Võ Minh Khoa', '$2b$12$hash6', 0, 'ACTIVE', '2025-01-05 08:00:00'),
    ]
    ev_drivers = [
        ('USR-00001', '790123456789', 'RFID-AA11BB22', 1500000.00, 'GOLD'),
        ('USR-00002', '790222333444', 'RFID-EE55FF66', 850000.00, 'SILVER'),
        ('USR-00003', '790987654321', 'RFID-CC33DD44', 500000.00, 'STANDARD'),
        ('USR-00005', '790555666777', None, 200000.00, 'PLATINUM'),
    ]
    operators = [
        ('USR-00002', 'EMP-SG-001', 'LEVEL_2_HVAC_DC', 'Quận 1 - Trung tâm', '+84909998877'),
        ('USR-00004', 'EMP-SG-002', 'MASTER_TECHNICIAN', 'TP. Thủ Đức - Khu CNC', '+84908887766'),
        ('USR-00006', 'EMP-SG-003', 'LEVEL_2_HVAC_DC', 'Quận 7 - Phú Mỹ Hưng', '+84907776655'),
    ]

    for u_idx in range(7, 5001):
        uid = f"USR-{u_idx:05d}"
        fn = f"{random.choice(FIRST_NAMES)} {random.choice(MIDDLE_NAMES)} {random.choice(LAST_NAMES)}"
        em = f"user{u_idx}_{random.randint(100,999)}@smartcity.vn"
        ph = f"+849{u_idx:08d}"
        pw = "$2b$12$syntheticpasswordhash"
        admin = 0
        status = 'ACTIVE' if random.random() < 0.98 else 'SUSPENDED'
        dt = f"2025-01-{random.randint(1,28):02d} {random.randint(0,23):02d}:00:00"
        users.append((uid, em, ph, fn, pw, admin, status, dt))

        # 90% are EV drivers
        if random.random() < 0.90:
            lic = f"79{u_idx:010d}"
            rfid = f"RFID-{u_idx:08X}" if random.random() < 0.80 else None
            bal = round(random.uniform(50000, 3000000), 2)
            tier = random.choice(['STANDARD', 'STANDARD', 'SILVER', 'GOLD', 'PLATINUM'])
            ev_drivers.append((uid, lic, rfid, bal, tier))

        # 3% are operators
        if u_idx <= 80 or (u_idx > 80 and random.random() < 0.02):
            emp = f"EMP-SG-{u_idx:04d}"
            cert = random.choice(['LEVEL_1_BASIC', 'LEVEL_2_HVAC_DC', 'MASTER_TECHNICIAN'])
            zone = random.choice(DISTRICTS)
            contact = f"+8498{u_idx:07d}"
            operators.append((uid, emp, cert, zone, contact))

    cursor.executemany("INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", users)
    cursor.executemany("INSERT INTO ev_drivers VALUES (?,?,?,?,?)", ev_drivers)
    cursor.executemany("INSERT INTO station_operators VALUES (?,?,?,?,?)", operators)

    # 5. GENERATE VEHICLES (6,000 vehicles)
    print("Generating 6,000 vehicles (EVs and Conventional)...")
    vehicles = [
        ('VEH-00001', 'USR-00001', '51K-888.88', 'VinFast', 'VF 8 Plus', 'ELECTRIC'),
        ('VEH-00002', 'USR-00002', '51K-999.99', 'Hyundai', 'Ioniq 5', 'ELECTRIC'),
        ('VEH-00003', 'USR-00003', '51G-123.45', 'Mazda', 'CX-5', 'CONVENTIONAL'),
        ('VEH-00004', 'USR-00005', '51K-777.77', 'Tesla', 'Model Y', 'ELECTRIC'),
        ('VEH-00005', 'USR-00001', '51G-668.88', 'Honda', 'CR-V', 'CONVENTIONAL'),
    ]
    electric_vehs = [
        ('VEH-00001', 87.70, 11.00, 150.00, 'CCS2'),
        ('VEH-00002', 72.60, 11.00, 220.00, 'CCS2'),
        ('VEH-00004', 75.00, 11.00, 250.00, 'CCS2'),
    ]
    conv_vehs = [
        ('VEH-00003', 'GASOLINE', 1998),
        ('VEH-00005', 'GASOLINE', 1498),
    ]

    ev_driver_ids = [d[0] for d in ev_drivers]
    all_user_ids = [u[0] for u in users]

    for v_idx in range(6, 6001):
        vid = f"VEH-{v_idx:05d}"
        is_ev = (random.random() < 0.75)
        owner = random.choice(ev_driver_ids) if is_ev else random.choice(all_user_ids)
        prefix = random.choice(['51K', '51G', '51H', '50E', '60A', '72A'])
        plate = f"{prefix}-{v_idx:05d}"

        if is_ev:
            m = random.choice(EV_MODELS)
            vehicles.append((vid, owner, plate, m[0], m[1], 'ELECTRIC'))
            electric_vehs.append((vid, m[2], m[3], m[4], m[5]))
        else:
            m = random.choice(ICE_MODELS)
            vehicles.append((vid, owner, plate, m[0], m[1], 'CONVENTIONAL'))
            conv_vehs.append((vid, m[2], m[3]))

    cursor.executemany("INSERT INTO vehicles VALUES (?,?,?,?,?,?)", vehicles)
    cursor.executemany("INSERT INTO electric_vehicles VALUES (?,?,?,?,?)", electric_vehs)
    cursor.executemany("INSERT INTO conventional_vehicles VALUES (?,?,?)", conv_vehs)

    # 6. GENERATE RESERVATIONS (3,500 reservations)
    print("Generating 3,500 advance reservations...")
    reservations = [
        ('RSV-00001', 'SLT-00001', 'VEH-00001', '2025-03-10 16:00:00', '2025-03-10 18:00:00', '2025-03-10 16:02:00', '2025-03-10 18:00:00', 'COMPLETED', '2025-03-10 15:00:00'),
        ('RSV-00002', 'SLT-00002', 'VEH-00002', '2025-03-11 09:00:00', '2025-03-11 11:30:00', '2025-03-11 09:05:00', '2025-03-11 11:30:00', 'COMPLETED', '2025-03-11 08:00:00'),
        ('RSV-00003', 'SLT-00003', 'VEH-00003', '2025-03-12 14:00:00', '2025-03-12 16:00:00', None, None, 'CONFIRMED', '2025-03-12 10:00:00'),
    ]

    ev_slot_ids = [s[0] for s in slots if s[4] == 'EV_CHARGING']
    reg_slot_ids = [s[0] for s in slots if s[4] == 'REGULAR_PARKING']
    ev_veh_ids = [v[0] for v in vehicles if v[5] == 'ELECTRIC']
    all_veh_ids = [v[0] for v in vehicles]

    base_time = datetime(2025, 3, 1, 0, 0, 0)
    active_intervals = defaultdict(list)
    active_intervals['SLT-00003'].append((datetime(2025, 3, 12, 14), datetime(2025, 3, 12, 16)))

    def available(slot_id, start, end):
        return all(start >= reserved_end or end <= reserved_start
                   for reserved_start, reserved_end in active_intervals[slot_id])

    for r_idx in range(4, 3501):
        rid = f"RSV-{r_idx:05d}"
        # Make sure EV slots get EV vehicles to avoid anti-ICEing trigger
        is_ev_slot = (random.random() < 0.82)
        s_id = random.choice(ev_slot_ids) if is_ev_slot else random.choice(reg_slot_ids)
        v_id = random.choice(ev_veh_ids) if is_ev_slot else random.choice(all_veh_ids)

        start_dt = base_time + timedelta(hours=r_idx * 3 + random.randint(1, 2))
        end_dt = start_dt + timedelta(hours=random.choice([1, 2, 3]))
        created_dt = start_dt - timedelta(hours=random.randint(2, 24))

        status = random.choice(['COMPLETED', 'COMPLETED', 'CONFIRMED', 'CANCELLED'])
        if status == 'CONFIRMED':
            if not available(s_id, start_dt, end_dt):
                pool = ev_slot_ids if is_ev_slot else reg_slot_ids
                s_id = random.choice([slot for slot in pool if available(slot, start_dt, end_dt)])
            active_intervals[s_id].append((start_dt, end_dt))
        checkin = (start_dt + timedelta(minutes=random.randint(1, 10))).strftime("%Y-%m-%d %H:%M:%S") if status == 'COMPLETED' else None
        checkout = end_dt.strftime("%Y-%m-%d %H:%M:%S") if status == 'COMPLETED' else None

        reservations.append((
            rid, s_id, v_id,
            start_dt.strftime("%Y-%m-%d %H:%M:%S"),
            end_dt.strftime("%Y-%m-%d %H:%M:%S"),
            checkin, checkout, status,
            created_dt.strftime("%Y-%m-%d %H:%M:%S")
        ))
    cursor.executemany("INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?,?)", reservations)

    # 7. GENERATE PARKING SESSIONS (4,000 sessions)
    print("Generating 4,000 physical parking sessions...")
    parking_sessions = [
        ('PKS-00001', 'SLT-00001', 'VEH-00001', 'RSV-00001', '2025-03-10 16:02:00', '2025-03-10 18:00:00', 'PARKING_ONLY', 0.00),
        ('PKS-00002', 'SLT-00002', 'VEH-00002', 'RSV-00002', '2025-03-11 09:05:00', '2025-03-11 11:30:00', 'PARKING_ONLY', 0.00),
        ('PKS-00003', 'SLT-00001', 'VEH-00004', None,        '2025-03-11 13:00:00', '2025-03-11 14:00:00', 'PARKING_ONLY', 40000.00),
    ]

    completed_rsvs = [r for r in reservations if r[7] == 'COMPLETED' and r[0] not in ('RSV-00001', 'RSV-00002')]
    for p_idx in range(4, 4001):
        pid = f"PKS-{p_idx:05d}"
        if p_idx - 4 < len(completed_rsvs):
            r = completed_rsvs[p_idx - 4]
            s_id = r[1]
            v_id = r[2]
            b_id = r[0]
            entry_t = r[5]
            exit_t = r[6]
        else:
            is_ev_slot = (random.random() < 0.82)
            s_id = random.choice(ev_slot_ids) if is_ev_slot else random.choice(reg_slot_ids)
            v_id = random.choice(ev_veh_ids) if is_ev_slot else random.choice(all_veh_ids)
            b_id = None
            rand_dt = base_time + timedelta(hours=p_idx * 2)
            entry_t = rand_dt.strftime("%Y-%m-%d %H:%M:%S")
            exit_t = (rand_dt + timedelta(hours=random.choice([1, 2, 3]))).strftime("%Y-%m-%d %H:%M:%S")

        stype = 'PARKING_ONLY'
        parking_sessions.append((pid, s_id, v_id, b_id, entry_t, exit_t, stype, 0.00))

    # 8. GENERATE CHARGING SESSIONS (3,000 sessions)
    print("Generating 3,000 charging sessions with telemetry...")
    charging_sessions = [
        ('CHG-00001', 'PKS-00001', '2025-03-10 16:05:00', '2025-03-10 17:50:00', '2025-03-10 16:05:00', '2025-03-10 17:50:00', 1000.00, 1040.20, 20, 80, 0.00, 'UNPLUGGED'),
        ('CHG-00002', 'PKS-00002', '2025-03-11 09:10:00', '2025-03-11 11:25:00', '2025-03-11 09:10:00', '2025-03-11 10:40:00', 2500.00, 2549.28, 15, 100, 30000.00, 'OVERSTAY_IDLE'),
    ]

    pks_for_charging = [p for p in parking_sessions[3:] if slot_by_id[p[1]][4] == 'EV_CHARGING'][:2998]
    for c_idx, ps in enumerate(pks_for_charging, start=3):
        cid = f"CHG-{c_idx:05d}"
        pid = ps[0]
        t_entry = datetime.strptime(ps[4], "%Y-%m-%d %H:%M:%S")
        t_exit = datetime.strptime(ps[5], "%Y-%m-%d %H:%M:%S")
        
        plug_in = t_entry + timedelta(minutes=2)
        plug_out = t_exit - timedelta(minutes=2)
        chg_start = plug_in + timedelta(minutes=1)
        chg_end = plug_out - timedelta(minutes=random.randint(5, 30))

        m_start = round(random.uniform(100.0, 50000.0), 2)
        kwh = round(random.uniform(15.0, 75.0), 2)
        m_end = round(m_start + kwh, 2)
        s_soc = random.randint(10, 30)
        e_soc = random.randint(75, 100)
        station = slot_by_id[ps[1]][1]
        idle_fee = float(idle_penalty(tariffs_by_station, station, chg_end, plug_out, e_soc))
        status = 'OVERSTAY_IDLE' if idle_fee > 0 else 'UNPLUGGED'

        charging_sessions.append((
            cid, pid,
            plug_in.strftime("%Y-%m-%d %H:%M:%S"),
            plug_out.strftime("%Y-%m-%d %H:%M:%S"),
            chg_start.strftime("%Y-%m-%d %H:%M:%S"),
            chg_end.strftime("%Y-%m-%d %H:%M:%S"),
            m_start, m_end, s_soc, e_soc, idle_fee, status
        ))
    charging_by_parking = {row[1]: row for row in charging_sessions}
    parking_with_fees = []
    for ps in parking_sessions:
        slot = slot_by_id[ps[1]]
        entry = datetime.strptime(ps[4], TIMESTAMP)
        exit_time = datetime.strptime(ps[5], TIMESTAMP)
        charge = charging_by_parking.get(ps[0])
        if slot[4] == 'REGULAR_PARKING':
            fee = round_money(decimal_seconds(entry, exit_time) * Decimal(str(slot[6])) / 3600)
        elif charge:
            charging_started = datetime.strptime(charge[4], TIMESTAMP)
            unplugged = datetime.strptime(charge[3], TIMESTAMP)
            fee = premium_parking(tariffs_by_station, slot[1], entry, charging_started)
            fee += premium_parking(tariffs_by_station, slot[1], unplugged, exit_time)
        else:
            fee = premium_parking(tariffs_by_station, slot[1], entry, exit_time)
        parking_with_fees.append((*ps[:7], float(fee)))
    parking_sessions = parking_with_fees
    cursor.executemany("INSERT INTO parking_sessions VALUES (?,?,?,?,?,?,?,?)", parking_sessions)
    cursor.executemany("INSERT INTO charging_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", charging_sessions)

    # 9. Split energy at the exact local tariff boundaries.
    print("Generating itemized ToU billing detail segments...")
    billing_details = [
        ('CBD-00001', 'CHG-00001', 'TAR-00002', '2025-03-10 16:05:00', '2025-03-10 17:00:00', 18.50),
        ('CBD-00002', 'CHG-00001', 'TAR-00003', '2025-03-10 17:00:00', '2025-03-10 17:50:00', 21.70),
        ('CBD-00003', 'CHG-00002', 'TAR-00002', '2025-03-11 09:10:00', '2025-03-11 10:40:00', 49.28),
    ]

    parking_by_id = {row[0]: row for row in parking_sessions}
    cbd_idx = 4
    for cs in charging_sessions[2:]:
        cid = cs[0]
        station = slot_by_id[parking_by_id[cs[1]][1]][1]
        kwh = Decimal(str(cs[7])) - Decimal(str(cs[6]))
        start = datetime.strptime(cs[4], TIMESTAMP)
        end = datetime.strptime(cs[5], TIMESTAMP)
        duration = decimal_seconds(start, end)
        allocated = Decimal(0)
        for a, b, tariff in tariff_segments(tariffs_by_station, station, start, end):
            # Differences of rounded cumulative energy preserve the meter delta
            # and avoid negative remainder when a session has many segments.
            cumulative = round_money(kwh * decimal_seconds(start, b) / duration)
            billing_details.append((f"CBD-{cbd_idx:05d}", cid, tariff[0], a.strftime(TIMESTAMP),
                                    b.strftime(TIMESTAMP), float(cumulative - allocated)))
            allocated = cumulative
            cbd_idx += 1

    cursor.executemany("INSERT INTO charging_billing_details VALUES (?,?,?,?,?,?)", billing_details)

    # 10. GENERATE BILLING INVOICES (4,000 invoices with atomic settled_total snapshots)
    print("Generating 4,000 settled financial invoices...")
    invoices = [
        ('INV-00001', 'PKS-00001', 'PAID',   'WALLET', '2025-03-10 18:00:05', '2025-03-10 18:00:10'),
        ('INV-00002', 'PKS-00002', 'PAID',   'VNPAY',  '2025-03-11 11:30:05', '2025-03-11 11:31:00'),
        ('INV-00003', 'PKS-00003', 'UNPAID', 'MOMO',   '2025-03-11 14:00:05', None),
    ]

    # Precompute tariff rate lookup dictionary
    rate_map = {t[0]: Decimal(str(t[6])) for t in tariffs}
    # Precompute energy sum per session
    chg_energy_map = defaultdict(Decimal)
    for bd in billing_details:
        cid = bd[1]
        tid = bd[2]
        kwh = Decimal(str(bd[5]))
        chg_energy_map[cid] += round_money(kwh * rate_map[tid])

    pks_chg_map = {cs[1]: cs[0] for cs in charging_sessions}
    pks_idle_map = {cs[1]: cs[10] for cs in charging_sessions}

    def invoice_total(ps):
        cid = pks_chg_map.get(ps[0])
        subtotal = chg_energy_map[cid] + Decimal(str(ps[7])) + Decimal(str(pks_idle_map.get(ps[0], 0)))
        return float(round_money(subtotal * Decimal("1.10")))

    invoices = [(*row, invoice_total(parking_by_id[row[1]])) for row in invoices]
    owners_by_vehicle = {vehicle[0]: vehicle[1] for vehicle in vehicles}
    wallet_owners = set(ev_driver_ids)
    for inv_idx, ps in enumerate(parking_sessions[3:], start=4):
        iid = f"INV-{inv_idx:05d}"
        pid = ps[0]
        gw = random.choice(['WALLET', 'VNPAY', 'MOMO', 'CREDIT_CARD'])
        if gw == 'WALLET' and owners_by_vehicle[ps[2]] not in wallet_owners:
            gw = 'VNPAY'
        pstatus = random.choice(['PAID', 'PAID', 'PAID', 'UNPAID'])
        issued = ps[5]
        paid = issued if pstatus == 'PAID' else None

        invoices.append((iid, pid, pstatus, gw, issued, paid, invoice_total(ps)))

    cursor.executemany("INSERT INTO billing_invoices VALUES (?,?,?,?,?,?,?)", invoices)

    conn.commit()
    row_count = sum(cursor.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES)
    return row_count


def main():
    from run_smart_city_ev_simulation import init_database
    from upgrade_db_invariants import upgrade_database

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Path to a new SQLite database")
    parser.add_argument("--seed", type=int, default=1313)
    args = parser.parse_args()

    if args.output.exists():
        parser.error(f"output already exists: {args.output}")

    with tempfile.TemporaryDirectory() as directory:
        staged_path = Path(directory) / "generated.sqlite3"
        conn = init_database(use_existing=False)
        try:
            row_count = generate_bulk_data(conn, seed=args.seed)
            staged = sqlite3.connect(staged_path)
            try:
                conn.backup(staged)
            finally:
                staged.close()
        finally:
            conn.close()
        upgrade_database(staged_path)
        with staged_path.open("rb") as source, args.output.open("xb") as target:
            shutil.copyfileobj(source, target)
    print(f"Generated {row_count:,} records in {args.output}")

if __name__ == "__main__":
    main()
