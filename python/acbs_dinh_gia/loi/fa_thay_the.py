"""FA thay thế khi không dùng được dự phóng L1: bội số P/E hoặc P/B nhân EPS hoặc BVPS hiện có.

Nhận thư mục dữ liệu của mã (`market_snapshot.json`, `fa_cong_bo.json`, lịch sử bội số, `peers.csv`), mã và ngày.
Trả FA, đồng/cổ phiếu, hoặc None. Bội số lấy trung vị lịch sử của mã, thiếu thì lấy trung vị các mã cùng nhóm.
Số bước (`step`) theo quy trình định giá: 1 = phương pháp ưu tiên, 4 = chuyển sang P/B, 5 = P/B có kẹp phân vị.
"""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import math
from statistics import median
from ..cau_hinh import P, CFG, KHOANG
from .so_lieu import num, read_json, rows, tang_truong
from .so_sach import cua_so, pctile

RULE = CFG["fa_du_phong"]
FILE = "fa_cong_bo.json"
NGANH_UU_TIEN_PB = ("bank", "metals", "rubber", "securities", "insurance", "realestate")


def nhom(ma):
    return next((lst for lst in RULE["nhom"].values() if ma in lst), [ma])


def lay(query, ma, day):
    """Chỉ dùng FIIN. Không dùng bản đã sửa sau ngày chốt để lấp kỳ còn thiếu."""
    start = cua_so(day, P["nam"] + 2)
    stocks = nhom(ma)
    if not all(re.fullmatch("[A-Z0-9]{3,5}", t) for t in stocks):
        raise ValueError("Mã trong nhóm định giá không hợp lệ")
    statements = []
    for table, column, key in (("INCOME_STATEMENT", "ISA22", "np"),
                               ("BALANCE_SHEET", "BSA78-IFNULL(BSA210,0)", "eq")):
        statements += query(f"""SELECT TICKER ma, YEAR_REPORT y, LENGTH_REPORT q, DATE(END_DATE) ky,
 DATE(PUBLIC_DATE) pub, DATE(COALESCE(UPDATE_DATE, CREATE_DATE)) upd, CAST({column} AS FLOAT64) {key}
 FROM `data-prod-cura.FIIN.{table}`
 WHERE TICKER='{ma}' AND STATUS=1 AND LENGTH_REPORT BETWEEN 1 AND 5
 AND DATE(PUBLIC_DATE) BETWEEN '{start}' AND '{day}' AND DATE(COALESCE(UPDATE_DATE,CREATE_DATE)) <= '{day}'""")
    ratios = query(f"""SELECT TICKER ma, DATE(TRADING_DATE) d, CAST(RTD3 AS FLOAT64) n, CAST(RTD7 AS FLOAT64) bv,
 CAST(RTD14 AS FLOAT64) eps, CAST(RTD21 AS FLOAT64) pe, CAST(RTD25 AS FLOAT64) pb, YEAR_REPORT y, LENGTH_REPORT q
 FROM `data-prod-cura.FIIN.RATIO_TTM_DAILY`
 WHERE TICKER IN ({','.join(map(repr, stocks))}) AND DATE(TRADING_DATE) BETWEEN
 DATE_SUB(DATE '{day}', INTERVAL {RULE["han_ty_so"]} DAY) AND '{day}'
 AND DATE(COALESCE(UPDATE_DATE,CREATE_DATE)) <= '{day}'
 QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY TRADING_DATE DESC, UPDATE_DATE DESC)=1""")
    return dict(ma=ma, day=day, statements=statements, ratios=ratios)


def da_biet(records, ma, day):
    """Lợi nhuận ("np") và vốn chủ ("eq") đã biết tại ngày `day`. Trả {(loại, năm, quý): (kỳ, cập nhật, ngày dùng, số)}."""
    out = {}
    for r in records:
        if r.get("ma") != ma or not all(r.get(k) for k in ("ky", "pub", "upd", "q", "y")):
            continue
        q = int(r["q"])
        if q not in range(1, 6) or not r["ky"] <= r["pub"] <= day or r["upd"] > day or q == 5 and r["pub"] == day:
            continue
        # Chỉ coi là đã biết sau thời hạn công bố tính từ cuối kỳ.
        delay = RULE["tre_nam" if q == 5 else "tre_quy"]
        usable = max((date.fromisoformat(r["ky"]) + timedelta(days=delay)).isoformat(), r["upd"], r["pub"])
        if usable > day:
            continue
        for k in ("np", "eq"):
            if (value := num(r.get(k))) is not None:
                key = k, int(r["y"]), q
                out[key] = max(out.get(key, ()), (r["ky"], r["upd"], usable, value))
    return out


def lich_su(root, day, method):
    """Bội số `method` theo ngày trong cửa sổ P["nam"] năm trước `day`."""
    start = cua_so(day, P["nam"])
    daily = {}
    other = "ty_so_bo_sung" if (root / "ty_so_bo_sung.csv").exists() else "valuation_daily"
    for name in (other, "valuation_history"):
        for r in rows(root / (name + ".csv")):
            if start <= r["date"] < day and (v := num(r.get(method))) and v > 0:
                daily[r["date"]] = v
    return daily


def kep(x, sample):
    values = [Decimal(str(v)) for v in sample]
    lo, hi = [round(float(pctile(values, str(q))), 4) for q in RULE["phan_vi"]]
    return min(hi, max(lo, x))


def khoang_cach(value, price):
    ratio = round(float(value) / price, 3)
    return abs(math.log(ratio)) if ratio > 0 else math.inf


def tinh(root, ma, day, preferred, step=1):
    """Thử phương pháp còn lại, rồi P/B có giới hạn. Cả bước cuối vẫn phải kiểm."""
    price = num(read_json(Path(root) / "market_snapshot.json").get("price"))
    if not price or price <= 0:
        return None
    tried = []
    for method, n in dict.fromkeys([(preferred, step), ("pb" if preferred == "pe" else "pe", 1), ("pb", 5)]):
        a = _tinh(root, ma, day, method, n)
        if not a:
            continue
        if KHOANG[0] <= a / price <= KHOANG[1]:
            return a
        tried.append(a)
    # Không cách nào nằm trong khoảng giá hợp lệ thì lấy cách gần thị giá nhất.
    return min(tried, key=lambda x: khoang_cach(x, price), default=None)


def _ty_so_moi_nhat(data, day):
    """Dòng tỷ số mới nhất của từng mã trong `han_ty_so` ngày trước `day`. Trả (ngày bắt đầu cửa sổ, {mã: dòng})."""
    tu_ngay = (date.fromisoformat(day) - timedelta(days=RULE["han_ty_so"])).isoformat()
    moi_nhat = {}
    for r in sorted(data.get("ratios", []), key=lambda r: r["d"]):
        if tu_ngay <= r["d"] <= day:
            moi_nhat[r["ma"]] = r
    return tu_ngay, moi_nhat


def _eps_bon_quy(da_biet_, so_cp, eps, quy_ty_so):
    # Đủ bốn quý liên tiếp đã biết và mới hơn quý FIIN dùng thì tự tính EPS bốn quý.
    bon_quy = sorted((4 * y + q, v) for (k, y, q), v in da_biet_.items() if k == "np" and q <= 4)[-4:]
    if (len(bon_quy) == 4 and bon_quy[-1][0] - bon_quy[0][0] == 3 and so_cp and so_cp > 0
            and (eps is None or quy_ty_so and quy_ty_so <= bon_quy[-1][0])):
        return sum(v[-1] for _, v in bon_quy) / so_cp
    return eps


def _moc_boi_so(root, ma, day, k, moi_nhat):
    """Trung vị bội số `k` của chính mã nếu đủ lịch sử, không thì của các mã cùng nhóm. Trả (mốc, lịch sử)."""
    hist = lich_su(root, day, k)
    if hist and min(hist) <= cua_so(day, RULE["nam_toi_thieu"]):
        return round(median(hist.values()), 4), hist
    peers = {t: num(r.get(k)) for t, r in moi_nhat.items() if t != ma and t in nhom(ma) and r["d"] == day}
    if not peers and not moi_nhat:
        peers = {r["ticker"]: num(r.get(k)) for r in rows(root / "peers.csv")
                 if r.get("ratio_date") == day and r.get("as_of") == day and r["ticker"] != ma
                 and (len(nhom(ma)) == 1 or r["ticker"] in nhom(ma))}
    sample = [v for v in peers.values() if v and v > 0]
    return round(median(sample), 4) if sample else None, hist


def _chon_cach(root, ma, day, preferred, step, eps, moi_nhat):
    """Trả (phương pháp, bước, mốc bội số, lịch sử bội số). Chuyển sang P/B khi EPS không dương hoặc thiếu mốc P/E."""
    method = preferred
    if step != 5 and preferred == "pe" and (eps is None or eps <= 0):
        method, step = "pb", 4
    if step in (4, 5):
        method = "pb"
    ref, hist = _moc_boi_so(root, ma, day, method, moi_nhat)
    if not ref and method == "pe":
        method, step = "pb", 4
        ref, hist = _moc_boi_so(root, ma, day, method, moi_nhat)
    return method, step, ref, hist


def _bvps(da_biet_, ty_so, market, price, stamp, day, so_cp, quy_ty_so, step):
    """Chọn BVPS theo thứ tự tin cậy. Ưu tiên số FIIN khi FIIN đã dùng báo cáo mới hơn báo cáo đã biết."""
    book = max((v for (k, _, _), v in da_biet_.items() if k == "eq"), default=None)
    quy_bao_cao = int(book[0][:4]) * 4 + (int(book[0][5:7]) + 2) // 3 if book else 0
    fiin_moi_hon = not book or not quy_ty_so or quy_ty_so > quy_bao_cao
    pb, bv = num(ty_so.get("pb") if ty_so else market.get("pb")), num(ty_so.get("bv"))
    if pb and pb > 0 and price and stamp == day and (step == 5 or fiin_moi_hon):
        base = price / pb
    elif bv and bv > 0 and fiin_moi_hon:
        base = bv
    elif book and book[-1] > 0 and so_cp and so_cp > 0:
        base = book[-1] / so_cp
    elif bv and bv > 0:
        base = bv
    elif pb and pb > 0 and price and stamp == day:
        base = price / pb
    else:
        return None
    return float(Decimal(str(base)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def _tinh(root, ma, day, preferred, step=1):
    root = Path(root)
    market = read_json(root / "market_snapshot.json")
    if market.get("ticker", ma) != ma or market.get("price_date", day) != day:
        return None
    data = read_json(root / FILE)
    if data and (data["ma"], data["day"]) != (ma, day):
        raise ValueError("Sai mã hoặc ngày của nguồn dự phòng")
    da_biet_ = da_biet(data.get("statements", []), ma, day)
    tu_ngay, moi_nhat = _ty_so_moi_nhat(data, day)
    ty_so = moi_nhat.get(ma, {})
    so_cp = num(ty_so.get("n")) or num(market.get("shares_outstanding"))
    eps = num(ty_so.get("eps")) if ty_so else num(market.get("eps_ttm"))
    price = num(market.get("price"))
    stamp = ty_so.get("d", market.get("ratio_date", day))
    if not price or price <= 0 or not stamp or not tu_ngay <= stamp <= day:
        return None
    # Quý báo cáo FIIN đã dùng cho tỷ số, đánh số năm × 4 + quý để so sánh.
    quy_ty_so = int(ty_so.get("y") or 0) * 4 + min(int(ty_so.get("q") or 0), 4)
    eps = _eps_bon_quy(da_biet_, so_cp, eps, quy_ty_so)
    method, step, ref, hist = _chon_cach(root, ma, day, preferred, step, eps, moi_nhat)
    if not ref:
        return None
    multiple = ref
    if method == "pe":
        # P/E mục tiêu chia cho (1 + tăng trưởng), EPS nhân (1 + tăng trưởng): định giá trên EPS năm tới.
        growth = tang_truong({str(y): v[-1] for (k, y, q), v in da_biet_.items() if k == "np" and q == 5})
        multiple, base = round(ref / (1 + growth), 4), eps * (1 + growth)
    else:
        base = _bvps(da_biet_, ty_so, market, price, stamp, day, so_cp, quy_ty_so, step)
        if base is None:
            return None
    if step == 5:
        if not hist:
            return None
        multiple = kep(multiple, hist.values())
    if base <= 0 or multiple <= 0:
        return None
    return multiple * base


def thay_the(snap, step=1, preferred=None):
    if not preferred:
        preferred = "pb" if snap.get("sector_key") in NGANH_UU_TIEN_PB else "pe"
    return tinh(snap["bundle_dir"], snap["ticker"], snap["data_as_of"], preferred, step)
