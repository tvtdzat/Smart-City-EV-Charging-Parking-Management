# Smart City EV Charging & Parking Management — Gói Bàn Giao Toàn Diện (Phases 1–4)

Gói này chứa **đầy đủ toàn bộ mã nguồn, CSDL PostgreSQL 17, dữ liệu mẫu 42.074 bản ghi, bộ kiểm thử tự động, giao diện Web, sơ đồ thiết kế mới nhất và báo cáo** để bạn chỉ cần **giải nén → chạy test → hiểu toàn bộ hệ thống → tiếp tục phát triển ngay**.

---

## 1. Cấu trúc thư mục sau khi giải nén

```text
hi/
├── README_BAN_GIAO_VA_CHAY_TEST.md   ← Bạn đang đọc file này (tổng quan + hướng dẫn dev)
├── HUONG_DAN_CHAY_TEST.txt           ← Bản lệnh chạy nhanh dạng text ngắn gọn
├── RUN_SETUP_AND_TEST.ps1            ← Script PowerShell tự động tạo DB + nạp 42k dòng + test + chạy web
│
├── [CSDL PostgreSQL 17 — Phase 3]
│   ├── schema_full.sql               ← DDL chính: 16 bảng BCNF, 18 FK, 2 GiST, 7 View, Trigger, RBAC
│   ├── insert_mock_data.sql          ← Bộ mẫu 69 dòng tính tay (đối soát 3 hóa đơn lệch 0 đ)
│   ├── phase3_complex_queries.sql    ← 12 câu truy vấn phân tích Q01–Q12 (Đạt 1-4, Duy 5-8, An 9-12)
│   └── verify_postgres_phase3.py     ← Kiểm thử tự động Phase 3 (7 cụm, gồm test đồng thời 23P01)
│
├── [Sinh dữ liệu & Nạp DB]
│   ├── generate_30k_dataset.py       ← Sinh bộ dữ liệu 42.074 bản ghi (50 trạm, 930 ô 2 tầng B1/B2)
│   ├── seed_42k.sqlite3              ← File SQLite đã sinh sẵn (42.074 dòng, sẵn sàng nạp ngay)
│   ├── migrate_to_postgres.py        ← Nạp toàn bộ schema_full.sql + seed_42k.sqlite3 lên PostgreSQL 17
│   ├── upgrade_db_invariants.py      ← Các trigger/ràng buộc phiên bản SQLite (phụ thuộc của generator)
│   └── run_smart_city_ev_simulation.py ← Khởi tạo khung SQLite nền cho generator
│
├── [Ứng dụng Web & API — Phase 4]
│   ├── lab2_api_server.py            ← Backend REST API (http.server + psycopg 3 + Swagger /docs + 12 test)
│   ├── charging_demo.py              ← Mô phỏng phiên đỗ, sạc, phạt rút súng muộn và phát hành hóa đơn
│   ├── web_portal.html               ← Giao diện Web phân quyền theo vai trò (HTML/CSS/JS thuần)
│   └── Slide_Bao_Ve_Do_An_Nhom_01.html ← Slide thuyết trình tương tác (mở tại /slides)
│
├── docs/                             ← Báo cáo & tài liệu thiết kế chi tiết
│   ├── project.docx                  ← Bản báo cáo Word mới nhất (38 trang khổ dọc, Times New Roman)
│   ├── ADR_003_TOTAL_SPECIALIZATION_LIFECYCLE.md
│   ├── PHASE3_COMPLETION_REPORT.md
│   ├── PHASE4_COMPLETION_AND_DEFENSE_GUIDE.md
│   └── VERIFICATION_EVIDENCE_PHASES_1_TO_4.md
│
└── diagrams/                         ← Sơ đồ EER & Lược đồ Quan hệ mới nhất + file nguồn draw.io
    ├── eer_diagram_portrait.png / .svg         ← Hình 1: Core Chen EER khổ dọc A4
    ├── relational_schema_portrait.png / .svg   ← Hình 2: Crow's Foot 16 bảng BCNF khổ dọc A4
    ├── Figure1_EER_Conceptual_Diagram.drawio   ← File nguồn draw.io Hình 1 (bản đầy đủ thuộc tính)
    └── Figure2_Relational_Logical_Schema.drawio ← File nguồn draw.io Hình 2
```

---

## 2. Hướng dẫn cài đặt & chạy test ngay lập tức

### Yêu cầu môi trường (chỉ cài 1 lần)
1. **Python 3.10+**
2. **PostgreSQL 17+** (đang chạy ở cổng `5432`, nhớ mật khẩu user `postgres`)
3. Cài driver PostgreSQL cho Python ngay trong thư mục này:
   ```powershell
   python -m pip install "psycopg[binary]"
   ```

### Cách A — Chạy tự động 1 lệnh bằng script (Khuyên dùng)
Mở PowerShell tại thư mục giải nén và chạy:
```powershell
powershell -ExecutionPolicy Bypass -File .\RUN_SETUP_AND_TEST.ps1
```
Script sẽ hỏi mật khẩu PostgreSQL, tự tạo DB `smart_city_ev_phase3_review`, nạp đủ **42.074 bản ghi**, chạy kiểm thử **Phase 3 (7/7 PASS)** và **Phase 4 API (12/12 PASS)**, rồi khởi động luôn server tại `http://127.0.0.1:8000/`.

### Cách B — Chạy từng bước thủ công (nếu muốn kiểm soát chi tiết)
```powershell
$pass = 'MAT_KHAU_POSTGRES'
$psql = 'C:\Program Files\PostgreSQL\17\bin\psql.exe'   # Đổi nếu cài ở chỗ khác (VD: C:\PG17\bin\psql.exe)

# 1. Tạo DB sạch trên PostgreSQL 17
& $psql "postgresql://postgres:$pass@127.0.0.1:5432/postgres" -c "DROP DATABASE IF EXISTS smart_city_ev_phase3_review WITH (FORCE);"
& $psql "postgresql://postgres:$pass@127.0.0.1:5432/postgres" -c "CREATE DATABASE smart_city_ev_phase3_review;"

# 2. Nạp 16 bảng + trigger + 42.074 bản ghi từ seed_42k.sqlite3
#    (Nếu muốn tự sinh lại file seed mới: python -B .\generate_30k_dataset.py --output .\seed_42k.sqlite3)
$env:PG_DSN = "postgresql://postgres:$pass@127.0.0.1:5432/smart_city_ev_phase3_review"
python -B .\migrate_to_postgres.py --source .\seed_42k.sqlite3

# 3. Chạy kiểm thử tự động Phase 3 (7 cụm) & Phase 4 API (12 test)
$env:PG_TEST_DSN = "host=127.0.0.1 port=5432 user=postgres password=$pass dbname=smart_city_ev_phase3_review"
python -B .\verify_postgres_phase3.py
python -B .\lab2_api_server.py --pg --test

# 4. Khởi chạy Web App + REST API
python -B .\lab2_api_server.py --pg
```

### Truy cập sau khi bật server
* **Web Portal chính:** `http://127.0.0.1:8000/`
  * Bấm nút **`Chế độ Bảo vệ`** ở góc phải trên để hiện 4 tài khoản mẫu 1-Click (mật khẩu chung: **`123456`**):
    1. **Tài xế thuần:** `an.nguyen@gmail.com` (sở hữu cả xe điện & xe xăng)
    2. **Kỹ thuật viên thuần:** `khoa.vo@evcity.vn`
    3. **Kiêm nhiệm Tài xế + Operator (Overlapping):** `binh.tran@evcity.vn`
    4. **Quản trị viên (Admin):** `dung.pham@evcity.vn`
* **Swagger UI (OpenAPI 3.0):** mở `/docs` tại địa chỉ web đang chạy khi cần xem tài liệu API.
* **Slide thuyết trình:** `http://127.0.0.1:8000/slides`

### Demo tiền đỗ, tiền sạc và phí phạt

Chạy web ở chế độ PostgreSQL trên một bản sao dữ liệu mẫu. Đăng nhập bằng thẻ **Kỹ thuật viên** trong **Chế độ Bảo vệ**, rồi mở **Vận hành Trạm → Mô phỏng đỗ xe và sạc**.

1. **Chỉ tính tiền đỗ** mặc định đỗ 60 phút tại ô thường.
2. **Sạc qua hai khung giá** mặc định chạy từ 16:45 đến 17:15. Công suất mô phỏng 12 kW cho 6 kWh, chia đều qua mốc 17:00.
3. **Đỗ, sạc và phạt rút súng muộn** mặc định đỗ trước 5 phút, sạc 30 phút, chờ rút súng 25 phút và đỗ tiếp 5 phút. Pin dưới 100% được miễn 10 phút đầu. Chọn **Pin đạt 100%** để dùng ân hạn của biểu giá tại lúc dừng sạc.

Nhập **biển số xe** rồi bấm **Tìm phiếu** để xem các lịch đã xác nhận còn hiệu lực trong khu vực phụ trách. Nếu có nhiều lịch, chọn đúng trạm, ô và khung giờ. Mô phỏng lấy giờ vào từ giờ bắt đầu của lịch đã chọn. Form báo số phút cần giảm nếu thời lượng vượt lịch. Để trống biển số nếu muốn tạo phiếu mẫu cho `VEH-00001` tại một trạm phù hợp trong khu vực. Quản trị viên có thể thử trên toàn hệ thống, với `STA-00001` dùng cho phiếu mẫu mặc định. Các mốc thời gian dùng múi giờ Việt Nam.

Nút **Chạy mô phỏng và phát hành hóa đơn** ghi lại các mốc, phiên, phân đoạn cước và hóa đơn `UNPAID` trong một giao dịch. Kết quả hiển thị tiền đỗ, tiền điện, tiền phạt, thuế và tổng chốt. Khi muốn chạy lại một kịch bản với hóa đơn mới, chọn ngày giờ khác để tránh chồng lên phiên đã ghi.

Để mô phỏng cảm biến theo từng bước, vào **Vận hành Trạm → Giám sát cảm biến**, nhập biển số của xe đã đăng ký và bấm **Xe vào** ở ô tương ứng. Hệ thống gắn phiếu nếu xe có lịch còn trong giờ nhận chỗ. Bấm **Xe ra** để đóng phiên đỗ và trả hóa đơn cho chủ xe. Cách này tính phí đỗ theo thời gian thực giữa hai thao tác. Dùng form mô phỏng nếu muốn thử thêm tiền sạc và phạt.

---

## 3. Project đã hoàn thiện những gì? (Tóm tắt để nắm nhanh kiến trúc)

### Tầng Dữ liệu (PostgreSQL 17 — `schema_full.sql`)
* **16 bảng chuẩn BCNF tuyệt đối** với **18 khóa ngoại (`R01–R18`)** và **42.074 bản ghi** (50 trạm, 930 ô đỗ trên 2 tầng `B1/B2`, 5.000 người dùng, 6.000 phương tiện, 3.500 phiếu đặt chỗ, 4.000 phiên đỗ, 3.000 phiên sạc, 3.455 phân đoạn cước ToU, 4.000 hóa đơn đối soát lệch `0 đ`).
* **3 cây chuyên biệt hóa EER:**
  * `users` → `ev_drivers` / `station_operators` (`Overlapping, Partial`; Admin dùng cờ `is_system_admin`).
  * `vehicles` → `electric_vehicles` / `conventional_vehicles` (`Disjoint, Total` — cưỡng chế bởi Trigger `DEFERRABLE` theo `ADR-003`).
  * `parking_slots` → `ev_charging_slots` / `regular_parking_slots` (`Disjoint, Total` — `ADR-003`).
* **2 ràng buộc GiST Exclusion (`btree_gist`):**
  * `excl_reservations_no_overlap` (`BR22`, trả mã `23P01`): chống đặt trùng giờ đồng thời trên cùng 1 ô đỗ (khoảng nửa mở `[start, end)`).
  * `excl_tariff_plans_no_overlap` (`BR39`): chống chồng lấn khung giờ & ngày hiệu lực biểu phí ToU.
* **Hệ thống Trigger & 7 Views:**
  * Chặn xe xăng vào ô sạc điện trên cả `reservations` và `parking_sessions` (`BR49`).
  * Trạm `ONLINE` bắt buộc có `≥ 1` ô đỗ (`BR13`, test trực tiếp trên `STA-00003` có 0 ô).
  * Khóa bất biến phiên bản biểu phí đã tham chiếu (`BR39`/`BR40`), không lưu `applied_rate_per_kwh` trong `charging_billing_details`.
  * View tính tiền phân đoạn `v_charging_billing_details_amount`, View tổng hợp & đối soát VAT 10% `v_billing_invoices_summary`, View kiểm toán mồ côi `v_orphan_specialization_audit`.

### Tầng Backend & Web (`lab2_api_server.py` + `web_portal.html`)
* **Xác thực & Phân quyền chặt (RBAC + Chống IDOR):**
  * Token phiên `X-Session-Token` thu hồi thật khi logout (`POST /api/auth/logout`).
  * Chặn tài khoản `SUSPENDED`/`PENDING_VERIFICATION` (`403`).
  * Tài xế đặt lịch bằng xe của mình và thanh toán hóa đơn của mình. Tài xế hoặc Admin có thể hủy phiếu đang chờ hoặc đã xác nhận.
  * Operator chỉ thao tác với trạm trong quận hoặc khu vực được giao. Admin xem báo cáo, quản lý biểu giá và vận hành mọi khu vực. Chỉ Admin truy cập `/api/stats`, `/api/queries/*`, `/api/tariffs`, `/api/invoices`.
* **Nghiệp vụ & Trải nghiệm người dùng đã bổ sung:**
  * Đăng ký mới khởi tạo ví **`0 đ`**, validate 2 lớp (SĐT 10 số VN, họ tên có dấu, cổng sạc khớp PostgreSQL `CCS2/TYPE_2/CHADEMO/GB_T`, khóa ẩn 2 ô Hãng/Dòng khi chọn mẫu có sẵn).
  * Giới hạn **tối đa 5 phương tiện/tài khoản** + khóa danh mục **20 hãng xe thật**.
  * Luồng đặt chỗ: **Chọn Xe → Chọn Trạm → Chọn Ngày & Giờ → Chọn ô**. Web báo kết quả và giữ mã phiếu trên màn hình tới khi đóng thông báo hoặc gửi lượt đặt mới. API chặn lịch trùng theo ô hoặc xe và chặn đặt tại trạm ngừng hoạt động. Web chuyển phiếu chưa check-in sang `NO_SHOW` sau 15 phút khi máy chủ đang chạy.
  * **Phân hạng tự động + Tích điểm thưởng (`1 điểm = 1.000 đ`)** giảm trừ lúc thanh toán mà vẫn giữ `settled_total` đối soát lệch `0 đ` (`BR43/BR44`).
  * Thanh toán ví nguyên tử dùng `SELECT ... FOR UPDATE` chống bấm đúp / chạy song song.
  * **Operator:** hiện các trạm phụ trách, trước khi chuyển `MAINTENANCE`/`OFFLINE` có cảnh báo về ô có xe và lịch đang hiệu lực.
  * **Admin:** 4 KPI có nút Làm mới + giờ cập nhật, bảng 50 trạm + modal chi tiết sâu từng trạm, bảng Biểu giá đủ cột + form **`+ Thêm biểu giá mới`** (`POST /api/tariffs`) để test `BR39`, chạy trực tiếp 12 câu `Q01–Q12` chọn Top `20/50/100`, chống XSS (`escapeHtml`) và chống double-submit (`runLocked`).

---

## 4. Các điểm mở rộng / giới hạn hiện tại (nếu bạn muốn phát triển tiếp)

- Sự kiện xe vào, xe ra và sạc hiện là thao tác mô phỏng trên web.
- Quy tắc chống trùng trên cùng ô do GiST bảo vệ trong CSDL. Quy tắc cùng xe ở nhiều ô được kiểm tra tại API đặt chỗ.
- Có thể mở rộng giới hạn số lần đăng nhập sai và hỗ trợ thêm các dạng biển số xe máy.
