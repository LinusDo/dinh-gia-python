"""Cấu hình của ba công cụ (một chỗ). Số của mô hình nằm trong quick_model/config, không lặp lại ở đây."""

# Nhóm báo cáo tài chính suy từ COM_TYPE_CODE và ICB_CODE của dòng ORGANIZATION đang hiệu lực, không đoán từ mã khoản mục. Khi mô hình có thêm nhóm:
# thêm vào `family_by_com_type` (hoặc `family_by_icb`, bỏ tiền tố ICB), không phải sửa mã.
# Lô 40b (02/12/2026): L1 v2.7.2 có nhóm bất động sản (`real_estate`, L1 BĐS v1.0: DN ngành BĐS, com_type_code CT). Khi khoá `real_estate_on`
# bật, `family_by_icb` được xét TRƯỚC `unsupported_icb_prefix`: CT + ICB 8633 (phát triển BĐS), 8637 (dịch vụ BĐS) đi real_estate; các mã 86xx
# khác (quỹ REIT 867x) vẫn từ chối. Chứng khoán, bảo hiểm vẫn từ chối.
# Khoá `real_estate_on` (l1-v273, 03/12/2026): MẶC ĐỊNH BẬT theo chủ dự án (L1 v2.7.1–v2.7.3 đã tối ưu cho bất động sản, mã bất động sản
# phải có dự phóng thật). Tắt (False) thì về định tuyến cũ của Production: mọi ICB 86xx bị từ chối FAMILY_UNSUPPORTED, câu từ chối ghi
# "bất động sản". Khoá này chỉ đổi DỰ PHÓNG; giá trị cơ bản của bất động sản do phía gọi quyết (Z2 tạm giữ P/B trung vị 5 năm × BVPS,
# khoá z2.khong_du_phong.bds_co_du_phong của research-tools). `ticker_family` của mô hình (v2.7.3: VHM, VIC gọi real_estate chạy L1 phi
# tài chính) giữ nguyên: meta.family của lượt là nhóm thực chạy.
ROUTING = {
    "family_by_com_type": {"CT": "nonfinancial", "NH": "bank"},
    "real_estate_on": True,
    "family_by_icb": {"CT": {"8633": "real_estate", "8637": "real_estate"}},
    "unsupported_com_type": {"CK": "chứng khoán", "BH": "bảo hiểm"},
    "unsupported_icb_prefix": {"86": "bất động sản"},
    "waiting": "mô hình chưa có nhóm này, đang chờ bản cập nhật; tạm dùng luồng sẵn có",
}

# Quy tắc của mô hình từ v2.6.8 (docs/HUONG_DAN_NHANH_AGENT.md): dùng kết quả khi `status.usable = true`. Thiếu vốn, LNST âm, bảng cân đối lệch là
# cờ đi kèm, không chặn; `publishable` chỉ quyết định đăng tự động. Chỉ chặn khi mô hình không dùng được (lỗi chặn trong issues).
# Cờ theo v2.6.9–v2.7.3 (l1-v273, 03/12/2026), đều là lưu ý, KHÔNG cờ nào chặn hay đổi `usable`:
# - FUNDING_GAP chỉ khi mô hình nói thiếu vốn đáng kể (`status.flags` có `funding_gap`: > 10% tổng tài sản cùng kỳ, v2.7.0); thiếu vốn nhỏ
#   (`funding_gap_minor`) là FUNDING_GAP_MINOR, chỉ là thông tin (không đi theo giá trị định giá, như NOT_PUBLISHABLE). Nhóm không có
#   `funding_gap_material` (bản mô hình cũ) giữ cách cũ: có thiếu vốn là FUNDING_GAP.
# - QUARTER_DERIVED: issues `quarter_derived` (v2.7.1, quý IS/CF suy ra từ số lũy kế, vd BID 2025Q3).
# - BALANCE_UNCLASSIFIED: issues `unclassified_balance`, `blank_filled_from_parent` (v2.7.1, số dư kỳ gốc lệch tổng ≤ 10%, vd tài sản sinh học
#   2026Q1); trước v2.7.1 đây là lỗi chặn `unmapped_balance`.
# - DEP_CAPPED: issues `dep_capped` (v2.6.9, khấu hao chặn ở giá trị còn lại; trước đó TSCĐ âm là lỗi chặn, vd HHS).
GATE = {'block_texts': {'NO_RESULT': 'mô hình có lỗi chặn, không có số: {detail}',
                 'NEEDS_INPUT': 'mô hình cần nhập giả định vì lịch sử không có mẫu hợp lệ: {ids}; truyền overrides {{mã giả định: số}} kèm lý do',
                 # sau chạy thử 03/12/2026 (A32): mã chỉ có báo cáo năm, lưới quý không có kỳ thực tế nào; trước đây vỡ IndexError ở cổng kiểm
                 'NO_QUARTER_ACTUAL': 'dữ liệu không có quý báo cáo thực tế nào (mã chỉ có báo cáo năm): mô hình không dùng được để định giá, vì EPS 12 tháng và quý gần nhất cần số quý'},
 'flag_texts': {'FUNDING_GAP': 'thiếu vốn tối đa {gap} tỷ đồng{ratio} từ {period} (kịch bản không có vốn bổ sung); vẫn dùng số',
                'FUNDING_GAP_MINOR': 'thiếu vốn nhỏ tối đa {gap} tỷ đồng{ratio} từ {period}, dưới ngưỡng {limit} tổng tài sản của mô hình: vay ngắn hạn thông thường bù được; chỉ là thông tin, vẫn dùng số',
                'DEBT_CAP_EXCEEDED': 'Kỳ {period}. {what}',
                'QUARTER_DERIVED': 'số quý riêng lẻ {what} không có trong nguồn, mô hình suy ra từ số lũy kế; vẫn dùng số, chuyên viên nên đối chiếu',
                'BALANCE_UNCLASSIFIED': 'số dư kỳ gốc {period}: {what}; giữ nguyên ở các kỳ dự phóng; vẫn dùng số',
                'DEP_CAPPED': 'tài sản cố định về 0 ở {periods}: khấu hao bị chặn ở giá trị còn lại (tỷ lệ khấu hao cao so với đầu tư); vẫn dùng số, chuyên viên nên xem',
                'NEGATIVE_EARNINGS': 'LNST mẹ âm ở {what}: không nhân P/E với LNST âm; vẫn dùng số',
                'NOT_BALANCED': 'bảng cân đối dự phóng lệch, xem issues',
                'NOT_PUBLISHABLE': 'mô hình chưa cho đăng tự động (publishable = false); vẫn dùng số',
                'LATEST_QUARTER_NOT_USED': 'quý {raw} có trong dữ liệu nhưng bị bỏ, mô hình chỉ dùng đến {used}',
                'SCOPE_SUSPECT': 'nghi đổi phạm vi hợp nhất từ {q} ({what}): các năm sau {y} theo cơ cấu cũ; có thể chạy lại với rebase, chuyên viên nên xem',
                'SCOPE_SUSPECT_KEPT': 'nghi đổi phạm vi hợp nhất từ {q} ({what}); không rebase tự động ({why}): các năm sau {y} giữ giả định của mô hình; chuyên viên nên xem, muốn đặt lại thì chạy với rebase: true',
                'REBASED': 'đã đặt lại giả định theo các quý từ {q} vì đổi phạm vi hợp nhất ({what}); tăng trưởng doanh thu vẫn là của mô hình; chuyên viên nên xem',
                'OVERRIDE_OUTSIDE_HISTORY': 'giả định đặt tay nằm ngoài khoảng lịch sử: {ids}',
                'FORECAST_CASH_NEGATIVE': 'giả định vay ngắn hạn bù {periods}, chưa tính thêm chi phí lãi. Cách xử lý tạm thời, chờ Phòng Phân tích sửa mô hình',
                'FORECAST_CASH_FUNDING_HIGH': 'khoản vay bù vượt 10% tổng tài sản ở {periods}. Cần Phòng Phân tích xem',
                'FORECAST_DIVIDEND_UNCHECKED': 'chưa có số cổ phiếu để trừ cổ tức tiền khỏi bảng dự phóng',
                'FORECAST_DEBT_FLAT': 'nợ gốc {periods} giữ mức quý gần nhất ({quarter}), chưa gồm kế hoạch vay mới',
                'BANK_DIVIDEND_BALANCE': 'giữ số dư của mô hình ở các năm chưa đủ điều kiện trừ cổ tức tiền mà vẫn cân bảng',
                'BANK_FORECAST_LOW_BALANCE': 'so với quý gần nhất ({quarter}), {detail}',
                'BANK_FORECAST_NII_JUMP': 'thu nhập lãi thuần {q4} {direction} {pct}% so với {q3}',
                # lô 8 (10/12/2026, PROVISIONAL): mã công ty mẹ (HOLDING dưới đây) chạy dự phóng trực tiếp; {tham_khao} là số của cách công ty mẹ
                'HOLDING_CHI_KQKD': 'mô hình dự phóng {ticker} theo cách công ty mẹ (tổng dự phóng của công ty con cộng phần còn lại bình quân {win} quý) '
                                    'mới có kết quả kinh doanh, chưa có bảng cân đối và chưa cho đăng tự động; lượt này dự phóng trực tiếp trên BCTC '
                                    'hợp nhất của {ticker} để có đủ bảng cân đối và BVPS; {tham_khao}; cách làm tạm thời, chờ mô hình có bảng cân đối '
                                    'hợp nhất'},
 'warn_codes_override': ('outside_history', 'high_growth'),
 'scope': {'min_before': 4, 'max_after': 4, 'minority_min_share': 0.05, 'minority_ratio': 0.25, 'jv_min_share': 0.1, 'jv_ratio': 3.0}}

# Rebase tự động (lô 40b, 02/12/2026). Cổng kiểm báo nghi đổi phạm vi hợp nhất bằng SCOPE_SUSPECT; phía gọi (lớp nối Z2: qm.forecast) thấy cờ này
# thì chạy lại với `rebase: true`. Nhóm có trong `auto_off` báo SCOPE_SUSPECT_KEPT thay vì SCOPE_SUSPECT: phía gọi không chạy lại, số giữ giả định
# của mô hình (giá trị là lý do ghi trong cờ). Từng lượt: `auto_rebase: false` tắt, `auto_rebase: true` bật, `rebase: true` đặt lại thẳng.
# Mặc định chưa tắt nhóm nào: đo lô 40b (12 mã bất động sản, 10 mốc 2021–2025, 15 lượt nghi đổi phạm vi; ket-qua-chay/lo40b-bds/bien-the/)
# không thấy tắt tốt hơn: LNST mẹ năm hiện hành sai số trung vị bật 25,6% / tắt 37,0% (bật đúng hơn 10/15 lượt), năm sau bật 39,7% / tắt 23,6%
# (tắt đúng hơn 6/9), WAPE bật thấp hơn ở cả hai; backtest B3 như nhau, B2 tắt kém hơn 3/4 thước đo. Ca xấu vẫn có (KDH 27/11/2026: LNST mẹ 2027F
# 1.065 → −5.119 tỷ khi rebase, quý BĐS dồn cục theo đợt bàn giao). Muốn tắt cho bất động sản: {"real_estate": "<lý do>"}.
# 03/12/2026 (chủ dự án, khi lên L1 v2.7.3): tắt rebase tự động cho bất động sản. Lý do: ca KDH 27/11/2026 (LNST mẹ 2027F 1.065 → −5.119 tỷ
# khi rebase, quý bất động sản dồn cục theo đợt bàn giao); giá trị bất động sản vẫn ở nhánh không dự phóng nên số dự phóng chỉ để hiển thị.
REBASE = {"auto_off": {"real_estate": "bất động sản: quý dồn cục theo đợt bàn giao làm rebase lệch (KDH 27/11/2026), chủ dự án tắt 03/12/2026"}}

# Công ty mẹ có công ty con niêm yết (lô 8, 10/12/2026, PROVISIONAL). L1 v2.7.6 dự phóng mã khai báo trong quick_model/config/holdings.json
# (holding v1.0; hiện VIC: công ty con VHM, VPL, VEF, VNB) bằng Σ L1 công ty con + phần còn lại bình quân 8 quý, nhưng kết quả CHỈ CÓ KQKD
# (publishable = false, cờ holding_is_only, ratios trống, không ForecastResult): bài Dự phóng thiếu bảng cân đối và tỷ số, công cụ định giá
# không có BVPS, công cụ ba kịch bản không đặt được giả định (holding chưa nhận overrides). Đo trên VIC ngày dữ liệu 08/12/2026 (đủ bốn công ty
# con FIIN có): LNST mẹ 2026–2028 của holding 48.570 / 39.227 / 38.568 tỷ (trực tiếp 46.121 / 26.393 / 45.460) nhưng 2029, 2030 vỡ
# (−632.091 tỷ, −1.870.268.142 tỷ) vì L1 của VEF (doanh thu dồn cục 2025) thiếu vốn, lỗ; holding vẫn ghi usable. Không ghép EPS của holding
# với BVPS, bảng cân đối của L1 trực tiếp (hai lượt khác nhau, năm sau vỡ); lô 8 chọn: mọi lượt chạy
# L1 trực tiếp (`service.forecast(..., holding=False)`), đủ BS, CF, tỷ số, giả định như trước v2.7.6; BCTC công ty con vẫn được kéo kèm (lớp nối
# Z2 qm.dataset) và băm vào lượt (dataset_id). `tham_khao` bật: chạy thêm cách công ty mẹ để đối chiếu, ghi khối `holding` của lượt (công ty con
# đã trừ, bị loại, LNST mẹ `nam` năm dự phóng đầu) và cờ HOLDING_CHI_KQKD (không chặn, không đổi usable). Tắt `tham_khao` thì không chạy thêm,
# cờ vẫn có (câu nói cách công ty mẹ không chạy). Khi Phòng Phân tích có bảng cân đối hợp nhất (bước 2 của holding) thì xét lại.
HOLDING = {"tham_khao": True, "nam": 3}

BRIEF_YEARS = 2
HEADLINE = "npat_parent"
KEY_LINES = {'nonfinancial': ('net_revenue', 'gross_profit', 'pbt', 'npat_parent'), 'real_estate': ('net_revenue', 'gross_profit', 'pbt', 'npat_parent'),
             'bank': ('nii', 'toi', 'provision_expense', 'npat_parent')}

VALUATION = {'rule_status': 'luật tạm thời, chưa phải công thức cuối cùng Phòng Phân tích chốt',
 'window_years': 5,
 'min_days': 250,
 'stale_days': 10,
 'stats': (('p10', '0.10'), ('p25', '0.25'), ('p50', '0.50'), ('p75', '0.75'), ('p90', '0.90')),
 'pb_roe_years': 3,
 'eps_growth_min': '0.20',
 # Luật bội số liền mạch theo tăng EPS tới (03/12/2026, PROVISIONAL; chủ dự án: bỏ nhảy bậc ở ngưỡng 20%): họ có trong đây thì bội số được vượt
 # cap dần theo tăng EPS tới, từ g0 (hệ số nâng 0) tới g1 (hệ số 1, như eps_growth_min cũ); họ khác giữ bậc thang eps_growth_min. Ngân hàng đã
 # chuyển sang roe_ramp dưới đây (nhánh toi-uu-v273), nên hiện không họ nào dùng khoá này.
 'eps_growth_ramp': {},
 # Luật bội số ngân hàng theo ROE (nhánh toi-uu-v273, 03/12/2026, PROVISIONAL; chủ dự án: lên L1 v2.7.3, "dùng bản mới ra kết quả ngang bằng
 # hoặc tốt hơn"). Họ có trong đây:
 # - hệ số nâng w theo ROE 12 tháng tới so với trung vị ROE các năm thực tế đủ năm gần nhất của chính mã (tối đa `years` năm, ít nhất 2):
 #   tỷ lệ = ROE tới ÷ trung vị − 1, từ ramp[0] (w = 0) tới ramp[1] (w = 1); thay cho tăng EPS tới (EPS ngân hàng nhảy theo dự phòng, CIR;
 #   L1 v2.7.3 đổi cách dự phóng chi phí tín dụng, CIR nên tăng EPS tới đổi mạnh mà ROE đổi ít);
 # - bội số = (1 − intrinsic_weight) × bội số nâng (khung luật 3 như cũ với hệ số w) + intrinsic_weight × bội số nội tại; bội số nội tại =
 #   giá trị lợi nhuận không tăng trưởng: P/B = ROE tới ÷ ke, P/E = 1 ÷ ke, kẹp trong P10–P90 5 năm của chính mã; ROE dưới ke: không trên
 #   hôm nay. Bội số cụ thể do forecast_flow.boi_so_lien_mach tính (cần ke của beta dùng được); cổng vượt trần cho tới
 #   cap + ((1 − intrinsic_weight) × w + intrinsic_weight) × (ceiling − cap).
 # Chọn trên giai đoạn học 2021–2023 của backtest 13 ngày (ket-qua-chay/32-backtest…/v8-toi-uu-v273): tổng hạng IC và đạt chặt của ngân hàng
 # và của cả rổ trên L1 v2.7.3; dải 0%–20% giữ như luật liền mạch, tỷ trọng nội tại 0,25 trong lưới 0–0,5.
 'roe_ramp': {'bank': {'ramp': ('0.00', '0.20'), 'years': 5, 'intrinsic_weight': '0.25'}},
 'beta_trial': ('0.8', '1.0', '1.2'),
 'g_trial': ('0.02', '0.04'),
 'beta_range': ('0.3', '2.5'),
 'g_range': ('-0.02', '0.05'),
 'rerating_flag': '0.1',
 # Người dùng 30/11/2026: chọn đúng 1 phương pháp định giá; các phương pháp khác chỉ để tham khảo và phản biện (`phan_bien`).
 'methods_count': (1, 1),
 # Trần lịch sử cho mọi phương pháp: bội số P/E, P/B (và P/B tương đương của pb_roe, residual_income) không vượt
 # max(hôm nay, P90 5 năm), kể cả khi EPS tới tăng đủ ngưỡng; chỉ vượt khi lý do dẫn mã chất xúc tác người gọi đưa vào.
 'ceiling_stat': 'p90',
 # Trần P/B của pb_roe, residual_income khi P/B chưa đủ min_days phiên trong 5 năm (09/12/2026, PROVISIONAL; luật "cap all methods by own 5y
 # history" duyệt 30/11/2026, điểm mở T1 của tài liệu phương pháp): có từ ceiling_min_days phiên thì trần = max(hôm nay, P90 của số phiên có
 # được), cờ CEILING_SHORT_HISTORY; dưới mức này thì không kiểm được trần: phương pháp nội tại chỉ nhận khi lý do dẫn mã chất xúc tác.
 'ceiling_min_days': 60,
 'phan_bien_min_chars': 30,
 'associates_flag': 0.15,
 'typical_npat_error': {'nonfinancial': '0.31',
                        'bank': '0.16',
                        # L1 BĐS v1.0: sai số trung vị LNST mẹ cả năm (đầu năm) 57,1%, docs/phuong_phap/L1_bat_dong_san.md mục 5
                        'real_estate': '0.571',
                        'basis': 'sai số trung vị LNST cả năm, backtest v2.6.3 (docs/phuong_phap/quy_trinh_L1.md); bất động sản: backtest L1 BĐS v1.0'},
 'unavailable': {'bank': {'ev_ebitda': 'không áp dụng cho ngân hàng',
                          'dcf_fcff': 'không áp dụng cho ngân hàng',
                          'dcf_fcfe': 'không áp dụng cho ngân hàng',
                          'ddm': 'mô hình không dự phóng cổ tức'},
                 'nonfinancial': {'ev_ebitda': 'chưa có lịch sử EV/EBITDA đo được',
                                  'dcf_fcff': 'dòng tiền của mô hình chưa khớp định nghĩa định giá (capex, vốn lưu động)',
                                  'dcf_fcfe': 'dòng tiền của mô hình chưa khớp định nghĩa định giá (capex, vốn lưu động)',
                                  'ddm': 'mô hình không dự phóng cổ tức',
                                  'sotp': 'chưa có bội số đo được cho phần công ty liên kết: cần chuyên viên'},
                 # Bất động sản (lô 40b): như phi tài chính; RNAV, DCF, SOTP không dùng (quy tắc chủ dự án 02/12/2026)
                 'real_estate': {'ev_ebitda': 'chưa có lịch sử EV/EBITDA đo được',
                                 'dcf_fcff': 'không dùng cho bất động sản (quy tắc chủ dự án)',
                                 'dcf_fcfe': 'không dùng cho bất động sản (quy tắc chủ dự án)',
                                 'ddm': 'mô hình không dự phóng cổ tức',
                                 'sotp': 'không dùng cho bất động sản (quy tắc chủ dự án)',
                                 'rnav': 'không dùng cho bất động sản (quy tắc chủ dự án; BCTC không có dữ liệu dự án)'}}}

# Ba kịch bản định giá (scenario_tool). Giả định ứng viên theo đúng thứ tự trong danh sách (thứ tự cũng là luật hoà khi đọc). Chỉ số đo và luật chọn:
# độ nhạy đo từ phân vị q_lo đến q_hi của lịch sử chính mã; Xấu, Tốt ở vị trí `tail` trong các năm tương tự. Bội số do người gọi truyền, không có ở đây.
SCENARIOS = {
    "drivers": {
        "bank": ["loan_growth", "deposit_growth", "yield_iea", "cost_of_funds", "credit_cost", "fee_to_loans", "cir"],
        "nonfinancial": ["revenue_yoy_growth", "gross_margin", "selling_expense_ratio", "admin_expense_ratio", "interest_rate"],
        "real_estate": ["revenue_yoy_growth", "gross_margin", "selling_expense_ratio", "admin_expense_ratio", "interest_rate"],
    },
    "min_sample": 5,      # số năm lịch sử tối thiểu của một giả định
    "top_k": 3,           # số giả định đưa vào kịch bản
    "q_lo": 0.25, "q_hi": 0.75,   # mức đo độ nhạy
    "tail": 0.2,          # vị trí của Xấu, Tốt trong các năm tương tự
    "tu_lech": True,      # việc 10 (09/12/2026, PROVISIONAL): không năm nào đúng phía Cơ sở thì dựng Xấu/Tốt từ Cơ sở ± ½ (P75 − P25) mỗi biến
    "min_range_pct": 1.0,  # giả định làm LNST đổi dưới 1% thì bỏ
    "driver_floor": {"credit_cost": 0.0},  # sàn chi phí tín dụng của các kịch bản
    "monotonic_tol": 0.005,
    "discontinuity_tol": 0.01,
    "min_analogs": 5,
    "years": {"default": 3, "min": 2, "max": 5},
    "weight_tol": 1e-6,   # tổng tỷ trọng định giá phải bằng 1 trong sai số này
    "methods": ("pe", "pb", "pb_roe", "residual_income"),
    # pe, pb: bội số người gọi truyền × EPS | BVPS. pb_roe: P/B hợp lý = (ROE bình quân − g) / (ke − g) của chính từng kịch bản × BVPS, ke = rf + beta × erp,
    # từng bước như valuation_tool.Case.pb_roe (số năm ROE: VALUATION["pb_roe_years"]; khoảng beta, g: VALUATION["beta_range"], ["g_range"]).
    # residual_income: lợi nhuận thặng dư từng bước như valuation_tool.Case.residual_income (giá trị hôm nay, chiết khấu theo ngày thật / 365 từ
    # valuation_date) trên LNST và vốn chủ mẹ của chính từng kịch bản.
    # Phương pháp trong `ntm_only` chỉ tính trên basis ntm (cần valuation_date) và cần `market` {rf, erp} do người gọi truyền;
    # phương pháp trong `roe_years_needed` cần thêm ít nhất VALUATION["pb_roe_years"] năm dự phóng.
    "multiple_methods": ("pe", "pb"),
    "ntm_only": ("pb_roe", "residual_income"),
    "roe_years_needed": ("pb_roe",),
    # cơ sở định giá: rank_year = EPS, BVPS của năm xếp hạng (như đề); ntm = 12 tháng tới từ valuation_date, đúng cách valuation_tool tính
    "bases": ("rank_year", "ntm"),
    "rule_status": "luật tạm thời, chờ Phòng Phân tích chốt",
}
