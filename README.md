# ⚡ Smart City EV Charging & Parking Management Database System

## 👥 1. Project Identity & Team Responsibilities

| Member Name | Student ID | Institutional Email | Project Role & Primary Responsibilities |
| :--- | :---: | :--- | :--- |
| **Trần Văn Tiến Đạt** | `n24dece062` | `n24dece062@student.ptithcm.edu.vn` | **Team Leader / Requirements & EER Modeling**<br>• Lead System Scope, User Journey & 48 Enterprise Business Rules (`BR01`–`BR48`)<br>• Author Figure 1 EER Conceptual Diagram (Elmasri Ch.4 notation)<br>• 7-Step Relational Mapping Documentation & Hardware Event Triggers |
| **Phạm Khánh Duy** | `n24dece066` | `n24dece066@student.ptithcm.edu.vn` | **Database Engineer / Schema & Normalization**<br>• Design Figure 2 Relational Schema (15 normalized tables, Crow's Foot notation)<br>• Author Formal Functional Dependency ($FD$) Sets & BCNF Normalization Proofs<br>• Master SQL DDL Script (`schema_phase1_ev.sql`), Mock Data & Complex Analytics Queries |
| **Nguyễn Khắc An** | `n24dece053` | `n24dece053@student.ptithcm.edu.vn` | **QA / Metadata & Data Dictionary Support**<br>• Author 15 ISO/IEC 11179 Data Dictionary tables & Domain Glossary<br>• Document 15 Relationship Semantics & Foreign Key Referential Action Policies<br>• Extended Metadata, Data Sanity Auditing & Report Formatting |

---

## 🎯 2. Problem Statement & Real-World Business Rationale

### 2.1 Why Was This Database System Created?
With the rapid transition toward urban electrification, modern metropolitan centers face severe challenges in managing public electric vehicle (EV) charging infrastructure and municipal parking spaces. Inefficient scheduling, physical charger blocking, and lack of dynamic pricing mechanisms lead to wasted charging capacity and driver frustration.

This project designs an enterprise relational database platform engineered to solve **4 critical real-world urban problems**:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                      REAL-WORLD PROBLEMS SOLVED BY THE DATABASE                        │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ 1. Charger Bay Blocking & Anti-Squatting (ICEing Prevention)                           │
│    • Problem: Gasoline vehicles (ICE) or non-charging EVs parking in charging bays.   │
│    • Solution: Dual-mode session separation (1:0..1 link) automatically detects        │
│      physical parking without an active plug connection and applies a premium          │
│      anti-squatting penalty rate (pure_parking_rate_per_hour).                         │
│                                                                                        │
│ 2. Post-Charge Overstay Idle Penalties                                                 │
│    • Problem: Drivers leave fully-charged EVs plugged in for hours, blocking others.   │
│    • Solution: Automated 15-minute free grace period after 100% full charge; if        │
│      unplugging is delayed, a per-minute idle penalty fee is billed (1,000 VND/min).   │
│                                                                                        │
│ 3. Scheduling Conflicts & Double Booking                                               │
│    • Problem: Multiple drivers attempting to book the same charging slot concurrently. │
│    • Solution: Advance slot reservations governed by strict temporal exclusion         │
│      constraints (EXCLUDE USING GIST) preventing overlapping time intervals.          │
│                                                                                        │
│ 4. Grid Stress & Dynamic Time-of-Use (ToU) Tariff Management                           │
│    • Problem: High electricity demand during peak urban grid hours.                    │
│    • Solution: Multi-tier dynamic pricing matrix (Peak, Off-Peak, Weekend, Holiday)    │
│      incentivizing off-peak charging with automated billing calculation.               │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 📊 3. System Data Assets & How Users Interact With Data

### 3.1 What Data Does the System Store? (7 Core Data Assets)
1. **User Identity & Financial Registry (`users`, `ev_drivers`, `station_operators`):** Stores cryptographic authentication hashes, unique driver license numbers, RFID card UIDs, operational zones, and prepaid digital wallet balances (with non-negative balance checks).
2. **Vehicle Specifications & Battery Telemetry (`vehicles`, `electric_vehicles`, `conventional_vehicles`):** Stores unique license plates, battery capacities (kWh), maximum AC/DC charging power limits, and connector port standards (CCS2, Type 2).
3. **Physical Station & Slot Topology (`charging_stations`, `parking_slots`, `ev_charging_slots`, `regular_parking_slots`):** Stores GPS coordinates (latitude, longitude), charger hardware serial numbers, ground presence sensor states (`FREE`/`OCCUPIED`), and cable pilot signals (`UNPLUGGED`/`PLUGGED_CHARGING`).
4. **Dynamic Tariff & Rate Matrices (`tariff_plans`):** Stores unit energy rates (VND/kWh), penalty rates for non-charging bay blocking, idle overstay penalty rates, and free grace periods across time windows.
5. **Advance Slot Reservations (`reservations`):** Stores temporal booking windows `[scheduled_start, scheduled_end]`, vehicle-slot bindings, and lifecycle states (`PENDING`, `CONFIRMED`, `CHECKED_IN`, `NO_SHOW`).
6. **Sensor-Triggered Physical & Electrical Sessions (`parking_sessions`, `charging_sessions`):** Stores entry/exit timestamps, electric meter commencement/completion readings ($kWh$), battery State of Charge ($SOC\%$), and overstay idle duration.
7. **Consolidated Financial Invoicing Ledger (`billing_invoices`):** Aggregates energy charges, parking charges, idle penalty fees, VAT, and transaction settlements across multi-gateway payment channels.

### 3.2 How Do Different Actors Interact With This Data?

| User Class / Actor | What Do They Do With The Data? (Business Interactions) | CRUD & Data Access Flow |
| :--- | :--- | :--- |
| **1. Anonymous Guest / Public** | • Browse municipal charging stations on map.<br>• Query real-time available slots (`ground_sensor_status = 'FREE'`).<br>• View public dynamic electricity rates. | **Read-Only:** Reads public station and slot availability without authentication. |
| **2. Registered EV Driver** | • Register vehicle profiles and top up prepaid wallet.<br>• Book advance slot reservations for future time intervals.<br>• Authenticate at charger via RFID card or Mobile App.<br>• Monitor real-time charging progress ($kWh$, $SOC\%$).<br>• Receive consolidated 1:1 invoice and settle automatically via digital wallet balance. | **Create & Read:** Creates reservations, initiates charging sessions, updates wallet balance, reads transaction history. |
| **3. Station Operator** | • Monitor charger hardware health and power output.<br>• Triage sensor fault alerts (`ground_sensor_status = 'SENSOR_FAULT'`).<br>• Update station operational states during maintenance schedules (`MAINTENANCE`). | **Read & Update:** Monitors hardware status, updates maintenance flags, inspects physical bays. |
| **4. System Administrator** | • Calibrate dynamic Time-of-Use tariff matrices (`tariff_plans`).<br>• Configure municipal anti-squatting and idle overstay penalty rates.<br>• Conduct revenue reconciliation and audit financial ledgers. | **Full Admin CRUD:** Manages station topology, tariffs, and auditing reports. |
| **5. Automated Hardware Sensors** | • Ground loop sensor triggers arrival/departure (`parking_sessions`).<br>• Control pilot plug signal triggers electrical current delivery (`charging_sessions`).<br>• System auto-computes 15-minute grace period and overstay penalties. | **Automated Trigger Flow:** Ingests telemetry, updates state machines, emits billing events. |

---

## 🏗️ 4. Completed Deliverables: Design Purpose & Rationale

Each component in this project was engineered with explicit academic and industrial justification:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                 5 CORE DELIVERABLES: DESIGN PURPOSE & RATIONALE                        │
├─────────────────────────┬───────────────────────────────────┬──────────────────────────┤
│ Deliverable Component   │ Purpose & Practical Effect        │ Engineering Rationale    │
├─────────────────────────┼───────────────────────────────────┼──────────────────────────┤
│ 1. 48 Business Rules    │ Establishes mathematical integrity│ Eliminates logic gaps    │
│    (BR01 – BR48)        │ rules for all data operations.    │ before writing SQL code. │
├─────────────────────────┼───────────────────────────────────┼──────────────────────────┤
│ 2. EER Conceptual Model │ Models entity hierarchies         │ Avoids massive NULL      │
│    (Elmasri Chapter 4)  │ via (d, total) & (d, partial).    │ columns in base tables.  │
├─────────────────────────┼───────────────────────────────────┼──────────────────────────┤
│ 3. Relational Schema    │ 15 normalized tables with Crow's  │ Separates parking from   │
│    (15 Crow's Foot)     │ Foot participation constraints.   │ charging (1:0..1 link).  │
├─────────────────────────┼───────────────────────────────────┼──────────────────────────┤
│ 4. ISO 11179 Dictionary │ Standardized data dictionary with │ Ensures clear schema     │
│    (Tables 4.1 – 4.15)  │ explicit PK/FK/AK/CHECK bounds.   │ contracts across teams.  │
├─────────────────────────┼───────────────────────────────────┼──────────────────────────┤
│ 5. BCNF Normalization   │ Mathematical proofs that every    │ Triply eliminates update │
│    Verification         │ non-trivial FD has Superkey LHS.  │ & deletion anomalies.    │
└─────────────────────────┴───────────────────────────────────┴──────────────────────────┘
```

---

## 🏛️ 5. Visual Database Schemas

![Figure 1: EER Conceptual Schema](eer_diagram.png)  
![Figure 2: Relational Logical Schema](relational_schema.png)

---

## 📋 6. 15 Relational Tables Overview

| # | Table Name | Key Classification | Business Role & Constraints |
| :---: | :--- | :---: | :--- |
| **1** | `users` | `PK: user_id` \| `AK: email, phone_number` | Base user account registry; role check (`EV_DRIVER`, `STATION_OPERATOR`, `SYSTEM_ADMIN`). |
| **2** | `ev_drivers` | `PK, FK: user_id` \| `AK: driver_license_no, rfid_card_uid` | EV driver subtype; enforces `CHECK (wallet_balance >= 0.00)` and membership tier. |
| **3** | `station_operators` | `PK, FK: user_id` \| `AK: employee_id` | Maintenance operator subtype; assigned zone and certification level. |
| **4** | `vehicles` | `PK: vehicle_id` \| `AK: license_plate` \| `FK: owner_user_id` | Base vehicle entity; linked to owner with `ON DELETE RESTRICT`. |
| **5** | `electric_vehicles` | `PK, FK: vehicle_id` | EV subtype; stores `battery_capacity_kwh > 0`, charging kW, connector type. |
| **6** | `conventional_vehicles`| `PK, FK: vehicle_id` | ICE vehicle subtype; stores fuel classification and displacement cc. |
| **7** | `charging_stations` | `PK: station_id` | Facility infrastructure; GPS coordinates and municipal capacity. |
| **8** | `tariff_plans` | `PK: tariff_id` \| `FK: station_id` | Multi-tier time-of-use rates, anti-squatting hourly rates, and idle penalty fees. |
| **9** | `parking_slots` | `PK: slot_id` \| `AK: (station_id, slot_number)` | Base physical bay; ground sensor status (`FREE`, `OCCUPIED`, `SENSOR_FAULT`). |
| **10**| `ev_charging_slots` | `PK, FK: slot_id` \| `AK: charger_serial_no` | EV charging bay subtype; charger power rating and cable plug pilot state. |
| **11**| `regular_parking_slots`| `PK, FK: slot_id` | Standard parking bay subtype; roof coverage, size, and disability accessibility. |
| **12**| `reservations` | `PK: booking_id` \| `FK: user_id, slot_id, vehicle_id` | Advance slot booking; temporal validity `scheduled_end > scheduled_start`. |
| **13**| `parking_sessions` | `PK: parking_session_id` \| `AK: booking_id` | Ground sensor presence record; monotonic interval `exit_time >= entry_time`. |
| **14**| `charging_sessions` | `PK: charging_session_id` \| `AK, FK: parking_session_id` | 1:0..1 link; metered kWh delta, SOC%, and overstay idle duration. |
| **15**| `billing_invoices` | `PK: invoice_id` \| `AK, FK: parking_session_id` | Consolidated ledger (Energy + Parking + Idle Penalty + VAT); gateway settlement. |

---

## 📊 7. Business Rules Traceability Matrix (BR01 – BR48)

| Subsystem / Functional Area | Rule Range | Count | Associated Relational Tables | Core Technical Constraints Enforced |
| :--- | :---: | :---: | :--- | :--- |
| **1. User & Account Subsystem** | `BR01 – BR06` | 6 Rules | `users`, `ev_drivers`, `station_operators` | Disjoint/Partial EER Specialization, Alternate Keys (`AK`), Non-negative Wallet Check (`>= 0.00`) |
| **2. Vehicle Management Subsystem** | `BR07 – BR11` | 5 Rules | `vehicles`, `electric_vehicles`, `conventional_vehicles` | Disjoint/Total EER Specialization, License Plate `AK`, Battery Capacity Check (`> 0`) |
| **3. Charging Station & Slot Subsystem** | `BR12 – BR17` | 6 Rules | `charging_stations`, `parking_slots`, `ev_charging_slots`, `regular_parking_slots` | Cascade Deletes (`ON DELETE CASCADE`), Composite Unique `(station_id, slot_number)`, Serial `AK` |
| **4. Advance Slot Reservation Subsystem** | `BR18 – BR24` | 7 Rules | `reservations` | Collision Exclusion (`EXCLUDE USING GIST`), Temporal Validity (`End > Start`), 15-min No-Show Policy |
| **5. Physical Parking & Ground Sensor Subsystem**| `BR25 – BR30` | 6 Rules | `parking_sessions` | Ground Sensor Triggers (`OCCUPIED`/`FREE`), Monotonic Timestamps (`Exit >= Entry`), Session Separation |
| **6. Active Charging & Plug Sensor Subsystem** | `BR31 – BR37` | 7 Rules | `charging_sessions` | 1:0..1 Dual-Mode Link, Energy Metering Delta, 15-min Free Grace Period, Overstay Idle Penalty |
| **7. Dynamic Tariff & Pricing Subsystem** | `BR38 – BR42` | 5 Rules | `tariff_plans` | Time-of-Use Matrices (Peak/Off-Peak/Holiday), Free Parking While Charging, Anti-Squatting Rates |
| **8. Billing, Payments & Referential Subsystem** | `BR43 – BR48` | 6 Rules | `billing_invoices` | 1:1 Consolidated Invoicing, Multi-Gateway Payment Check, Wallet Debit Check, `ON DELETE RESTRICT` |

---

## 📚 8. Academic References

1. **R. Elmasri and S. B. Navathe**, *Fundamentals of Database Systems*, 7th ed. Boston: Pearson, 2016. (Chapters 4, 8, 9, 14, 15).
2. **ISO/IEC 11179-1:2023**, *Information technology — Metadata registries (MDR) — Part 1: Framework*.
3. **ISO/IEC 19505-1:2012**, *Information technology — Object Management Group Unified Modeling Language (OMG UML)*.
4. **ISO/IEC/IEEE 29148:2018**, *Systems and software engineering — Requirements engineering*.
5. **SQLStyle.guide**, *Consistent SQL naming conventions by Simon Holywell*.
