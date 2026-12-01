# ✅ BẰNG CHỨNG KIỂM CHỨNG TOÀN DIỆN PHASE 1 – PHASE 4 (AUDIT VERIFICATION)

> Bản lưu của đợt kiểm tra trước. Xem [báo cáo bàn giao Phase 3](PHASE3_COMPLETION_REPORT.md) để lấy kết quả PostgreSQL hiện hành, bao gồm hai giao dịch thật và kiểm phí trong ân hạn.

- **Thời điểm chạy kiểm chứng:** `2026-11-18 20:50:42`
- **SHA-256 `smart_city_ev.db` (Trước khi test):** `8db126066f65a96cb5678455e00163d4ac63329b812873c149aa517a6543b6bb`

---

## 1. KIỂM CHỨNG 31 BẤT BIẾN NGHIỆP VỤ TRÊN BẢN SAO RAM CỦA `smart_city_ev.db` (30.565 DÒNG)

| # | Phân loại | Mã Quy tắc | Thao tác Kiểm thử Cố tình Vi phạm (Negative Test) | Kết quả | Thông báo Chặn từ CSDL |
| :---: | :---: | :---: | :--- | :---: | :--- |
| 1 | **Issue 1 (Total)** | **BR08 / ADR-003** | Chèn trực tiếp `vehicles` loại `ELECTRIC` mà không có dòng `electric_vehicles` | **PASS (Blocked)** | `Total Specialization Violation: Electric vehicle must have an electric_vehicles subtype record.` |
| 2 | **Issue 1 (Total)** | **BR15 / ADR-003** | Chèn trực tiếp `parking_slots` loại `REGULAR_PARKING` mà không có dòng `regular_parking_slots` | **PASS (Blocked)** | `Total Specialization Violation: Regular slot must have a regular_parking_slots subtype record.` |
| 3 | **Issue 1 (Disjoint)** | **BR08 / ADR-003** | Gắn thêm `conventional_vehicles` vào xe `VEH-00001` vốn đã là xe điện (`electric_vehicles`) | **PASS (Blocked)** | `Disjoint Violation: Cannot insert conventional_vehicles for a vehicle that is not CONVENTIONAL.` |
| 4 | **Issue 1 (Disjoint)** | **BR15 / ADR-003** | Gắn thêm `regular_parking_slots` vào ô `SLT-00001` vốn đã là ô sạc EV (`ev_charging_slots`) | **PASS (Blocked)** | `Disjoint Violation: Cannot insert regular_parking_slots for a slot that is not REGULAR_PARKING.` |
| 5 | **Issue 1 (Lifecycle)** | **ADR-003** | Xóa trực tiếp dòng phân lớp con `electric_vehicles` khi dòng cha `vehicles` còn tồn tại (`VEH-00001`) | **PASS (Blocked)** | `Total Specialization Violation: Cannot delete electric_vehicles record directly while parent vehicle exists.` |
| 6 | **Issue 2 (Invoice)** | **BR43** | Phát hành hóa đơn cho phiên đỗ đang hoạt động (`exit_time IS NULL`) trên `PKS-RAM-ACTIVE` | **PASS (Blocked)** | `BR43 Violation: Cannot issue invoice for an active parking session (exit_time must not be NULL).` |
| 7 | **Blocker 1** | **BR43–BR44** | Chèn hóa đơn mới với số tiền tùy ý sai lệch (`settled_total = 1.00` trong khi tính toán là `110.00 VND`) | **PASS (Blocked)** | `BR43/BR44 Violation: settled_total must exactly match computed total_payable from v_billing_invoices_summary upon issuance.` |
| 8 | **Blocker 3a** | **BR40 / BR43** | Phát hành hóa đơn khi phiên sạc đã đóng tiêu thụ 40.2 kWh nhưng thiếu toàn bộ phân đoạn cước `charging_billing_details` | **PASS (Blocked)** | `BR40/BR43 Violation: Charging session consumed energy but lacks complete charging_billing_details or energy_kwh does not match meter delta.` |
| 9 | **Blocker 3b** | **CTR02 / BR43** | Phát hành hóa đơn khi phân đoạn cước có khoảng hở thời gian (gap) không bao phủ trọn vẹn `[charging_started_at, charging_completed_at]` | **PASS (Blocked)** | `BR40/BR43 Violation: charging_billing_details do not start and end exactly at session charging boundaries [charging_started_at, charging_completed_at].` |
| 10 | **Blocker 3c** | **CTR04 / BR43** | Phát hành hóa đơn khi tổng sản lượng điện phân đoạn `SUM(energy_kwh)` (35.0 kWh) không khớp delta công tơ (40.2 kWh) | **PASS (Blocked)** | `BR40/BR43 Violation: Charging session consumed energy but lacks complete charging_billing_details or energy_kwh does not match meter delta.` |
| 11 | **Blocker 3d** | **CTR02 / BR43** | Phát hành hóa đơn khi phân đoạn cước có khoảng chồng (10m) và khoảng hở (10m) triệt tiêu nhau ([0,50), [40,90), [100,105) cùng tổng thời lượng 105m) | **PASS (Blocked)** | `BR40/BR43 Violation: charging_billing_details contains overlapping time segments.` |
| 12 | **Blocker 3e** | **BR39 / BR40 / BR43** | Phát hành hóa đơn khi phân đoạn cước tham chiếu sai khung giờ biểu phí (đoạn 17:00-17:50 gán TAR-00002 vốn chỉ hiệu lực đến 17:00) | **PASS (Blocked)** | `BR39/BR40/BR43 Violation: charging_billing_details segment references invalid tariff (mismatched station, date, day type, or time block).` |
| 13 | **Blocker 3f** | **CTR03 / BR43** | Phát hành hóa đơn khi phân đoạn cước tham chiếu biểu phí của trạm khác (TAR-00004 của trạm STA-00002 gán cho ô đỗ trạm STA-00001) | **PASS (Blocked)** | `BR39/BR40/BR43 Violation: charging_billing_details segment references invalid tariff (mismatched station, date, day type, or time block).` |
| 14 | **Blocker 2a** | **BR43** | Chuyển phiên sạc đã quyết toán `CHG-00001` sang phiên đỗ khác (`UPDATE charging_sessions SET parking_session_id = 'PKS-00002'`) | **PASS (Blocked)** | `BR43 Violation: charging_sessions.parking_session_id is immutable once established.` |
| 15 | **Blocker 2b** | **BR43** | Xóa phiên sạc `CHG-00001` đã phát hành hóa đơn (`DELETE FROM charging_sessions WHERE charging_session_id = 'CHG-00001'`) | **PASS (Blocked)** | `BR43 Violation: Cannot delete charging_session linked to an issued invoice.` |
| 16 | **Blocker 2c** | **BR43** | Đính kèm phiên sạc mới vào phiên đỗ `PKS-00001` đã phát hành hóa đơn | **PASS (Blocked)** | `BR43 Violation: Cannot attach a charging session to an already invoiced parking session.` |
| 17 | **Blocker 2d** | **BR43** | Sửa thông tin xe `vehicle_id` trên phiên đỗ `PKS-00001` đã phát hành hóa đơn | **PASS (Blocked)** | `BR43 Violation: Cannot modify session details of an already invoiced parking session.` |
| 18 | **Integrity** | **BR43–BR44** | Sửa `billing_invoices.settled_total` sau khi phát hành (`UPDATE billing_invoices SET settled_total = 999999 WHERE invoice_id = 'INV-00001'`) | **PASS (Blocked)** | `BR43/BR44 Violation: Atomic invoice snapshot settled_total, parking_session_id, and issued_at are immutable after issuance.` |
| 19 | **Integrity** | **BR43–BR44** | Xóa hóa đơn đã phát hành (`DELETE FROM billing_invoices WHERE invoice_id = 'INV-00001'`) | **PASS (Blocked)** | `BR43/BR44 Violation: Issued billing invoice cannot be deleted.` |
| 20 | **Integrity** | **BR43** | Sửa phí nguồn `parking_sessions.parking_fee` của phiên đã xuất hóa đơn (`PKS-00001`) | **PASS (Blocked)** | `BR43 Violation: Cannot modify parking_fee after billing invoice has been issued.` |
| 21 | **Integrity** | **BR43** | Sửa `charging_billing_details.energy_kwh` của phiên đã xuất hóa đơn (`CBD-00001`) | **PASS (Blocked)** | `BR43 Violation: Cannot modify or re-link charging_billing_details for an already-invoiced source or target charging_session.` |
| 22 | **Blocker 2e (Source Lock)** | **BR43** | Đổi liên kết `charging_billing_details.charging_session_id` từ phiên đã xuất hóa đơn (`CHG-00001`) sang phiên chưa xuất hóa đơn (`CHG-RAM-NODETAIL`) | **PASS (Blocked)** | `BR43 Violation: Cannot modify or re-link charging_billing_details for an already-invoiced source or target charging_session.` |
| 23 | **Integrity** | **R14 / BR48** | Xóa `reservation` đã liên kết với `parking_session` lịch sử (`DELETE FROM reservations WHERE booking_id = 'RSV-00001'`) | **PASS (Blocked)** | `R14/BR48 Violation: Cannot delete reservation already referenced by a historical parking session.` |
| 24 | **Integrity** | **BR13 (INSERT)** | Tạo mới `charging_stations` trực tiếp ở trạng thái `ONLINE` khi có `0` slot (`STA-NEW-ONLINE`) | **PASS (Blocked)** | `BR13 Violation: Station cannot be created in ONLINE status with 0 parking slots (insert as OFFLINE first, add >= 1 slot, then activate to ONLINE).` |
| 25 | **Integrity** | **BR13 (UPDATE)** | Chuyển trạm `STA-00003` (đang có `0` slot) từ `OFFLINE` sang `ONLINE` | **PASS (Blocked)** | `BR13 Violation: Station cannot transition to ONLINE with 0 parking slots.` |
| 26 | **Integrity** | **BR49 (INSERT)** | Đặt chỗ xe xăng `VEH-00003` vào ô sạc điện `SLT-00001` (`reservations` - Anti-ICEing) | **PASS (Blocked)** | `BR49 Violation (Anti-ICEing): Conventional vehicle cannot reserve an EV_CHARGING slot.` |
| 27 | **Integrity** | **BR20 / BR22 (INSERT)** | Đặt chỗ trùng khung giờ với phiếu `RSV-00003` đang `CONFIRMED` trên `SLT-00003` (`2025-03-12 14:30:00` – `15:30:00`) | **PASS (Blocked)** | `BR20 Temporal Conflict: Slot is already reserved for an overlapping time window.` |
| 28 | **Integrity** | **BR20 / BR22 (UPDATE status)** | Đổi trạng thái phiếu `RSV-RAM-CANCELLED` từ `CANCELLED` sang `CONFIRMED` gây chồng lấn với `RSV-00003` trên `SLT-00003` | **PASS (Blocked)** | `BR20 Temporal Conflict: Slot is already reserved for an overlapping time window.` |
| 29 | **Integrity** | **BR39 (Tariff Overlap)** | Chèn phiên bản biểu phí mới chồng lấn khung giờ `[08:00:00, 12:00:00)` với `TAR-00002` (`[06:00:00, 17:00:00)`) trên cùng `STA-00001`, `WEEKDAY` | **PASS (Blocked)** | `BR39 Violation: Overlapping tariff version for same station, day_type, effective date range, and time window.` |
| 30 | **Integrity** | **BR25 / BR40** | Sửa đơn giá `rate_per_kwh` của biểu phí `TAR-00002` đã dùng trong lịch sử cước | **PASS (Blocked)** | `BR25/BR40 Violation: Financial parameters and effective dates of a used tariff version are immutable.` |
| 31 | **Positive** | **ADR-003** | Đăng ký xe điện nguyên tử qua View `v_electric_vehicles_register` (tự động tạo đồng thời dòng con `electric_vehicles` trước rồi dòng cha `vehicles`) | **PASS (Created)** | `Created child electric_vehicles & parent vehicles atomically via deferred FK` |
| 32 | **Audit View** | **ADR-003** | Đối soát toàn diện 3 chiều (thiếu subtype, trùng cả hai subtype, lệch discriminator) qua `v_orphan_specialization_audit` | **PASS (0 vi phạm)** | `0 violations across all 30,565 rows (0 missing, 0 overlapping, 0 mismatch)` |
| 33 | **Positive** | **BCNF / BR12** | Cho phép 2 trạm ở các tầng hầm khác nhau cùng tòa nhà chia sẻ tọa độ `(latitude, longitude)` và khởi tạo ở trạng thái `OFFLINE` | **PASS (Allowed)** | `Inserted STA-BASEMENT-B2 as OFFLINE at (10.7731234, 106.7012345)` |
| 34 | **Positive** | **BR40 / BR43 / BR44** | Tính trước `total_payable = 177100.0` qua View `v_billing_invoices_summary` khi chưa có hóa đơn (`invoice_id IS NULL`) và phát hành thành công `INV-RAM-VALID` | **PASS (Created)** | `Pre-computed via v_billing_invoices_summary & issued INV-RAM-VALID` |

---

## 1B. BẰNG CHỨNG KIỂM THỬ TRỰC TIẾP TRÊN POSTGRESQL 17.12 (`smart_city_ev` — LIVE LOG)

| # | Hạng mục Kiểm thử PostgreSQL 17.12 | Mã Quy tắc | Kịch bản Thực thi Trực tiếp | Kết quả | Log Phản hồi / SQLSTATE từ PostgreSQL 17.12 |
| :---: | :--- | :---: | :--- | :---: | :--- |
| PG-1 | **Audit 3.884 Phân đoạn Cước (kể cả khi `TimeZone = UTC`)** | **BR39 / BR40 / CTR03** | Đối chiếu toàn bộ `3.884` phân đoạn `charging_billing_details` theo trạm, ngày hiệu lực, loại ngày (`fn_vn_day_type`) và khung giờ `Asia/Ho_Chi_Minh` | **PASS (0 lỗi)** | `0 / 3,884 invalid segments (0 wrong station, 0 wrong date/day/hour)` |
| PG-2 | **Đặt chỗ Đồng thời / Chồng lấn & Biên Nửa mở `[)`** | **BR20 / BR22 (GiST)** | Cho phép đặt nối tiếp `[16:00, 18:00)` ngay sau `RSV-00003` `[14:00, 16:00)`, và chặn đặt chồng lấn `[14:30, 16:30)` trên `SLT-00003` | **PASS (Blocked)** | `SQLSTATE P0001: BR20 Temporal Conflict: Slot SLT-00003 is already booked for the selected time window.` |
| PG-3 | **Đổi Trạng thái Booking (`CANCELLED` -> `CONFIRMED`)** | **BR20 / BR22** | Chèn phiếu `CANCELLED` trùng giờ `[14:15, 15:45)` trên `SLT-00003`, sau đó `UPDATE booking_status = 'CONFIRMED'` | **PASS (Blocked)** | `SQLSTATE P0001: BR20 Temporal Conflict: Slot SLT-00003 is already booked for the selected time window.` |
| PG-4 | **Kiểm tra Subtype (`d, total`) tại Thời điểm `COMMIT`** | **BR08 / ADR-003** | `BEGIN; INSERT INTO vehicles (... 'ELECTRIC'); COMMIT;` (thiếu dòng con `electric_vehicles` khi `COMMIT`) | **PASS (Blocked at COMMIT)** | `SQLSTATE P0001: Total Specialization Violation (BR08): Vehicle (VEH-PG-COMMIT-TEST) is categorized as ELECTRIC but must have exactly 1 electric_vehicles record and 0 conventional records (found ev=0, cv=0).` |
| PG-5 | **Chặn Xóa Trực tiếp Subtype tại `COMMIT`** | **ADR-003** | `BEGIN; DELETE FROM electric_vehicles WHERE vehicle_id = 'VEH-00001'; COMMIT;` khi dòng cha `vehicles` vẫn còn | **PASS (Blocked at COMMIT)** | `SQLSTATE P0001: Total Specialization Violation (BR08): Vehicle (VEH-00001) is categorized as ELECTRIC but must have exactly 1 electric_vehicles record and 0 conventional records (found ev=0, cv=0).` |
| PG-6 | **Khóa Phân đoạn Cước Nguồn sau Phát hành Hóa đơn** | **BR43 (Source Lock)** | `UPDATE charging_billing_details SET charging_session_id = 'CHG-PG-UNINV' WHERE detail_id = 'CBD-00001'` (tách phân đoạn khỏi phiên `CHG-00001` đã xuất hóa đơn) | **PASS (Blocked)** | `SQLSTATE P0001: BR43 Violation: Cannot update, re-link, or delete charging_billing_details for already-invoiced source charging_session (CHG-00001).` |
| PG-7 | **Chặn Phiên bản Biểu phí Chồng lấn** | **BR39 (GiST / Trigger)** | Chèn biểu phí `TAR-PG-OVL` (`[08:00, 12:00)`) chồng lên `TAR-00002` (`[06:00, 17:00)`) tại `STA-00001`, `WEEKDAY` | **PASS (Blocked)** | `SQLSTATE P0001: BR39 Violation: Tariff plan (TAR-PG-OVL) overlaps an existing tariff version for station (STA-00001), day_type (WEEKDAY) in effective date range [2025-06-01 .. 2025-06-30] and time window [08:00:00 .. 12:00:00).` |
| PG-8 | **Tính `total_payable` qua View Trước khi Xuất Hóa đơn** | **BR44** | Truy vấn `v_billing_invoices_summary` cho phiên `PKS-PG-PREVIEW` khi chưa có dòng trong `billing_invoices` | **PASS (`55,000.00 VND`)** | `invoice_id = NULL, total_payable = 55000.00 (anchored on parking_sessions LEFT JOIN billing_invoices)` |
| PG-9 | **Kiểm chứng Ngữ nghĩa `Q01` (`payment_status = 'PAID'`)** | **Q01 (Phase 3)** | Loại trừ `932` hóa đơn `UNPAID` khỏi tổng tiền khách thực chi (`total_spent_vnd`) trên PostgreSQL 17.12 | **PASS (`1,075` tài xế)** | `Filtered WHERE bi.payment_status = 'PAID' (excluded 932 UNPAID invoices)` |

---

## 2. BẰNG CHỨNG KIỂM THỬ GIAO DIỆN WEB UI, SLIDE, SWAGGER UI & REST API (PHASE 4)

| Endpoint | Phương thức | HTTP Status | Content-Type | Bằng chứng Dữ liệu Phản hồi Thực tế |
| :--- | :---: | :---: | :--- | :--- |
| `/` (Web UI Dashboard) | `GET` | **HTTP 200** | `text/html; charset=utf-8` | Phản hồi `20,168 bytes` hợp lệ |
| `/slides` (Slide Thuyết trình 14 Trang) | `GET` | **HTTP 200** | `text/html; charset=utf-8` | Phản hồi `45,698 bytes` hợp lệ |
| `/docs` (Swagger UI Interactive Docs) | `GET` | **HTTP 200** | `text/html; charset=utf-8` | Phản hồi `5,304 bytes` hợp lệ |
| `/openapi.json` (OpenAPI 3.0 Spec) | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phản hồi `11,335 bytes` hợp lệ |
| `/api/stats` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | `total_synthetic_records = 30,565`, `total_settled_revenue_vnd = 504,201,318 VND` |
| `/api/queries/Q01` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Trần Văn Tiến Đạt (n24dece062)** (`Multi-Table JOIN + GROUP BY + HAVING`) — `1,075 dòng` trong `26.15 ms` |
| `/api/queries/Q02` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Trần Văn Tiến Đạt (n24dece062)** (`Correlated Subquery (NOT EXISTS) — BR39 Anti-Squatting`) — `687 dòng` trong `9.65 ms` |
| `/api/queries/Q03` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Trần Văn Tiến Đạt (n24dece062)** (`Common Table Expression (CTE WITH) + Weighted Average — BR40`) — `3,000 dòng` trong `20.06 ms` |
| `/api/queries/Q04` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Trần Văn Tiến Đạt (n24dece062)** (`Double INNER JOIN trên Subtypes — R01 & R02 Overlapping`) — `105 dòng` trong `3.71 ms` |
| `/api/queries/Q05` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Phạm Khánh Duy (n24dece066)** (`LEFT JOIN + Conditional Aggregation — BR13 Station Capacity`) — `50 dòng` trong `11.05 ms` |
| `/api/queries/Q06` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Phạm Khánh Duy (n24dece066)** (`Scalar Subquery in WHERE — BR36–BR38 Idle Overstay Penalty`) — `78 dòng` trong `3.66 ms` |
| `/api/queries/Q07` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Phạm Khánh Duy (n24dece066)** (`Window Function RANK() OVER — Slot Energy Ranking`) — `395 dòng` trong `11.08 ms` |
| `/api/queries/Q08` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Phạm Khánh Duy (n24dece066)** (`CASE WHEN + LEFT JOIN + GROUP BY — BR25 & BR40 Immutable Tariff`) — `196 dòng` trong `8.92 ms` |
| `/api/queries/Q09` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Nguyễn Khắc An (n24dece053)** (`BCNF Projection View Reconciliation — BR41–BR44`) — `4,000 dòng` trong `48.67 ms` |
| `/api/queries/Q10` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Nguyễn Khắc An (n24dece053)** (`Multi-JOIN + COALESCE (1:0..1 Relationship R14)`) — `3,500 dòng` trong `27.71 ms` |
| `/api/queries/Q11` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Nguyễn Khắc An (n24dece053)** (`Disjoint Subtype Polymorphic Join — R04 & R05`) — `3,000 dòng` trong `30.03 ms` |
| `/api/queries/Q12` | `GET` | **HTTP 200** | `application/json; charset=utf-8` | Phụ trách: **Nguyễn Khắc An (n24dece053)** (`CTE (WITH) + Revenue Share Percentage across Gateways`) — `8 dòng` trong `18.32 ms` |
| `/api/reservations` (Hợp lệ) | `POST` | **HTTP 201** | `application/json; charset=utf-8` | `Reservation RSV-VERIFY-OK created successfully.` |
| `/api/reservations` (Xe xăng - BR49) | `POST` | **HTTP 400** | `application/json; charset=utf-8` | `BR49 Violation (Anti-ICEing): Conventional vehicle cannot reserve an EV_CHARGING slot.` |
| `/api/reservations` (Trùng giờ - BR20) | `POST` | **HTTP 400** | `application/json; charset=utf-8` | `BR20 Temporal Conflict: Slot is already reserved for an overlapping time window.` |

---

## 3. KIỂM TRA TÍNH BẤT BIẾN CỦA FILE `smart_city_ev.db` SAU KHI CHẠY TEST
- **SHA-256 `smart_city_ev.db` (Trước khi test):** `8db126066f65a96cb5678455e00163d4ac63329b812873c149aa517a6543b6bb`
- **SHA-256 `smart_city_ev.db` (Sau khi test):**  `8db126066f65a96cb5678455e00163d4ac63329b812873c149aa517a6543b6bb`
- **Kết luận:** **Trùng khớp 100% (Non-destructive Verification — 0 bytes thay đổi trên DB gốc).**
