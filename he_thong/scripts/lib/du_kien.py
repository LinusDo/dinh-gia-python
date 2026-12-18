"""Nghĩa của dữ kiện đã in và các lỗi có thể quy về đúng một số trong ô."""
import csv
import datetime as dt
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from lib import so_duoc_phep, su_kien, van_phong
from lib.packedit import MARKER, Pack, matches

VAI = {"ho-so", "kqkd", "ptkt", "tin-tuc", "tong-hop"}
DAN_KY_MOI = "Kết quả gần nhất dẫn số quý mới nhất; số 4 quý làm bối cảnh xu hướng."
DAN_NIM = ("Luận điểm về biên lãi hoặc hiệu quả ngân hàng dẫn NIM quý mới nhất nếu có. "
           "Khi so với NIM 4 quý, ghi rõ quý quy năm theo bình quân hai đầu quý và số 4 quý theo FIIN.")
NGANH = {"trung_vi_nganh", "binh_quan_nganh", "ty_so_gop_nganh", "ty_le_ma_nganh", "tong_nganh", "nganh"}
NGUON_DOANH_NGHIEP = {
    "ownership_groups", "subsidiaries_table", "events_calendar", "share_basis", "quarterly_results",
    "scope_change", "earnings_quality", "scores", "z2_document", "s0_khong_s3",
}
QUY = r"\b(?:(20\d{2})Q([1-4])|(?:Q|quý\s+)([1-4]|IV|III|II|I)\s*(?:[./-]|năm)\s*(20\d{2}))\b"
BON_QUY = r"\b(?:4|bốn) quý\b(?! trước)|\b12 tháng gần nhất\b|\bttm\b"
DUOI_LUY_KE = r"(?:T\s*/?\s*20\d{2}|T\b|\s+tháng\s+(?:năm\s+)?20\d{2})\b"
THANG_LUY_KE = rf"\b([369]){DUOI_LUY_KE}"
LUY_KE = rf"\bl(?:ũy|u[ỹy]) kế\b|\b(?:[1-9]|1[012]) tháng\s+đầu năm\b|\b[369]{DUOI_LUY_KE}"
NAM_F = r"\b20\d{2}F\b|\bdự phóng\b"
QUY_CHU = rf"\b{QUY}\b|\bquý(?:\s+[1-4])?\b"
NGAY = r"\b(?:20\d{2}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/20\d{2})\b"
DELTA = re.compile(r"\.(?:yoy(?:_diff)?|qoq|ytd_yoy|change|change_pct|thay_doi|dong_gop)$|"
                   r"\.bridge\.|^bridge\.|^five\.(?:price|volume)_change$|"
                   r"\.(?:npat_parent_growth|revenue_growth)\.|_excess$|\.(?:tin_dung_ytd|tin_dung_yoy)$", re.I)
DONG_TU = re.compile(r"\b(tăng|giảm|cải thiện|xấu đi|phục hồi|thu hẹp|mở rộng)\b", re.I)
SO_SANH = re.compile(r"\b(cao hơn|thấp hơn|vượt)\b", re.I)
GOC_SO_SANH = {
    "cung_ky": "cùng kỳ", "quy_truoc": "quý trước", "dau_nam": "đầu năm",
    "nam_truoc": "năm trước", "binh_quan_4_quy": "bình quân 4 quý trước", "khong_co": "không có",
}
GOC_TRONG_CHU = re.compile(
    r"\b(?:so\s+(?:với\s+)?(?:cùng kỳ|quý trước|đầu năm|năm trước)|từ đầu năm|"
    r"(?:cùng kỳ|quý trước|đầu năm|năm trước)\s+(?=(?:tăng|giảm|thay đổi|đạt)\b)|(?:svck|yoy|qoq|ytd)\b)", re.I)
GOC_VIET_TAT = {"svck": "cung_ky", "yoy": "cung_ky", "qoq": "quy_truoc", "ytd": "dau_nam"}
PHAM_VI_NGAN_HANG = re.compile(r"\b(?:nhóm(?: các)?|[0-9]+|toàn bộ các) ngân hàng\b", re.I)
TANG_SAU_THUE = re.compile(r"\b(?:lnst|lợi nhuận sau thuế|lãi ròng)\b", re.I)
DON_VI = {"bn": "tỷ đồng", "bn_vnd": "tỷ đồng", "fraction_pct": "%", "pct_nam": "%/năm",
          "fraction_pp": "điểm %", "pp": "điểm %", "vnd": "đồng", "x": "lần", "x2": "lần",
          "score": "điểm", "diem": "điểm", "vnd_usd": "đồng/USD", "vnd_per_usd": "đồng/USD",
          "usd_thung": "USD/thùng", "usd_tan": "USD/tấn", "days": "ngày", "shares": "cổ phiếu",
          "count": "số lượng", "mn_usd": "triệu USD", "pctile": "phân vị", "number": "số trong tin",
          "level": "mức", "ty_dong_phien": "tỷ đồng/phiên", "usd_ounce": "USD/ounce",
          "rmb_tan": "RMB/tấn", "cny_tan": "CNY/tấn", "mn_vnd": "triệu đồng",
          "usd_feu": "USD/FEU", "trieu_usd": "triệu USD", "do_c": "°C"}


@lru_cache(maxsize=1)
def tu_dien():
    path = Path(__file__).resolve().parents[2] / "references" / "du-kien.json"
    return json.loads(path.read_text(encoding="utf-8"))


def phien_ban():
    return tu_dien()["phien_ban"]


def phien_ban_cu(front):
    return any(str(front.get(k, "")) != str(v) for k, v in phien_ban().items())


def ghi_phien_ban(markdown):
    """Ghi phiên bản vào đầu bài đã qua kiểm. Phần nội dung giữ nguyên mã băm."""
    end = markdown.find(chr(10) + "---", 3) if markdown.startswith("---" + chr(10)) else -1
    if end < 0:
        return markdown
    dong = chr(10).join(f"{k}: {v}" for k, v in phien_ban().items())
    return markdown[:end] + chr(10) + dong + markdown[end:]


PHAN_RA_DN = {
    "selling_exp": ("Chi phí bán hàng", "selling_expense"),
    "ga_exp": ("Chi phí quản lý", "admin_expense"),
    "fin_expense": ("Chi phí tài chính", "financial_expense"),
    "fin_income": ("Doanh thu tài chính", "financial_income"),
    "jv_income": ("Lãi liên doanh, liên kết", "jv_associates"),
    "other_net": ("Lợi nhuận khác", "other_profit"),
}
PHAN_RA_NH = {
    "net_fee": ("Lãi thuần dịch vụ", "net_fee_income"),
    "other_non_interest": ("Thu nhập ngoài lãi khác", "other_non_interest_income"),
    "opex": ("Chi phí hoạt động", "opex"),
    "provision": ("Chi phí dự phòng", "provision_expense"),
}
PHAN_RA_SAU_THUE = {"tax": ("Thuế thu nhập", "income_tax"), "minority": ("Lợi ích cổ đông không kiểm soát", "npat_minority")}
CO_SO_THI_TRUONG = {"pb": ("bvps", "BVPS", "P/B"), "pe": ("eps", "EPS", "P/E")}
NHAN_PHAN_RA = {
    "revenue": "Doanh thu giữ biên cũ", "margin": "Thay đổi biên lợi nhuận gộp",
    "nii_scale": "Quy mô tài sản sinh lãi", "nim": "Thay đổi NIM",
    "pbt": "Lợi nhuận trước thuế", "npat": "Lợi nhuận sau thuế hợp nhất", "tong": "LNST công ty mẹ",
    "chenh_lech": "Chênh lệch đối chiếu trước thuế chưa tách",
    **{k: ten for nhom in (PHAN_RA_DN, PHAN_RA_NH, PHAN_RA_SAU_THUE) for k, (ten, _) in nhom.items()},
}


def _so_goc(value):
    try:
        so = float(value)
    except (TypeError, ValueError):
        return None
    return so if math.isfinite(so) else None


def _bang_nam(bang, khoa):
    return {ky.replace(" ", ""): {r[khoa]: _so_goc(r["values"][i]) for r in bang.get("rows") or []}
            for i, ky in enumerate(bang.get("columns") or [])}


def _phan_ra_hai_nam(cu, moi, bank, nim_cu, nim_moi):
    """Dấu của các dòng chi phí và thuế lấy như trong L1. Phần của cổ đông thiểu số bị trừ."""
    dong = PHAN_RA_NH if bank else PHAN_RA_DN
    delta = {k: moi[v] - cu[v] for k, (_, v) in {**dong, **PHAN_RA_SAU_THUE}.items()}
    delta["minority"] *= -1
    if bank:
        if not nim_cu or not nim_moi:
            return None
        # Quy mô theo mẫu số của NIM tính ngược từ BCTC năm, cùng quy ước năm với NIM.
        a, b = cu["nii"] / (nim_cu / 100), moi["nii"] / (nim_moi / 100)
        tach = {"nii_scale": (b - a) * nim_cu / 100, "nim": b * (nim_moi - nim_cu) / 100}
    else:
        a, b = cu["net_revenue"], moi["net_revenue"]
        bien_cu, bien_moi = cu["gross_profit"] / a, moi["gross_profit"] / b
        tach = {"revenue": (b - a) * bien_cu, "margin": b * (bien_moi - bien_cu)}
    delta = {**tach, **delta}
    tong = moi["npat_parent"] - cu["npat_parent"]
    pbt = moi["pbt"] - cu["pbt"]
    npat = moi["npat"] - cu["npat"]
    truoc_thue = sum(delta[k] for k in (*tach, *dong))
    if abs(pbt - truoc_thue) > 0.00002:
        # Cột năm ghép có thể giữ tổng báo cáo thực tế khác tổng các dòng chi tiết có sẵn.
        delta["chenh_lech"] = pbt - truoc_thue
    if not all(math.isclose(a, b, rel_tol=0, abs_tol=0.00002) for a, b in (
            (pbt + delta["tax"], npat), (npat + delta["minority"], tong), (sum(delta.values()), tong))):
        return None
    chi_tiet = {}
    if not bank:
        for k, line in (("interest_expense", "interest_expense"), ("fin_expense_other", "other_financial_expense")):
            if cu.get(line) is not None and moi.get(line) is not None:
                chi_tiet[k] = moi[line] - cu[line]
    return {"dong": delta, "chi_tiet": chi_tiet, "tong": tong, "pbt": pbt, "npat": npat}


def phan_ra_du_phong(model, year):
    if not (model or {}).get("usable"):
        return {}
    nam = _bang_nam(model.get("annual") or {}, "line_id")
    ratios = _bang_nam((model.get("ratios") or {}).get("annual") or {}, "ratio")
    bank = (model.get("meta") or {}).get("family") == "bank"
    out = {}
    for goc, ky in ((f"{year - 1}A", f"{year}F"), (f"{year}F", f"{year + 1}F")):
        nim = [next((v for k, v in ratios.get(y, {}).items() if k.startswith("NIM ")), None) for y in (goc, ky)]
        try:
            bang = _phan_ra_hai_nam(nam[goc], nam[ky], bank, *nim)
        except (KeyError, TypeError, ZeroDivisionError):
            continue
        if bang is not None:
            out[ky] = {"goc": goc, **bang}
    return out


def goi_phan_ra(pack, snap, state):
    """Đọc lại lượt L1 đã dùng. Giữ dữ kiện theo kỳ để phục vụ cả kiểm ô và lập luận."""
    from lib import config, luan_diem, qm

    bundle = Path(snap["bundle_dir"])
    bank = snap.get("company_type") == "BANK" or snap.get("sector_key") == "bank"
    ngay = snap["data_as_of"]
    dong_gop = {"nguon": "fundamentals_quarterly.csv"}
    quy = luan_diem.dong_gop(bundle, bank, ngay, snap.get("company_type"), dong_gop)
    luy_ke = _bctc_luy_ke(bundle, quy[0]["quy"] if quy else None)
    model = None
    run_id = (state.get("z2") or {}).get("run_id") or ""
    if re.fullmatch(r"qmt:[0-9a-f]{64}", run_id):
        path = Path(config.ROOT, "runs", snap["snapshot_id"], "z2", "qm", "store", run_id[4:], "run.json")
        if path.is_file():
            stored = json.loads(path.read_text(encoding="utf-8"))
            if stored.get("run_id") == run_id:
                model = stored
    value = (state.get("z2") or {}).get("value") or {}
    methods = value.get("methods") or []
    dinh_gia = {"methods": [m["id"] for m in methods if m.get("id")]}
    if len(methods) == 1 and (loai := CO_SO_THI_TRUONG.get(methods[0].get("id"))):
        boi_so = _so_goc(methods[0].get("multiple"))
        if boi_so and boi_so > 0:
            try:
                gia, _ = qm.close(snap)
            except (OSError, ValueError, RuntimeError):
                pass
            else:
                if math.isfinite(gia) and gia > 0:
                    dinh_gia["ham_y"] = {"bien": loai[0], "ten": loai[1], "phuong_phap": loai[2], "so": gia / boi_so,
                                         "gia": gia, "boi_so": boi_so}
    pack["goc_du_kien"] = {
        "du_phong": phan_ra_du_phong(model, int(ngay[:4])),
        "quy": {"ky": quy[0]["quy"], "dong": {r["id"]: r["dong_gop"] for r in quy}} if quy else {},
        "luy_ke": luy_ke,
        "dinh_gia": dinh_gia,
    }
    from lib import f2_data, job

    hoso = state.get("ho-so") or {}
    path = Path(config.ROOT, "portal", str(hoso.get("doc_id")) + ".md")
    doc = (f2_data.Doc("ho-so", hoso["doc_id"], path.read_text(encoding="utf-8"), hoso)
           if hoso.get("passed") and hoso.get("doc_id") and path.is_file() else None)
    peer_path = job.find_file((state.get("dinh-gia") or {}).get("pack_dir"), "peer_compare.json")
    try:
        peers = _doc_json(peer_path)
    except (OSError, ValueError):
        peers = {}
    pack["du_kien_phu_thuoc"] = {
        "dong_gop": dong_gop,
        "nhom_so_sanh": nhom_so_sanh(peers, snap),
        "co_dong": co_dong(snap, doc),
        "phap_ly": su_kien.du_kien_phap_ly(bundle, snap["ticker"], ngay),
        "du_phong": du_phong(snap, state.get("z2") or {}, model),
    }
    return pack


def nhom_so_sanh(data, snap):
    dung_luot = data.get("ticker") == snap["ticker"] and data.get("data_as_of") == snap["data_as_of"]
    theo_chi_tieu = {}
    for muc in (data.get("metrics") or []) if dung_luot else []:
        so = muc.get("statistics") or {}
        n = so.get("n")
        co = so.get("median") is not None and isinstance(n, int) and n >= 3
        theo_chi_tieu[muc["id"]] = {"trang_thai": "co" if co else "chua_kiem" if n is None else "thieu",
                                    "so_ma_hop_le": n,
                                    "ly_do": "Có trung vị và số mã hợp lệ." if co else
                                    "Thiếu số mã hợp lệ của chỉ tiêu." if n is None else
                                    "Số mã hợp lệ chưa đủ để sử dụng trung vị."}
    co_moc = any(m["trang_thai"] == "co" for m in theo_chi_tieu.values())
    return {"trang_thai": "co" if co_moc else "thieu" if theo_chi_tieu else "chua_kiem",
            "ly_do": "Có kết quả nhóm so sánh theo chỉ tiêu." if co_moc else
            "Thiếu trung vị đủ mẫu." if theo_chi_tieu else "Chưa có kết quả kiểm nhóm so sánh cùng ngày.",
            "nguon": "peer_compare.json" if dung_luot else None, "theo_chi_tieu": theo_chi_tieu}


def co_dong(snap, doc):
    from lib import f2_data

    resolver = f2_data.Resolver(snap, {"ho-so": doc} if doc else {}, None, {})
    rec = resolver.get("f2.holder.rows") or {}
    if rec.get("state") != "ok":
        return {"trang_thai": "thieu" if doc else "chua_kiem",
                "ly_do": "Danh sách cổ đông chưa đủ để xác nhận các dòng đạt ngưỡng." if doc else "Chưa có bài Hồ sơ để đối chiếu.",
                "nguon": rec.get("source"), "so_dong_dat_nguong": None, "so_dong_co_ten": None}
    rows = [{"ma_dong": r.get("key"), "ty_le": r["pct"], "co_ten": bool(str(r.get("name") or "").strip())}
            for r in rec["value"]]
    so_ten = sum(r["co_ten"] for r in rows)
    return {"trang_thai": "co" if so_ten == len(rows) else "thieu",
            "ly_do": "Đủ danh tính ở các dòng đạt ngưỡng." if rows and so_ten == len(rows) else
            "Đã xác nhận không có dòng đạt ngưỡng." if not rows else "Thiếu danh tính ở dòng cổ đông đạt ngưỡng.",
            "nguon": rec.get("source"), "so_dong_dat_nguong": len(rows), "so_dong_co_ten": so_ten, "dong": rows}


def du_phong(snap, z2, model):
    from lib import qm

    flow = z2.get("du_phong") or {}
    if flow.get("ly_do") and not z2.get("run_id"):
        return {"trang_thai": "thieu", "ly_do": flow["ly_do"], "co_khoan_mot_lan": None}
    if not model:
        return {"trang_thai": "chua_kiem", "ly_do": "Thiếu kết quả chi tiết của lượt dự phóng.",
                "co_khoan_mot_lan": None}
    da_ghi = model.get("one_offs")
    lap = qm.khoan_mot_lan(snap, z2.get("run_id"), bao_thieu=True)
    co = bool(lap or z2.get("co_khoan_mot_lan") or (z2.get("price_12m") or {}).get("khoan_mot_lan"))
    chua_kiem = ("Phép kiểm khoản một lần lặp sang kỳ sau chưa áp dụng cho ngân hàng."
                 if (model.get("key") or {}).get("family") == "bank"
                 else "Thiếu đầu vào để kiểm khoản một lần có lặp sang kỳ dự phóng.")
    return {"trang_thai": "co" if lap is not None else "chua_kiem",
            "ly_do": "Đã đối chiếu khoản một lần trong lượt dự phóng." if lap is not None else chua_kiem,
            "nguon": "Lượt dự phóng L1", "co_khoan_mot_lan": co if co or lap is not None else None,
            "da_ghi_nhan": [{"dong": r.get("line"), "quy": r.get("quarter"), "trang_thai": r.get("status")}
                            for r in da_ghi or []], "co_lap": lap}


def _bctc_luy_ke(bundle, ky):
    if not ky:
        return {}
    q = int(ky[-1])
    nam = int(ky[:4])
    if q == 4:
        return {}
    with (bundle / "fundamentals_quarterly.csv").open(encoding="utf-8", newline="") as f:
        rows = {r["period"]: r for r in csv.DictReader(f)}
    dong = {}
    for k in ("revenue", "gross_profit", "fin_expense", "interest_expense", "pbt", "npat", "npat_parent"):
        sums = []
        for y in (nam - 1, nam):
            nums = [_so_goc(rows.get(f"{y}Q{i}", {}).get(k)) for i in range(1, q + 1)]
            if all(v is not None for v in nums):
                sums.append(sum(nums))
        if len(sums) == 2:
            cu, moi = sums
            chi_phi = k in ("fin_expense", "interest_expense")
            dong[k] = {"muc": moi, "doi": moi - cu, "pct": (moi / cu - 1) * 100 if cu > 0 or (chi_phi and cu < 0) else None}
    return {"ky": ky, "so_thang": q * 3, "dong": dong}


def _quy_chu(m):
    nam, quy, q, y = m.groups()
    chu = (quy or q).upper()
    so = {"I": "1", "II": "2", "III": "3", "IV": "4"}.get(chu, chu)
    return f"Q{so}/{nam or y}"


CUA_SO = re.compile(r"\b(3|6|12) tháng (?:tới|đến) (" + NGAY.removeprefix(r"\b").removesuffix(r"\b") + ")", re.I)


def _ky(fid, label, period, mac_dinh):
    p = period or ""
    qs = [_quy_chu(m) for m in re.finditer(QUY, p or label, re.I)]
    nam_f = re.search(r"\b20\d{2}F\b", p or label, re.I)
    bon = re.search(BON_QUY, label, re.I) or re.search(r"(?:ttm|cash_12m)", fid, re.I)
    if nam_f:
        return "nam_du_phong", nam_f[0]
    if m := CUA_SO.search(p):
        return "thang_truot", f"{m[1]} tháng đến {m[2]}"
    if fid == "bc.dn.tin_dung_ytd" and qs:
        return "quy", qs[-1]
    if re.search(r"\bytd", fid.replace("_", ".")) or re.search(LUY_KE, p + " " + label, re.I) or re.search(r"Q1[-–]20\d{2}Q[2-4]", p):
        return "luy_ke", re.sub(QUY, _quy_chu, p)
    if bon:
        return "bon_quy", f"4 quý đến {qs[-1]}" if qs else (f"4 quý đến {p}" if p else "4 quý gần nhất")
    if qs:
        if "→" in p:
            qs.reverse()
        return "quy", " so với ".join(dict.fromkeys(qs))
    if re.fullmatch(r"20\d{2}A?", p) or (not p and fid.startswith("eq.") and re.search(r"\b20\d{2}\b", label)):
        return "nam_thuc_te", p or "–".join(dict.fromkeys(re.findall(r"\b20\d{2}\b", label)))
    if re.search(NGAY, p) or re.fullmatch(r"(?:\d{1,2}|\d{2}[–-]\d{2})/20\d{2}(?: so với .*)?", p):
        return "ngay", p
    if p and re.fullmatch(r"\d+[mdw]", p):
        return "khong_ky", {"1m": "1 tháng", "3m": "3 tháng"}.get(p, p)
    if not p and matches(fid, mac_dinh):
        return "khong_ky", ""
    return None, p


def _pham_vi(fid, label, fact, source, rules):
    low = label.casefold()
    if fact.get("pham_vi"):
        return fact["pham_vi"]
    tool = fact.get("tool")
    ref = (source or {}).get("ref", "").partition("@")[0]
    if tool == "sector_cycle" or ref == "analysis.sector_cycle":
        return "nganh"
    if tool in ("sector_research", "mau_nganh") or ref == "research.sector":
        return "ty_so_gop_nganh" if ".aggregate." in fid else "trung_vi_nganh"
    if tool in NGUON_DOANH_NGHIEP:
        return "doanh_nghiep"
    if cap := fact.get("cap"):
        if cap in {"doanh_nghiep", "thi_truong", "vi_mo"}:
            # Nguồn thẻ có vài chỉ tiêu tổng hợp được phân loại riêng theo cách đo.
            return next((k for k in rules if (k in NGANH or k == "thi_truong") and matches(fid, rules[k])), cap)
    if re.search(r"\b(?:trung vị|bình quân)\b", low) and not re.search(r"^bc\.dn\..*\.so_nganh$", fid):
        if re.search(r"\b(?:ngành|ngân hàng niêm yết|giá cổ phiếu cùng ngành)\b", low):
            return "trung_vi_nganh" if "trung vị" in low else "binh_quan_nganh"
    for key in ("trung_vi_nganh", "binh_quan_nganh", "thi_truong", "vi_mo", "doanh_nghiep"):
        if matches(fid, rules[key]):
            return key
    return "nganh" if fact.get("cap") == "nganh" else None


TANG_DONG_GOP = {"loi_nhuan_gop": "lợi nhuận gộp", "lntt": "LNTT",
                 "lnst": "LNST", "lnst_cong_ty_me": "LNST công ty mẹ"}
MAU_TANG_DONG_GOP = re.compile(
    r"(?P<lnst_cong_ty_me>(?:LNST|lợi nhuận sau thuế) (?:công ty|cổ đông) mẹ)"
    r"|(?P<lnst>\b(?:LNST|lợi nhuận sau thuế|lãi ròng)\b)"
    r"|(?P<lntt>\b(?:LNTT|lợi nhuận trước thuế)\b)"
    r"|(?P<loi_nhuan_gop>(?<!biên )\blợi nhuận gộp\b)", re.I)
MAU_TIEN_DONG_GOP = re.compile(r"(?<![\d.,])[-−+]?\d[\d.]*(?:,\d+)?\s+tỷ\b", re.I)
MAU_TAC_DONG = re.compile(r"đóng góp|tác động|\b(?:làm|kéo)\s+(?=tăng|giảm|LNST|lợi nhuận|LNTT)|\btrừ\b", re.I)


def tang_dong_gop(fid):
    m = re.search(r"(?:^|\.)bridge\.yoy\.(\w+)$", fid)
    if m and m[1] not in {"change_pct"}:
        item = m[1]
    elif fid.startswith("bc.phan_ra.") or (fid.startswith("bc.dong_gop.") and fid.endswith(".dong_gop")):
        item = fid.split(".")[2]
    else:
        return None
    if item in {"revenue", "margin"}:
        return "loi_nhuan_gop"
    if item in {"tong", "change", "minority", "tax_minority", "residual", "con_lai", "npat_parent"}:
        return "lnst_cong_ty_me"
    if item in {"tax", "npat"}:
        return "lnst"
    return "lntt"


def tang_trong_cau(cau, so):
    """Tầng gắn với số đóng góp, trong cùng mệnh đề."""
    left = re.split(r"[,;](?=\s*(?:còn|nhưng|trong khi)\b)", cau[:so.start()])[-1]
    right = cau[so.end():]
    impact = list(MAU_TAC_DONG.finditer(left))
    if not impact:
        return None
    start = so.start() - len(left) + impact[-1].end()
    end = so.end() + len(re.split(r"[,;.!?]|\bvì\b|\bdo\b", right, maxsplit=1)[0])
    return MAU_TANG_DONG_GOP.search(cau, start, end)


def _tang(fid, label):
    if tang := tang_dong_gop(fid):
        return tang
    for code, rx in (
        ("lnst_cong_ty_me", r"npat_parent|lnst.m[eẹ]|(?:LNST|lợi nhuận sau thuế).{0,32}(?:công ty mẹ|cổ đông mẹ)"),
        ("lnst", r"\b(?:LNST|lợi nhuận sau thuế|lãi ròng)\b"),
        ("loi_nhuan_gop", r"gross_(?:profit|margin)|\b(?:lợi nhuận gộp|biên gộp)\b"),
        ("lntt", r"\bpbt\b|\b(?:lợi nhuận trước thuế|lntt)\b"),
        ("doanh_thu", r"\bdoanh thu\b|\brevenue\b"),
    ):
        if re.search(rx, f"{fid} {label}", re.I):
            return code
    return ""


def _goc_trong_chu(text):
    out = set()
    for m in GOC_TRONG_CHU.finditer(text):
        prefix = text[:m.start()]
        if re.search(r"\b(?:chưa|không)\s*$", prefix, re.I):
            continue
        if m[0].casefold() == "từ đầu năm" and re.search(r"\b(?:l(?:ũy|u[ỹy]) kế|tính)\s*$", prefix, re.I):
            continue
        chu = m[0].casefold()
        if chu in GOC_VIET_TAT:
            out.add(GOC_VIET_TAT[chu])
        out.update(k for k, ten in GOC_SO_SANH.items() if ten in chu)
    return out


def _goc_so_sanh(fid, label, period, goc):
    if goc:
        return goc
    if fid.endswith("_excess"):
        return "binh_quan_4_quy"
    tren_nguon = _goc_trong_chu(label)
    if len(tren_nguon) == 1:
        return next(iter(tren_nguon))
    # Hai kỳ được lưu theo thứ tự hiện tại, kỳ gốc. Mũi tên đi từ kỳ gốc đến kỳ mới.
    ky = [int(q[3:]) * 4 + int(q[1]) for m in re.finditer(QUY, str(period or ""), re.I) if (q := _quy_chu(m))]
    if len(ky) == 2:
        moi, cu = reversed(ky) if "→" in period else ky
        if moi - cu == 4:
            return "cung_ky"
        if moi - cu == 1:
            return "quy_truoc"
    if re.search(r"(?:[._]yoy(?:_diff)?\b|[._]tin_dung_yoy\b|\.bridge\.yoy\.|^bridge\.yoy\.)", fid):
        return "cung_ky"
    if re.search(r"[._]qoq\b", fid):
        return "quy_truoc"
    if fid.startswith("bc.phan_ra.") or re.match(r"z2\.ratio\.credit_growth\.20\d\dF$", fid):
        return "nam_truoc"
    return "khong_co"


def _tien_te(unit):
    # Tỷ giá mang tiền tệ ở tử số. Mẫu số vẫn nằm trong đơn vị.
    top = unit.partition("/")[0]
    if re.search(r"\b(?:đồng|VND)\b", top, re.I):
        return "VND"
    if m := re.search(r"\b(USD|RMB|CNY|EUR|JPY|HKD|KRW|SGD|GBP)\b", top, re.I):
        return m[0].upper()
    return None


def thuoc_tinh(fact, source=None, ngay_tin=None, so_ma=None, ngay_bctc=None, goc=None):
    """Ưu tiên kỳ, nhãn, đơn vị và nguồn của dữ kiện. Trả None nếu thiếu thuộc tính bắt buộc."""
    rules = tu_dien()
    fid = fact["id"]
    label = fact.get("label") or ""
    ten = re.sub(r"^(?:Thẻ bối cảnh|Kết quả kinh doanh|Định giá|Dự phóng|Tin doanh nghiệp|Hồ sơ doanh nghiệp|Phân tích kỹ thuật): ", "", label)
    goc = goc or {}
    period = goc.get("period") or fact.get("period")
    ky, nhan = _ky(fid, ten, str(period) if period is not None else "", rules["khong_ky"])
    if fact.get("ky_ty_so") in {"quy", "bon_quy"}:
        ky = fact["ky_ty_so"]
    pham_vi = goc.get("pham_vi") or _pham_vi(fid, ten, fact, source, rules["pham_vi_mac_dinh"])
    st = re.search(r"\b(\d+) (?:mã|ngân hàng niêm yết|doanh nghiệp)\b", label)
    ma = goc.get("so_ma") or fact.get("so_ma") or (int(st[1]) if st else None) or so_ma
    news = re.search(r"(?:^|\.)(?:news|nt)\.(\w+)\.n\d+$", fid)
    pub = goc.get("ngay_cong_bo") or fact.get("ngay_cong_bo") or ((ngay_tin or {}).get(news[1]) if news else None)
    if not pub and pham_vi == "doanh_nghiep" and ky in {"quy", "bon_quy", "luy_ke"}:
        quarters = [_quy_chu(m) for m in re.finditer(QUY, str(period or ""))]
        pub = max((ngay_bctc or {}).get(q, "") for q in quarters) if quarters else None
    chieu = ("tang_la_xau" if re.search(r"npl|no_xau|nợ xấu|chi phí|\bCIR\b", ten + " " + fid, re.I)
             else "tang_la_tot" if re.search(r"\b(?:ROE|ROA|NIM|doanh thu|lợi nhuận|LNST|bao phủ)\b", ten, re.I)
             else "trung_tinh")
    if fid.startswith(("dg.nhan.", "bc.dong_gop.")):
        chieu = "trung_tinh"
    unit = fact.get("unit")
    display = fact.get("display") or ""
    don_vi_in = next((_don_vi_cau(display, b, tok, chuan=False) for tok, _, b, _, _ in _cac_so(display)), "")
    don_vi_goc = goc.get("don_vi") or fact.get("don_vi_chu") or DON_VI.get(unit, unit)
    don_vi = don_vi_goc
    if unit == "count" and don_vi_in:
        don_vi = don_vi_goc = don_vi_in
    if don_vi_goc == "đồng" and don_vi_in == "nghìn đồng":
        don_vi = don_vi_in  # Bộ nguồn đã quy đổi giá trước khi tạo số in.
    if re.search(r"(?:^|\.)eq\.(?:receivables|inventory)_race\.", fid) and "điểm %" in ten:
        don_vi = don_vi_goc = "điểm %"
    attrs = {"ten": ten, "ky": ky, "nhan_ky": nhan, "pham_vi": pham_vi, "so_ma": ma,
             "tang": _tang(fid, ten), "don_vi": don_vi, "don_vi_goc": don_vi_goc,
             "chieu": chieu, "ngay_cong_bo": pub or None}
    for pattern, fix in rules["ghi_de"].items():
        if matches(fid, [pattern]):
            attrs.update(fix)
    # Cùng khóa doanh thu nhưng ngân hàng phân rã thu nhập lãi và dịch vụ trước thuế.
    if fid.endswith("bridge.yoy.revenue") and "thu nhập lãi thuần và dịch vụ" in ten.casefold():
        attrs.update(ten=ten, tang="lntt")
    for k in ("ten_cach_tinh", "cach_tinh", "ngu_canh", "gioi_han"):
        if goc.get(k) or fact.get(k):
            attrs[k] = goc.get(k) or fact[k]
    attrs["goc_so_sanh"] = _goc_so_sanh(fid, ten, period, goc.get("goc_so_sanh") or fact.get("goc_so_sanh"))
    attrs["ky_goc"] = goc.get("ky_goc") or fact.get("ky_goc")
    attrs["tien_te"] = goc.get("tien_te") or fact.get("tien_te") or _tien_te(attrs["don_vi_goc"] or "")
    if attrs["ky"] == "bon_quy" and ky != "bon_quy":
        attrs["nhan_ky"] = "4 quý đến " + nhan if nhan else "4 quý gần nhất"
    if attrs["ky"] == "ngay" and not nhan:
        attrs["nhan_ky"] = (source or {}).get("as_of") or ""
    if attrs["ky"] == "ngay" and re.fullmatch(NGAY, attrs["nhan_ky"]):
        attrs["ngay_quan_sat"] = _ngay_iso(attrs["nhan_ky"])
    if pub and attrs["ky"] == "khong_ky":
        attrs.update(ky="ngay", nhan_ky=pub)
    attrs["so_thang"] = {"quy": 3, "bon_quy": 12, "nam_thuc_te": 12, "nam_du_phong": 12}.get(attrs["ky"])
    if attrs["ky"] == "luy_ke" and (q := re.search(QUY, attrs["nhan_ky"], re.I)):
        attrs["so_thang"] = 3 * int(q[2] or q[3])
    if attrs["ky"] == "thang_truot":
        from lib.the_gbq import _lui

        m = CUA_SO.search(str(period))
        attrs["so_thang"] = int(m[1])
        attrs["den_ngay"] = _ngay_iso(m[2])
        attrs["tu_ngay"] = _lui(attrs["den_ngay"], attrs["so_thang"])
    for k in ("ngay_quan_sat", "tu_ngay", "den_ngay"):
        if goc.get(k) or fact.get(k):
            attrs[k] = goc.get(k) or fact[k]
    return attrs if all(attrs[k] for k in ("ten", "ky", "pham_vi", "don_vi", "chieu")) else None


def _doc_ngay(tep):
    """Ngày nguồn đã có trong kết quả công cụ và lịch công bố BCTC."""
    if not tep:
        return {}
    path = Path(tep)
    if not path.is_file():
        return {}
    try:
        if path.suffix == ".json":
            d = json.loads(path.read_text(encoding="utf-8"))
            return {r["id"]: r["published_at"] for r in d.get("items") or [] if r.get("id") and r.get("published_at")}
        with path.open(encoding="utf-8", newline="") as f:
            rows = csv.DictReader(f)
            return {f"Q{r['quarter']}/{r['year']}": r["public_date"] for r in rows
                    if r.get("year") and r.get("quarter") and r.get("public_date")}
    except (OSError, ValueError):
        return {}


def _ngay_iso(text):
    if "/" in text:
        try:
            return dt.datetime.strptime(text, "%d/%m/%Y").date().isoformat()
        except ValueError:
            return None
    return text


def _pham_vi_chu(muc):
    scope = muc["pham_vi"]
    if scope not in NGANH:
        return {"vi_mo": "vĩ mô", "thi_truong": "thị trường"}.get(scope, "")
    s = muc.get("ten_cach_tinh") or {"trung_vi_nganh": "trung vị ngành", "binh_quan_nganh": "bình quân ngành",
                                    "ty_so_gop_nganh": "tỷ số gộp ngành", "ty_le_ma_nganh": "tỷ lệ mã trong ngành",
                                    "tong_nganh": "tổng ngành", "nganh": "ngành"}[scope]
    return s + (f" ({muc['so_ma']} mã)" if muc.get("so_ma") else "")


def _ky_chu(muc, gon=False):
    ky, nhan = muc["ky"], muc["nhan_ky"]
    if ky == "quy" and nhan:
        if gon and " so với " in nhan:
            a, _, b = nhan.partition(" so với ")
            return f"{a}/{b[-4:]}" if a[:2] == b[:2] else f"{a}–{b}"
        return nhan if gon else "quý " + nhan
    return nhan


def dong_nghia(fact, muc, nhan_cu=None, gon=False):
    """Nhãn của dòng gói, ghi kỳ và phạm vi một lần."""
    ten = nhan_cu or muc["ten"]
    ky = _ky_chu(muc, gon)
    if muc["ky"] in {"quy", "bon_quy"} and ky:
        ten = re.sub(r"\s*\((?:quý|\d quý)\)|\s+(?:bốn quý|4 quý) gần nhất|(?<=NIM) quý\b", "", ten, flags=re.I)
        if muc["nhan_ky"]:
            ten = re.sub(rf"\s*\(?\b{QUY}\b\)?$", "", ten, flags=re.I)
    pv = _pham_vi_chu(muc)
    if pv and muc["pham_vi"] in NGANH:
        ten = re.sub(r"^Trung vị (?:các doanh nghiệp cùng ngành của |nhóm ngành của )|^Trung vị | của ngành(?: \(không phải của doanh nghiệp\))?", "", ten, flags=re.I)
        ten = re.sub(r"\s+\(\d+ mã\)$", "", ten)
        ten = ten or muc["ten"]
    chunks = [ten.strip()]
    if pv and pv.casefold() not in ten.casefold():
        chunks.append(pv)
    if ky and ky.casefold() not in ten.casefold() and (muc["ky"] != "ngay" or not gon or fact["id"].startswith(("news.", "tin.news.", "nt."))):
        chunks.append(ky)
    goc = muc.get("goc_so_sanh", "khong_co")
    if goc not in {"khong_co", "binh_quan_4_quy"} and GOC_SO_SANH[goc] not in ten.casefold():
        chunks.append("so " + GOC_SO_SANH[goc])
    return " · ".join(chunks)


def _doc_json(path):
    if path and Path(path).is_file():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {}


def _dau_vao(pack, pack_dir):
    if not pack_dir:
        return {}
    tools = {"sector_cycle", "subsidiaries_table", "events_calendar", "ta_score", "ownership_groups", "share_basis"}
    return {call["tool"]: _doc_json(Path(pack_dir) / call["outputs"][0]["file"])
            for call in pack.get("tool_calls") or [] if call["tool"] in tools and call.get("outputs")}


def _muc_nganh(report, fact):
    indicator = next((r for r in report.get("indicators") or [] if fact["id"].endswith("." + r["id"])), {})
    period = fact.get("period")
    point = next((r for r in indicator.get("series") or [] if r["quarter"] == period), {})
    kind = indicator.get("kind")
    basis = indicator.get("basis") or ""
    scope, label = {
        "growth": ("tong_nganh", "tăng trưởng của tổng ngành"),
        "ratio": ("ty_so_gop_nganh", "tỷ số gộp ngành"),
        "median": ("trung_vi_nganh", "trung vị ngành"),
        "diffusion": ("ty_le_ma_nganh", "tỷ lệ mã trong ngành"),
        "weighted_mean": ("binh_quan_nganh", "bình quân gia quyền ngành"),
    }.get(kind, ("nganh", "ngành"))
    if kind == "weighted_mean" and (m := re.search(r"theo (\w+):", basis)):
        trong_so = {"total_assets": "tổng tài sản", "market_cap": "vốn hóa"}.get(m[1])
        if trong_so:
            label += " theo " + trong_so
    return {"pham_vi": scope, "ten_cach_tinh": label, "cach_tinh": basis,
            "so_ma": point.get("n_companies"), "period": point.get("quarter"),
            "goc_so_sanh": "cung_ky" if kind == "growth" and re.search(r"\b(?:yoy|cùng kỳ)\b", basis, re.I) else None}


def _nhan_so_tin(item, fact):
    title = item.get("title") or ""
    printed = fact.get("printed") or {}
    units = {_don_vi_cau(title, b, tok, chuan=False) for tok, _, b, v, le in _cac_so(title)
             if v == printed.get("value") and le == printed.get("decimals")}
    return (next(iter(units)) or None) if len(units) == 1 else None


def _gioi_han_tin(item, fact):
    title = item.get("title") or ""
    printed = fact.get("printed") or {}
    limits = {_gioi_han(title[:a]) for _, a, _, v, le in _cac_so(title)
              if v == printed.get("value") and le == printed.get("decimals")}
    return next(iter(limits)) if len(limits) == 1 else None


def _goc_du_kien(fact, docs, news, profile):
    fid, tool = fact["id"], fact.get("tool")
    if tool == "sector_cycle":
        return _muc_nganh(docs.get(tool, {}), fact)
    if m := re.search(r"(?:^|\.)(?:news|nt)\.(\w+)\.n\d+$", fid):
        item = news.get(m[1], {})
        scope = item.get("subject")
        return {"ngay_cong_bo": item.get("published_at"), "don_vi": _nhan_so_tin(item, fact),
                "ngu_canh": item.get("title"), "gioi_han": _gioi_han_tin(item, fact),
                "pham_vi": scope if scope in {"doanh_nghiep", "nganh", "vi_mo", "chua_ro"} else None}
    if tool == "subsidiaries_table" and (m := re.search(r"\bst\.r(\d+)\.", fid)):
        rows = docs.get(tool, {}).get("rows") or []
        return {"period": rows[int(m[1])].get("as_of")} if int(m[1]) < len(rows) else {}
    if tool == "events_calendar" and (m := re.search(r"\bec\.e(\d+)\.", fid)):
        rows = docs.get(tool, {}).get("events") or []
        if int(m[1]) < len(rows):
            row = rows[int(m[1])]
            return {"period": row.get("date"), "ngay_cong_bo": row.get("public_date")}
    if tool == "ta_score":
        ta = docs.get(tool, {})
        rows = (ta.get("last_sessions") or {}).get("sessions") or []
        dates = sorted(r["date"] for r in rows if r.get("date"))
        if fid == "prev_close":
            return {"period": dates[-2]} if len(dates) > 1 else {}
        if fid.startswith("five.") and dates:
            return {"period": ta.get("as_of"), "tu_ngay": dates[0], "den_ngay": dates[-1]}
        return {"period": ta.get("as_of")} if not fact.get("period") else {}
    if tool == "ownership_groups":
        data = docs.get(tool, {})
        if m := re.fullmatch(r"og\.h(\d+)\.pct", fid):
            rows = data.get("holders") or []
            i = int(m[1])
            if i < len(rows):
                return {"period": rows[i].get("as_of")}
        if fid.startswith("og.ind."):
            ind = data.get("individuals") or {}
            return {"period": data.get("bundle_date"), "ngay_cong_bo": ind.get("last_public_date")}
        return {"period": data.get("bundle_date")}
    if tool == "share_basis":
        return {"period": docs.get(tool, {}).get("as_of")}
    if fid in {"hs.shareholders", "hoso.hs.shareholders"}:
        return {"period": profile.get("shareholder_list_date")}
    return {}


def _sua_khung_kqkd(pack, facts):
    """Nhãn cố định của báo cáo quý dùng đúng dấu và đơn vị của chênh lệch."""
    khung = pack.get("skeleton") or ""
    if "vượt bình quân" not in khung and "Phải thu tăng nhanh hơn doanh thu" not in khung:
        return
    p = Pack(pack)
    for f in facts.values():
        if f["id"].endswith("_excess") and (f.get("printed") or {}).get("value", 0) < 0:
            mau = (r"vượt bình quân(?= 4 quý trước[^\n]*? là " + re.escape(f["display"])
                   + r"\s+" + re.escape(f"[{f['source']}]") + ")")
            p.edit_lines({"id": "chieu_chua_vuot", "match": mau, "replace": "chênh lệch so với bình quân", "sub": True})
    for i, line in enumerate(p.head):
        if line.startswith("| Phải thu tăng nhanh hơn doanh thu ") and "điểm %" in line:
            p.head[i] = re.sub(r"(?<=\d)%", " điểm %", line)
            if p.head[i] != line:
                p.changes.append({"rule": "don_vi_chenh_lech_phai_thu"})
    if p.changes:
        p.finish("chieu-so-sanh")


def _trung_vi_bon_quy(pack, folder, pack_dir):
    """Thay số gồm cả doanh nghiệp ở nguồn sector_research trước khi phát gói cho vai."""
    from lib.su_that import Bundle
    selected = [f for f in pack.get("facts", []) if f["id"].startswith("sr.") and f["id"].endswith("_ttm_pct")]
    if not selected or not pack.get("skeleton"):
        return
    root = Path(folder)
    # Gói lưu có thể chỉ còn kết quả công cụ. Không suy ra mẫu bằng 0 từ tệp bị thiếu.
    needed = ("fundamentals_quarterly.csv", "profile.json", "peers.csv")
    missing = [name for name in needed if not (root / name).is_file()]
    if missing:
        pack["thieu_mau_nganh"] = missing
        return
    b = Bundle(root)
    stats = b.mau_bon_quy()
    editor = Pack(pack)
    editor.head[:] = [re.sub(r"^Trung vị toàn nhóm ngành .*?(?=\[S\d+\])",
                             f"Trung vị ngành bốn quý, không gồm {b.ma} ", line) for line in editor.head]
    for fact in selected:
        fid = fact["id"]
        if fid[3:] not in stats:
            continue
        value, count = stats[fid[3:]]
        old = fact["label"] + ": " + fact["display"]
        if fact["period"] != b.q or not b.peers:
            editor.drop_facts([fid])
            editor.head[:] = [line for line in editor.head if old not in line]
            continue
        editor.td["metrics"].append(dict(id=fid + ".n", unit="count", value=count, source=fact["source"],
                                         period=b.q, state="ok", loai_ma=b.ma))
        if value is None or count < 3:
            # Không công bố trung vị mẫu nhỏ. Vẫn cho biết số mã có dữ liệu của từng cột.
            editor.drop_facts([fid])
            info = dict(id=fid + ".n", label="Số mã có dữ liệu " + fact["label"], unit="count",
                        display=f"{count} mã", display_abs=f"{count} mã", printed=dict(decimals=0, value=count),
                        source=fact["source"], kind="metric", period=b.q, cap="nganh", context=True,
                        tool=fact["tool"], so_ma=count, loai_ma=b.ma)
            editor.add_facts([info])
            editor.head[:] = [f"- {fact['label']} đến {b.q[4:]}/{b.q[:4]} có {count} mã, chưa đủ mẫu "
                              f"tính trung vị [{fact['source']}]." if old in line else line for line in editor.head]
            continue
        display = f"{value:.1f}".replace(".", ",") + "%"
        label = f"{fact['label']} đến {b.q[4:]}/{b.q[:4]} ({count} mã, không gồm {b.ma})"
        editor.head[:] = [line.replace(old, label + ": " + display) for line in editor.head]
        fact.update(display=display, display_abs=display.lstrip("-"), printed=dict(decimals=1, value=round(value, 1)),
                    so_ma=count, loai_ma=b.ma)
        for item in editor.td["metrics"]:
            if item["id"] == fid:
                item.update(value=value, so_ma=count, loai_ma=b.ma)
        for item in pack.get("trace", []):
            if item["id"] == fid:
                item.update(display=display, value=value, tidata_value=value, cong_cu_tinh="mau_nganh",
                            pointer="metrics#" + fid)
        editor.changes.append(dict(rule="trung_vi_bon_quy", id=fid, value=value, n=count))
    if editor.changes and pack_dir:
        import hashlib
        rel = "tools/mau_nganh/trung_vi.json"
        path = Path(pack_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        metrics = [m for m in editor.td["metrics"] if m.get("loai_ma") == b.ma]
        output = dict(ky=b.q, loai_ma=b.ma, nguon=["peers.csv", "peers_ratios.csv", "sector_panel/panel.csv"],
                      metrics=metrics)
        raw = json.dumps(output, ensure_ascii=False, sort_keys=True).encode()
        path.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        pack["tool_calls"].append(dict(code=None, gateway="research_tools.mau_nganh", id="RT-MAU", input_hash=None,
                                       key="mau_nganh", lacks=[], missing=[], output_hash=sha,
                                       outputs=[dict(file=rel, name="report", schema="research_tools.mau_nganh@1", sha256=sha)],
                                       status="ok", tool="mau_nganh", version="0.1.0", warnings=[]))
        pack["zt61"]["tool_outputs"].append(rel)
        for source in pack["sources"]:
            sid = source["id"]
            if not any(m["source"] == sid for m in metrics):
                continue
            if any(f.get("source") == sid and not f.get("loai_ma") for f in pack["facts"]):
                continue
            old = json.dumps(source, ensure_ascii=False, sort_keys=True)
            source.update(hash=sha, ref="research_tools.mau_nganh@0.1.0")
            new = json.dumps(source, ensure_ascii=False, sort_keys=True)
            editor.head[:] = [f"- [{sid}] Trung vị ngành từ dữ liệu cùng kỳ, output_hash {sha[:12]}…"
                              if line.startswith(f"- [{sid}] kết quả công cụ sector_research") else line.replace(old, new)
                              for line in editor.head]
        for fact in pack["facts"]:
            if fact.get("loai_ma"):
                # Giữ tên công cụ cấp chỉ tiêu ngành. Ghi riêng bước tính lại và dấu nguồn của kết quả.
                fact.update(output_hash=sha, cong_cu_tinh="mau_nganh")
    if editor.changes:
        editor.finish("mau-bang-11")


def apply(role, pack, bundle_dir=None, news_path=None, pack_dir=None):
    """Gắn nghĩa vào gói và chỉ giữ dữ kiện có đủ thuộc tính trong danh sách trích."""
    if role not in VAI:
        return pack
    if role == "kqkd" and bundle_dir:
        _trung_vi_bon_quy(pack, bundle_dir, pack_dir)
    sources = {s["id"]: s for s in pack.get("sources") or []}
    news = {r["id"]: r for r in _doc_json(news_path).get("items") or [] if r.get("id")}
    docs = _dau_vao(pack, pack_dir)
    profile = _doc_json(Path(bundle_dir) / "profile.json") if bundle_dir else {}
    filings = _doc_ngay(Path(bundle_dir) / "bctc_cong_bo.csv") if bundle_dir else {}
    missing, facts = list(pack.get("canh_bao_du_kien") or []), {}
    block = pack.get("prompt_block") or {}
    lines = (block.get("variable") or "").splitlines()
    labels = {cols[0]: cols[1] for line in lines if len(cols := line.split(" | ", 3)) == 4}
    for fact in pack.get("facts") or []:
        fid = fact["id"]
        n = re.search(r"\((\d+) mã\)", labels.get(fid, ""))
        goc = _goc_du_kien(fact, docs, news, profile)
        muc = thuoc_tinh(fact, sources.get(fact.get("source")), so_ma=int(n[1]) if n else None, ngay_bctc=filings, goc=goc)
        if muc is None:
            missing.append(fid)
        else:
            if fid.endswith("_excess") and (fact.get("printed") or {}).get("value", 0) < 0:
                muc["ten"] = muc["ten"].replace("vượt bình quân", "chênh lệch so với bình quân")
            if SO_TRONG_TIN.search(fid) and (unit := goc.get("don_vi")):
                fact["don_vi_chu"] = unit
                for key in ("display", "display_abs"):
                    if (disp := fact.get(key)) and not re.search(r"[^\d.,+−-]", disp):
                        fact[key] = disp + ("" if unit == "%" else " ") + unit
            if fact.get("loai_ma"):
                muc.update(so_ma=fact["so_ma"], ten_cach_tinh="trung vị ngành không gồm " + fact["loai_ma"])
                if fact.get("unit") == "count":
                    muc.update(chieu="trung_tinh", ten_cach_tinh="thiếu mẫu tính trung vị")
            fact["nghia"] = muc
            facts[fid] = fact
    if role == "kqkd":
        _sua_khung_kqkd(pack, facts)
    if missing:
        pack["facts"] = [f for f in pack["facts"] if f["id"] in facts]
        for slot in pack.get("slots") or []:
            for field in ("may_cite", "must_cite"):
                if slot.get(field) is not None:
                    slot[field] = [fid for fid in slot[field] if fid in facts]
        pack["canh_bao_du_kien"] = sorted(set(missing))
        if pack.get("skeleton"):
            Pack(pack).prompt_lines()
            lines = (block.get("variable") or "").splitlines()
    part, out, guide_j1 = "", [], None
    for line in lines:
        if line.startswith("DỮ KIỆN"):
            if role == "tong-hop":
                line = "DỮ KIỆN (id | chỉ tiêu · kỳ · phạm vi | số|nguồn):"
            part = "facts"
        elif line.startswith(("NGỮ CẢNH", "SLOT CẦN VIẾT")):
            part = "context" if line.startswith("NGỮ CẢNH") else "slots"
        elif part == "facts" and " | " in line:
            cols = line.split(" | ")
            if cols[0] not in facts:
                continue
            fact = facts[cols[0]]
            muc = fact["nghia"]
            label = muc["ten"] if fact["id"] in tu_dien()["ghi_de"] and "ten" in tu_dien()["ghi_de"][fact["id"]] else cols[1]
            if fact["id"].endswith("_excess"):
                label = muc["ten"]
            cols[1] = dong_nghia(fact, muc, label, gon=role == "tong-hop")
            if fact.get("loai_ma"):
                cols[2] = fact["display"]
            elif SO_TRONG_TIN.search(fact["id"]) and fact.get("don_vi_chu"):
                cols[2] = fact["display"]
            elif fact.get("unit") == "number" and muc["don_vi"] != DON_VI["number"] and "%" not in cols[2]:
                cols[2] += " " + muc["don_vi"]
            elif muc["don_vi"] == "điểm %" and cols[2].endswith("%") and not cols[2].endswith("điểm %"):
                cols[2] = cols[2][:-1].rstrip() + " điểm %"
            if can := muc.get("gioi_han"):
                cols[2] = TEN_CAN[can] + " " + cols[2]
            line = " | ".join(cols) if role != "tong-hop" else " | ".join(cols[:2]) + " | " + "|".join(cols[2:])
        elif part == "slots" and role == "tong-hop" and " | " in line:
            cols = line.split(" | ")
            if len(cols) == 6:
                if cols[0] == "th.J1":
                    guide_j1 = cols[-1]
                elif re.fullmatch(r"th\.J\d+", cols[0]) and cols[-1] == guide_j1:
                    cols[-1] = "Theo hướng dẫn th.J1."
                if re.fullmatch(r"th\.J\d+", cols[0]) and (nim := facts.get("bc.dn.nim_quy")):
                    cols[-1] += " " + _nhac_nim(nim)
                cols[3] = cols[3].removeprefix("tối đa ").removesuffix(" ký tự")
                cols[4] = cols[4].replace("dữ kiện Định giá và Dự phóng ở trên", "Định giá, Dự phóng").replace("cả bc.* của thẻ", "thẻ bc.*")
                line = cols[0] + " | " + "|".join(cols[1:])
        out.append(line)
    if lines:
        at = next((i for i, line in enumerate(out) if line.startswith("SLOT CẦN VIẾT")), len(out))
        if role in {"kqkd", "tong-hop"}:
            out.insert(at, DAN_KY_MOI)
            if "bc.dn.nim_quy" in facts:
                out.insert(at + 1, DAN_NIM)
        if role == "kqkd":
            out.insert(at + 1, "Viết đầy đủ 'biên lợi nhuận gộp'.")
        if role == "tin-tuc":
            out.insert(at, "Chưa rõ đã góp vốn thì viết 'Tin nêu khoản góp vốn…'.")
        block["variable"] = "\n".join(out)
    return pack


CAU = re.compile(r"[.!?](?=\s|$)|[;\n]")
MENH_DE = re.compile(r"[.!?](?=\s|$)|[;:\n]|,\s+|\b(?:trong khi|nhưng)\b", re.I)
VE = re.compile(r"\b(?:cao hơn|thấp hơn|nhỉnh hơn|sát(?: mức)?|ngang(?: với)?|so với|so trung vị|vượt|kém|đắt hơn|rẻ hơn|dù|ứng với|tương ứng|và|vì|do|nhờ|nên|đưa|giúp|khiến|khi|kéo|hoặc|còn(?=\s+(?:trung vị|bình quân|ngành)))\b", re.I)
SO_DEM_PHAM_VI = re.compile(r"\d+(?:\.\d{3})*(?=\s+(?:mã|doanh nghiệp|công ty|ngân hàng|quý|tháng|năm)\b)", re.I)
MA_BIEN_DONG = re.compile(r"\b[A-Z][A-Z0-9]{2}\s+(?i:tăng|giảm|đạt)\b")
CHI_NGANH = re.compile(r"\b(?:ngành|trung vị|bình quân (?:các )?ngân hàng)\b", re.I)
CHI_TIEU = re.compile(r"\b(?:nợ xấu|NIM|ROE|ROA|CIR|P/[BE]|doanh thu|LNST|lợi nhuận|chi phí|dư nợ|lãi suất|EBITDA|cho vay|tiền gửi)\b", re.I)
GIA_CO_PHIEU = re.compile(r"\bgiá cổ phiếu\b", re.I)
SO_NHO = re.compile(r"(?<![\w/.,])[-−+]?\d{1,2}(?![\w/.,])")
TIEN_TE_CAU = r"USD|RMB|CNY|VND|EUR|JPY|HKD|KRW|SGD|GBP"
BOI_TIEN = ("nghìn tỷ", "tỷ", "triệu")
DON_VI_CAU = re.compile(
    rf"\s*(điểm\s*%|%|"
    rf"(?:(?:nghìn tỷ|tỷ|triệu|nghìn)\s+)?(?:đồng|{TIEN_TE_CAU})(?:/(?:phiên|thùng|tấn|FEU|TEU|ounce|oz|cp|{TIEN_TE_CAU}))?|"
    r"(?:nghìn tỷ|tỷ|triệu|nghìn)\s+(?:cổ phiếu|CP|tấn|người|cá nhân|TEU|FEU)|"
    r"(?:nghìn tỷ|tỷ|triệu)(?=\s*(?:$|[.,;:!?()\[”]|(?:để|thành lập|vào|cho|so với|trong|trái phiếu|từ|năm)\b))|"
    r"lần|điểm|cổ phiếu|CP|tấn|mã|ngày|cá nhân|người|TEU|FEU|°C)(?!\w)", re.I)
SO_TRONG_TIN = re.compile(r"(?:^|\.)(?:news|nt)\.(\w+)\.n\d+$")
CAN_TREN = re.compile(r"(?:(?:thấp|ít|nhỏ) hơn|dưới|chưa tới|less than|under|<)\s*$", re.I)
CAN_DUOI = re.compile(r"(?:(?:cao|lớn|nhiều) hơn|(?<!không )\bhơn|trên|vượt|more than|over|>)\s*$", re.I)
CAN_TREN_GOM_MOC = re.compile(r"(?:không quá|tối đa|at most|≤|<=)\s*$", re.I)
CAN_DUOI_GOM_MOC = re.compile(r"(?:ít nhất|tối thiểu|không dưới|at least|≥|>=)\s*$", re.I)
TEN_CAN = {"tren": "hơn", "duoi": "dưới", "tu": "ít nhất", "den": "không quá"}


def _gioi_han(prefix):
    for mau, can in ((CAN_DUOI_GOM_MOC, "tu"), (CAN_TREN_GOM_MOC, "den"),
                     (CAN_TREN, "duoi"), (CAN_DUOI, "tren")):
        if mau.search(prefix):
            return can
    return None


def _chuan_don_vi(unit):
    unit = " ".join(unit.casefold().split())
    if unit in BOI_TIEN:
        return unit + " đồng"
    unit = re.sub(r"\bvnd\b", "đồng", unit).replace("rmb", "cny").replace("/oz", "/ounce")
    return {"đồng/cp": "đồng", "cp": "cổ phiếu", "%/năm": "%", "điểm chỉ số": "điểm"}.get(
        unit, unit.replace(" cp", " cổ phiếu"))


def _nhom_don_vi(muc):
    return _chuan_don_vi(muc["don_vi"])


def _don_vi_cau(text, b, tok, chuan=True):
    if "%" in tok:
        return "%"
    m = DON_VI_CAU.match(text, b)
    if not m:
        return ""
    if chuan:
        return _chuan_don_vi(m[1])
    unit = " ".join(m[1].casefold().split())
    return unit + " đồng" if unit in BOI_TIEN else re.sub(rf"\b(?:{TIEN_TE_CAU}|FEU|TEU)\b",
                                                          lambda v: v[0].upper(), unit, flags=re.I)


def _cung_chi_tieu_vi(fact, chi_tieu, text, unit):
    muc = fact["nghia"]
    # Nếu cả hai đều là tiền hoặc đơn giá, dấu nguồn và trị số đã đủ để xác định phép đổi.
    if _tien_te(unit) and muc.get("tien_te"):
        return True
    if bool(chi_tieu and chi_tieu in _chi_tieu_du_kien(fact)) or SO_TRONG_TIN.search(fact["id"]):
        return True
    ten = muc["ten"]
    return bool(re.search(rf"(?<!\w){re.escape(ten)}(?!\w)", text, re.I) or su_kien.nhan_ra(text, {"title": ten}))


def _cac_so(text):
    nums = van_phong.so_lieu(text)
    seen = {a for _, a, _, _, _ in nums}
    nums += [(m[0], m.start(), m.end(), float(m[0].replace("−", "-")), 0)
             for m in SO_NHO.finditer(text) if m.start() not in seen and DON_VI_CAU.match(text, m.end())]
    return sorted(nums, key=lambda n: n[1])


def _bo_dau_nguon(text):
    return MARKER.sub(" ", text)


def _chi_tieu_match(text):
    return list(MAU_CHI_TIEU_SO.finditer(text))


def _chi_tieu_so(before, after):
    left, right = _chi_tieu_match(before), _chi_tieu_match(after)
    if not left:
        return right[0].lastgroup if right else None
    return left[-1].lastgroup


def _chi_tieu_du_kien(fact):
    fid, dk = fact["id"], fact["nghia"]
    if m := re.search(r"(?:^|\.)(?:bridge\.yoy|dong_gop)\.(revenue|margin)\b", fid):
        return {m[1]}
    if re.search(r"(?:^|\.)nim(?:[._]|$)", fid):
        return {"nim"}
    if re.search(r"\.pb_(?:hom_nay|hop_ly)$", fid):
        return {"pb"}
    return {m.lastgroup for m in _chi_tieu_match(dk["ten"])}


def _chon_muc(choices, chi_tieu, text, srcs):
    if chi_tieu and len(choices) > 1:
        matched = [f for f in choices if chi_tieu in _chi_tieu_du_kien(f)]
        if matched:
            choices = matched
    if chi_tieu == "pb":
        for mau, key in ((r"P/B\s+hợp lý", "pb_hop_ly"), (r"P/B\s+hiện tại", "pb_hom_nay")):
            if re.search(mau, text, re.I):
                pb = [f for f in choices if f["id"] == "dg.nhan." + key]
                if pb:
                    choices = pb
    if len(choices) == 1:
        return choices[0]
    if choices and (srcs or len({f.get("source") for f in choices}) == 1):
        # Hai khóa có thể cùng in một phép đo. Chỉ hợp nhất khi các thuộc tính kiểm nghĩa trùng nhau.
        groups = {(frozenset(_chi_tieu_du_kien(f)), f["printed"]["value"],
                   *(f["nghia"].get(k) for k in ("ky", "nhan_ky", "pham_vi", "tang", "don_vi", "chieu",
                                                "goc_so_sanh", "tien_te", "gioi_han")))
                  for f in choices}
        if len(groups) == 1:
            return choices[0]
    return None


def _muc_khop(facts, text, loi=None, da_chon_nguon=False):
    """Ghép từng số theo dấu nguồn kế tiếp, đơn vị và chỉ tiêu trong cùng vế."""
    nums = _cac_so(text)
    marks = list(MARKER.finditer(text))
    out = []
    for i, (tok, a, b, v, le) in enumerate(nums):
        unit = _don_vi_cau(text, b, tok)
        left = nums[i - 1][2] if i else 0
        right = nums[i + 1][1] if i + 1 < len(nums) else len(text)
        prefix = MENH_DE.split(_bo_dau_nguon(text[left:a]))[-1]
        before = VE.split(prefix)[-1]
        after = VE.split(MENH_DE.split(_bo_dau_nguon(text[b:right]))[0], maxsplit=1)[0]
        mark = next((m for m in marks if m.start() >= b), None)
        srcs = set(re.findall(r"S\d+", mark[0])) if mark else set()
        amount = v >= 0 and tok[0] != "+" and bool(re.search(
            r"\b(?:tăng|giảm|góp|đóng góp|cải thiện|xấu đi|sụt|thu hẹp|mở rộng)"
            r"(?:\s+(?:thêm|khoảng|mạnh(?: mẽ)?|nhẹ|trưởng|nhanh|sâu|vọt|hơn|còn|lên|xuống|ở mức|gần|tới|đến|được|xấp xỉ))*\s*$|"
            r"\bthấp hơn\b.{0,60}\s+(?:là\s+)?$", prefix, re.I))
        candidates = [f for f in facts.get((round(abs(v), 9), le), [])
                      if (not srcs or f.get("source") in srcs)
                      and (f["printed"]["value"] == v or (amount and DELTA.search(f["id"])) or (
                          tok[0] not in "-−+" and f["id"] == "dg.nhan.lech_hop_ly" and SO_SANH.search(prefix)))]
        choices = [f for f in candidates if not unit or unit == _nhom_don_vi(f["nghia"])]
        chi_tieu = _chi_tieu_so(before, after)
        if f := _chon_muc(choices, chi_tieu, before + " " + after, srcs):
            dv = _nhom_don_vi(f["nghia"])
            if SO_TRONG_TIN.search(f["id"]) and dv != DON_VI["number"] and not unit:
                if loi is not None and (srcs or da_chon_nguon):
                    loi.append(("đơn vị", f"{tok.strip()} có đơn vị gốc {f['nghia']['don_vi']}. Nêu đơn vị khi trích."))
            elif dv != DON_VI["number"] or _cung_ngu_canh(text, f):
                out.append((a, b, f, tok.strip()))
            elif loi is not None and (srcs or da_chon_nguon) and f["nghia"].get("ngu_canh"):
                loi.append(("đơn vị", f"Tin chưa nêu đơn vị của số {tok.strip()}. Nêu ngữ cảnh của số khi trích."))
        elif loi is not None and (srcs or da_chon_nguon) and unit and not choices:
            khop = _chon_muc(candidates, chi_tieu, before + " " + after, srcs)
            if khop and (da_chon_nguon or _cung_chi_tieu_vi(khop, chi_tieu, before + " " + after, unit)):
                dv = khop["nghia"]["don_vi"]
                if dv not in {DON_VI["number"], "số lượng", "mức", "phân vị"}:
                    loi.append(("đơn vị", f"{tok.strip()} có đơn vị gốc {dv}. Dùng đúng đơn vị hoặc số đã quy đổi."))
                elif dv == DON_VI["number"] and khop["nghia"].get("ngu_canh"):
                    loi.append(("đơn vị", f"Tin chưa nêu đơn vị của số {tok.strip()}."))
    return out


def _cung_ngu_canh(text, fact):
    muc = fact["nghia"]
    return bool(SO_TRONG_TIN.search(fact["id"]) and
                su_kien.nhan_ra(text, {"title": muc.get("ngu_canh"), "ngay_cong_bo": muc.get("ngay_cong_bo")}))


def _ky_noi(cau):
    cau = re.sub(r"\bbài dự phóng\b", "", cau, flags=re.I)
    if re.search(r"\b20\d{2}A\b", cau, re.I):
        return "nam_thuc_te"
    if re.search(BON_QUY, cau, re.I):
        return "bon_quy"
    if re.search(LUY_KE, cau, re.I):
        return "luy_ke"
    if re.search(r"\b20\d{2}F\b", cau, re.I):
        return "nam_du_phong"
    if re.search(QUY, cau, re.I):
        return "quy"
    if re.search(NAM_F, cau, re.I):
        return "nam_du_phong"
    if re.search(QUY_CHU, re.sub(r"\bquý (?:tới|sau|tiếp theo|trước)\b", "", cau, flags=re.I), re.I):
        return "quy"
    return None


def _loi_mot_so(text, token, fact, chung_nganh=False, nhac_nganh=False, tang_noi=None, pham_vi_noi=None):
    dk = fact["nghia"]
    tang = tang_dong_gop(fact["id"])
    ten = dk["ten"]
    # Một số nhãn lấy tên cả bảng phân rã LNST dù dòng chỉ đo tác động trước thuế.
    if tang in {"loi_nhuan_gop", "lntt"}:
        ten = re.sub(r"\bLNST(?: công ty mẹ)?\b", TANG_DONG_GOP[tang], ten, flags=re.I)
    ky = _ky_noi(text)
    nam = re.findall(r"\bnăm (20\d{2})(?![AF/\d])\b", text, re.I)
    if nam and not re.search(r"\b20\d{2}[AF]\b", text, re.I) and dk["ky"].startswith("nam_"):
        # Năm ghi cạnh số xác định năm. Chữ A/F hoặc mô tả trực tiếp mới xác định thực tế/dự phóng.
        ky = dk["ky"]
    if GIA_CO_PHIEU.search(dk["ten"]) and CHI_TIEU.search(text) and not re.search(r"\bgiá\b", text, re.I):
        return
    if ky == "luy_ke" and (re.search(r"\b(?:tới|kỳ vọng|mục tiêu|tín hiệu|kỹ thuật|kỳ hạn)\b", text, re.I) or
                           not re.search(r"\bl(?:ũy|u[ỹy]) kế\b|\bđầu năm\b", text, re.I) and dk["ky"] == "ngay"):
        ky = None
    if ky and dk["ky"] not in {ky, "khong_ky"}:
        # Một quý trong vế "so với quý trước" không tự xác định kỳ của số.
        if ky != "quy" or re.search(QUY_CHU, re.split(r"\bso với\b", text, maxsplit=1, flags=re.I)[0], re.I):
            nhan = _ky_chu(dk)
            if dk["ky"] == "luy_ke" and not re.search(LUY_KE, nhan, re.I):
                nhan = ("lũy kế " + nhan).strip()
            yield "kỳ", f"Cụm “{token}” là {ten} · {nhan}. Ghi đúng kỳ của số hoặc lấy số theo kỳ đang viết."
    if ky == dk["ky"] in {"quy", "bon_quy", "nam_du_phong", "nam_thuc_te"}:
        theo_nam = ky.startswith("nam_")
        pattern = r"\b20\d{2}(?:A|F)?\b" if theo_nam else QUY
        claim = {m[0][:4] if theo_nam else _quy_chu(m) for m in re.finditer(pattern, text, re.I)}
        data = {m[0][:4] if theo_nam else _quy_chu(m) for m in re.finditer(pattern, dk["nhan_ky"], re.I)}
        so_moc = re.search(r"\b(?:duy trì|lặp lại)\b.{0,70}\bmức\b", text, re.I)
        if len(claim) == 1 and data and not claim & data and not so_moc:
            yield "kỳ", f"Cụm “{token}” là {ten} · {_ky_chu(dk)}. Sửa kỳ trong câu hoặc đổi sang số của kỳ được nêu."
    ve = pham_vi_noi if pham_vi_noi is not None else text
    nganh = chung_nganh or bool(CHI_NGANH.search(re.sub(r"\bngành với\b", "", ve, flags=re.I))
                                or PHAM_VI_NGAN_HANG.search(ve))
    if dk["pham_vi"] in NGANH and re.search(r"\btỷ lệ (?:các )?(?:doanh nghiệp|công ty) có\b", ve, re.I):
        nganh = True
    if nganh and CHI_TIEU.search(ve) and dk["pham_vi"] == "doanh_nghiep" and not re.search(r"\.so_nganh$|\.percentile$", fact["id"]):
        yield "phạm vi", f"Cụm “{token}” là {ten} của doanh nghiệp. Ghi tên doanh nghiệp hoặc dùng số của ngành."
    elif not nganh and dk["pham_vi"] in NGANH and (CHI_TIEU.search(ve) or MA_BIEN_DONG.search(ve)) and not nhac_nganh:
        yield "phạm vi", f"Cụm “{token}” là {ten} · {_pham_vi_chu(dk)}. Ghi rõ phạm vi ngành khi dẫn số."
    if tang in {"loi_nhuan_gop", "lntt"} and TANG_SAU_THUE.search(tang_noi if tang_noi is not None else text):
        how = ("Ghi đúng tầng lợi nhuận hoặc lấy số đóng góp vào lợi nhuận sau thuế."
               if tang == "loi_nhuan_gop" else "Ghi tác động lên LNTT.")
        yield "tầng", f"Cụm “{token}” là {ten}. {how}"


def _loi_chieu(prefix, token, fact):
    dk = fact["nghia"]
    v = fact["printed"]["value"]
    if not v or not (DELTA.search(fact["id"]) or re.search(r"_qoq$|\.r(?:3|6|12)$", fact["id"])):
        return None
    verbs = list(DONG_TU.finditer(prefix))
    if not verbs:
        return None
    verb = verbs[-1]
    if re.search(r"\b(?:không|chưa)\s*$", prefix[:verb.start()], re.I):
        return None
    if not re.fullmatch(r"\s*(?:(?:thêm|mạnh(?: mẽ)?|nhẹ|trưởng|nhanh|sâu|vọt|hơn|còn|lên|xuống|ở mức|được|khoảng|gần|tới|đến|xấp xỉ)\s+)*", prefix[verb.end():]):
        return None
    lead = prefix[:verb.start()]
    if (re.search(r"(?:^|\.)(?:dong_gop|bridge\.yoy|phan_ra)\.(?:selling_exp|ga_exp|fin_expense\w*|interest_expense|opex|provision|costs|tax)(?:\.|$)", fact["id"])
            and re.search(r"\b(?:chi phí|dự phòng|thuế|lãi vay|giá vốn)\b", lead, re.I)
            and not re.search(r"\b(?:làm|kéo|khiến|giúp|đóng góp|LNST|LNTT|lợi nhuận)\b", lead, re.I)):
        v = -v
    tu = verb[0].lower()
    if tu in {"cải thiện", "phục hồi", "xấu đi"}:
        if dk["chieu"] == "trung_tinh":
            return None
        duong = (tu != "xấu đi") == (dk["chieu"] == "tang_la_tot")
    else:
        duong = tu in {"tăng", "mở rộng"}
    if duong != (v > 0):
        dau = "tăng" if v > 0 else "giảm"
        return f"Cụm “{verb[0]}” đi với {token}. Dữ kiện {dk['ten']} ghi chiều {dau}. Sửa động từ thành “{dau}”."
    return None


def _loi_so_sanh(text, nums):
    for (a, b, f, x), (c, d, g, y) in zip(nums, nums[1:]):
        giua = text[b:c]
        vs = list(SO_SANH.finditer(giua))
        if re.search(r"\b(?:nếu|khi|hoặc|củng cố|yếu đi|làm yếu|không|chưa)\b", giua, re.I):
            continue
        if len(vs) == 1 and not _cac_so(giua) and f["id"] != g["id"] and _nhom_don_vi(f["nghia"]) == _nhom_don_vi(g["nghia"]):
            v = vs[0]
            so = f["printed"]["value"] - g["printed"]["value"]
            if (v[0].lower() == "thấp hơn" and so >= 0) or (v[0].lower() != "thấp hơn" and so <= 0):
                chieu = "cao hơn" if so > 0 else "thấp hơn" if so < 0 else "bằng"
                return (f"Cụm “{text[a:d]}”. Dữ kiện {f['nghia']['ten']} {x} {chieu} {g['nghia']['ten']} {y}. "
                        f"Đổi từ so sánh thành “{chieu}”.")
    if len(nums) == 1 and re.search(r"P/B.{0,65}\bhợp lý\b", text, re.I) and (v := SO_SANH.search(text)):
        _, _, f, x = nums[0]
        if f["id"] == "dg.nhan.lech_hop_ly":
            so = f["printed"]["value"]
            hop_ly_truoc = bool(re.search(r"P/B\s+hợp lý", text[:v.start()], re.I))
            if hop_ly_truoc:
                so = -so
            if so and (v[0].lower() != "thấp hơn") != (so > 0):
                chieu = "cao hơn" if so > 0 else "thấp hơn"
                return f"Cụm “{v[0]}”. Dùng “{chieu}” khi viết thứ tự so sánh này với mức {x.lstrip('−-+')}."
    return None


def kiem_cau(text, facts, da_chon_nguon=False):
    """Trả cặp (luật, lý do) khi số và mệnh đề đủ rõ để kết luận."""
    if isinstance(facts, list):
        facts = chi_muc(facts)
    out = []
    chu = re.split(r"↳\s*Phản chứng\s*:?", text or "", maxsplit=1, flags=re.I)
    for part, chunk in enumerate(chu):
        for sentence in CAU.split(chunk):
            errors = []
            nums = _muc_khop(facts, sentence, errors, da_chon_nguon)
            errors[:0] = _kiem_ky_ty_so(sentence, facts, nums)
            if part == 0 and (loi := _loi_so_sanh(sentence, nums)):
                errors.append(("chiều", loi))
            if part == 0:
                errors.extend(_loi_ky_nhan_qua(sentence, nums))
            errors.extend(_loi_tung_so(sentence, nums))
            out.extend(_kem_cum(sentence, errors))
    return list(dict.fromkeys(out))


def _loi_ky_nhan_qua(sentence, nums):
    for (_, b, a, _), (c, _, z, _) in zip(nums, nums[1:]):
        giua = sentence[b:c]
        if {a["nghia"]["ky"], z["nghia"]["ky"]} == {"quy", "luy_ke"} and not re.search(
                r"\b(?:nhưng|còn|trong khi|dù)\b", giua, re.I) and (NGUYEN_NHAN.search(giua) or KET_QUA.search(giua)):
            yield "kỳ", "Một mệnh đề nhân quả ghép số quý với số lũy kế."


def _nam_song_song(sentence, nums):
    """Hai số liên tiếp giải thích hai năm đã liệt kê theo thứ tự trong cùng câu."""
    nam = list(re.finditer(r"\bnăm\s+(20\d{2}[AF])\b", sentence, re.I))
    if len(nam) != 2 or not re.search(r"\bvà\b", sentence[nam[0].end():nam[1].start()], re.I):
        return {}
    sau = [(a, b, f) for a, b, f, _ in nums if a > nam[-1].end()]
    if len(sau) != 2 or not re.search(r"\bvà\b", sentence[sau[0][1]:sau[1][0]], re.I):
        return {}
    if len({re.sub(r"\.20\d{2}[AF]$", "", f["id"], flags=re.I) for _, _, f in sau}) != 1:
        return {}
    return {a: m[1] for (a, _, _), m in zip(sau, nam)}


def _truoc_pham_vi(sentence, day_so, i, before, dk):
    """Chỉ khi đọc phạm vi, lùi qua cỡ mẫu và số kỳ đến ranh giới vế hoặc trị số trước."""
    j = i
    while j and SO_DEM_PHAM_VI.match(sentence, day_so[j - 1][1]):
        j -= 1
    ten = dk["ten"]
    nhan_co_phay = dk["pham_vi"] in NGANH and ", " in ten
    if j == i and not nhan_co_phay:
        return before
    start = day_so[j - 1][2] if j else 0
    prefix = _bo_dau_nguon(sentence[start:day_so[i][1]])
    # Dấu phẩy trong nguyên nhãn gợi ý (chẳng hạn “… của bài Định giá, ROE 4 quý”).
    if nhan_co_phay:
        prefix = re.sub(re.escape(ten), lambda m: m[0].replace(", ", " "), prefix, flags=re.I)
    prefix = MENH_DE.split(prefix)[-1]
    return VE.split(prefix)[-1]


def _loi_tung_so(sentence, nums):
    day_so = _cac_so(sentence)
    pos = {a: i for i, (_, a, _, _, _) in enumerate(day_so)}
    song_song = _nam_song_song(sentence, nums)
    # “Q mới tăng từ X lên Y so với Q cũ” đặt mốc theo thứ tự ngược với hai mức.
    quy = {}
    if len(day_so) == 2:
        (_, a, b, *_), (_, c, d, *_) = day_so
        first = re.search(QUY, sentence[:a], re.I)
        last = re.search(QUY, sentence[d:], re.I)
        if (first and last and re.search(r"\btừ\s*$", sentence[:a], re.I)
                and re.search(r"\b(?:lên|xuống|còn|đến)\s*$", sentence[b:c], re.I)
                and re.search(r"\bso với\s*$", sentence[d:d+last.start()], re.I)
                and len(re.findall(QUY, sentence, re.I)) == 2):
            quy = {a: last[0], c: first[0]}
    for a, b, f, tok in nums:
        i = pos[a]
        start = day_so[i - 1][2] if i else 0
        end = day_so[i + 1][1] if i + 1 < len(day_so) else len(sentence)
        prefix = MENH_DE.split(_bo_dau_nguon(sentence[start:a]))[-1]
        after = MENH_DE.split(_bo_dau_nguon(sentence[b:end]), maxsplit=1)[0]
        # Trong phép so sánh, chữ định phạm vi đi với số ở cùng vế.
        before = VE.split(prefix)[-1]
        suffix = VE.split(after, maxsplit=1)[0]
        if a in quy:
            before = re.sub(QUY, "", before, flags=re.I)
            suffix += " " + quy[a]
        dieu_kien = GIA_THIET.search(suffix)
        if dieu_kien and f["nghia"]["ky"] == "nam_du_phong" and (nam := MOC_F.search(prefix)):
            # Số dự phóng năm đứng trước giả thiết. Mốc quý trong giả thiết không phải kỳ của số.
            quan_sat, dieu_kien_chu = suffix[:dieu_kien.start()], suffix[dieu_kien.end():]
            if any(_quy_chu(q)[3:] != nam[0][:4] for q in re.finditer(QUY, dieu_kien_chu, re.I)):
                yield "kỳ", f"Cụm “{tok}” là số {nam[0]}. Dùng quý thuộc năm dự phóng trong vế điều kiện."
            suffix = quan_sat + " " + nam[0]
        before = re.sub(r"\b(?:lên|xuống|còn)\s*$", "", before, flags=re.I)
        if re.search(r"\bso với\b.{1,60}\b(?:lên|xuống|còn)\s*$", prefix, re.I):
            before = VE.split(re.split(r"\bso với\b", prefix, maxsplit=1, flags=re.I)[0])[-1]
        # Kỳ sau cụm phủ định hay đối chiếu là kỳ của vế khác.
        suffix = re.split(r"\b(?:không cùng|khác kỳ|từ mức)\b", suffix, maxsplit=1, flags=re.I)[0]
        if a in song_song or (re.search(r"\b(?:lên|xuống|đến)\s*$", prefix, re.I) and re.search(r"\(20\d{2}[AF]\)", suffix, re.I)):
            before = re.sub(r"\b(?:năm\s+)?20\d{2}[AF]\b", "", before, flags=re.I)
            suffix += " " + song_song.get(a, "")
        nhac_nganh = bool(re.match(r"\s*(?:điểm %|tỷ đồng|đồng|lần)?\s*(?:cao hơn|thấp hơn|ngang) (?:trung vị|bình quân)", after, re.I))
        if not so_duoc_phep.la_nguong("", sentence, a):
            pham_vi = _truoc_pham_vi(sentence, day_so, i, before, f["nghia"]) + " " + suffix
            yield from _loi_mot_so(before + " " + suffix, tok, f, nhac_nganh=nhac_nganh, pham_vi_noi=pham_vi)
        if loi := _loi_chieu(prefix, tok, f):
            yield "chiều", loi
        nghia = f["nghia"]
        goc = nghia.get("goc_so_sanh", "khong_co")
        # Cụm so sánh ở ngay cạnh số thuộc về số này. Nếu câu nêu hai gốc, ưu tiên vế sau số.
        goc_noi = _goc_trong_chu(after) or _goc_trong_chu(prefix)
        if not goc_noi and i == 0 and GOC_TRONG_CHU.match(sentence.lstrip(" -")):
            goc_noi = _goc_trong_chu(sentence[:a])
        if goc != "khong_co" and len(goc_noi) == 1 and goc not in goc_noi:
            wrong = GOC_TRONG_CHU.search(after) or GOC_TRONG_CHU.search(prefix)
            yield "gốc so sánh", (f"Cụm “{wrong[0] if wrong else tok}”. {tok} là {nghia['ten']} lấy gốc {GOC_SO_SANH[goc]}. "
                                  f"Ghi rõ “so với {GOC_SO_SANH[goc]}”.")
        if (can := nghia.get("gioi_han")) and _gioi_han(prefix) != can:
            yield "giới hạn", f"Nguồn ghi {TEN_CAN[can]} {tok}. Giữ giới hạn khi trích."
        if (f["printed"]["value"] < 0 and DELTA.search(f["id"])
                and re.search(r"\b(?:vượt|cao hơn)\b[^;:]{0,55}$", prefix, re.I)
                and not re.search(r"\b(?:chưa|không|nếu)\b", prefix, re.I)):
            yield "chiều", f"{tok} là chênh lệch âm. Dùng cách nói thấp hơn hoặc nêu chênh lệch có dấu."


# Tên chỉ tiêu trong mệnh đề. Trật tự ưu tiên các cụm cụ thể trước tên viết tắt.
CHI_TIEU_HOP_DONG = {
    "margin": r"biên (?:lợi nhuận )?gộp",
    "gross_profit": r"(?:lợi nhuận|lãi) gộp",
    "pbt": r"LNTT|lợi nhuận trước thuế",
    "tong": r"(?:LNST|lợi nhuận sau thuế)(?: (?:của )?(?:công ty|cổ đông) mẹ| mẹ)|lãi ròng",
    "npat": r"LNST|lợi nhuận sau thuế",
    "nim": r"NIM|biên lãi thuần",
    "nii": r"thu nhập lãi thuần|lãi thuần từ lãi",
    "nii_scale": r"(?:tăng trưởng |mở rộng |tăng )tín dụng|quy mô (?:tín dụng|cho vay|tài sản sinh lãi)|dư nợ cho vay|cho vay khách hàng",
    "provision": r"(?:chi phí )?dự phòng",
    "fin_income": r"(?:doanh thu|thu nhập) tài chính",
    "fin_expense_other": r"chi phí tài chính (?:khác|ngoài lãi vay)",
    "fin_expense": r"chi phí tài chính",
    "interest_expense": r"chi phí lãi vay|lãi vay",
    "jv_income": r"(?:lãi|lợi nhuận) (?:từ (?:công ty )?)?(?:liên doanh|liên kết)",
    "sga": r"chi phí bán hàng và quản lý",
    "selling_exp": r"chi phí bán hàng",
    "ga_exp": r"chi phí quản lý",
    "opex": r"chi phí hoạt động",
    "net_fee": r"lãi (?:thuần )?dịch vụ|phí dịch vụ",
    "other_non_interest": r"thu nhập ngoài lãi",
    "other_net": r"(?:thu nhập|lợi nhuận) khác",
    "tax": r"(?:chi phí )?thuế(?: thu nhập)?(?!\s+(?:TNCN|quan|nhập khẩu|chống bán phá giá))",
    "minority": r"(?:(?:lợi ích|phần) (?:của )?)?cổ đông không kiểm soát",
    "revenue": r"doanh thu(?: thuần)?",
    "roe": r"ROE",
    "bvps": r"BVPS|giá trị sổ sách(?: trên mỗi cổ phiếu)?",
    "eps": r"EPS|lãi trên mỗi cổ phiếu",
}
MAU_CHI_TIEU = re.compile("|".join(rf"(?P<{k}>\b(?:{mau})\b)" for k, mau in CHI_TIEU_HOP_DONG.items()), re.I)
MAU_CHI_TIEU_SO = re.compile(
    MAU_CHI_TIEU.pattern + r"|(?P<npl>\bnợ xấu\b)|(?P<roa>\bROA\b)|(?P<cir>\bCIR\b)|"
    r"(?P<pb>\bP/B\b)|(?P<pe>\bP/E\b)|(?P<debt_ebitda>\bnợ vay\s*/\s*EBITDA\b)|"
    r"(?P<debt>\b(?:dư nợ|nợ vay)\b)|(?P<gia>\bgiá (?:cổ phiếu|đóng cửa|[A-Z]{3})\b)", re.I)
TY_SO = re.compile(
    r"(?P<nim>\b(?:NIM|biên lãi thuần)\b)|(?P<cir>\bCIR\b)|(?P<roe>\bROE\b)|(?P<roa>\bROA\b)|"
    r"(?P<credit_cost>\bchi phí tín dụng\b)|(?P<cof>\b(?:COF|chi phí vốn)\b)|"
    r"(?P<yoea>\b(?:YOEA|lợi suất tài sản sinh lãi)\b)|"
    r"(?P<gross_margin>\bbiên (?:lợi nhuận )?gộp\b)|(?P<net_margin>\bbiên (?:lợi nhuận )?ròng\b)|"
    r"(?P<coverage>\b(?:tỷ lệ )?bao phủ nợ xấu\b)|(?P<npl>\b(?:tỷ lệ )?nợ xấu\b)", re.I)
BOI_CANH_4Q = re.compile(r"\b(?:(?:4|bốn) quý|12 tháng)\b(?!\s+(?:trước|tới|sau))", re.I)
KY_GAN = re.compile(r"\b(?:quý (?:này|gần nhất|mới nhất|vừa qua)|kết quả gần nhất)\b", re.I)
HIEU_QUA_NH = re.compile(r"\b(?:NIM|biên lãi(?: thuần)?|biên lãi suất|hiệu quả (?:hoạt động|sinh lời)|"
                          r"CIR|chi phí vốn|lợi suất tài sản sinh lãi)\b", re.I)
NIM_HAI_CO_SO = re.compile(r"\b(?:quy năm|năm hóa)\b", re.I)
NIM_CO_SO_FIIN = re.compile(r"\b(?:FIIN|bình quân (?:bốn|4) (?:điểm|quý))\b", re.I)


def _kem_cum(text, errors):
    """Giữ cụm luật đã trích. Luật cấu trúc dùng nguyên vế đang kiểm làm vị trí sửa."""
    for rule, message in errors:
        if message.startswith("Cụm “"):
            yield rule, message
            continue
        fragment = next((tok.strip() for tok, *_ in _cac_so(text) if tok.strip() in message), text.strip())
        yield rule, f"Cụm “{fragment}”. {message}"


def hai_moc_quy(cau, spans):
    """Ghép hai mức với hai mốc theo vị trí, trước hoặc sau số, không dò kỳ bằng trị số."""
    if len(spans) != 2:
        return []
    (a, b), (c, d) = spans
    parts = [cau[:a], cau[b:c], cau[d:]]
    marks = [list(re.finditer(QUY, part, re.I)) for part in parts]
    if sum(map(len, marks)) != 2 or len(marks[0]) > 1 or len(marks[-1]) > 1:
        return []
    # Tách giữa hai vế. Mốc duy nhất ở giữa thuộc vế còn thiếu mốc.
    if marks[0]:
        cut = b
    elif marks[2]:
        cut = c
    else:
        cut = b + marks[1][0].end()
    result = []
    for side in (cau[:cut], cau[cut:]):
        when = _quy_chu(re.search(QUY, side, re.I))
        kind = ("bon_quy" if BOI_CANH_4Q.search(side) else "quy" if re.search(r"\bquý\b|quy năm", side, re.I)
                else result[0][1] if result else "quy")
        result.append((when, kind))
    return result


def _kiem_ky_ty_so(cau, index, khop=None):
    """Đọc kỳ ngay cạnh mỗi trị số tỷ lệ, kể cả khi hai kỳ có cùng số đã làm tròn."""
    if not TY_SO.search(cau) or GIA_THIET.search(cau):
        return
    ratios = [f for fs in index.values() for f in fs if f.get("ky_ty_so") and f.get("unit") == "%"]
    if not ratios:
        return
    if khop is None:
        khop = _muc_khop(index, cau)
    nganh = {a: f for a, _, f, _ in khop if f["nghia"]["pham_vi"] in NGANH}
    by_metric = {}
    for fact in ratios:
        if m := TY_SO.search(fact["label"]):
            by_metric.setdefault(m.lastgroup, []).append(fact)
    metric, source, used = None, "", []
    nums = _cac_so(cau)
    # Khoản tiền đóng góp phía sau hai tỷ lệ không phải một mức tỷ lệ thứ ba.
    spans = [(a, b) for tok, a, b, _, _ in nums if _don_vi_cau(cau, b, tok) == "%"]
    moc = dict(zip((a for a, _ in spans), hai_moc_quy(cau, spans)))
    for i, (tok, a, b, value, decimals) in enumerate(nums):
        start = nums[i - 1][2] if i else 0
        end = nums[i + 1][1] if i + 1 < len(nums) else len(cau)
        before = MENH_DE.split(_bo_dau_nguon(cau[start:a]))[-1]
        after = MENH_DE.split(_bo_dau_nguon(cau[b:end]), maxsplit=1)[0]
        if m := list(TY_SO.finditer(before)):
            metric, source = m[-1].lastgroup, m[-1][0]
            before = before[m[-1].start():]
        elif re.search(r"\b(?:doanh thu|LNST|lợi nhuận|giá|dư nợ|EPS)\b", before, re.I):
            metric = None
        if _don_vi_cau(cau, b, tok) != "%" or metric not in by_metric or _ky_nam(before + after):
            continue
        if TY_SO.search(after):
            after = after[:TY_SO.search(after).start()]
        after = re.split(r"\b(?:so với|cao hơn|thấp hơn|tăng từ|giảm từ|còn|trong khi)\b", after, maxsplit=1, flags=re.I)[0]
        scope = before + " " + after
        kind = "bon_quy" if BOI_CANH_4Q.search(scope) else "quy" if re.search(r"\b(?:quý|Q[1-4])\b", scope, re.I) or KY_GAN.search(scope) else None
        period = next((_quy_chu(m) for m in re.finditer(QUY, scope, re.I)), None)
        number = re.search(r"\b(?:Q|quý\s+)([1-4])\b", scope, re.I)
        if a in moc and (metric == "nim" or metric in ("gross_margin", "net_margin") and "so với" not in cau):
            period, kind = moc[a]
        if not period and number:
            period = f"Q{number[1]}"
        facts = by_metric[metric]
        nguong = so_duoc_phep.la_nguong("", cau, a)
        # Số ngành khớp đúng nguồn và độ chính xác có thể trùng số doanh nghiệp làm tròn.
        # Giữ cách kiểm riêng cho ngưỡng tương lai, chỉ đổi nguồn khi đối chiếu số quan sát.
        if (not nguong and (f := nganh.get(a)) and f.get("period")
                and (m := TY_SO.search(f["nghia"]["ten"])) and m.lastgroup == metric):
            if not kind and not period:
                continue  # Không mặc định kỳ quý của doanh nghiệp cho số ngành.
            facts = [f]
        latest = max(f["period"] for f in facts)
        if not period and KY_GAN.search(scope):
            period = f"Q{latest[-1]}/{latest[:4]}"
        if period and nguong and not any(
                re.search(rf"\b{re.escape(period)}\b", f["nghia"]["nhan_ky"]) for f in facts):
            continue  # Mốc điều kiện của một quý khác kỳ quan sát, dù trùng số hiện tại.
        matching = [f for f in facts if abs(f["printed"]["value"] - value) <= 0.5 * 10 ** (-decimals) + 1e-9]
        if not matching:
            latest_fact = next((f for f in facts if f["period"] == latest and f["nghia"]["ky"] == "quy"), None)
            q = f"Q{latest[-1]}"
            if (latest_fact and kind == "quy" and period in {q, f"{q}/{latest[:4]}"}
                    and not re.search(r"\b(?:tăng|giảm|thay đổi)\s*$", before, re.I)):
                yield "kỳ", (f"Cụm “{(before + tok).strip()}”. {source} quý mới nhất là {latest_fact['display']} "
                              f"[{latest_fact['source']}]. Sửa trị số theo kỳ được nêu.")
            continue
        if any((kind == f["nghia"]["ky"] or kind is None and f["nghia"]["ky"] == "quy")
               and (not period or re.search(rf"\b{re.escape(period)}\b", f["nghia"]["nhan_ky"])) for f in matching):
            used.append((metric, kind or "quy"))
            continue
        ref = matching[0]
        correct = " hoặc ".join(f"{f['display']} ({f['nghia']['nhan_ky']})" for f in facts if f["period"] == latest)
        yield "kỳ", (f"Cụm “{(before + tok).strip()}” dùng {ref['display']} của {source} · {ref['nghia']['nhan_ky']}. "
                     f"Ghi đúng kỳ bên cạnh số. Mức ở kỳ mới nhất là {correct}.")
    if {kind for metric, kind in used if metric == "nim"} == {"quy", "bon_quy"} and not (
            NIM_HAI_CO_SO.search(cau) and NIM_CO_SO_FIIN.search(cau)):
        yield "cơ sở NIM", f"Cụm “{cau.strip()}”. Nêu NIM quý quy năm và NIM 4 quý theo FIIN khi đối chiếu."


def _nhac_nim(f):
    ky = _ky_chu(f.get("nghia") or thuoc_tinh(f), gon=True)
    return f"Nói về hiệu quả, biên lãi hay chi phí vốn thì dẫn NIM quý quy năm {ky} là {f['display']} [{f['source']}] trong phần giải thích."


def _nim_luan_diem(text, pack):
    latest = next((f for f in pack.get("facts") or [] if f["id"] == "bc.dn.nim_quy"), None)
    if not latest or not (m := HIEU_QUA_NH.search(text)):
        return []
    index = chi_muc([latest])
    for sentence in CAU.split(text):
        for a, b, _, _ in _muc_khop(index, sentence):
            names = list(TY_SO.finditer(sentence[:a]))
            if not names or names[-1].lastgroup != "nim":
                continue
            scope = sentence[names[-1].start():b]
            # Mốc có thể nằm sau số và sau dấu nguồn.
            if following := re.match(r"\s*%?\s*(?:\[S\d+\]\s*)?(?:tại|ở|trong) (Q[1-4]/20\d\d)\b", sentence[b:], re.I):
                scope += " " + following[1]
            if BOI_CANH_4Q.search(scope) or re.search(r"\b(?:TTM|20\d\d[AF]|cả năm)\b", scope, re.I):
                continue
            quarters = [_quy_chu(q) for q in re.finditer(QUY, scope, re.I)]
            expected = _ky_chu(latest.get("nghia") or thuoc_tinh(latest), gon=True)
            if (quarters and quarters[-1] == expected) or (not quarters and re.search(r"\bquý\b", scope, re.I)
                    and not re.search(r"\bquý [1-4]\b", scope, re.I)):
                return []
    return [("NIM quý mới nhất", f"Cụm “{m[0]}”. " + _nhac_nim(latest))]


def _kiem_roe_nganh(cau, facts):
    if not re.search(r"\bROE\b", cau, re.I) or not CHI_NGANH.search(cau) or not DOI_CHIEU.search(cau):
        return
    matched = _muc_khop(facts, cau)
    bank = next((f for _, _, f, _ in matched if f["id"] in {"bc.dn.roe_bon_quy", "bc.dn.roe_quy"}), None)
    industry = next((f for _, _, f, _ in matched if f["nghia"]["pham_vi"] in NGANH and "roe" in _chi_tieu_du_kien(f)), None)
    if bank and industry and bank["nghia"].get("cach_tinh") != industry["nghia"].get("cach_tinh"):
        yield "cơ sở ROE", (f"Cụm “{cau.strip()}”. ROE ngân hàng {bank['display']} [{bank['source']}] dùng "
                            f"{bank['nghia']['cach_tinh']}, còn ROE ngành {industry['display']} [{industry['source']}] "
                            "dùng cơ sở của bảng ngành. Dẫn hai ROE cùng nguồn khi so trực tiếp.")
MOC_F = re.compile(r"\b(20\d{2})F\b", re.I)
SO_NOI = re.compile(r"(?<![\w/.,])[-−+]?\d+(?:[.]\d{3})*(?:,\d+)?(?![\w/.,])")
DOI_CHIEU = re.compile(r"\b(?:cao hơn|thấp hơn|nhỉnh hơn|so với|gấp|vượt|kém hơn|tăng từ|giảm từ|chênh lệch với)\b", re.I)
PHAN_CON_LAI = re.compile(r"\b(?:phần còn lại|phần chênh(?: lệch)?|(?:riêng|còn|phần|cho|thuộc|trong) quý (?:[1-4]|IV|cuối)|(?:riêng|còn|cho|thuộc|trong) Q[1-4])\b", re.I)
NOI_KET_QUA = r"do đó|do vậy|vì vậy|vì thế"
NGUYEN_NHAN = re.compile(r"\b(?:vì(?!\s+(?:vậy|thế)\b)|nhờ|(?<!tự )(?<!lý )do(?!\s+(?:đó|vậy)\b)|nguyên nhân là|động lực đến từ)\b", re.I)
KET_QUA = re.compile(rf"\b(?:{NOI_KET_QUA}|nên|khiến|dẫn đến|kéo|đưa|giúp|làm cho)\b", re.I)
GIA_THIET = re.compile(r"\b(?:nếu|giả sử|giả thiết|với điều kiện|trong kịch bản)\b", re.I)
THAY_DOI = re.compile(r"\b(tăng|giảm|lên|xuống|còn|đi ngang|phục hồi|suy giảm|cải thiện)\b", re.I)
HAN_CHE = re.compile(r"\b(?:góp phần|tạo áp lực|hạn chế|kìm|làm chậm|cản|tác động riêng)\b", re.I)
VE_RIENG = re.compile(r",\s+(?:còn|và|sau đó)\b|\b(?:dù|trong khi|nhưng|hoặc)\b", re.I)
VE_NHAN_QUA = re.compile(rf"{VE_RIENG.pattern}|,\s+(?!liên kết\b)|:\s+(?!\()", re.I)


def _chi_tieu(text):
    return [(m.lastgroup, m) for m in MAU_CHI_TIEU.finditer(text)]


def _ky_nam(cau):
    return [m[0].upper() for m in MOC_F.finditer(cau)]


def _so_noi(text):
    return float(text.replace(".", "").replace(",", ".").replace("−", "-"))


def _dai_ky(text, matches_so=()):
    if re.search(BON_QUY, text, re.I) or re.search(r"\b(?:cả năm|20\d{2}[AF]|12 tháng)\b", text, re.I):
        return 12
    if m := re.search(THANG_LUY_KE, text, re.I):
        return int(m[1])
    m = re.search(r"\b(3|6|9|ba|sáu|chín)\s+tháng", text, re.I)
    if m and re.search(r"lũy kế|luỹ kế|đầu năm|đến", text, re.I):
        return {"ba": 3, "sáu": 6, "chín": 9}.get(m[1].lower(), int(m[1]) if m[1].isdigit() else None)
    if re.search(LUY_KE, text, re.I):
        q = re.search(QUY, text, re.I)
        return 3 * int(_quy_chu(q)[1]) if q else None
    if re.search(QUY_CHU, text, re.I):
        return 3
    if len(matches_so) == 1:
        fact = matches_so[0][2]
        return fact["nghia"].get("so_thang")
    return None


def _bien_quy_va_bon_quy(a, b, facts):
    """Cho đối chiếu hai mức biên cùng định nghĩa, cùng phạm vi và ghi rõ hai kỳ."""
    ma, mb = TY_SO.search(a), TY_SO.search(b)
    if not ma or ma.lastgroup not in {"gross_margin", "net_margin"} or mb and ma.lastgroup != mb.lastgroup:
        return False
    if {_dai_ky(a), _dai_ky(b)} != {3, 12}:
        return False
    x, y = _muc_khop(facts, a), _muc_khop(facts, b)
    if not x or not y:
        return False
    f, g = x[-1][2], y[0][2]
    fx, gx = f["nghia"], g["nghia"]
    return (fx["don_vi"] == gx["don_vi"] == "%" and fx["pham_vi"] == gx["pham_vi"]
            and fx["goc_so_sanh"] == gx["goc_so_sanh"] == "khong_co"
            and {fx["ky"], gx["ky"]} == {"quy", "bon_quy"}
            and _dai_ky(a) == fx["so_thang"] and _dai_ky(b) == gx["so_thang"]
            and (mf := TY_SO.search(fx["ten"])) and (mg := TY_SO.search(gx["ten"]))
            and ma.lastgroup == mf.lastgroup == mg.lastgroup)


def _kiem_do_dai(text, facts, luy_ke, cau_sau, cau_truoc):
    if not PHAN_CON_LAI.search(text + " " + cau_sau):
        head, sep, body = text.partition(":")
        so_sanh = body if sep and not _chi_tieu(head) and re.search(QUY, body, re.I) else text
        for ve in VE_RIENG.split(so_sanh):
            for m in DOI_CHIEU.finditer(ve):
                a, b = ve[:m.start()], ve[m.end():]
                if re.match(r"\s*(?:cùng kỳ|kỳ trước|quý trước|năm trước)\s*(?:,|$)", b, re.I):
                    continue
                b = KET_QUA.split(NGUYEN_NHAN.split(b, maxsplit=1)[0], maxsplit=1)[0]
                x, y = ([(n, u[1].casefold()) for n in SO_NOI.finditer(s) if (u := DON_VI_CAU.match(s, n.end()))]
                        for s in (a, b))
                if not x or not y or x[-1][1] != y[0][1] or not _chi_tieu(a) or so_duoc_phep.la_nguong("", ve, m.end() + y[0][0].start()):
                    continue
                # “Cả năm khó đạt X nếu Q4 thấp hơn Y của Q3” so hai quý trong vế điều kiện.
                if re.search(rf"\bnếu\s+{QUY}\s*$", a[x[-1][0].end():], re.I) and re.search(QUY, b, re.I):
                    continue
                da, db = (_dai_ky(v, _muc_khop(facts, v)) for v in (a, b))
                if da and db and da != db:
                    if ({da, db} == {3, 12} and TY_SO.search(a) and TY_SO.search(a).lastgroup == "nim"
                            and NIM_HAI_CO_SO.search(ve) and NIM_CO_SO_FIIN.search(ve)):
                        continue
                    if _bien_quy_va_bon_quy(a, b, facts):
                        continue
                    lo, hi = x[-1][0].start(), m.end() + y[0][0].end()
                    yield "độ dài kỳ", (f"Cụm “{ve[lo:hi]}”. Hai vế so {da} tháng với {db} tháng. "
                                         "Dùng hai kỳ cùng độ dài hoặc ghi rõ phần còn lại.")
                    break
    if not luy_ke or not re.search(LUY_KE, text, re.I):
        return
    if not _chi_tieu(text) and len(prev := _chi_tieu(cau_truoc)) == 1:
        text = prev[0][1][0] + " " + text
    for ve in re.split(rf"{MENH_DE.pattern}|{KET_QUA.pattern}|\b(?:và|hoặc)\b", text, flags=re.I):
        if not re.search(LUY_KE, ve, re.I):
            continue
        for k, chi in _chi_tieu(ve):
            sau = ve[chi.end():]
            m = re.match(r".{0,48}?\b(tăng|giảm)\s+(?:chỉ\s+)?([-−+]?\d+(?:,\d+)?)\s*%", sau, re.I)
            keys = ("npat_parent",) if k == "tong" else (k,)
            if k == "npat" and not re.search(r"\bhợp nhất\b", sau, re.I):
                keys = ("npat", "npat_parent")
            refs = [v for key in keys if (v := luy_ke["dong"].get(key, {}).get("pct")) is not None]
            if not m or not refs or re.search(r"\b(?:nhanh hơn|chậm hơn)\b", sau[:m.start(1)], re.I):
                continue
            if (dai := _dai_ky(ve)) and dai != luy_ke["so_thang"]:
                continue
            val = abs(_so_noi(m[2])) * (1 if m[1].lower() == "tăng" else -1)
            le = len(m[2].partition(",")[2])
            if all(abs(val - ref) > 0.5 * 10 ** (-le) + 1e-9 for ref in refs):
                from lib.z2doc import show
                msg = (f"{chi[0]} lũy kế {luy_ke['so_thang']} tháng thay đổi {show(refs[0], le)}%."
                       if len(refs) == 1 else "Ghi rõ lợi nhuận hợp nhất hay phần của công ty mẹ.")
                yield "số lũy kế", f"Cụm “{chi[0]}{m[0]}”. {msg} Dùng đúng chỉ tiêu và kỳ."


def _tach_nhan_qua(cau, truoc):
    """Lấy từng cặp nguyên nhân, kết quả có từ nối rõ, kể cả câu nối với câu trước."""
    links = list(re.finditer(rf"(?:{KET_QUA.pattern}|{NGUYEN_NHAN.pattern})", cau, re.I))
    for i, v in enumerate(links):
        start = links[i - 1].end() if i else 0
        end = links[i + 1].start() if i + 1 < len(links) else len(cau)
        a = VE_NHAN_QUA.split(cau[start:v.start()].rstrip(" ,"))[-1]
        b = VE_NHAN_QUA.split(cau[v.end():end].lstrip(" ,:"), maxsplit=1)[0]
        if i and not _chi_tieu(a) and re.match(r"\s*(?:khoản|điều|con số|chỉ tiêu|mức)\b", a, re.I):
            link = links[i - 1]
            if KET_QUA.fullmatch(link[0]):
                lo = links[i - 2].end() if i > 1 else 0
                a = VE_NHAN_QUA.split(cau[lo:link.start()].rstrip(" ,"))[-1]
        if NGUYEN_NHAN.fullmatch(v[0]):
            if v[0].lower() == "vì" and re.match(r"\s*sao\b", b, re.I):
                continue
            yield b, a if _chi_tieu(a) else truoc if v[0].lower() == "nguyên nhân là" else a
        else:
            yield (truoc if re.fullmatch(NOI_KET_QUA, v[0], re.I) and not a.strip() else a), b


def _thanh_phan(k, dong):
    if k == "gross_profit":
        return ("revenue", "margin")
    if k == "sga":
        return ("selling_exp", "ga_exp")
    if k == "nii":
        return ("nii_scale", "nim") if "nii_scale" in dong else ("nii",)
    if k == "fin_expense" and k not in dong:
        return ("fin_expense_tong",)
    if k == "other_non_interest":
        return ("net_fee", "other_non_interest")
    return (k,)


def _dong_khop(keys, dong):
    if "fin_expense" in keys:
        keys = [k for k in keys if k not in {"interest_expense", "fin_expense_other"}]
    return {k: dong[k] for ten in keys for k in _thanh_phan(ten, dong) if k in dong}


def _kiem_thay_doi(nguyen_nhan, ket_qua, ky, bang, dich):
    dong = {**bang["dong"], **(bang.get("chi_tiet") or {})}
    ten = list(dict.fromkeys(k for k, _ in _chi_tieu(nguyen_nhan)))
    if "nii_scale" in ten and dich == "nii":
        ten = [k for k in ten if k != "revenue"]
    tac_dong = _dong_khop(ten, dong)
    if not ten or not tac_dong or not THAY_DOI.search(ket_qua):
        return None
    if _ky_nam(nguyen_nhan) and ky not in _ky_nam(nguyen_nhan) and not re.search(r"cùng kỳ|năm trước", nguyen_nhan, re.I):
        return f"Nguyên nhân phải giải thích thay đổi từ {bang['goc']} đến {ky}."
    if dich in ("gross_profit", "nii"):
        muc = sum(_dong_khop([dich], dong).values())
    else:
        muc = bang[dich]
    net = sum(tac_dong.values())
    tien = tu_dien()["nhan_qua_du_phong_pct"]
    if abs(net) >= abs(muc) * tien / 100 and net * muc < 0 and re.search(r"\bchỉ (?:tăng|lên|giảm|xuống)\b", ket_qua, re.I):
        return None
    if not muc or net * muc <= 0 or abs(net) < abs(muc) * tien / 100:
        return f"Thành phần được nêu phải cùng chiều và đạt ít nhất {tien}% mức thay đổi từ {bang['goc']} đến {ky}."
    if dich not in ("tong", "npat") or HAN_CHE.search(nguyen_nhan + " " + ket_qua):
        return None
    if set(tac_dong) <= {"revenue", "margin"}:
        gop = dong["revenue"] + dong["margin"]
        if gop * muc <= 0:
            return f"Lợi nhuận gộp và lợi nhuận sau thuế đổi khác chiều trong {ky}. Nêu các dòng sau lợi nhuận gộp."
    if not set(tac_dong) & {"tax", "minority"} and bang["pbt"] * muc <= 0:
        return f"Lợi nhuận trước và sau thuế đổi khác chiều trong {ky}. Nêu tác động của thuế hoặc cổ đông không kiểm soát."
    return None


def _kiem_nhan_qua(cau, truoc, goc):
    if GIA_THIET.search(cau):
        return
    for a, b in _tach_nhan_qua(cau, truoc):
        if re.match(rf"^[\s*]*(?:{QUY}\s+)?(?:(?:cần|nên|tiếp tục) )*(?:ưu tiên theo dõi|theo dõi|chú ý|quan sát)\b", b, re.I):
            continue
        b_tieu_chi = re.split(r"\b(?:nhanh hơn|chậm hơn|cao hơn|thấp hơn)\b", b, maxsplit=1, flags=re.I)[0]
        dichs, ngs = _chi_tieu(b_tieu_chi), _chi_tieu(a)
        ky_f = _ky_nam(b)
        if not dichs and ky_f and re.search(r"\b(?:con số này|chỉ tiêu này|mức này)\b", b, re.I):
            dichs = _chi_tieu(truoc)[:1]
        if not dichs or not ngs:
            continue
        dich = dichs[0][0]
        k = ngs[0][0]
        khong_lien_quan = tu_dien()["khong_quan_he_mo_hinh"].get(dich) or ()
        if dich == "nim" and k == "nii_scale" and re.search(r"\b(?:cơ cấu|danh mục|lợi suất|chi phí vốn|huy động)\b", a + " " + cau, re.I):
            continue
        if (ky_f or SO_NOI.search(a) and SO_NOI.search(b)) and k in khong_lien_quan:
            yield "quan hệ mô hình", (f"Cụm “{ngs[0][1][0]}” được nêu làm nguyên nhân. "
                                      f"Mô hình không tính trực tiếp {dichs[0][1][0]} từ chỉ tiêu này. Ghi riêng hai dữ kiện.")
            continue
        if not ky_f and dich in ("tong", "npat") and re.search(LUY_KE, b, re.I):
            ds = (goc.get("luy_ke") or {}).get("dong", {})
            cause = (ds.get(k) or {}).get("doi")
            effect = (ds.get("npat_parent" if dich == "tong" else dich) or {}).get("doi")
            if not re.search(LUY_KE, a, re.I) and re.search(QUY_CHU, a, re.I):
                yield "độ dài kỳ", (f"Cụm “{a.strip()}” nói về số quý. Dùng nguyên nhân cùng kỳ lũy kế "
                                     "để giải thích thay đổi lợi nhuận lũy kế.")
                continue
            if k == "revenue" and cause is not None and effect is not None and cause * effect < 0:
                yield "nhân quả lũy kế", (f"Cụm “{a.strip()}”. Doanh thu lũy kế đổi khác chiều với lợi nhuận. "
                                          "Nêu dòng thay đổi cùng chiều với lợi nhuận trong kỳ.")
        # “2027F tăng lên X từ Y năm 2026F” nêu kỳ đích trước kỳ gốc.
        ky = ky_f[-1] if ky_f else None
        if len(ky_f) == 2 and re.search(r"20\d\dF\b.*\b(?:từ|so với)\b.*20\d\dF\b", b, re.I):
            ky = ky_f[0]
        bang = (goc.get("du_phong") or {}).get(ky)
        if bang and dich in {"tong", "npat", "pbt", "gross_profit", "nii"}:
            if (loi := _kiem_thay_doi(a, b, ky, bang, dich)):
                yield "nhân quả dự phóng", f"Cụm “{a.strip()}”. {loi}"


BU_TRU = re.compile(r"\b((?:(?:chưa|không)\s+)?bù (?:hết|toàn bộ)|bù một phần|chưa đủ bù|không đủ bù|"
                     r"không đóng góp|không đẩy lợi nhuận)\b", re.I)


def _ky_dong_gop(text, goc):
    ky = _ky_nam(text)
    if ky:
        return (goc.get("du_phong") or {}).get(ky[-1], {}).get("dong", {})
    q = goc.get("quy") or {}
    qs = [f"{label[3:]}Q{label[1]}" for m in re.finditer(QUY, text, re.I) if (label := _quy_chu(m))]
    if qs and q.get("ky") not in qs or re.search(LUY_KE, text, re.I):
        return {}
    return q.get("dong", {})


def _kiem_bu_tru(cau, goc):
    dong = _ky_dong_gop(cau, goc)
    if not dong:
        return
    for m in BU_TRU.finditer(cau):
        tu = m[0].lower()
        a, b = cau[:m.start()], cau[m.end():]
        trai, phai = _chi_tieu(a), _chi_tieu(b)
        if tu.startswith("không đóng góp") or tu == "không đẩy lợi nhuận":
            if re.search(r"\b(?:hoạt động chính|hoạt động cốt lõi)\b", a, re.I):
                keys = ("revenue", "margin", "selling_exp", "ga_exp")
                if all(k in dong for k in keys) and sum(dong[k] for k in keys) > 0.05:
                    yield "bù trừ", (f"Cụm “{m[0]}”. Hoạt động chính vẫn đóng góp dương sau chi phí bán hàng và quản lý. "
                                      "Ghi rõ phần đóng góp dương.")
            elif trai:
                d = _dong_khop([trai[-1][0]], dong)
                if d and (abs(sum(d.values())) if tu == "không đóng góp" else sum(d.values())) > 0.05:
                    yield "bù trừ", f"Cụm “{m[0]}”. Dữ kiện có đóng góp của thành phần này. Ghi mức và chiều đóng góp."
            continue
        if not trai or not phai:
            continue
        ben_a, ben_b = trai[-1][0], phai[0][0]
        x, y = (_dong_khop([k], dong) for k in (ben_a, ben_b))
        if not x or not y or set(x) & set(y):
            continue
        # Doanh thu và biên trực tiếp vào lợi nhuận gộp. Lợi nhuận gộp và chi phí được so ở tầng trước thuế.
        tang = {"revenue": 0, "margin": 0, "tax": 2, "minority": 2}
        if tang.get(ben_a, 1) != tang.get(ben_b, 1):
            continue
        ta, tb = sum(x.values()), sum(y.values())
        tu_du = tu in {"bù hết", "bù toàn bộ"}
        if ta * tb >= 0 or tu_du != (abs(ta) >= abs(tb)):
            from lib.z2doc import show
            yield "bù trừ", (f"Cụm “{m[0]}”. Hai tác động cùng tầng là {show(ta, 1)} và {show(tb, 1)} tỷ đồng. "
                              "Sửa mức bù trừ theo hai trị số này.")


SO_TIEN_SU_KIEN = re.compile(rf"({SO_NOI.pattern})\s*tỷ đồng", re.I)
DA_XAY_RA = re.compile(
    rf"\b(?:(?:đã\s+|(?:hoàn tất|hoàn thành)\s+(?:đợt |việc )?)"
    rf"(?:huy động|(?<!đóng )góp|bổ sung vốn|phát hành|mua lại|chào bán)"
    rf"(?:\s+vốn\b|\s+{SO_TIEN_SU_KIEN.pattern})?|vốn được bổ sung|"
    rf"(?:huy động(?: thành công)?|(?<!đóng )góp)\s+{SO_TIEN_SU_KIEN.pattern}|huy động thành công)\b", re.I)
NGHIA_DONG_GOP = re.compile(
    r"\b(?:góp phần|đóng góp)\b|^\s*(?:vào|cho)\s+(?:lợi nhuận|doanh thu|tăng trưởng|biên|LNST|LNTT|"
    r"mức tăng|mức giảm|kết quả|lãi gộp)\b", re.I)
DOI_TUONG_VON = {
    "góp": r"^\s*(?:vốn\b|(?:lập|thành lập)\s+công ty\b|"
           r"(?:vào|cho)\s+(?:(?:vốn|công ty(?: con)?|doanh nghiệp|dự án|liên doanh|pháp nhân)\b|[A-Z]{3}\b))",
    "huy động": r"^\s*(?:vốn|trái phiếu|nợ vay|(?:cho|vào) dự án|từ (?:cổ đông|nhà đầu tư|thị trường vốn))\b",
    "mua lại": r"^\s*(?:(?:[\d.,]+\s*(?:triệu|tỷ|nghìn|ngàn)?|toàn bộ)\s+)?"
               r"(?:cổ (?:phiếu|phần)|trái phiếu|phần vốn|vốn góp|nợ|công ty)\b",
    "phát hành": r"^\s*(?:(?:thêm|[\d.,]+\s*(?:triệu|tỷ|nghìn|ngàn)?)\s+)?(?:cổ (?:phiếu|phần)|trái phiếu|ESOP|riêng lẻ)\b",
    "chào bán": r"^\s*(?:(?:thêm|[\d.,]+\s*(?:triệu|tỷ|nghìn|ngàn)?)\s+)?(?:cổ (?:phiếu|phần)|trái phiếu|riêng lẻ)\b",
}
NHOM_VON = {"góp": {"gop_von"}, "huy động": {"huy_dong", "trai_phieu", "chao_ban"},
            "mua lại": {"mua_lai_esop", "mua_lai", "trai_phieu"}, "phát hành": {"chao_ban", "trai_phieu", "esop"},
            "chào bán": {"chao_ban", "trai_phieu", "esop"}}
NGAY_CAU = re.compile(rf"(?P<ngay>{NGAY})|\b(?:ngày|hôm|hết|tính đến|tại|đến)\s+(?P<ngay_ngan>\d{{1,2}}/\d{{1,2}})\b(?!/)", re.I)
CONG_BO = re.compile(r"\b(?:công bố|đăng tin|đưa tin|thông báo|báo cáo kết quả|tin ngày)\b", re.I)
NGHI_QUYET = re.compile(r"\b(?:thông qua|phê duyệt|ban hành)\b.{0,38}\b(?:nghị quyết|chủ trương|phương án)\b", re.I)
CHUA_XAY_RA = re.compile(r"\b(?:chưa|dự kiến|kế hoạch|theo phương án|đề xuất|đăng ký|sẽ|có thể|dự định|phương án|phê duyệt(?: chủ trương)?)\b", re.I)
MUC_DICH_ESOP = re.compile(r"\b(?:để|nhằm|phục vụ) (?:tiếp tục |triển khai |thực hiện |chương trình )?ESOP\b", re.I)


def _ngay_noi(text, nam):
    days = set()
    # Không đọc Q3/2026 hoặc tháng 11/2026 thành ngày.
    for m in NGAY_CAU.finditer(text):
        s = m["ngay"] or m["ngay_ngan"]
        if "/" in s:
            parts = s.split("/")
            if len(parts[-1]) == 4 and len(parts) == 2:
                continue
            d, month, *y = parts
            s = f"{y[0] if y else nam}-{month.zfill(2)}-{d.zfill(2)}"
        if day := su_kien._day(s):
            days.add(day)
    return days


def _so_tien_su_kien(text):
    return {_so_noi(m[1]) for m in SO_TIEN_SU_KIEN.finditer(text)}


def _giao_dich_da_noi(cau, events):
    for m in DA_XAY_RA.finditer(cau):
        phrase, after = m[0], cau[m.end():]
        action = next((k for k in DOI_TUONG_VON if k in phrase.casefold()), None)
        if action is None or phrase.casefold().endswith("góp vốn"):
            yield m, None
            continue
        if NGHIA_DONG_GOP.search(phrase) or NGHIA_DONG_GOP.match(_bo_dau_nguon(after)):
            continue
        if hit := re.match(rf"(?:\s*{MARKER.pattern})*{DOI_TUONG_VON[action][1:]}", after, re.I):
            yield m, hit
            continue
        amount = _so_tien_su_kien(phrase)
        if amount and any(NHOM_VON[action].intersection(e["nhom"]) and amount & _so_tien_su_kien(e["mo_ta"]) for e in events):
            yield m, None


def _trich_su_kien(events):
    if not events:
        return "Kho chưa có kết quả giao dịch khớp."
    return "Nguồn ghi " + " hoặc ".join(f"“{e['mo_ta']}” ({e.get('trang_thai') or 'chưa rõ trạng thái'})" for e in events) + "."


def _su_kien_khop(cau, events, ngay):
    nhom = su_kien.nhom_du_kien(cau)
    if len(nhom) > 1:
        nhom.discard("huy_dong")
    if not nhom:
        for m, _ in _giao_dich_da_noi(cau, events):
            nhom.update(k for action, keys in NHOM_VON.items() if action in m[0].casefold() for k in keys)
    # Bản tin đầu tư lập công ty có thể không được gắn nhóm như nghị quyết góp vốn.
    ds = [e for e in events if nhom.intersection(e["nhom"]) or (
        "gop_von" in nhom and re.search(r"\bđầu tư (?:hơn )?[\d.,]+ tỷ.*thành lập công ty", e["mo_ta"], re.I))]
    if "cổ phiếu esop" in cau.casefold() and "mua_lai_esop" in nhom:
        ds = [e for e in ds if e.get("doi_tuong") == "cổ phiếu ESOP"]
    ngay_noi = _ngay_noi(cau, ngay[:4])
    co_ngay = [e for e in ds if ngay_noi.intersection(e[k] for k in (
        "ngay_dang_tin", "ngay_nghi_quyet", "ngay_giao_dich", "ngay_hoan_tat"))]
    if co_ngay:
        return co_ngay
    # Ưu tiên đúng giao dịch có số tiền và mục đích trước khi so cụm từ trong tiêu đề.
    claim = _so_tien_su_kien(cau)
    if khop := [e for e in ds if claim & _so_tien_su_kien(e["mo_ta"])]:
        ds = khop
    if khop := [e for e in ds if e.get("muc_dich") and e["muc_dich"].casefold() in cau.casefold()]:
        ds = khop
    elif not claim and (khop := [e for e in ds if su_kien.nhan_ra(cau, e)]):
        ds = khop
    if not ds:
        return []
    gan = max(e["ngay_dang_tin"] for e in ds)
    return [e for e in ds if e["ngay_dang_tin"] == gan]


def _kiem_su_kien(cau, truoc, goc, events, ngay):
    if GIA_THIET.search(cau):
        return
    ds = _su_kien_khop(cau, events, ngay)
    if (m := MUC_DICH_ESOP.search(cau)) and "mua_lai_esop" in su_kien.nhom_du_kien(cau):
        if not any(e.get("muc_dich") == "thực hiện ESOP" for e in ds):
            yield "đối tượng sự kiện", f"Cụm “{m[0]}”. {_trich_su_kien(ds)} Bỏ mục đích nếu nguồn chỉ nêu loại cổ phiếu mua lại."
    for ve in re.split(r",\s+|\b(?:còn|và|nhưng)\b", cau) if len(list(_giao_dich_da_noi(cau, events))) > 1 else [cau]:
        for da, target in _giao_dich_da_noi(ve, events):
            if CHUA_XAY_RA.search(ve[:da.start()]):
                continue
            refs = _su_kien_khop(ve, events, ngay)
            if not any(e.get("trang_thai") in {"kết quả", "hoàn tất"} for e in refs):
                fragment = da[0] + (target[0] if target else "")
                yield "trạng thái sự kiện", (f"Cụm “{fragment}” diễn đạt giao dịch đã xảy ra. {_trich_su_kien(refs)} "
                                             "Viết đúng trạng thái trong nguồn, hoặc bỏ khẳng định đã hoàn tất.")
    ngay_noi = _ngay_noi(cau, ngay[:4])
    if ngay_noi and ds:
        ve = re.split(r",\s+|\b(?:còn|và)\b", cau) if len(list(NGAY_CAU.finditer(cau))) > 1 else [cau]
        for doan in ve:
            days = _ngay_noi(doan, ngay[:4])
            if not days:
                continue
            if CONG_BO.search(doan):
                field = "ngay_dang_tin"
            elif NGHI_QUYET.search(doan):
                field = "ngay_nghi_quyet"
            elif re.search(r"\b(?:giao dịch|mua lại)\b", doan, re.I):
                field = "ngay_giao_dich"
            elif any(_giao_dich_da_noi(doan, events)):
                field = "ngay_hoan_tat"
            else:
                continue
            if not days.issubset({e[field] for e in ds}):
                fragment = next(m["ngay"] or m["ngay_ngan"] for m in NGAY_CAU.finditer(doan) if _ngay_noi(m[0], ngay[:4]))
                correct = ", ".join(sorted({e[field] for e in ds if e[field]}))
                fix = f"Sửa ngày thành {correct}." if correct else "Bỏ ngày nếu nguồn chưa ghi ngày của bước này."
                yield "ngày sự kiện", f"Cụm “{fragment}”. {_trich_su_kien(ds)} {fix}"
                break
    for a, b in _tach_nhan_qua(cau, truoc):
        if not _ky_nam(b) or not (ct := _chi_tieu(b)) or not su_kien.nhom_du_kien(a):
            continue
        # Chỉ xét câu quy đích danh tác động cho giao dịch. Số dự phóng theo dòng không chứng minh tác động của một giao dịch.
        if not re.search(r"\bvốn góp mới\b|\bcơ cấu (?:lại )?nợ\b|\bgóp vốn\b|\bchào bán riêng lẻ\b|\bphát hành trái phiếu\b", a, re.I):
            continue
        ky = _ky_nam(b)[-1]
        bang = (goc.get("du_phong") or {}).get(ky, {})
        lien_he = bang.get("lien_he_su_kien") or {}
        evs = _su_kien_khop(a, events, ngay)
        key = ct[0][0]
        if not _dong_khop([key], bang.get("dong") or {}) or not any(
                key in lien_he.get(ev["id"], ()) and not (key == "jv_income" and ev.get("doi_tuong") == "công ty con")
                for ev in evs):
            yield "tác động sự kiện", (f"Cụm “{cau.strip()}”. {_trich_su_kien(evs)} Dự phóng {ky} chưa tách tác động của giao dịch. "
                                       "Ghi riêng hai dữ kiện hoặc viết dưới dạng giả thiết.")


def _co_bang_chung_thi_truong(cau, truoc, facts, goc, loai):
    dinh_gia = goc.get("dinh_gia") or {}
    direct = _muc_khop(facts, cau)
    nums = _muc_khop(facts, cau + " " + truoc)
    ids = {f["id"] for _, _, f, _ in nums}
    if loai == "dinh_gia":
        # Cần nêu ngay trong câu phép đối chiếu giá với giá trị cơ bản của mô hình.
        gia_tri = [f["printed"]["value"] for _, _, f, _ in direct if re.search(r"(?:^|\.)fa3$|^dg\.gia_tri_co_ban$", f["id"])]
        gia = [f["printed"]["value"] for _, _, f, _ in direct if re.search(r"^(?:dg\.)?(?:close|price)$|^dg\..*gia_dong_cua$", f["id"])]
        if gia and gia_tri and re.search(r"giá trị cơ bản|giá trị hợp lý", cau, re.I):
            return max(gia_tri) > min(gia)
        return False
    if loai == "phan_anh":
        ham_y = dinh_gia.get("ham_y") or {}
        bien = ham_y.get("bien")
        phuong_phap = ham_y.get("phuong_phap")
        claim = _chi_tieu(re.split(r"\bphản ánh\b", cau, maxsplit=1, flags=re.I)[-1])
        return (bool(bien and phuong_phap and claim) and bien == claim[0][0]
                and phuong_phap in (cau + " " + truoc).upper()
                and f"bc.dinh_gia_ham_y.{bien}" in {f["id"] for _, _, f, _ in direct})
    phan_phu_thuoc = re.split(r"\bphụ thuộc (?:vào|việc)\b", cau, maxsplit=1, flags=re.I)[-1]
    variables = {k for k, _ in _chi_tieu(phan_phu_thuoc)}
    methods = set(dinh_gia.get("methods") or [])
    for k, ms in (("bvps", {"pb"}), ("eps", {"pe"}), ("roe", {"pb_roe", "residual_income"})):
        if k not in variables or not methods.intersection(ms):
            continue
        anchor = any(re.search(rf"\.method\.(?:{'|'.join(sorted(ms))})\.base$", id) for id in ids)
        if anchor and re.search(r"bội số|P/B|P/E", cau + " " + truoc, re.I):
            return True
    return False


def _so_sanh_sau_tieu_de(cau, sau):
    """Tiêu đề đúc kết có thể dùng các phép đối chiếu định giá ngay sau nó."""
    if not re.fullmatch(r"\s*(?:\d+\.\s*)?\*\*[^*]+\*\*\s*", cau):
        return False
    price = re.search(r"giá mục tiêu.{0,45}\d\s*đồng.{0,25}giá đóng cửa.{0,23}\d\s*đồng", sau, re.I)
    pb = re.search(r"\bP/B\b.{0,55}\bcao hơn\b.{0,30}\bngành\b", sau, re.I)
    roe = re.search(r"\bROE\b.{0,40}\bthấp hơn\b.{0,25}\bngành\b", sau, re.I)
    return bool(price and pb and roe)


def kiem_hop_dong(text, pack, fact_index=None):
    """Kiểm quan hệ giữa các dữ kiện ở mỗi câu trong ô hoặc mỗi ý của bản ghi."""
    if not text:
        return []
    goc = pack.get("goc_du_kien") or {}
    facts = chi_muc(pack.get("facts") or []) if fact_index is None else fact_index
    ngay = pack.get("data_as_of") or ""
    events = pack.get("su_kien_du_kien")
    out, truoc = [], ""
    # Đầu mục Markdown giữ nguyên để đối chiếu với phần giải thích ngay bên dưới.
    sentences = CAU.split(re.sub(r"(?m)^(\s*)\d+\.\s+(?=\*\*)", r"\1", text))
    for i, cau in enumerate(sentences):
        if not cau.strip():
            continue
        errors = list(_kiem_do_dai(cau, facts, goc.get("luy_ke"), sentences[i + 1] if i + 1 < len(sentences) else "", truoc))
        errors.extend(_kiem_bu_tru(cau, goc))
        errors.extend(_kiem_nhan_qua(cau, truoc, goc))
        if ((pack.get("ty_so") or {}).get("du_kien") or {}).get("nim_quy"):
            errors.extend(_kiem_roe_nganh(cau, facts))
        if events is not None:
            errors.extend(_kiem_su_kien(cau, truoc, goc, events, ngay))
        for loai, mau in tu_dien()["suy_luan_thi_truong"].items():
            for m in re.finditer(mau, cau, re.I):
                if GIA_THIET.search(cau):
                    continue
                if loai == "phu_thuoc" and re.match(r"dư địa\b", m[0], re.I):
                    context = cau[:m.start()] + m[0]
                    if _chi_tieu(context) and not re.search(r"\b(?:giá cổ phiếu|thị giá|định giá|tăng giá|giảm giá|P/[BE])\b", context, re.I):
                        continue
                if _co_bang_chung_thi_truong(cau, truoc, facts, goc, loai):
                    continue
                if loai == "phan_anh" and _so_sanh_sau_tieu_de(cau, " ".join(sentences[i + 1:i + 3])):
                    continue
                errors.append(("suy luận thị trường", f"Cụm “{m[0]}”. Cần dữ kiện chứng minh mối liên hệ với định giá. "
                                                        "Có thể chỉ nêu diễn biến quan sát được."))
        out.extend(_kem_cum(cau, errors))
        truoc = cau
    return list(dict.fromkeys(out))


def kiem_ban_ghi(record, pack):
    from lib.lap_luan import _khoa, _khoa_phan

    def chu(muc):
        return str(muc.get("chu") or "") if isinstance(muc, dict) else ""

    def kiem_nghia(muc):
        if not isinstance(muc, dict):
            return []
        khoa = _khoa_phan(muc) if isinstance(muc.get("so"), list) else set(_khoa(muc.get("dan_chung")))
        facts = [f for f in pack.get("facts") or [] if f["id"] in khoa]
        return [(luat, cau) for luat, cau in kiem_cau(chu(muc), facts, da_chon_nguon=True)
                if luat in {"gốc so sánh", "đơn vị", "chiều", "giới hạn", "cơ sở NIM"}
                or luat == "kỳ" and any(f.get("ky_ty_so") for f in facts)]

    quan_sat = chu(record.get("y1_quan_sat"))
    ly_do = record.get("y2_nguyen_nhan") or {}
    out = kiem_hop_dong(quan_sat, pack) + kiem_nghia(record.get("y1_quan_sat"))
    if isinstance(ly_do, dict):
        for muc in ly_do.values():
            text = chu(muc)
            if text:
                out.extend(kiem_hop_dong(text, pack))
                out.extend(kiem_nghia(muc))
                if (len({k for k, _ in _chi_tieu(quan_sat)}) == 1 and not VE_RIENG.search(quan_sat)
                        and not (GIA_THIET.search(text) or NGUYEN_NHAN.search(text) or KET_QUA.search(text))):
                    out.extend(kiem_hop_dong(f"{quan_sat.rstrip('.!?')} vì {text}", pack))
    for key in ("y3_ben_vung", "y4_thi_truong_phan_anh", "y5_khac_biet", "y7_nguong_sai"):
        out.extend(kiem_hop_dong(chu(record.get(key)), pack))
        out.extend(kiem_nghia(record.get(key)))
    out.extend(_kiem_ky_ty_so(quan_sat, chi_muc(pack.get("facts") or [])))
    return list(dict.fromkeys(out))


def chi_muc(facts):
    out = {}
    for f in facts:
        p = f.get("printed") or {}
        v, le = p.get("value"), p.get("decimals")
        if isinstance(v, (int, float)) and isinstance(le, int):
            muc = f.get("nghia") or thuoc_tinh(f)
            if muc:
                out.setdefault((round(abs(v), 9), le), []).append(dict(f, nghia=muc))
    return out


def la_do_thay_doi(fact):
    """Phân biệt số mức với chênh lệch, kể cả bảng đóng góp có cả hai cột."""
    ident = fact["id"]
    if ident.endswith(".muc_quy"):
        return False
    nghia = fact.get("nghia") or {}
    return bool(DELTA.search(ident) or nghia.get("goc_so_sanh") in {"cung_ky", "quy_truoc", "dau_nam", "nam_truoc"}
                or re.search(r"^(?:tăng trưởng|thay đổi|chênh lệch|đóng góp)\b", nghia.get("ten") or "", re.I))


_MUC_CHUYEN_DONG = re.compile(
    MAU_CHI_TIEU_SO.pattern + r"|(?P<ton_kho>\b(?:hàng )?tồn kho\b)"
    r"|(?P<phai_thu>\b(?:các khoản )?phải thu\b)|(?P<xdcb>\bxây dựng cơ bản dở dang\b)"
    r"|(?P<cfo>\b(?:dòng tiền kinh doanh|tiền từ hoạt động kinh doanh)\b)", re.I)


def chi_tieu_chuyen_dong(text):
    return list(_MUC_CHUYEN_DONG.finditer(text))


def _ten_chuyen_dong(fact):
    names = {m.lastgroup for m in chi_tieu_chuyen_dong(fact["nghia"]["ten"])}
    if fact["nghia"].get("tang") == "lnst_cong_ty_me":
        names.discard("npat")
        names.add("tong")
    return names


def muc_chuyen_dong(cau, start, index):
    """Các dữ kiện cùng trị in, chỉ tiêu, đơn vị, kỳ và dấu nguồn của một con số."""
    nums = _cac_so(cau)
    for i, (tok, a, b, value, decimals) in enumerate(nums):
        if a != start:
            continue
        unit = _don_vi_cau(cau, b, tok)
        if not unit:
            return []
        left = MARKER.sub(" ", cau[:a])
        nearest = re.split(r":\s+|,\s+(?=còn\b)|\s+(?=(?:nhưng|nên|và|trong khi)\b)", left, flags=re.I)[-1]
        metrics = chi_tieu_chuyen_dong(nearest)
        if not metrics:
            return []
        kind = metrics[-1].lastgroup
        around = nearest[metrics[-1].start():]
        end = nums[i + 1][1] if i + 1 < len(nums) else len(cau)
        marker = MARKER.search(cau, b, end)
        sources = set(re.findall(r"S\d+", marker[0])) if marker else set()
        period = next((_quy_chu(m) for m in re.finditer(QUY, around, re.I)), None)
        if period:
            q, year = period.split("/")
            period = year + q
        candidates = index.get((round(abs(value), 9), decimals), [])
        candidates = [f for f in candidates if _nhom_don_vi(f["nghia"]) == unit
                      and (not sources or f.get("source") in sources)
                      and (not period or str(f.get("period") or "").startswith(period))
                      and (f["printed"]["value"] == value or tok[0] not in "−-+" and la_do_thay_doi(f))]
        exact = [f for f in candidates if kind in _ten_chuyen_dong(f)]
        if exact or kind != "npat":
            return exact
        # Có bài dùng LNST viết tắt cho LNST công ty mẹ hoặc số đóng góp. Chỉ đọc cách dùng đó khi nguồn ghi rõ.
        return [f for f in candidates if sources and ("tong" in _ten_chuyen_dong(f)
                or f["id"].startswith(("bc.dong_gop.", "kq.bridge.")))]
    return []


def chieu_cung_ky(muc, facts):
    """Chiều chỉ có nghĩa khi các chênh lệch cùng kỳ khớp chỉ tiêu, phạm vi và độ dài kỳ."""
    signs = set()
    for level in muc:
        orig = level["nghia"]
        ten = _ten_chuyen_dong(level)
        ky = level.get("period") or orig.get("nhan_ky")
        if not ky:
            continue
        for f in facts:
            dk = f.get("nghia") or thuoc_tinh(f)
            goc = {"cung_ky", "nam_truoc"} if orig.get("ky") == "nam_du_phong" else {"cung_ky"}
            if not dk or not (dk.get("goc_so_sanh") in goc or orig.get("ky") == "nam_du_phong"
                              and re.search(r"\.(?:npat_parent_growth|revenue_growth)\.", f["id"])):
                continue
            if not la_do_thay_doi(dict(f, nghia=dk)):
                continue
            value = (f.get("printed") or {}).get("value")
            if (isinstance(value, (int, float)) and str(f.get("period") or dk.get("nhan_ky")).startswith(ky)
                    and all(dk.get(k) == orig.get(k) for k in ("pham_vi", "ky", "tang"))
                    and ten & _ten_chuyen_dong(dict(f, nghia=dk))):
                signs.add((value > 0) - (value < 0))
    return next(iter(signs)) if len(signs) == 1 and 0 not in signs else None


def kiem_o(pack, answers):
    facts = chi_muc(pack.get("facts") or [])
    def kiem(slot, text):
        out = kiem_cau(text, facts) + kiem_hop_dong(text, pack, facts)
        if slot.get("kind") == "judgment":
            out += _nim_luan_diem(re.split(r"↳\s*Phản chứng", text, maxsplit=1, flags=re.I)[0], pack)
            if ((pack.get("ty_so") or {}).get("du_kien") or {}).get("coverage", {}).get("trang_thai") == "chua_kiem":
                if m := next((m for m in TY_SO.finditer(text) if m.lastgroup == "coverage"), None):
                    out.append(("tỷ số chưa kiểm", f"Cụm “{m[0]}”. Tỷ lệ bao phủ chưa được đối chiếu giữa FIIN và dashboard. "
                                                  "Bỏ tỷ lệ này khỏi luận điểm."))
        return list(dict.fromkeys(out))

    return {slot["id"]: errors for slot in pack.get("slots") or []
            if isinstance(text := answers.get(slot["id"]), str)
            and (errors := kiem(slot, text))}
