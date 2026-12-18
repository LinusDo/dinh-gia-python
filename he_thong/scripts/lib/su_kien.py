"""Chất xúc tác của F2 từ lịch sự kiện doanh nghiệp của FIIN (03/12/2026, chủ dự án: ô Chất xúc tác đang trống).

Nguồn: su_kien.csv của bundle (lib/bundle.su_kien_write, bundle_version 7; FIIN.CORPORATEACTION_EVENT, STATUS 1, công bố trong 365 ngày tới
ngày dữ liệu). Khoá `chat_xuc_tac` của references/f2-config.json:
- `loai`: mã sự kiện của FIIN được coi là chất xúc tác (ĐHĐCĐ thường niên AGME, bất thường EGME, lấy ý kiến bằng văn bản BALLOT, báo cáo tài
  chính KQQY, KQCT, cổ tức tiền DIV, phát hành ISS, cổ phiếu quỹ TS, chuyển sàn MOVE); giao dịch nội bộ (DD*), niêm yết bổ sung (AIS) không;
- một sự kiện được ghi khi có ngày sắp tới (ngày giao dịch không hưởng quyền, ngày đăng ký cuối cùng, ngày diễn ra) trong `ngay_toi` ngày sau
  ngày dữ liệu, hoặc vừa công bố trong `ngay_vua_cong_bo` ngày tới ngày dữ liệu;
- câu tiếng Việt dựng theo mẫu cố định từ mã sự kiện, ngày, số (tiêu đề tiếng Anh của FIIN chỉ để đọc kỳ, đợt, tỷ lệ); mỗi câu có ngày công bố
  và nguồn FiinGroup. Không đoán: tiêu đề không đọc được thì câu chỉ còn tên loại sự kiện và ngày.
Hàm thuần: cùng tệp, cùng ngày dữ liệu cho cùng kết quả.
"""
import csv
import datetime as dt
import os
import re

from lib import label

QUY = {"1": "Q1", "2": "Q2", "3": "Q3", "4": "Q4"}
# Đuôi lý do thiếu của ô Chất xúc tác khi bundle có su_kien.csv mà không sự kiện nào trong cửa sổ (lib/f2_md.s_risk in câu khong_co).
KHONG_CO = "lịch sự kiện doanh nghiệp: không có sự kiện trong cửa sổ"
CO_PHAP_LY = "PHAP_LY_CHO_XAC_NHAN"
CO_CHUA_KIEM_PHAP_LY = "PHAP_LY_CHUA_KIEM"
CAU_CHUA_KIEM_PHAP_LY = "Chưa có dữ liệu để kiểm tra tin pháp lý của doanh nghiệp."
CAU_PHAP_LY = "Tin pháp lý liên quan đến doanh nghiệp đang chờ chuyên viên xác nhận."


def _day(v):
    """Ngày ISO hợp lệ (từ năm 1990) hoặc None; ngày giữ chỗ của FIIN (1753, 1953) là không có ngày."""
    s = str(v or "")[:10]
    try:
        d = dt.date.fromisoformat(s)
    except ValueError:
        return None
    return s if d.year >= 1990 else None


def _vn_day(iso):
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def _vn_num(x, places=0):
    s = f"{abs(x):,.{places}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("−" if x < 0 else "") + s


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


def _en_num(s):
    """Số kiểu Anh trong tiêu đề FIIN ('10,000', '67.23') thành số."""
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def _so(x):
    """Số in kiểu Việt: số nguyên không phần lẻ, số lẻ giữ tối đa 2 chữ số."""
    if x is None:
        return None
    return _vn_num(x) if abs(x - round(x)) < 1e-9 else _vn_num(x, 2).rstrip("0").rstrip(",")


def read(bundle_dir, name="su_kien.csv"):
    """Dòng của su_kien.csv; None khi bundle chưa có tệp (bundle dựng trước bundle_version 7)."""
    path = os.path.join(bundle_dir or "", name)
    if not bundle_dir or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def phap_ly(bundle_dir, ticker=None, den_ngay=None):
    """Trạng thái rà soát theo bảng tin pháp lý của bundle và câu cảnh báo dành cho trang đầu."""
    from lib import dai_chung

    moi = bundle_dir and dai_chung.tep(bundle_dir, "phap_ly").exists()
    if moi:
        if not den_ngay or not ticker:
            import json
            try:
                data = json.loads(dai_chung.tep(bundle_dir, "phap_ly").read_text(encoding="utf-8"))
                den_ngay, ticker = den_ngay or data["data_as_of"], ticker or data["ticker"]
            except (OSError, ValueError, TypeError, KeyError):
                return {"trang_thai": "chua_kiem", "tin": [], "co": CO_CHUA_KIEM_PHAP_LY, "cau": CAU_CHUA_KIEM_PHAP_LY}
        tin = dai_chung.tin_phap_ly(bundle_dir, ticker, den_ngay)
    else:
        rows = read(bundle_dir, "phap_ly.csv")
        tin = None if rows is None else [{k: (r.get(k) or "").strip() for k in ("ngay", "tieu_de", "nguon")}
                                         for r in rows if (r.get("tieu_de") or "").strip()]
        # CSV cũ cũng có dòng do người vận hành xác nhận. Tin có tiêu đề pháp lý dùng cùng luật mức độ.
        for r in tin or []:
            hit = dai_chung.phan_muc({"NEWS_TITLE": r["tieu_de"]})
            if hit is None and re.search(dai_chung.PHAP_LY, r["tieu_de"], re.I):
                hit = ("ra_soat", "có thông tin pháp lý cần xác nhận")
            if hit and hit[0] != "nang":
                r.update(muc=hit[0], cau=f"{ticker} {hit[1]} ({r['nguon']}, {_vn_day(r['ngay'])}).")
    if tin is None:
        return {"trang_thai": "chua_kiem", "tin": [], "co": CO_CHUA_KIEM_PHAP_LY, "cau": CAU_CHUA_KIEM_PHAP_LY}
    nang = [r for r in tin if r.get("muc", "nang") == "nang"]
    if not nang:
        return {"trang_thai": "da_kiem", "tin": tin}
    if ticker and os.path.isfile(label.WATCH_FILE):
        import json
        with open(label.WATCH_FILE, encoding="utf-8") as f:
            duyet = ((json.load(f).get("xac_nhan_phap_ly") or {}).get(ticker) or [])
        da_duyet = {(r.get("ngay"), r.get("tieu_de")) for r in duyet
                    if _day(r.get("ngay_duyet")) and str(r.get("nguoi_duyet") or "").strip()
                    and _day(r.get("ngay")) and r["ngay_duyet"] >= r["ngay"]
                    and (not moi or r["ngay_duyet"] <= den_ngay)}
        if all((r["ngay"], r["tieu_de"]) in da_duyet for r in nang):
            return {"trang_thai": "da_xac_nhan", "tin": tin, "xac_nhan": duyet}
        nang = [r for r in nang if (r["ngay"], r["tieu_de"]) not in da_duyet]
    cau = " ".join(r["cau"] for r in nang) if moi else CAU_PHAP_LY
    return {"trang_thai": "cho_xac_nhan", "tin": tin, "co": CO_PHAP_LY, "cau": cau}


def du_kien_phap_ly(bundle_dir, ticker, den_ngay):
    """Đọc trạng thái nguồn của hợp đồng. Quyết định phát hành vẫn dùng phap_ly."""
    rows = read(bundle_dir, "phap_ly.csv")
    if rows is None:
        return {"trang_thai": "chua_kiem", "ly_do": "Bundle thiếu bảng rà soát tin pháp lý.",
                "nguon": None, "ngay_kiem": None}
    import json

    manifest = os.path.join(bundle_dir, "manifest.json")
    info = {}
    if os.path.isfile(manifest):
        try:
            with open(manifest, encoding="utf-8") as f:
                info = (json.load(f).get("extras") or {}).get("phap_ly") or {}
        except (OSError, ValueError):
            pass
    ket_qua = phap_ly(bundle_dir, ticker, den_ngay)
    if ket_qua["trang_thai"] == "chua_kiem":
        return {"trang_thai": "chua_kiem", "ly_do": CAU_CHUA_KIEM_PHAP_LY, "nguon": None, "ngay_kiem": None}
    # Gói lập luận chỉ nhận dữ liệu của bảng chặn đã lọc như trước.
    tin = [{k: r[k] for k in ("ngay", "tieu_de", "nguon")}
           for r in ket_qua["tin"] if r.get("muc", "nang") == "nang"]
    ngay_kiem = info.get("ngay_kiem") or max((_day(r.get("ngay_kiem")) or "" for r in rows), default="") or None
    return {"trang_thai": "co" if tin else "thieu",
            "ly_do": "Có tin pháp lý cần đối chiếu nguồn." if tin else "Bảng rà soát không có tin pháp lý.",
            "nguon": info.get("nguon") or "phap_ly.csv", "ngay_kiem": ngay_kiem, "den_ngay": info.get("den_ngay") or den_ngay,
            "ket_qua": ket_qua["trang_thai"], "tin": tin}


def mo_ta(r):
    """Câu mô tả tiếng Việt của một sự kiện (chưa có ngày công bố, nguồn); None khi mã sự kiện không có mẫu."""
    code, title = (r.get("type") or "").strip().upper(), r.get("event") or ""
    if code == "BOICANH":  # sự kiện sắp tới của thẻ bối cảnh (demo P0 03/12/2026): câu tiếng Việt do thẻ ghi sẵn, nguồn ở cột `nguon`
        return title.strip() or None
    exr, rec, iss = _day(r.get("exright_date")), _day(r.get("record_date")), _day(r.get("issue_date"))
    year = re.search(r"(?:FY\s*)?(\d{4})", title.split(" - ", 1)[-1])
    if code in ("AGME", "EGME"):
        head = "Đại hội đồng cổ đông " + ("thường niên" if code == "AGME" else "bất thường") + (f" năm {year.group(1)}" if year else "")
        parts = ([f"họp ngày {_vn_day(iss)}"] if iss else []) + ([f"ngày đăng ký cuối cùng {_vn_day(rec)}"] if rec else [])
        return head + (": " + ", ".join(parts) if parts else "")
    if code == "BALLOT":
        parts = ([f"ngày đăng ký cuối cùng {_vn_day(rec)}"] if rec else []) + ([f"dự kiến kết thúc ngày {_vn_day(iss)}"] if iss else [])
        return "Lấy ý kiến cổ đông bằng văn bản" + (": " + ", ".join(parts) if parts else "")
    if code in ("KQQY", "KQCT"):
        if "holding company" in title.lower():
            return None  # báo cáo riêng công ty mẹ: đã có báo cáo hợp nhất cùng ngày
        q = re.search(r"Quarter\s+(\d)\s*/\s*(\d{4})", title)
        semi = re.search(r"Semi-?annual\s+(\d{4})", title, re.I)
        fy = re.search(r"(?:FY|Annual)\s+(\d{4})", title)
        ky = (f" {QUY.get(q.group(1), 'quý ' + q.group(1))}/{q.group(2)}" if q else f" bán niên {semi.group(1)}" if semi else
              f" năm {fy.group(1)}" if fy else "")
        return f"Báo cáo tài chính{ky}" + (" đã kiểm toán" if re.search(r"(?i)audited", title) else "")
    if code == "DIV":
        v = _num(r.get("value_per_share"))
        m = re.search(r"dividend\s+(\d{4})\s*-\s*(Year|Interim\s+(\d+))", title, re.I)
        head = "Trả cổ tức tiền mặt" + (f" {_so(v)} đ/cp" if v else "") + (f" đợt {m.group(3)}" if m and m.group(3) else "")
        head += f" năm {m.group(1)}" if m else ""
        parts = ([f"ngày giao dịch không hưởng quyền {_vn_day(exr)}"] if exr else []) + ([f"ngày thanh toán {_vn_day(iss)}"] if iss else [])
        return head + (": " + ", ".join(parts) if parts else "")
    if code == "ISS":
        pct = re.search(r"at\s+([\d.,]+)\s*%", title)
        pair = re.search(r"at\s+([\d.,]+)\s*:\s*([\d.,]+)", title)
        price = re.search(r"VND\s+([\d.,]+)\s*/\s*share", title, re.I)
        if re.search(r"(?i)dividend shares", title):
            head = "Phát hành cổ phiếu trả cổ tức"
        elif re.search(r"(?i)bonus shares", title):
            head = "Phát hành cổ phiếu thưởng"
        elif re.search(r"(?i)existing shareholders", title):
            head = "Chào bán thêm cổ phiếu cho cổ đông hiện hữu"
        elif re.search(r"(?i)\bESOP\b|employee", title):
            head = "Phát hành cổ phiếu cho người lao động"
        else:
            head = "Phát hành thêm cổ phiếu"
        if pct and _en_num(pct.group(1)) is not None:
            head += f" tỷ lệ {_so(_en_num(pct.group(1)))}%"
        elif pair and None not in (_en_num(pair.group(1)), _en_num(pair.group(2))):
            head += f" tỷ lệ {_so(_en_num(pair.group(1)))}:{_so(_en_num(pair.group(2)))}"
        if price and _en_num(price.group(1)):
            head += f", giá {_so(_en_num(price.group(1)))} đ/cp"
        return head + (f": ngày giao dịch không hưởng quyền {_vn_day(exr)}" if exr else "")
    if code == "TS":
        n = re.search(r"([\d,]+)\s+treasury", title)
        verb = ("Đăng ký mua" if re.search(r"(?i)registers to buy", title) else "Đăng ký bán" if re.search(r"(?i)registers to sell", title)
                else "Đã mua" if re.search(r"(?i)\bbought\b", title) else "Đã bán" if re.search(r"(?i)\bsold\b", title) else None)
        if verb is None:
            return "Giao dịch cổ phiếu quỹ"
        return f"{verb} {_so(_en_num(n.group(1)))} cổ phiếu quỹ" if n and _en_num(n.group(1)) else f"{verb} cổ phiếu quỹ"
    if code == "MOVE":
        m = re.search(r"from\s+(\S+)\s+to\s+(\S+)", title)
        return f"Chuyển niêm yết từ {m.group(1)} sang {m.group(2).rstrip('.')}" if m else "Chuyển sàn niêm yết"
    return None


def loai_su_kien(ma, ten):
    """Nhóm loại của lịch FIIN và câu tiếng Việt từ thẻ bối cảnh."""
    ma = (ma or "").strip().upper()
    if ma in ("KQQY", "KQCT"):
        return "BCTC"
    if ma and ma != "BOICANH":
        return ma
    for loai, mau in (
        ("DAI_HOI", r"đại hội(?: đồng)? cổ đông|đhđcđ|general meeting|shareholders'? meeting"),
        ("BCTC", r"báo cáo tài chính|\bbctc\b|financial statement"),
        ("BALLOT", r"lấy ý kiến cổ đông|written ballot"),
        ("ISS", r"phát hành cổ phiếu|phát hành thêm|chào bán.*cổ phiếu|dividend shares|bonus shares"),
        ("DIV", r"cổ tức (?:bằng )?tiền|cash dividend"),
        ("TS", r"cổ phiếu quỹ|treasury shares"),
        ("MOVE", r"chuyển (?:sàn|niêm yết)"),
    ):
        if re.search(mau, ten, re.I):
            if loai == "DAI_HOI":
                if re.search(r"bất thường|extra[- ]?ordinary", ten, re.I):
                    return "EGME"
                if re.search(r"thường niên|\bannual\b", ten, re.I):
                    return "AGME"
            return loai
    return None


def khoa_su_kien(ma, ngay, ten):
    text = " ".join(ten.casefold().split()).rstrip(".")
    text = re.sub(r", (?:ngày|tháng) [\d/]+$", "", text)
    return loai_su_kien(ma, text) or text, ngay


def trung_su_kien(key, da_co):
    if key in da_co:
        return True
    loai, ngay = key
    if loai == "DAI_HOI":
        return sum((ma, ngay) in da_co for ma in ("AGME", "EGME")) == 1
    return loai in ("AGME", "EGME") and ("DAI_HOI", ngay) in da_co


def chat_xuc_tac(rows, as_of, cfg):
    """[mục chất xúc tác] cho ô Chất xúc tác: {group, title, date, sources, timing, nguon_vai, ma, sap_toi}. `rows`: dòng su_kien.csv;
    `cfg`: khoá chat_xuc_tac của f2-config. Sự kiện có ngày sắp tới trong cửa sổ xếp trước (gần nhất trước), rồi sự kiện vừa công bố (mới
    nhất trước); tối đa `toi_da`; cùng loại và ngày chỉ giữ một, ưu tiên lịch FIIN."""
    day0 = dt.date.fromisoformat(as_of)
    toi = (day0 + dt.timedelta(days=int(cfg.get("ngay_toi", 90)))).isoformat()
    vua = (day0 - dt.timedelta(days=int(cfg.get("ngay_vua_cong_bo", 30)))).isoformat()
    loai = set(cfg.get("loai") or [])
    items, seen = [], set()
    for r in sorted(rows or [], key=lambda row: (row.get("type") or "").strip().upper() == "BOICANH"):
        code = (r.get("type") or "").strip().upper()
        pub = _day(r.get("public_date"))
        if code not in loai or not pub or pub > as_of:
            continue
        ahead = sorted(d for d in (_day(r.get(k)) for k in ("exright_date", "record_date", "issue_date")) if d and as_of < d <= toi)
        recent = vua <= pub <= as_of
        if not ahead and not recent:
            continue
        text = mo_ta(r)
        ngay = _day(r.get("issue_date")) or _day(r.get("record_date")) or _day(r.get("exright_date")) or pub
        key = khoa_su_kien(r.get("ma_su_kien") or code, ngay, text) if text else None
        if not key or trung_su_kien(key, seen):
            continue
        seen.add(key)
        items.append({"title": text, "date": None, "sources": (r.get("nguon") or "").strip() or cfg.get("nguon") or "FiinGroup",
                      "timing": f"công bố {_vn_day(pub)}",
                      "nguon_vai": "prepare", "ma": code, "ngay_cong_bo": pub, "sap_toi": ahead[0] if ahead else None,
                      "url": r.get("source") or None})
    items.sort(key=lambda x: (0, x["sap_toi"], x["title"]) if x["sap_toi"] else (1, _neg(x["ngay_cong_bo"]), x["title"]))
    out = items[:int(cfg.get("toi_da", 4))]
    for i, x in enumerate(out, 1):
        x["group"] = f"SK{i}"
    return out


def _neg(iso):
    """Khoá sắp xếp giảm dần theo ngày ISO."""
    return -int(iso.replace("-", ""))


CO_PHIEU_TU_VON_CHU = re.compile(
    r"cổ tức.{0,38}bằng cổ phiếu|cổ tức cổ phiếu|cổ phiếu thưởng|"
    r"trả cổ tức.{0,35}phát hành cổ phiếu|phát hành cổ phiếu.{0,20}trả cổ tức|dividend shares|stock dividend|bonus shares", re.I)
VON_CHU = r"(?:tổng\s+)?vốn chủ(?: sở hữu)?"
TANG_VON_CHU = re.compile(
    rf"\b(?:(?:tăng|bổ sung)\s+(?:quy mô\s+)?{VON_CHU}|{VON_CHU}"
    r"\s+(?:(?:sẽ|đã|được|có thể|không|chưa|hề|chẳng)\s+)*(?:tăng|bổ sung))\b", re.I)
PHU_DINH_VON = re.compile(r"\b(?:không|chưa|chẳng)\s+(?:(?:hề|thể|làm|khiến|giúp|góp phần)\s+)*$", re.I)


def anh_huong_von(ma, text):
    """Phân biệt chuyển mục trong vốn chủ và phát hành thu tiền từ nhà đầu tư."""
    text = str(text or "")
    if CO_PHIEU_TU_VON_CHU.search(text):
        return {"loai_su_kien": "co_tuc_co_phieu" if re.search(r"cổ tức|dividend", text, re.I) else "co_phieu_thuong",
                "tac_dong_von_chu": "khong_doi"}
    loai = loai_su_kien(ma, text)
    if loai == "DIV":
        return {"loai_su_kien": loai, "tac_dong_von_chu": "giam"}
    if loai == "ISS" and re.search(r"\b(?:chào bán|thu về|private placement|rights offering)\b", text, re.I):
        return {"loai_su_kien": loai, "tac_dong_von_chu": "tang_neu_hoan_tat"}
    return {"loai_su_kien": loai, "tac_dong_von_chu": None}


def noi_tang_von_chu(text):
    return any(not PHU_DINH_VON.search(text[:m.start()]) and not re.search(r"\b(?:không|chưa|chẳng)\b", m[0], re.I)
               for m in TANG_VON_CHU.finditer(text))


NHOM_DU_KIEN = {
    "mua_lai_esop": r"mua lại.{0,45}cổ phiếu.{0,26}(?:ESOP|quỹ)|(?:bought|buy|repurchas\w*).{0,55}treasury shares",
    "trai_phieu": r"trái phiếu|bond",
    "gop_von": r"(?<!đóng )\bgóp (?:vốn|[\d.,]+\s*tỷ đồng)|vốn góp|thành lập công ty con",
    "chao_ban": r"chào bán|phát hành.{0,25}(?:cổ phiếu|\bCP\b)|private placement|bổ sung vốn|vốn được bổ sung",
    "huy_dong": r"\bhuy động (?:thành công|[\d.,]+\s*tỷ|vốn quốc tế)|vay hợp vốn",
}


def nhom_du_kien(text):
    return {k for k, mau in NHOM_DU_KIEN.items() if re.search(mau, text or "", re.I)}


def _trang_thai(r, ten):
    ma = str(r.get("issue_status") or "").upper()
    if ma == "P":
        return "kế hoạch"
    if ma == "D" and (_num(r.get("issue_volume")) or 0) > 0:
        return "hoàn tất"
    for trang_thai, mau in (
        ("kế hoạch", r"(?:dự kiến|kế hoạch|chuẩn bị|sẽ) (?:hoàn tất|hoàn thành|công bố kết quả)"),
        ("hoàn tất", r"hoàn tất|hoàn thành|completed"),
        ("kết quả", r"(?:báo cáo|công bố) kết quả|thành công|\bbought\b|\bsold\b|\bkết quả (?:giao dịch|chào bán)|"
         r"đã (?:góp vốn|mua lại|huy động)"),
        ("đăng ký", r"đăng ký|registers? to"),
        ("đã thông qua", r"nghị quyết|phê duyệt|thông qua|approves?"),
        ("đang thực hiện", r"đang (?:thực hiện|chào bán|phát hành)|in progress"),
        ("kế hoạch", r"kế hoạch|dự kiến|phương án|thông báo mua lại|plans? to"),
    ):
        if re.search(mau, ten, re.I):
            return trang_thai
    return None


def nghia_su_kien(r):
    """Đọc thuộc tính đã có của sự kiện và các dấu hiệu rõ trong tiêu đề nguồn."""
    ten = r.get("title") or r.get("event") or r.get("mo_ta") or ""
    if not ten and r.get("method") == "PP":
        ten = "Chào bán cổ phiếu riêng lẻ"
    loai = nhom_du_kien(ten)
    tt = r.get("trang_thai") or _trang_thai(r, ten)
    ngay_giao_dich = _day(r.get("ngay_giao_dich") or r.get("transaction_date"))
    ngay_hoan_tat = _day(r.get("ngay_hoan_tat") or r.get("completion_date"))
    if "mua_lai_esop" in loai and tt in {"kết quả", "hoàn tất"}:
        ngay_giao_dich = ngay_giao_dich or _day(r.get("issue_date"))
    if str(r.get("issue_status") or "").upper() == "D" and tt == "hoàn tất":
        ngay_hoan_tat = ngay_hoan_tat or _day(r.get("issue_date"))
    doi_tuong = r.get("doi_tuong")
    if not doi_tuong:
        for mau, ten_doi_tuong in ((r"cổ phiếu ESOP", "cổ phiếu ESOP"), (r"công ty con", "công ty con"),
                                    (r"trái phiếu", "trái phiếu"), (r"chào bán.{0,22}riêng lẻ", "cổ phiếu chào bán riêng lẻ")):
            if re.search(mau, ten, re.I):
                doi_tuong = ten_doi_tuong
                break
    muc_dich = r.get("muc_dich")
    if not muc_dich and (m := re.search(r"để (cơ cấu nợ|trả nợ|bổ sung vốn|thực hiện ESOP)\b", ten, re.I)):
        muc_dich = m[1]
    return {
        "mo_ta": ten, "nhom": sorted(loai), "trang_thai": tt,
        "ngay_dang_tin": _day(r.get("ngay_dang_tin") or r.get("public_date") or r.get("ngay_cong_bo")),
        "ngay_nghi_quyet": _day(r.get("ngay_nghi_quyet") or r.get("resolution_date")),
        "ngay_giao_dich": ngay_giao_dich, "ngay_hoan_tat": ngay_hoan_tat,
        "doi_tuong": doi_tuong, "muc_dich": muc_dich, "nguon": r.get("source"),
        "khoi_luong_du_kien": _num(r.get("plan_volume")), "khoi_luong_thuc_hien": _num(r.get("issue_volume")),
        **anh_huong_von(r.get("ma_su_kien") or r.get("type"), ten),
    }


def du_kien(bundle_dir, ngay):
    """Danh mục sự kiện đến ngày dữ liệu, giữ ngày công bố tách khỏi ngày thực hiện."""
    rows = []
    for tep in ("news.csv", "su_kien.csv", "share_issues.csv"):
        for r in read(bundle_dir, tep) or ():
            ev = nghia_su_kien(r)
            if not ev["ngay_dang_tin"] or ev["ngay_dang_tin"] > ngay or not ev["mo_ta"]:
                continue
            ev["id"] = f"tin:{r['id']}" if tep == "news.csv" and r.get("id") else f"{tep}:{len(rows) + 1}"
            rows.append(ev)
    # Hai nguồn cùng công bố kết quả mua lại. Lịch giữ ngày giao dịch, tin giữ đúng loại cổ phiếu.
    esop = {e["ngay_dang_tin"]: e for e in rows if e["doi_tuong"] == "cổ phiếu ESOP" and e["trang_thai"] == "kết quả"}
    for ev in rows:
        if "mua_lai_esop" in ev["nhom"] and ev["ngay_giao_dich"] and ev["ngay_dang_tin"] in esop:
            esop[ev["ngay_dang_tin"]]["ngay_giao_dich"] = ev["ngay_giao_dich"]
    return rows


def nhan_ra(text, ev):
    """Nhận lại tin theo ngày và tên, hoặc một cụm từ đặc trưng của tiêu đề."""
    title = str(ev.get("mo_ta") or ev.get("title") or "").casefold()
    cau = text.casefold()
    words = re.findall(r"[^\W\d_]+", title)
    if any(" ".join(words[i:i + 5]) in cau for i in range(len(words) - 4)):
        return True
    pub = _day(ev.get("ngay_cong_bo") or ev.get("ngay"))
    days = {d for d in (pub, _day(ev.get("ngay"))) if d}
    co_ngay = any(d in cau or _vn_day(d) in cau for d in days)
    chung = set(words) & set(re.findall(r"[^\W\d_]+", cau))
    return co_ngay and len(chung - {"của", "và", "tại", "trong", "ngày", "tháng", "về", "đã", "được", "quý"}) >= 3
