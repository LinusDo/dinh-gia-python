# G223 · Kết quả bàn giao

**Khớp 117/117 mã, dung sai 0 trên cả bảy cột.** Lệnh ngày khớp **5/5 mã**. Kết quả giữ nguyên khi cài mới từ wheel. Phần Python của ứng dụng và trình đóng gói giảm từ 5.382 xuống 2.290 dòng. Giữ nguyên 77 tệp L1.

Gói chỉ có `tao-bang`, `chay` và `kiem`. Lệnh ngày trả một bảng `ket_qua` hoặc một tệp `ket_qua.csv`. Xem [README](README.md) để cài, chạy và đặt lịch.

## Đối chiếu ngày 08/12/2026

Trước khi sửa, đã sao chép G220 từ cây làm việc sạch trên nhánh `gon`, commit `1be3b94`, sang thư mục tạm. Đã chạy `doi-chieu-dashboard` và lệnh năm mã trong `DOC-TRUOC.md`. CSV đối chiếu 117 mã của G220 trùng từng byte với tệp có sẵn.

CSV đối chiếu cũ không chứa LNST. Đã chạy lại cùng hàm xử lý từng mã của G220 với dữ liệu và lịch xác minh cũ để lấy đủ ba số. Đã kiểm lại FA và TA của từng dòng với CSV vừa sinh. LNST lấy đúng dòng năm `IS.npat_parent` kỳ `2027F` của L1, đơn vị tỷ đồng. Mẫu năm mã lấy riêng từ các CSV của lệnh ngày.

| Phép kiểm | Mã nguồn G223 | Cài mới từ wheel |
|---|---|---|
| `kiem` | khớp 117/117 | khớp 117/117 |
| `chay` cho HPG, MWG, SSI, VCB, VHM | 5/5, CSV trùng từng byte | 5/5, CSV trùng từng byte |
| `tao-bang --chi-in` | 1 bảng, 7 cột | 1 bảng, 7 cột |

- `kiem` tính lại từ đầu vào ngoại tuyến, so tiêu đề, số mã phân biệt và nội dung từng dòng CSV, kể cả ô trống. Không làm tròn khi so. Dữ kiện xác minh một kỳ của SAB chỉ áp dụng cho `kiem`. Lệnh ngày dùng ngày sửa báo cáo thực tế nên có thể khác khi chạy lại SAB.
- 117 mã có cả FA và TA. 100 mã có LNST dự phóng năm 2027. 17 mã còn lại có trạng thái `thieu_du_phong`, gồm BSI, BVH, CTS, FTS, HCM, MBS, ORS, SHS, SSI, TCX, VCI, VCK, VDS, VFS, VIX, VND và VPX. Khi thiếu nhiều số, ưu tiên `thieu_fa`, rồi `thieu_ta`, rồi `thieu_du_phong`.
- Đã kiểm thêm lệnh ngày từ bộ đầu vào năm mã nguyên bản trước khi thu gọn, chạy ba tiến trình. CSV trùng từng byte với mẫu. Bộ kiểm thử đạt **11/11**, gồm kiểm một mã, chạy song song, đổi từng cột mẫu, trạng thái thiếu số, nguồn FIIN giả lập và ghi BigQuery.
- Đã kiểm SHA-256 và so từng tệp L1 với G220 cả trong cây nguồn và wheel. Đã chạy Ruff, `git diff --check`, `bash -n python/trien_khai/gcloud.sh` và `pip check`. Tất cả đều đạt.

### Mẫu chuẩn lưu trước khi sửa

| Tệp | SHA-256 |
|---|---|
| [117 mã](python/acbs_dinh_gia/mau/chuan.csv) | `eb27d9d67318b4f3383731082cd4a0fc5a99f80397faeb529a80b07d539dcff3` |
| [5 mã](python/tests/mau/chuan.csv) | `99586d6c194f9d0542d01158391b1fb413c8a92e52b8f8283765016e8fe4f59e` |

## Số tệp và số dòng

Đếm bằng `len(path.read_bytes().splitlines())`, kể cả dòng trống. Mỗi tệp nén tính một tệp, không tính dòng bên trong. Loại `.git/`, bộ nhớ đệm và các tệp `BAO_CAO_*.md` ở cả hai mốc. Hai hàng “riêng Python” là phần con của hàng ngay trên.

| Phạm vi | Tệp G220 | Dòng G220 | Tệp G223 | Dòng G223 |
|---|---:|---:|---:|---:|
| Ứng dụng, cấu hình, danh sách SHA và setup.py, trừ mẫu | 40 | 5.954 | 27 | 2.568 |
| ↳ Riêng Python | 30 | 5.382 | 20 | 2.290 |
| L1 | 77 | 20.278 | 77 | 20.278 |
| Kiểm thử và mẫu năm mã | 120 | 841 | 4 | 130 |
| ↳ Riêng Python | 6 | 841 | 2 | 124 |
| Mẫu 117 mã đóng trong gói | 0 | 0 | 2 | 118 |
| `doi-chieu/` và `ket_qua/` cũ | 3.192 | 688 | 0 | 0 |
| README, tài liệu cũ, cấu hình cài đặt, triển khai và .gitignore | 12 | 469 | 8 | 154 |
| **Tổng** | **3.441** | **28.230** | **118** | **23.248** |

Việc gom tệp cũng làm giảm số tệp trên đĩa. Sau khi theo dõi các đầu vào thực sự được đọc, ZIP 117 mã còn 1.662 mục và ZIP năm mã còn 63 mục. Cả hai tệp chuẩn CSV nằm ngoài ZIP. Đã bỏ dữ liệu lịch sử dashboard, các bảng và view phụ, phần kiểm điều kiện xuất báo cáo và phần diễn giải. Chuỗi giá và dữ liệu tài chính quá khứ cần cho kết quả ngày vẫn được giữ.

## Cây thư mục cuối

Số trong ngoặc tính cả tệp ở thư mục con. Cây có 120 tệp nếu tính cả hai báo cáo.

```text
.
├── .gitignore
├── BAO_CAO_G220.md
├── BAO_CAO_G223.md
├── README.md
├── l1/ (77)
│   ├── quick_model/ (65)
│   └── quick_model_tools/ (12)
└── python/ (39)
    ├── .dockerignore, Dockerfile, pyproject.toml, setup.py
    ├── requirements.txt, requirements-test.txt
    ├── acbs_dinh_gia/ (28)
    │   ├── __init__.py, __main__.py, cau_hinh.py, phien_ban.json
    │   ├── dich.py, lo.py, nguon.py, tac_vu.py
    │   ├── loi/ (18)
    │   │   ├── __init__.py, bv_fiin.py, dinh_gia.py, du_phong.py
    │   │   ├── fiin.py, ky_thuat.py, lich.py, lich_su.py
    │   │   ├── luong.py, mo_hinh.py, so_lieu.py, so_sach.py
    │   │   ├── co_tuc.json, nganh.json, ngoai_le.json
    │   │   └── tham_so.json, truy_van.json, vung_gia.json
    │   └── mau/ (2)
    │       └── chuan.csv, dau_vao.zip
    ├── tests/ (4)
    │   ├── test_bv_fiin.py, test_goi.py
    │   └── mau/ (2)
    │       └── chuan.csv, dau_vao.zip
    └── trien_khai/
        └── gcloud.sh
```

## Môi trường và giới hạn

Dùng Python 3.12.7, NumPy 1.26.4, pandas 2.2.2 và google-cloud-bigquery 3.46.2. Dựng `acbs_dinh_gia-3.0.0-py3-none-any.whl` ở thư mục tạm. Cài vào môi trường ảo mới bằng thư viện lưu tại máy với chỉ mục pip tắt. Đã kiểm đường dẫn nhập từ `site-packages` và chạy ngoài cây nguồn. SHA-256 của wheel đã kiểm là `632d31b4df5d8e8e7c5d6663b93d8462f99d42aa1540c84c3d5c658b29522769`.

Toàn bộ nghiệm thu chạy ngoại tuyến. Đã kiểm tách dữ liệu giả lập cho 117 mã ở tám truy vấn theo lô, SQL tạo bảng và tham số ghi `MERGE` theo ngày và mã. Chưa truy vấn FIIN hay ghi BigQuery thật, dựng image hoặc triển khai Cloud Run Job. Kết quả đối chiếu xác nhận đúng hai bộ mẫu đã nêu. Không commit, không push.
