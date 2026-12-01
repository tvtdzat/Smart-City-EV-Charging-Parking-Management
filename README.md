# Smart City EV Charging & Parking Management

Đồ án cơ sở dữ liệu quản lý bãi đỗ xe và trạm sạc điện trong đô thị thông minh. Hệ thống quản lý người dùng, phương tiện, trạm và ô đỗ, đặt chỗ, phiên đỗ/sạc, biểu giá theo thời gian và hóa đơn.

Thư mục `Hi` chứa mã SQL PostgreSQL, dữ liệu mẫu, bộ kiểm thử, ứng dụng web demo, sơ đồ và báo cáo cho các Phase 1–4. Bản demo mô phỏng sự kiện xe vào/ra và sạc trên giao diện; chưa kết nối cảm biến, trụ sạc hoặc cổng thanh toán thực tế.

## 1. Nhóm thực hiện

| Thành viên | Mã sinh viên | Email học viện | Phần việc thiết kế ban đầu |
| --- | --- | --- | --- |
| Trần Văn Tiến Đạt | N24DECE062 | n24dece062@student.ptithcm.edu.vn | Phạm vi hệ thống, hành trình người dùng và quy tắc nghiệp vụ |
| Phạm Khánh Duy | N24DECE066 | n24dece066@student.ptithcm.edu.vn | Sơ đồ EER và lược đồ quan hệ |
| Nguyễn Khắc An | N24DECE053 | n24dece053@student.ptithcm.edu.vn | Từ điển dữ liệu, ngữ nghĩa quan hệ và chính sách tham chiếu |

Các truy vấn Phase 3 được chia theo nhóm: Đạt Q01–Q04, Duy Q05–Q08, An Q09–Q12.

## 2. Phạm vi và chức năng

| Vai trò | Chức năng trong bản demo |
| --- | --- |
| Khách chưa đăng nhập | Xem thông tin công khai về trạm, ô đỗ và biểu giá qua các API công khai |
| Tài xế | Đăng ký, quản lý xe, nạp ví mô phỏng, đặt/hủy chỗ, xem và thanh toán hóa đơn của mình |
| Nhân viên vận hành | Xem trạm trong khu vực được giao, cập nhật trạng thái trạm, mô phỏng cảm biến và phiên đỗ/sạc |
| Quản trị viên | Xem thống kê, hóa đơn, quản lý biểu giá, chạy Q01–Q12 và vận hành các khu vực |

Luồng đặt chỗ: **chọn phương tiện → chọn trạm → chọn ngày/giờ → chọn ô → xác nhận**. API kiểm tra chủ xe, trạng thái trạm và lịch trùng. Khi server đang chạy, tác vụ nền chuyển phiếu chưa check-in sang `NO_SHOW` sau thời hạn 15 phút.

Luồng sử dụng: **xe vào → phiên đỗ → phiên sạc nếu có → xe ra → phát hành hóa đơn → thanh toán**. Xe đỗ không bắt buộc phải sạc; một phiên đỗ có tối đa một phiên sạc.

## 3. Công nghệ và dữ liệu mẫu

- **CSDL chính:** PostgreSQL 17 trở lên; sử dụng extension `btree_gist` cho các ràng buộc loại trừ.
- **Backend:** Python 3.10+, `http.server`, Psycopg 3.
- **Frontend:** HTML, CSS và JavaScript thuần; có trang tài liệu API tại `/docs` và OpenAPI tại `/openapi.json`.
- **SQLite:** làm nguồn dữ liệu mẫu và phục vụ bộ sinh dữ liệu. Demo đỗ/sạc hiện yêu cầu chế độ PostgreSQL.
- **Môi trường chạy nhanh:** Windows và PowerShell với `RUN.cmd`.

Bộ `seed_42k.sqlite3` được kiểm đếm có **42.074 bản ghi trên 16 bảng**:

| Nhóm dữ liệu | Số bản ghi |
| --- | ---: |
| `users` | 5.000 |
| `ev_drivers` / `station_operators` | 4.488 / 157 |
| `vehicles` | 6.000 |
| `electric_vehicles` / `conventional_vehicles` | 4.501 / 1.499 |
| `charging_stations` / `tariff_plans` | 50 / 564 |
| `parking_slots` | 930 |
| `ev_charging_slots` / `regular_parking_slots` | 660 / 270 |
| `reservations` / `parking_sessions` | 3.500 / 4.000 |
| `charging_sessions` / `charging_billing_details` | 3.000 / 3.455 |
| `billing_invoices` | 4.000 |

Các ô đỗ mẫu thuộc hai tầng `B1` và `B2`. Số liệu trên mô tả file seed ban đầu; dữ liệu trong database sẽ thay đổi sau khi thao tác demo hoặc kiểm thử.

## 4. Cấu trúc thư mục

| File hoặc thư mục | Vai trò |
| --- | --- |
| [RUN.cmd](RUN.cmd) | Khởi động nhanh PostgreSQL demo riêng và web trên Windows |
| [RUN_SETUP_AND_TEST.ps1](RUN_SETUP_AND_TEST.ps1) | Xóa/tạo lại database review, nạp dữ liệu, chạy kiểm thử rồi mở server |
| [schema_full.sql](schema_full.sql) | 16 bảng, 18 FK, 2 GiST Exclusion, 7 view, index, hàm, trigger và các role CSDL |
| [insert_mock_data.sql](insert_mock_data.sql) | Bộ dữ liệu SQL nhỏ phục vụ giải thích, tính tay và đối chiếu |
| [seed_42k.sqlite3](seed_42k.sqlite3) | Dữ liệu mẫu lớn để nạp vào PostgreSQL |
| [migrate_to_postgres.py](migrate_to_postgres.py) | Tạo schema và nạp dữ liệu vào database PostgreSQL trống |
| [generate_30k_dataset.py](generate_30k_dataset.py) | Sinh dữ liệu SQLite; tên file được giữ từ phiên bản trước |
| [run_smart_city_ev_simulation.py](run_smart_city_ev_simulation.py) / [upgrade_db_invariants.py](upgrade_db_invariants.py) | Khởi tạo và bổ sung ràng buộc SQLite cho bộ sinh |
| [phase3_complex_queries.sql](phase3_complex_queries.sql) | 12 truy vấn phân tích Q01–Q12 |
| [verify_postgres_phase3.py](verify_postgres_phase3.py) | Kiểm thử toàn vẹn, tính phí, truy vấn và giao dịch đồng thời trên PostgreSQL |
| [lab2_api_server.py](lab2_api_server.py) | REST API, xác thực/phân quyền, server web và bộ kiểm thử API |
| [charging_demo.py](charging_demo.py) | Mô phỏng xe vào/ra, đỗ/sạc và phát hành hóa đơn |
| [web_portal.html](web_portal.html) | Giao diện người dùng |
| [Slide_Bao_Ve_Do_An_Nhom_01.html](Slide_Bao_Ve_Do_An_Nhom_01.html) | Slide thuyết trình tại `/slides` |
| [docs/project.docx](docs/project.docx) | Báo cáo Word |
| [docs/ADR_003_TOTAL_SPECIALIZATION_LIFECYCLE.md](docs/ADR_003_TOTAL_SPECIALIZATION_LIFECYCLE.md) | Quyết định thực thi chuyên biệt hóa toàn phần |
| [docs/PHASE3_COMPLETION_REPORT.md](docs/PHASE3_COMPLETION_REPORT.md) / [docs/PHASE4_COMPLETION_AND_DEFENSE_GUIDE.md](docs/PHASE4_COMPLETION_AND_DEFENSE_GUIDE.md) | Tài liệu bàn giao và hướng dẫn bảo vệ |
| [docs/VERIFICATION_EVIDENCE_PHASES_1_TO_4.md](docs/VERIFICATION_EVIDENCE_PHASES_1_TO_4.md) | Minh chứng kiểm tra qua các giai đoạn |
| [diagrams/](diagrams/) | Sơ đồ PNG, SVG và nguồn draw.io |

Một số tài liệu bàn giao ghi kết quả của các phiên bản trước. Khi đối chiếu triển khai hiện tại, dùng `schema_full.sql`, mã nguồn đang có và kết quả chạy thực tế; số liệu seed hiện tại được nêu ở mục 3.

## 5. Chạy nhanh bằng RUN.cmd

### 5.1. Chuẩn bị một lần

1. Cài Python 3.10+ và bảo đảm gọi được `python` trong PowerShell.
2. Cài PostgreSQL 17+ cùng các công cụ `initdb`, `pg_ctl`, `psql`.
3. Mở PowerShell tại thư mục chứa `RUN.cmd` và cài driver:

```powershell
python -m pip install psycopg
```

`RUN.cmd` sử dụng implementation Python của Psycopg và thư viện `libpq.dll` trong bản PostgreSQL đã cài. Cách này đã được kiểm tra nạp thư viện trên máy dùng Python 3.14 và PostgreSQL 18, sau khi DLL của gói Psycopg binary bị Windows Application Control chặn.

### 5.2. Khởi động

Nhấp đúp `RUN.cmd` hoặc chạy trong PowerShell tại thư mục dự án:

```powershell
.\RUN.cmd
```

Launcher tìm PostgreSQL, tạo cụm dữ liệu demo riêng nếu chưa có, nạp seed khi database chưa sẵn sàng và khởi động web. Nếu tìm thấy demo đang hoạt động ở cổng được hỗ trợ, launcher mở lại trang đó.

| Thành phần | Cấu hình mặc định của RUN.cmd |
| --- | --- |
| PostgreSQL demo | `127.0.0.1:55433` |
| Database | `smart_city_ev_phase3_run` |
| Web | Cổng trống đầu tiên trong `8002–8009` |
| Thư mục dữ liệu và log | `%LOCALAPPDATA%\SmartCityEV\QuickRun` |
| Xác thực PostgreSQL | Mật khẩu riêng được tạo tự động và bảo vệ bằng Windows DPAPI |

Đọc địa chỉ web launcher hiển thị, thường là `http://127.0.0.1:8002/`. Cổng có thể thay đổi. `RUN.cmd` không chạy bộ kiểm thử nghiệm thu; mục 7 hướng dẫn kiểm thử riêng.

Web chạy nền; đóng cửa sổ launcher không dừng web hoặc PostgreSQL demo. Các lần mở sau tái sử dụng dữ liệu đã tạo. Không xóa thư mục trạng thái để xử lý lỗi nếu còn cần giữ dữ liệu demo.

Có thể chỉ định thư mục PostgreSQL trước khi chạy, ví dụ:

```powershell
$env:PG_BIN = "C:\Program Files\PostgreSQL\18\bin"
.\RUN.cmd
```

Thay `18` bằng phiên bản PostgreSQL phù hợp trên máy. Cụm dữ liệu đã khởi tạo cần bộ công cụ đúng phiên bản major.

## 6. Chạy thủ công bằng PowerShell

Cách này dùng PostgreSQL đang chạy ở cổng `5432`, tách biệt với database/cổng của `RUN.cmd`. Mở PowerShell ngay tại thư mục chứa `lab2_api_server.py`.

### 6.1. Cấu hình môi trường

```powershell
# Đổi đường dẫn theo bản PostgreSQL đã cài.
$env:PG_BIN = "C:\Program Files\PostgreSQL\18\bin"
$env:PATH = $env:PG_BIN + ";" + $env:PATH
$env:PSYCOPG_IMPL = "python"
$env:PYTHONUTF8 = "1"

python -m pip install psycopg
python -B -c "import psycopg; print(psycopg.__version__)"

$matKhau = Read-Host "Nhap mat khau PostgreSQL cua user postgres" -AsSecureString
$env:PGPASSWORD = [System.Net.NetworkCredential]::new("", $matKhau).Password
$env:PG_DSN = "postgresql://postgres@127.0.0.1:5432/smart_city_ev_phase3_review"
```

### 6.2. Tạo và nạp database mới

Chỉ thực hiện bước này khi chưa có database review. Lệnh dưới tạo mới, không xóa database đã tồn tại:

```powershell
& "$env:PG_BIN\psql.exe" -X -h 127.0.0.1 -p 5432 -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE smart_city_ev_phase3_review;"
if ($LASTEXITCODE -ne 0) { throw "Khong tao duoc database. Kiem tra ket noi hoac database da ton tai." }

python -B .\migrate_to_postgres.py --source .\seed_42k.sqlite3
if ($LASTEXITCODE -ne 0) { throw "Nap du lieu that bai; xem thong bao loi o tren." }
```

Loader đọc `schema_full.sql` và file seed, rồi nạp trong một giao dịch. Loader từ chối database đã có bảng/view trong schema `public`. Nếu đã nạp dữ liệu thành công trước đó, bỏ qua bước tạo/nạp và chuyển sang khởi động web.

### 6.3. Khởi động web

```powershell
python -B .\lab2_api_server.py --pg
```

Truy cập [Web Portal](http://127.0.0.1:8000/), [API Docs](http://127.0.0.1:8000/docs), [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) hoặc [Slides](http://127.0.0.1:8000/slides).

Giữ cửa sổ PowerShell này mở trong khi sử dụng. Nhấn `Ctrl + C` để dừng web. Chạy lại mục 6.1 khi mở một phiên PowerShell mới vì các biến môi trường trên chỉ áp dụng cho phiên đó và các tiến trình con.

### 6.4. Script thiết lập lại và kiểm thử

**Cảnh báo: `RUN_SETUP_AND_TEST.ps1` thực hiện `DROP DATABASE ... WITH (FORCE)` và tạo lại `smart_city_ev_phase3_review`. Toàn bộ dữ liệu hiện có trong database này sẽ bị xóa, các kết nối tới nó bị ngắt. Chỉ dùng với database demo có thể làm lại.**

Sau khi cấu hình môi trường như mục 6.1, có thể chạy:

```powershell
powershell -ExecutionPolicy Bypass -File .\RUN_SETUP_AND_TEST.ps1
```

Script hỏi mật khẩu PostgreSQL, nạp seed, chạy kiểm thử rồi bật web ở cổng `8000`. Nếu hỏi đường dẫn `psql.exe`, nhập đường dẫn thực tế, ví dụ `C:\Program Files\PostgreSQL\18\bin\psql.exe`. Script hiện không tự dò thư mục PostgreSQL 18 trong danh sách đường dẫn mặc định.

Luôn đọc kết quả của từng lệnh; script chưa kiểm tra mã thoát của mọi tiến trình con, nên việc web được khởi động không chứng minh tất cả kiểm thử đã đạt.

## 7. Kiểm thử

Sử dụng database review riêng có dữ liệu mẫu, với cấu hình môi trường ở mục 6.1. Không dùng database đang phục vụ người dùng thật vì các bài kiểm thử có thao tác ghi.

```powershell
$env:PG_TEST_DSN = $env:PG_DSN
python -B .\verify_postgres_phase3.py
python -B .\lab2_api_server.py --pg --test
```

| Bộ kiểm thử | Phạm vi |
| --- | --- |
| `verify_postgres_phase3.py` | 7 nhóm: kiểm toán cấu trúc/dữ liệu, đặt chỗ đồng thời, chuyên biệt hóa tại COMMIT, tính phí, toàn vẹn liên kết, chốt hóa đơn đồng thời, Q01–Q12 |
| `lab2_api_server.py --pg --test` | 12 ca API: xác thực, đọc dữ liệu, đặt chỗ, BR49, lịch trùng, truy vấn, thanh toán và phân quyền |

Phase 3 yêu cầu tên database dạng `smart_city_ev_phase3_<label>`, ví dụ `smart_city_ev_phase3_review`. Bộ kiểm thử API dùng `PG_DSN`; bộ Phase 3 dùng `PG_TEST_DSN`.

Kết quả kỳ vọng: các nhóm Phase 3 báo `[PASS]`, và bộ API hoàn tất đủ 12 ca. README này không thay thế log nghiệm thu; kết quả thực tế phụ thuộc dữ liệu và môi trường tại lần chạy.

## 8. Tài khoản và kịch bản demo

Trên giao diện, mở **Chế độ Bảo vệ** để chọn tài khoản mẫu. Mật khẩu demo chung: **`123456`**.

| Tài khoản | Vai trò |
| --- | --- |
| `an.nguyen@gmail.com` | Tài xế; có cả xe điện và xe thường |
| `khoa.vo@evcity.vn` | Nhân viên vận hành |
| `binh.tran@evcity.vn` | Kiêm nhiệm tài xế và vận hành |
| `dung.pham@evcity.vn` | Quản trị viên |

Các kịch bản có thể trình bày:

1. Tài xế chọn phương tiện rồi đặt chỗ; xe thường không được đặt ô sạc điện.
2. Operator mở **Vận hành Trạm → Mô phỏng đỗ xe và sạc** để chạy ca chỉ đỗ, sạc qua hai khung giá hoặc sạc kèm idle.
3. Nhập biển số và tìm phiếu đặt đã xác nhận, hoặc để trống để dùng xe mẫu theo phạm vi vận hành.
4. Chạy mô phỏng để lưu phiên, các phân đoạn cước và hóa đơn `UNPAID` trong cùng giao dịch.
5. Tài xế sở hữu xe mở hóa đơn, nạp ví mô phỏng nếu cần rồi thanh toán.
6. Admin xem thống kê và thực thi Q01–Q12 trên web.

Trong **Giám sát cảm biến**, thao tác **Xe vào/Xe ra** mô phỏng phiên đỗ theo thời gian thực; dùng form mô phỏng nếu muốn thử nhanh thời lượng sạc và idle. Các mốc giờ trong nghiệp vụ dùng múi giờ Việt Nam.

## 9. Mô hình dữ liệu và các ràng buộc chính

### 9.1. Danh sách 16 bảng

| # | Bảng | Khóa và vai trò chính |
| ---: | --- | --- |
| 1 | `users` | PK `user_id`; email/điện thoại duy nhất; thông tin tài khoản và cờ `is_system_admin` |
| 2 | `ev_drivers` | PK/FK `user_id`; giấy phép lái xe, RFID, ví và hạng thành viên |
| 3 | `station_operators` | PK/FK `user_id`; mã nhân viên, chứng nhận và khu vực phụ trách |
| 4 | `vehicles` | PK `vehicle_id`; FK `owner_user_id`; biển số duy nhất và loại xe |
| 5 | `electric_vehicles` | PK/FK `vehicle_id`; dung lượng pin, công suất và chuẩn cổng sạc |
| 6 | `conventional_vehicles` | PK/FK `vehicle_id`; nhiên liệu và dung tích động cơ |
| 7 | `charging_stations` | PK `station_id`; vị trí và trạng thái trạm |
| 8 | `tariff_plans` | PK `tariff_id`; FK `station_id`; khung giá và ngày hiệu lực |
| 9 | `parking_slots` | PK `slot_id`; FK `station_id`; UNIQUE `(station_id, slot_number)` |
| 10 | `ev_charging_slots` | PK/FK `slot_id`; serial trụ duy nhất, cổng, công suất và tín hiệu cắm |
| 11 | `regular_parking_slots` | PK/FK `slot_id`; mái che, kích cỡ và hỗ trợ tiếp cận |
| 12 | `reservations` | PK `booking_id`; FK `slot_id`, `vehicle_id`; lịch và trạng thái đặt chỗ |
| 13 | `parking_sessions` | PK `parking_session_id`; xe, ô, thời gian đỗ và liên kết phiếu tùy chọn |
| 14 | `charging_sessions` | PK `charging_session_id`; FK/UNIQUE `parking_session_id`; công tơ, SOC và idle |
| 15 | `charging_billing_details` | PK `detail_id`; FK tới phiên sạc và biểu giá; thời gian/kWh từng phân đoạn |
| 16 | `billing_invoices` | PK `invoice_id`; FK/UNIQUE `parking_session_id`; tổng tiền chốt và thanh toán |

`reservations` không lưu `user_id`. Chủ xe được xác định qua `reservations.vehicle_id → vehicles.owner_user_id`. Phiên đỗ tham chiếu phiếu bằng FK ghép `(booking_id, slot_id, vehicle_id)` để các liên kết khớp nhau.

### 9.2. Chuyên biệt hóa EER

| Bảng cha | Bảng con | Ràng buộc |
| --- | --- | --- |
| `users` | `ev_drivers`, `station_operators` | **Overlapping, Partial**: được kiêm nhiệm hoặc không thuộc hai nhóm |
| `vehicles` | `electric_vehicles`, `conventional_vehicles` | **Disjoint, Total**: mỗi xe thuộc đúng một nhóm |
| `parking_slots` | `ev_charging_slots`, `regular_parking_slots` | **Disjoint, Total**: mỗi ô thuộc đúng một nhóm |

Total Specialization trên PostgreSQL dùng constraint trigger `DEFERRABLE INITIALLY DEFERRED`. Khi tạo xe hoặc ô đỗ, cần ghi đầy đủ bảng cha và bảng con trong cùng giao dịch trước `COMMIT`. Khóa ngoại đơn thuần không bảo đảm bảng cha luôn có bản ghi con.

### 9.3. Kiểm soát toàn vẹn

- **BR49 Anti-ICEing:** trigger chặn xe `CONVENTIONAL` đặt hoặc sử dụng ô `EV_CHARGING`, áp dụng trên cả `reservations` và `parking_sessions`.
- **BR22 chống trùng ô:** GiST Exclusion với khoảng nửa mở `[start, end)` trên phiếu `PENDING`, `CONFIRMED`, `CHECKED_IN`; hai lượt liền kề được phép. Lỗi xung đột có SQLSTATE `23P01`.
- **Chống trùng phương tiện:** API khóa hàng xe và kiểm tra lịch trước khi đặt.
- **BR13:** trạm `ONLINE` phải có ít nhất một ô; trạm `OFFLINE` có thể chưa có ô.
- **BR39/BR40:** kiểm soát chồng lấn biểu giá; khóa phiên bản giá đã được sử dụng/tham chiếu.
- **BR43/BR44:** kiểm tra tổng hóa đơn khi phát hành, bảo vệ số tiền chốt và các dữ liệu nguồn liên quan.
- **Thanh toán:** kiểm tra chính chủ, trạng thái hóa đơn, hồ sơ ví và số dư; dùng khóa `FOR UPDATE` trong giao dịch PostgreSQL.
- **Xóa dữ liệu:** các liên kết bảo vệ lịch sử dùng `ON DELETE RESTRICT`; liên kết bảng con tới bảng cha dùng `CASCADE` theo từng FK. Không áp dụng một chính sách xóa chung cho toàn bộ hệ thống.

Thiết kế được tổ chức theo các phụ thuộc hàm và phần chứng minh chuẩn hóa trong báo cáo. Đối chiếu chi tiết với [báo cáo](docs/project.docx) thay vì suy ra BCNF chỉ từ số lượng bảng hoặc khóa chính.

## 10. Tính phí và hóa đơn

| Thành phần | Cách xác định |
| --- | --- |
| Tiền điện | Từng phân đoạn: `ROUND(energy_kwh * rate_per_kwh, 2)`; cộng các phân đoạn của phiên |
| Tiền đỗ | Theo thời lượng thực và biểu giá phù hợp; miễn tiền đỗ trong thời gian sạc theo quy tắc của đồ án |
| Idle sau khi ngừng sạc | Tính đến lúc rút súng, sau thời gian ân hạn; đơn giá lấy từ biểu giá tại thời điểm kết thúc sạc |
| Ân hạn khi SOC đạt 100% | Lấy `grace_period_minutes` từ biểu giá |
| Ân hạn khi SOC dưới 100% | 10 phút sau khi dừng sạc |
| VAT mô phỏng | 10% trên tổng tiền điện, tiền đỗ và idle |
| Tổng tiền hóa đơn | Tổng ba khoản phí và VAT, được chốt trong `settled_total` |

Sau khi rút súng, nếu xe vẫn đỗ thì tiếp tục tính phí đỗ theo biểu giá. Đơn giá idle và ân hạn khi đầy pin không bị cố định trong README; chúng phụ thuộc cấu hình biểu giá.

`v_charging_billing_details_amount` tính tiền từng phân đoạn. `v_billing_invoices_summary` tổng hợp tiền điện, tiền đỗ, idle, VAT và đối chiếu với `settled_total`. Các hàm/trigger kiểm tra nằm trong `schema_full.sql`; thao tác tạo dữ liệu mô phỏng nằm trong `charging_demo.py`.

VAT, lịch ngày lễ và các mức phí là giả định của đồ án phục vụ demo, không phải hệ thống thu phí thương mại đã tích hợp thực tế.

## 11. Sơ đồ và tài liệu

![Sơ đồ EER](diagrams/eer_diagram_portrait.png)

![Lược đồ quan hệ](diagrams/relational_schema_portrait.png)

- Nguồn chỉnh sửa: [EER draw.io](diagrams/Figure1_EER_Conceptual_Diagram.drawio), [Relational Schema draw.io](diagrams/Figure2_Relational_Logical_Schema.drawio).
- Bản vector: [EER SVG](diagrams/eer_diagram_portrait.svg), [Relational Schema SVG](diagrams/relational_schema_portrait.svg).
- Báo cáo: [project.docx](docs/project.docx).
- Quyết định thiết kế: [ADR-003](docs/ADR_003_TOTAL_SPECIALIZATION_LIFECYCLE.md).

## 12. Giới hạn hiện tại và xử lý lỗi

### Giới hạn

- Cảm biến, sự kiện sạc, nạp ví và thanh toán ngoài ví là mô phỏng; chưa kết nối thiết bị hoặc dịch vụ tài chính thực.
- Session đăng nhập và số điểm đã đổi lưu trong bộ nhớ tiến trình (`ACTIVE_SESSIONS`, `REDEEMED_POINTS`); không được giữ qua lần khởi động lại server.
- Bản demo có cơ chế xác thực mẫu và mật khẩu dùng chung cho dữ liệu seed; chưa phù hợp để triển khai cho người dùng thật.
- Backend mặc định lắng nghe trên `127.0.0.1`; các API vận hành còn kiểm tra quyền và khu vực ở tầng ứng dụng. Các role SQL không thay thế những kiểm tra này.
- Dữ liệu sau demo có thể khác seed: hóa đơn đã thanh toán, số dư ví thay đổi hoặc phiếu chuyển `NO_SHOW`. Không giả định dữ liệu luôn còn trạng thái ban đầu.

### Lỗi thường gặp

| Hiện tượng | Cách kiểm tra |
| --- | --- |
| `python` không được nhận diện | Kiểm tra cài đặt Python và PATH; chạy `python --version` |
| `no pq wrapper available`, DLL bị Application Control chặn | Dùng bản `RUN.cmd` hiện tại hoặc cấu hình `PG_BIN`, PATH và `PSYCOPG_IMPL=python` như mục 6.1; kiểm tra có `libpq.dll` trong PostgreSQL `bin` |
| Kết nối PostgreSQL bị từ chối | Kiểm tra server đã chạy, cổng, database và mật khẩu; phân biệt cổng `55433` của RUN với `5432` của cách thủ công |
| Loader báo database đã có bảng/view | Bỏ qua bước nạp nếu đã thiết lập; muốn tạo bộ mẫu mới thì dùng database trống khác |
| Web cổng `8000` đang bận | Dừng đúng server cũ hoặc dùng `RUN.cmd` để chọn cổng trong dải demo |
| RUN báo lỗi nhưng cửa sổ đóng nhanh | Mở PowerShell tại dự án rồi chạy `.\RUN.cmd`; xem `web-error.log`, `web.log`, `postgres.log` trong thư mục trạng thái |
| Không có hóa đơn cho lượt sử dụng mới | Đặt chỗ chưa phải phát hành hóa đơn; hoàn tất phiên đỗ/mô phỏng và xe ra trước khi xem hóa đơn |

## 13. Tài liệu tham khảo

- R. Elmasri, S. B. Navathe, *Fundamentals of Database Systems*, 7th edition — EER, ánh xạ quan hệ, phụ thuộc hàm và chuẩn hóa.
- [PostgreSQL Documentation](https://www.postgresql.org/docs/) — constraints, transactions, range types, GiST và triggers.
- [Psycopg 3 Documentation](https://www.psycopg.org/psycopg3/docs/) — kết nối Python với PostgreSQL.

Các tài liệu tham khảo hỗ trợ thiết kế; README không khẳng định hệ thống đã được chứng nhận tuân thủ một tiêu chuẩn công nghiệp.
