# Báo cáo bàn giao Phase 3 Smart City EV

Bản SQL và dữ liệu mẫu đã được chạy từ database trống trên **PostgreSQL 17.12**. Bản hiện hành dùng **`smart_city_ev_phase3_small_review`** cho bộ mẫu nhỏ và **`smart_city_ev_phase3_review`** cho bộ mẫu lớn. Xem [README](README.md#22-postgresql-17-setup-and-acceptance) để dựng lại trên máy khác.

## Công việc theo thứ tự

1. **Rà tài liệu Phase 1–2.** Đối chiếu sơ đồ EER, ánh xạ Elmasri, Data Dictionary và các chứng minh FD/BCNF với thiết kế 16 bảng và 18 FK. Rà lại bản Word sau khi nhóm sửa để xác nhận tài liệu đủ làm nền cho SQL.
2. **Kiểm tra bản SQL và dữ liệu đang chạy.** Phát hiện 3.865 phân đoạn gắn sai biểu giá trong bản mẫu ban đầu. Sau khi sửa biểu giá, truy vấn riêng về ân hạn vẫn tìm thấy 63 hóa đơn mẫu tính idle sai. Kiểm tra cũng cho thấy ca được ghi là đặt chỗ đồng thời khi đó chạy tuần tự trên một kết nối.
3. **Hoàn thiện SQL, bộ sinh dữ liệu và trình nạp.** Sửa tính tiền, kiểm tra khi phát hành hóa đơn và chặn booking chồng lấn bằng GiST. Tách dữ liệu mẫu nhỏ để tính tay và dữ liệu lớn để kiểm lại từ database trống.
4. **Chạy nghiệm thu PostgreSQL.** Kiểm tra các ca nghiệp vụ có kết quả kỳ vọng, hai kết nối thật, đối soát hóa đơn, 12 truy vấn và API đặt chỗ. Phần 8 ca API chạy trên database mẫu nhỏ ở vòng trước.
5. **Áp dụng quyết định cuối về dừng sạc dưới 100%.** Đồng bộ SQL, bộ mẫu, bộ kiểm thử và Word theo BR36, BR37 và BR41. Bản Word đã được xuất xem trước để kiểm tra bố cục, tổng cộng 41 trang.
6. **Xử lý phản hồi nhóm.** Dựng lại bộ mẫu nhỏ có biểu giá đủ các dải giờ tại hai trạm demo, cuối tuần và ngày lễ mẫu. Thực thi CTR01 bằng FK ghép, khóa hai cột phân loại, lưu dấu lần sử dụng biểu giá cho phí đỗ hoặc idle, và kiểm hồ sơ ví khi chọn WALLET. Cập nhật bốn truy vấn, sơ đồ nhúng và từ điển dữ liệu.

## Quy tắc phí sau khi dừng sạc đã chốt

Nếu phiên kết thúc khi pin dưới 100% và xe vẫn cắm súng, miễn phí đỗ và idle trong 10 phút đầu. Sau đó chỉ thu idle theo đơn giá biểu giá tại lúc kết thúc sạc, đến lúc rút súng. Nếu xe còn đỗ sau khi rút súng, tính phí đỗ cao cấp từ mốc rút súng. Ca sạc đầy dùng thời gian ân hạn của biểu giá đã duyệt. Quy tắc 10 phút tham khảo [chính sách công bố của V-Green](https://vgreen.net/vi/cau-hoi-thuong-gap). Đơn giá vẫn theo biểu giá của đồ án.

## Đã sửa gì

| Hạng mục | Thay đổi | File |
| --- | --- | --- |
| Đặt chỗ | Dùng GiST cho các khoảng nửa mở của booking đang hiệu lực. Bỏ trigger đếm trùng cũ. API nhận lỗi của đúng constraint và tiếp tục trả HTTP 400 với mã quy tắc BR20/BR22. | [DDL](schema_full.sql), [API](lab2_api_server.py) |
| Biểu giá | Giữ hiệu lực theo giờ Việt Nam, tách ngày ở 24:00, kiểm GiST cho các phiên bản cùng trạm và loại ngày. Dữ liệu kiểm thử ngày lễ chỉ có 2026-01-01. Phiên bản mới mặc định có hiệu lực từ ngày địa phương kế tiếp. | [DDL](schema_full.sql), [bản DDL dùng cho lab](schema_phase1_ev.sql) |
| Tính phí | Kiểm tra biểu giá và kWh ở từng phân đoạn sạc. Xác thực phí đỗ EV trước khi sạc và sau khi rút súng, miễn phí theo quy tắc ân hạn, kiểm phí idle sau ân hạn. Phí theo thời gian dùng thời lượng thực và làm tròn từng phân đoạn đến 0,01 VND. | [DDL](schema_full.sql), [ba hóa đơn kiểm bằng tay](insert_mock_data.sql) |
| Phát hành hóa đơn | Kiểm và chốt `settled_total` sau khi đã tuần tự hóa thao tác chốt với thao tác sửa nguồn. View hiển thị số tiền dự kiến cho phiên chưa xuất hóa đơn. Sau khi phát hành, phiên đỗ và nguồn phí dùng để đối chiếu được bảo vệ, kể cả khi đổi liên kết phân đoạn. | [DDL](schema_full.sql) |
| Dữ liệu lớn | Bộ sinh chọn tariff theo trạm, ngày và giờ, tách phân đoạn tại biên và phân bổ kWh bảo toàn tổng. Tính phí từ thời điểm sự kiện thay cho chọn ngẫu nhiên. Loader yêu cầu database trống, giữ trigger bật, và nạp dữ liệu trong một giao dịch. | [Bộ sinh](generate_30k_dataset.py), [trình nạp](migrate_to_postgres.py), [mô phỏng SQLite](run_smart_city_ev_simulation.py), [ràng buộc SQLite](upgrade_db_invariants.py) |
| Kiểm thử và tài liệu | Dùng bộ kiểm thử PostgreSQL chạy hai phiên độc lập. Tách kết quả SQLite cũ khỏi kết quả PostgreSQL. Đồng bộ quy tắc ở BR39, BR43 và ví dụ kiểm thử trong tài liệu nền. | [Kiểm thử PostgreSQL](verify_postgres_phase3.py), [kiểm thử SQLite](verify_all_rubric_criteria.py), [tài liệu Word](Report_Phase1_and_Phase2_Foundation.docx) |

## Kết quả đã chạy

| Kiểm tra | Kết quả |
| --- | --- |
| Database nhỏ dựng từ DDL và DML | 48 dòng trên 16 bảng. Ba hóa đơn khớp với phép tính tay ở mức **189.456,66**, **228.228,00** và **33.000,00 VND**. |
| Database demo nạp mới | **30.533 dòng**, **16 bảng**, **18 FK**, **2 exclusion constraints**. Loader từ chối khi chạy lại trên database có dữ liệu. |
| Kiểm toán bộ lớn | **3.512 phân đoạn** đúng biểu giá khi kết nối đặt UTC. **4.000 hóa đơn** đối soát đúng. **0 vi phạm subtype**, **0 hóa đơn thu idle trong ân hạn**, **0 phiên đỗ lệch ô hoặc xe so với booking đã liên kết**. |
| Booking đồng thời | Giao dịch B chờ A. Khi A commit, B nhận **SQLSTATE `23P01`** từ `excl_reservations_no_overlap`. Hai khoảng nối tiếp hợp lệ. Kích hoạt booking đã hủy bị từ chối nếu gây trùng. |
| Hóa đơn đồng thời | Hóa đơn chờ giao dịch sửa phí, sau đó từ chối tổng cũ và chấp nhận tổng mới. Ca chuyển phân đoạn khỏi hóa đơn đã phát hành bị chặn. |
| Biên của nghiệp vụ | Với ân hạn 15 phút và giá 1.000 VND/phút, phí tại **14:59** và **15:00** bằng **0**, tại **15:30** bằng **500 VND**. Ca thu phí đỗ trong ân hạn bị từ chối. Đã kiểm biên qua nửa đêm, ngày lễ mẫu và subtype thiếu ở `COMMIT`. |
| Dừng sạc dưới 100% | Với giá 1.000 VND/phút, rút súng ở **09:59** và **10:00** sau khi dừng sạc có idle bằng **0**, tại **10:30** có idle bằng **500 VND**. Hóa đơn thiếu idle sau ân hạn bị từ chối. |
| Truy vấn và API | Q01–Q12 chạy trên PostgreSQL. Q01 khớp phép kiểm độc lập chỉ lấy hóa đơn `PAID`. **8/8** ca API trên database nhỏ đạt, gồm đặt hợp lệ, chống xe xăng và chặn lịch chồng. |
| Rà lại Q03, Q06, Q07, Q11 | Q03 trả đúng **512** phiên có nhiều phân đoạn. Q06 hiển thị độ trễ rút súng và ân hạn đã áp dụng. Q07 trả tỷ trọng điện toàn hệ thống. Q11 trả kWh trung bình cho xe điện. Cả bốn câu được chạy từ danh mục SQL của API PostgreSQL. |
| Ràng buộc rà bổ sung | CTR01 chặn ghi sai và sửa qua hai bảng. ADR-003 chặn đổi loại xe và loại ô. Phiên chỉ đỗ đánh dấu biểu giá và chặn sửa/xóa giá đã dùng. WALLET yêu cầu hồ sơ ví hợp lệ. Bộ mẫu lớn có **0 hóa đơn WALLET gắn với chủ xe thiếu ví**. |

## Quyết định còn mở

- Trường hợp đổi giá trước khi một biểu giá đã sử dụng hết hạn vẫn cần quyết định nghiệp vụ. VAT 10% và lịch ngày lễ trong cơ sở dữ liệu là giả định của bộ mô phỏng.
- Các kiểm thử PostgreSQL dùng tài khoản thiết lập database. Phân quyền theo tài khoản vận hành, tích hợp thanh toán và kiểm thử giao diện có phạm vi nghiệm thu riêng.
- CTR05 còn phần kiểm đủ số dư và trừ ví nguyên tử trong cùng giao dịch thanh toán Phase 4. Dấu `occupancy_used` khóa phiên bản biểu giá đã dùng cho phí chiếm dụng. Truy vết từng dòng phí đỗ hoặc idle vẫn dựa trên trạm và mốc thời gian của phiên.

Database `smart_city_ev` và SQLite mẫu cũ vẫn có thể dùng để tham chiếu. Khi bảo vệ phần database, nhóm có thể dùng ba hóa đơn nhỏ để giải thích cách tính, rồi chạy ca hai giao dịch và Q01–Q12 theo README.
