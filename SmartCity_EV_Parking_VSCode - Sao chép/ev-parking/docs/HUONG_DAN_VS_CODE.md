# Hướng dẫn chạy đồ án Database trên Windows + VS Code

Dự án: **Smart City EV Charging & Parking Management**.

Đọc theo thứ tự từ bước 1. Bạn không cần tự chép hàng nghìn dòng code: bộ ZIP đã có sẵn file. Phần “tự tạo file” ở bước 4 giúp bạn hiểu cách tạo lại cấu trúc khi cần.

## 1. Phân biệt các phần

| Thành phần | Công dụng |
|---|---|
| PostgreSQL | Máy chủ thực sự lưu bảng, dữ liệu và kiểm tra ràng buộc SQL |
| Python | Chạy menu để nhập thông tin và gọi các hàm trong database |
| VS Code | Mở, sửa code và chạy lệnh trong Terminal |
| pgAdmin / SQL Shell (psql) | Tạo database, xem bảng, chạy SQL trực tiếp |

Đây là ứng dụng **menu trong Terminal**, chưa có giao diện website. Dữ liệu vẫn lưu trong PostgreSQL khi tắt VS Code. Cảm biến được mô phỏng bằng thao tác xe vào, bắt đầu sạc, rút sạc, xe ra. Nạp ví cũng là mô phỏng; không kết nối MoMo/VNPAY thật.

## 2. Cài phần mềm

### 2.1 Python

1. Mở https://www.python.org/downloads/windows/.
2. Cài **Python 3.12, bản 64-bit** cho bộ code này.
3. Trong màn hình cài đặt, đánh dấu **Add python.exe to PATH** rồi chọn Install Now.
4. Mở Command Prompt, nhập:

```bat
py -3.12 --version
```

Phải hiện `Python 3.12.x`. Nếu máy đã có Python 3.12 thì bỏ qua cài lại.

### 2.2 PostgreSQL

1. Mở https://www.postgresql.org/download/windows/.
2. Cài **PostgreSQL 16.x, 64-bit** (code đã kiểm tra trên PostgreSQL 16.2).
3. Giữ các thành phần PostgreSQL Server, pgAdmin 4 và Command Line Tools.
4. Đặt mật khẩu cho tài khoản quản trị `postgres`. **Ghi nhớ mật khẩu do bạn tự đặt.**
5. Giữ cổng mặc định **5432**, trừ khi máy đã có PostgreSQL chạy ở cổng này.
6. Kết thúc cài đặt; không cần cài thêm gói từ Stack Builder cho bài này.

`btree_gist` là extension PostgreSQL dùng cho chống trùng lịch; setup sẽ yêu cầu tạo extension này. Bản cài PostgreSQL đầy đủ cần có sẵn extension. Nếu máy trường cấm tạo extension, nhờ quản trị chạy `CREATE EXTENSION btree_gist;` trong database của bạn.

### 2.3 VS Code

1. Cài từ https://code.visualstudio.com/ nếu chưa có.
2. Mở VS Code → Extensions (`Ctrl+Shift+X`).
3. Cài extension **Python**, nhà phát hành **Microsoft**.
4. Không bắt buộc cài Code Runner hoặc extension SQL để chạy dự án.

## 3. Tạo database trước

Cách dễ nhất dùng pgAdmin:

1. Mở **pgAdmin 4** từ Start Menu.
2. Mở Servers → PostgreSQL 16; nhập mật khẩu `postgres` nếu được hỏi.
3. Nhấp phải **Databases → Create → Database…**.
4. Database: `ev_parking`.
5. Owner: `postgres` → Save.

Bạn mới tạo chiếc “hộp” database. Các bảng sẽ được `setup_db.py` tạo ở bước 6.

Cách khác, mở **SQL Shell (psql)** từ Start Menu. Các câu hỏi Server, Database, Port, Username có thể Enter để giữ mặc định, sau đó nhập mật khẩu. Mật khẩu có thể không hiện ký tự khi gõ; đó là bình thường. Chạy:

```sql
CREATE DATABASE ev_parking;
\q
```

Chỉ chọn **một** cách tạo database, không cần làm cả hai.

## 4. Giải nén và mở đúng thư mục

1. Tải ZIP, nhấp phải → **Extract All…**.
2. Đặt thư mục dự án tại `D:\DatabaseProject\ev-parking` chẳng hạn. Nếu không có ổ D, dùng `C:\DatabaseProject\ev-parking`.
3. VS Code → **File → Open Folder…** → chọn thư mục `ev-parking` chứa trực tiếp `app.py`.
4. Bên trái phải thấy `app.py`, `db.py`, `setup_db.py`, thư mục `sql`, `docs`, `tests`.

Nếu tự tạo file từ đầu: ở Explorer bên trái, nhấp **New Folder** để tạo `sql`, `docs`, `tests`; nhấp **New File** để tạo đúng tên `app.py`, `db.py`, `demo.py`, `setup_db.py`, `requirements.txt`, `config.example.ini`. Sau đó lấy nội dung tương ứng trong bộ code. Không tạo `app.py.txt`, không dán SQL vào file Python.

| File | Nội dung |
|---|---|
| `sql/01_schema.sql` | 16 bảng, PK/FK/UNIQUE/CHECK/EXCLUDE và index |
| `sql/02_logic.sql` | View tính dữ liệu dẫn xuất, trigger kiểm tra liên bảng |
| `sql/03_workflows.sql` | Hàm đặt chỗ, xe vào, sạc, xe ra, thanh toán |
| `sql/04_seed.sql` | Dữ liệu mẫu |
| `sql/05_queries.sql` | JOIN, GROUP BY, HAVING, CTE, window function, EXPLAIN |
| `sql/06_security.sql` | Nhóm quyền đọc / vận hành / quản trị |
| `sql/07_tests.sql` | 30 ca kiểm thử database; tự rollback dữ liệu test |
| `sql/08_performance.sql` | Benchmark với 20.000 booking trên database thử nghiệm |
| `db.py` | Đọc cấu hình và mở kết nối |
| `setup_db.py` | Tạo database schema và dữ liệu mẫu trong một transaction |
| `app.py` | Menu nhập liệu |
| `demo.py` | Demo tự động có kết quả 85.000 đồng |
| `tests/test_database.py` | 20 integration test Python để bạn chạy trên máy |

## 5. Mở Terminal đúng loại và cài thư viện

Trong VS Code:

1. Chọn **Terminal → New Terminal**.
2. Ở mũi tên cạnh dấu `+` của Terminal → **Select Default Profile → Command Prompt**.
3. Mở Terminal mới. Hướng dẫn này dùng **Command Prompt**, không dùng PowerShell.
4. Đảm bảo dòng lệnh đang ở thư mục dự án, ví dụ `D:\DatabaseProject\ev-parking>`.
5. Gõ từng lệnh, mỗi lệnh Enter một lần:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

Sau lệnh activate, trước đường dẫn có `(.venv)`.

Chọn interpreter: `Ctrl+Shift+P` → **Python: Select Interpreter** → chọn `.venv\Scripts\python.exe`. Nếu chưa thấy, chọn Enter interpreter path và trỏ đúng file này.

Lần sau mở Terminal mới chỉ cần chạy lại `.venv\Scripts\activate`, không phải cài lại thư viện.

## 6. Tạo cấu hình và chạy setup

Trong Terminal:

```bat
copy config.example.ini config.ini
```

Mở `config.ini`, thay `CHANGE_TO_YOUR_POSTGRES_PASSWORD` bằng mật khẩu bạn đã đặt khi cài PostgreSQL:

```ini
[database]
host = localhost
port = 5432
dbname = ev_parking
user = postgres
password = MAT_KHAU_BAN_DA_DAT
```

Không đặt thêm dấu nháy quanh mật khẩu. Nếu PostgreSQL dùng cổng khác 5432, sửa `port`. Không gửi file mật khẩu thật cho người khác.

Chạy:

```bat
python setup_db.py
```

Kết quả mong đợi:

```text
OK: 01_schema.sql
OK: 02_logic.sql
OK: 03_workflows.sql
OK: 04_seed.sql
Database da san sang. Chay: python app.py
```

Setup chỉ chạy **một lần** trên database mới. Nếu đã có schema `ev`, chương trình dừng và giữ dữ liệu. Muốn thử lại từ đầu, tạo database mới tên `ev_parking_test`, sửa `dbname` rồi setup trên database mới.

## 7. Kiểm tra nhanh bằng demo tự động

```bat
python demo.py
```

Demo dùng thời gian cố định 12/11/2026:

| Sự kiện | Dữ liệu |
|---|---|
| Xe vào và bắt đầu sạc | 08:00, công tơ 100 kWh, SOC 20% |
| Sạc xong | 09:00, công tơ 120 kWh, SOC 100% |
| Rút cáp và xe ra | 09:30 |
| Điện tiêu thụ | 20 kWh × 3.500 = 70.000 đồng |
| Phạt idle | (30 − 15) phút × 1.000 = 15.000 đồng |
| Phí đỗ / VAT minh họa | 0 / 0 |
| Tổng hóa đơn | **85.000 đồng** |
| Ví sau thanh toán | 1.000.000 − 85.000 = **915.000 đồng** |

Demo mặc định **rollback**, nên bạn có thể chạy lại nhiều lần. Muốn giữ bản demo để xem trong menu:

```bat
python demo.py --save
```

Chỉ chạy `--save` một lần trên database mới; mã `PKS-DEMO`, `CHG-DEMO`, `INV-DEMO` sẽ được lưu. Nếu chạy lại sẽ báo trùng khóa. Không dùng `--save` trước khi chạy test trên bộ dữ liệu mẫu sạch.

## 8. Chạy menu và nhập liệu thủ công

```bat
python app.py
```

Gõ số rồi Enter. Đừng bấm nút Run Code của Code Runner.

Các mã mẫu:

| Đối tượng | Mã |
|---|---|
| Tài xế An / ví 1.000.000 | `USR-001` |
| Tài xế Duy / ví 20.000 | `USR-002` |
| Xe điện VinFast, cổng CCS2 | `VEH-001` |
| Xe xăng Toyota | `VEH-002` |
| Chỗ sạc CCS2 phù hợp xe VinFast | `SLT-001` |
| Chỗ sạc TYPE_2, không phù hợp xe mẫu | `SLT-002` |
| Chỗ đỗ thường | `SLT-003` |

Một lượt demo thủ công giống demo tự động:

1. Chọn **4**, nhập `USR-001`, `SLT-001`, `VEH-001`; bỏ trống booking; giờ vào `2026-11-12 08:00`.
2. Ghi lại mã `PKS-...` chương trình in ra.
3. Chọn **5**, nhập mã PKS đó; công tơ đầu `100`, SOC `20`, giờ cắm `2026-11-12 08:00`.
4. Ghi lại mã `CHG-...`.
5. Chọn **6**, nhập mã CHG; công tơ cuối `120`, SOC `100`, giờ sạc xong `2026-11-12 09:00`, giờ rút `2026-11-12 09:30`, ngày lễ `n`.
6. Chọn **7**, nhập mã PKS; giờ ra `2026-11-12 09:30`, VAT `0`, ngày lễ `n`.
7. Ghi lại mã `INV-...`.
8. Chọn **8** xem hóa đơn → **9** nhập mã INV để trả ví → **13** xem số dư.

Chỉ làm lượt này trên dữ liệu chưa có lượt đỗ trùng giờ ở cùng slot/xe. Nếu đã lưu `demo.py --save`, dùng ngày và giờ khác trong cùng khung 06:00–17:00 hoặc tạo database demo mới.

**Đặt chỗ:** chọn 3, nhập giờ trong tương lai so với đồng hồ máy; chọn 4 để check-in đúng booking, từ giờ bắt đầu tới tối đa 15 phút sau giờ bắt đầu. Tài khoản, slot và xe phải khớp booking.

**Xe xăng:** vẫn được đỗ tại slot sạc để minh họa chống chiếm chỗ, nhưng không thể bắt đầu sạc. Đỗ hai giờ ở `SLT-001` sẽ bị tính 60.000 đồng theo mức 30.000/giờ. Đỗ ở `SLT-003` chỉ 10.000/giờ.

## 9. Xem database trong pgAdmin

Refresh database `ev_parking` → Schemas → **ev** → Tables. Nhấp phải một bảng → View/Edit Data → All Rows để xem.

Mở Query Tool của database `ev_parking`, chạy:

```sql
SELECT * FROM ev.users;
SELECT * FROM ev.parking_sessions;
SELECT * FROM ev.v_charging_session_metrics;
SELECT * FROM ev.v_invoice_totals;
SELECT * FROM ev.ev_drivers;
```

Các file SQL dùng schema `ev`, không phải `public`. Không chạy lại `01_schema.sql` sau khi setup.

Trong `sql/05_queries.sql`, chọn từng truy vấn rồi Execute để xem JOIN, thống kê, CTE và xếp hạng. Dataset mới chưa có hóa đơn nên một số truy vấn trả rỗng; có thể dùng `demo.py --save` sau khi đã chạy test.

## 10. Chạy kiểm thử

Trên database vừa setup và chưa lưu demo:

```bat
python -m unittest discover -s tests -v
```

Có 20 test; mỗi test rollback. Đây là các integration test cần PostgreSQL đang hoạt động.

Bộ 30 test SQL và benchmark chạy bằng SQL Shell / psql:

```sql
\c ev_parking
\set ON_ERROR_STOP on
\i 'D:/DatabaseProject/ev-parking/sql/07_tests.sql'
```

Thay đường dẫn đúng nơi bạn giải nén, dùng dấu `/` như ví dụ. Dự kiến xuất hiện 30 thông báo `PASS`. Mỗi ca test mở transaction và rollback, nên không giữ dữ liệu thử.

Bộ benchmark dùng **database thử nghiệm riêng** có seed, rồi chạy:

```sql
\i 'D:/DatabaseProject/ev-parking/sql/08_performance.sql'
```

Lưu hai kết quả EXPLAIN, so sánh Scan type, Execution Time, Buffers. Kết quả phụ thuộc máy; không tự điền số liệu chưa chạy vào báo cáo. Bảng vài dòng có thể được PostgreSQL quét Seq Scan dù đã có index, đó không phải lỗi.

## 11. Thử phân quyền cho phần báo cáo

Dùng SQL Shell kết nối database bằng tài khoản `postgres`:

```sql
\i 'D:/DatabaseProject/ev-parking/sql/06_security.sql'
BEGIN;
SET LOCAL ROLE ev_driver_reader;
SELECT * FROM ev.v_slot_availability;
SELECT * FROM ev.users;
ROLLBACK;
```

SELECT thứ nhất được phép; SELECT `users` bị từ chối. Sau lỗi phải `ROLLBACK` trước khi làm tiếp.

Đây là **phân quyền nhóm PostgreSQL**, chưa phải màn hình đăng nhập theo từng tài xế. `users.user_role` là dữ liệu nghiệp vụ; không tự biến thành SQL role. Menu hiện chạy bằng tài khoản quản trị cục bộ để học và demo. Không trình bày rằng menu đã có authentication hoặc cô lập dữ liệu từng tài xế.

## 12. Những giới hạn cần trình bày đúng

- Bản này chọn thiết kế **16 bảng theo file NormalizationProofs3NFBCNF**, không giữ nguyên 15 bảng trong hình cũ. Xem `docs/DOI_CHIEU_THIET_KE.md`.
- Một phiên có tối đa một lượt sạc. Chưa hỗ trợ rút ra rồi cắm lại nhiều lần trong cùng phiên đỗ.
- Tính điện chính xác trong **một khung giá và một ngày địa phương**. Phiên sạc / checkout chỗ sạc đi qua nhiều khung giá sẽ bị từ chối; cần chỉ số công tơ theo mốc đổi giá để mở rộng.
- Nhập cờ ngày lễ khi tính phí. Chưa có lịch ngày lễ tự động; phải dùng cùng cờ khi kết thúc sạc và checkout.
- Sạc đầy: miễn phí 15 phút đầu sau sạc; sau đó chỉ thu phạt idle khi cáp còn cắm, tránh thu hai lần phí chiếm chỗ trong cùng thời gian. Phần đỗ trước khi sạc và sau khi rút cáp bị tính phí đỗ. Nếu dừng sạc trước 100%, khoảng chờ từ sạc xong tới rút cáp bị tính phí chiếm chỗ, không áp dụng ưu đãi sạc đầy.
- NO_SHOW cần được gọi định kỳ: menu 11 hoặc `SELECT ev.expire_no_shows();`. Việc thời gian trôi qua không tự kích hoạt trigger. Chưa cài lịch chạy nền.
- Trạng thái cảm biến là trạng thái hiện tại theo sự kiện nhập cuối; nhập lịch sử bằng tay chỉ phục vụ demo.
- Mức VAT mặc định 0; số nhập vào là tham số minh họa, không phải kết luận về thuế áp dụng ngoài thực tế.
- Chưa có gateway thanh toán ngoài, hoàn tiền, hardware IoT, web UI hoặc phân quyền cá nhân trong app.
- Đặt chỗ giữ slot theo thời gian, không thể bảo đảm xe thực tế rời đúng giờ. Nếu xe trước chưa đi, check-in tiếp sẽ bị chặn do slot còn chiếm.

## 13. Lỗi thường gặp

| Thông báo / hiện tượng | Cách xử lý |
|---|---|
| `py` không nhận diện | Cài Python 3.12, bật Add Python to PATH, đóng mở VS Code |
| `No module named psycopg` | Activate `.venv`, chạy `python -m pip install -r requirements.txt` |
| `password authentication failed` | Sửa đúng mật khẩu PostgreSQL trong `config.ini` |
| `connection refused` | Mở Services trong Windows, Start dịch vụ PostgreSQL; kiểm tra cổng |
| `database ev_parking does not exist` | Làm bước 3 hoặc sửa dbname đúng tên bạn đã tạo |
| `Schema ev da ton tai` | Đã setup; chạy app. Muốn làm mới thì tạo database mới |
| `relation ... does not exist` | Chưa setup hoặc kết nối nhầm database; bảng ở schema `ev` |
| Không thấy bảng trong pgAdmin | Refresh → Schemas → ev → Tables |
| `No single tariff window covers interval` | Dùng một khoảng nằm trong 06:00–17:00 cho ví dụ; không đi qua mốc giá |
| `Slot occupied...` | Chưa checkout phiên trước hoặc slot lỗi / trạm offline |
| `Booking must start in the future` | Chọn ngày/giờ tương lai so với máy |
| `Expected ... got SUCCESS` khi test SQL | Kiểm tra có chạy đúng file schema/logic mới và đúng database không |
| Mật khẩu có `%` | Đã hỗ trợ; configparser tắt interpolation. Không thêm dấu nháy |

Nếu gặp lỗi, gửi lại **câu lệnh vừa chạy và dòng lỗi**, che mật khẩu; mình có thể hướng dẫn tiếp ngay tại bước đó.
