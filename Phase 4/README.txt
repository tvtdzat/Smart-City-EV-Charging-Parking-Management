LƯỢT 02 — PHẠM KHÁNH DUY — n24dece066
Nội dung chính: thiết kế bảng, khóa, view, FD/BCNF, dữ liệu, công cụ nạp và Q05–Q08.
Tài liệu trong tai_lieu là bản trích văn bản từ báo cáo nền, không chứa hình vẽ nhúng của Word.
schema_full.sql là bản tích hợp dùng chung, gồm cả logic nghiệp vụ thuộc phần Đạt; không quy toàn bộ file cho Duy.
phan_viec/01_tables_views_indexes.sql là phần trích phục vụ rà soát; chạy bản đầy đủ khi cài hệ thống.
upgrade_db_invariants.py được chép làm PHỤ THUỘC cho generator; phần nghiệp vụ SQLite vẫn thuộc Đạt.
phase3_complex_queries.sql chứa cả 12 câu làm phụ thuộc chung; phần cá nhân là queries_duy.sql.
seed_42k.sqlite3 được tái tạo bằng generator của nhóm; xem DU_LIEU_TAI_TAO.txt.
Đầu ra bàn giao: nền CSDL và dữ liệu để Đạt hoàn thiện nghiệp vụ và ứng dụng.
Lời nộp gợi ý: Em nộp phần thiết kế CSDL, chuẩn hóa, dữ liệu và công cụ nạp, kèm phần truy vấn Q05–Q08.

Đây là cách phân chia bộ sản phẩm tích hợp hiện có theo trách nhiệm để nộp và rà soát.
Các ZIP không phải bản dựng theo thời gian và không tạo bằng chứng về lịch sử phát triển.
Mỗi thành viên cần kiểm tra, hoàn thiện và giải thích được phần việc được giao.
Tài liệu trích xuất giữ nội dung báo cáo nền; mã nguồn hiện tại được ưu tiên khi đối chiếu hành vi triển khai.
