"""Chữ nội bộ trong chữ cho người đọc (lô 40, 02/12/2026, PROVISIONAL).

Lần chạy thử lô 39 trên nền tảng: chữ agent viết (lý do chọn, phản biện, nhận định của op choose) lọt khoá dữ liệu (eps_forward), cờ
(ROE_BELOW_KE), mã tình huống (T1–T4), mốc thống kê (P10, P50), id phương pháp (pe, pb_roe), số kiểu Anh (68317.32) vào F2 và bài Định
giá. Các chữ đó chỉ được ở dữ liệu máy (json). Mô-đun này:
- `tim(chu)`: các chữ nội bộ còn trong một đoạn (cùng bộ mẫu lô 40 của trien-khai/kiem_chu_ky_thuat.py và khoá chu_ky_thuat.cam của
  references/f2-config.json);
- `doi(chu)`: đổi sang lời thường theo từ điển (khoá, cờ, mốc, id phương pháp, beta và g, số kiểu Anh, ngày ISO); số giữ nguyên giá trị;
- `sach(chu)`: `doi`, rồi bỏ vế (hay cả câu) còn chữ nội bộ; trả (chữ sạch, các chữ đã bỏ).
Không đổi số: chỉ đổi cách viết (68317.32 thành 68.317,32).

Lô 41 (02/12/2026 tối, văn phong F2 chủ dự án chốt, trien-khai/VAN-PHONG-F2.md): `tim` bắt thêm chữ kể quy trình (thực đơn, thứ tự xét,
lấy mức thấp và dừng, chuyên viên cần xem), cụm lặp (đề xuất của AI, luận điểm sai nếu), quý 2026Q3, ngày ISO, upside, "hôm nay" cho bội
số, "lợi nhuận thặng dư", nhãn mục cũ và phép so sánh ngược chiều (`so_sanh_sai`: "1,5675 lần vượt trần 1,8315 lần"); `doi` đổi các chữ
đó sang thuật ngữ chốt (Q3/2026, tiềm năng tăng giá, hiện tại, thu nhập thặng dư, LNST công ty mẹ, biên lợi nhuận gộp, lũy kế…), viết lại
khuôn lý do cũ ("<tình huống>; thực đơn <ngành>: … phương pháp đầu tiên theo thứ tự xét." thành "Chọn …, phương pháp … của ngành …."),
tách câu nối bằng dấu chấm phẩy, đổi "chuyên viên cần xem" thành "Lưu ý giới hạn mô hình: …", bỏ vế so sánh ngược chiều và chữ lặp.
"""
import re

# (mẫu, nhóm): chữ nội bộ không được vào chữ cho người đọc. Phân biệt hoa thường (không dùng re.I).
MAU = [
    (r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", "khoá dữ liệu nội bộ"),
    (r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", "mã cờ nội bộ"),
    (r"\bT[1-4]\b(?!/)|Tình huống T", "mã tình huống nội bộ"),
    (r"\bP(?:10|25|50|75|90)\b", "mốc thống kê"),
    (r"\b(?:pe|pb|dcf|sotp|ddm|nav)\b", "id phương pháp nội bộ"),
    (r"(?<![\w.,/])\d+\.\d{1,2}(?!\d|[.,]\d)", "số kiểu Anh"),
    (r"(?<![\w.,/])\d{1,3}(?:,\d{3})+\.\d+(?!\d|[.,]\d)", "số kiểu Anh"),
    (r"(?<![\w.,/])\d{1,3}(?:,\d{3}){2,}(?!\d|[.,]\d)", "số kiểu Anh"),
    (r"\b[a-z_]+\.[a-z_]+\s*=", "biểu thức code"),
    (r"\bg \d|\bbeta, g\b", "ký hiệu mô hình"),
]
_MAU = [(re.compile(p), nhom) for p, nhom in MAU]

# Tên phương pháp bằng lời thường (id của công cụ định giá).
TEN_PP = {"pb_roe": "P/B theo ROE", "residual_income": "thu nhập thặng dư", "pb_cong_bo_p50": "P/B trung vị 5 năm",
          "dcf_fcff": "chiết khấu dòng tiền tự do của doanh nghiệp", "dcf_fcfe": "chiết khấu dòng tiền tự do của cổ đông",
          "ev_ebitda": "EV/EBITDA", "pe": "P/E", "pb": "P/B", "ddm": "chiết khấu cổ tức", "sotp": "tổng giá trị từng phần",
          "nav": "giá trị tài sản ròng", "dcf": "chiết khấu dòng tiền"}
# Nghĩa của cờ (mã cờ của công cụ định giá, mô hình dự phóng, op choose).
NGHIA_CO = {
    "ROE_BELOW_KE": "ROE thấp hơn chi phí vốn",
    "RERATING_UNSUPPORTED": "cần bội số cao hơn lịch sử mà chưa có căn cứ",
    "RERATING_IN_VALUE": "giá trị đã gồm phần bội số cao hơn hiện tại",
    "FUNDING_GAP": "thiếu vốn",
    "FUNDING_GAP_MINOR": "thiếu vốn nhỏ, vay ngắn hạn bù được",
    "QUARTER_DERIVED": "số quý suy ra từ số lũy kế",
    "BALANCE_UNCLASSIFIED": "số dư chưa phân loại trong nguồn",
    "DEP_CAPPED": "khấu hao bị chặn ở giá trị còn lại",
    "ONE_OFF_REMOVED": "đã bỏ khoản lợi nhuận một lần",
    "EPS_BEFORE_WELFARE_FUND": "EPS chưa trừ quỹ khen thưởng và phúc lợi",
    "NEGATIVE_EARNINGS": "lợi nhuận âm",
    "GIA_TRI_BAT_THUONG": "giá trị bất thường",
    "LECH_THU_TU": "phương pháp khác thứ tự ưu tiên của ngành",
    "SO_CHUA_CO_NGUON": "số chưa có nguồn",
    "CHU_NOI_BO": "chữ nội bộ đã đổi sang lời thường",
    "BVPS_FIIN_DA_SUA": "đã điều chỉnh giá trị sổ sách của FiinGroup",
    "NAM_CONG_TU_BON_QUY": "số cả năm cộng từ bốn quý, chờ báo cáo năm",
    "CHO_DU_SO_CA_NAM": "chưa đủ số của năm vừa kết thúc, dự phóng theo các quý trước đó",
    "SHARE_BASIS_UNCONFIRMED": "số cổ phiếu chưa được xác nhận",
    "SO_CP_GHI_DE_CHO_PHAT_HANH_MOI": "số cổ phiếu theo số niêm yết tại ngày dữ liệu, chưa cộng đợt phát hành mới chưa niêm yết",
    "FA3_BO_CHUA_DU_LICH_SU": "không dùng giá trị cơ bản vì chưa đủ lịch sử định giá của chính mã",
    "KHONG_DU_PHONG": "định giá không dự phóng",
    "FAMILY_UNSUPPORTED": "mô hình dự phóng chưa hỗ trợ nhóm ngành này",
    "NOT_PUBLISHABLE": "mô hình chưa cho đăng tự động",
    "NGOAI_THUC_DON_TAM": "tạm ngoài bộ phương pháp định giá của ngành",
    "NHAN_NGUOC_PHIA_GIA": "khuyến nghị và giá mục tiêu ngược phía nhau so với giá hiện tại",
    "OUTSIDE_5Y_RANGE": "bội số ngoài khoảng 5 năm qua",
    "CEILING_UNCHECKED": "chưa kiểm được trần lịch sử P/B",
    "CEILING_SHORT_HISTORY": "trần P/B theo lịch sử ngắn hơn 5 năm",
    "FA3_KHOA": "giá trị cơ bản giữ như lần định giá trước vì chưa có BCTC quý mới",
    "DIVIDEND_OVERLAP_UNCHECKED": "chưa kiểm phần cổ tức năm đầu đã nằm trong vốn chủ",
    "VUOT_MA_TRAN_CHAT_XUC_TAC": "bội số cao hơn luật nhờ chất xúc tác",
    "VUOT_TRAN_CHAT_XUC_TAC": "vượt trần lịch sử nhờ chất xúc tác",
    "SO_SANH_NGUOC": "so sánh số ngược chiều",
    "VAN_PHONG_CAN_BIEN_TAP": "câu cần chuyên viên biên tập (văn phong hoặc luật ô chưa đạt)",
    # lô 8 (10/12/2026, PROVISIONAL): mã công ty mẹ (VIC) dự phóng trực tiếp; cách công ty mẹ của mô hình chỉ có KQKD, chỉ để đối chiếu
    "HOLDING_CHI_KQKD": "dự phóng theo cách công ty mẹ mới có kết quả kinh doanh, lượt này dự phóng trực tiếp trên BCTC hợp nhất",
}
# Khoá dữ liệu hay gặp trong chữ agent viết (kết quả op start).
TEN_KHOA = {
    "eps_forward_growth": "tăng trưởng EPS 12 tháng tới",
    "eps_forward": "EPS 12 tháng tới",
    "past_npat_yoy_std": "độ dao động tăng trưởng lợi nhuận các năm trước",
    "npat_yoy": "tăng trưởng lợi nhuận",
    "npat_parent": "LNST công ty mẹ",
    "boi_so_tren_p50": "bội số trên mức giữa",
    "boi_so_lien_mach": "bội số theo luật nâng dần",
    "he_so_nang": "hệ số nâng bội số",
    "eps_growth_ramp": "dải tăng EPS để nâng bội số",
    "roe_ramp": "nâng bội số theo ROE",
    "roe_12t_toi": "ROE 12 tháng tới",
    "roe_trung_vi": "ROE trung vị 5 năm",
    "trong_so_noi_tai": "tỷ trọng giá trị nội tại",
    "boi_so_noi_tai": "bội số nội tại",
    "boi_so_nang": "bội số nâng",
    "beta_dung": "hệ số beta dùng được",
    "beta_2y": "hệ số beta 2 năm",
    "ke_beta_2y": "chi phí vốn",
    "pbroe_ref": "giá trị theo P/B theo ROE",
    "thu_tu_xet": "thứ tự ưu tiên",
    "cho_phep": "danh sách được phép",
    "thuc_don_nganh": "bộ phương pháp định giá ngành",
    "so_sanh_nhom": "nhóm so sánh",
    "trung_vi_nhom": "trung vị ngành",
    "eps_growth_min": "mức tăng EPS tối thiểu",
}
# Mốc 5 năm của bội số (anchors của công cụ) bằng lời thường (người dùng 30/11: không dùng chữ thống kê chuyên sâu như "phân vị").
VUNG_P10 = "vùng 10% thấp nhất của 5 năm qua"
MOC = {"10": "ngưỡng vào vùng 10% thấp nhất", "25": "mức khá thấp", "50": "mức giữa (trung vị)", "75": "mức khá cao", "90": "mức cao"}


def _so_vn(nguyen, le=""):
    """Phần nguyên có dấu chấm ngăn nghìn, phần lẻ sau dấu phẩy."""
    s = f"{int(nguyen):,}".replace(",", ".")
    return s + ("," + le if le else "")


def _cap(s):
    return s[:1].upper() + s[1:] if s else s


# (mẫu, chữ thay hay hàm), theo thứ tự: cụm dài trước cụm ngắn.
THAY = [
    # ngày ISO và số kiểu Anh (giữ giá trị)
    (r"\b(20\d\d)-(\d\d)-(\d\d)\b", lambda m: f"{m.group(3)}/{m.group(2)}/{m.group(1)}"),
    (r"(?<![\w.,/])(\d{1,3}(?:,\d{3})+)\.(\d+)(?!\d|[.,]\d)", lambda m: _so_vn(m.group(1).replace(",", ""), m.group(2))),
    (r"(?<![\w.,/])(\d{1,3}(?:,\d{3}){2,})(?!\d|[.,]\d)", lambda m: _so_vn(m.group(1).replace(",", ""))),
    (r"(?<![\w.,/])(\d+)\.(\d{1,2})(?!\d|[.,]\d)", lambda m: _so_vn(m.group(1), m.group(2))),
    (r"(?<![\w.,/])(\d{5,}),(\d+)(?![\w/]|[.,]\d)", lambda m: _so_vn(m.group(1), m.group(2))),
    (r"(?<![\w.,/])(\d{5,})(?![\w/]|[.,]\d)", lambda m: _so_vn(m.group(1))),
    # biểu thức code, tình huống
    (r"họ ngân hàng \(forecast\.family = bank\)", "doanh nghiệp là ngân hàng"),
    (r"\s*\(?\b[a-z_]+(?:\.[a-z_]+)+\s*=\s*[\w.]+\)?", ""),
    (r"\s*\(\s*[a-z][a-z0-9]*(?:_[a-z0-9]+)+\s*=\s*[^()]*\)", ""),
    (r"\s*\(\s*[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?:\s+[a-z][a-z0-9]*(?:_[a-z0-9]+)*)*\s*\)", ""),
    (r"Tình huống T[1-4]:\s*", ""),
    (r"\b[Tt]ình huống T[1-4]\b", "tình huống của mã"),
    (r"\bkhông khớp T1, T2, T3,?\s*", ""),
    (r"\bthứ tự(?: xét| tình huống)? T[1-4]\b", "thứ tự xét"),
    (r"\bT[1-4] xếp\b", "thứ tự xét xếp"),
    # khoá dữ liệu có số theo sau
    (r"\beps_forward (\d+)(?=\s*>\s*0)", lambda m: f"eps_forward {_so_vn(m.group(1))}"),
    (r"\beps_forward (\d[\d.,]*) > 0", r"EPS 12 tháng tới dương (\1 đồng)"),
    (r"\beps_forward (−?-?\d[\d.,]*) ≤ 0", r"EPS 12 tháng tới không dương (\1 đồng)"),
    (r"\bnpat_yoy (20\d\d)F\b", r"tăng trưởng lợi nhuận \1 dự phóng"),
    # phương pháp kèm beta, g
    (r"\b(pb_roe|residual_income) beta\b", r"\1 với beta"),
    (r"\bbeta (\d+(?:,\d+)?),? g (\d+(?:,\d+)?) ?%", r"hệ số beta \1, tăng trưởng dài hạn \2%"),
    (r"\(beta dùng được, g (\d+(?:,\d+)?) ?%\)", r"(hệ số beta dùng được, tăng trưởng dài hạn \1%)"),
    (r"\bbeta, g\b", "hệ số beta và tăng trưởng dài hạn"),
    (r"\bg (\d+(?:,\d+)?) ?%", r"tăng trưởng dài hạn \1%"),
    (r"\bBeta (\d)", r"Hệ số beta \1"),
    (r"(?<!hệ số )(?<!Hệ số )\bbeta\b", "hệ số beta"),
    # mốc 5 năm
    (r"\b(?:nằm )?(?:dưới|thấp hơn) (?:P10(?: của 5 năm(?: qua)?)?|mức thấp của 5 năm(?: qua)?|mức thấp đó)\b",
     f"nằm trong {VUNG_P10}"),
    (r"\bgiữa P10 và P50\b", "giữa ngưỡng vào vùng 10% thấp nhất và mức giữa của 5 năm"),
    (r"\bP50 \+ 1/2 về hôm nay\b", "mức giữa cộng nửa khoảng cách tới bội số hiện tại"),
    (r"\bP(10|25|50|75|90) của 5 năm\b", lambda m: f"{MOC[m.group(1)]} của 5 năm"),
    (r"\bP(10|25|50|75|90)\b", lambda m: f"{MOC[m.group(1)]} của 5 năm qua"),
    (r"\bmã ở phân vị (\d+(?:,\d+)?)%? và (\d+(?:,\d+)?)%?", r"mã cao hơn \1% và \2% số mã trong nhóm"),
    (r"(ở )?phân vị (\d+(?:,\d+)?)( ?%)?", r"cao hơn \2% lịch sử"),
    (r"\blà hôm nay\b", "là bội số hiện tại"),
    (r"\bvì hôm nay (nằm|dưới|trên|ở|cao|thấp|\d)", r"vì bội số hiện tại \1"),
    # cờ
    (r"\b(không )?có cờ ROE_BELOW_KE\b", lambda m: "ROE không thấp hơn chi phí vốn" if m.group(1) else "ROE thấp hơn chi phí vốn"),
    (r"\btừ chối RERATING_UNSUPPORTED\b", "từ chối vì cần bội số cao hơn lịch sử mà chưa có căn cứ"),
    (r"\b([Cc])ó cờ (?=[A-Z][A-Z0-9]+_)", lambda m: f"{m.group(1)}ó lưu ý "),
    (r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", lambda m: NGHIA_CO.get(m.group(0), m.group(0))),
    # khoá, id phương pháp
    (r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", lambda m: TEN_KHOA.get(m.group(0), TEN_PP.get(m.group(0), m.group(0)))),
    (r"\b(pe|pb|dcf|sotp|ddm|nav)\b", lambda m: TEN_PP[m.group(1)]),
    # dấu câu thừa sau khi bỏ chữ
    (r"\(\s*\)", ""),
    (r"\s+([,.;:)])", r"\1"),
    (r"([(])\s+", r"\1"),
    (r"\s{2,}", " "),
]
_THAY = [(re.compile(p), r) for p, r in THAY]


# Lô 41 (02/12/2026 tối): chữ cấm theo văn phong chủ dự án chốt (trien-khai/VAN-PHONG-F2.md quy tắc 2–5), cùng họ mẫu lô 41 của
# trien-khai/kiem_chu_ky_thuat.py. (mẫu, cờ regex, nhóm).
MAU_41 = [
    (r"thực đơn|thứ tự xét|lấy mức thấp và dừng|chuyên viên cần xem", re.I, "kể quy trình chạy code"),
    (r"đề xuất của AI|luận điểm sai nếu", re.I, "cụm lặp bị cấm"),
    (r"\b(?:19|20)\d\dQ[1-4]\b", 0, "quý viết kiểu 2026Q3"),
    (r"\b(?:19|20)\d\d-\d\d-\d\d\b", 0, "ngày kiểu ISO"),
    (r"\bupside\b", re.I, "tiếng Anh thay cho tiềm năng tăng giá"),
    (r"\bG\d{3}\b", 0, "mã nhóm tin nội bộ"),
    (r"\b(?:bội số|P/E|P/B) hôm nay\b", re.I, "chữ 'hôm nay' cho bội số"),
    (r"lợi nhuận thặng dư", re.I, "thuật ngữ chưa thống nhất (thu nhập thặng dư)"),
    (r"nhãn theo điểm|cờ thị trường", re.I, "nhãn mục cũ"),
    # Lô 41b (lan-10): cùng mẫu với trien-khai/kiem_chu_ky_thuat.py và khoá cam của f2-config.
    (r"đứng đầu thứ tự", re.I, "kể quy trình chạy code"),
    (r"cho từ [\d.,]+ đồng đến", re.I, "khoảng giá viết dài (cho mức giá X–Y đồng)"),
]
_MAU_41 = [(re.compile(p, f), nhom) for p, f, nhom in MAU_41]

# Phép so sánh hai bội số trong cùng vế: "<a> lần vượt trần lịch sử <b> lần" mà a không lớn hơn b là câu sai (lô 41, HPG 27/11/2026: phản
# biện ghép số của lưới thử beta 1,0, g 2% với lời từ chối của lần thử beta dùng được, g 3%).
SO_SANH = re.compile(r"(?P<a>\d+(?:[.,]\d+)?)\s*(?:lần|x)\s+(?P<op>không vượt|vượt quá|vượt|cao hơn|trên|thấp hơn|dưới)\s+"
                     r"(?P<giua>(?:mức\s+)?(?:trần|sàn|đáy|đỉnh)?(?:\s+lịch sử)?(?:\s+(?:của\s+)?P/[EB])?(?:\s+là)?\s*)"
                     r"(?P<b>\d+(?:[.,]\d+)?)\s*(?:lần|x)\b", re.I)


def _so(tok):
    """Giá trị của một số trong chữ (kiểu Việt Nam 1.234,5 hay kiểu Anh 1.5675)."""
    if "," in tok:
        return float(tok.replace(".", "").replace(",", "."))
    if "." in tok and len(tok.split(".")[1]) == 3:
        return float(tok.replace(".", ""))
    return float(tok)


def so_sanh_sai(chu):
    """Các phép so sánh ngược chiều trong một đoạn: '1,5675 lần vượt trần lịch sử 1,8315 lần' (1,5675 không lớn hơn 1,8315)."""
    out = []
    for m in SO_SANH.finditer(chu or ""):
        a, b, op = _so(m.group("a")), _so(m.group("b")), m.group("op").lower()
        sai = (a <= b) if op in ("vượt", "vượt quá", "cao hơn", "trên") else (a >= b) if op in ("thấp hơn", "dưới") else (a > b)
        if sai and m.group(0) not in out:
            out.append(m.group(0))
    return out


def tim(chu):
    """Các chữ nội bộ có trong một đoạn (theo thứ tự gặp, không lặp); lô 41: cả chữ cấm của văn phong F2 và so sánh ngược chiều."""
    out = []
    for c, _ in _MAU + _MAU_41:
        for m in c.finditer(chu or ""):
            if m.group(0) not in out:
                out.append(m.group(0))
    out += [x for x in so_sanh_sai(chu) if x not in out]
    return out


def _dau_hoa(s):
    return s[:1].upper() + s[1:] if s else s


def _dau_thuong(s):
    """Chữ đầu viết thường khi ghép giữa câu; giữ chữ viết tắt (EPS, P/E, ROE, LNST)."""
    if not s or s[:2].isupper() or (len(s) > 1 and s[1] in "/0123456789"):
        return s
    return s[:1].lower() + s[1:]


def _giu_hoa(m, moi):
    """Chữ thay giữ chữ đầu hoa nếu chữ gốc viết hoa."""
    return _dau_hoa(moi) if m.group(0)[:1].isupper() else moi


# Dấu thanh kiểu mới (Gemini B17, chủ dự án duyệt thuật ngữ thống nhất): oá → óa, uỷ → ủy… ở vần mở cuối âm tiết; "quý" giữ nguyên.
_DAU = {"á": "a", "à": "a", "ả": "a", "ã": "a", "ạ": "a", "é": "e", "è": "e", "ẻ": "e", "ẽ": "e", "ẹ": "e",
        "ý": "y", "ỳ": "y", "ỷ": "y", "ỹ": "y", "ỵ": "y"}
_THANH_O = {"á": "ó", "à": "ò", "ả": "ỏ", "ã": "õ", "ạ": "ọ", "é": "ó", "è": "ò", "ẻ": "ỏ", "ẽ": "õ", "ẹ": "ọ"}
_THANH_U = {"ý": "ú", "ỳ": "ù", "ỷ": "ủ", "ỹ": "ũ", "ỵ": "ụ"}


def _dau_thanh(s):
    def o(m):
        t = _THANH_O[m.group(3).lower()]
        a = _DAU[m.group(3).lower()]
        return m.group(1) + (t.upper() if m.group(2).isupper() else t) + (a.upper() if m.group(3).isupper() else a)

    def u(m):
        t = _THANH_U[m.group(3).lower()]
        a = _DAU[m.group(3).lower()]
        return m.group(1) + (t.upper() if m.group(2).isupper() else t) + (a.upper() if m.group(3).isupper() else a)
    s = re.sub(r"\b((?:ch|gh|kh|ng|nh|ph|th|tr|[bcdđghklmnprstvx])?)(o)([áàảãạéèẻẽẹ])(?!\w)", o, s, flags=re.I)
    return re.sub(r"\b((?:ch|kh|nh|th|tr|[bcdđhklmnstvx])?)(u)([ýỳỷỹỵ])(?!\w)", u, s, flags=re.I)


# (mẫu, chữ thay hay hàm, cờ regex): thuật ngữ thống nhất của lô 41 (VAN-PHONG-F2.md quy tắc 5, bảng thuật ngữ đã duyệt). Cụm dài trước.
VAN_PHONG = [
    # quý, ngày
    (r"\b[Qq]uý ((?:19|20)\d\d)Q([1-4])(F?)\b", lambda m: f"Q{m.group(2)}/{m.group(1)}" + (" (dự phóng)" if m.group(3) else ""), 0),
    (r"\b((?:19|20)\d\d)Q([1-4])(F?)\b", lambda m: f"Q{m.group(2)}/{m.group(1)}" + (" (dự phóng)" if m.group(3) else ""), 0),
    (r"\b(19\d\d)-(\d\d)-(\d\d)\b", lambda m: f"{m.group(3)}/{m.group(2)}/{m.group(1)}", 0),
    # cụm lặp, chữ kể quy trình
    (r",?\s*\(?(?:là |do )?(?:đề xuất|nhận định|ước tính) của AI\)?", "", re.I),
    (r"\b[Ll]uận điểm sai nếu\s*", "", 0),
    (r",?\s*(?:nên )?lấy mức thấp và dừng", "", re.I),
    (r"\s+và dừng\b", "", 0),
    # Lô 41b (chạy thử lô 41 trên nền tảng, lan-10 HPG): agent viết "được chọn vì đứng đầu thứ tự phù hợp với tình huống của mã" —
    # mọi biến thể "đứng đầu thứ tự …" (tới dấu phẩy, chấm) đều là kể quy trình.
    (r"(,?) được chọn vì đứng đầu thứ tự[^,.;]*", lambda m: (", là" if m.group(1) else " là") + " phương pháp được chọn", re.I),
    (r"\bđứng đầu thứ tự[^,.;]*", "được ưu tiên", re.I),
    (r"\b(P/[EB]) đứng đầu cho ngân hàng\b", r"\1 được ưu tiên cho ngân hàng", 0),
    (r"\bKhông chọn vì thứ tự xét cho ngân hàng đặt (P/[EB]) đầu tiên", r"Không chọn vì \1 được ưu tiên cho ngân hàng", 0),
    (r",?\s*phương pháp đầu tiên theo thứ tự xét", "", re.I),
    (r"\bthứ tự xét\b", "thứ tự ưu tiên", re.I),
    (r"\b[Tt]ạm ngoài thực đơn(?: ngành)?(?= [A-ZĐÀ-Ỹ])", "tạm ngoài bộ phương pháp định giá của ngành", 0),
    (r"\b[Tt]ạm ngoài thực đơn(?: ngành)?\b", "tạm ngoài bộ phương pháp định giá của ngành", 0),
    (r"\bthực đơn chung\b", "bộ phương pháp chung", re.I),
    (r"\bthực đơn ngành\b", "bộ phương pháp định giá ngành", re.I),
    (r"\bthực đơn(?= [A-ZĐÀ-Ỹ])", "bộ phương pháp định giá ngành", 0),
    (r"\bthực đơn\b", "bộ phương pháp định giá", re.I),
    # hôm nay của bội số
    (r"\b(bội số|P/E|P/B|EV/EBITDA) hôm nay\b", r"\1 hiện tại", re.I),
    (r"\bgiữ hôm nay\b", "giữ bội số hiện tại", re.I),
    (r"\btới hôm nay\b", "tới bội số hiện tại", re.I),
    # thuật ngữ thống nhất
    (r"\bupside\b", lambda m: _giu_hoa(m, "tiềm năng tăng giá"), re.I),
    (r"\blợi nhuận thặng dư\b", lambda m: _giu_hoa(m, "thu nhập thặng dư"), re.I),
    (r"\bnhãn theo điểm\b", lambda m: _giu_hoa(m, "điểm khuyến nghị"), re.I),
    (r"\bcờ thị trường\b", lambda m: _giu_hoa(m, "trạng thái thị trường"), re.I),
    (r"\bsuất sinh lợi cổ tức\b", lambda m: _giu_hoa(m, "tỷ suất cổ tức"), re.I),
    (r"\b(?:LNST|lợi nhuận sau thuế)(?: của)? cổ đông (?:công ty )?mẹ\b", lambda m: _giu_hoa(m, "LNST công ty mẹ"), re.I),
    (r"\blợi nhuận của cổ đông công ty mẹ\b", lambda m: _giu_hoa(m, "LNST công ty mẹ"), re.I),
    (r"\bLNST mẹ\b", "LNST công ty mẹ", 0),
    (r"\blợi nhuận cổ đông mẹ\b", lambda m: _giu_hoa(m, "LNST công ty mẹ"), re.I),
    (r"\bbiên gộp\b", lambda m: _giu_hoa(m, "biên lợi nhuận gộp"), re.I),
    (r"\bbiên ròng\b", lambda m: _giu_hoa(m, "biên lợi nhuận ròng"), re.I),
    (r"\bLN trước thuế\b", "Lợi nhuận trước thuế", 0),
    (r"\bLN trước dự phòng\b", "Lợi nhuận trước dự phòng", 0),
    (r"(?<!với )\bso cùng kỳ\b", "so với cùng kỳ", re.I),
    (r"\bROE (?:bốn|4) quý(?! gần nhất| trên)", "ROE 4 quý gần nhất", 0),
    (r"\bEPS tới\b", "EPS 12 tháng tới", 0),
    (r"\btrung vị nhóm ngành\b", "trung vị ngành", re.I),
    (r"\btrung vị nhóm\b", "trung vị ngành", re.I),
    (r"\b(?:NHNNVN|NHNN)\b", "Ngân hàng Nhà nước", 0),
    (r"\btăng trưởng thử\b", "tăng trưởng dài hạn giả định", re.I),
    # Lô 41b (lan-10 VCB): "cho từ 41.155 đồng đến 69.442 đồng" → "cho mức giá 41.155–69.442 đồng".
    (r"\bcho từ (\d[\d.]*(?:,\d+)?) đồng đến (\d[\d.]*(?:,\d+)?) đồng\b", r"cho mức giá \1–\2 đồng", 0),
    (r"\bcho (\d[\d.]*(?:,\d+)?) đồng\b", r"cho mức giá \1 đồng", 0),
    (r"\bcho (\d[\d.]*(?:,\d+)?) đến (\d[\d.]*(?:,\d+)?) đồng\b", r"cho mức giá \1–\2 đồng", 0),
    # mã nhóm tin của vai Tin (G001…): nói sự kiện, không in mã
    (r"\bG\d{3} là (?:chất xúc tác|rủi ro (?:tăng|giảm))(?: theo luật [A-Z0-9-]+)? vì liên quan (?:đến )?", "Sự kiện liên quan đến ", 0),
    (r"\bG\d{3} là sự kiện", "Đây là sự kiện", 0),
    (r"\s*\((?:nhóm )?G\d{3}\)", "", 0),
    (r"\b(?:nhóm (?:tin|sự kiện) )?G\d{3}\b", "nhóm tin này", 0),
    (r"\b(?:vùng )?từ (\d+(?:,\d+)?) nghìn đồng đến (\d+(?:,\d+)?) nghìn đồng", lambda m: ("vùng " if m.group(0).startswith("vùng") else "")
     + f"{m.group(1)}–{m.group(2)} nghìn đồng", 0),
    (r"\b(EPS 12 tháng tới) tăng (\d+(?:,\d+)?%) dưới ngưỡng (\d+(?:,\d+)?%) nên không nâng\b(?:\s+bội số)?", r"\1 chỉ tăng \2 (dưới ngưỡng \3 để nâng bội số)", 0),
    (r"\bnên không nâng\b(?:\s+bội số)?", "nên chưa nâng bội số", 0),
    (r"\bbội số\s+bội số\b", "bội số", re.I),
    (r"\bmức thấp của 5 năm(?: qua)?\b", f"ngưỡng vào {VUNG_P10}", 0),
    (r"\bcủa 5 năm(?! qua)\b", "của 5 năm qua", 0),
]
_VAN_PHONG = [(re.compile(p, f), r) for p, r, f in VAN_PHONG]

# Khuôn lý do cũ của prompt dinh-gia (lô 38–40): "<tình huống>; thực đơn <ngành>: <phương pháp> (phương pháp <vị trí>), phương pháp đầu tiên
# theo thứ tự xét." Lô 41: kết luận trước, "Chọn <phương pháp>, phương pháp <vị trí> của ngành <ngành>." rồi các điều kiện, mỗi điều kiện
# một câu.
LY_DO_CU = re.compile(r"^(?P<lt>.+?);\s*(?P<tam>tạm ngoài )?thực đơn (?:ngành )?(?P<nganh>[^:;]+?):\s*(?P<pp>[^;]+?)\s*\(phương pháp (?P<vt>[^)]+)\),"
                      r"\s*phương pháp đầu tiên theo thứ tự xét\.?\s*", re.S)
BOI_SO = re.compile(r"\bBội số (?P<x>\d+(?:[.,]\d+)?) lần là (?P<moc>.+?) vì (?P<vi>.+?)\.(?=\s|$)")
CHU_THE = r"(?:ROE|EPS|bội số|lợi nhuận|tăng trưởng|giá trị|P/[EB])\b"


def _ly_do_chon(s):
    m = LY_DO_CU.match(s)
    if not m:
        return s
    nganh = m.group("nganh").strip()
    head = (f"Chọn {m.group('pp').strip()}, phương pháp {m.group('vt').strip()} của ngành {nganh}."
            if not m.group("tam") else f"Chọn {m.group('pp').strip()}, tạm ngoài bộ phương pháp định giá của ngành {nganh}.")
    return f"{head} {_dau_hoa(m.group('lt').strip())}. {s[m.end():]}".strip()


def _boi_so(s):
    """'Bội số X lần là <mốc> vì A, B và C.' thành 'Giữ bội số hiện tại X lần.' hay 'Lấy bội số X lần, <mốc>.' rồi A, B, C mỗi ý một câu."""
    def one(m):
        moc = m.group("moc").strip()
        if re.fullmatch(r"(?:bội số )?(?:hôm nay|hiện tại)", moc, re.I):
            head = f"Giữ bội số hiện tại {m.group('x')} lần."
        else:
            moc = re.sub(r"\bcủa 5 năm(?! qua)\b", "của 5 năm qua", moc)
            head = f"Lấy bội số {m.group('x')} lần, {moc}."
        ys = [y.strip() for y in re.split(rf",\s+(?:và\s+)?(?={CHU_THE})|\s+và\s+(?={CHU_THE})", m.group("vi")) if y.strip()]
        return " ".join([head] + [_dau_hoa(y) + "." for y in ys])
    return BOI_SO.sub(one, s)


def _tach_cham_phay(s):
    """Quy tắc 1: câu nối bằng dấu chấm phẩy (ngoài ngoặc) tách thành câu độc lập."""
    parts, depth, cur = [], 0, []
    for i, c in enumerate(s):
        depth += c in "([" and 1 or 0
        depth -= c in ")]" and 1 or 0
        depth = max(depth, 0)
        if c == ";" and depth == 0 and s[i + 1:i + 2] == " ":
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(c)
    parts.append("".join(cur).strip())
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return s
    out = []
    for p in parts[:-1]:
        out.append(_dau_hoa(p.rstrip(",:")) + ("" if p.endswith((".", "!", "?")) else "."))
    out.append(_dau_hoa(parts[-1]))
    return " ".join(out)


def _chuyen_vien(cau):
    """Câu có 'chuyên viên cần xem' thành 'Lưu ý giới hạn mô hình: <phần còn lại>.'; chỉ còn lời nhắc thì bỏ câu."""
    if not re.search(r"chuyên viên cần xem", cau, re.I):
        return cau
    core = re.sub(r"[,:;]?\s*(?:nên |thì |và |để )?chuyên viên cần xem(?: lại)?", "", cau, flags=re.I).strip().rstrip(".:;, ")
    if not core:
        return ""
    if core.lower().startswith("lưu ý giới hạn mô hình"):
        return core + "."
    return f"Lưu ý giới hạn mô hình: {_dau_thuong(core)}."


def _cong_cu_chua_tinh(cau):
    """'<phương pháp> của thực đơn ngành công cụ chưa tính được.' thành 'Mô hình chưa tính <phương pháp> trong bộ phương pháp định giá của
    ngành.'"""
    m = re.match(r"^(?P<pp>.+?)\s+(?P<cua>của bộ phương pháp định giá(?: ngành)?\s+)?công cụ chưa tính(?: được)?\.?$", cau)
    if not m:
        return cau
    pp = re.sub(r"^Phương pháp\b", "phương pháp", m.group("pp").strip())
    return f"Mô hình chưa tính {pp}" + (" trong bộ phương pháp định giá của ngành." if m.group("cua") else ".")


def _bo_so_sanh_sai(cau):
    """Bỏ vế có phép so sánh ngược chiều (từ ' nhưng ', ', ' hay đầu câu tới ', ' hay cuối câu); cả câu chỉ có vế đó thì bỏ câu."""
    for x in so_sanh_sai(cau):
        i = cau.find(x)
        if i < 0:
            continue
        cuts = [cau.rfind(t, 0, i) for t in (" nhưng ", ", ")]
        a = max(cuts)
        j = cau.find(", ", i + len(x))
        end = cau[-1] if cau[-1:] in ".!?" else ""
        b = j if j >= 0 else len(cau.rstrip(".!?"))
        if a < 0:
            cau = (cau[b + 2:] if j >= 0 else "").strip()
            cau = _dau_hoa(cau) if cau else ""
        else:
            cau = (cau[:a] + cau[b:]).rstrip(".!? ") + end
    return cau


DAI = 25  # quy tắc 1: câu dưới 25 chữ


def so_chu(cau):
    """Số chữ (âm tiết, số) của một câu: bỏ dấu nguồn [Sx], dấu câu đứng riêng, dấu gạch đầu dòng."""
    t = re.sub(r"\[S\d+\]", " ", cau or "")
    return len([w for w in t.split() if re.search(r"\w", w)])


def _cap_ngoai_ngoac(cau, tu):
    """Vị trí các lần gặp `tu` ở ngoài ngoặc."""
    out, depth = [], 0
    for i, c in enumerate(cau):
        if c in "([":
            depth += 1
        elif c in ")]":
            depth = max(depth - 1, 0)
        elif depth == 0 and cau.startswith(tu, i):
            out.append(i)
    return out


def _tach_cau_dai(cau):
    """Câu trên 25 chữ: tách ở ', nhưng ', ', trong khi ' hay ' vì ' ngoài ngoặc khi hai phần đủ dài (kết luận trước, nguyên nhân sau).
    04/12/2026 (bộ Gemini A7, F1): câu sau có chủ ngữ, vị ngữ ("Nguyên nhân là …", "Động lực đến từ …" như mẫu KEY_TAKEAWAY), không nhãn
    có dấu hai chấm ("Nguyên nhân:", "Động lực:" là lỗi VP-MANH; F2 FPT 04/12/2026)."""
    if so_chu(cau) <= DAI:
        return cau
    for tu, noi in ((", nhưng ", "Tuy nhiên, "), (", trong khi ", "Trong khi đó, "), (" vì ", "Nguyên nhân là "), (" nhờ ", "Động lực đến từ "),
                    (", kéo ", "Điều này kéo "), (", nên ", "Vì vậy, "), (", làm ", "Điều này làm "),
                    (", còn ", "Trong khi đó, "), (", trong đó ", "Trong đó, ")):
        for i in _cap_ngoai_ngoac(cau, tu):
            a, b = cau[:i].strip(), cau[i + len(tu):].strip()
            clause = noi + b if noi.startswith("Điều này ") else b
            if so_chu(a) >= 6 and so_chu(b) >= 4 and _co_chu_vi(clause):
                return f"{a.rstrip(',;:')}. {_tach_cau_dai(noi + b)}"
    return cau


_VI_NGU = re.compile(r"\b(?:có thể|cần|sẽ|đang|đã|chưa|không|được|bị|là|vẫn|còn|tiếp tục|dự kiến|"
                    r"đạt|tăng|giảm|vượt|thấp|cao|yếu|mạnh|chậm|giữ|phục hồi|duy trì|cải thiện|thu hẹp|"
                    r"mở rộng|tạo|ghi nhận|mang lại|đóng góp|kéo|làm|đến từ|dẫn đến|giúp|chịu|chuyển|nằm)\b", re.I)


def _co_chu_vi(chu):
    """Chỉ tách khi có cụm đứng trước dấu hiệu vị ngữ. Câu không rõ cấu trúc được giữ nguyên."""
    m = _VI_NGU.search(chu)
    if not m:
        return False
    subject = chu[:m.start()].strip()
    return bool(re.match(r"[^\W\d_]", subject) and not re.search(r"[,;:]", subject)
                and not re.match(r"(?:khi|nếu|do|từ|theo|với|trong|trên|dưới|nhờ|và|hoặc|để)\b", subject, re.I))


def _lap_chu(s):
    """Chữ lặp do ghép ('ngành ngành'); chỉ chữ thường, không đụng tên riêng ('Thành Thành Công') hay 'năm năm' (5 năm)."""
    return re.sub(r"\b([a-zđ][^\W\d_]*) \1\b", lambda m: m.group(0) if m.group(1) == "năm" else m.group(1), s)


def doi_van_phong(chu):
    """Lô 41: đổi một đoạn đã qua `doi` (lô 40) sang văn phong F2 chủ dự án chốt; giữ nguyên mọi số."""
    if not chu:
        return chu
    s = _ly_do_chon(str(chu))
    for c, r in _VAN_PHONG:
        s = c.sub(r, s)
    s = _boi_so(s)
    s = _dau_thanh(s)
    s = _tach_cham_phay(s)
    cau = re.split(r"(?<=[.!?])\s+", s.strip())
    cau = [_tach_cau_dai(_bo_so_sanh_sai(_cong_cu_chua_tinh(_chuyen_vien(x)))) for x in cau]
    s = " ".join(_dau_hoa(x) if i else x for i, x in enumerate(cau) if x)
    s = _lap_chu(s)
    s = re.sub(r"\s+([,.;:)])", r"\1", s)
    s = re.sub(r"([,;:])\1+", r"\1", s)
    s = re.sub(r"\.\s*\.", ".", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def doi(chu):
    """Đổi chữ nội bộ sang lời thường theo từ điển; giữ giá trị của số. Chữ đầu câu viết hoa lại khi phần đầu bị bỏ. Lô 41: rồi đổi sang
    văn phong F2 (doi_van_phong)."""
    if not chu:
        return chu
    s = str(chu)
    first_upper = s[:1].isupper()
    for c, r in _THAY:
        s = c.sub(r, s)
    s = s.strip()
    s = re.sub(r"(^|[.!?]\s+)([a-zà-ỹđ])", lambda m: m.group(1) + m.group(2).upper() if m.group(1) or first_upper else m.group(0), s)
    s = doi_van_phong(s)
    if not first_upper and s[:1].isupper() and not s[:2].isupper() and not s.startswith(("Chọn ", "Giữ ", "Lấy ", "Lưu ý ", "Mô hình ")):
        s = s[:1].lower() + s[1:]
    return s


def _bo_ve(cau):
    """Một câu còn chữ nội bộ: bỏ các vế (ngăn bằng ', ') có chữ nội bộ; không còn vế nào thì bỏ cả câu."""
    end = cau[-1] if cau[-1:] in ".;!?" else ""
    kept = [c for c in re.split(r",\s+", cau.rstrip(".;!?")) if c.strip() and not tim(c)]
    if not kept:
        return ""
    return _cap(", ".join(kept).strip()) + end


def sach(chu):
    """(chữ sạch, các chữ nội bộ đã bỏ): `doi`, rồi bỏ vế hay câu còn chữ nội bộ."""
    if not chu:
        return chu, []
    s = doi(chu)
    con = tim(s)
    if not con:
        return s, []
    parts = re.split(r"(?<=[.;!?])\s+", s.strip())
    out = " ".join(y for y in (_bo_ve(x) if tim(x) else x for x in parts) if y).strip()
    return out, con
