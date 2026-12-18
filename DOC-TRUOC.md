# Dự phóng và định giá ACBS · 18/12/2026

Nếu nhận các phần ZIP, giải nén tất cả vào cùng thư mục trước khi cài. Với bản đầy đủ, chỉ giải nén một tệp. Sau đó, mở thư mục chứa tệp này và dùng Python 3.12 trên Linux hoặc macOS. Cài từ kho thư viện được phép. Bộ mẫu và đối chiếu chạy ngoại tuyến.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r python/requirements-test.txt
python -m pip install ./python
python -m acbs_dinh_gia chay --ngay 2026-12-08 --nguon csv --thu-muc-nguon python/tests/mau --dich csv --thu-muc-dich mau
python -m acbs_dinh_gia doi-chieu-dashboard
```

Lệnh cuối tính lại **117/117** mã theo dữ liệu ngày 08/12/2026. Xem `ket_qua/dashboard_0812.csv`. Riêng SAB dùng lịch xác minh của dashboard khi đối chiếu. Khi chạy hằng ngày, lọc theo ngày sửa báo cáo làm mục tiêu SAB tại mốc này thấp hơn 0,18 đồng.

## Hai lớp của giá trị cơ bản

P/E mục tiêu = P/E trung vị 5 năm × (1 + tăng trưởng EPS 12 tháng tới) ÷ (1 + tăng trưởng bình quân 3 năm qua).  
Với số dự phòng, lấy tăng trưởng tới bằng tăng trưởng đã qua.  
Lớp 1 bằng P/E mục tiêu nhân EPS bốn quý hoặc P/B mục tiêu nhân BVPS.  
Ngân hàng dùng 75% P/B trung vị và 25% P/B hợp lý theo ROE ngay ở lớp 1.  
Bất động sản thuộc nhóm lợi nhuận biến động mạnh, dùng P/B trung vị 5 năm nhân BVPS 12 tháng tới.  
Nếu BVPS dự phóng thấp hơn hiện tại quá 10% hoặc không đủ tin cậy, dùng BVPS hiện tại và gắn cờ dự phòng.  
Giá trị cơ bản = lớp 1 × (1 + hệ số thưởng phạt). BFC được thưởng 25%, từ 38.005 lên 47.506 đồng.  
Ngày 08/12 có 113/117 mã giữ nguyên lớp 1. Thiếu căn cứ thì để trống và gắn cờ `KHONG_TACH_DUOC_FA`.

Dashboard giữ giá PC1 và VIC ngày 08/12. Xem cờ `KHONG_DANH_GIA_TRONG_BAO_CAO` và cột `ly_do` trước khi sử dụng. Các mục chờ xác nhận nằm trong `viec_chua_xac_nhan`.

## Khi có quý 4 mà chưa có báo cáo năm

Thường gặp từ cuối tháng 1 tới cuối tháng 3. Mô hình L1 khi đó bỏ cả bốn quý đã công bố và tự đoán lại năm đã xong. Gói xử lý trước khi gọi L1, ở `he_thong/scripts/lib/nam_tam.py`:

1. Đủ bốn quý thì cộng thành số cả năm, gắn cờ `NAM_GHEP_TU_QUY`. Nhãn mẫu báo cáo khác nhau hoặc lãi công ty liên kết tăng mạnh không còn chặn bước này. Chỉ chặn khi lẫn báo cáo riêng với hợp nhất.
2. Chưa đủ thì giữ dự phóng theo quý gần nhất đã đủ số, gắn cờ `CHO_DU_SO_CA_NAM`.

Bảng lịch sử có thêm hai cột. `cho_du_so_nam` là năm còn chờ số. `ty_le_noi_muot` có giá trị trong ba tuần đầu sau khi số về trễ, lúc giá trị cơ bản đi 25%, 50%, 75% quãng tới mức mới. Tuần thứ tư về đúng mức theo công thức. Chỉ bảng lịch sử nối mượt, kết quả chạy hằng ngày thì không.

Giá trị sổ sách hiện tại lấy số của FIIN cùng phiên với giá. Nếu P/B của FIIN cũ hơn ngày giá thì dùng vốn chủ trong báo cáo quý chia số cổ phiếu.

Ngày 08/12/2026 không mã nào đổi giá so với bản v3.

## Giá mục tiêu công bố làm tròn tới 100 đồng

Giống F2: giá mục tiêu = 60% giá trị cơ bản + 40% mục tiêu kỹ thuật, rồi làm tròn tới 100 đồng, từ 50 đồng làm tròn lên. Tiềm năng (`upside`) tính theo giá đã làm tròn. Số trước khi làm tròn nằm ở cột `gia_muc_tieu_chinh_xac`; lệnh đối chiếu dashboard so bằng cột này. Ví dụ ngày 08/12/2026: BFC 55.494,11 thành 55.500; VHM 61.581,53 thành 61.600; VNM 72.960,92 thành 73.000.

## Khi FIIN tính sai giá trị sổ sách quanh đợt phát hành

Giá trị sổ sách mỗi cổ phiếu của FIIN (`RTD7`) bằng vốn chủ công ty mẹ của báo cáo FIIN đang dùng, cộng tạm tiền thu từ cổ phiếu mới chưa vào báo cáo, chia số cổ phiếu. FIIN cộng khoản tạm này không đều, nên gói sửa hai trường hợp ở `he_thong/scripts/lib/bv_fiin.py`. Cách sửa chỉ dùng số đã có tới ngày chạy.

1. Bỏ sót. Từ ngày 13 của tháng đầu quý tới khi có báo cáo quý vừa xong, FIIN có thể bỏ khoản cộng tạm. Nếu phiên trước đang cộng hơn 5% vốn chủ mà phiên này còn dưới 30%, gói cộng lại khoản cũ theo tỷ lệ cổ phiếu của đợt đó còn ngoài báo cáo. Ví dụ HCM ngày 18/07/2024: 12.200,82 thành 14.731,76 đồng.
2. Tính trùng. Trong 30 ngày sau khi có báo cáo mới, nếu khoản FIIN cộng vượt 8% vốn chủ và vượt số tiền tối đa mà số cổ phiếu ngoài báo cáo có thể mang lại (số cổ phiếu × giá × 2,5), gói bỏ khoản đó. Ví dụ SZC ngày 19/04/2024: 23.174,17 thành 16.508,55 đồng.

Gói không sửa nếu FIIN khớp với một báo cáo vào đúng phiên đó. Báo cáo quý tính là đã có từ ngày tạo bản ghi, báo cáo năm tính từ ngày công bố. Không dùng ngày cập nhật cuối, vì FIIN từng cập nhật lại hàng loạt báo cáo cũ. Bộ dữ liệu có thêm hai tệp: `bv_fiin_ngay.csv` (60 phiên gần nhất) và `bv_fiin_bs.csv` (vốn chủ, lợi ích cổ đông không kiểm soát, vốn điều lệ, ngày tạo, ngày công bố). Khi có sửa, kết quả gắn cờ `BVPS_FIIN_DA_SUA`.

Bảng lịch sử đổi 64 dòng ở 23 mã so với bản v4, phần lớn là chứng khoán. Ngày 08/12/2026 không mã nào đổi.

## Tạo bảng, nạp lịch sử và chạy mỗi ngày

Dùng thông tin xác thực mặc định của Google Cloud. Thay `DU_AN.DATASET` bằng dataset cùng vị trí nguồn. Xin Data Viewer trên `data-prod-cura.FIIN` gồm siêu dữ liệu, Data Editor trên đích và Job User trên dự án chạy.

```bash
python -m acbs_dinh_gia tao-bang --bang-dich DU_AN.DATASET
python -m acbs_dinh_gia nap-lich-su --bang-dich DU_AN.DATASET
python -m acbs_dinh_gia chay --ma tat-ca --song-song 4 --bang-dich DU_AN.DATASET
```

Chạy lại lệnh đầu để bổ sung cột cho bảng cũ. Hai lệnh đầu nhận `--chi-in` để kiểm ngoại tuyến. Lệnh thứ hai nạp 30.303 dòng vào `lich_su_dashboard`. Chạy lệnh cuối sau khi FIIN chốt phiên tại Việt Nam. Xem `gia_muc_tieu_moi_nhat`. Chạy bù bằng `chay-bu --tu YYYY-MM-DD --den YYYY-MM-DD` cần ảnh giá đã lưu từng ngày.

Chọn 1–16 tiến trình bằng `--song-song N`, mặc định 1 khi chạy ngày. Dùng `--khong-gop` để kiểm từng mã. Nhật ký ghi số câu và byte BigQuery. Kho L1 mặc định ở `~/.cache/acbs_dinh_gia/l1`. Dùng `--dem-l1 THU_MUC` trên ổ riêng có quyền ghi để giữ qua các lần chạy hoặc `--tat-dem-l1` để tính lại. CSV để trống thời điểm chạy cho phép so từng byte. BigQuery ghi giờ UTC thực.

Mặc định `--che-do dashboard` không áp điều kiện công bố báo cáo. Dùng `--che-do bao-cao` cho F2 và dataset riêng để tránh ghi đè. Chạy `python doi-chieu/kiem_31.py` để kiểm 31 hồ sơ. Xem [hợp đồng bảng](HOP-DONG-BANG.md) và [triển khai](python/trien_khai/README.md). Khi nâng phiên bản, kiểm SHA-256, cài mới, kiểm lại trước khi đổi image. Chưa kiểm trên BigQuery thật.
