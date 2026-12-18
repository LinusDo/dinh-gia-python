"""ZT-24 breakout support (document section 8): five votes (+1, -1 or 0: the ruleset's `breakout.vote_values`) and the outcome. Not scored;
it chooses the target and the stop. Missing data votes 0 and says why. All windows are the last N sessions up to and including the
evaluation session `t`."""
from __future__ import annotations

import math

from .common import fx


def _v(rules: dict, up: bool, down: bool) -> int:
    """The vote of one signal: `support` when its +1 condition holds, `against` when its -1 condition holds, else `none`."""
    vv = rules["breakout"]["vote_values"]
    return vv["support"] if up else vv["against"] if down else vv["none"]


def _vote_structure(high, low, t, atr, rules, dec):
    s = rules["breakout"]["structure"]
    w, half = s["window"], s["half"]
    if t - w + 1 < 0:
        return _v(rules, False, False), {"missing": "history shorter than the window"}
    first, second = range(t - w + 1, t - half + 1), range(t - half + 1, t + 1)
    low1, low2 = min(low[i] for i in first), min(low[i] for i in second)
    high1, high2 = max(high[i] for i in first), max(high[i] for i in second)
    tol = s["atr_tolerance"] * atr
    up = fx(low2 - (low1 + tol), dec) > 0 and fx(high2 - (high1 - tol), dec) >= 0
    down = fx(high2 - (high1 - tol), dec) < 0 and fx(low2 - (low1 + tol), dec) <= 0
    return _v(rules, up, down), {"low_first_half": low1, "low_second_half": low2, "high_first_half": high1, "high_second_half": high2, "tolerance": tol}


def _vote_net_volume(close, volume, t, rules, dec):
    s = rules["breakout"]["net_volume"]
    w = s["window"]
    if t - w < 0:
        return _v(rules, False, False), {"missing": "history shorter than the window"}
    vols = [volume[i] for i in range(t - w + 1, t + 1)]
    if any(v is None for v in vols):
        return _v(rules, False, False), {"missing": "volume missing in the window"}
    up = math.fsum(volume[i] for i in range(t - w + 1, t + 1) if close[i] > close[i - 1])
    down = math.fsum(volume[i] for i in range(t - w + 1, t + 1) if close[i] < close[i - 1])
    total = math.fsum(vols)
    if total <= 0:
        return _v(rules, False, False), {"missing": "total volume of the window is 0"}
    ratio = (up - down) / total
    r = fx(ratio, dec)
    return _v(rules, r >= s["threshold"], r <= -s["threshold"]), {"ratio": ratio, "up_volume": up, "down_volume": down, "total_volume": total}


def _vote_relative_strength(close, dates, index, t, rules, dec):
    s = rules["breakout"]["relative_strength"]
    w = s["window"]
    if index is None:
        return _v(rules, False, False), {"missing": "no index file"}
    if t - w < 0:
        return _v(rules, False, False), {"missing": "history shorter than the window"}
    d1, d0 = dates[t], dates[t - w]
    i1, i0 = index.get(d1), index.get(d0)
    if i1 is None or i0 is None:
        return _v(rules, False, False), {"missing": f"index close missing on {d1 if i1 is None else d0}"}
    rs = (close[t] / close[t - w] - 1.0) - (i1 / i0 - 1.0)
    r = fx(rs, dec)
    return _v(rules, r >= s["threshold"], r <= -s["threshold"]), {"stock_return": close[t] / close[t - w] - 1.0, "index_return": i1 / i0 - 1.0, "relative_strength": rs}


def _vote_dmi(pdi, mdi, t, rules, dec):
    s = rules["breakout"]["dmi"]
    if pdi[t] is None or mdi[t] is None:
        return _v(rules, False, False), {"missing": "DMI undefined"}
    diff = pdi[t] - mdi[t]
    r = fx(diff, dec)
    return _v(rules, r >= s["threshold"], r <= -s["threshold"]), {"plus_di": pdi[t], "minus_di": mdi[t], "difference": diff}


def _vote_clv(high, low, close, t, rules, dec):
    s = rules["breakout"]["clv"]
    w = s["window"]
    hi, lo = s["high"], s["low"]
    n_hi = n_lo = n_undefined = 0
    for i in range(t - w + 1, t + 1):
        rng = high[i] - low[i]
        if rng <= 0:
            n_undefined += 1                                  # CLV is undefined when High = Low: the session counts for neither side
            continue
        if fx(hi["denominator"] * (close[i] - low[i]) - hi["numerator"] * rng, dec) >= 0:
            n_hi += 1
        if fx(lo["denominator"] * (close[i] - low[i]) - lo["numerator"] * rng, dec) <= 0:
            n_lo += 1
    vote = _v(rules, n_hi >= s["min_sessions"], n_lo >= s["min_sessions"])
    return vote, {"sessions_high": n_hi, "sessions_low": n_lo, "sessions_undefined": n_undefined}


def votes(dates, high, low, close, volume, index, pdi, mdi, t: int, atr: float, rules: dict) -> dict:
    """→ {"votes": {name: -1|0|1}, "total", "detail": {name: {...}}, "missing": [name: why]} (the vote sizes are `breakout.vote_values`)."""
    dec = rules["data"]["compare_decimals"]
    parts = {
        "structure": _vote_structure(high, low, t, atr, rules, dec),
        "net_volume": _vote_net_volume(close, volume, t, rules, dec),
        "relative_strength": _vote_relative_strength(close, dates, index, t, rules, dec),
        "dmi": _vote_dmi(pdi, mdi, t, rules, dec),
        "clv": _vote_clv(high, low, close, t, rules, dec),
    }
    v = {k: p[0] for k, p in parts.items()}
    return {"votes": v, "total": sum(v.values()), "detail": {k: p[1] for k, p in parts.items()},
            "missing": [f"{k}: {p[1]['missing']}" for k, p in parts.items() if "missing" in p[1]]}


def outcome(total: int, kc1, ht1, kc2, ht2, close: float, atr: float, ticker: str, rules: dict) -> dict:
    """Section 8, second table. `kc1` / `kc2` are the effective zones (a projected zone included), `ht1` / `ht2` the selected ones.
    → {"kind": "supports_kc1_break" | "warns_ht1_break" | "none", "distance_atr", "target_moves_to_kc2", "stop_moves_to_ht2", "note"}."""
    dec = rules["data"]["compare_decimals"]
    o = rules["breakout"]["outcome"]
    t = o["texts"]
    out = {"kind": "none", "distance_atr": None, "target_moves_to_kc2": False, "stop_moves_to_ht2": False, "note": None, "note_key": None}
    if total >= o["votes_min"] and kc1 is not None:
        d = (kc1["lo"] - close) / atr
        out["distance_atr"] = d
        if fx(d, dec) <= o["distance_atr_max"]:
            out["kind"] = "supports_kc1_break"
            if kc2 is not None:
                out.update(target_moves_to_kc2=True, note=t["support_kc1_docx"].replace("{Mã}", ticker), note_key="support_kc1_target_kc2")
            else:
                out.update(note=(t["support_kc1_prefix"] + t["tail_no_kc2"]).replace("{Mã}", ticker), note_key="support_kc1_no_kc2_keep_kc1")
    elif total <= -o["votes_min"] and ht1 is not None:
        d = (close - ht1["hi"]) / atr
        out["distance_atr"] = d
        if fx(d, dec) <= o["distance_atr_max"]:
            out["kind"] = "warns_ht1_break"
            if ht2 is not None:
                out.update(stop_moves_to_ht2=True, note=t["warn_ht1_docx"].replace("{Mã}", ticker), note_key="warn_ht1_stop_ht2")
            else:
                out.update(note=(t["warn_ht1_prefix"] + t["tail_no_ht2"]).replace("{Mã}", ticker), note_key="warn_ht1_no_ht2_keep_ht1")
    return out
