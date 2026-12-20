# G224 · Rút gọn gói định giá theo L1 v2.7.8

**Bản rút gọn khớp mẫu 2.7.8 ở cả bảy cột của 117 mã, dung sai 0.** Hai bảng năm và quý khớp toàn bộ 184.140 ô. Gói còn 5.246 dòng ngoài kiểm thử, trong đó có 4.246 dòng Python. [README](README.md) hướng dẫn cài đặt, chạy theo ngày và kiểm tra với bộ nhớ đệm.

## 1. Đổi mẫu chuẩn ngày 08/12/2026

Mốc cũ là G223 tại `c060089`, dùng L1 v2.7.6 với 01, 02, 03 và 04 cùng bật. Để lập mẫu mới, đã giữ nguyên đầu vào ZIP của cả hai bộ mẫu, thay L1 bằng bản tách vá ở `l1-278-danh-gia/ban/tach/moi/l1/` và chạy trước khi rút gọn. Cấu hình theo `ban/tach/references/b.json` bật 01, 02, 03b, 04 và tắt 03a. Chênh lệch dưới đây gộp tác động của phiên bản và cấu hình vá.

| Chỉ tiêu | Số mã đổi trên 117 | Tăng | Giảm | Số mã đổi trên 5 |
|---|---:|---:|---:|---:|
| FA | 94 | 39 | 55 | 4 |
| TA | 0 | 0 | 0 | 0 |
| LNST công ty mẹ năm 2027 | 97 | 39 | 58 | 4 |

Có 91 mã đổi cả FA và LNST, 3 mã chỉ đổi FA, 6 mã chỉ đổi LNST và 17 mã giữ nguyên cả dòng. Ngày, mã, năm dự phóng và trạng thái đều giữ nguyên. Trong bộ năm mã, HPG, MWG, VCB và VHM đổi cả hai chỉ tiêu. SSI giữ nguyên.

Hai bảng sau xếp theo độ lớn tuyệt đối của chênh lệch từng chỉ tiêu. Chênh lệch bằng số mới trừ số cũ, tính trước khi làm tròn. Chỉ làm tròn đến ba chữ số thập phân khi trình bày.

### Mười mã đổi FA nhiều nhất, đồng/cổ phiếu

| Mã | 2.7.6 | 2.7.8 | Chênh lệch |
|---|---:|---:|---:|
| GVR | 32.906,127 | 62.809,928 | +29.903,800 |
| DPR | 49.358,283 | 73.345,408 | +23.987,125 |
| PHR | 41.854,850 | 51.161,226 | +9.306,376 |
| SCS | 85.186,183 | 78.939,422 | -6.246,761 |
| MSN | 126.812,000 | 131.443,093 | +4.631,093 |
| BFC | 47.506,369 | 44.064,276 | -3.442,093 |
| DHC | 58.403,066 | 55.190,865 | -3.212,202 |
| MCH | 109.473,309 | 106.433,842 | -3.039,467 |
| PVS | 48.291,398 | 45.410,739 | -2.880,659 |
| VGC | 57.199,828 | 59.409,421 | +2.209,593 |

### Mười mã đổi LNST công ty mẹ năm 2027 nhiều nhất, tỷ đồng

| Mã | 2.7.6 | 2.7.8 | Chênh lệch |
|---|---:|---:|---:|
| VIC | 27.682,199 | 73.885,495 | +46.203,296 |
| GVR | 6.640,279 | 10.990,810 | +4.350,530 |
| VPB | 30.928,390 | 33.697,670 | +2.769,280 |
| STB | 6.738,215 | 9.052,943 | +2.314,727 |
| HDB | 20.388,584 | 22.610,407 | +2.221,822 |
| MSN | 8.660,329 | 10.614,980 | +1.954,651 |
| CTG | 50.255,673 | 48.507,529 | -1.748,145 |
| BID | 32.134,443 | 33.656,435 | +1.521,992 |
| SHB | 19.441,860 | 17.932,758 | -1.509,102 |
| VCB | 49.152,618 | 47.672,644 | -1.479,973 |

### Mẫu CSV lưu trước khi rút gọn

| Mẫu bảy cột | SHA-256 |
|---|---|
| [117 mã](python/acbs_dinh_gia/mau/chuan.csv) | `1b461257416ec38781b0ff781cbd66dd078a4fcd54b9e343bc5a22a221522b49` |
| [5 mã](python/tests/mau/chuan.csv) | `492562b1d3d22d07378dcb4909b72138ed6b1ec1b9ee3834b083e0e26efc30ed` |

## 2. Phần giữ lại từ L1

Lượt chạy 117 mã dùng kho L1 mới cho từng mã. Bộ theo dõi `sys.monitoring` của Python 3.12 ghi sự kiện `LINE` trong từng tiến trình. Mỗi cặp đường dẫn và số dòng chỉ tính một lần trên cả bốn tiến trình. Các bản sao tạm đã vá được quy về cùng một cây. Lõi gốc và lõi đã vá được đếm riêng vì vị trí dòng có thể khác nhau.

| Mã đã chạy | Tệp Python | Dòng khác nhau |
|---|---:|---:|
| Lõi gốc `quick_model` | 43 | 4.027 |
| Lõi sau khi nạp vá | 42 | 4.846 |
| `quick_model_tools` | 8 | 1.116 |

Số đo gồm cả dòng chạy khi nhập mô-đun. Đã lần theo các đầu ra lớp định giá sử dụng để bỏ bộ nạp vá, API, công cụ kịch bản, giải thích, định giá riêng và tài liệu L1. Phần nối quý với năm vẫn cần để tính cả năm từ quý đã công bố và quý dự phóng. Mã này nằm trong `quy.py`, `noi_ky.py` và `bang.py`. Không còn thư mục `l1/`.

- **01** giảm cổ tức chưa chi, giãn đầu tư rồi vay trong hạn mức. Nếu cuối quý IV vẫn âm tiền, tính lại một lượt sau khi điều chỉnh các quý trước cùng năm.
- **02** trừ cổ tức đã ghi nhận đến hết quý thực tế cuối cùng, rồi phân bổ phần còn lại theo số ngày.
- **03b** tính dư nợ và tiền gửi từ số dư đầu quý với hệ số tăng trưởng năm mũ 1/4. Lợi suất và chi phí vốn giữ bình quân trọng số năm quý, nối cả số dự phóng vào chuỗi. Đã bỏ nhánh 03a.
- **04** giữ quy tắc nhận diện khoản bất thường, kể cả dung sai khi xét quý sau hồi về mức cũ. Mẫu có 563 khoản. Đã kiểm thêm hai phía của ngưỡng khi dung sai bằng 1% trung vị hoặc chạm trần 200 triệu đồng.

Khuôn ngành và giả định nằm trong [chín tệp JSON](python/acbs_dinh_gia/du_phong/cau_hinh). Bất động sản dùng chung cấu trúc báo cáo với nhóm phi tài chính. Các hệ số doanh thu bất động sản dùng chung cho năm và quý. Lớp định giá đọc lợi nhuận, vốn chủ, cổ tức, khoản bất thường và các cờ từ bảng dự phóng. LNST xuất ra lấy từ `npat_parent` của năm sau, đơn vị tỷ đồng.

## 3. Nghiệm thu

**100 mã có dự phóng** gồm 18 ngân hàng, 14 mã chạy khuôn bất động sản và 68 mã chạy khuôn phi tài chính. VIC thuộc nhóm cuối theo cấu hình riêng của khuôn bất động sản. DPG, FPT và PVD được tính lại sau khi đổi phạm vi hợp nhất.

**17 mã còn lại** có FA và TA, để trống LNST và ghi `thieu_du_phong` ở cả hai bản. Đó là BSI, BVH, CTS, FTS, HCM, MBS, ORS, SHS, SSI, TCX, VCI, VCK, VDS, VFS, VIX, VND và VPX. L1 không lập bảng cho 16 mã chứng khoán và một mã bảo hiểm này.

**Trường hợp VIC.** Mẫu 117 mã chỉ có báo cáo của VIC trong thư mục của mã này. Đã thử riêng với báo cáo VHM và VPL bổ sung từ cùng bộ dữ liệu. Công cụ gốc lập thêm bảng đối chiếu công ty con. Hai bảng chính của VIC vẫn trùng từng ô với lần chỉ có báo cáo hợp nhất, cả trước và sau khi rút gọn. Vì vậy gói dùng trực tiếp số hợp nhất. VEF và VNB không có trong bộ mẫu.

### Bảng L1 trước và sau khi rút gọn

Đã đối chiếu trực tiếp từng bảng theo mã, gồm thứ tự kỳ, thứ tự dòng, mã dòng, tên, báo cáo, đơn vị, giá trị và ô trống. Cả 100 bản ghi gốc đều ghi L1 v2.7.8 và đúng năm công tắc. Kỳ thực tế gần nhất là quý III/2026. Bảng năm dự phóng 2026–2030, bảng quý dự phóng từ quý IV/2026 đến quý IV/2027.

| Bảng | Dòng chỉ tiêu | Tổng số ô | Trong đó ô dự phóng | Ô trống trong toàn bảng | Ô khác |
|---|---:|---:|---:|---:|---:|
| Năm | 7.686 | 84.303 | 38.430 | 8.961 | 0 |
| Quý | 7.686 | 99.837 | 38.430 | 11.295 | 0 |
| **Tổng** | **15.372** | **184.140** | **76.860** | **20.256** | **0** |

[Kiểm thử hồi quy](python/tests/test_du_phong.py) tính lại SHA-256 của hai bảng theo thứ tự mã, năm trước quý sau. Giá trị chuẩn là `ceb3c4b88514e5bbe3e962d3824a4c6b2ce10430997e82f9cb58646eefbca5af`. Phép kiểm riêng bao gồm nhóm thực chạy, quý cuối, cờ đủ điều kiện công bố, đổi phạm vi hợp nhất, lỗ và từng khoản bất thường.

### Lệnh và bộ kiểm thử

Khi chạy `kiem`, chương trình so tiêu đề, thứ tự, số mã phân biệt và nội dung cả bảy cột CSV. Mã SAB dùng ngày đã xác minh cho báo cáo kết quả kinh doanh quý I/2021 như G223. Lệnh ngày vẫn dùng ngày sửa báo cáo thực tế.

| Phép kiểm | Mã nguồn | Wheel cài mới |
|---|---:|---:|
| `kiem --tat-dem-l1` | 117/117 | 117/117 |
| `kiem --dem-l1` với thư mục trống | 117/117 | 117/117 |
| Đọc lại đệm, chặn hàm tính dự phóng | 117/117 | 117/117 |
| Bảng năm và quý so với bản gốc | 200/200 | 200/200 |
| `chay` cho HPG, MWG, SSI, VCB, VHM | 5/5, trùng từng byte | 5/5, trùng từng byte |
| `tao-bang --chi-in` | 1 bảng, 7 cột | 1 bảng, 7 cột |
| `pytest` | 22/22 | 22/22 |

Đã chặn hàm tính lại ở lượt đọc đệm. Cả 100 mã có bảng đều dùng lại kết quả. Trên wheel, thời điểm sửa của 100 tệp giữ nguyên.

Đã chạy thêm lệnh ngày trên wheel với đệm trống rồi dùng lại đệm. Cả hai CSV đều trùng từng byte với mẫu năm mã. Có bốn tệp đệm vì SSI không có dự phóng.

Khi bật đệm, chương trình kiểm tra SHA-256 của bản ghi và dùng khoá theo mã, nhóm ngành, số năm, chính sách cổ tức, các CSV đã chốt, mã nguồn dự phóng, JSON và phiên bản NumPy, pandas. Nếu tệp hỏng hoặc đầu vào thay đổi, chương trình tính lại. Các phép kiểm dùng bộ nhớ đệm riêng, không đưa các bảng kết quả trung gian vào gói.

Đã kiểm riêng bước lấy dữ liệu từ FIIN bằng cách trả các dòng trong mẫu thay cho kết quả truy vấn. Cột và giá trị ghi ra khớp với 100 báo cáo kết quả kinh doanh, 100 bảng cân đối và 82 báo cáo lưu chuyển tiền tệ. Ngân hàng chỉ dùng hai loại báo cáo đầu. Kiểm thử BigQuery dùng đối tượng giả lập để kiểm tra câu lệnh `MERGE`, tham số và ô trống.

Dùng Python 3.12.7, NumPy 1.26.4, pandas 2.2.2 và google-cloud-bigquery 3.46.2. Đã dựng `acbs_dinh_gia-3.1.0-py3-none-any.whl` trong thư mục tạm, cài vào môi trường ảo mới bằng kho thư viện trên máy với chỉ mục pip tắt. Đã xác nhận đường dẫn nhập từ `site-packages` ngoài cây nguồn và đối chiếu nội dung 47/47 tệp với mã nguồn. SHA-256 của wheel đã kiểm là `937a82deae3a516ef422ec19e2883da0c140f08f2aa4d774f0fa9842d0917688`.

## 4. Số tệp và số dòng

Đếm theo G223 bằng `len(path.read_bytes().splitlines())`, kể cả dòng trống. Mỗi ZIP tính một tệp, không đếm dòng bên trong. Loại các báo cáo `BAO_CAO_*.md`, thư mục Git, bộ nhớ đệm và sản phẩm dựng tạm. Hàng “riêng Python” nằm trong hàng ngay phía trên.

| Phạm vi | Tệp G223 | Dòng G223 | Tệp G224 | Dòng G224 |
|---|---:|---:|---:|---:|
| Ứng dụng và cấu hình, gồm setup.py cũ | 27 | 2.568 | 26 | 2.528 |
| ↳ Riêng Python | 20 | 2.290 | 20 | 2.329 |
| L1 cũ hoặc phần dự phóng mới, gồm cấu hình | 77 | 20.278 | 19 | 2.430 |
| ↳ Riêng Python | 52 | 11.561 | 10 | 1.917 |
| Mẫu 117 mã | 2 | 118 | 2 | 118 |
| README, cài đặt, triển khai và .gitignore | 8 | 154 | 8 | 170 |
| **Tổng ngoài kiểm thử** | **114** | **23.118** | **55** | **5.246** |
| Kiểm thử và mẫu năm mã | 4 | 130 | 5 | 237 |
| ↳ Riêng Python | 2 | 124 | 3 | 231 |
| **Tổng cả kiểm thử** | **118** | **23.248** | **60** | **5.483** |

Riêng cây L1 v2.7.8 dùng để lập mẫu ở bước 1 có 78 tệp, 20.439 dòng, gồm 52 tệp Python với 11.677 dòng. Phần thay thế gồm 10 tệp Python và 9 tệp JSON. Tổng số dòng ngoài kiểm thử thấp hơn mục tiêu 6.000 dòng là 754 dòng.

## 5. Cây thư mục cuối

```text
.
├── .gitignore
├── BAO_CAO_G220.md, BAO_CAO_G223.md, BAO_CAO_G224.md
├── README.md
└── python/
    ├── .dockerignore, Dockerfile, pyproject.toml
    ├── requirements.txt, requirements-test.txt
    ├── acbs_dinh_gia/
    │   ├── __init__.py, __main__.py, cau_hinh.py
    │   ├── dich.py, lo.py, nguon.py, tac_vu.py
    │   ├── du_phong/
    │   │   ├── __init__.py, bang.py, bat_thuong.py, chi_so.py, dem.py
    │   │   ├── du_lieu.py, nam.py, noi_ky.py, quy.py, tinh_ky.py
    │   │   └── cau_hinh/
    │   │       ├── bank.json, bank_bs.json, bank_data.json, bank_lines.json
    │   │       ├── nonfinancial.json, nonfinancial_bs.json
    │   │       ├── nonfinancial_data.json, nonfinancial_lines.json
    │   │       └── real_estate.json
    │   ├── loi/
    │   │   ├── __init__.py, bv_fiin.py, co_phieu.py, dinh_gia.py, du_phong.py
    │   │   ├── fiin.py, ky_thuat.py, lich.py, lich_su.py
    │   │   ├── luong.py, mo_hinh.py, so_lieu.py, so_sach.py
    │   │   ├── co_tuc.json, nganh.json, ngoai_le.json
    │   │   └── tham_so.json, truy_van.json, vung_gia.json
    │   └── mau/
    │       └── chuan.csv, dau_vao.zip
    ├── tests/
    │   ├── test_bv_fiin.py, test_du_phong.py, test_goi.py
    │   └── mau/
    │       └── chuan.csv, dau_vao.zip
    └── trien_khai/
        └── gcloud.sh
```

## 6. Phạm vi và phần chưa xong

Đã hoàn thành các mục nghiệm thu ngoại tuyến của G224. Ruff, `git diff --check`, `bash -n python/trien_khai/gcloud.sh` và `pip check` đều đạt. Kết quả xác nhận trên hai bộ dữ liệu ngày 08/12/2026. Chưa kiểm các ngày khác, truy vấn FIIN thật, ghi bảng BigQuery thật, dựng image hoặc triển khai Cloud Run. Toàn bộ thao tác thực hiện ngoại tuyến trên nhánh `gon`, tiếp tục từ `3a6522d`. Không commit, không push.
