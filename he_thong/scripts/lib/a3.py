"""A3 · Dò khoản thu một lần trong bảng thực hiện và dự phóng của chính lượt L1."""
import csv
import json
import math
import os
from functools import cache
from statistics import median

from lib import bundle, config, qm, su_kien

with open(os.path.join(config.REFERENCES, "a3.json"), encoding="utf-8") as f:
    CFG = json.load(f)

CAU = "Dự phóng có thể lặp lại khoản thu một lần. Cần chuyên viên xem trước khi phát hành."
# Dòng chi tiết lấy nguyên số dương. Dòng hỗn hợp chỉ xét phần vượt mức thường lệ.
CHI_TIET = {
    "gain_on_disposal": "Lãi thanh lý hoặc thoái vốn",
    "gain_on_divestment": "Lãi thoái vốn",
    "bargain_purchase_gain": "Lãi mua rẻ",
    "provision_reversal": "Hoàn nhập dự phòng",
    "provision_expense": "Hoàn nhập dự phòng ròng",
}
HON_HOP = {
    "financial_income": ("Doanh thu tài chính đột biến", "fin_income"),
    "other_profit": ("Thu nhập khác ròng đột biến", "other_net"),
    "other_non_interest_income": ("Thu nhập ngoài lãi khác đột biến", "other_non_interest_income"),
}
BANK_OTHER = ("bank.fx_gold", "bank.trading_sec", "bank.invest_sec", "bank.other_net", "bank.dividend_income")
TEP_XAC_MINH = "khoan-bat-thuong-xac-minh.csv"
# PROVISIONAL: suất thu 3/4 kỳ trước và kỳ xét nằm trong ±25% quanh trung vị.
SO_QUY_SUAT_THU = 4
SAI_LECH_SUAT_THU = 0.25
CHO_VAY = ("accounts_receivable.short_term_lending", "long_term_receivables.long_term_lending")


def phat_hanh_kem_ra_soat():
    """Tắt G26 để dùng lại các cổng phát hành của G21."""
    return os.environ.get("RT_G26", "1") != "0" and CFG["phat_hanh_kem_ra_soat"]


def _so(value):
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


@cache
def _bang_xac_minh():
    with open(os.path.join(config.REFERENCES, TEP_XAC_MINH), newline="", encoding="utf-8") as f:
        return tuple(r for r in csv.DictReader(f) if r["dong"])


def da_xac_minh(snap, loai):
    """Kết luận hai bên thống nhất, số chốt do điều phối đối chiếu."""
    return [r for r in _bang_xac_minh() if r["ma"] == snap.get("ticker")
            and r["phan_loai_gpt"] == r["phan_loai_gemini"] == loai
            and r["dong_y"] in ("2/2", "2/2_phan_loai")]


def _quyet_dinh_xac_minh(snap, doc):
    actual = {kind: qm.tools()["forecast"].Grid(doc, kind).actual()
              for kind in ("year", "quarter") if doc.get("annual" if kind == "year" else "quarterly")}
    return [{"line": r["dong"], "quarter": r["ky"], "amount": float(r["so_tien_chot"]) * 1e9,
             "reason": r["ban_chat_rut_gon"]}
            for r in da_xac_minh(snap, "mot_lan")
            if r["ky"] + " A" in actual.get("quarter" if "Q" in r["ky"] else "year", ())]


def one_offs_xac_minh(snap, run_id):
    if not (run_id or "").startswith("qmt:") or not da_xac_minh(snap, "mot_lan"):
        return []
    return _quyet_dinh_xac_minh(snap, qm.model_doc(snap, run_id))


def _thuong_xuyen(history, khoan_cho_vay, so_ky):
    """Kỳ có doanh thu tài chính phù hợp với số dư sinh lãi đầu và cuối kỳ."""
    rows = sorted(history, key=lambda r: r["period"])
    if len(rows) <= so_ky + 1:
        return set()
    columns = [{"cash": r.get("cash"), "st_investments": r.get("st_investments"),
                **{k: khoan_cho_vay[k].get(r["period"]) for k in khoan_cho_vay}} for r in rows]
    rates = []
    for i, (prev, cur) in enumerate(zip(columns, columns[1:]), 1):
        p0, p1 = (rows[j]["period"] for j in (i - 1, i))
        pos = lambda p: int(p[:4]) * 4 + (int(p[-1]) if "Q" in p else 0)
        balances = [(_so(prev[k]), _so(cur[k])) for k in cur]
        # Hai số dư chính phải có. Một dòng cho vay trống cả hai kỳ không tham gia phép so.
        usable = all(None not in pair for pair in balances[:2]) and all(
            (a is None) == (b is None) for a, b in balances[2:])
        basis = sum(a + b for a, b in balances if a is not None and b is not None) / 2
        income = _so(rows[i].get("fin_income"))
        rate = income / basis if usable and basis > 0 and income and income > 0 and (
            pos(p1) - pos(p0) == (1 if "Q" in p1 else 4)) else None
        rates.append(rate)
    regular = set()
    for i, rate in enumerate(rates[so_ky:], so_ky):
        earlier = rates[i - so_ky:i]
        if rate is None or None in earlier:
            continue
        center = median(earlier)
        lo, hi = center * (1 - SAI_LECH_SUAT_THU), center * (1 + SAI_LECH_SUAT_THU)
        if lo <= rate <= hi and sum(lo <= v <= hi for v in earlier) >= so_ky - 1:
            regular.add(rows[i + 1]["period"])
    return regular


def _moc(grid, periods, line, lich_su, so_ky):
    if lich_su:
        periods = sorted(lich_su)
        series = [_so(lich_su[p]) for p in periods[-so_ky:]]
    else:
        series = [_so(grid.v(line, p)) for p in periods[-so_ky:]]
    if len(series) == so_ky and None not in series:
        return max(0.0, median(series)), median(map(abs, series))
    return None


def _vuot_nen(value, moc):
    if moc is None:
        return None
    baseline, magnitude = moc
    if value >= CFG["boi_so_dot_bien"] * (baseline or magnitude):
        return value - baseline
    return None


def nen_cung_ky(rows, bang):
    """Dùng phép dò A3 trên BCTC cùng kỳ cho khoản bất thường chi phối biến động."""
    if not bang:
        return []
    by_period = {r["period"]: r for r in rows}
    by_line = {r["id"]: r for r in bang}
    tong = by_line["tong"]
    if not tong["dong_gop"]:
        return []
    sign = 1 if tong["dong_gop"] < 0 else -1
    ky, cu = tong["quy"], tong["cung_ky"]
    pbt = _so(by_period.get(cu, {}).get("pbt"))
    if not pbt:
        return []
    prior = _so(by_period[cu].get("npat_parent"))
    result = []
    for _, (ten, field) in HON_HOP.items():
        line = by_line.get(field)
        value = _so(by_period[cu].get(field))
        if not line or value is None or sign * value <= 0 or sign * line["dong_gop"] >= 0:
            continue
        earlier = {q: sign * v if (v := _so(row.get(field))) is not None else None
                   for q, row in by_period.items() if q < cu and "Q" in q}
        if len(earlier) < CFG["so_quy_lam_moc"]:
            continue
        amount = _vuot_nen(sign * value, _moc(None, (), field, earlier, CFG["so_quy_lam_moc"]))
        if (amount and amount >= CFG["ty_le_lntt"] * abs(pbt)
                and min(amount, abs(line["dong_gop"])) >= CFG["ty_le_lap"] * abs(tong["dong_gop"])):
            result.append({"chi_tieu": field, "ten": ten, "ky": ky, "ky_goc": cu, "so_ty_dong": sign * amount,
                           "thay_doi_pct": round(line["dong_gop"] / abs(value) * 100, 1) if value > 0 else None,
                           "lnst_thay_doi_pct": round(tong["dong_gop"] / prior * 100, 1) if prior and prior > 0 else None})
    return result


def _phan_du_phong(annual, quarters, line, col):
    """Tách các quý đã thực hiện ra khỏi năm hỗn hợp, giữ số và độ dài của kỳ dự phóng thực sự."""
    year = col[:4]
    actual = [p for p in quarters.actual() if p.startswith(year + "Q")] if quarters else []
    partial = next((p for p in (f"{m}T{year} A" for m in (9, 6, 3)) if p in annual.cols), None)
    n_actual = int(partial[0]) // 3 if partial else len(actual)
    full = _so(annual.v(line, col))
    if not n_actual:
        return full, 4
    if quarters:
        future = [p for p in quarters.forecast() if p.startswith(year + "Q")]
        values = [_so(quarters.v(line, p)) for p in future]
        if n_actual + len(future) == 4 and None not in values:
            return sum(values), len(future)
    if partial and None not in (full, known := _so(annual.v(line, partial))):
        return full - known, 4 - n_actual
    return None, 0


def _do(grid, annual, cols, history, is_quarter, quarters=None, *, da_giai_thich=()):
    out = []
    for col in cols:
        period = col.split()[0]
        year = int(period[:4])
        du_bao = f"{year + 1} F"
        pbt = _so(grid.v("pbt", col))
        if not pbt or du_bao not in annual.forecast():
            continue
        for line in sorted(grid.rows.keys() & annual.rows.keys() & (CHI_TIET.keys() | HON_HOP.keys())):
            if (line, period) in da_giai_thich:
                continue
            a = _so(grid.v(line, col))
            f, n_quy = _phan_du_phong(annual, quarters, line, du_bao)
            if a is None or f is None or a <= 0 or f < 0 or not n_quy:
                continue
            if line in HON_HOP:
                ten, field = HON_HOP[line]
                earlier = {r["period"]: r.get(field) for r in history if r["period"] < period
                           and ("Q" in r["period"]) == is_quarter and field in r}
                moc = _moc(grid, [p for p in grid.actual() if p < col], line, earlier,
                           CFG["so_quy_lam_moc"] if is_quarter else CFG["so_nam_lam_moc"])
                amount = _vuot_nen(a, moc)
                if amount is None:
                    continue
                baseline, _ = moc
                projected = f - baseline * (n_quy if is_quarter else n_quy / 4)
                year_pbt = _so(annual.v("pbt", du_bao))
                if is_quarter and not baseline and year_pbt and projected < CFG["ty_le_lntt"] * abs(year_pbt):
                    continue
            else:
                ten, amount, projected = CHI_TIET[line], a, f
            lap = projected >= CFG["ty_le_lap"] * amount
            # Giữ khoản ngoài lãi trọng yếu cho chuyên viên kiểm tra khi năm đang dự phóng dở.
            can_doi_chieu = line == "other_non_interest_income" and n_quy < 4 and f > 0
            if amount >= CFG["ty_le_lntt"] * abs(pbt) and (lap or can_doi_chieu):
                out.append({"dong": line, "ten": ten, "ky": period, "nam_du_phong": du_bao.replace(" ", ""),
                            "thuc_te": amount, "du_phong": max(0, projected), "dong_du_phong": f, "lntt": pbt,
                            "lap_lai": lap, "so_quy_du_phong": n_quy})
    return out


@cache
def _doc_l1(store, run_id):
    # Mỗi run_id xác định một bản dự phóng bất biến trong store. Các vai dùng chung kết quả đọc trong tiến trình.
    return qm.tools()["forecast"].read(store, run_id)


def do(snap, run_id):
    """Trả các khoản theo tỷ đồng, hoặc None khi chưa có bảng dự phóng để kiểm."""
    if not CFG["bat"]:
        return []
    if not (run_id or "").startswith("qmt:") or not snap.get("snapshot_id"):
        return None
    tools = qm.tools()
    sid = snap["snapshot_id"]
    store = os.path.join(config.ROOT, "runs", sid, "z2", "qm", "store")
    try:
        doc = _doc_l1(store, run_id)
        if not doc.get("annual"):
            return None
        annual = tools["forecast"].Grid(doc, "year")
        quarters = tools["forecast"].Grid(doc, "quarter") if doc.get("quarterly") else None
    except (OSError, ValueError, KeyError, tools["common"].Refuse):
        return None

    folder = snap.get("bundle_dir")
    bank_rows = {r["path"]: r for r in su_kien.read(folder, "statements/is_bank.csv") or []}
    loans = {r["path"]: r for r in su_kien.read(folder, "statements/bs.csv") or [] if r["path"] in CHO_VAY}
    giai_thich = set()
    if phat_hanh_kem_ra_soat():
        giai_thich.update((r["dong"], r["ky"]) for r in da_xac_minh(snap, "thuong_xuyen"))
        confirmed = {(e["line"], e["quarter"]) for e in doc.get("one_offs") or []
                     if e["rule"] == "manual" and _so(e["amount"])}
        for r in da_xac_minh(snap, "mot_lan"):
            if (r["dong"], r["ky"]) in confirmed:
                line = "other_non_interest_income" if r["dong"] == "other_income_net" else r["dong"]
                giai_thich.add((line, r["ky"]))

    def history(name):
        rows = su_kien.read(folder, name) or []
        if not bank_rows or "other_non_interest_income" not in annual.rows:
            return rows
        return [{**r, "other_non_interest_income": bundle._sum_known(
            _so(bank_rows.get(k, {}).get(r["period"])) for k in BANK_OTHER)} for r in rows]

    def do_grid(grid, rows, is_quarter, n):
        regular = set()
        if phat_hanh_kem_ra_soat():
            regular = {("financial_income", p) for p in _thuong_xuyen(rows, loans, SO_QUY_SUAT_THU)}
        return _do(grid, annual, sorted(grid.actual())[-n:], rows, is_quarter, quarters,
                   da_giai_thich=giai_thich | regular)

    results = do_grid(annual, history("fundamentals_annual.csv"), False, 1)
    if quarters:
        results += do_grid(quarters, history("fundamentals_quarterly.csv"), True, CFG["so_quy_kiem"])
    return results


def cac_cau_khoan(row, marker=""):
    """Các câu in kèm phần vượt nền trong BCTC và trong các quý còn phải dự phóng."""
    vi = qm.tools()["common"].vi
    ky = row["ky"]
    ky = f"Q{ky[-1]}/{ky[:4]}" if "Q" in ky else f"năm {ky}"
    yield f"{row['ten']} {ky} vượt nền {vi(row['thuc_te'], 2)} tỷ đồng{marker}."
    n_quy = row.get("so_quy_du_phong", 4)
    nam = row["nam_du_phong"][:4]
    ky_du_phong = {1: f"Q4/{nam}", 2: f"nửa cuối {nam}", 3: f"ba quý cuối {nam}"}.get(n_quy, f"năm {nam}")
    yield f"Dự phóng {ky_du_phong} vượt nền {vi(row['du_phong'], 2)} tỷ đồng{marker}."
    if not row.get("lap_lai", True):
        yield "Mức này dưới ngưỡng lặp lại."


def cau_khoan(row, marker=""):
    return " ".join(cac_cau_khoan(row, marker))


def du_phong_lai(snap, run_id, one_offs):
    """Tính lại khoản một lần qua bản vá 04, giữ các công tắc và giả định của lượt."""
    forecast = qm.tools()["forecast"]
    store = qm.folder(snap["snapshot_id"], "store")
    original = forecast.read(store, run_id)
    l1 = forecast.l1_overlay.recorded(original["key"])
    options = {**l1, "switches": {**l1["switches"], "04": True},
               "one_offs": [*(l1.get("one_offs") or []), *one_offs]}
    return forecast.rerun_l1(store, original, options)
