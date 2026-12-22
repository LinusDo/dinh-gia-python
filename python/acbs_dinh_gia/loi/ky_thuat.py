"""Từ giá lịch sử, tính TA theo ATR, MA và vùng hỗ trợ, kháng cự của ztools zt24_ta_score 0.3.0."""
import math
from datetime import date, timedelta
from collections import namedtuple
from ..cau_hinh import P, doc
from .so_lieu import num

RULE = doc("loi/vung_gia")
Series = namedtuple("Series", "dates high low close")


def fx(x: float, decimals: int) -> float:
    return round(x, decimals)


def sma_at(values, n: int, i: int):
    if i < n - 1 or i >= len(values):
        return None
    return math.fsum(values[i - n + 1:i + 1]) / n


def wilder_average(xs, n: int):
    out = [None] * len(xs)
    if len(xs) <= n:
        return out
    avg = math.fsum(xs[1:n + 1]) / n
    out[n] = avg
    for i in range(n + 1, len(xs)):
        avg = (avg * (n - 1) + xs[i]) / n
        out[i] = avg
    return out


def true_range(highs, lows, closes):
    tr = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return tr


def atr_series(highs, lows, closes, n: int):
    return wilder_average(true_range(highs, lows, closes), n)


def pivots(high, low, t: int, window, rules: dict):
    p = rules["zones"]["pivot"]
    left, right = p["left"], p["right"]
    confirm = max(right, p["confirmation_sessions"])
    start = left if window is None else max(left, t - window)
    out = []
    for i in range(start, t - confirm + 1):
        hi_ok = all((high[i] >= high[i - k]) if p["left_inclusive"] else (high[i] > high[i - k]) for k in range(1, left + 1)) and \
            all((high[i] >= high[i + k]) if p["right_inclusive"] else (high[i] > high[i + k]) for k in range(1, right + 1))
        lo_ok = all((low[i] <= low[i - k]) if p["left_inclusive"] else (low[i] < low[i - k]) for k in range(1, left + 1)) and \
            all((low[i] <= low[i + k]) if p["right_inclusive"] else (low[i] < low[i + k]) for k in range(1, right + 1))
        if hi_ok:
            out.append((i, "high"))
        if lo_ok:
            out.append((i, "low"))
    return out


def merge_same_type(points, atr: float, rules: dict):
    dec = rules["data"]["compare_decimals"]
    max_span = rules["zones"]["same_type_merge_max_span_atr"]
    cl = [{"min": p, "max": p, "members": [(p, i)]} for p, i in sorted(points)]
    while len(cl) > 1:
        best = None
        for k in range(len(cl) - 1):
            a, b = cl[k], cl[k + 1]
            if fx((b["max"] - a["min"]) / atr, dec) <= max_span:
                recent = tuple(sorted((-i for _, i in a["members"] + b["members"])))
                key = (round(b["min"] - a["max"], dec), recent, k)
                if best is None or key < best[0]:
                    best = (key, k)
        if best is None:
            break
        k = best[1]
        a, b = cl[k], cl[k + 1]
        cl[k:k + 2] = [{"min": a["min"], "max": b["max"], "members": a["members"] + b["members"]}]
    return cl


def _overlap(a, b) -> bool:
    return a["lo"] <= b["hi"] and b["lo"] <= a["hi"]


def global_merge(zones: list, atr: float, rules: dict):
    dec = rules["data"]["compare_decimals"]
    g = rules["zones"]["global_merge"]
    zs = list(zones)
    while True:
        best = None
        for i in range(len(zs)):
            for j in range(i + 1, len(zs)):
                a, b = zs[i], zs[j]
                gap = max(0.0, b["lo"] - a["hi"], a["lo"] - b["hi"])
                width = max(a["hi"], b["hi"]) - min(a["lo"], b["lo"])
                if fx(gap / atr, dec) < g["max_gap_atr"] and fx(width / atr, dec) <= g["max_width_atr"]:
                    key = (round(gap, dec), -max(a["last"], b["last"]), -min(a["last"], b["last"]), min(a["lo"], b["lo"]), max(a["hi"], b["hi"]), i, j)
                    if best is None or key < best[0]:
                        best = (key, i, j)
        if best is None:
            break
        _, i, j = best
        a, b = zs[i], zs[j]
        m = {"lo": min(a["lo"], b["lo"]), "hi": max(a["hi"], b["hi"]), "last": max(a["last"], b["last"])}
        zs = [z for k, z in enumerate(zs) if k not in (i, j)] + [m]
    return sorted(zs, key=lambda z: (z["lo"], z["hi"]))


def ma_zone(value: float, atr: float, t: int, rules: dict) -> dict:
    hw = rules["zones"]["ma_half_width_atr"] * atr
    return {"lo": value - hw, "hi": value + hw, "touches": 0, "last": t}


def build_universe(high, low, t: int, window, atr: float, ma_values: dict, ma_periods: list, rules: dict):
    z = rules["zones"]
    hw = z["half_width_atr"] * atr
    mas = [ma_zone(ma_values[n], atr, t, rules) for n in ma_periods]
    pv = pivots(high, low, t, window, rules)
    pivot_zones = []
    for kind, series in (("high", high), ("low", low)):
        pts = [(series[i], i) for i, k in pv if k == kind]
        for c in merge_same_type(pts, atr, rules):
            members = sorted(c["members"], key=lambda m: m[1])
            pivot_zones.append({"lo": c["min"] - hw, "hi": c["max"] + hw, "touches": len(members), "last": members[-1][1]})
    kept = [pz for pz in pivot_zones if pz["touches"] >= z["weak_min_touches"] or any(_overlap(pz, m) for m in mas)]
    return global_merge(kept + mas, atr, rules)


def pick(candidates, key):
    return min(candidates, key=key) if candidates else None


def select(vung_ngan: list, vung_dai: list, cur: dict | None, close: float, atr: float, rules: dict):
    """Chọn kháng cự 1, hỗ trợ 1 trong tập vùng theo MA ngắn, rồi kháng cự 2, hỗ trợ 2 xa hơn trong tập theo MA dài."""
    dec = rules["data"]["compare_decimals"]
    r = lambda x: round(x, dec)           # noqa: E731 - so vị trí trên cạnh đã làm tròn, như fx()
    ref_hi, ref_lo = (cur["hi"], cur["lo"]) if cur else (close, close)
    khang_cu_1 = pick([z for z in vung_ngan if r(z["lo"]) > r(ref_hi)], lambda z: (z["lo"], z["hi"]))
    ho_tro_1 = pick([z for z in vung_ngan if r(z["hi"]) < r(ref_lo)], lambda z: (-z["hi"], -z["lo"]))
    s = rules["zones"]["selection"]
    khang_cu_2 = ho_tro_2 = None
    if khang_cu_1 is not None:
        muc = r(khang_cu_1["hi"] + s["kc2_min_gap_atr"] * atr)
        khang_cu_2 = pick([z for z in vung_dai if r(z["lo"]) >= muc], lambda z: (z["lo"], z["hi"]))
    if ho_tro_1 is not None:
        muc = r(ho_tro_1["lo"] - s["ht2_min_gap_atr"] * atr)
        ho_tro_2 = pick([z for z in vung_dai if r(z["hi"]) <= muc], lambda z: (-z["hi"], -z["lo"]))
    return khang_cu_1, ho_tro_1, khang_cu_2, ho_tro_2


def current_zone(vung_hien_tai: list, close: float, rules: dict):
    dec = rules["data"]["compare_decimals"]
    inside = [z for z in vung_hien_tai if round(z["lo"], dec) <= round(close, dec) <= round(z["hi"], dec)]
    return pick(inside, lambda z: (abs((z["lo"] + z["hi"]) / 2.0 - close), z["hi"] - z["lo"], z["lo"]))


def find_zones(high, low, close, t: int, atr: float, ma_values: dict, rules: dict):
    """Mở rộng dần cửa sổ phiên đến khi tìm đủ bốn mốc trong `expand_until_found`. Trả vùng theo MA ngắn và kháng cự 1."""
    z = rules["zones"]
    short, long_ = z["ma_sets"]["short"], z["ma_sets"]["long"]
    c = close[t]
    cua_so_hien_tai = z["selection"]["current_window"]
    vung_hien_tai = build_universe(high, low, t, cua_so_hien_tai, atr, ma_values, short, rules)
    cur = current_zone(vung_hien_tai, c, rules)
    can_tim = z["expand_until_found"]  # Tên mốc: kc = kháng cự, ht = hỗ trợ.
    tried, used = set(), None
    for w in z["windows"]:
        eff = None if (w is None or w >= t) else w  # Cửa sổ chạm phiên đầu tiên coi như lấy hết.
        if eff in tried:
            continue
        tried.add(eff)
        if eff == cua_so_hien_tai:
            vung_ngan = vung_hien_tai
        else:
            vung_ngan = build_universe(high, low, t, eff, atr, ma_values, short, rules)
        vung_dai = build_universe(high, low, t, eff, atr, ma_values, long_, rules)
        kc1, ht1, kc2, ht2 = select(vung_ngan, vung_dai, cur, c, atr, rules)
        used = {"vung_ngan": vung_ngan, "kc1": kc1}
        got = {"kc1": kc1, "ht1": ht1, "kc2": kc2, "ht2": ht2}
        if all(got[name] is not None for name in can_tim):
            break
    used["current"] = cur
    return used


def projected_zone(high, low, close, atr_series, t: int, rules: dict):
    p = rules["projection"]
    base, look = p["base_sessions"], p["lookback_sessions"]
    for j in range(t, max(t - look, -1), -1):
        if j - base < 0:
            break
        b = max(high[j - base:j])
        if close[j] > b:
            a = atr_series[j]
            if a is None:
                return None
            lo_ = min(low[j - base:j])
            h = b - lo_
            pp = b + h
            hw = p["half_width_atr"] * a
            return pp - hw


def vung(s, rule):
    # Cùng bộ lọc G161, chỉ cấp các đường MA đã đủ phiên như G165.
    t = len(s.dates) - 1
    atr = atr_series(s.high, s.low, s.close, rule["indicators"]["atr_period"])
    if not atr[t] or atr[t] <= 0:
        return None, None
    sets = {k: [n for n in ns if n <= len(s.dates)] for k, ns in rule["zones"]["ma_sets"].items()}
    rule = dict(rule, zones=dict(rule["zones"], ma_sets=sets))
    ma = {n: sma_at(s.close, n, t) for n in sets["short"]}
    sel = find_zones(s.high, s.low, s.close, t, atr[t], ma, rule)
    res = sel["kc1"]
    if res is None:
        edge = projected_zone(s.high, s.low, s.close, atr, t, rule)
        dec = rule["data"]["compare_decimals"]
        ceiling = sel["current"]["hi"] if sel["current"] else s.close[t]
        if edge is not None and round(edge, dec) > round(max(ceiling, s.close[t]), dec):
            res = {"lo": edge}
    sup = max((z for z in sel["vung_ngan"] if z["hi"] < s.close[t]),
              key=lambda z: (z["hi"], z["lo"]), default=None)
    return sup, res


def tinh(records, day, price, cfg=None):
    cfg = cfg or P
    valid = {}
    for r in records:
        d = r.get("date")
        if not d or d > day:
            continue
        h, lo, c, o, vol = (num(r.get(k)) for k in ("high", "low", "close", "open", "volume"))
        if min(h or 0, lo or 0, c or 0) > 0 and vol is not None and vol >= 0:
            valid.setdefault(d, (max(h, c, o or c), min(lo, c, o or c), c))
    if not valid or not price or price <= 0:
        return None
    rule = RULE
    dates = sorted(valid)[-rule["data"]["max_sessions"]:]
    n = len(dates)
    s = Series(dates, *map(list, zip(*(valid[d] for d in dates))))
    lag, minimum = cfg["do_doc"], cfg["toi_thieu"]
    window = cfg["du_phien"] - lag

    def avg(count):
        return sma_at(s.close, min(count, window), count - 1) if count >= minimum else None
    now, prev = avg(n), avg(n - lag)
    close = s.close[-1]
    sup, res = vung(s, rule)

    if now is not None and prev is not None and close < now < prev and sup:
        target = sup["hi"]
    elif res and res["lo"] > close:
        target = res["lo"]
    else:
        cutoff = (date.fromisoformat(day) - timedelta(weeks=cfg["so_tuan"])).isoformat()
        target = max((s.high[i] for i, d in enumerate(dates) if d > cutoff), default=close)
        if target <= close:
            return None
    return target * (price / close)
