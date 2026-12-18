# Hợp đồng bảng của gói Python

Đích mặc định là `YOUR_PROJECT.acbs_dinh_gia`. Thay `YOUR_PROJECT` bằng dự án chạy. Nguồn mặc định là `data-prod-cura.FIIN`. C1F2 là quy tắc dùng bội số lịch sử để định giá trên mỗi cổ phiếu, trong đó P/E được điều chỉnh theo tăng trưởng kép và P/B giữ trung vị trước khi xét ma trận.

## Quy ước chung

Năm bảng kết quả đều có các cột sau. Phân vùng theo `ngay_du_lieu`, tạo cụm theo `ma`. Khóa logic là `(ngay_du_lieu, ma)`, riêng bảng chỉ tiêu thêm ba cột bên dưới. Chạy lại thay toàn bộ dòng của từng khóa ngày và mã đã xử lý thành công. Giá và số liệu mỗi cổ phiếu tính bằng đồng, bội số tính bằng lần. Tỷ lệ lưu dạng số thập phân, ví dụ 0,4 là 40%. NULL là thiếu số. Mảng trống nghĩa là không có cờ.

| Cột | Kiểu BigQuery | Ý nghĩa |
|---|---|---|
| ma | STRING | Mã chứng khoán viết hoa |
| ngay_du_lieu | DATE | Ngày chốt dữ liệu tại Việt Nam |
| phien_ban_luat | STRING | Mã commit Git đầy đủ 40 ký tự lấy từ PHIEN-BAN.json |
| chay_luc | TIMESTAMP | Thời điểm chạy trên BigQuery, UTC. Để trống khi xuất CSV |

## Hai bảng cấu hình

| Bảng | Cột và kiểu | Khóa và ý nghĩa |
|---|---|---|
| tham_so | ten STRING, gia_tri FLOAT64, mo_ta STRING | Khóa ten, giá trị số và diễn giải đơn vị |
| thuc_don_nganh | nganh STRING, thu_tu INT64, phuong_phap STRING | Khóa (nganh, thu_tu), thứ tự từ 1, chung là ngành mặc định. Tình huống quyết định thứ tự thử trong các phương pháp được phép |

## du_phong_l1

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| ho_nganh | STRING | Họ mô hình, ví dụ bank, nonfinancial |
| ky_bctc | STRING | Kỳ báo cáo mới nhất, ví dụ 2026Q3 |
| nam_goc | INT64 | Năm thực tế cuối dùng cho mô hình |
| eps_12t, bvps_12t | FLOAT64 | Lãi, giá trị sổ sách mỗi cổ phiếu dự phóng 12 tháng |
| eps_4q, bvps_cong_bo | FLOAT64 | Lãi bốn quý, sổ sách đã công bố trên mỗi cổ phiếu |
| tang_eps_12t, do_lech_chuan_ln | FLOAT64 | Tăng trưởng EPS và độ lệch chuẩn tăng trưởng lợi nhuận lịch sử |
| roe_12t, tang_ln_nam | FLOAT64 | Lợi nhuận trên vốn chủ 12 tháng tới và tăng trưởng lợi nhuận năm dữ liệu |
| so_cp | FLOAT64 | Số cổ phiếu đang lưu hành, đơn vị cổ phiếu |
| trang_thai | STRING | Tình trạng mô hình hoặc lý do dùng số công bố |
| viec_chua_xac_nhan | ARRAY<STRING> | Các mục còn chờ xác nhận |
| co | ARRAY<STRING> | Cờ chất lượng và điều kiện chọn phương pháp |
| phien_ban_mo_hinh | STRING | Phiên bản L1 |

## du_phong_l1_chi_tieu

Khóa bổ sung gồm `ky, loai_ky, chi_tieu`.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| ky, loai_ky | STRING | Nhãn kỳ của mô hình và loại nam hoặc quy |
| chi_tieu | STRING | Tên báo cáo và mã dòng của mô hình |
| gia_tri | FLOAT64 | Đơn vị gốc của từng dòng trong mô hình L1 |
| la_du_phong | BOOL | TRUE nếu là số dự phóng |

## ky_thuat

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| gia, ma50, ma50_5p_truoc | FLOAT64 | Thị giá, trung bình 50 phiên hiện tại và cách 5 phiên |
| chieu | STRING | Tăng, Giảm hoặc Giảm · chưa có hỗ trợ |
| ho_tro_duoi, ho_tro_tren, khang_cu_duoi, khang_cu_tren | FLOAT64 | Hai mép của từng vùng, cùng thang với thị giá |
| muc_tieu_kt, cat_lo | FLOAT64 | Mục tiêu kỹ thuật và mức cảnh báo bán |
| can_cu | STRING | Căn cứ chọn mục tiêu |
| la_du_phong | BOOL | Dùng đường ngắn hơn hoặc mức dự phòng |

## dinh_gia

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| tinh_huong | STRING | T1 đến T4, KDP khi dùng nhánh định giá không dự phóng, NULL khi thiếu tình huống |
| phuong_phap | STRING | pe, pb, pb_roe, residual_income, pb_cong_bo_p50 hoặc sotp. NULL nếu chưa chọn được |
| boi_so_trung_vi, boi_so_ap_dung | FLOAT64 | Trung vị lịch sử và bội số thực dùng nếu có |
| co_so, gia_tri_co_ban | FLOAT64 | Cơ sở mỗi cổ phiếu và giá trị cơ bản |
| fa_du_phong | BOOL | Có dùng cách định giá dự phòng |
| ly_do | STRING | Lý do thay thế hoặc cảnh báo cần xem lại |

### Hai lớp trong dinh_gia và lich_su_dashboard

Các cột dưới đây cũng xuất hiện trong view `gia_muc_tieu_moi_nhat`. Chúng được tính sau khi chốt giá và không tham gia chọn phương pháp.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| boi_so_trung_vi_5n | FLOAT64 | Bội số trung vị 5 năm, lần |
| tang_truong_eps_toi | FLOAT64 | Tăng trưởng EPS 12 tháng tới, dạng thập phân |
| tang_truong_da_qua | FLOAT64 | Tăng trưởng bình quân 3 năm qua, dạng thập phân |
| pe_muc_tieu | FLOAT64 | P/E mục tiêu trên EPS bốn quý gần nhất, lần |
| eps_4_quy | FLOAT64 | EPS 12 tháng tới chia cho (1 + tăng trưởng tới), đồng/cổ phiếu |
| pe_du_phong | FLOAT64 | P/E trung vị chia cho (1 + tăng trưởng đã qua), lần |
| pb_hop_ly | FLOAT64 | P/B hợp lý quy từ P/B mục tiêu ngân hàng, lần |
| gia_tri_lop1 | FLOAT64 | P/E mục tiêu nhân EPS bốn quý hoặc P/B mục tiêu nhân BVPS, đồng/cổ phiếu |
| he_so_thuong_phat | FLOAT64 | 0,25 là thưởng 25%, −0,1 là phạt 10% |
| ly_do_thuong_phat | STRING | tang_truong_cao, nang_len_san hoặc loi_nhuan_giam. NULL khi hệ số bằng 0 |
| co_hai_lop | STRING | NULL khi tách được, KHONG_TACH_DUOC_FA khi thiếu căn cứ hoặc không khớp |

P/E mục tiêu bằng P/E dự phóng nhân (1 + tăng trưởng EPS 12 tháng tới). Với số dự phòng, hai tốc độ tăng trưởng bằng nhau. Khi bội số đã chốt ở bốn chữ số và không có thưởng phạt, dùng số đã chốt để tính P/E mục tiêu. Kiểm P/E mục tiêu nhân EPS bốn quý bằng lớp 1 và lớp 1 nhân (1 + hệ số thưởng phạt) bằng giá trị cơ bản. Sai số tối đa 0,01 đồng.

P/B để NULL ở năm cột từ `tang_truong_eps_toi` đến `pe_du_phong`. Hệ số thưởng phạt bằng 0. Ngân hàng dùng P/B mục tiêu gồm 75% trung vị và 25% P/B hợp lý theo ROE. Dashboard quy ngược P/B hợp lý bằng 4 lần P/B mục tiêu trừ 3 lần trung vị, theo bội số đã chốt. Ngoài ngân hàng, cột này để NULL.

Bất động sản thuộc nhóm lợi nhuận biến động mạnh. Dùng P/B trung vị nhân BVPS 12 tháng tới, ngày 08/12 ghép 25% năm nay và 75% năm sau. Nếu thiếu dự phóng hai năm, mô hình cấm công bố, BVPS vượt ba lần hoặc thấp hơn hiện tại quá 10%, dùng BVPS hiện tại và ghi `fa_du_phong` cùng lý do. Chứng khoán và bảo hiểm dùng BVPS hiện tại.

Thiếu căn cứ thì để NULL ở chín cột số và lý do thưởng phạt. Bảng giá mục tiêu ghi cờ trong `co`. MERGE cập nhật theo khóa. Bảng cũ giữ các cột ngừng dùng để bảo toàn dữ liệu. View chỉ xuất bộ cột mới. Nạp lại lịch sử và chạy lại các ngày cần chuyển đổi.

## gia_muc_tieu

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| gia, gia_tri_co_ban, muc_tieu_kt | FLOAT64 | Thị giá và hai đầu vào |
| trong_so_ta | FLOAT64 | Trọng số kỹ thuật thực dùng |
| gia_muc_tieu | FLOAT64 | Giá mục tiêu công bố: giá sau khi kết hợp hai đầu vào còn dùng được, làm tròn tới 100 đồng (từ 50 đồng làm tròn lên), cùng cách F2 |
| gia_muc_tieu_chinh_xac | FLOAT64 | Giá trước khi làm tròn, để đối chiếu |
| upside | FLOAT64 | Giá mục tiêu công bố chia thị giá trừ 1 |
| viec_chua_xac_nhan | ARRAY<STRING> | Các mục còn chờ xác nhận |
| co | ARRAY<STRING> | Cờ thiếu thành phần hoặc cảnh báo |

Ngày 08/12/2026, dashboard giữ giá PC1 và VIC, ghi `KHONG_DANH_GIA_TRONG_BAO_CAO` trong `co` và nêu lý do ở `ly_do`. CSV đối chiếu dùng tên `gia_tri_co_ban` và `muc_tieu_kt`. Các phần tử mảng trong CSV đối chiếu cách nhau bằng dấu gạch đứng.

Trong chế độ bao-cao, khi bị chặn, giá mục tiêu, trọng số và upside đều NULL. Giữ các thành phần tính được và ghi lý do ở `dinh_gia.ly_do`. Ví dụ ngày 08/12/2026, PC1 có giá trị cơ bản 26.527,83 đồng nhưng bị chặn vì sự kiện trọng yếu. VIC thiếu dữ liệu định giá từng phần.

## xac_nhan_thu_cong

Mỗi lần xác nhận là **một hồ sơ đầy đủ**. Khóa logic gồm `ma, hieu_luc_tu, xac_nhan_luc`. Gói chỉ đọc. Chọn bản có thời điểm xác nhận mới nhất đến hết ngày chốt theo giờ Việt Nam trong các bản còn hiệu lực, tính cả hai đầu mút. Trùng thời điểm mới nhất, thiếu người, sai định dạng hoặc có khóa ngoài danh sách thì báo lỗi mã. Bản mới thay toàn bộ bản trước. Lưu lại các phiên bản cũ để truy vết.

| Cột | Kiểu | Quy ước |
|---|---|---|
| ma | STRING | Mã viết hoa |
| hieu_luc_tu | DATE | Ngày bắt đầu |
| hieu_luc_den | DATE | NULL nếu chưa hết hạn |
| xac_nhan_luc | TIMESTAMP | Thời điểm thực sự xác nhận, bắt buộc có múi giờ khi dùng tệp |
| nguoi_xac_nhan | STRING | Định danh chịu trách nhiệm, bắt buộc |
| noi_dung | STRING | Một đối tượng JSON, dùng các khóa dưới đây |

| Khóa trong hồ sơ | Nội dung chuyển vào hệ thống |
|---|---|
| one_offs | Mảng điều chỉnh L1 gồm dòng `line`, kỳ `quarter`, số tiền có dấu `amount` bằng đồng và lý do `reason`. Dùng đúng tên dòng từng họ mô hình. |
| notes, ra_soat | Thuyết minh và khoản đã kiểm tra, dùng `ra_soat.khoan` hoặc `da_xac_minh` để đối chiếu lợi nhuận lõi theo quý. |
| scope_change | Mốc đổi phạm vi hợp nhất `since` như `Q1/2026`, các cờ `flag, material, uncertain`, mức tác động `impact` và giải trình `impact_note` nếu đã có. |
| legal_red_flag, qualitative | Cờ pháp lý dạng boolean và dữ kiện định tính. Trong `events`, sự kiện `severe=true` thuộc `legal, audit, trading` có thể chặn công bố. Ghi false không xóa sự kiện trong nguồn. |
| requires_sotp, stakes, sotp | Yêu cầu định giá từng phần dạng boolean. `stakes` là danh sách đơn vị gồm `ticker, public_date, pct, controlled` với tỷ lệ theo điểm phần trăm. `sotp` gồm `parent` (bảng cân đối riêng, `consolidated=false`, ngày kỳ, ngày công bố, BSA53/54/56/71/2 và `listed_book_bn`), `books` (vốn chủ cùng kỳ), `market` (vốn hóa đúng ngày). Số tiền tỷ đồng. Dùng đúng cấu trúc trong hàm `parent_book` và `sotp_valuation`. Từng khóa cung cấp thay trọn phần tương ứng. |
| confirmation, verified_actions | Chọn cơ sở cổ phiếu trước hoặc sau quyền bằng `pre` hoặc `post`. Danh sách quyền đã đối chiếu một năm gần nhất gồm `exright_date, public_date, method, exercise_ratio, issue_price`. Mảng rỗng nghĩa là xác nhận không có quyền trong kỳ. |
| dividend_policy, dividend_schedule | Chính sách dự phóng L1 gồm `shares, plans, paid_dps, events` (sự kiện gồm `ex, dps`). Có thể cung cấp trực tiếp `cash_dividend_per_share` và `shares_outstanding` cho L1 thay chính sách. Lịch chi trả 12 tháng gồm `payment_date, dps`, đơn vị đồng mỗi cổ phiếu. |
| sector_key, peers_extra | Mã ngành và mảng mã bổ sung khi dựng dữ liệu. Ảnh đầu vào đã dựng có sẵn danh sách so sánh, muốn thay danh sách cần dựng lại từ truy vấn. |
| catalyst | `code, text` phải khớp chất xúc tác hệ thống tìm được. Chỉ dẫn chứng sự kiện. Chương trình luôn dùng bội số ma trận. |
| qa, source_check | Kết quả kiểm tra `status, rounds` và đối chiếu nguồn `status, diffs`. Hệ thống quyết định cảnh báo hoặc chặn theo phiên bản luật. |

Thiếu mục nào thì giữ mặc định của hàm gốc, thêm `CHUA_XAC_NHAN_<TÊN_KHÓA>` vào `viec_chua_xac_nhan` của L1 và giá mục tiêu. Dữ liệu từng phần chỉ cần khi có yêu cầu. Không nhận giá mục tiêu, phương pháp hay bội số tự đặt. Giá và ngày của báo cáo chuyên viên chỉ phục vụ đối chiếu, không ghi đè kết quả. Tệp `--bo-sung` nhận mảng hồ sơ cùng cấu trúc, có thể dùng đối tượng JSON trực tiếp trong `noi_dung`.

```json
[{"ma":"AAA","hieu_luc_tu":"2026-12-08","hieu_luc_den":"2026-12-08","xac_nhan_luc":"2026-12-08T16:30:00+07:00","nguoi_xac_nhan":"MAU","noi_dung":{"one_offs":[],"legal_red_flag":false}}]
```

## Bảng đầu vào lưu theo ngày chốt

Gói Python dùng `anh_gia` để giữ giá đã điều chỉnh tại thời điểm tính. Bảng phân vùng theo `ngay_du_lieu`, tạo cụm theo `ma`, khóa logic gồm `ngay_du_lieu, ma, d`. Ngoài bốn cột chung ở đầu tài liệu, bảng có các cột sau.

| Cột | Kiểu | Ý nghĩa |
|---|---|---|
| d | DATE | Ngày giao dịch, không muộn hơn ngày chốt |
| o, h, l, c | FLOAT64 | Giá mở cửa, cao nhất, thấp nhất, đóng cửa đã điều chỉnh, **nghìn đồng** |
| truoc | FLOAT64 | Giá đóng cửa liền trước đã điều chỉnh, nghìn đồng |

Khi tính chỉ báo, nhân các mức giá trong bảng này với 1.000. Khi chạy bù, chỉ đọc bản lưu đúng ngày chốt.


## Khởi tạo và đọc ngày gần nhất

Trong dataset đã có, chạy `python -m acbs_dinh_gia tao-bang --bang-dich DU_AN.DATASET`. Lệnh tạo mười bảng nếu thiếu, nạp các khóa cấu hình mới và cập nhật định nghĩa view `gia_muc_tieu_moi_nhat`. Thêm `--chi-in` để xem lệnh ngoại tuyến. Chạy lại giữ nguyên dữ liệu và cấu hình hiện có. Lệnh dùng `ALTER TABLE … ADD COLUMN IF NOT EXISTS` để bổ sung các cột hai lớp còn thiếu vào hai bảng và thêm mảng việc chưa xác nhận vào bảng L1 và bảng giá mục tiêu. Các dòng cũ để NULL đến khi chạy hoặc nạp lại.

View lấy ngày lớn nhất của toàn bảng `gia_muc_tieu`, ghép thêm cột từ `dinh_gia` và `ky_thuat` theo ngày và mã. Mã chưa chạy ngày đó sẽ vắng mặt. Tra các ngày trước trong `gia_muc_tieu`.

Hai bảng cấu hình phục vụ tra cứu. Gói chỉ bổ sung khóa còn thiếu, vì vậy bảng cũ có thể khác bản đang chạy. Quy tắc thực thi nằm trong phiên bản mã và dữ liệu tham chiếu đã kiểm SHA-256. Tăng trưởng lợi nhuận dùng tối đa 5 năm, nhưng L1 hiện trả 3 năm thực tế. Cửa sổ bội số do `nam` quy định. Ngưỡng `phien_toi_thieu` là 250 phiên P/B dương trước ngày dữ liệu.

## Chế độ dashboard và bảng lich_su_dashboard

Mặc định dùng phương pháp đầu của hệ thống, bội số ma trận và cơ sở chưa làm tròn. Vượt trần công cụ có cờ VUOT_TRAN_CONG_CU. Giá trị ngoài khoảng 0,2–3 lần thị giá chuyển sang cơ sở công bố. Bỏ điều chỉnh thủ công ở lớp công bố. BCTC phải qua cả ngày cuối kỳ cộng 30 ngày, ngày công bố và ngày cập nhật hoặc tạo. Khi thiếu báo cáo năm, cộng bốn quý riêng lẻ của các bảng luồng, lấy số cuối quý IV của bảng cân đối và gắn NAM_GHEP_TU_QUY. Chưa đủ bốn quý thì bỏ các quý từ quý IV năm đó, dự phóng theo quý trước và gắn CHO_DU_SO_CA_NAM. Không thay dòng thiếu bằng 0. Giá mục tiêu dùng 60% FA và 40% TA, có một thành phần thì lấy thành phần đó.

Bảng riêng lưu 30.303 mốc theo chuẩn G213, khóa (ma, ngay_du_lieu, nguon), phân vùng theo ngày và tạo cụm theo mã. Lệnh nap-lich-su cập nhật theo khóa và giữ nguồn khác. Bảng này không ghi đè kết quả tính hằng ngày.

| Cột | Kiểu | Nội dung |
|---|---|---|
| ma, nguon | STRING | Mã và nguồn dashboard |
| ngay_du_lieu | DATE | Ngày chốt tuần |
| phuong_phap | STRING | Mã 1 là pe, 2 là pb, 3 là pb_cong_bo_p50 |
| boi_so | FLOAT64 | Bội số sử dụng, lần |
| fa_du_phong | BOOL | Có dùng cơ sở dự phòng |
| gia, co_so, fa, ta, gia_muc_tieu | FLOAT64 | Thị giá, cơ sở, giá trị cơ bản, kỹ thuật, mục tiêu bằng đồng. `gia_muc_tieu` đã làm tròn tới 100 đồng |
| gia_muc_tieu_chinh_xac | FLOAT64 | Giá mục tiêu trước khi làm tròn |
| cho_du_so_nam | INT64 | Năm chưa đủ số tại ngày chốt. NULL khi không phải chờ |
| ty_le_noi_muot | FLOAT64 | Giá trị cơ bản chia cho mức theo công thức, trong ba tuần đầu sau khi số về trễ. NULL ở các tuần khác. Khi có giá trị, `gia_tri_lop1` × (1 + `he_so_thuong_phat`) × `ty_le_noi_muot` bằng `fa` |

Mốc trống vẫn có khóa và các trường số NULL. Tệp nằm trong doi-chieu/dashboard. Lịch G194 trong bộ đối chiếu chỉ phục vụ phát lại nguồn cũ, không dùng khi chạy hằng ngày.

## Đọc và lưu tạm

Vốn chủ FIIN bằng RTD7 nhân RTD3. Cùng câu truy vấn lấy YEAR_REPORT và LENGTH_REPORT để đối chiếu đúng kỳ báo cáo. Khi thiếu kỳ tương ứng, chỉ dùng khoản đã xác nhận còn hiệu lực với cùng số cổ phiếu. Dừng cộng khi vốn điều lệ đã ghi nhận số cổ phiếu mới.

Mỗi ngày, chương trình đọc một lần 14 truy vấn chung và tách 8 truy vấn theo mã khi chạy cả rổ. Nếu không đọc trước được, chương trình thử lại theo mã. Các truy vấn còn lại phụ thuộc dữ liệu thực. Số byte trong nhật ký tính từ total_bytes_processed của các câu SQL, có đếm riêng câu thiếu thống kê. Lệnh tải bảng và đọc siêu dữ liệu qua API không phải câu SQL.

Khi phải bổ sung lịch sử bội số, dùng chuỗi tỷ số đã đọc trước khi giới hạn 500 phiên. Ưu tiên chuỗi bội số chính ở ngày trùng. Bộ mẫu phát lại có chuỗi bổ sung đã lưu của dashboard. Các phiên bổ sung trong kho trực tuyến có thể khác bộ mẫu.

Bộ nhớ đệm L1 chứa dữ liệu tài chính. Dùng thư mục riêng cho tài khoản chạy. Khóa phụ thuộc BCTC, mô hình, số cổ phiếu, cổ tức và tùy chọn dự phóng. Khi kho không ghi được, chương trình cảnh báo và dùng thư mục tạm. Chạy trên máy không có ổ bền vững sẽ không giữ kho qua lần khởi động sau.
