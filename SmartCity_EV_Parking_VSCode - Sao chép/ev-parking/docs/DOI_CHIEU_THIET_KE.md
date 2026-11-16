# Đối chiếu thiết kế và triển khai

## Nguồn và lựa chọn

Bộ code lấy tên bảng, kiểu dữ liệu, miền giá trị từ **Report_Phase1.docx**; dùng README.md để đối chiếu phạm vi và 48 quy tắc; dùng **NormalizationProofs3NFBCNF.docx** làm quyết định sửa chuẩn hóa. Project Report template yêu cầu DDL, view, index, trigger, truy vấn nâng cao, performance và RBAC; các file SQL được chia tương ứng.

Hai ảnh EER / logical hiện thiếu một số bảng và thuộc tính so với data dictionary. Không dùng riêng hình để suy ra toàn bộ schema. Chưa chỉnh sửa các file báo cáo gốc.

## Vì sao 16 bảng?

| Hạng mục | Thiết kế Phase 1 | Bản code |
|---|---|---|
| Số bảng | 15 | 15 bảng đã sửa + `charger_tiers` = 16 |
| `ev_charging_slots.max_power_kw` | Lưu cùng charger_tier | Chuyển vào `charger_tiers` |
| `parking_sessions.total_parking_duration_min` | Lưu trong bảng | Tính bằng `v_parking_session_metrics` |
| `charging_sessions.total_energy_kwh` | Lưu trong bảng | Công tơ cuối trừ đầu, qua view |
| `charging_sessions.idle_duration_min` | Lưu trong bảng | Tính từ thời điểm hoàn tất và rút cáp, qua view |
| `billing_invoices.total_payable` | Lưu trong bảng | Cộng 4 thành phần trong `v_invoice_totals` |
| `tariff_plans.grace_period_minutes` | Lặp giá trị 15 | Hằng 15 trong `v_tariff_policy` |

Chọn công suất **danh định theo tier**: tier → max_power_kw. Đây là giả định được nêu rõ trong bản chứng minh chuẩn hóa. Công suất thiết bị thực tế độc lập theo từng charger sẽ cần một thuộc tính riêng, không tự thêm vào đây.

Đây là triển khai của **bản đề xuất sửa**, không phải khẳng định bản 15 bảng cũ đã hoàn toàn BCNF. Các stored fee là khoản tiền đã chốt, không được xem là có thể tái dựng đầy đủ từ bảng giá hiện tại. Không thay fee lịch sử khi sửa giá.

## Bảng và vai trò

| # | Bảng | Khóa / điểm chính |
|---|---|---|
| 1 | users | user_id; email và phone_number UNIQUE |
| 2 | ev_drivers | user_id PK/FK; GPLX UNIQUE; RFID nullable UNIQUE; ví không âm |
| 3 | station_operators | user_id PK/FK; employee_id UNIQUE |
| 4 | vehicles | vehicle_id; biển số UNIQUE; chủ xe FK users |
| 5 | electric_vehicles | vehicle_id PK/FK; pin, công suất, cổng |
| 6 | conventional_vehicles | vehicle_id PK/FK; nhiên liệu, dung tích |
| 7 | charging_stations | station_id; tọa độ, trạng thái, số slot |
| 8 | tariff_plans | tariff_id; trạm, loại ngày, khung giờ, giá |
| 9 | parking_slots | slot_id; UNIQUE(station_id,slot_number) |
| 10 | charger_tiers | charger_tier → max_power_kw |
| 11 | ev_charging_slots | slot_id PK/FK; serial UNIQUE; FK tier |
| 12 | regular_parking_slots | slot_id PK/FK; mái che, kích cỡ, tiếp cận |
| 13 | reservations | booking_id; FK user/slot/xe; chống trùng khoảng |
| 14 | parking_sessions | parking_session_id; booking_id nullable UNIQUE |
| 15 | charging_sessions | charging_session_id; parking_session_id UNIQUE |
| 16 | billing_invoices | invoice_id; parking_session_id UNIQUE; thành phần phí |

## Cơ chế bảo toàn dữ liệu

- `[start,end)` cho đặt chỗ: 10:00–12:00 và 12:00–13:00 liền nhau được phép. Chỉ PENDING/CONFIRMED/CHECKED_IN giữ lịch; CANCELLED/NO_SHOW/COMPLETED nhả lịch.
- Phiên đỗ dùng exclusion theo slot và theo xe. Hai phiên mở trên cùng slot hoặc cùng xe bị chặn. Phiên kết thúc đúng lúc phiên kế tiếp bắt đầu là hợp lệ.
- Parent và subtype phải cùng transaction. Deferred trigger kiểm tra vào cuối transaction, cho phép thêm parent trước rồi thêm subtype. Vehicle/slot phải có đúng một subtype; admin user không có subtype.
- Khóa ID bất biến đối với parent/subtype chính. Muốn sửa dữ liệu thường, sửa tên, địa chỉ, trạng thái…
- total_slots bằng số hàng parking_slots tại commit; muốn thêm slot phải sửa capacity trong cùng transaction.
- FK UNIQUE chỉ bảo đảm tối đa một invoice. Deferred trigger bổ sung yêu cầu **mọi phiên đã đóng có invoice**, khớp user và các khoản phí.
- Mở phiên có booking phải khớp user/xe/slot và check-in trong 15 phút. Không ép người đặt chỗ là chủ xe vì tài liệu chuẩn hóa không tuyên bố FD vehicle_id → reservation.user_id.
- Khi sạc phải là xe điện, đúng slot của phiên đỗ, đúng connector. Session phải mở; công tơ, SOC và thứ tự thời gian được kiểm tra.
- Trả ví khóa invoice, rồi cập nhật ví có điều kiện đủ tiền trong cùng transaction; trả lần hai bị chặn.
- Xóa xe/user có lịch sử liên quan bị FK RESTRICT. Xóa trạm cascade slot chỉ thành công nếu không có lịch sử FK RESTRICT chặn; lịch sử tài chính được ưu tiên giữ.
- Hàm nghiệp vụ dùng invoker rights; schema search_path cố định. App dùng SQL tham số hóa để tách dữ liệu người dùng khỏi cú pháp SQL.

Tài khoản sở hữu database vẫn có thể sửa/xóa trigger hoặc dữ liệu; bộ code không tuyên bố chống được quản trị viên cố ý can thiệp. Chưa kiểm thử tải đồng thời nhiều client.

## Phần nào tự động, phần nào mô phỏng?

| Quy tắc | Triển khai |
|---|---|
| BR01–BR17 | CHECK/UNIQUE/FK + trigger subtype/capacity |
| BR18–BR23 | CHECK/EXCLUDE + book_slot, arrive, hủy trong menu |
| BR24 | expire_no_shows; caller phải gọi định kỳ, chưa có scheduler nền |
| BR25–BR28 | arrive/checkout mô phỏng sự kiện sensor; không tạo phiên chỉ từ một giá trị OCCUPIED thiếu user/xe |
| BR29–BR30 | View duration + classification được đối chiếu với charging child |
| BR31–BR35 | start/finish_charging + CHECK/link trigger; chưa có luồng telemetry liên tục |
| BR36–BR37 | 15 phút cố định; max(idle-15,0), áp dụng sau SOC 100 |
| BR38–BR40 | Bảng giá theo ngày/khung; chặn cửa sổ giá chồng; một khung giá mỗi phiên demo |
| BR41–BR42 | Miễn phí lúc sạc; chính sách idle không tính kép; đỗ thường / chiếm chỗ sạc khác mức |
| BR43–BR44 | Checkout và deferred trigger, total tính bằng view |
| BR45 | Miền giá trị có đủ gateway; chỉ WALLET/RFID_PREPAID được mô phỏng thanh toán |
| BR46 | Transaction debit ví đủ tiền và chống trả lại lần hai |
| BR47 | Miền trạng thái đủ; menu hỗ trợ UNPAID → PAID; chưa có refund workflow |
| BR48 | FK RESTRICT giữ lịch sử |

### Quyết định bổ sung cần ghi trong báo cáo

1. Khung giá cùng station/day_type không được chồng nhau để không chọn giá mơ hồ. Chưa có version giá theo ngày hiệu lực; đây là hạn chế cần mở rộng.
2. Ngày lễ do người dùng đánh dấu; cần nhất quán lúc kết thúc sạc và checkout.
3. Sau sạc đầy, 15 phút grace miễn phí; quá grace chỉ thu idle khi còn cắm. Phần trước khi sạc và sau rút cáp tính phí đỗ. Dừng sạc chưa đầy thì khoảng từ sạc xong tới rút cáp tính phí chiếm chỗ.
4. VAT là tham số demo, không cố định theo một quy định thuế. Default 0.
5. user_role là thuộc tính nghiệp vụ, độc lập với nhóm quyền SQL. Chưa có xác thực / RLS theo từng người dùng.
6. Phải dùng workflow functions để giữ trạng thái cảm biến và booking đồng bộ; truy cập SQL quản trị trực tiếp có thể bỏ qua phần điều phối này.

## Khi cập nhật bài báo cáo

- Sửa số bảng thành 16 trong logical schema và inventory.
- Thêm charger_tiers và FK từ ev_charging_slots.
- Bỏ các thuộc tính tính toán khỏi base tables; mô tả view để đọc chúng.
- Thay mô tả grace period thành policy 15 phút.
- Ghi rõ AK RFID và booking_id chỉ UNIQUE với hàng khác NULL; slot_number chỉ duy nhất trong từng station.
- Chụp kết quả DDL, view, fail insertion, phân quyền và EXPLAIN sau khi chạy trên máy bạn.
- Không viết đã hoàn thành hardware, payment gateway, scheduling, app authentication hoặc multi-window energy billing khi chưa có các phần đó.
