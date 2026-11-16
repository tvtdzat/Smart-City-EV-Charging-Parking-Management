# Kết quả kiểm tra bộ code

Kiểm tra bản đóng gói trên PostgreSQL **16.2**, Python **3.12** và psycopg **3.3.8** trong môi trường Linux. Ngày ghi nhận theo giờ Việt Nam: **12/11/2026**.

## Đã thực thi

| Hạng mục | Kết quả |
|---|---|
| DDL + trigger + workflow + seed trên database mới | Thành công, commit được |
| Số base tables trong schema ev | 16 |
| Bộ `sql/07_tests.sql` | **30/30 PASS** |
| Các truy vấn `sql/05_queries.sql` | Thực thi không lỗi; dữ liệu báo cáo có thể rỗng trước khi lưu demo |
| Tạo và cấp quyền nhóm `sql/06_security.sql` | Thành công |
| Reader đọc danh sách slot | Được phép |
| Reader đọc users / sửa ví | Bị từ chối đúng như mong đợi |
| Operator sửa trạng thái trạm | Được phép, rollback sau thử |
| Operator xóa trạm | Bị từ chối đúng như mong đợi |
| Admin gọi hàm expiry | Được phép |
| Benchmark 20.000 booking rồi rollback | Thành công |
| Biên dịch cú pháp các file Python | Thành công |

## Giá trị kiểm tra nghiệp vụ

- EV: 100 → 120 kWh, sạc 08:00–09:00, rút 09:30: điện **70.000**, idle **15.000**, đỗ **0**, VAT **0**, tổng **85.000 VND**.
- Ví 1.000.000 còn **915.000 VND**; trả lại cùng invoice bị từ chối.
- Rút sau sạc đầy 10 phút: idle **0**, đỗ **0**, tổng **70.000 VND**.
- Xe xăng đỗ thường một giờ: **10.000 VND**.
- Xe không sạc chiếm slot sạc hai giờ: **60.000 VND**.
- Booking trùng khoảng bị chặn; hai booking liền nhau ở mốc kết thúc được phép.
- Sai subtype, mất subtype, sai capacity, sai cổng sạc, sai slot, sai SOC, công tơ giảm, đóng phiên thiếu hóa đơn và hóa đơn sai user đều bị chặn.
- Sửa một booking đã check-in để khác xe của phiên đỗ bị chặn.

## Benchmark ghi nhận một lần

Dữ liệu thử: 20.000 reservation không chồng nhau, cùng user/slot, mỗi ngày một booking. Query chọn khoảng một ngày trong dữ liệu.

| Phương án | Execution Time ghi nhận |
|---|---:|
| Planner tự chọn Index Scan trên reservations_user_idx | 0,016 ms |
| Tắt index/bitmap/index-only scan để so sánh Seq Scan | 1,805 ms |

Đây là số đo minh họa trên một môi trường và một lượt chạy; không đại diện tốc độ máy Windows của bạn hoặc tải thực tế. Chạy `08_performance.sql` trên database thử nghiệm để có số liệu sử dụng trong bài báo cáo.

## Giới hạn của kiểm tra

Máy thử không cho phép mở socket máy chủ, nên SQL được thực thi bằng **PostgreSQL standalone backend**, vẫn dùng engine PostgreSQL và extension btree_gist thực, không dùng SQLite hay mock SQL. Chưa chạy kết nối client/server từ Python tới PostgreSQL qua TCP trong môi trường này.

Vì vậy không khẳng định đã chạy end-to-end ứng dụng Python trên Windows. File Python đã qua kiểm tra cú pháp; bộ 20 integration test Python được cung cấp để chạy trên máy bạn sau khi cài PostgreSQL. Chưa kiểm thử đồng thời nhiều client, hardware IoT, gateway bên ngoài hoặc đăng nhập người dùng.

Sau khi cài đặt, chạy theo thứ tự:

```bat
python setup_db.py
python demo.py
python -m unittest discover -s tests -v
python app.py
```

Nếu các bước trên thành công, bạn đã xác nhận cả kết nối và menu trên chính máy mình.
