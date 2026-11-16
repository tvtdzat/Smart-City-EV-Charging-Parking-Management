# Smart City EV Charging & Parking — PostgreSQL + Python

Bộ triển khai học tập cho đồ án Database, dựa trên Report_Phase1, README và đề xuất sửa chuẩn hóa trong NormalizationProofs3NFBCNF đã cung cấp.

**Bắt đầu tại [docs/HUONG_DAN_VS_CODE.md](docs/HUONG_DAN_VS_CODE.md)**: cài Python/PostgreSQL, tạo database, mở folder VS Code, tạo file cấu hình, setup, demo và dùng menu. Hướng dẫn viết cho Windows, Terminal Command Prompt.

## Chạy nhanh (sau khi cài PostgreSQL 16 và Python 3.12)

Tạo database `ev_parking` trong pgAdmin trước, rồi mở thư mục này bằng VS Code:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy config.example.ini config.ini
```

Sửa mật khẩu PostgreSQL trong `config.ini`, sau đó:

```bat
python setup_db.py
python demo.py
python -m unittest discover -s tests -v
python app.py
```

`setup_db.py` chỉ chạy trên schema mới. `demo.py` mặc định rollback, không thay đổi dữ liệu sau khi kết thúc. `demo.py --save` giữ kết quả để xem trong menu, chỉ chạy một lần trên database mới. Test yêu cầu dữ liệu seed ban đầu.

## Phạm vi

- 16 bảng theo bản sửa chuẩn hóa; view hiển thị thuộc tính dẫn xuất.
- PK/FK/UNIQUE/CHECK, GiST exclusion cho lịch đặt chỗ và lịch chiếm chỗ.
- Deferred constraint trigger cho subtype, tổng slot, invoice và các liên kết.
- Transaction cho mở/đóng phiên, phát hành hóa đơn và trả ví; khóa dòng khi thanh toán.
- Menu Python quản trị cục bộ, SQL tham số hóa.
- 30 ca test SQL; 20 integration test Python để chạy trên máy có PostgreSQL.
- Nhóm quyền PostgreSQL, truy vấn nâng cao và benchmark 20.000 booking.

Xem [đối chiếu thiết kế](docs/DOI_CHIEU_THIET_KE.md) và [kết quả kiểm tra](docs/KET_QUA_KIEM_TRA.md).

Đây là console demo; chưa có đăng nhập ứng dụng, web, cảm biến thật hay gateway thanh toán thật. Giá điện chỉ được chốt cho phiên nằm trong một khung giá; từ chối phiên qua khung để tránh ước lượng điện sai. Ngày lễ được nhập thủ công. Không coi bản này là triển khai đầy đủ tự động của cả 48 quy tắc ngoài thực tế.
