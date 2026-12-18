"""Cơ sở định giá khi C1F2 thiếu dự phóng, bội số hoặc BCTC tại ngày chốt."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
from statistics import median
import math

from lib.dinh_gia_v2 import CFG, num, read_json, rows, vn
from lib.khong_du_phong import cua_so, pctile

RULE = CFG["fa_du_phong"]
FILE = "fa_cong_bo.json"


def nhom(ma):
    return next((lst for lst in RULE["nhom"].values() if ma in lst), [ma])


def lay(query, ma, day):
    """Chỉ dùng FIIN. Không dùng bản đã sửa sau ngày chốt để lấp kỳ còn thiếu."""
    start = cua_so(day, CFG["c1f2"]["nam"]+2)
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
 WHERE TICKER IN ({','.join(map(repr,stocks))}) AND DATE(TRADING_DATE) BETWEEN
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
        usable = max((date.fromisoformat(r["ky"])+timedelta(days=delay)).isoformat(), r["upd"], r["pub"])
        if usable > day:
            continue
        for k in ("np", "eq"):
            if (value := num(r.get(k))) is not None:
                key = k, int(r["y"]), q
                out[key] = max(out.get(key, ()), (r["ky"], r["upd"], usable, value))
    return out


def lich_su(root, day, method):
    start = cua_so(day, CFG["c1f2"]["nam"])
    daily = {}
    for name in ("valuation_daily", "valuation_history"):
        for r in rows(root/(name+".csv")):
            if start <= r["date"] < day and (v := num(r.get(method))) and v > 0:
                daily[r["date"]] = v
    return daily


def kep(x, sample):
    values = [Decimal(str(v)) for v in sample]
    lo, hi = [round(float(pctile(values, str(q))), 4) for q in RULE["phan_vi"]]
    return min(hi, max(lo, x)), [lo, hi]


# PROVISIONAL G174G, chủ dự án duyệt 16/12/2026. So cả hai chiều, không đổi đúng biên.
def khoang_cach(value, price):
    ratio = round(float(value) / price, 3)
    return abs(math.log(ratio)) if ratio > 0 else math.inf


def co_so(root, ma, day):
    root = Path(root)
    market = read_json(root/"market_snapshot.json")
    if market.get("ticker", ma) != ma or market.get("price_date", day) != day or (market.get("ratio_date") or day) > day:
        return {}
    shares = num(market.get("shares_outstanding"))
    latest = max((r for r in rows(root/"fundamentals_quarterly.csv")
                  if re.fullmatch(r"20[0-9]{2}Q[1-4]", r["period"])
                  and int(r["period"][:4])*4 + int(r["period"][-1]) <= int(day[:4])*4 + int(day[5:7])//3),
                 key=lambda r: r["period"], default={})
    eq = num(latest.get("equity_total"))
    book = (eq - (num(latest.get("minority_bs")) or 0))*1e9/shares if eq and shares and shares > 0 else None
    return dict(pb=book, pe=num(market.get("eps_ttm")), period=latest.get("period"), price=num(market.get("price")))


def kiem_co_so(snap, brief, value):
    """Đổi đúng cơ sở của lựa chọn đơn, trước khi xét dải giá. Không sửa số dự phóng."""
    methods = value.get("methods") or []
    if len(methods) != 1 or not snap.get("bundle_dir") or value.get("fa_du_phong"):
        return value
    row = methods[0]
    method = row.get("id")
    if method not in ("pe", "pb"):
        return value
    data = co_so(snap["bundle_dir"], snap["ticker"], snap["data_as_of"])
    q = data.get("period") or brief.get("data_to", "")
    years = [int(k[:4]) for k in brief.get("cols") or [] if re.fullmatch(r"20[0-9]{2}A", k)]
    flags = list(value.get("flags") or [])
    if years and re.fullmatch(r"20[0-9]{2}Q[1-4]", q or "") and (int(q[:4])-max(years)-1)*4+int(q[-1]) > 4:
        flags.append(dict(code="NAM_GOC_CACH_XA", text=f"Năm gốc {max(years)} cách quý {q[-1]}/{q[:4]} hơn một năm. Cần kiểm tra cơ sở định giá."))
    old, actual, mult = num(row.get("base")), data.get(method), num(row.get("multiple"))
    if old and actual and old > 0 and actual > 0 and mult and mult > 0 and (old > 3*actual or actual > 3*old):
        name = "EPS bốn quý" if method == "pe" else "giá trị sổ sách mỗi cổ phiếu"
        reason = (f"Cơ sở dự phóng {vn(old,2)} đồng chênh quá ba lần so với số đã công bố. "
                  f"Dùng {name} đã công bố là {vn(actual,2)} đồng và giữ nguyên bội số.")
        flags.append(dict(code="CO_SO_DU_PHONG_LECH", text=reason))
        actual = round(actual, 2)
        updated = {k:v for k,v in row.items() if k not in ("at_p10","at_today")}
        updated.update(base=actual, value=actual*mult, reason=reason, co_so_cong_bo=True, co_so_cu=old)
        return dict(value, methods=[updated], value_per_share=actual*mult, range=None, flags=flags)
    return dict(value, flags=flags) if flags != (value.get("flags") or []) else value


def tinh(root, ma, day, preferred, step=1, source=None):
    """Thử phương pháp còn lại, rồi P/B có giới hạn. Cả bước cuối vẫn phải kiểm."""
    from forecast_flow import KHOANG
    price = num(read_json(Path(root)/"market_snapshot.json").get("price"))
    if not price or price <= 0:
        return None
    tried = []
    for method, n in dict.fromkeys([(preferred, step), ("pb" if preferred == "pe" else "pe", 1), ("pb", 5)]):
        a = _tinh(root, ma, day, method, n, source)
        if not a:
            continue
        if not KHOANG or KHOANG[0] <= a["value"]/price <= KHOANG[1]:
            if tried:
                a.update(thu_tu_dau=[preferred, step])
                a["ly_do_fa"] = "cách trước cho giá trị ngoài khoảng kiểm tra, " + a["ly_do_fa"].partition(", ")[2]
            return a
        tried.append(a)
    if tried:
        a = min(tried, key=lambda x: khoang_cach(x["value"], price))
        a.update(can_xem=True, thu_tu_dau=[preferred, step])
        a["ly_do_fa"] += ". Mọi cách đều ngoài khoảng kiểm tra. Giữ giá trị gần thị giá nhất, chuyên viên cần xem"
        return a


def _tinh(root, ma, day, preferred, step=1, source=None):
    from forecast_flow import _c1f2
    root = Path(root)
    market = read_json(root/"market_snapshot.json")
    if market.get("ticker", ma) != ma or market.get("price_date", day) != day:
        return None
    data = source if source is not None else read_json(root/FILE)
    if data and (data["ma"], data["day"]) != (ma, day):
        raise ValueError("Sai mã hoặc ngày của nguồn dự phòng")
    known = da_biet(data.get("statements", []), ma, day)
    cutoff = (date.fromisoformat(day)-timedelta(days=RULE["han_ty_so"])).isoformat()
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
    qrt = int(rt.get("y") or 0)*4 + min(int(rt.get("q") or 0), 4)
    quarters = sorted((4*y+q, v) for (k,y,q),v in known.items() if k == "np" and q <= 4)[-4:]
    years = {str(y):v[-1] for (k,y,q),v in known.items() if k == "np" and q == 5}
    basis_date, src = stamp, "EPS bốn quý do FIIN công bố"
    if (len(quarters) == 4 and quarters[-1][0]-quarters[0][0] == 3 and shares and shares > 0
            and (eps is None or qrt and qrt <= quarters[-1][0])):
        eps = sum(v[-1] for _, v in quarters)/shares
        basis_date = max(v[2] for _, v in quarters)
        src = "LNST công ty mẹ bốn quý đã công bố"
    method = preferred
    if step != 5 and preferred == "pe" and (eps is None or eps <= 0):
        method, step = "pb", 4
    if step in (4, 5):
        method = "pb"
    def anchor(k):
        hist = lich_su(root, day, k)
        if hist and min(hist) <= cua_so(day, RULE["nam_toi_thieu"]):
            return round(median(hist.values()), 4), hist, False
        peers = {t: num(r.get(k)) for t, r in latest.items() if t != ma and t in nhom(ma) and r["d"] == day}
        if not peers and not latest:
            peers = {r["ticker"]: num(r.get(k)) for r in rows(root/"peers.csv")
                     if r.get("ratio_date") == day and r.get("as_of") == day and r["ticker"] != ma
                     and (len(nhom(ma)) == 1 or r["ticker"] in nhom(ma))}
        sample = [v for v in peers.values() if v and v > 0]
        return round(median(sample), 4) if sample else None, hist, len(sample)
    ref, hist, sector = anchor(method)
    if not ref and method == "pe":
        method, step = "pb", 4
        ref, hist, sector = anchor(method)
    if not ref:
        return None
    multiple, growth, bounds = ref, None, []
    if method == "pe":
        growth = _c1f2(dict(nam_da_cong_bo=years, npat_parent={y+"A":v for y,v in years.items()}))["g"]
        multiple, base = round(ref/(1+growth), 4), eps*(1+growth)
    else:
        book = max((v for (k, _, _), v in known.items() if k == "eq"), default=None)
        period = int(book[0][:4])*4+(int(book[0][5:7])+2)//3 if book else 0
        pb, bv = num(rt.get("pb") if rt else market.get("pb")), num(rt.get("bv"))
        if pb and pb > 0 and price and stamp == day and (step == 5 or not book or not qrt or qrt > period):
            base, src = price/pb, "thị giá và P/B cùng phiên"
        elif bv and bv > 0 and (not book or not qrt or qrt > period):
            base, src = bv, "BVPS do FIIN công bố"
        elif book and book[-1] > 0 and shares and shares > 0:
            base, basis_date, src = book[-1]/shares, book[2], "vốn chủ sở hữu của công ty mẹ"
        elif bv and bv > 0:
            base, src = bv, "BVPS do FIIN công bố"
        elif pb and pb > 0 and price and stamp == day:
            base, src = price/pb, "thị giá và P/B cùng phiên"
        else:
            return None
        base = float(Decimal(str(base)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
    if step == 5:
        if not hist:
            return None
        multiple, bounds = kep(multiple, hist.values())
    if base <= 0 or multiple <= 0:
        return None
    if sector and step == 1:
        step = 2
    reason = {1:"thiếu dự phóng", 2:"thiếu lịch sử bội số", 3:"thiếu BCTC hoặc số cổ phiếu",
              4:"thiếu cơ sở P/E dương", 5:"giá trị ngoài khoảng kiểm tra"}[step]
    reason += ", dùng " + src + " và " + ("trung vị ngành" if sector else "trung vị lịch sử của mã")
    if bounds:
        reason += " trong khoảng giữa sau khi loại 10% mức thấp nhất và 10% mức cao nhất"
    return dict(fa_du_phong=step, ly_do_fa=reason, method=method, base=base, multiple=multiple, p50=ref,
                value=multiple*base, growth=growth, n=sector or len(hist), sector=bool(sector), bounds=bounds,
                shares=shares, basis_date=basis_date, ratio_date=stamp)


def thanh_gia(a):
    pe = a["method"] == "pe"
    name, basis = ("P/E", "EPS") if pe else ("P/B", "BVPS")
    text = (f"{name} {vn(a['multiple'],4)} lần nhân {basis} "
            f"{vn(a['base'])} đồng cho giá trị cơ bản {vn(a['value'],0)} đồng")
    return dict(value_per_share=a["value"], range=None, decided_by="code",
                needs_review="GIA_TRI_BAT_THUONG" if a.get("can_xem") else None,
                flags=[dict(code="FA_DU_PHONG", text="Giá trị cơ bản dự phòng do " + a["ly_do_fa"])] + (
                    [dict(code="GIA_TRI_BAT_THUONG", text="Giá trị ngoài khoảng kiểm tra, chuyên viên cần xem")] if a.get("can_xem") else []), fa_du_phong=a["fa_du_phong"],
                ly_do_fa=a["ly_do_fa"], can_cu_fa=a, shares_million=(a["shares"] or 0)/1e6 or None,
                shares_source="FIIN RTD3" if a["shares"] else None, methods=[dict(id=a["method"], weight=1, base=a["base"],
                                                       multiple=a["multiple"], value=a["value"], reason=text)])
