# ACBS · Dự phóng và định giá cổ phiếu (L1 → giá mục tiêu)

Gói Python tính dự phóng lợi nhuận (mô hình L1), giá trị cơ bản, mục tiêu kỹ thuật và giá mục tiêu 12 tháng cho 117 mã, đọc dữ liệu FIIN trên BigQuery và ghi kết quả về BigQuery.

- Bắt đầu: [PHUONG-AN-GON.md](PHUONG-AN-GON.md), cách triển khai gọn nhất trong năm bước.
- Cài, chạy, kiểm: [DOC-TRUOC.md](DOC-TRUOC.md).
- Cột và bảng đầu ra: [HOP-DONG-BANG.md](HOP-DONG-BANG.md).
- Triển khai Google Cloud: [python/trien_khai/README.md](python/trien_khai/README.md).

| Thư mục | Nội dung |
|---|---|
| `python/` | Gói `acbs_dinh_gia` (lệnh, nối BigQuery, bảng), test, Dockerfile |
| `he_thong/` | Mô hình L1 và bộ định giá, không sửa tại chỗ |
| `doi-chieu/` | Dữ liệu đối chiếu và lịch sử dashboard |
| `ket_qua/` | Kết quả 117 mã ngày 08/12/2026 |

Bản v5, ngày 18/12/2026, mã nguồn hệ thống commit `64638fe`. Kết quả ngày 08/12/2026 khớp 117/117 mã với dashboard.
