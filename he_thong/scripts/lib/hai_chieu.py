"""Tín hiệu theo phiên. Chỉ quy đổi sang thang giá báo cáo sau khi đã chọn vùng."""
import sys
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from lib import ztools
from lib.dinh_gia_v2 import CFG, num, rows, read_json


@lru_cache(None)
def bo_loc():
    root = Path(ztools.package_path())
    sys.path.insert(0, str(root))
    try:
        from ztools.tools.zt24_ta_score import data, indicators, rr, ruleset, zones
        rule, _, _ = ruleset.load(root / "ztools/tools/zt24_ta_score/ruleset/ta_score.ruleset@0.3.0.json")
        return data, indicators, rr, zones, rule
    finally:
        sys.path.pop(0)


def chon(close, now, prev, support, resistance, projected=False, high=None):
    down = now is not None and prev is not None and close < now < prev
    if down and support and support[1] < close:
        return "Giảm", support[1], "Mép trên hỗ trợ"
    direction = "Giảm · chưa có hỗ trợ" if down else "Tăng"
    if resistance and resistance[0] > close:
        return direction, resistance[0], "Mép dưới kháng cự" + (" phóng chiếu" if projected else "")
    if high and high > close:
        return direction, high, "Đỉnh 52 tuần"
    return direction, None, "Thiếu kháng cự"


def vung(s, indicators, rr, zones, rule):
    # Cùng bộ lọc G161, chỉ cấp các đường MA đã đủ phiên như G165.
    t = len(s)-1
    atr = indicators.atr_series(s.high, s.low, s.close, rule["indicators"]["atr_period"])
    if not atr[t] or atr[t] <= 0:
        return None, None
    sets = {k: [n for n in ns if n <= len(s)] for k, ns in rule["zones"]["ma_sets"].items()}
    rule = dict(rule, zones=dict(rule["zones"], ma_sets=sets))
    ma = {n: indicators.sma_at(s.close, n, t) for n in sets["short"]}
    sel = zones.find_zones(s.dates, s.high, s.low, s.close, t, atr[t], ma, rule)
    projection = zones.projected_zone(s.high, s.low, s.close, atr, t, rule)
    res, _, _ = rr.effective_zones(sel, projection, s.dates, s.close[t], atr[t], rule)
    sup = max((z for z in sel["u1"] if z["hi"] < s.close[t]),
              key=lambda z: (z["hi"], z["lo"]), default=None)
    return sup, res


def tinh(records, day, price, cfg=None):
    cfg = cfg or CFG["ta_hai_chieu"]
    valid = {}
    for r in records:
        d = r.get("date")
        if not d or d > day:
            continue
        h, l, c, o, vol = (num(r.get(k)) for k in ("high", "low", "close", "open", "volume"))
        if min(h or 0, l or 0, c or 0) > 0 and vol is not None and vol >= 0:
            valid.setdefault(d, (max(h, c, o or c), min(l, c, o or c), c, vol))
    if not valid or not price or price <= 0:
        return None
    data, ind, rr, zones, rule = bo_loc()
    dates = sorted(valid)[-rule["data"]["max_sessions"]:]
    n = len(dates)
    s = data.Series(dates, [None]*n, *map(list, zip(*(valid[d] for d in dates))))
    lag, minimum = cfg["do_doc"], cfg["toi_thieu"]
    window = cfg["du_phien"] - lag
    def avg(count):
        return ind.sma_at(s.close, min(count, window), count-1) if count >= minimum else None
    now, prev = avg(n), avg(n-lag)
    close = s.close[-1]
    sup, res = vung(s, ind, rr, zones, rule)
    def band(z):
        return [z["lo"], z["hi"]] if z else None
    cutoff = (date.fromisoformat(day)-timedelta(weeks=cfg["so_tuan"])).isoformat()
    recent = [i for i, d in enumerate(dates) if d > cutoff]
    low = min((s.low[i] for i in recent), default=close)
    high = max((s.high[i] for i in recent), default=close)
    direction, target, basis = chon(close, now, prev, band(sup), band(res), res and res["projected"], high)
    reasons = []
    if n < cfg["du_phien"]:
        reasons.append(f"chỉ có {n} phiên")
    if basis.startswith("Đỉnh"):
        reasons.append("dùng đỉnh 52 tuần")
    stop = sup["lo"] if sup else None
    if not sup and low < close:
        stop = low
        reasons.append("cảnh báo tại đáy 52 tuần")
    factor = price/close
    def scale(x):
        return x*factor if x is not None else None
    def pair(z):
        return list(map(scale, band(z))) if z else [None, None]
    return dict(source="prices_daily", session=dates[-1], sessions=n, close=price,
                direction=direction, trend="down" if direction.startswith("Giảm") else "up",
                ma50=scale(now), prev50=scale(prev), support=pair(sup), resistance=pair(res),
                sell=pair(sup), stop=scale(stop), day_bang_gia=bool(recent and low == close and not sup), target_3m=scale(target), basis=basis,
                trigger=pair(res)[0], ta_du_phong=bool(reasons), ly_do=" và ".join(reasons))


def doc(bundle, day, price=None, extra=None):
    if not bundle:
        return None
    root = Path(bundle)
    if price is None:
        price = num(read_json(root/"market_snapshot.json").get("price"))
    if isinstance(extra, dict):
        extra = extra.get("prices_daily")
    path = Path(extra) if extra else root.parent.parent/"extra_history"/day.replace("-", "")/"prices_daily.csv"
    if path.is_dir():
        path /= "prices_daily.csv"
    if not path.is_file():
        path = root/"prices_daily.csv"
    return tinh(rows(path), day, price)


def tu_snap(snap):
    return snap.get("ta_hai_chieu") or doc(snap.get("bundle_dir"), snap["data_as_of"], extra=snap.get("extra_history"))


def vung_dung(ref):
    if ref.get("direction") == "Giảm":
        return ref["support"]
    if ref.get("basis") == "Đỉnh 52 tuần":
        return [ref["target_3m"], None]
    return ref["resistance"]


def bang(ref, *, mau_cu=False):
    from lib.dinh_gia_v2 import vn
    def money(x):
        return vn(x, 0) + " đ" if x is not None else "—"
    def zone(pair):
        return "–".join(vn(x, 0) for x in pair) + " đ" if all(pair) else "—"
    now, prev = ref["ma50"], ref["prev50"]
    cfg = CFG["ta_hai_chieu"]
    n, lag = ref["sessions"], cfg["do_doc"]
    window = cfg["du_phien"] - lag
    if prev is None:
        reason = "chưa đủ phiên so sánh" + (f" (MA{n} ở {money(now)})" if now else "")
    else:
        old = f"MA{min(n-lag, window)}" if mau_cu else "mức"
        subject = "" if mau_cu else "đường này "
        reason = (f"giá {'dưới' if ref['close'] < now else 'bằng hoặc trên'} MA{min(n, window)} {money(now)}, "
                  f"{subject}{'thấp hơn' if now < prev else 'không thấp hơn'} {old} "
                  f"{money(prev)} cách đây {lag} phiên")
    stop = money(ref["stop"])
    if ref.get("day_bang_gia"):
        stop = "Chưa xác định vì đáy 52 tuần bằng giá đóng cửa."
    if ref["stop"] and not ref["support"][0]:
        stop += " (đáy 52 tuần)"
    trung = not mau_cu and all(ref["sell"]) and ref["sell"] == ref["support"]
    return {"Chiều tín hiệu": ref["direction"] + " vì " + reason,
            "Hỗ trợ": zone(ref["support"]), "Kháng cự": zone(ref["resistance"]),
            "Mục tiêu kỹ thuật 3 tháng": money(ref["target_3m"]) + " · " + ref["basis"],
            ("Cảnh báo bán" if trung else "Vùng bán"): ("Đóng cửa dưới " + money(ref["support"][0]) if trung else zone(ref["sell"])),
            "Mức cắt lỗ (thủng hỗ trợ)": stop}
