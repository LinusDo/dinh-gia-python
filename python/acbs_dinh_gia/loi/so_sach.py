"""Tính FA theo P/B từ vốn chủ và lịch sử bội số của chứng khoán, bảo hiểm và bất động sản."""
import json
import datetime as dt
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from ..cau_hinh import P, KHOANG
from . import so_lieu as dg, bv_fiin


class KhongDinhGia(Exception):

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _d(v):
    try:
        x = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    return x if x.is_finite() else None


def _q(x, places):
    return float(x.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN))


def pctile(vals, q):
    s = sorted(vals)
    pos = Decimal(str(q)) * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def cua_so(day, nam):
    d1 = dt.date.fromisoformat(day)
    return d1.replace(year=d1.year - nam, day=min(d1.day, 28)).isoformat()


def lich_su_pb(path, day):
    start = cua_so(day, P["nam"])
    values = [pb for r in dg.rows(path) if start <= r["date"] < day
              and (pb := _d(r.get("pb"))) is not None and pb > 0]
    if len(values) < P["phien_toi_thieu"]:
        raise KhongDinhGia("THIEU_LICH_SU")
    return _q(pctile(values, "0.50"), 4)


def _quarter_end(period):
    try:
        y, q = int(period[:4]), int(period[-1])
    except (TypeError, ValueError):
        return None
    if len(period) != 6 or period[4] != "Q" or q not in (1, 2, 3, 4):
        return None
    return dt.date(y, 3 * q, 30 if q in (2, 3) else 31)


def _pb_goc(root, day):
    for name in ("valuation_daily.csv", "valuation_history.csv"):
        available = ((r["date"], v) for r in dg.rows(root / name)
                     if r["date"] <= day and (v := _d(r.get("pb"))) is not None)
        if best := max(available, key=lambda x: x[0], default=None):
            return best
    return None, None


def bvps_cong_bo(path, day, shares_million):
    as_of, best = dt.date.fromisoformat(day), None
    for r in dg.rows(path):
        end = _quarter_end(r.get("period") or "")
        eq = _d(r.get("equity_total"))
        if end and end <= as_of and eq is not None and (best is None or end > best[0]):
            best = end, eq - (_d(r.get("minority_bs")) or Decimal(0))
    if best is None:
        return None
    return _q(best[1] * 1000 / Decimal(str(shares_million)), 2)


def _so(r, key):
    v = _d(r.get(key))
    return float(v) if v is not None else None


def _ty_so_fiin(root, day):
    path = root / "bv_fiin_ngay.csv"
    if path.is_file():
        return {r["date"]: (_so(r, "RTD3"), None, None, _so(r, "RTD25"), _so(r, "RTD7"))
                for r in dg.rows(path) if r["date"] <= day}
    # Bộ dữ liệu cũ chỉ lưu từng phần. Ghép đúng ngày, dùng giá chưa điều chỉnh.
    shares = {r["date"]: _so(r, "shares") for r in dg.rows(root / "shares_history.csv")}
    prices = {r["date"]: _so(r, "close_raw") for r in dg.rows(root / "prices_daily.csv")}
    ts = {}
    for r in dg.rows(root / "valuation_daily.csv"):
        d, pb = r["date"], _so(r, "pb")
        if d <= day and prices.get(d) and pb and shares.get(d):
            ts[d] = (shares[d], None, None, pb, prices[d] / pb)
    return {d: ts[d] for d in sorted(ts)[-60:]}


def _bao_cao_fiin(root):
    path = root / "bv_fiin_bs.csv"
    bs = []
    if path.is_file():
        for r in dg.rows(path):
            if r["bs_create"] and _so(r, "BSA80") is not None:
                bs.append(dict(y=int(r["y"]), q=int(r["q"]), cre=r["bs_create"], pub=r["bs_public"],
                               eq=_so(r, "BSA78"), mi=_so(r, "BSA210") or 0, von=_so(r, "BSA80")))
        if bs:
            return bs
    market = root / "market_snapshot.json"
    dates = (json.loads(market.read_text(encoding="utf-8")).get("bs_public_dates") or {}) if market.exists() else {}
    for name in ("fundamentals_quarterly.csv", "fundamentals_annual.csv"):
        for r in dg.rows(root / name):
            ky = r["period"]
            q = int(ky[-1]) if _quarter_end(ky) else 5
            pub, cre = r.get("bs_public") or dates.get(ky), r.get("bs_create")
            eq, von = _so(r, "equity_total"), _so(r, "charter_capital")
            if not cre and q != 5 and pub:
                cre = pub  # Bộ dữ liệu cũ thiếu ngày tạo báo cáo quý.
            if cre and eq and von is not None:
                bs.append(dict(y=int(ky[:4]), q=q, cre=cre, pub=pub, eq=eq * 1e9,
                               mi=(_so(r, "minority_bs") or 0) * 1e9, von=von * 1e9))
    return bs


def _sua_bvps(root, day):
    ts = _ty_so_fiin(root, day)
    bs = _bao_cao_fiin(root)
    if day not in ts:
        return None
    ket = bv_fiin.sua(ts, bs).get(day)
    if not ket or not ket[2]:
        return None
    return _q(Decimal(str(ket[0])), 2)


def hien_tai(root, day, price, basis):
    stamp, pb = _pb_goc(root, day)
    if stamp != day:
        book = bvps_cong_bo(root / "fundamentals_quarterly.csv", day, basis["million"])
        if book and book > 0:
            return book
    if pb is None:
        raise KhongDinhGia("THIEU_BCTC")
    if pb <= 0:
        raise KhongDinhGia("BVPS_KHONG_DUONG")
    if stamp == day and (fixed := _sua_bvps(root, day)):
        return fixed
    return _q(Decimal(str(price)) / pb, 2)


def gia_tri(snap, model, books):
    root, day, price = snap["bundle_dir"], snap["data_as_of"], snap["price"]
    multiple = lich_su_pb(root / "valuation_history.csv", day)
    book = hien_tai(root, day, price, snap["basis"])
    if book <= 0:
        return None
    forward = None
    if snap["sector"] == "8633" and books:
        series = {y + "F": float(books[3][y]) for y in books[0][:3]}
        forward = dg.bvps_bds(day, book, series, model)
    value = multiple * forward if forward else _q(Decimal(str(multiple)) * Decimal(str(book)), 2)
    if not KHOANG[0] <= value / price <= KHOANG[1]:
        raise KhongDinhGia("NGOAI_KHOANG")
    return value
