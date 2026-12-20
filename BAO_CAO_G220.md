# G220 · Gói dự phóng và định giá cho IT

Bản G220 khớp **117/117 mã** trên dashboard ngày 08/12/2026. Cả bảy CSV của lệnh ngày trùng từng byte với v5. Phần Python của ứng dụng và trình đóng gói còn **5.382 dòng**. Cộng cả cấu hình JSON và danh sách SHA-256 là **5.954 dòng**.

## Phạm vi và cách đo

Đối chứng là bản sao v5 từ nhánh `gon`, HEAD `b886d4f`. Đã chạy v5 riêng trước khi thay mã. Các phép kiểm dùng Python 3.12.7, NumPy 1.26.4 và pandas 2.2.2, chặn kết nối và tra DNS trong Python. Đã dựng và cài wheel ở thư mục tạm bằng thư viện có sẵn, tắt chỉ mục pip. Các lần chạy từ wheel dùng thư mục đầu ra riêng.

Đếm dòng bằng `len(path.read_bytes().splitlines())`, kể cả dòng trống, chú thích và dòng cuối thiếu ký tự xuống dòng. Cột số tệp tính cả 3.300 tệp nén trong bộ dữ liệu. Cột dòng của toàn gói chỉ tính tệp văn bản chưa nén. Bỏ qua `.git/`, bộ nhớ đệm và chính báo cáo này.

| Phạm vi | Tệp v5 | Dòng v5 | Tệp G220 | Dòng G220 |
|---|---:|---:|---:|---:|
| Toàn gói | 3.532 | 74.975 | 3.441 | 28.230 |
| Cây hệ thống cũ, gồm L1 | 187 | 70.480 | 0 | 0 |
| Riêng Python của cây cũ | 130 | 42.088 | 0 | 0 |
| L1 gồm mã, dữ liệu, cấu hình và bản vá | 77 | 20.278 | 77 | 20.278 |
| Phần ứng dụng và setup.py, trừ L1 | 130 | 52.652 | 40 | 5.954 |
| Chỉ Python của phần trên | 96 | 32.777 | 30 | 5.382 |
| Mọi tệp Python ngoài L1 và test, kể cả lệnh kiểm 31 mã và triển khai | 98 | 32.932 | 31 | 5.499 |

Các hàng có phạm vi giao nhau. Phần ứng dụng v5 tính cả cây cũ sau khi trừ L1. Riêng `loi/` có 17 tệp Python với 3.836 dòng và 7 tệp JSON với 293 dòng.

Bộ theo dõi dòng trên v5 ghi nhận 10.446 dòng Python khác nhau trong 122 tệp của cây cũ khi chạy dashboard, gồm 5.247 dòng trong 51 tệp L1. Hợp các lượt dashboard, ngày, báo cáo và kiểm thử cho 13.953 dòng trong 127 tệp. Mỗi dòng chỉ tính một lần trên tất cả tiến trình.

Đã theo dõi thêm thao tác mở tệp sau bước kiểm SHA-256 khi chạy HPG, VHM, VCB và VIC. **77/77 tệp L1 được đọc**. L1 băm cả cây mô hình, mã công cụ và các bản vá để tạo khóa dự phóng. Vì vậy giữ cả 77 tệp, kể cả tệp chỉ tham gia tính mã băm. So sánh từng đường dẫn và từng byte với v5 đều khớp. Một số chú thích, chuỗi mô tả và đường dẫn nguồn trong cấu hình mẫu của L1 vẫn có tên cũ do yêu cầu giữ nguyên nội dung.

## Cây thư mục bàn giao

Số trong ngoặc là tổng số tệp bên dưới mỗi thư mục.

```text
.
├── .gitignore
├── BAO_CAO_G220.md
├── DOC-TRUOC.md
├── HOP-DONG-BANG.md
├── PHUONG-AN-GON.md
├── README.md
├── l1/ (77)
│   ├── quick_model/ (65)
│   └── quick_model_tools/ (12)
├── python/ (167)
│   ├── .dockerignore, Dockerfile, pyproject.toml, setup.py
│   ├── requirements.txt, requirements-test.txt
│   ├── acbs_dinh_gia/ (39)
│   │   ├── __init__.py, __main__.py, _phien_ban.py, cau_hinh.py
│   │   ├── bang.py, dem.py, dich.py, doi_chieu.py, lo.py, nguon.py, tac_vu.py, trich.py
│   │   ├── dien_giai.json, mo_ta_cot.json, phien_ban.json
│   │   └── loi/ (24)
│   │       ├── __init__.py, fiin.py, lich.py, lich_su.py, co_phieu.py, mo_hinh.py
│   │       ├── luong.py, dinh_gia.py, so_sach.py, bv_fiin.py, du_phong.py
│   │       ├── ky_thuat.py, gia.py, hai_lop.py, so_lieu.py, su_kien.py, cong_bo.py
│   │       ├── co_tuc.json, nganh.json, ngoai_le.json, nhom.json
│   │       └── tham_so.json, truy_van.json, vung_gia.json
│   ├── tests/ (120, gồm 6 tệp kiểm và 114 tệp mẫu)
│   └── trien_khai/ (2)
│       ├── gcloud.sh
│       └── README.md
├── doi-chieu/ (3.191)
│   ├── README.md, chuan.json, ket_qua_31.csv, kiem_31.py
│   ├── dashboard/ (2.448, gồm lịch, lịch sử và mẫu 117 mã)
│   └── mau/ (739, mẫu 31 mã)
└── ket_qua/ (1)
    └── dashboard_0812.csv
```

## Sáu mục nghiệm thu

| Mục | Kết quả ngoại tuyến |
|---|---|
| 1. Dashboard | `python -m acbs_dinh_gia doi-chieu-dashboard` khớp **117/117**. Tệp `dashboard_0812.csv` trùng từng byte với lần chạy v5, gồm cờ, lý do và giá chưa làm tròn. |
| 2. Lệnh ngày | Lệnh trong `DOC-TRUOC.md` ngày 08/12/2026 chạy đủ HPG, MWG, SSI, VCB, VHM. **7/7 CSV** trùng v5, tổng 769.143 byte, gồm 7.163 dòng chỉ tiêu L1. |
| 3. Đệm L1 | Mẫu 5 mã trùng **7/7 CSV** khi đệm mặc định trống, khi chạy lại và khi dùng `--tat-dem-l1`. Lần chạy lại dùng 4 dự phóng đã lưu. Mở rộng ra 117 mã với 4 tiến trình, cả khi dùng `--dem-l1` và khi tắt đệm đều trùng **7/7 CSV** của v5, tổng 19.229.925 byte mỗi lượt, gồm 181.251 dòng chỉ tiêu. Kiểm thêm cấu trúc tệp như trong image với 1 tiến trình cho 100 lượt dùng lại L1, 17 mã ngoài phạm vi dự phóng, 0 lỗi. |
| 4. Kiểm thử | v5 đạt **53/53**. G220 đạt **55/55** gồm 53 bài cũ và 2 bài mới kiểm FIIN bỏ sót, cộng trùng và báo cáo cùng phiên. Đã đổi đường dẫn nhập, kiểm toàn vẹn và kiểm nguồn sau khi bỏ cấu hình cũ. Giữ nguyên số kỳ vọng và bộ mẫu. Cả hai lần có 1 cảnh báo thư viện Jupyter về đường dẫn. |
| 5. Hồ sơ và lịch sử | `python doi-chieu/kiem_31.py` khớp **31/31**, gồm 2 mã bị chặn. Tệp so sánh và **7/7 CSV** của chế độ báo cáo trùng từng byte với v5. `nap-lich-su --bang-dich test.ds --chi-in` kiểm **30.303/30.303** dòng như v5. Kiểm công thức hai lớp xác nhận 29.151 dòng tách được, 1.152 dòng có cờ thiếu căn cứ. |
| 6. Thành phần gói | Đã bỏ cây cũ và nhánh triển khai không dùng. Không tìm thấy tệp có nội dung khác rỗng trong `python/` trùng nguyên tệp của cây cũ ngoài L1. Đã rà tên và đường dẫn cũ ngoài L1. Các hàm kỹ thuật cần dùng nằm trong `loi/ky_thuat.py`, ghi nguồn ở dòng đầu. |

Đã so sánh `--help` và 221 dòng SQL từ `tao-bang --bang-dich test.ds --chi-in` với v5, không có khác biệt. So chuỗi truy vấn FIIN trước khi thay dataset cho AAA, HPG, SSI và BID ở ba ngày khác nhau, khớp **144/144**. Đã kiểm cú pháp `gcloud.sh`, chạy Ruff và `git diff --check`. Toàn bộ `doi-chieu/`, `ket_qua/` và `python/tests/mau/` trùng bản gốc.

### Mã kiểm tra CSV

SHA-256 dưới đây tính trên dữ liệu ghép tuần tự của bảy CSV theo tên tệp tăng dần, gồm cả tiêu đề và ký tự xuống dòng. So sánh nghiệm thu dùng trực tiếp từng tệp.

| Bộ chạy | SHA-256 |
|---|---|
| Ngày, 5 mã | `c6eb8d7e28d64d2c259ee0075098bf31a830fae198051d6be200014bd7c11796` |
| Ngày, 117 mã | `fc9133a410c9c60ddf9c0cfd823cc41123655a64f9ec724be2d868ad5eae9e61` |
| Báo cáo, 31 mã | `c56452e15ed0c914787dbaedbe5f1d7526a735956ba29c0bb0bc3400087d88b8` |

## Quyết định triển khai và giới hạn

- Giữ mã phiên bản quy tắc v5 trong đầu ra. Bốn tùy chọn L1 được truyền trực tiếp theo giá trị đã bật ở v5. Danh sách SHA-256 khi khởi động kiểm mô hình L1. Phần ứng dụng mới nằm trong wheel và cần quản lý theo bản phát hành.
- Dockerfile dùng BuildKit để đọc danh sách thư viện khi dựng, chỉ có hai lệnh COPY cho gói Python và L1. Cài wheel để đối chiếu và nạp lịch sử. Image chạy ngày không mang bộ mẫu lịch sử.
- Chưa dựng image, gọi Google Cloud hay truy vấn BigQuery thật. Các bộ đối chiếu sử dụng ảnh đầu vào đã gom. Kiểm truy vấn, dữ liệu giả lập và lệnh in SQL chưa bao phủ toàn bộ việc dựng dữ liệu từ FIIN thô. Bộ lịch sử được đọc và kiểm từ tệp có sẵn, chưa tính lại từng phiên từ báo cáo gốc.
- Chưa chứng minh tương đương ngoài mẫu cho mọi tình huống xác nhận quyền và số cổ phiếu, thay đổi phạm vi hợp nhất, định giá từng phần hoặc lỗi L1. Nội dung thông báo lỗi và các tệp trung gian của những nhánh này có thể khác v5. Chế độ báo cáo giữ kiểm tra điều kiện công bố cho bảng IT. Các trường phục vụ riêng việc trình bày báo cáo như lịch chi cổ tức và danh sách quyền đã xác minh không còn được tổng hợp thành tài liệu trung gian.
