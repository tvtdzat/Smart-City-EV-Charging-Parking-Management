# Hướng dẫn review bản PostgreSQL Phase 3

Bộ này dựng được database mẫu nhỏ để kiểm tra schema, nghiệp vụ, dữ liệu và 12 truy vấn. Mốc đối chiếu thiết kế là [báo cáo Phase 1–2](Report_Phase1_and_Phase2_Foundation.docx). Có thể mở riêng [EER](eer_diagram.svg) và [lược đồ quan hệ](relational_schema.svg) để phóng to.

## File và thứ tự chạy

| File | Mục đích |
| --- | --- |
| [schema_full.sql](schema_full.sql) | Tạo 16 bảng, 18 khóa ngoại, 2 ràng buộc exclusion bằng GiST, view và trigger |
| [insert_mock_data.sql](insert_mock_data.sql) | Nạp bộ mẫu nhỏ và hiển thị kết quả đối soát |
| [phase3_complex_queries.sql](phase3_complex_queries.sql) | Q01 đến Q12. Để cùng thư mục với file Python để bộ test chạy đúng các câu này |
| [verify_postgres_phase3.py](verify_postgres_phase3.py) | Kiểm tra nghiệp vụ, Q01–Q12 và ca giao dịch đồng thời |

## Chạy thử trên PostgreSQL 17

Mở PowerShell trong thư mục chứa bốn file trên. Cần Python với `psycopg`, cùng các lệnh `createdb` và `psql` của PostgreSQL trên PATH. Dùng tài khoản PostgreSQL local có quyền tạo database, cài extension và tạo role nếu các role trong schema chưa có. Nếu thiếu thư viện Python, chạy `python -m pip install psycopg`. Nếu Python báo thiếu `libpq.dll` trên Windows, đặt `PG_BIN` thành đường dẫn thư mục `bin` trong bộ cài PostgreSQL.

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGPASSWORD = Read-Host 'Mật khẩu PostgreSQL local' -MaskInput
$db = 'smart_city_ev_phase3_review_' + (Get-Date -Format yyyyMMddHHmmss)

try {
    createdb $db
    if ($LASTEXITCODE -ne 0) { throw 'Tạo database test thất bại' }

    psql -X -v ON_ERROR_STOP=1 -1 -d $db -f schema_full.sql
    if ($LASTEXITCODE -ne 0) { throw 'Dựng schema thất bại' }

    psql -X -v ON_ERROR_STOP=1 -d $db -f insert_mock_data.sql
    if ($LASTEXITCODE -ne 0) { throw 'Nạp dữ liệu mẫu thất bại' }

    $env:PG_TEST_DSN = "dbname=$db"
    python -B verify_postgres_phase3.py
    if ($LASTEXITCODE -ne 0) { throw 'Kiểm thử thất bại' }
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

`-MaskInput` dùng PowerShell 7. Nếu kết nối dùng xác thực sẵn qua file mật khẩu PostgreSQL, có thể bỏ dòng nhập mật khẩu. Với cổng hoặc tài khoản khác, đổi `PGPORT` hoặc `PGUSER` cho đúng máy.

## Kết quả để đối chiếu

Bản dựng kiểm chứng trên PostgreSQL 17.12 có 16 bảng, 18 khóa ngoại và 2 ràng buộc exclusion. Ba hóa đơn mẫu chốt **189.456,66 VND**, **228.228,00 VND** và **33.000,00 VND**. Bộ test chạy Q01–Q12, kiểm booking đồng thời, chốt hóa đơn cùng lúc với sửa phí, CTR01, loại xe và ô, biên ân hạn và điều kiện có hồ sơ ví. Phần kiểm đủ số dư và trừ tiền thuộc giao dịch thanh toán Phase 4.

Khi review, gửi lại tên file, số dòng, ca đã chạy, kết quả kỳ vọng và log thực tế. Ví dụ, ở ca đặt chỗ đồng thời, giao dịch thứ hai chờ giao dịch đầu rồi bị từ chối với SQLSTATE `23P01`. Đây là kết quả kỳ vọng.
