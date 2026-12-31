# FA, TA và dự phóng năm sau

**Bản 3.4.6 · 31/12/2026.** Đây là bản để IT triển khai. Công thức theo bản đang chạy trên nền tảng phân tích, xem [Đối chiếu với nền tảng và dashboard](#đối-chiếu-với-nền-tảng-và-dashboard).

## Bắt đầu nhanh

1. **Cài và tự kiểm** trên máy, không cần quyền Google Cloud. Kết quả phải là `khớp 117/117`.

   ```bash
   git clone https://github.com/LinusDo/dinh-gia-python.git && cd dinh-gia-python
   python3.12 -m venv .venv && source .venv/bin/activate
   python -m pip install ./python
   python -m acbs_dinh_gia kiem --tat-dem-l1 --song-song 4
   ```

2. **Tạo bảng đích** và **chạy thử một mã** với BigQuery, xem [Chạy với BigQuery](#chạy-với-bigquery).
3. **Chạy đủ 117 mã** cho ngày 08/12/2026, so với [chuan.csv](python/acbs_dinh_gia/mau/chuan.csv). Số có thể lệch ở mã mà FIIN đã sửa số liệu sau ngày đó.
4. **Đặt lịch hằng ngày** bằng Cloud Run Job, nhớ gắn [kho lưu trạng thái](#cloud-run-job-theo-lịch).

Ba việc IT cần chốt trước khi chạy thật: dự án và dataset đích, bucket lưu trạng thái, giờ chạy sau khi FIIN chốt dữ liệu trong ngày.

## Đầu ra

Gói trả một dòng cho mỗi mã và ngày dữ liệu trong bảng BigQuery `ket_qua` hoặc tệp `ket_qua.csv`.

| Cột | Nội dung |
|---|---|
| `ngay` | Ngày dữ liệu |
| `ma` | Mã cổ phiếu |
| `fa` | Giá trị cơ bản, đồng/cổ phiếu |
| `ta` | Mục tiêu kỹ thuật, đồng/cổ phiếu |
| `nam_du_phong` | Năm kế tiếp, ví dụ 2027 cho ngày 08/12/2026 |
| `lnst_me_du_phong` | Lợi nhuận sau thuế của công ty mẹ dự phóng cho năm đó, tỷ đồng |
| `trang_thai` | `ok` khi đủ số. Nếu thiếu, ưu tiên `thieu_fa`, `thieu_ta`, rồi `thieu_du_phong`. `loi_du_lieu` khi dữ liệu của mã thiếu hoặc sai đến mức không tính được. |

Số thiếu để trống trong CSV và ghi `NULL` trong BigQuery.

**Mã lỗi dữ liệu không dừng cả lô.** Ví dụ thiếu `organization.json`: dòng của mã đó có `trang_thai` = `loi_du_lieu`, `fa`, `ta`, `lnst_me_du_phong` để trống, `nam_du_phong` vẫn ghi. Log in `Lỗi dữ liệu <mã>: <lý do>`, các mã khác vẫn chạy. Cuối lô in `N/M mã lỗi dữ liệu: ...` và thoát mã 0 nếu còn ít nhất một mã tính được. Nếu mọi mã đều lỗi thì không ghi gì và thoát mã 1. Lỗi hệ thống vẫn dừng cả lô: không đọc được thư mục nguồn hay BigQuery, không ghi được đích, cấu hình sai.

Gói dùng công thức L1 v2.7.8 với các bản vá 01 (kèm khoá 01b), 02, 03b và 04, cộng cách công ty mẹ của L1 cho VIC và MSN (xem [Công ty mẹ](#công-ty-mẹ-vic-msn)), [bốn quy tắc chọn phương pháp](#ổn-định-phương-pháp-định-giá) và [trần P/B cho chín ngân hàng](#trần-pb-của-ngân-hàng). Từ 3.4.6 có thêm [năm luật chỉnh giả định](#năm-luật-chỉnh-giả-định) và [số dự phóng của báo cáo ACBS](#số-dự-phóng-của-báo-cáo-acbs) cho bốn ngân hàng. Phần dự phóng nằm trong [du_phong](python/acbs_dinh_gia/du_phong), cấu hình ngành nằm trong [cau_hinh](python/acbs_dinh_gia/du_phong/cau_hinh). Chứng khoán và bảo hiểm vẫn có thể có FA và TA khi thiếu dự phóng. Những gì L1 có mà gói không có hoặc làm khác được liệt kê ở [Khác biệt với L1](#khác-biệt-với-l1-v278).

## Cấu trúc mã

Mỗi tệp Python mở đầu bằng một đoạn ngắn nói nhận gì, trả gì và đơn vị. Đường đi của một mã như sau.

| Bước | Tệp | Việc |
|---|---|---|
| 1 | `__main__.py`, `tac_vu.py`, `nguon.py` | Đọc lệnh, lấy dữ liệu từ CSV hoặc FIIN, chạy song song theo mã |
| 2 | `loi/luong.py` | Gọi TA, dự phóng L1 và FA cho một mã |
| 3 | `du_phong/` | Bảng dự phóng năm và quý. Thứ tự: `du_lieu` → `bat_thuong` → `nam`, `quy`, `luat_du_phong` → `tinh_ky`, `nguon_tien` → `noi_ky`, `bang`. Ngân hàng có số của báo cáo ACBS thì thêm `bao_cao_acbs`, mã công ty mẹ đang bật thì thêm `cong_ty_me` |
| 4 | `loi/co_phieu.py`, `loi/dinh_gia.py`, `loi/on_dinh.py`, `loi/luat_chon_pp.py` | EPS, BVPS, phân vị bội số và FA theo P/E hoặc P/B |
| 5 | `loi/so_sach.py`, `loi/fa_thay_the.py` | FA theo sổ sách cho bất động sản, chứng khoán, bảo hiểm; FA thay thế khi không dùng được dự phóng |
| 6 | `loi/ky_thuat.py` | TA theo vùng hỗ trợ, kháng cự |
| 7 | `dich.py`, `trang_thai.py` | Ghi bảy cột ra CSV hoặc BigQuery, sau đó lưu trạng thái theo mã |

Trong `du_phong/tinh_ky.py`, mỗi kỳ của doanh nghiệp chạy lần lượt: doanh thu và lãi lỗ, vốn chủ, tài sản cố định, vốn lưu động, dòng tiền kinh doanh và đầu tư, **nguồn tiền**, dòng tiền cuối kỳ. Ngân hàng có nhánh riêng.

**Nguồn tiền** (vá 01) nằm gọn trong [nguon_tien.py](python/acbs_dinh_gia/du_phong/nguon_tien.py): nhận `DauVao`, trả `KetQua`. Khoá `funding.method` trong `nonfinancial.json` chọn cách. Ngân hàng không đọc khoá này. Tên sai thì doanh nghiệp báo `SaiCauHinh` kèm các tên hợp lệ và dừng cả lô.

**Mặc định `vay_truoc`** (từ 3.2.0, khoá 01b của L1). Khi một kỳ thiếu tiền, mô hình xử lý theo thứ tự sau và dừng ở bước nào đủ thì thôi:

1. Bán đầu tư tài chính ngắn hạn, tối đa bằng phần thiếu so với tiền tối thiểu.
2. Vay, miễn sao nợ không vượt trần nợ/tổng tài sản của mã (lấy từ lịch sử), đến khi đủ tiền tối thiểu.
3. Nếu tiền vẫn âm thì giảm cổ tức. Tiền giữ lại làm tổng tài sản tăng nên trần cũng nới ra: vay thêm phần nới đó.
4. Nếu tiền vẫn âm thì giãn chi đầu tư, nhưng không xuống dưới khấu hao của kỳ. Kỳ không có khấu hao thì không dưới mức chi thấp nhất 8 quý gần nhất. Không có cả hai thì không giãn.
5. Nếu tiền vẫn âm thì vay vượt trần cho tiền về 0.

Kỳ không phải vay mà cuối năm còn dư tiền thì trả bớt nợ mô hình đã tự vay, ngắn hạn trước. Công ty đang trả nợ đều thì trước bước 1 mô hình trả bớt nợ có sẵn theo đà đó, xem luật `tra_no_theo_da` ở [Năm luật chỉnh giả định](#năm-luật-chỉnh-giả-định). Bước 3–5 chỉ để tiền không âm. Phần còn thiếu so với tiền tối thiểu không làm cắt chi, chỉ tính vào thiếu vốn. Ba điểm khác cách cũ:

- **Trần nợ** đo trên tổng tài sản cuối kỳ, sau khi vay và trả.
- **Thiếu vốn** = phần thiếu so với tiền tối thiểu + phần nợ cuối kỳ vượt trần. Tổng dưới 1 triệu đồng coi là 0. Thiếu vốn trên 10% tổng tài sản thì mã không đủ điều kiện công bố, như trước.
- **Lãi mất đi.** Từ kỳ sau khi bán đầu tư ngắn hạn, doanh thu tài chính bị trừ: lũy kế đã bán × lợi suất × số ngày / 365, không quá doanh thu tài chính của kỳ. Lợi suất = mức doanh thu tài chính năm / (tiền + đầu tư ngắn hạn) bình quân 5 cuối quý gần nhất, chặn trong 0–7%. Không tính được thì dùng 5%.

`vay_truoc` không lùi về tính lại các quý trước, vì tiền không bao giờ âm.

**Cách cũ `cut_defer_borrow`** (đến 3.1.x) vẫn chọn được bằng `"method": "cut_defer_borrow"`: thiếu tiền thì cắt cổ tức, giãn chi đầu tư (có thể về 0), rồi vay trong trần. Quý IV còn âm tiền thì giữ lại thêm ở các quý trước cùng năm và tính lại một lần.

Muốn thêm cách mới, viết hai hàm rồi thêm cặp vào `CACH`: hàm một kỳ `(DauVao) -> KetQua` và hàm tính lại `(periods, cols, nguong_tien) -> list | None` (ba đối số, trả None nếu không cần tính lại). Cách cần số lịch sử hay trừ lãi như `vay_truoc` thì dùng `Cach` bốn phần tử, xem chú thích đầu `nguon_tien.py`. Ví dụ sau giữ nguyên cổ tức, thiếu tiền thì giãn chi đầu tư rồi vay. Bài `test_vi_du_cach_moi` chạy đúng đoạn này.

```python
from dataclasses import replace
from acbs_dinh_gia.du_phong import nguon_tien

def giu_co_tuc(d):
    # Không cắt cổ tức. Thiếu tiền thì giãn chi đầu tư rồi vay.
    return nguon_tien.giam_chi_roi_vay(replace(d, co_tuc_dinh_chi=0.0))

def khong_tinh_lai(periods, cols, nguong_tien):
    return None

nguon_tien.CACH["keep_dividend"] = (giu_co_tuc, khong_tinh_lai)
```

Rồi đặt `"method": "keep_dividend"` trong khoá `funding`. Khi chạy thật, viết hai hàm ngay trong `nguon_tien.py` và thêm vào dòng `CACH` ở cuối tệp, vì tiến trình con chỉ thấy những gì có trong tệp. Đổi cách sẽ đổi số, nên phải chụp mốc mới.

Ngưỡng nghiệp vụ nằm trong tệp cấu hình.

| Khoá | Tệp | Ý nghĩa |
|---|---|---|
| `funding.rerun_if_q4_cash_below` | `du_phong/cau_hinh/nonfinancial.json` | Tiền quý IV dưới mức này (đồng) thì tính lại một lần |
| `funding.publish_block_gap_to_assets` | như trên | Phần thiếu vốn vượt tỷ lệ này của tổng tài sản thì không đủ điều kiện công bố |
| `funding.method` | như trên | Cách xử lý thiếu tiền: `vay_truoc` (mặc định) hoặc `cut_defer_borrow` |

Tham số của `vay_truoc` nằm trong `funding.vay_truoc` của `nonfinancial.json`. Khoá `ghi_chu` cạnh đó giải thích từng tham số.

| Khoá | Giá trị | Ý nghĩa |
|---|---:|---|
| `yield_floor` | 0 | Sàn lợi suất năm dùng tính lãi mất đi sau khi bán đầu tư ngắn hạn |
| `yield_cap` | 0,07 | Trần lợi suất. Phần doanh thu tài chính cao hơn mức này thường là lãi tỷ giá, cổ tức, thanh lý, không mất đi khi bán |
| `yield_default` | 0,05 | Lợi suất khi không tính được từ lịch sử. Ước lượng lãi tiền gửi 6–12 tháng, chưa đối chiếu nguồn công bố |
| `yield_base_quarters` | 5 | Số cuối quý gần nhất lấy bình quân tiền + đầu tư ngắn hạn, làm mẫu số của lợi suất |
| `capex_floor_quarters` | 8 | Số quý gần nhất tìm mức chi đầu tư dương thấp nhất mỗi ngày, làm sàn giãn chi khi khấu hao bằng 0 |
| `capex_floor_years` | 3 | Không có số quý thì tìm trong số năm gần nhất này |
| `gap_ignore_below` | 1.000.000 | Thiếu vốn dưới mức này (đồng) coi là 0, để bỏ phần dư số học |
| `one_off.auto` | `nonfinancial.json`, `bank.json` | Bật hoặc tắt tự nhận diện khoản bất thường, cho cả năm hiện tại lẫn các năm lịch sử. Ngân hàng đang tắt |
| `one_off.lines.*.revert_tolerance_share`, `revert_tolerance_cap` | `nonfinancial.json` | Dung sai khi xét quý sau đã hồi về: tỷ lệ của trung vị, trần bằng đồng |
| `P.beta_min`, `P.beta_max` | `loi/tham_so.json` | Beta ngoài khoảng này thì dùng 1 khi tính chi phí vốn |
| `P.eps_tang_min`, `P.eps_tang_max`, `P.lnst_doi_max` | như trên | Ngưỡng coi lợi nhuận là biến động (tình huống T3) |
| `P.trong_so_noi_tai`, `P.tang_roe_day_nang` | như trên | Tỷ trọng bội số nội tại và mức ROE tăng để nâng hết bội số ngân hàng |
| `bv_fiin.*` | như trên | Ngưỡng nhận diện FIIN cộng thừa hoặc quên cộng tiền phát hành |

## Ổn định phương pháp định giá

Khoá `update_thuat_toan.bat` trong [tham_so.json](python/acbs_dinh_gia/loi/tham_so.json) mặc định bật. Đặt thành `false` để tính như 3.3.0 và bỏ qua tệp trạng thái. Mỗi điểm có khoá `bat` riêng. Luật nằm trong [luat_chon_pp.py](python/acbs_dinh_gia/loi/luat_chon_pp.py), ngưỡng mặc định ở `MAC_DINH` của tệp này. Đây là luật đang dùng trên dashboard.

| Khoá con | Khi bật |
|---|---|
| `doi_nhieu` | Dùng P/B khi tín hiệu gốc đổi ít nhất hai lần trong tám quý và độ lệch chuẩn log(P/E) lớn hơn hoặc bằng độ lệch chuẩn log(P/B). Dùng phiên cuối tháng đến cuối quý BCTC, tối đa 60 tháng, cần ít nhất 24 tháng cho mỗi bội số. Chỉ tính P/E dương dưới 200. Lần đầu chạy được trong năm mới, bỏ khoá nếu tám quý không đổi hoặc điều kiện dao động không còn đạt. |
| `loi_nhuan_lech` | Dùng P/B khi ROE bốn quý bằng hoặc dưới 75% hay bằng hoặc trên 150% bình quân 20 quý. Cần ít nhất tám điểm và bình quân dương. Hết điều kiện thì ngừng áp dụng ngay. |
| `thuong_pe` | Khi được nâng P/E, EPS 12 tháng tới tăng đến 10% thì giữ mức thấp, từ 30% dùng mức cao. Ở giữa, nội suy tuyến tính giữa hai mức cũ. |
| `giu_gia_tri` | Chỉ khi thiếu số liệu để dự phóng, giữ FA và phương pháp của lần đủ dự phóng gần nhất cách 1–28 ngày theo lịch. FA phải trong khoảng 0,2–3 lần thị giá, các khoá con phải như cũ và số cổ phiếu lệch tối đa 1%. LNST mẹ vẫn để trống. |

Ngân hàng, chứng khoán, bảo hiểm, bất động sản đã dùng P/B và các mã trong `bo_qua` (VIC, MSN, PNJ) không áp dụng bốn điểm này. Hai điểm đầu chỉ chọn P/B nếu tính được P/B. ROE dùng LNST mẹ bốn quý chia vốn chủ mẹ bình quân đầu và cuối kỳ. Khi tệp quý của IT thiếu cột LNST mẹ, gói lấy ISA22 từ báo cáo đã lọc theo ngày.

Nếu thay đổi phương pháp hoặc bội số làm FA vượt giới hạn, gói thử lại cách tính cũ rồi mới dùng FA thay thế. Lỗi kiểm tra bảng cân đối, thiếu lịch sử bội số và FA vượt giới hạn đều không phải lý do giữ FA cũ. Lần giữ lại hay dùng FA thay thế không gia hạn 28 ngày.

### Cập nhật tín hiệu và FA hằng ngày

Chạy các ngày theo thứ tự với cùng một tệp `--trang-thai` trên ổ lưu trữ bền vững. Ví dụ với đầu vào CSV trong các thư mục ngày của `dau_vao` và đầu ra trong `ket_qua`.

```bash
python -m acbs_dinh_gia chay --ngay 2026-12-08 --nguon csv --dich csv --trang-thai so/trang_thai.json
python -m acbs_dinh_gia chay --ngay 2026-12-09 --nguon csv --dich csv --trang-thai so/trang_thai.json
```

- Lần đầu, gói đọc [lịch sử 117 mã đến 08/12/2026](python/acbs_dinh_gia/loi/lich-su-tin-hieu.json). Mã thiếu lịch sử bỏ qua điểm 1 và bắt đầu ghi từ tín hiệu gốc đầu tiên. Không dùng lịch sử có ngày sau ngày tính.
- Với mỗi quý BCTC mới, gói ghi tín hiệu đầu tiên trước khi áp dụng luật (1 là P/E, 2 là P/B). Nếu tín hiệu đổi, gói nối số quý bằng năm × 4 + quý vào `doi`. Chạy lại cùng quý không đếm thêm. Mỗi mã có phần `tin_hieu` và phần `du_phong` riêng. Gói chỉ lưu lần có đủ dự phóng gần nhất, không lưu toàn bộ chuỗi FA theo ngày.
- Khi ghi BigQuery, mặc định dùng `~/.acbs_dinh_gia/DU_AN.DATASET.json` theo đích. Khi ghi CSV, cần chỉ định `--trang-thai` để lưu và dùng lại giữa các lần chạy. Nếu bỏ cờ này khi ghi CSV, gói chỉ dùng lịch sử đóng kèm. Lệnh `kiem` luôn độc lập với tệp trạng thái.
- Tiến trình chính gộp kết quả của các tiến trình con rồi thay tệp sau khi ghi đích thành công. Chạy riêng một mã vẫn giữ các mã khác. Mỗi tệp chỉ nên có một lô ghi tại một thời điểm. Dùng tệp riêng khi chạy lại dữ liệu quá khứ. Trên Cloud Run, đặt `KHO_TRANG_THAI` để giữ dữ liệu qua các lần tạo máy mới.

## Năm luật chỉnh giả định

Từ 3.4.6, năm luật sửa giả định quý mặc định của L1 ở những dòng hay lệch, cùng cách với nền tảng phân tích. Luật chỉ đọc BCTC của chính mã đến quý công bố mới nhất, không có số khai tay theo mã. Mã nằm trong [luat_du_phong.py](python/acbs_dinh_gia/du_phong/luat_du_phong.py), khoá `bat` và ngưỡng của từng luật nằm trong [luat_du_phong.json](python/acbs_dinh_gia/du_phong/cau_hinh/luat_du_phong.json).

| Khoá (tên trên nền tảng) | Áp dụng cho | Khi bật | Giữ số L1 khi |
|---|---|---|---|
| `co_dong_thieu_so` (`cdts`) | Ngân hàng | Tỷ lệ LNST của cổ đông thiểu số = tổng bốn quý gần nhất / tổng LNST bốn quý | Thiếu quý, bốn quý lỗ, tỷ lệ ngoài 0–50% |
| `thu_dich_vu` (`phi`) | Ngân hàng | Thu dịch vụ / dư nợ đi dần từ quý gần nhất về mức L1, mỗi quý đi nửa đoạn còn lại | Dưới năm quý, hoặc hai quý gần nhất vừa gấp từ hai lần bốn quý trước đó (STB) |
| `du_phong_quy_4` (`dp4`) | Ngân hàng | Quý tới là quý IV, nợ nhóm 2–5 vừa tăng trên 5% trong một quý mà L1 cho chi phí tín dụng thấp hơn quý gần nhất trên 10%: lấy điểm giữa số L1 và quý gần nhất | Thiếu nhóm nợ của một trong hai quý |
| `von_luu_dong` (`vld`) | Phi tài chính, trừ bất động sản | Phải thu, tồn kho, phải trả bám doanh thu, giá vốn của bốn quý thay vì của riêng quý đó | Thiếu bốn quý liền nhau, doanh thu hay giá vốn không dương |
| `tra_no_theo_da` (`no1`) | Phi tài chính, gồm bất động sản | Nợ vay giảm ít nhất 6 trong 8 quý, bình quân không quá 5% mỗi quý: giữ đà trả nợ, chỉ dùng phần tiền trên mức tối thiểu | Thiếu một trong chín số dư quý, nợ không giảm đều |

Nền tảng còn ba luật khác đang tắt (`nim`, `bg1`, `phn`), gói không đưa vào.

**Dữ liệu mới.** `du_phong_quy_4` cần nợ nhóm 2–5 (`NOB41`–`NOB44`) trong bảng thuyết minh ngân hàng `STX_FSC_NOTEBANK`. Lệnh BigQuery tự lấy bảng này cho ngân hàng, lọc theo ngày công bố như các báo cáo khác, thêm một truy vấn cho mỗi ngân hàng và không cần quyền mới. Không lấy được bảng thì gói ghi log cảnh báo và giữ số L1. Nguồn CSV đọc tệp `<mã>_notes.csv`, thiếu tệp cũng không lỗi. Mẫu đóng kèm đã có đủ 18 ngân hàng.

**Tắt.** Đặt `bat` của luật thành `false`. Tắt cả năm và đặt `bat` trong `bao_cao_acbs.json` thành `false` thì bảng dự phóng, FA, TA trùng bản 3.4.5 từng ô.

Trên mẫu 08/12/2026, riêng năm luật làm 60 mã đổi FA, nhiều nhất HHV +2,2%, REE +2,1%, HSG +2,1%, SBT −1,9%.

## Số dự phóng của báo cáo ACBS

Bốn ngân hàng dùng thẳng số dự phóng trong báo cáo ACBS đã phát hành: VPB (21/10/2026), TCB (23/10/2026), VIB (03/11/2026), MBB (19/11/2026). Số nằm trong [bao_cao_acbs.json](python/acbs_dinh_gia/du_phong/cau_hinh/bao_cao_acbs.json), kèm ngày và đường dẫn báo cáo. Ngân hàng khác, kể cả STB, dự phóng bằng L1.

| Dòng | Ý nghĩa | Đơn vị |
|---|---|---|
| `tin_dung` | Tăng trưởng dư nợ cho vay cả năm | % |
| `nim` | Thu nhập lãi thuần / tài sản sinh lãi bình quân | % |
| `cir` | Chi phí hoạt động / tổng thu nhập | % |
| `du_phong` | Chi phí dự phòng cả năm, số dương | tỷ đồng |
| `thu_dich_vu` | Lãi thuần từ dịch vụ cả năm | tỷ đồng |

Mô hình coi mỗi số là mục tiêu cả năm. Phần chênh so với các quý đã công bố dồn vào các quý còn lại. NIM, dự phòng và thu dịch vụ là kết quả nên gói quy ngược ra giả định rồi chạy lại ba lượt cho khớp ([bao_cao_acbs.py](python/acbs_dinh_gia/du_phong/bao_cao_acbs.py)). Thu ngoài lãi khác và thuế vẫn do L1 tính, nên lợi nhuận có thể lệch báo cáo vài phần trăm. Sau năm cuối của báo cáo, năm dòng này giữ mức của báo cáo thêm một năm rồi nhạt dần về mặc định của L1, cùng trọng số với bước nối năm của mô hình.

**Tự hết hạn, không cần xoá tay:**

- Chỉ dùng từ ngày báo cáo trở đi. Chạy lại ngày quá khứ không lấy số của báo cáo ra sau.
- Quá 365 ngày (`han_ngay`) thì mã về lại L1, log cảnh báo `Số báo cáo ACBS <mã>: báo cáo <ngày> đã quá 365 ngày`.
- Năm đã công bố đủ bốn quý thì thôi dùng số của năm đó.
- Có báo cáo mới thì từng năm lấy số của báo cáo mới nhất.
- Quy đổi lỗi thì mã về lại L1, log ghi lý do.

**Thêm báo cáo mới, khoảng mỗi quý một lần:**

1. Mở `bao_cao_acbs.json`, thêm một mục vào danh sách của mã và giữ nguyên mục cũ. Mã chưa có thì thêm khoá mới.

   ```json
   {
     "ngay": "2027-01-28",
     "nguon": "Báo cáo cập nhật VPB của ACBS, ngày 28/01/2027",
     "url": "https://acbs.com.vn/...",
     "du_phong": {
       "2027": {"tin_dung": 30, "nim": 5.2, "cir": 21, "du_phong": 35000, "thu_dich_vu": 12500}
     }
   }
   ```

2. Mỗi năm phải chép đủ năm dòng. Chép lẻ một dòng thì lợi nhuận lệch một chiều, nên thiếu dòng, sai ngày hay nhầm đơn vị thì gói báo `SaiCauHinh` kèm mã, ngày, năm và dừng cả lô.
3. Kiểm số đang có hiệu lực ở một ngày:

   ```bash
   python -c "from acbs_dinh_gia.du_phong.bao_cao_acbs import con_han; print(con_han('VPB', '2027-01-29'))"
   ```

4. Chạy `kiem`. Báo cáo phát hành sau 08/12/2026 không làm đổi mẫu, kết quả vẫn phải là `khớp 117/117`.
5. Dựng lại image rồi triển khai, vì tệp cấu hình nằm trong image.

Trên mẫu 08/12/2026, so với bản 3.4.5 (gồm cả năm luật):

| Mã | LNST mẹ 2027, tỷ đồng | FA, đồng/cổ phiếu |
|---|---|---|
| VPB | 33.698 → 41.137 | 27.848 → 29.874 |
| MBB | 41.162 → 38.407 | 26.738 → 26.497 |
| TCB | 34.283 → 34.017 | 25.905 → 25.921 |
| VIB | 9.895 → 9.647 | 23.277 → 23.065 |

## Trần P/B của ngân hàng

Áp dụng cho STB, TCB, MBB, VCB, CTG, VIB, BID, VPB, HDB. Khoá `update_thuat_toan.ngan_hang_tran_roe` trong [tham_so.json](python/acbs_dinh_gia/loi/tham_so.json) bật tắt luật và giữ danh sách mã.

- **Luật:** P/B mục tiêu lấy mức thấp hơn giữa P/B tính theo cách chung và ROE 12 tháng tới chia chi phí vốn. Đây là mức trần, không thay cách tính chung.
- **Chi phí vốn của trần** = `rf` + beta × `erp` trong `tham_so.json`. Beta là bình quân `RATIO_TTM_DAILY.RTD35` của 5 phiên gần nhất tính cả ngày chốt. Không dùng beta một phiên, vì chỉ số này lặp theo ngày trong tuần (VCB dao động 0,74–0,95) và làm FA nhảy.
- **Thiếu dữ liệu:** chỉ có một phiên thì vẫn tính và ghi log `BETA_TRAN_PB_1P`. Không có beta thì bỏ trần và ghi `THIEU_BETA_TRAN_PB`. Bảy cột đầu ra không đổi, nên IT cần theo dõi hai mã log này.
- Ngày 08/12/2026, trần có tác dụng ở ba mã: VCB 1,5603 lần, BID 1,3697 lần, STB 1,2215 lần.

## Phần cộng riêng (STB)

Một khoản thu hồi nợ của STB đã trích lập đủ nên chưa nằm trong vốn chủ, định giá bằng P/B sẽ bỏ sót. Gói cộng thẳng **12.374 đồng một cổ phiếu** vào FA của STB, không nhân bội số. Đây là phần lợi nhuận có thể thu về từ khoản nợ được bảo đảm bằng 32,1% cổ phần STB, theo [báo cáo ACBS ngày 21/11/2025](https://acbs.com.vn/acbsmedia/2025/11/STB_cap-nhat_ACBS_21.11.2025-VN-1.pdf).

- **Cấu hình:** khối `cong_rieng` trong [tham_so.json](python/acbs_dinh_gia/loi/tham_so.json). Mã nằm trong [cong_rieng.py](python/acbs_dinh_gia/loi/cong_rieng.py). Mã không khai thì không đổi.
- **Thời hạn:** áp dụng từ ngày 21/11/2025. Khi STB thu xong khoản nợ hoặc khoản này đã vào vốn chủ, điền `den_ngay` hoặc đặt `bat` là `false`.
- **Số cổ phiếu đổi:** tổng giá trị khoản thu hồi giữ nguyên, nên số đồng mỗi cổ phiếu tính lại khi số cổ phiếu lệch quá 0,1% so với `so_cp_goc`.
- Trần P/B ở mục trên tính trước, phần cộng này tính sau cùng. TA và LNST mẹ năm sau không đổi.
- Ngày 08/12/2026: FA của STB là 59.156 đồng, gồm 46.782 đồng theo P/B và 12.374 đồng cộng riêng.

## Công ty mẹ (VIC, MSN)

VIC và MSN có công ty con niêm yết chiếm phần lớn lợi nhuận. Dự phóng thẳng trên BCTC hợp nhất không tách được các mảng có biên khác nhau, nên gói dùng cách công ty mẹ của L1 v2.7.8 (`quick_model/holding.py`, holding v1.0), cùng cách với nền tảng phân tích. Mã nằm trong [cong_ty_me.py](python/acbs_dinh_gia/du_phong/cong_ty_me.py), cấu hình trong [holdings.json](python/acbs_dinh_gia/du_phong/cau_hinh/holdings.json).

| Mã | Công ty con, tỷ lệ sở hữu | Khoá `bat` |
|---|---|---|
| VIC | VHM 71,68%, VPL 81,68%, VEF 83,32%, VNB 65,33% (theo L1) | Bật |
| MSN | MCH 74,9%, MML 75,62%, MSR 87,37% | Bật |
| GEX | GEE 75,96%, VGC 35,25% | Tắt, vì backtest cho LNST kém hơn cách trực tiếp |

Cách tính, theo từng quý và từng dòng kết quả kinh doanh:

1. Mỗi công ty con chạy L1 của gói trên BCTC của chính nó, không có chính sách cổ tức.
2. Phần của công ty con: các dòng lấy đủ 100%. LNST mẹ lấy theo tỷ lệ × LNST mẹ của công ty con. LNST cổ đông không kiểm soát = KKS của công ty con + (1 − tỷ lệ) × LNST mẹ của công ty con.
3. Phần còn lại = công ty mẹ − tổng phần của công ty con, tính trên 8 quý thực tế gần nhất. Dự phóng phần còn lại bằng bình quân 8 quý đó, không tăng trưởng.
4. Quý dự phóng = tổng phần công ty con + phần còn lại. Năm có quý = cộng bốn quý (quý đã công bố lấy số thực tế). Năm khác = tổng năm của công ty con + 4 × phần còn lại.
5. Bảng cân đối, dòng tiền và mọi dòng không thuộc kết quả kinh doanh ở các kỳ dự phóng để trống. Mã không đủ điều kiện công bố. Kỳ thực tế giữ nguyên.

**Chốt chặn.** Từ năm đầu mà |LNST mẹ dự phóng| của một công ty con vượt 5 lần quy mô năm lớn nhất trong lịch sử của nó (lớn nhất của doanh thu, |LNTT|, |LNST mẹ|), mọi dòng của các năm đó để trống. Nếu chuyện này xảy ra ngay trong hai năm dự phóng đầu thì cả mã lùi về cách trực tiếp. Trên mẫu 08/12/2026, VEF vỡ từ 2029 nên VIC 2029–2030 để trống. Năm sau (2027) vẫn có số.

**Lùi về cách trực tiếp** khi thiếu BCTC, thiếu quý trong cửa sổ 8 quý, lệch quý công bố mới nhất hay mô hình của một công ty con không chạy được. L1 để công ty con thiếu số trong phần còn lại, còn gói lùi về cả mã. Log in `Công ty mẹ VIC: lùi về dự phóng trực tiếp vì <lý do>`. Khi áp dụng được, log in mức INFO `Công ty mẹ VIC: cộng VHM 71,68%, …`. Bảng dự phóng có khối `cong_ty_me` ghi `ap_dung`, `ly_do`, `cat_tu`, `vo` và danh sách công ty con.

**FA.** Bảng không có vốn chủ dự phóng, nên BVPS 12 tháng tới = BVPS hiện tại + EPS 12 tháng tới − cổ tức tiền mỗi cổ phiếu (khoá `bvps_12t` = `cong_lai_giu_lai`). BVPS hiện tại = vốn chủ công ty mẹ quý thực tế cuối, cộng vốn góp mới nếu có, chia số cổ phiếu. `hien_tai` thì chỉ dùng BVPS hiện tại. VIC là bất động sản nên giữ nhánh hiện nay: P/B × BVPS hiện tại, FA không đổi. EPS vẫn tính từ LNST mẹ mới.

**Dữ liệu.** Lệnh BigQuery tự lấy BCTC công ty con của mã đang bật vào cùng thư mục, kể cả mã không nằm trong danh mục chạy (VEF, VNB, MML, MSR). Không cần quyền mới. Tắt khoá thì không lấy. Bộ nhớ đệm băm cả BCTC công ty con. Mẫu ngoại tuyến có sẵn BCTC công ty con trong thư mục của VIC và MSN.

**Đổi tỷ lệ hay thêm mã.** Sửa `holdings.json`, chạy `kiem`, cập nhật `chuan.csv` và chụp mốc mới. Thêm mã mới cần có BCTC công ty con trong mẫu.

## Khác biệt với L1 v2.7.8

Gói chỉ xuất FA, TA và LNST mẹ năm sau, nên bỏ các phần L1 dành cho chuyên viên. Ngày 08/12/2026, bảng năm và quý của cả 100 mã có dự phóng (kể cả VIC, MSN) trùng từng ô, sai số 1 đồng, với L1 v2.7.8 của nền tảng phân tích khi bật cùng bản vá, cùng năm luật và cùng số báo cáo ACBS. Mỗi luật bật riêng cũng trùng.

| Phần của L1 | Gói | Chủ đích hay sót | Ảnh hưởng số |
|---|---|---|---|
| Công ty mẹ: `holding.py`, `config/holdings.json` | Có từ 3.3.0. Khác L1: thiếu công ty con thì lùi về cả mã, thêm MSN và GEX (tắt), chốt chặn công ty con vỡ | Chủ đích | Không đổi trên mẫu 08/12/2026 |
| Bản vá 01 (kèm 01b), 02, 03b, 04 | Gộp thẳng vào mã. Bỏ 03a | Chủ đích | Là cấu hình chuẩn |
| `explain.py`, `editing.py`, API, công cụ kịch bản | Không có | Chủ đích | Không đổi |
| Khối `ratios`, `presentation.py` | Không xuất tỷ số. FA tự tính ROE | Chủ đích | Không đổi |
| `engine/validation.py`, `rules.py`: danh sách issue, `status` (`usable`, `funding_gap_minor`…) | Chỉ còn `publishable` và `loss`. Lỗi chặn thành `ThieuDuLieu` | Chủ đích | Không đổi |
| Ghi đè giả định (`overrides`), số năm 1–10 | Không nhận ghi đè từ dòng lệnh, số năm cố định 5. Ghi đè chỉ dùng cho đổi phạm vi hợp nhất và số báo cáo ACBS | Chủ đích | Không đổi |
| Danh mục phương pháp L2, L3 và giả định L2 trong cấu hình | Không có | Chủ đích, chỉ chuyên viên dùng | Không đổi |
| Mẫu ngành construction, manufacturing, retail, `survey.json` | Không có | Chủ đích: L1 luôn dùng mẫu trùng tên nhóm | Không đổi |
| Xác nhận hay bỏ qua khoản một lần (vá 04), ghi chú ONE-02/03 | Chỉ tự nhận diện | Chủ đích: gói không nhận quyết định tay | Không đổi khi không có quyết định tay |
| Năm luật chỉnh giả định, chèn sau bước giả định quý của L1 | Viết thẳng vào `luat_du_phong.py`, mỗi luật một khoá. Ba luật nền tảng đang tắt thì không có | Chủ đích | Không đổi |
| Số dự phóng của báo cáo ACBS, truyền vào L1 qua `overrides` | Đọc từ `bao_cao_acbs.json`. Thiếu dòng thì dừng cả lô | Chủ đích | Không đổi |
| Bảng thuyết minh ngân hàng, công ty | Chỉ nạp nợ nhóm 2–5 của ngân hàng, cho luật `du_phong_quy_4` | Chủ đích | Không đổi: các dòng khác L1 không dùng |
| Khối `funding_actions`, `cash_dividend_amounts` của vá 01 | Không có | Chủ đích | Không đổi |
| Nối năm và giải mục tiêu: nhánh `run_rate`, `days`, `flow_growth`, `amount` | Chỉ giữ nhánh đang chạy | Chủ đích | Không đổi hiện nay. Nếu L1 đổi cấu hình sang các nhánh này thì gói lệch mà không báo |
| Đổi phạm vi hợp nhất (của lớp công cụ nền tảng, không phải `service.py`) | Có. Giả định đo lại ngoài miền thì mã mất dự phóng | Chưa chắc nền tảng xử lý giống vậy | Có thể đổi khi gặp ca này. Mẫu chưa gặp |
| L1 dặn chỉ dùng số khi `publishable` | Gói vẫn xuất LNST mẹ và FA khi không đủ điều kiện công bố, không có cột báo | Chủ đích | Không đổi số. IT có thể thêm cột báo nếu cần |

## Đối chiếu với nền tảng và dashboard

So trên dữ liệu ngày 08/12/2026.

**Phần dự phóng, bản 3.4.6:** cả 100 mã có dự phóng trùng từng ô với L1 của nền tảng phân tích, 184.140 ô của bảng năm và bảng quý, xem [Khác biệt với L1](#khác-biệt-với-l1-v278).

**FA so với dashboard định giá, bản 3.4.6:** dashboard tính lại ngày 31/12/2026 theo cùng cách tính. Ngày 08/12/2026, FA trùng ở 115/117 mã. Hai mã còn lại lệch vì cách tính BVPS 12 tháng tới:

| Mã | Gói | Dashboard | Lệch |
|---|---:|---:|---:|
| BID | 34.117 | 34.095 | 0,07% |
| MSN | 132.413 | 131.504 | 0,7% |

**FA so với nền tảng phân tích:** lần so gần nhất là ngày 22/12/2026, trước bản 3.4.6, so được 30 mã và trùng 27 mã. Từ 23/12/2026 nền tảng dùng P/B lịch sử của NLG như gói. Hai mã còn khác, số dưới đây là của gói 3.4.5:

| Mã | Gói | Nền tảng | Vì sao |
|---|---:|---:|---|
| STB | 59.705 | 57.415 | Nền tảng loại một khoản thu hồi nợ bất thường quý IV/2025 trước khi tính ROE. Cả hai số đã gồm 12.374 đồng ở mục [Phần cộng riêng](#phần-cộng-riêng-stb). Gói 3.4.6 ra 59.156 |
| VIC | 54.321 | Không đưa giá | Nền tảng chờ dữ liệu định giá từng phần |

- **HHS** không có FA và LNST mẹ năm sau ở cả gói và dashboard, xem [Mã không đưa dự phóng](#mã-không-đưa-dự-phóng).
- Khi nghiệm thu, so với `chuan.csv` của gói.

## Kiểm từng bit

Chỉ cần khi sửa mã. Từ thư mục gốc, lệnh sau so từng ô của bảng năm, bảng quý và kết quả với mốc ngày 08/12/2026.

```bash
python python/tests/chup_moc.py so --song-song 4 --tat-dem-l1
```

- Cờ `--tat-luat-du-phong` tắt năm luật chỉnh giả định và số của báo cáo ACBS, dùng khi so với mốc của bản 3.4.5 trở về trước.
- Mốc hiện hành là `python/tests/mau/moc.json.gz`. Sửa công thức có chủ đích thì chụp lại bằng lệnh `chup`.
- Mốc của cách nguồn tiền cũ là `moc_3.1.json.gz`, so bằng `so --cach cut_defer_borrow --tat-cong-ty-me --tat-thuat-toan --tat-luat-du-phong --moc python/tests/mau/moc_3.1.json.gz`.
- Mốc được chụp khi có Bottleneck. Thiếu Bottleneck thì pandas có thể ra +0,0 thay vì −0,0 ở một số ô. Lệnh `so` coi hai số 0 này là bằng nhau. Lệnh `chup` cần Bottleneck.

## Cài và kiểm ngoại tuyến

Dùng Python 3.12 trên Linux hoặc macOS. Từ thư mục chứa README, cài vào môi trường riêng.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install ./python
python -m acbs_dinh_gia kiem --tat-dem-l1
```

Lệnh `kiem` so cả bảy cột với [mẫu](python/acbs_dinh_gia/mau/chuan.csv) ngày 08/12/2026 và phải in `khớp 117/117`. Mặc định, `kiem` và `chay` tính lại L1. Để dùng bộ nhớ đệm, bạn có thể chạy hai lần với cùng một thư mục.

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

Để kiểm cả bảng năm, quý, các cờ định giá, khoản bất thường và phần nguồn tiền, chạy bộ kiểm thử từ thư mục gốc.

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
export KHO_TRANG_THAI=my-bucket
bash python/trien_khai/gcloud.sh build
bash python/trien_khai/gcloud.sh run
```

**Kho lưu trạng thái là bắt buộc khi chạy thật.** Máy Cloud Run được tạo mới mỗi lần chạy. Không gắn kho thì gói quên tín hiệu quý và FA đủ dự phóng của các ngày trước. Tạo một bucket Cloud Storage, cấp cho `TAI_KHOAN` quyền `roles/storage.objectUser` trên bucket đó, rồi đặt `KHO_TRANG_THAI` là tên bucket. Script gắn bucket vào `/so` và truyền `--trang-thai`. Bỏ biến này thì script vẫn chạy nhưng in cảnh báo. Mỗi thời điểm chỉ chạy một job, vì Cloud Storage không khoá tệp khi hai job cùng ghi.

Script đã kiểm cú pháp và tham số bằng lệnh `gcloud` giả lập, chưa chạy trên dự án Google Cloud thật.

Thay các giá trị mẫu trước khi chạy. Script cấp quyền gọi job cho `LICH` và đặt lịch lúc 18 giờ 30 từ thứ Hai đến thứ Sáu theo giờ Việt Nam. Đặt biến `CRON` để đổi lịch theo giờ chốt dữ liệu FIIN.

## Mã không đưa dự phóng

Gói bỏ trống `fa` và `lnst_me_du_phong`, ghi `trang_thai` = `thieu_fa`, khi mô hình phải vay quá sức công ty. Điều kiện là phần nợ vượt trần lớn hơn 50% tổng tài sản của quý gần nhất, ở bất kỳ quý nào tới hết năm sau. `ta` vẫn có.

Mẫu 08/12/2026 chỉ có **HHS** rơi vào trường hợp này. Tồn kho của HHS tăng từ 388 lên 15.348 tỷ đồng trong Q2/2025 nên số ngày tồn kho dự phóng không còn dùng được. Điều kiện nằm ở `loi/chan.py`. Mã tự có số trở lại khi điều kiện hết đúng.

## Lịch sử thay đổi

| Bản | Ngày | Thay đổi |
|---|---|---|
| 3.4.6 | 31/12/2026 | Hai thay đổi cùng nền tảng phân tích. Năm luật chỉnh giả định quý của L1, mỗi luật một khoá. VPB, TCB, VIB, MBB dùng số dự phóng của báo cáo ACBS đã phát hành, tự hết hạn. Lệnh BigQuery lấy thêm nợ nhóm 2–5 của ngân hàng. Trên mẫu 08/12/2026: 60 mã đổi FA, 63 mã đổi LNST mẹ năm sau, 9 mã đổi FA trên 1%, nhiều nhất VPB 27.848 → 29.874. TA và `trang_thai` không đổi. Tắt các khoá thì trùng 3.4.5 |
| 3.4.5 | 31/12/2026 | Từ phiên 25/12/2026, FiinGroup chia vốn chủ của BID, VPB, HDB, TPB, VIB cho số cổ phiếu cuối quý nên P/B thấp giả 9–23%. Gói tự nhận ra và tính lại theo số cổ phiếu đang lưu hành. Mẫu đối chiếu 08/12 không đổi |
| 3.4.4 | 31/12/2026 | STB cộng thêm 12.374 đồng mỗi cổ phiếu cho khoản thu hồi nợ chưa nằm trong vốn chủ, FA 47.331 → 59.705. 116 mã còn lại không đổi |
| 3.4.3 | 22/12/2026 | SBT chọn P/E như dashboard: chuỗi ngày thiếu hai phiên cuối tháng 04/2023 và 04/2024, nay đọc từ `loi/boi-thang.json`, FA 17.460 → 13.417. HHS không đưa FA và LNST mẹ năm sau. 115 mã còn lại không đổi |
| 3.4.2 | 22/12/2026 | Không đổi công thức. Mẫu đối chiếu có beta 5 phiên: VCB 55.644, BID 34.037, STB 47.331. Script Cloud Run gắn được kho lưu trạng thái. Viết lại hướng dẫn |
| 3.4.1 | 21/12/2026 | Trần P/B theo ROE dự phóng cho chín ngân hàng, beta bình quân 5 phiên |
| 3.4.0 | 21/12/2026 | Bốn quy tắc ổn định phương pháp định giá, ghi tín hiệu quý và lần đủ dự phóng gần nhất theo mã. Mẫu 08/12 có 15 mã chuyển sang P/B và 5 mã đổi bội số P/E. Giữ nguyên TA và LNST mẹ năm sau. |
| 3.3.0 | 21/12/2026 | Cách công ty mẹ của L1 v2.7.8 cho VIC (VHM, VPL, VEF, VNB) và MSN (MCH, MML, MSR), GEX khai báo nhưng tắt. Khoá bật tắt từng mã, chốt chặn công ty con vỡ, lùi về cách trực tiếp và ghi log khi thiếu BCTC công ty con. FA theo P/B của mã công ty mẹ dùng BVPS hiện tại + EPS 12 tháng tới − cổ tức. Lệnh BigQuery lấy kèm BCTC công ty con. Trên mẫu 08/12/2026: VIC LNST mẹ 2027 71.806 → 38.027 tỷ, FA giữ 54.321; MSN 10.612 → 10.893 tỷ, FA 131.438 → 132.306. 115 mã còn lại không đổi. |
| 3.2.0 | 21/12/2026 | Thiếu tiền xử lý theo cách `vay_truoc` (khoá 01b): bán đầu tư ngắn hạn, vay trong trần, giảm cổ tức, giãn chi đầu tư không dưới khấu hao, vay vượt trần. Tiền dự phóng không còn âm, chi đầu tư không bị cắt về 0. Trên mẫu 08/12/2026: 44 mã đổi FA, 46 mã đổi LNST mẹ năm sau, 3 mã đổi cờ công bố (KDH, PVD mất; TAL có lại). Bảng năm và quý trùng L1 v2.7.8 bật 01b ở 100/100 mã. Cách cũ vẫn chọn được. |
| 3.1.0 | 18/12/2026 | L1 v2.7.8 với vá 01, 02, 03b, 04 gộp thẳng vào `du_phong/`. Sắp xếp lại mã, không đổi số |
