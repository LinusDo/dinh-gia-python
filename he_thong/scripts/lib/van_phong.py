"""van_phong — bộ kiểm văn phong của lời văn (ô do agent viết, hay một tệp F2), theo bộ quy tắc chủ dự án duyệt 04/12/2026.

Nguồn quy tắc: trien-khai/van-phong-gemini-0412 (QUY-TAC-VAN-PHONG-THUAT-NGU.md mục A, B, C; MAU-CAU-CODE-VA-PROMPT.md mục F).
Danh sách từ ở references/van-phong.json. Khi render có ngữ cảnh ngành, kiểm thêm từ điển G19 trong references/tu-dien.
Luật định dạng ngày, quý, tháng, số và dấu câu viết ở đây. Bộ kiểm không gọi mô hình.

Lỗi cứng (ô phải viết lại):
- VP-NOI-BO    từ nội bộ, quy trình hệ thống (F3; A1–A5, A13; B5–B9, B15; bảng C);
- VP-TU-CAM    gọi người đọc 'bạn', biểu tượng cảm xúc, từ cảm tính, khẩu ngữ đã nêu (F4; A12; B11, B12);
- VP-NHAN      viết hoa MUA/BÁN, khuyên 'nên mua/bán' (F4, B20);
- VP-THUAT-NGU từ chưa chuẩn của bảng C (dùng từ chuẩn thay);
- VP-NGAY, VP-QUY, VP-THANG, VP-THANG-NGOAC  thời gian: DD/MM/YYYY, Q3/2026, tháng MM/YYYY; cấm YYYY-MM-DD, 2026Q3, tháng/năm trơ trọi
               trong ngoặc (F2; A10; B14, B20);
- VP-SO        dấu chấm phân nghìn, dấu phẩy thập phân (F2);
- VP-CHAM-PHAY dấu chấm phẩy nối câu (F1; A9; B3);
- VP-MANH      dấu hai chấm liệt kê cụt 'Lý do:', 'Động lực:' (F1; A7; B10);
- VP-LAP-CUM   lặp cụm chuyển ý phản biện 'Chúng tôi nhìn khác' trong cùng bài (A14, B16).
Cảnh báo (không chặn): VP-CAU-DAI câu trên 25 chữ (F1; A9; B2).
VP-GIONG-MAY kiểm cả câu khi có ngữ cảnh ngành. Mặc định cảnh báo, RT_GIONG_MAY=chan đưa vào lượt viết lại.

Hai chỗ tuỳ biến PROVISIONAL cho role_render (chủ dự án duyệt hướng 04/12/2026), cũng là hàm thuần ở đây:
- loc_bao_cao: bỏ lỗi đòi cụm 'đề xuất của AI' của vendor (ZT-72 PROPOSAL_PHRASE_MISSING, ZT-61 C8 dạng 'must say');
- nguong_theo_o, cach_in_nguong: số ngưỡng ý 7 của bản ghi lập luận đã đạt là số được phép ở ô th.Jk cùng id.
"""
import json
import os
import re
import unicodedata

from . import giong_may, tu_dien

TEP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "references", "van-phong.json")
MARKER = re.compile(r"\[(?:S|N)\d+(?:\s*[,;]\s*(?:S|N)?\d+)*\]")
COUNTER = "↳ Phản chứng"
TEN = {"VP-NOI-BO": "từ nội bộ", "VP-TU-CAM": "từ cấm", "VP-NHAN": "nhãn khuyến nghị", "VP-THUAT-NGU": "thuật ngữ chưa chuẩn",
       "VP-NGAY": "định dạng ngày", "VP-QUY": "định dạng quý", "VP-THANG": "định dạng tháng",
       "VP-THANG-NGOAC": "tháng/năm trơ trọi trong ngoặc", "VP-SO": "định dạng số", "VP-CHAM-PHAY": "dấu chấm phẩy nối câu",
       "VP-MANH": "dấu hai chấm liệt kê cụt", "VP-LAP-CUM": "lặp cụm chuyển ý", "VP-CAU-DAI": "câu dài"}
NHOM = (("tu_noi_bo", "VP-NOI-BO"), ("tu_cam", "VP-TU-CAM"), ("nhan", "VP-NHAN"), ("thuat_ngu", "VP-THUAT-NGU"))
_CFG = {}
_KHONG_KIEM_TU_DIEN = object()


def cau_hinh(path=None):
    """Cấu hình references/van-phong.json (đọc một lần mỗi đường dẫn)."""
    path = path or TEP
    if path not in _CFG:
        with open(path, encoding="utf-8") as f:
            _CFG[path] = json.load(f)
    return _CFG[path]


def bat(cfg=None):
    """True khi role_render kiểm văn phong: `bat` của cấu hình và RT_VAN_PHONG khác 'tat' (kiểm thử phát lại câu cũ đặt 'tat')."""
    cfg = cfg or cau_hinh()
    return bool(cfg.get("bat")) and os.environ.get("RT_VAN_PHONG") != "tat"


def sach(text):
    """Chữ để kiểm: NFC, bỏ dấu nguồn [Sx], [S1, S2], [Nx]; giữ xuống dòng, gộp khoảng trắng trong dòng."""
    t = unicodedata.normalize("NFC", str(text or "")).replace("\r\n", "\n").replace("\r", "\n")
    t = MARKER.sub("", t)
    return "\n".join(re.sub(r"\s+(?=[,.;:!?…)])", "", " ".join(x.split())) for x in t.split("\n"))


def _trich(t, a, b, pad=24):
    s, e = max(0, a - pad), min(len(t), b + pad)
    return ("…" if s > 0 else "") + t[s:e].strip() + ("…" if e < len(t) else "")


def _muc(quy_tac, nguon, t, a, b, goi_y):
    return {"quy_tac": quy_tac, "ten": TEN[quy_tac], "nguon": nguon, "trich": _trich(t, a, b), "goi_y": goi_y}


# --------------------------------------------------------------------------------------------------------------- từ
def _rx(e):
    return re.compile(e["mau"], 0 if e.get("hoa") else re.I)


def _tu(t, cfg):
    out = []
    for nhom, quy_tac in NHOM:
        for e in cfg.get(nhom) or []:
            for m in _rx(e).finditer(t):
                out.append(_muc(quy_tac, e.get("nguon", ""), t, m.start(), m.end(), e["goi_y"]))
    return out


# --------------------------------------------------------------------------------------------------------------- định dạng
LA_MA = {"I": 1, "II": 2, "III": 3, "IV": 4}
VAN_BAN = re.compile(r"(?i)(?:thông tư|nghị định|nghị quyết|quyết định|công văn|chỉ thị|số)\s*$")
THANG_TRO = re.compile(r"(?<![\w/.,(\-–])(0?[1-9]|1[0-2])/((?:19|20)\d\d)(?![\w/])")
THANG_MOT_CHU_SO = re.compile(r"(\btháng\s+(?:\d{1,2}(?:\s*[–\-,]\s*|\s+và\s+))?)([1-9])/(?=(?:19|20)\d{2}\b(?!/))", re.I)


def _vn(s):
    """Số kiểu Anh (dấu phẩy phân nghìn, dấu chấm thập phân) sang kiểu Việt."""
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _dinh_dang(t):
    out = []
    add = lambda q, n, m, g: out.append(_muc(q, n, t, m.start(), m.end(), g))  # noqa: E731
    for m in re.finditer(r"(?<![\d/.\-])((?:19|20)\d\d)-(\d{1,2})-(\d{1,2})(?![\d\-])", t):
        add("VP-NGAY", "F2, B20", m, f"viết {int(m.group(3)):02d}/{int(m.group(2)):02d}/{m.group(1)} (DD/MM/YYYY)")
    for m in re.finditer(r"(?<![\d/.\-])(\d{1,2})([.\-])(\d{1,2})\2((?:19|20)\d\d)(?![\d\-])(?![.,]\d)", t):
        add("VP-NGAY", "F2, B20", m, f"viết {int(m.group(1)):02d}/{int(m.group(3)):02d}/{m.group(4)} (DD/MM/YYYY)")
    for m in re.finditer(r"(?<![\d/.])(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)(?![\d/])", t):
        if len(m.group(1)) == 1 or len(m.group(2)) == 1:
            add("VP-NGAY", "F2", m, f"viết {int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)} (DD/MM/YYYY)")
    for m in re.finditer(r"\b((?:19|20)\d\d)\s?Q([1-4])\b", t):
        add("VP-QUY", "F2, B20", m, f"viết Q{m.group(2)}/{m.group(1)}")
    for m in re.finditer(r"\bQ([1-4])[ .\-]((?:19|20)\d\d)\b", t):
        add("VP-QUY", "F2, B20", m, f"viết Q{m.group(1)}/{m.group(2)}")
    for m in re.finditer(r"(?i)\bquý\s+(IV|I{1,3}|[1-4])\s*/\s*((?:19|20)\d\d)\b", t):
        q = LA_MA.get(m.group(1).upper(), m.group(1))
        add("VP-QUY", "F2, B20", m, f"viết Q{q}/{m.group(2)}")
    for m in re.finditer(r"\(\s*(?:tháng\s+)?(\d{1,2})/((?:19|20)\d\d)\s*\)", t):
        add("VP-THANG-NGOAC", "F2, A10, B14", m, f"viết thành cụm tự nhiên, ví dụ 'công bố vào tháng {int(m.group(1)):02d}/{m.group(2)}'")
    for m in re.finditer(r"(?<![\w/.,(\-])(\d{1,2})/((?:19|20)\d\d)(?![\w/])", t):
        mo = int(m.group(1))
        if not 1 <= mo <= 12 or VAN_BAN.search(t[:m.start()]):
            continue
        if re.search(r"(?i)tháng\s+(?:\d{1,2}(?:\s*[–\-,]\s*|\s+và\s+))?$", t[:m.start()]):   # 'tháng 12/2026', 'tháng 11–12/2026'
            if len(m.group(1)) == 1:
                add("VP-THANG", "F2", m, f"viết tháng {mo:02d}/{m.group(2)} (MM/YYYY)")
            continue
        add("VP-THANG", "F2, B14", m, f"viết 'tháng {mo:02d}/{m.group(2)}'")
    for rx in (r"(?<![\w.,])\d{1,3}(?:,\d{3})+\.\d+(?!\d)(?![.,]\d)", r"(?<![\w.,])\d{1,3}(?:,\d{3}){2,}(?!\d)(?![.,]\d)",
               r"(?<![\w.,])\d{1,3},\d{3}(?=\s?(?:đ\b|đồng|cp\b|cổ phiếu))"):
        for m in re.finditer(rx, t):
            add("VP-SO", "F2", m, f"viết {_vn(m.group(0))} (dấu chấm phân nghìn, dấu phẩy thập phân)")
    for m in re.finditer(r"(?<![\w.,/])\d+\.\d{1,2}(?![\d/])(?![.,]\d)", t):
        add("VP-SO", "F2", m, f"viết {m.group(0).replace('.', ',')} (dấu phẩy thập phân)")
    return out


def _dau_cau(t, cfg):
    out = []
    for m in re.finditer(";", t):
        out.append(_muc("VP-CHAM-PHAY", "F1, A9, B3", t, m.start(), m.end(), "tách thành các câu đơn độc lập, không nối bằng dấu chấm phẩy"))
    nhan = (cfg.get("manh_liet_ke") or {}).get("nhan") or []
    if nhan:
        rx = re.compile(r"(?<!\w)(" + "|".join(re.escape(x) for x in nhan) + r")\s*:", re.I)
        for m in rx.finditer(t):
            out.append(_muc("VP-MANH", "F1, A7, B10", t, m.start(), m.end(),
                            f"bỏ nhãn '{m.group(1)}:', viết câu đủ chủ ngữ – vị ngữ (ví dụ 'LNST công ty mẹ tăng gấp đôi nhờ …')"))
    return out


# --------------------------------------------------------------------------------------------------------------- câu
_CAU_END = re.compile(r"(?<=[.!?…])\s+(?=\S)")


def cau(text, tach_hai_cham=False):
    """Các câu của một đoạn chữ (đã bỏ dấu nguồn): tách ở dấu kết câu có khoảng trắng sau, ở xuống dòng và ở '↳'. tach_hai_cham: ô luận
    điểm ('<ý chính>: <giải thích>'): ý chính là một câu riêng (F2 in ý chính thành tiêu đề)."""
    out = []
    for k, seg in enumerate(re.split(r"\n|↳", sach(text))):
        seg = seg.strip()
        if not seg:
            continue
        if tach_hai_cham and k == 0 and ": " in seg:
            head, _, seg = seg.partition(": ")
            out.append(head.strip())
        out += [s.strip() for s in _CAU_END.split(seg) if s.strip()]
    return out


def so_chu(s):
    """Số chữ (từ) của một câu: các mảnh cách nhau bởi khoảng trắng có chữ cái hay chữ số."""
    return sum(1 for w in sach(s).split() if re.search(r"\w", w))


def _cau_dai(text, cfg, tach_hai_cham):
    toi_da = cfg.get("so_chu_toi_da", 25)
    out = []
    for s in cau(text, tach_hai_cham):
        n = so_chu(s)
        if n > toi_da:
            out.append({"quy_tac": "VP-CAU-DAI", "ten": TEN["VP-CAU-DAI"], "nguon": "F1, A9, B2",
                        "trich": (s[:90] + "…") if len(s) > 90 else s, "so_chu": n,
                        "goi_y": f"câu {n} chữ: ngắt thành câu dưới {toi_da} chữ"})
    return out


# --------------------------------------------------------------------------------------------------------------- kiểm
def kiem(text, cfg=None, tach_hai_cham=False, sector_key=_KHONG_KIEM_TU_DIEN):
    """{loi: [mục], canh_bao: [mục]} của một đoạn chữ; mục = {quy_tac, ten, nguon, trich, goi_y}."""
    cfg = cfg or cau_hinh()
    t = sach(text)
    loi = _tu(t, cfg) + _dinh_dang(t) + _dau_cau(t, cfg)
    canh_bao = _cau_dai(text, cfg, tach_hai_cham)
    td = cfg.get("tu_dien", {}) if sector_key is not _KHONG_KIEM_TU_DIEN else {}
    for phat_hien in tu_dien.kiem(text, sector_key, cfg=td):
        loai = phat_hien["loai"]
        ten = {"cam": "chuyên viên hầu như không dùng", "bien_the": "cần dùng tên chuẩn",
               "ngoai_tu_dien": "chưa có trong từ điển"}[loai]
        if loai == "bien_the" and not phat_hien["da_duyet"]:
            ten = "có cách gọi khác"
        muc = {"quy_tac": "VP-TU-DIEN", "ten": ten, "nguon": "G19b", "trich": phat_hien["cum"],
               "goi_y": " / ".join(phat_hien["goi_y"])}
        (loi if td.get("chan") and tu_dien.chan(phat_hien) else canh_bao).append(muc)
    gm = os.environ.get("RT_GIONG_MAY")
    if sector_key is not _KHONG_KIEM_TU_DIEN and gm != "tat":
        dich = loi if gm == "chan" else canh_bao
        for muc in giong_may.kiem(text, sector_key):
            dich.append(dict(muc, quy_tac="VP-GIONG-MAY", ten="dấu hiệu giọng máy", nguon="G28"))
    return {"loi": loi, "canh_bao": canh_bao}


def kiem_tai_lieu(doan, cfg=None, sector_key=_KHONG_KIEM_TU_DIEN):
    """Kiểm nhiều đoạn của cùng một bài: `doan` là [(khoá, chữ, tach_hai_cham)]; trả {khoá: {loi, canh_bao}} (chỉ khoá có mục), thêm
    luật cấp bài VP-LAP-CUM (cụm chuyển ý lặp quá `toi_da` lần: các lần sau bị bắt ở đoạn chứa nó)."""
    cfg = cfg or cau_hinh()
    out = {}
    dem = {}
    for khoa, chu, tach in doan:
        kq = kiem(chu, cfg, tach, sector_key)
        t = sach(chu)
        for e in cfg.get("lap_cum") or []:
            for m in _rx(e).finditer(t):
                dem[e["id"]] = dem.get(e["id"], 0) + 1
                if dem[e["id"]] > e.get("toi_da", 1):
                    kq["loi"].append(_muc("VP-LAP-CUM", e.get("nguon", ""), t, m.start(), m.end(),
                                          f"cụm đã dùng {e.get('toi_da', 1)} lần trong bài: {e['goi_y']}"))
        if kq["loi"] or kq["canh_bao"]:
            out[khoa] = kq
    return out


def _cac_o_chu(answers, slots):
    meta = {s["id"]: s for s in slots or []} if slots is not None else None
    for sid, text in answers.items():
        if not isinstance(text, str) or not text.strip():
            continue
        s = meta.get(sid) if meta is not None else {}
        if meta is not None and (s is None or s.get("choices") is not None):
            continue
        yield sid, text, (s or {}).get("kind") == "judgment"


def kiem_cac_o(answers, slots=None, cfg=None, sector_key=_KHONG_KIEM_TU_DIEN):
    """Kiểm ô chữ của một lượt render, bỏ ô lựa chọn và ô không phải chữ."""
    return kiem_tai_lieu(_cac_o_chu(answers, slots), cfg, sector_key)


def sua_tu_dien(answers, slots, sector_key):
    """Sửa tên gọi trong ô chữ trước khi kiểm. Ô lựa chọn giữ nguyên."""
    return {**answers, **{sid: tu_dien.sua(text, sector_key) for sid, text, _ in _cac_o_chu(answers, slots)}}


def sua_thang(answers, slots):
    """Thêm số 0 vào tháng một chữ số và thêm chữ 'tháng' trước MM/YYYY đứng trơ trong ô lời văn."""
    def mot(text):
        text = THANG_MOT_CHU_SO.sub(r"\g<1>0\2/", text)
        for m in reversed(list(THANG_TRO.finditer(text))):
            truoc = text[:m.start()]
            if not VAN_BAN.search(truoc) and not re.search(r"(?i)tháng\s+(?:\d{1,2}(?:\s*[–\-,]\s*|\s+và\s+))?$", truoc):
                text = f"{truoc}tháng {int(m[1]):02d}/{m[2]}{text[m.end():]}"
        return text
    return {**answers, **{sid: mot(text) for sid, text, _ in _cac_o_chu(answers, slots)}}


def mo_ta(m):
    """Một dòng mô tả mục (cho retry_block và bảng chấm)."""
    if m["quy_tac"] == "VP-GIONG-MAY":
        return giong_may.mo_ta(m)
    if m["quy_tac"] == "VP-TU-DIEN":
        loi = f'cụm "{m["trich"]}" {m["ten"]}'
        return loi + (f'; thay bằng: {m["goi_y"]}' if m["goi_y"] else "")
    return f"{m['ten']} ({m['quy_tac']}, {m['nguon']}): \"{m['trich']}\" → {m['goi_y']}"


def ly_do_retry(kq):
    """{slot_id: [mô tả lỗi cứng]} từ kết quả kiem_cac_o; ô chỉ có cảnh báo thì không có."""
    def mo_ta_loi(m):
        if m["quy_tac"] == "VP-GIONG-MAY":
            return giong_may.mo_ta(m)
        if m["quy_tac"] == "VP-TU-DIEN":
            text = f'Cụm “{m["trich"]}”. văn phong: {m["ten"]} (VP-TU-DIEN, G19b).'
            return text + (f' Có thể dùng {m["goi_y"]}.' if m["goi_y"] else "")
        return "văn phong: " + mo_ta(m)

    return {k: [mo_ta_loi(m) for m in v["loi"]] for k, v in kq.items() if v["loi"]}


def tom_tat(kq):
    """Tóm tắt cho kết quả role_render: {loi: {ô: [mô tả]}, canh_bao: {ô: [mô tả]}} hoặc None."""
    if not kq:
        return None
    return {"loi": {k: [mo_ta(m) for m in v["loi"]] for k, v in kq.items() if v["loi"]} or None,
            "canh_bao": {k: [mo_ta(m) for m in v["canh_bao"]] for k, v in kq.items() if v["canh_bao"]} or None}


# --------------------------------------------------------------------------------------------------------------- Việc 3, 4
def so_vn(x, d):
    """Số in kiểu Việt: dấu chấm phân nghìn, dấu phẩy thập phân, d chữ số lẻ."""
    return _vn(f"{x:,.{d}f}")


def _gia_tri(s):
    try:
        return float(s.replace(".", "").replace(",", "."))
    except ValueError:
        return None


def chuan_so(tok):
    """Mảnh số của một lỗi ('−523,5%', '118.') về dạng so được: bỏ khoảng trắng, dấu +/−/-, '%' và dấu câu cuối."""
    s = str(tok or "").strip().lstrip("+-−").rstrip(".,;:)").rstrip("%").strip()
    return s


def cach_in_nguong(so):
    """Các cách in số Việt đúng bằng ngưỡng (bỏ dấu âm, 0–3 chữ số lẻ, không làm tròn mất giá trị): 523,5 → {523,5; 523,50; 523,500};
    118 → {118; 118,0; 118,00; 118,000}; 1400 → {1.400; 1.400,0; …}."""
    x = abs(float(so))
    out = set()
    for d in range(4):
        s = so_vn(x, d)
        if _gia_tri(s) is not None and abs(_gia_tri(s) - x) < 1e-9:
            out.add(s)
    return out


def nguong_theo_o(records, cfg=None):
    """Cách in ngưỡng từ ý 7 của bản ghi đã đạt, cho ô cùng id và ô điều kiện chung."""
    cfg = cfg or cau_hinh()
    ng = cfg.get("nguong_y7") or {}
    if not ng.get("bat") or not isinstance(records, list):
        return {}
    rx = re.compile(ng.get("o") or r"^th\.J\d+$")
    out = {}
    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not rx.match(r["id"]):
            continue
        ns = r.get("y7_nguong_sai")
        so = ns.get("so") if isinstance(ns, dict) else None
        if isinstance(ns, dict) and isinstance(ns.get("bien"), str) and isinstance(so, (int, float)) and not isinstance(so, bool):
            out.setdefault(r["id"], set()).update(cach_in_nguong(so))
    if out and ng.get("o_tong_hop"):
        out[ng["o_tong_hop"]] = set().union(*out.values())
    return out


def so_cua_loi(x):
    """Số mà một lỗi của ZT-72 hay ZT-61 nêu: `data.number` (ZT-72), hoặc 'number <số> …' của chi tiết (ZT-61); None khi không có."""
    data = x.get("data") or {}
    if data.get("number") is not None:
        return str(data["number"])
    m = re.match(r"(?:number|level) (\S+)", str(x.get("detail") or x.get("message") or ""))
    return m.group(1).rstrip(":") if m else None


def _bo_qua(slot, x, cfg, nguong, them=None):
    if x.get("rule") == "R-TH-CARD-SENTENCES" or (
            x.get("rule") == "SLOT_TOO_LONG" and (slot or "").endswith((".tieu_de", ".y_chinh"))):
        return "canh_bao_do_dai"
    cd = cfg.get("bo_loi_cum_de_xuat") or {}
    if cd.get("bat"):
        if x.get("rule") in (cd.get("luat") or []):
            return "cum_de_xuat"
        c8 = cd.get("c8") or {}
        txt = str(x.get("detail") or x.get("message") or "")
        if c8 and x.get("rule") == c8.get("luat") and c8.get("chu") and c8["chu"] in txt:
            return "cum_de_xuat"
        # Thông báo bị ZT-61 cắt ('the sentence must…'): dạng đòi cụm nhận theo chữ đầu (`dau_cat`); dạng 'metric …' (ghi sai phần) giữ.
        if (c8 and x.get("rule") == c8.get("luat") and txt.rstrip().endswith("…")
                and txt.lstrip().startswith(tuple(c8.get("dau_cat") or ()))):
            return "cum_de_xuat"
    ng = cfg.get("nguong_y7") or {}
    if ng.get("bat") and nguong and slot in nguong and x.get("rule") in (ng.get("luat") or []):
        tok = so_cua_loi(x)
        if tok is not None and chuan_so(tok) in nguong[slot]:
            return "nguong_y7"
    # Lô 3 (09/12/2026): số được nhận của ô (lib/so_duoc_phep: ngưỡng luật định, số có trong gói đúng một nguồn), cùng các luật số
    if them and slot in them and x.get("rule") in (ng.get("luat") or []):
        tok = so_cua_loi(x)
        if tok is not None and chuan_so(tok) in them[slot]:
            return them[slot][chuan_so(tok)]
    return None


def loc_bao_cao(report, nguong=None, cfg=None, them=None):
    """Báo cáo sa_render (ZT-72) sau khi bỏ: lỗi đòi cụm 'đề xuất của AI' (ô và khung), lỗi số của ngưỡng ý 7 ở đúng ô cùng id.
    Trả (báo cáo mới, [mục đã bỏ]). Hết lỗi ô và lỗi khung thì verdict 'pass' (mọi lỗi chặn của ZT-61 đều là lỗi ô hay lỗi khung);
    còn lỗi thì dựng lại `retry` chỉ cho các ô còn lỗi, gợi ý của lỗi đã bỏ không còn trong retry_block."""
    cfg = cfg or cau_hinh()
    bo, failed, skel = [], [], []
    for s in report.get("failed_slots") or []:
        sid = s.get("slot_id") or s.get("id")
        giu = []
        for x in s.get("failures") or []:
            why = _bo_qua(sid, x, cfg, nguong, them)
            if why:
                bo.append({"slot": sid, "rule": x.get("rule"), "detail": x.get("detail"), "ly_do": why})
            else:
                giu.append(x)
        if giu:
            failed.append(dict(s, failures=giu))
    for k in report.get("skeleton_findings") or []:
        why = _bo_qua(None, {"rule": k.get("rule"), "detail": k.get("message")}, cfg, None)
        if why:
            bo.append({"slot": None, "rule": k.get("rule"), "detail": k.get("message"), "line": k.get("line"), "ly_do": why})
        else:
            skel.append(k)
    if not bo:
        return report, []
    new = dict(report, failed_slots=failed, skeleton_findings=skel)
    if not failed:
        new["retry"] = None
        if not skel:
            new["verdict"] = "pass"
        return new, bo
    old = report.get("retry") or {}
    lines = str(old.get("block") or "").rstrip("\n").split("\n")
    head, body = (lines[0] if lines else ""), lines[1:]
    con = {f.get("slot_id"): f for f in failed}
    keep = []
    for line in body:
        sid = line.split(" | ", 1)[0]
        f = con.get(sid)
        if f is None:
            continue
        pre, sep, _ = line.rpartition(" | lỗi: ")
        if sep:
            line = pre + sep + "; ".join(dict.fromkeys(x.get("hint_vi") or "" for x in f["failures"]))
        keep.append(line)
    new["retry"] = {"slots": [x for x in old.get("slots") or [] if x in con], "drop": [x for x in old.get("drop") or [] if x in con],
                    "block": "\n".join([head] + keep) + "\n", "possible": not skel}
    return new, bo


# --------------------------------------------------------------------------------------------------------------- lô 4: tự sửa
# Lô 4 (09/12/2026; IDC, PVS 08/12 treo ở attention vì thừa câu giải thích, ô quá số ký tự, số ngoài dữ kiện): hàm thuần dựng câu thay
# thế; role_render chọn câu đầu tiên mà bộ kiểm ô không thêm lỗi mới. Không thêm chữ, không đổi số: chỉ bỏ câu hay mệnh đề cuối.
DAU_NGUON = re.compile(r"\[S\d+(?:\s*[,;]\s*S\d+)*\]")
# Mệnh đề đẳng lập cuối câu (bỏ được mà phần trước còn nghĩa) mở bằng các chỗ nối này; chỗ cắt cho vừa độ dài thêm các chỗ nối phụ.
NOI_GHEP = (", ", " và ", " hoặc ", " còn ", " nhưng ", " trong khi ")
NOI_CAT = NOI_GHEP + (" nên ", " vì ", " do ", " nhờ ", " khi ", " để ")
# Số liệu như ZT-72 đọc (ZT-33, ZT-61): không là năm, ngày, kỳ (2026F, Q3/2026, 01/2027), số trong dấu nguồn hay số đếm nhỏ (số nguyên
# không quá 31, không %): các số đó không cần dấu nguồn.
SO_LIEU = re.compile(r"(?<![\w\[/.,−+-])[−+-]?\d+(?:[.,]\d+)*(?:\s?%)?(?![\w/]|[.,]\d)")


def tu_sua_bat(cfg=None):
    """True khi role_render tự sửa trước khi render (`tu_sua.bat` của cấu hình, mặc định bật)."""
    cfg = cfg or cau_hinh()
    return bool((cfg.get("tu_sua") or {}).get("bat", True))


def cong_bien_tap_bat(cfg=None):
    """Lô 7: True khi cổng của lần render cuối cho bài chỉ còn lỗi văn phong, luật ô vào kho kèm cờ VAN_PHONG_CAN_BIEN_TAP
    (`cong_bien_tap.bat` của cấu hình, mặc định bật; RT_CONG_BIEN_TAP=tat tắt ở máy)."""
    cfg = cfg or cau_hinh()
    return bool((cfg.get("cong_bien_tap") or {}).get("bat", True)) and os.environ.get("RT_CONG_BIEN_TAP") != "tat"


def do_dai(text):
    """Số ký tự của một ô như ZT-72 đếm (SLOT_TOO_LONG): NFC, xuống dòng chuẩn, bỏ khoảng trắng hai đầu; tính cả dấu nguồn."""
    return len(unicodedata.normalize("NFC", str(text or "").replace("\r\n", "\n").replace("\r", "\n")).strip())


def cau_vi_tri(text, a=0, b=None):
    """[(đầu, cuối)] các câu của đoạn text[a:b] (vị trí trong text, cuối gồm dấu kết câu): tách ở dấu kết câu có khoảng trắng sau, như
    luan_diem._sentences đếm câu."""
    b = len(text) if b is None else b
    out, s = [], a
    for m in re.finditer(r"(?<=[.!?…])\s+(?=\S)", text[a:b]):
        if text[s:a + m.start()].strip():
            out.append((s, a + m.start()))
        s = a + m.end()
    e = a + len(text[a:b].rstrip())
    if text[s:e].strip():
        out.append((s, e))
    return out


def so_lieu(text):
    """[(chữ, đầu, cuối, giá trị, số chữ số lẻ)] các số liệu của một ô (số Việt: dấu chấm phân nghìn, dấu phẩy thập phân), bỏ năm, ngày,
    kỳ, số trong dấu nguồn và số đếm nhỏ (số nguyên ≤ 31 không có %)."""
    out = []
    for m in SO_LIEU.finditer(str(text or "")):
        tok = m.group(0)
        so = tok.rstrip("%").strip().lstrip("+").replace("−", "-")
        le = len(so.split(",", 1)[1]) if "," in so else 0
        try:
            v = float(so.replace(".", "").replace(",", "."))
        except ValueError:
            continue
        nguyen = le == 0 and "%" not in tok
        if nguyen and "." not in so and (abs(v) <= 31 or 1900 <= v <= 2100):
            continue
        out.append((tok, m.start(), m.end(), v, le))
    return out


def _chia_phan(text):
    """[(đầu, cuối)] các phần của một ô: trước và sau '↳' (dòng Phản chứng là phần riêng), mỗi dòng một phần."""
    out, s = [], 0
    for m in re.finditer(r"\n|↳", text):
        out.append((s, m.start()))
        s = m.end() if m.group(0) == "\n" else m.start()
    out.append((s, len(text)))
    return [(a, b) for a, b in out if text[a:b].strip()]


def _cau_chua(text, i):
    """(đầu, cuối) của câu chứa vị trí i (trong phần chứa nó), cuối không gồm dấu kết câu."""
    for a, b in _chia_phan(text):
        if a <= i < b:
            for s, e in cau_vi_tri(text, a, b):
                if s <= i < e:
                    while e > s and text[e - 1] in ".!?…":
                        e -= 1
                    return s, e
    return None


def _mat_dau(text, s, p, e):
    """True khi cắt câu text[s:e] ở vị trí p làm một số trước p mất dấu nguồn: số không có dấu nguồn nào giữa nó và p mà câu gốc có
    dấu nguồn sau nó (ZT-72 nhận mọi dấu nguồn sau số trong cùng câu)."""
    for tok, a, b, _, _ in so_lieu(text[s:p]):
        sau_cat = DAU_NGUON.search(text, s + b, e)
        if sau_cat and not DAU_NGUON.search(text, s + b, p):
            return True
    return False


def ung_vien_bo_menh_de(text, a, b, noi=NOI_GHEP):
    """Câu thay thế khi bỏ mệnh đề cuối câu chứa đoạn text[a:b] (một số liệu): bỏ từ một chỗ nối đẳng lập (`noi`) trước số tới hết câu
    (giữ dấu kết câu), mệnh đề đầu câu không bỏ; phần còn lại có ít nhất 4 chữ. Ngắn nhất trước. Trả [(chữ mới, (đầu, cuối) đã bỏ)]."""
    se = _cau_chua(text, a)
    if not se:
        return []
    s, e = se
    out = []
    for n in noi:
        i = text.find(n, s, a)
        while 0 <= i < a:
            truoc = text[s:i]
            if i > s and so_chu(truoc) >= 4 and not _mat_dau(text, s, i, e):
                out.append((text[:i].rstrip(" ,;") + text[e:], (i, e)))
            i = text.find(n, i + 1, a)
    out.sort(key=lambda x: x[1][1] - x[1][0])
    seen, uniq = set(), []
    for t, span in out:
        if t not in seen:
            seen.add(t)
            uniq.append((t, span))
    return uniq


def ung_vien_rut_gon(text, toi_da, cau_toi_thieu=1):
    """Câu thay thế không quá `toi_da` ký tự (do_dai) của một đoạn chữ không có '↳': bỏ câu cuối ở ranh giới câu trước, rồi cắt ở chỗ nối
    mệnh đề (NOI_CAT) của câu cuối còn giữ, thêm dấu chấm; còn ít nhất `cau_toi_thieu` câu; không cắt giữa số, không làm số mất dấu
    nguồn. Thứ tự: ranh giới câu (dài trước), rồi mệnh đề (dài trước)."""
    spans = cau_vi_tri(text)
    if do_dai(text) <= toi_da or not spans:
        return []
    cau, menh_de = [], []
    for k in range(len(spans) - 1, max(cau_toi_thieu, 1) - 1, -1):
        t = text[:spans[k - 1][1]].rstrip()
        if do_dai(t) <= toi_da:
            cau.append(t)
    for j in range(max(cau_toi_thieu, 1) - 1, len(spans)):
        s, e = spans[j]
        while e > s and text[e - 1] in ".!?…":
            e -= 1
        for n in NOI_CAT:
            i = text.find(n, s, e)
            while 0 <= i < e:
                t = text[:i].rstrip(" ,;:") + "."
                if i > s and so_chu(text[s:i]) >= 4 and do_dai(t) <= toi_da and not _mat_dau(text, s, i, e):
                    menh_de.append(t)
                i = text.find(n, i + 1, e)
    menh_de.sort(key=len, reverse=True)
    return list(dict.fromkeys(cau + menh_de))


LOI_DO_DAI = ("SLOT_TOO_LONG",)


def ha_loi_do_dai(report):
    """Lần render thêm của role_render (lô 4): báo cáo sa_render mà lỗi còn lại CHỈ là ô quá số ký tự (LOI_DO_DAI), không lỗi khung, thì
    bỏ các lỗi đó (verdict 'pass', bài vẫn qua tầng A như mọi bài). Trả (báo cáo, {ô: [lỗi đã hạ]}); còn lỗi khác thì giữ nguyên."""
    failed = report.get("failed_slots") or []
    xs = [(s.get("slot_id") or s.get("id"), x) for s in failed for x in s.get("failures") or []]
    if not xs or report.get("skeleton_findings") or not all(x.get("rule") in LOI_DO_DAI for _, x in xs):
        return report, {}
    ha = {}
    for sid, x in xs:
        ha.setdefault(sid, []).append(f"{x.get('rule')}: {x.get('detail')}")
    return dict(report, failed_slots=[], retry=None, verdict="pass"), ha


# --------------------------------------------------------------------------------------------------------------- lời nhắc của gói
def sua_goi(role, pack, cfg=None):
    """Bước cuối của post_pack: thay trong lời nhắc của gói (phần tĩnh của ZT-71 và phần biến) các chuỗi `loi_nhac.thay` (dòng đòi cụm
    'đề xuất của AI', cột 'đề xuất của AI' của bảng DỮ KIỆN). Không đổi khung, ô, dữ kiện hay doc_id. Trả (gói, thay đổi)."""
    cfg = cfg or cau_hinh()
    ln = cfg.get("loi_nhac") or {}
    block = pack.get("prompt_block") if isinstance(pack, dict) else None
    if not ln.get("bat") or not isinstance(block, dict):
        return pack, []
    n = 0
    for k in ("static", "variable"):
        text = block.get(k)
        if not isinstance(text, str):
            continue
        for e in ln.get("thay") or []:
            n += text.count(e["tu"])
            text = text.replace(e["tu"], e["thanh"])
        block[k] = text
    return pack, ([{"rule": "van_phong_loi_nhac", "thay": n}] if n else [])


__all__ = ["bat", "cach_in_nguong", "cau", "cau_hinh", "cau_vi_tri", "chuan_so", "do_dai", "ha_loi_do_dai", "kiem", "kiem_cac_o",
           "kiem_tai_lieu", "loc_bao_cao", "ly_do_retry", "mo_ta", "nguong_theo_o", "sach", "so_chu", "so_cua_loi", "so_lieu", "so_vn",
           "sua_goi", "tom_tat", "tu_sua_bat", "ung_vien_bo_menh_de", "ung_vien_rut_gon"]
