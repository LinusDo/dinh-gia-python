# Kiểm tra ngày 08/12/2026

Từ thư mục giải nén, sau khi cài gói, chạy `python doi-chieu/kiem_31.py --ra ket_qua_moi.csv`. Chương trình cấm mở kết nối và tra DNS. Kết quả phát hành nằm trong `ket_qua_31.csv`.

* `chuan.json` lưu từng số tham chiếu và mã SHA-256 của đối tượng `payload_v2` được tuần tự hóa UTF-8 bằng JSON gọn, giữ thứ tự khóa. Bộ kiểm chỉ đọc chuẩn khi đã ghi xong các bảng tính.
* `mau/<MA>/` chứa ảnh đầu vào sau khi gom dữ liệu, gồm báo cáo tài chính, dữ liệu thị trường, thông tin doanh nghiệp và sự kiện. Chương trình giải nén vào thư mục riêng rồi chạy lại từ bước xác định cơ sở cổ phiếu. Không dùng kết quả L1, bội số đã chọn hay giá mục tiêu lưu sẵn làm đầu vào.
* Các dòng `MAU_PHAT_LAI` mô phỏng xác nhận trong ngày chốt để tái hiện thông tin đã có ở hồ sơ gốc. Khoản một lần lấy từ bộ đầu vào lưu cho KBC, STB, VIC. Mốc đổi phạm vi lấy từ hồ sơ FPT, NLG, VIC. Không nạp những dòng thử này vào bảng vận hành.
* So mã, ngày, commit, phương pháp, bội số, EPS lõi 12 tháng (dùng EPS báo cáo theo trọng số nếu thiếu EPS lõi), BVPS 12 tháng, giá cơ bản, kỹ thuật, mục tiêu và thị giá. Kiểm cả ô trống, cờ không đánh giá, lý do chặn và upside trống. Gặp lệch trả mã thoát khác 0.
* Nếu cần thử từ kết quả truy vấn thô, dùng `--nguon csv --thu-muc-nguon THU_MUC`. Khi không có `meta.json.gz` ở thư mục mã, hàm dựng dữ liệu gốc đọc từng tệp `THU_MUC/<MA>/query/<SHA-256>.json.gz`. Khóa là SHA-256 câu truy vấn nguyên văn trước khi thay dataset, mã hóa UTF-8. Nội dung là mảng JSON các dòng, ngày dạng ISO. Chạy bù có thể thêm cấp thư mục `YYYY-MM-DD` trước mã.
