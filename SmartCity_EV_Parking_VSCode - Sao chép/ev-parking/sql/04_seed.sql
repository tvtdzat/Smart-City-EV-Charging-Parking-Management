SET search_path=ev,public;
INSERT INTO charger_tiers VALUES ('AC_STANDARD_7KW',7),('AC_FAST_22KW',22),('DC_RAPID_50KW',50),('DC_ULTRA_150KW',150),('DC_HYPER_350KW',350);
-- No application login in this teaching CLI; these account hashes are disabled.
INSERT INTO users(user_id,email,phone_number,full_name,password_hash,user_role) VALUES
 ('USR-001','an@example.test','+84900000001','Nguyen Khac An','!DISABLED_DEMO_LOGIN','EV_DRIVER'),
 ('USR-002','duy@example.test','+84900000002','Pham Khanh Duy','!DISABLED_DEMO_LOGIN','EV_DRIVER'),
 ('USR-003','operator@example.test','+84900000003','Station Operator','!DISABLED_DEMO_LOGIN','STATION_OPERATOR'),
 ('USR-004','admin@example.test','+84900000004','System Admin','!DISABLED_DEMO_LOGIN','SYSTEM_ADMIN');
INSERT INTO ev_drivers VALUES ('USR-001','GPLX-001','RFID-001',1000000,'GOLD'),('USR-002','GPLX-002',NULL,20000,'STANDARD');
INSERT INTO station_operators VALUES ('USR-003','EMP-001','MASTER_TECHNICIAN','Thu Duc','+84900000005');
INSERT INTO vehicles VALUES
 ('VEH-001','USR-001','51A-EV001','VinFast','VF8','ELECTRIC'),
 ('VEH-002','USR-002','51A-ICE02','Toyota','Vios','CONVENTIONAL');
INSERT INTO electric_vehicles VALUES ('VEH-001',82,11,150,'CCS2');
INSERT INTO conventional_vehicles VALUES ('VEH-002','GASOLINE',1500);
INSERT INTO charging_stations(station_id,station_name,street_address,district,latitude,longitude,total_slots) VALUES
 ('STA-001','PTIT Smart Station','97 Man Thien','Thu Duc',10.848,106.787,3);
INSERT INTO parking_slots(slot_id,station_id,slot_number,slot_type) VALUES
 ('SLT-001','STA-001','A01','EV_CHARGING'),('SLT-002','STA-001','A02','EV_CHARGING'),('SLT-003','STA-001','B01','REGULAR_PARKING');
INSERT INTO ev_charging_slots(slot_id,charger_serial_no,connector_type,charger_tier) VALUES
 ('SLT-001','CHARGER-001','CCS2','DC_RAPID_50KW'),('SLT-002','CHARGER-002','TYPE_2','AC_FAST_22KW');
INSERT INTO regular_parking_slots(slot_id) VALUES ('SLT-003');
INSERT INTO tariff_plans
 SELECT 'TAR-'||d.n||'-'||b.n,'STA-001',b.label,d.label,b.a::time,b.b::time,b.price,30000,1000
 FROM (VALUES (1,'WEEKDAY'),(2,'WEEKEND'),(3,'PUBLIC_HOLIDAY')) AS d(n,label)
 CROSS JOIN (VALUES (1,'OFF_PEAK_HOURS','00:00','06:00',2500),
 (2,'NORMAL_HOURS','06:00','17:00',3500),(3,'PEAK_HOURS','17:00','22:00',4500),
 (4,'OFF_PEAK_HOURS','22:00','24:00',2500)) AS b(n,label,a,b,price);
