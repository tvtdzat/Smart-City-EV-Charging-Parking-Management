# Báo cáo Hoàn thiện Phase 4 & Kịch bản Bảo vệ Đồ án (INT1313)

**Đề tài:** Smart City EV Charging & Parking Management Database System  
**Nhóm #01:** Trần Văn Tiến Đạt (`n24dece062`) • Phạm Khánh Duy (`n24dece066`) • Nguyễn Khắc An (`n24dece053`)  
**Cơ sở dữ liệu:** PostgreSQL 17.12 (16 bảng Pure BCNF • 18 Khóa ngoại • 2 GiST Exclusion Constraints • 7 Views • Triggers đầy đủ)

---

## 1. Hạng mục Phase 4 đã hoàn thiện

1. **Backend REST API kết nối trực tiếp PostgreSQL 17 ([lab2_api_server.py](lab2_api_server.py)):**
   - Chạy mặc định với `--pg` vào database `smart_city_ev_phase3_review` (**30.533 bản ghi**, 4.000 hóa đơn, 3.512 phân đoạn sạc) hoặc bất kỳ database nào truyền qua `$env:PG_DSN` (kể cả bộ mẫu nhỏ `smart_city_ev_phase3_small_review`).
   - **9 REST API Endpoints** kèm **OpenAPI 3.0 (`/openapi.json`)** và **Swagger UI (`/docs`)**:
     - `GET /api/stats` — thống kê 16 bảng & KPI trực tiếp từ PostgreSQL 17.
     - `GET /api/stations`, `GET /api/tariffs` (kiểm cả `occupancy_used` + `charging_billing_details` cho `BR25`), `GET /api/users`, `GET /api/users/{user_id}`, `GET /api/reservations`, `GET /api/invoices`.
     - `POST /api/reservations` — bắt lỗi GiST `excl_reservations_no_overlap` (`SQLSTATE 23P01` → HTTP 400 `BR20/BR22`) và trigger `BR49` Anti-ICEing.
     - **`POST /api/invoices/{invoice_id}/pay` (Mới — hoàn thiện nốt `CTR05` & `BR46`):** khóa dòng `FOR UPDATE` trên `billing_invoices` và `ev_drivers`, từ chối hóa đơn đã trả (`BR47`), từ chối chủ xe thiếu ví (`CTR05`) hoặc số dư ví không đủ (`BR46/CTR05`), và trừ `wallet_balance` + cập nhật `payment_status = 'PAID', paid_at = CURRENT_TIMESTAMP` trong **cùng một giao dịch nguyên tử**.
     - `GET /api/queries` và `GET /api/queries/{Q01..Q12}` — nạp trực tiếp 12 câu truy vấn từ [phase3_complex_queries.sql](phase3_complex_queries.sql).
2. **Giao diện Web Dashboard (`/`):**
   - Hiển thị engine PostgreSQL 17 đang kết nối, 4 thẻ KPI sống, bảng Trạm, Biểu giá, Đặt chỗ, và bảng Đối soát Hóa đơn có bộ lọc `UNPAID`/`PAID` cùng **nút thanh toán nguyên tử 1-click (`💳 Trả Ví` / `🏦 VNPAY`)**.
   - 3 nút kiểm thử Trigger 1-click (Đặt chỗ hợp lệ HTTP 201, Chặn xe xăng `BR49` HTTP 400, Chặn trùng lịch GiST `BR22` HTTP 400).
   - Trình chạy trực tiếp 12 câu SQL `Q01–Q12` theo đúng phân công 3 thành viên.
3. **Slide thuyết trình bảo vệ (`/slides` — [Slide_Bao_Ve_Do_An_Nhom_01.html](Slide_Bao_Ve_Do_An_Nhom_01.html)):**
   - Đã đồng bộ toàn bộ sang số liệu PostgreSQL 17 thực tế (`30.533` dòng, `Q01–Q12`, GiST `23P01`, ân hạn 10 phút dưới 100% SOC, `CTR01`, `CTR05/BR46` thanh toán ví nguyên tử, và bảng Peer Evaluation).

---

## 2. Lệnh chạy Demo trực tiếp & Kiểm thử Tự động (PowerShell)

### Chạy bộ kiểm thử tự động 11 ca Phase 4 (không làm hỏng dữ liệu gốc)
```powershell
Set-Location 'D:\CSDL'
$env:PG_DSN = 'postgresql://postgres:123456@127.0.0.1:5432/smart_city_ev_phase3_review'
python -B .\lab2_api_server.py --pg --test
```

### Khởi động Web Dashboard + Swagger UI + Slide để bảo vệ
```powershell
Set-Location 'D:\CSDL'
$env:PG_DSN = 'postgresql://postgres:123456@127.0.0.1:5432/smart_city_ev_phase3_review'
python -B .\lab2_api_server.py --pg
```
Sau đó mở trình duyệt tại:
- **Web Dashboard & SQL Runner:** `http://127.0.0.1:8000/`
- **Slide thuyết trình 14 trang:** `http://127.0.0.1:8000/slides`
- **Swagger UI (OpenAPI 3.0):** `http://127.0.0.1:8000/docs`

---

## 3. Kịch bản Live Demo 5 phút trước Hội đồng

1. **Mở `/slides` (2 phút):** Trình bày nhanh 4 bài toán đô thị, sơ đồ EER (Overlapping User + Disjoint/Total Vehicle & Slot), chứng minh BCNF 16 bảng, và kiến trúc PostgreSQL 17.
2. **Mở `/` Web Dashboard (1,5 phút):**
   - Chỉ 4 thẻ KPI đọc trực tiếp từ **30.533 bản ghi** PostgreSQL 17.
   - Bấm **Kịch bản 2 (Xe xăng vào ô EV)** → hiện thông báo đỏ HTTP 400 bị `BR49` chặn.
   - Bấm **Kịch bản 3 (Đặt trùng giờ)** → hiện thông báo đỏ HTTP 400 bị GiST `BR20/BR22` chặn.
   - Ở bảng Hóa đơn, lọc **Chỉ hóa đơn CHƯA TRẢ (UNPAID)** → bấm **`💳 Trả Ví`** → chứng minh thanh toán nguyên tử `CTR05/BR46` (trừ ví + đổi `PAID` + hiển thị số dư ví còn lại ngay lập tức).
3. **Vấn đáp SQL cá nhân 15% (1,5 phút):**
   - Chọn lần lượt `Q01–Q04` (**Đạt**), `Q05–Q08` (**Duy**), `Q09–Q12` (**An**) ngay trên thanh dropdown Web Dashboard, bấm **▶ Chạy Truy vấn SQL** để hiện mã SQL, thời gian chạy (ms) và bảng kết quả sống từ PostgreSQL 17.
