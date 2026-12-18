"""ZT-24 zones: support / resistance zones of document sections 7 and 10.

Everything is a function of the series up to the evaluation index `t` (nothing after it is read) and of the ATR14 at `t`.
Readings where the document is silent are K-ta_score-8 .. -13 and -16 (docs/native/report2p/DECISIONS-ta_score.md).

A zone is a dict {"lo", "hi", "touches", "last", "sources", "projected"}: `touches` is the number of pivots in it, `last` the index of
its most recent pivot (an MA zone: t), `sources` the list of what made it ({"type": "pivot_high" | "pivot_low", "date", "price"} or
{"type": "ma", "name": "ma50", "value"}).
"""
from __future__ import annotations

from .common import fx


def pivots(high, low, t: int, window, rules: dict):
    """[(index, "high" | "low")] of the confirmed 2-2 pivots whose index lies in the search window (sessions t-window .. t-confirm).

    Pivot high at i: H_i >= H of the `left` sessions before and > H of the `right` sessions after (inclusive / strict as the ruleset says);
    pivot low mirrors it. A pivot needs `confirmation_sessions` sessions after it, the evaluation session included, so i <= t - confirm."""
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


def _src_key(s):
    return (s["type"], s.get("date") or s.get("name") or "")


def merge_same_type(points, atr: float, rules: dict):
    """Clusters of same-type pivots. `points` is [(price, index)]. Adjacent clusters (in price order) are merged when the whole cluster's
    highest minus lowest price is <= same_type_merge_max_span_atr * ATR; the pair with the smallest gap between their extents goes
    first, a tie goes to the pair with the more recent pivots (K-ta_score-11). → [{"min", "max", "members": [(price, index)]}]."""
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
    """Merge zones of every source when they overlap or lie closer than max_gap_atr * ATR (strictly) and the merged zone is no wider than
    max_width_atr * ATR; the closest pair first, then the pair with the more recent pivots, then the lower one (K-ta_score-12)."""
    dec = rules["data"]["compare_decimals"]
    g = rules["zones"]["global_merge"]
    zs = [dict(z, sources=list(z["sources"])) for z in zones]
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
        m = {"lo": min(a["lo"], b["lo"]), "hi": max(a["hi"], b["hi"]), "touches": a["touches"] + b["touches"], "last": max(a["last"], b["last"]),
             "sources": sorted(a["sources"] + b["sources"], key=_src_key), "projected": False}
        zs = [z for k, z in enumerate(zs) if k not in (i, j)] + [m]
    return sorted(zs, key=lambda z: (z["lo"], z["hi"]))


def ma_zone(name: str, value: float, atr: float, t: int, rules: dict) -> dict:
    hw = rules["zones"]["ma_half_width_atr"] * atr
    return {"lo": value - hw, "hi": value + hw, "touches": 0, "last": t, "sources": [{"type": "ma", "name": name, "value": value}], "projected": False}


def build_universe(dates, high, low, t: int, window, atr: float, ma_values: dict, ma_periods: list, rules: dict):
    """The merged zones of one family (KC1/HT1: MA20..MA200; KC2/HT2: MA50..MA200) for one search window.
    Pivot highs and pivot lows are merged each among their own kind, cut by the weak-zone filter (>= weak_min_touches pivots, or an overlap
    with an MA zone of this family), then every zone and the MA zones are merged together."""
    z = rules["zones"]
    hw = z["half_width_atr"] * atr
    mas = [ma_zone(f"ma{n}", ma_values[n], atr, t, rules) for n in ma_periods]
    pv = pivots(high, low, t, window, rules)
    pivot_zones = []
    for kind, series in (("high", high), ("low", low)):
        pts = [(series[i], i) for i, k in pv if k == kind]
        for c in merge_same_type(pts, atr, rules):
            members = sorted(c["members"], key=lambda m: m[1])
            pivot_zones.append({"lo": c["min"] - hw, "hi": c["max"] + hw, "touches": len(members), "last": members[-1][1], "projected": False,
                                "sources": [{"type": f"pivot_{kind}", "date": dates[i], "price": p} for p, i in members]})
    kept = [pz for pz in pivot_zones if pz["touches"] >= z["weak_min_touches"] or any(_overlap(pz, m) for m in mas)]
    return global_merge(kept + mas, atr, rules)


def pick(candidates, key):
    return min(candidates, key=key) if candidates else None


def select(u1: list, u2: list, cur: dict | None, close: float, atr: float, rules: dict):
    """(kc1, ht1, kc2, ht2) of document section 7.2. KC1 / HT1 come from the family u1 and lie strictly above / below the current zone (the
    Close when there is none); KC2 / HT2 come from u2 and are the nearest zones at least 1 ATR beyond KC1 / HT1. KC2 needs KC1, HT2 needs HT1."""
    dec = rules["data"]["compare_decimals"]
    r = lambda x: round(x, dec)           # noqa: E731 - position comparisons are made on rounded edges, as in fx()
    ref_hi, ref_lo = (cur["hi"], cur["lo"]) if cur else (close, close)
    kc1 = pick([z for z in u1 if r(z["lo"]) > r(ref_hi)], lambda z: (z["lo"], z["hi"]))
    ht1 = pick([z for z in u1 if r(z["hi"]) < r(ref_lo)], lambda z: (-z["hi"], -z["lo"]))
    s = rules["zones"]["selection"]
    kc2 = ht2 = None
    if kc1 is not None:
        kc2 = pick([z for z in u2 if r(z["lo"]) >= r(kc1["hi"] + s["kc2_min_gap_atr"] * atr)], lambda z: (z["lo"], z["hi"]))
    if ht1 is not None:
        ht2 = pick([z for z in u2 if r(z["hi"]) <= r(ht1["lo"] - s["ht2_min_gap_atr"] * atr)], lambda z: (-z["hi"], -z["lo"]))
    return kc1, ht1, kc2, ht2


def current_zone(u1_current_window: list, close: float, rules: dict):
    """The zone of the 20-session family that contains the Close (closed interval); several: the one whose centre is nearest the Close."""
    dec = rules["data"]["compare_decimals"]
    inside = [z for z in u1_current_window if round(z["lo"], dec) <= round(close, dec) <= round(z["hi"], dec)]
    return pick(inside, lambda z: (abs((z["lo"] + z["hi"]) / 2.0 - close), z["hi"] - z["lo"], z["lo"]))


def find_zones(dates, high, low, close, t: int, atr: float, ma_values: dict, rules: dict):
    """Document section 7: widen the search window until the zones that are looked for exist. → dict with the selection, the family lists
    of the window that was used and the current zone."""
    z = rules["zones"]
    short, long_ = z["ma_sets"]["short"], z["ma_sets"]["long"]
    c = close[t]
    cur_w = z["selection"]["current_window"]
    u1_cur = build_universe(dates, high, low, t, cur_w, atr, ma_values, short, rules)
    cur = current_zone(u1_cur, c, rules)
    need = z["expand_until_found"]
    tried, used = set(), None
    for w in z["windows"]:
        eff = None if (w is None or w >= t) else w                      # a window that reaches the first session is "all"
        if eff in tried:
            continue
        tried.add(eff)
        u1 = u1_cur if eff == cur_w else build_universe(dates, high, low, t, eff, atr, ma_values, short, rules)
        u2 = build_universe(dates, high, low, t, eff, atr, ma_values, long_, rules)
        kc1, ht1, kc2, ht2 = select(u1, u2, cur, c, atr, rules)
        used = {"window": eff, "u1": u1, "u2": u2, "kc1": kc1, "ht1": ht1, "kc2": kc2, "ht2": ht2}
        got = {"kc1": kc1, "ht1": ht1, "kc2": kc2, "ht2": ht2}
        if all(got[name] is not None for name in need):
            break
    used["current"] = cur
    used["window_sessions"] = t + 1 if used["window"] is None else used["window"]
    used["windows_tried"] = [t + 1 if w is None else w for w in sorted(tried, key=lambda x: (x is None, x or 0))]
    return used


def projected_zone(high, low, close, atr_series, t: int, rules: dict):
    """Document section 10: the most recent session among the last `lookback_sessions` (the evaluation session included) whose Close is
    above the highest High of the `base_sessions` sessions before it; B = that High, L = the lowest Low of those sessions, H = B - L,
    P = B + H, zone P +- 0.25 ATR14 of the breakout session (fixed for that setup). None when there is no such session or its ATR does
    not exist. Fibonacci is not applied."""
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
            return {"breakout_index": j, "B": b, "L": lo_, "H": h, "P": pp, "atr_at_breakout": a, "lo": pp - hw, "hi": pp + hw}
    return None
