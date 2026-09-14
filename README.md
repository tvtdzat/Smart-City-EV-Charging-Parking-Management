# Smart City EV Charging & Parking Management System

Team Members: Nguyễn Khắc An 
              Phạm Khánh Duy
              Trần Văn Tiến Đạt

## 1. Project Overview

This project designs a database system for managing electric vehicle (EV) charging and parking services in a smart city environment.

The system supports:

- User management
- Vehicle registration
- Charging station management
- Parking slot management
- Reservation management
- Parking and charging session tracking
- Dynamic pricing
- Billing and payment management

The project focuses on database analysis, conceptual modeling, relational design, and normalization.

---

## 2. Objectives

The main objectives of the system are:

- Manage EV drivers and station operators
- Track vehicles and charging activities
- Allow parking slot reservations
- Record parking and charging sessions
- Calculate charging and parking fees
- Generate billing invoices
- Support dynamic pricing policies

---

## 3. Main Entities

### User
Stores information about system users.

### EV Driver
Represents registered drivers who use charging services.

### Station Operator
Represents personnel responsible for managing charging stations.

### Vehicle
Stores vehicle information registered by EV drivers.

### Charging Station
Represents a charging facility containing multiple parking slots.

### Parking Slot
Represents an individual parking space within a charging station.

### Reservation
Represents a booking for a parking slot.

### Parking Session
Represents an actual parking event.

### Charging Session
Represents an EV charging activity.

### Billing Invoice
Represents the payment generated after service usage.

### Tariff Plan
Stores pricing policies applied to charging stations.

---

## 4. Business Rules

Examples:

1. One EV Driver can own multiple vehicles.
2. One vehicle belongs to exactly one EV Driver.
3. One charging station contains multiple parking slots.
4. A parking slot can have many reservations over time.
5. A parking session may include a charging session.
6. Each parking session generates one billing invoice.
7. Each charging station applies one tariff plan.

---

## 5. Database Design

### Conceptual Design
- Enhanced Entity Relationship (EER) Diagram
- Business Rules

### Logical Design
- Relational Schema Mapping
- Primary Keys (PK)
- Foreign Keys (FK)

### Database Normalization
- First Normal Form (1NF)
- Second Normal Form (2NF)
- Third Normal Form (3NF)
- Boyce-Codd Normal Form (BCNF)

---

## 6. Technologies

- Database Modeling
- ER/EER Diagram Design
- Relational Database Design
- SQL (for future implementation)

---

## 7. Project Scope

Included:
- EV charging management
- Parking management
- Reservation system
- Billing management
- Pricing management

Not Included:
- Hardware control systems
- Charging protocols (OCPP)
- Electrical signaling standards
- Physical charging equipment management

---

## 8. Authors

Database Project Team

Course: Database Systems

Academic Year: 2026
