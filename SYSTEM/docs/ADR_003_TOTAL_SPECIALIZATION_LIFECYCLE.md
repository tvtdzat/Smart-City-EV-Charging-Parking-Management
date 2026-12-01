# Kiến Trúc Quyết Định (ADR-003): Chiến Lược Thực Thi Rời Rạc & Toàn Phần (Disjoint & Total Specialization Lifecycle) Trên SQLite và PostgreSQL

- **Mã Quyết Định:** ADR-003 (Revision 2 - Full Disjoint & Total Lifecycle Enforcement)
- **Trạng thái:** Đã Chấp Thuận & Triển Khai Thực Tế (Accepted & Implemented)
- **Hệ thống:** Smart City EV Parking & Charging Management Database System
- **Tác giả:** Nhóm #01 (Hội Người Cao Tuổi) — CSDL Nâng Cao HK1 2026–2027

---

## 1. Bối Cảnh Nghiệp Vụ & Bài Toán Kỹ Thuật (Context & Dilemma)

Trong mô hình Thực thể Mở rộng (EER) của hệ thống, hai cấu trúc phân cấp kế thừa cốt lõi tuân thủ ràng buộc **Chuyên biệt hóa Rời rạc Toàn phần (Disjoint & Total Specialization - `d, total`)**:
1. **Phân hệ Phương tiện (`vehicles`):** Mọi xe đăng ký vào hệ thống bắt buộc phải thuộc về đúng một trong hai phân lớp con: Xe điện (`electric_vehicles`) hoặc Xe truyền thống động cơ đốt trong (`conventional_vehicles`). Không tồn tại phương tiện chung chung không rõ phân lớp (`total`) và một xe không thể vừa là xe điện vừa là xe xăng (`disjoint`) (`BR08`–`BR11`).
2. **Phân hệ Ô đỗ (`parking_slots`):** Mọi vị trí ô đỗ vật lý thuộc trạm sạc bắt buộc phải thuộc về đúng một trong hai phân lớp con: Ô sạc xe điện chuyên dụng có trụ sạc (`ev_charging_slots`) hoặc Ô đỗ xe tiêu chuẩn (`regular_parking_slots`). Không tồn tại ô đỗ không xác định phân lớp (`total`) và một ô đỗ không thể vừa là ô sạc vừa là ô đỗ thường (`disjoint`) (`BR15`–`BR17`).

Theo phương pháp ánh xạ **Option 8A (Elmasri & Navathe Chapter 9)** được lựa chọn tại Bước 8:
- Bảng cha (`vehicles`, `parking_slots`) lưu trữ các thuộc tính chung và cột phân loại định danh (`vehicle_category`, `slot_type`).
- Các bảng con (`electric_vehicles`, `conventional_vehicles`, `ev_charging_slots`, `regular_parking_slots`) lưu trữ thuộc tính chuyên biệt, với Khóa chính đồng thời là Khóa ngoại `(PK, FK)` trỏ về bảng cha kèm chính sách `ON DELETE CASCADE, ON UPDATE RESTRICT`.

### Hai Thách Thức Kỹ Thuật Cần Giải Quyết:
1. **Bảo đảm Tính Rời rạc (`disjoint`):** Phải ngăn chặn tuyệt đối việc gắn thêm `conventional_vehicles` vào một phương tiện vốn đã là xe điện, hoặc gắn thêm `regular_parking_slots` vào một ô vốn đã là ô sạc EV; đồng thời ngăn chặn chèn subtype không khớp với giá trị cột discriminator trên bảng cha.
2. **Bảo đảm Tính Toàn phần (`total`):** Phải ngăn chặn việc chèn một dòng vào bảng cha (`vehicles`, `parking_slots`) mà không có dòng phân lớp con tương ứng, giải quyết triệt để sự phụ thuộc vòng khi hướng Khóa ngoại đi từ Bảng con $\rightarrow$ Bảng cha.

---

## 2. Giải Pháp Kiến Trúc Trên PostgreSQL (Commit-Time Deferrable Constraint Triggers)

Trên môi trường PostgreSQL tiêu chuẩn, hệ thống thiết lập ràng buộc kiểm tra toàn diện tại thời điểm `COMMIT` thông qua **Constraint Triggers DEFERRABLE INITIALLY DEFERRED** bao phủ trên cả Bảng cha lẫn Bảng con đối với mọi thao tác `INSERT`, `UPDATE`, và `DELETE`:

```sql
-- Hàm kiểm tra toàn vẹn chuyên biệt hóa (d, total) trên phân hệ phương tiện
CREATE OR REPLACE FUNCTION fn_check_vehicle_total_specialization()
RETURNS TRIGGER AS $$
DECLARE
    v_id VARCHAR(20);
    v_cat VARCHAR(20);
    v_ev_count INTEGER;
    v_cv_count INTEGER;
BEGIN
    v_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.vehicle_id ELSE NEW.vehicle_id END;
    
    -- Nếu bảng cha đã bị xóa trong transaction (cascade), bỏ qua kiểm tra
    SELECT vehicle_category INTO v_cat FROM vehicles WHERE vehicle_id = v_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    SELECT COUNT(*) INTO v_ev_count FROM electric_vehicles WHERE vehicle_id = v_id;
    SELECT COUNT(*) INTO v_cv_count FROM conventional_vehicles WHERE vehicle_id = v_id;

    -- 1. Bảo đảm Tính Rời rạc (Disjointness - d)
    IF v_ev_count > 0 AND v_cv_count > 0 THEN
        RAISE EXCEPTION 'Disjoint Specialization Violation (BR08): Vehicle (%) cannot have both electric and conventional records simultaneously.', v_id;
    END IF;

    -- 2. Bảo đảm Tính Toàn phần (Total - total) & Khớp Discriminator
    IF v_cat = 'ELECTRIC' THEN
        IF v_ev_count <> 1 OR v_cv_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR08): Vehicle (%) is categorized as ELECTRIC but must have exactly 1 electric_vehicles record and 0 conventional records (found ev=%, cv=%).', v_id, v_ev_count, v_cv_count;
        END IF;
    ELSIF v_cat = 'CONVENTIONAL' THEN
        IF v_cv_count <> 1 OR v_ev_count <> 0 THEN
            RAISE EXCEPTION 'Total Specialization Violation (BR08): Vehicle (%) is categorized as CONVENTIONAL but must have exactly 1 conventional_vehicles record and 0 electric records (found ev=%, cv=%).', v_id, v_ev_count, v_cv_count;
        END IF;
    END IF;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Áp dụng Constraint Triggers Deferrable trên cả bảng cha và 2 bảng con
CREATE CONSTRAINT TRIGGER trg_defer_check_vehicle_specialization
AFTER INSERT OR UPDATE OF vehicle_category ON vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_ev_specialization
AFTER INSERT OR UPDATE OR DELETE ON electric_vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();

CREATE CONSTRAINT TRIGGER trg_defer_check_cv_specialization
AFTER INSERT OR UPDATE OR DELETE ON conventional_vehicles
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW
EXECUTE FUNCTION fn_check_vehicle_total_specialization();
```

*(Thiết kế tương tự được áp dụng đồng bộ cho phân hệ ô đỗ `parking_slots`, `ev_charging_slots`, và `regular_parking_slots`)*.

---

## 3. Giải Pháp Kiến Trúc Trên SQLite (Kiến Trúc Khóa Vòng Đời Đa Tầng)

Do SQLite không hỗ trợ `CREATE CONSTRAINT TRIGGER` hoãn thực thi thủ tục, hệ thống tận dụng chuẩn SQL `DEFERRABLE INITIALLY DEFERRED` trên Khóa ngoại bảng con kết hợp với kiến trúc 5 lớp phòng thủ:

### 3.1. Khóa ngoại Bảng con Trì hoãn (Deferrable Foreign Keys)
Các bảng con được khai báo Khóa ngoại dạng hoãn kiểm tra:
```sql
FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE ON UPDATE RESTRICT DEFERRABLE INITIALLY DEFERRED
```
Cơ chế này cho phép bên trong một transaction hoặc trigger view, dòng bảng con có thể được ghi nhận trước dòng bảng cha mà không bị vi phạm khóa ngoại ngay lập tức.

### 3.2. Trigger Cưỡng chế Tính Toàn phần Trực tiếp trên Bảng cha (`AFTER INSERT`)
Khi một dòng được chèn trực tiếp vào `vehicles` hoặc `parking_slots`:
```sql
CREATE TRIGGER trg_enforce_vehicle_total_ins
AFTER INSERT ON vehicles
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'Total Specialization Violation: Electric vehicle must have an electric_vehicles subtype record.')
    WHERE NEW.vehicle_category = 'ELECTRIC'
      AND NOT EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);

    SELECT RAISE(ABORT, 'Total Specialization Violation: Conventional vehicle must have a conventional_vehicles subtype record.')
    WHERE NEW.vehicle_category = 'CONVENTIONAL'
      AND NOT EXISTS (SELECT 1 FROM conventional_vehicles WHERE vehicle_id = NEW.vehicle_id);
END;
```
👉 **Hệ quả:** Mọi câu lệnh chèn mồ côi trực tiếp vào bảng cơ sở `INSERT INTO vehicles (...) VALUES (..., 'ELECTRIC')` bị **chặn đứng tức thời** (`RAISE(ABORT)`).

### 3.3. Trigger Cưỡng chế Tính Rời rạc Trực tiếp trên Bảng con (`BEFORE INSERT`)
Ngăn chặn tuyệt đối việc gắn chồng lấn hoặc gắn sai phân lớp:
```sql
CREATE TRIGGER trg_disjoint_cv_ins
BEFORE INSERT ON conventional_vehicles
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'Disjoint Violation: Cannot insert conventional_vehicles for a vehicle that is not CONVENTIONAL.')
    WHERE (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) IS NOT NULL
      AND (SELECT vehicle_category FROM vehicles WHERE vehicle_id = NEW.vehicle_id) <> 'CONVENTIONAL';

    SELECT RAISE(ABORT, 'Disjoint Violation: Vehicle already has an electric_vehicles record.')
    WHERE EXISTS (SELECT 1 FROM electric_vehicles WHERE vehicle_id = NEW.vehicle_id);
END;
```
👉 **Hệ quả:** Mọi câu lệnh chèn thêm `conventional_vehicles` cho một xe đã có `electric_vehicles` hoặc có discriminator `'ELECTRIC'` bị **chặn đứng tức thời**.

### 3.4. View Đăng Ký Nguyên Tử (Atomic Registration Views with `INSTEAD OF INSERT`)
Ứng dụng tạo mới xe/ô đỗ thông qua các View chuyên dụng:
- Trigger `INSTEAD OF INSERT` chèn dòng con trước (hợp lệ nhờ `DEFERRABLE INITIALLY DEFERRED`), sau đó chèn dòng cha `vehicles`.
- Khi dòng cha được chèn, trigger `trg_enforce_vehicle_total_ins` kiểm tra thấy dòng con đã hiện hữu, do đó lệnh chèn hoàn thành nguyên tử và an toàn.

### 3.5. Cổng Kiểm Soát Nghiệp Vụ & Khóa Xóa Trực Tiếp Bảng Con
- `trg_prevent_direct_del_ev`: Cấm xóa dòng `electric_vehicles` trực tiếp khi xe cha còn tồn tại.
- `trg_gate_valid_vehicle_reservation`: Cấm sử dụng bất kỳ phương tiện hoặc ô đỗ nào vào giao dịch đặt chỗ nếu thiếu thông tin phân lớp.

---

## 4. Khung Nhìn Đối Soát Toàn Vẹn Chuyên Biệt Hóa (`v_orphan_specialization_audit`)

Khung nhìn đối soát tự động kiểm tra đồng thời cả 3 hình thức vi phạm:
1. **Thiếu Subtype (Total Violation):** Xe/ô đỗ không có dòng con tương ứng.
2. **Chồng lấn Subtype (Disjoint Violation):** Xe có đồng thời cả `electric_vehicles` và `conventional_vehicles`; ô đỗ có đồng thời cả `ev_charging_slots` và `regular_parking_slots`.
3. **Lệch Cột Phân loại (Discriminator Inconsistency):** Xe khai báo `ELECTRIC` nhưng lại gắn dòng `conventional_vehicles` hoặc ngược lại.

Truy vấn đối soát trên cơ sở dữ liệu mẫu **30.565 dòng**:
```sql
SELECT COUNT(*) FROM v_orphan_specialization_audit;
```
👉 **Kết quả:** Trả về chính xác **0 bản ghi vi phạm** trên toàn bộ hệ thống.

---

## 5. Bảng So Sánh Kiến Trúc SQLite vs PostgreSQL

| Tiêu chí | PostgreSQL (Enterprise) | SQLite (Embedded / Local) |
| :--- | :--- | :--- |
| **Cơ chế Chống Vi phạm Disjoint (`d`)** | Hàm `fn_check_vehicle_total_specialization` kiểm tra `v_ev_count > 0 AND v_cv_count > 0` | Trigger `BEFORE INSERT` trên từng bảng con chặn chèn chéo hoặc lệch discriminator |
| **Cơ chế Chống Vi phạm Total (`total`)** | `CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED` kiểm tra tại thời điểm `COMMIT` | `AFTER INSERT` trên bảng cha chặn chèn mồ côi + FK bảng con `DEFERRABLE` |
| **Phương thức Chèn Hợp lệ** | Multi-table `INSERT` trong khối `BEGIN...COMMIT` | Thao tác qua Registration Views (`INSTEAD OF INSERT`) hoặc chèn con trước trong `BEGIN...COMMIT` |
| **Khóa Bất biến Cột Discriminator** | Trigger `trg_lock_vehicle_category_upd` | Trigger `trg_lock_vehicle_category_upd` |
| **View Đối soát 3 Chiều** | Khung nhìn `v_orphan_specialization_audit` | Khung nhìn `v_orphan_specialization_audit` |
| **Trạng thái Thực nghiệm** | Đặc tả DDL đồng bộ trong `schema_phase1_ev.sql` | 100% Negative & Positive Tests Passed trên `smart_city_ev.db` |
