"""Tính FA dự phòng từ số công bố, lịch sử của mã và các mã cùng nhóm."""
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
    out = {}
    for r in records:
        if r.get("ma") != ma or not all(r.get(k) for k in ("ky", "pub", "upd", "q", "y")):
            continue
        q = int(r["q"])
        if q not in range(1, 6) or not r["ky"] <= r["pub"] <= day or r["upd"] > day or q == 5 and r["pub"] == day:
            continue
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
    return min(tried, key=lambda x: khoang_cach(x, price), default=None)


def _tinh(root, ma, day, preferred, step=1):
    root = Path(root)
    market = read_json(root / "market_snapshot.json")
    if market.get("ticker", ma) != ma or market.get("price_date", day) != day:
        return None
    data = read_json(root / FILE)
    if data and (data["ma"], data["day"]) != (ma, day):
        raise ValueError("Sai mã hoặc ngày của nguồn dự phòng")
    known = da_biet(data.get("statements", []), ma, day)
    cutoff = (date.fromisoformat(day) - timedelta(days=RULE["han_ty_so"])).isoformat()
    latest = {}
    for r in sorted(data.get("ratios", []), key=lambda r: r["d"]):
        if cutoff <= r["d"] <= day:
            latest[r["ma"]] = r
    rt = latest.get(ma, {})
    shares = num(rt.get("n")) or num(market.get("shares_outstanding"))
    eps = num(rt.get("eps")) if rt else num(market.get("eps_ttm"))
    price = num(market.get("price"))
    stamp = rt.get("d", market.get("ratio_date", day))
    if not price or price <= 0 or not stamp or not cutoff <= stamp <= day:
        return None
    qrt = int(rt.get("y") or 0) * 4 + min(int(rt.get("q") or 0), 4)
    quarters = sorted((4 * y + q, v) for (k, y, q), v in known.items() if k == "np" and q <= 4)[-4:]
    years = {str(y): v[-1] for (k, y, q), v in known.items() if k == "np" and q == 5}
    if (len(quarters) == 4 and quarters[-1][0] - quarters[0][0] == 3 and shares and shares > 0
            and (eps is None or qrt and qrt <= quarters[-1][0])):
        eps = sum(v[-1] for _, v in quarters) / shares
    method = preferred
    if step != 5 and preferred == "pe" and (eps is None or eps <= 0):
        method, step = "pb", 4
    if step in (4, 5):
        method = "pb"

    def anchor(k):
        hist = lich_su(root, day, k)
        if hist and min(hist) <= cua_so(day, RULE["nam_toi_thieu"]):
            return round(median(hist.values()), 4), hist
        peers = {t: num(r.get(k)) for t, r in latest.items() if t != ma and t in nhom(ma) and r["d"] == day}
        if not peers and not latest:
            peers = {r["ticker"]: num(r.get(k)) for r in rows(root / "peers.csv")
                     if r.get("ratio_date") == day and r.get("as_of") == day and r["ticker"] != ma
                     and (len(nhom(ma)) == 1 or r["ticker"] in nhom(ma))}
        sample = [v for v in peers.values() if v and v > 0]
        return round(median(sample), 4) if sample else None, hist
    ref, hist = anchor(method)
    if not ref and method == "pe":
        method, step = "pb", 4
        ref, hist = anchor(method)
    if not ref:
        return None
    multiple = ref
    if method == "pe":
        growth = tang_truong(years)
        multiple, base = round(ref / (1 + growth), 4), eps * (1 + growth)
    else:
        book = max((v for (k, _, _), v in known.items() if k == "eq"), default=None)
        period = int(book[0][:4]) * 4 + (int(book[0][5:7]) + 2) // 3 if book else 0
        pb, bv = num(rt.get("pb") if rt else market.get("pb")), num(rt.get("bv"))
        if pb and pb > 0 and price and stamp == day and (step == 5 or not book or not qrt or qrt > period):
            base = price / pb
        elif bv and bv > 0 and (not book or not qrt or qrt > period):
            base = bv
        elif book and book[-1] > 0 and shares and shares > 0:
            base = book[-1] / shares
        elif bv and bv > 0:
            base = bv
        elif pb and pb > 0 and price and stamp == day:
            base = price / pb
        else:
            return None
        base = float(Decimal(str(base)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
    if step == 5:
        if not hist:
            return None
        multiple = kep(multiple, hist.values())
    if base <= 0 or multiple <= 0:
        return None
    return multiple * base


def thay_the(snap, step=1, preferred=None):
    if not preferred:
        preferred = "pb" if snap.get("sector_key") in ("bank", "metals", "rubber", "securities", "insurance", "realestate") else "pe"
    return tinh(snap["bundle_dir"], snap["ticker"], snap["data_as_of"], preferred, step)
