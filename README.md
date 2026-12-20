# FA, TA và dự phóng năm sau

Gói trả một dòng cho mỗi mã và ngày dữ liệu trong bảng BigQuery `ket_qua` hoặc tệp `ket_qua.csv`.

| Cột | Nội dung |
|---|---|
| `ngay` | Ngày dữ liệu |
| `ma` | Mã cổ phiếu |
| `fa` | Giá trị cơ bản, đồng/cổ phiếu |
| `ta` | Mục tiêu kỹ thuật, đồng/cổ phiếu |
| `nam_du_phong` | Năm kế tiếp, ví dụ 2027 cho ngày 08/12/2026 |
| `lnst_me_du_phong` | Lợi nhuận sau thuế của công ty mẹ dự phóng cho năm đó, tỷ đồng |
| `trang_thai` | `ok` khi đủ số. Nếu thiếu, ưu tiên `thieu_fa`, `thieu_ta`, rồi `thieu_du_phong`. |

Số thiếu để trống trong CSV và ghi `NULL` trong BigQuery.

Gói 3.1.0 dùng công thức L1 v2.7.8 với các bản vá 01, 02, 03b và 04. Phần dự phóng nằm trong [du_phong](python/acbs_dinh_gia/du_phong), cấu hình ngành nằm trong [cau_hinh](python/acbs_dinh_gia/du_phong/cau_hinh). Chứng khoán và bảo hiểm vẫn có thể có FA và TA khi thiếu dự phóng.

## Cài và kiểm ngoại tuyến

Dùng Python 3.12 trên Linux hoặc macOS. Từ thư mục chứa README, cài vào môi trường riêng.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install ./python
python -m acbs_dinh_gia kiem --tat-dem-l1
```

Lệnh `kiem` so cả bảy cột với [mẫu 2.7.8](python/acbs_dinh_gia/mau/chuan.csv) ngày 08/12/2026 và phải in `khớp 117/117`. Mặc định, `kiem` và `chay` tính lại L1. Để dùng bộ nhớ đệm, bạn có thể chạy hai lần với cùng một thư mục.

```bash
python -m acbs_dinh_gia kiem --dem-l1 mau/dem
python -m acbs_dinh_gia kiem --dem-l1 mau/dem
```

Lượt đầu lưu bảng năm và quý vào các tệp JSON. Lượt sau dùng lại kết quả khi dữ liệu, giả định, mã dự phóng và phiên bản NumPy, pandas còn khớp. FA và TA luôn được tính lại.

Để kiểm thêm năm mã ngày 08/12/2026, chạy từ thư mục gốc của mã nguồn. Lệnh CSV ghi lại toàn bộ tệp đích.

```bash
python -m acbs_dinh_gia chay --ngay 2026-12-08 --nguon csv --thu-muc-nguon python/tests/mau --dich csv --thu-muc-dich mau
cmp mau/ket_qua.csv python/tests/mau/chuan.csv
```

Để kiểm cả bảng năm, quý, các cờ định giá và khoản bất thường, chạy bộ kiểm thử từ thư mục gốc.

```bash
python -m pip install -r python/requirements-test.txt
python -m pytest python/tests -q
```

## Chạy với BigQuery

Dùng thông tin xác thực mặc định của Google Cloud. Tài khoản chạy cần BigQuery Data Viewer trên `data-prod-cura.FIIN` (gồm siêu dữ liệu), Data Editor trên dataset đích cùng vị trí và Job User trên dự án chạy. Thay `DU_AN.DATASET` bằng dataset đã có.

```bash
python -m acbs_dinh_gia tao-bang --bang-dich DU_AN.DATASET
python -m acbs_dinh_gia chay --bang-dich DU_AN.DATASET --ma tat-ca --song-song 4
```

Mặc định chạy tất cả mã theo ngày Việt Nam. Dùng `--ma HPG` để chạy riêng, `--ngay YYYY-MM-DD` để chọn ngày và `--song-song N` để chọn 1–16 tiến trình. Chạy lại cập nhật đúng cặp ngày và mã. Thêm `--chi-in` vào `tao-bang` để xem SQL ngoại tuyến.

## Cloud Run Job theo lịch

Tạo bảng trước. Chuẩn bị kho Docker trên Artifact Registry, bật Cloud Build, Cloud Run và Cloud Scheduler. Người triển khai cần quyền dựng image, triển khai và phân quyền job, quản lý lịch và sử dụng hai tài khoản dịch vụ. Tài khoản dựng cần quyền ghi kho. Tài khoản chạy dùng các quyền BigQuery ở trên.

```bash
export DU_AN=my-project DATASET=acbs_dinh_gia VUNG=asia-southeast1 KHO=acbs
export TAI_KHOAN="job@${DU_AN}.iam.gserviceaccount.com"
export LICH="scheduler@${DU_AN}.iam.gserviceaccount.com"
bash python/trien_khai/gcloud.sh build
bash python/trien_khai/gcloud.sh run
```

Thay các giá trị mẫu trước khi chạy. Script cấp quyền gọi job cho `LICH` và đặt lịch lúc 18 giờ 30 từ thứ Hai đến thứ Sáu theo giờ Việt Nam. Đặt biến `CRON` để đổi lịch theo giờ chốt dữ liệu FIIN.
