"""ZT-24 levels (document section 11): the preliminary level from the total, the minimum conditions for the upper levels, the cap when
the Close is under a falling MA50. Returns data only: level numbers, label keys, the document's label text as data (`label_docx`), the
failed conditions, and the downgrade reasons as keys with their parameters. How a sentence is shown is the presenting team's."""
from __future__ import annotations

from decimal import Decimal

from .common import dec, fx


def trend_cap_applies(rules: dict, close: float, ma: dict) -> bool:
    """Section 11: "Close < MA50 đang dốc xuống" — the Close is under the cap's MA (strictly) and that MA is lower than `slope_sessions`
    sessions earlier (strictly; equal is flat). `ma` maps a period to {"value", "prev"}. The same MA for both horizons, as written."""
    m = ma[rules["levels"]["trend_cap"]["ma"]]
    return close < m["value"] and m["value"] < m["prev"]


def prelim_level(total: Decimal, rules: dict) -> dict:
    """The row of the section 11 table whose lower bound the total reaches (rows from the highest bound down)."""
    rows = sorted(rules["levels"]["prelim"], key=lambda r: dec(r["min_total"]), reverse=True)
    for r in rows:
        if total >= dec(r["min_total"]):
            return r
    return rows[-1]


def conditions(h: dict, total: Decimal, comps: dict, rsi: float, macd_line: float, macd_signal: float, rr_ratio, decimals: int) -> list[dict]:
    """The minimum-condition rows of one hurdle: {id, value, op, threshold, met}. `comps` holds Decimal points (ma, volume)."""
    above_signal = fx(macd_line, decimals) > fx(macd_signal, decimals)
    above_zero = fx(macd_line, decimals) > 0
    macd_met = above_signal and (above_zero if h["macd"] == "above_signal_and_zero" else True)
    return [
        {"id": "total", "value": float(total), "op": ">=", "threshold": h["total_min"], "met": total >= dec(h["total_min"])},
        {"id": "ma", "value": float(comps["ma"]), "op": ">=", "threshold": h["ma_min"], "met": comps["ma"] >= dec(h["ma_min"])},
        {"id": "rsi", "value": rsi, "op": ">=", "threshold": h["rsi_min"], "met": fx(rsi, decimals) >= h["rsi_min"]},
        {"id": "macd", "value": {"line": macd_line, "signal": macd_signal}, "op": h["macd"], "threshold": None, "met": macd_met},
        {"id": "volume", "value": float(comps["volume"]), "op": ">=", "threshold": h["volume_min"], "met": comps["volume"] >= dec(h["volume_min"])},
        {"id": "rr", "value": rr_ratio, "op": ">=", "threshold": h["rr_min"], "met": rr_ratio is not None and fx(rr_ratio, decimals) >= h["rr_min"]},
    ]


def classify(rules: dict, total: Decimal, comps: dict, rsi: float, macd_line: float, macd_signal: float, rr_ratio, rr_status: str,
             capped_by_trend: bool) -> dict:
    """Levels of one horizon (total is not None here). → {level_prelim, level, label_key, label_docx, conditions, downgrade}."""
    L = rules["levels"]
    decimals = rules["data"]["compare_decimals"]
    pre = prelim_level(total, rules)
    table = {int(k): conditions(h, total, comps, rsi, macd_line, macd_signal, rr_ratio, decimals) for k, h in L["hurdles"].items()}
    cands = sorted((k for k in table if k <= pre["level"]), reverse=True)           # "check level 5, then level 4"
    level = None
    for k in cands:
        if all(c["met"] for c in table[k]):
            level = k
            break
    if level is None:
        level = min(pre["level"], L["fallback_level"])                               # not even level 4: the ceiling is 3
    before_cap = level
    if capped_by_trend:
        level = min(level, L["trend_cap"]["level"])
    row = next(r for r in L["prelim"] if r["level"] == level)
    reasons = []
    if before_cap < pre["level"]:
        blocked = min((k for k in table if k > before_cap and k <= pre["level"]), default=None)        # the hurdle that was not passed
        for c in table[blocked] if blocked else []:
            if c["met"] or c["id"] == "total":
                continue
            if c["id"] == "rr":
                key = "no_support_structure" if rr_status == "no_support" else "reward_risk_too_low"
                params = {} if rr_status == "no_support" else {"rr": rr_ratio}
            else:
                key = next(k for k, v in L["reasons"].items() if v["condition"] == c["id"])
                params = {}
            reasons.append({"key": key, "condition": c["id"], "params": params})
    cap = {"applied": level < before_cap, "key": "close_below_falling_ma50", "level": L["trend_cap"]["level"]} if capped_by_trend else None
    downgrade = None
    if level < pre["level"]:
        downgrade = {"from_level": pre["level"], "from_label_key": pre["label_key"], "from_label_docx": pre["label_docx"], "to_level": level,
                     "reasons": reasons, "cap": cap if (cap and cap["applied"]) else None}
    return {"level_prelim": pre["level"], "level": level, "label_key": row["label_key"], "label_docx": row["label_docx"],
            "label_prelim_key": pre["label_key"], "label_prelim_docx": pre["label_docx"], "min_conditions": {str(k): v for k, v in sorted(table.items(), reverse=True)},
            "downgrade_reason": downgrade}
