# Phương án triển khai gọn nhất · 18/12/2026

Mục tiêu: mỗi ngày giao dịch có giá trị cơ bản, mục tiêu kỹ thuật và giá mục tiêu cho 117 mã trong BigQuery. Không cần Spark, Airflow, máy chủ riêng hay cơ sở dữ liệu khác.

## Cách chạy đề xuất

Một **Cloud Run Job** dựng từ `python/Dockerfile`, gọi bằng **Cloud Scheduler** lúc 18:30 từ thứ Hai đến thứ Sáu (giờ Việt Nam). Job đọc `data-prod-cura.FIIN` và ghi vào một dataset riêng. Tệp lệnh có sẵn: `python/trien_khai/gcloud.sh build` rồi `run`. Phần Spark trong `python/trien_khai/` không cần dùng.

Nếu đã có sẵn một máy Linux chạy cron, có thể bỏ cả Docker: cài Python 3.12, `pip install ./python`, đặt một dòng cron chạy lệnh ở bước 4 dưới đây.

## Năm bước

1. **Kiểm ngoại tuyến (không cần quyền GCP).** Làm theo khối lệnh đầu của `DOC-TRUOC.md`. Lệnh `doi-chieu-dashboard` phải báo 117/117 mã khớp dữ liệu 08/12/2026.
2. **Cấp quyền cho tài khoản chạy.** Cần ba quyền: `bigquery.dataViewer` trên `data-prod-cura.FIIN`, `bigquery.dataEditor` trên dataset đích, `bigquery.jobUser` trên dự án chạy.
3. **Tạo bảng và nạp lịch sử (một lần).**
   `python -m acbs_dinh_gia tao-bang --bang-dich DU_AN.DATASET`
   `python -m acbs_dinh_gia nap-lich-su --bang-dich DU_AN.DATASET`
   Lệnh thứ hai nạp 30.303 dòng lịch sử (2021–2026) vào `lich_su_dashboard`.
4. **Chạy hằng ngày.**
   `python -m acbs_dinh_gia chay --ma tat-ca --song-song 4 --bang-dich DU_AN.DATASET`
   Kết quả mới nhất nằm ở view `gia_muc_tieu_moi_nhat`. Cột và ý nghĩa xem `HOP-DONG-BANG.md`. Ngoại tuyến, 117 mã chạy hết khoảng 20 giây trên một tiến trình khi đã có dự phóng L1 lưu sẵn. Lần đầu tính L1 sẽ lâu hơn.
5. **Tuần đầu ghi vào dataset thử.** So `gia_muc_tieu_moi_nhat` với dashboard của ACBS. Khớp rồi mới trỏ sang dataset chính thức.

## Những gì không cần làm

- Không sửa `he_thong/`: đây là mô hình dự phóng L1 và bộ định giá, cập nhật theo bản phát hành.
- Không cần F2, PDF hay nền tảng ACBS Investment: gói này chỉ có phần dự phóng tới định giá.
- `doi-chieu/` chỉ dùng để kiểm và nạp lịch sử, không cần đưa vào image chạy hằng ngày.

## Khi có bản mới

Mỗi bản phát hành có một thẻ trên repo này, ví dụ `v5-2026-12-18`. Lấy thẻ mới, chạy lại bước 1 (phải ra 117/117), dựng lại image, rồi đổi job sang image mới. Thứ tự này giữ job cũ chạy tới khi bản mới đã kiểm xong.

## Lưu ý

- Gói chưa chạy thử trên BigQuery thật. Lần chạy đầu nên theo dõi nhật ký số câu truy vấn và số byte quét.
- Kết quả có cờ (ví dụ `KHONG_DANH_GIA_TRONG_BAO_CAO`, `BVPS_FIIN_DA_SUA`, `NAM_GHEP_TU_QUY`). Đọc cột `co` và `ly_do` trước khi dùng giá của một mã.
- Giá mục tiêu công bố làm tròn tới 100 đồng. Số chưa làm tròn ở cột `gia_muc_tieu_chinh_xac`.
