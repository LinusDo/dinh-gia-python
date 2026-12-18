"""ZT-24 component scores (document sections 2 to 5) and the two label keys (trend, momentum). Points are exact decimals."""
from __future__ import annotations

from decimal import Decimal

from .common import Refused, dec, fx
from .rr import band_points


def slope(cur: float, prev: float) -> str:
    """Section 2: up when the MA is higher than `slope_sessions` sessions earlier, down when lower, flat when equal."""
    return "up" if cur > prev else "down" if cur < prev else "flat"


def ma_score(rules: dict, horizon: str, close: float, ma: dict) -> dict:
    """`ma` maps a period to {"value", "prev"}. → {"score", "conditions": {id: {"met", "points"}}, "fast", "slow", "ref"}."""
    h = rules["ma"]["horizons"][horizon]
    pts = rules["ma"]["points"]
    f, s, r = ma[h["fast"]], ma[h["slow"]], ma[h["ref"]]
    met = {
        "close_over_fast": close > f["value"],
        "fast_over_slow": f["value"] > s["value"],
        "slopes_up": slope(f["value"], f["prev"]) == "up" and slope(s["value"], s["prev"]) == "up",
        "close_over_ref": close > r["value"],
    }
    total = sum((dec(pts[k]) for k, ok in met.items() if ok), Decimal(0))
    return {"score": total, "periods": {"fast": h["fast"], "slow": h["slow"], "ref": h["ref"]},
            "conditions": {k: {"met": ok, "points": float(dec(pts[k]) if ok else Decimal(0)), "max_points": pts[k]} for k, ok in met.items()}}


def trend_label(rules: dict, horizon: str, score: Decimal, close: float, ma: dict) -> dict:
    """Section 2: up when the MA score >= up_min; down when it is <= down_max or the Close is under the long MA (the slow one: MA50 for one
    month, MA100 for three) and that MA is falling; flat otherwise. The up test comes first, as in the document (the two cannot hold together
    with the document's points)."""
    t = rules["ma"]["trend"]
    slow = ma[rules["ma"]["horizons"][horizon]["slow"]]
    if score >= dec(t["up_min"]):
        key = "up"
    elif score <= dec(t["down_max"]) or (close < slow["value"] and slope(slow["value"], slow["prev"]) == "down"):
        key = "down"
    else:
        key = "flat"
    return {"key": key, "label_docx": t["labels"][key]}


def rsi_score(rules: dict, rsi: float) -> Decimal:
    return band_points(rules["rsi"]["bands"], rsi, rules["data"]["compare_decimals"])


def macd_score(rules: dict, line: float, signal: float, hist: float, hist_prev: float) -> dict:
    d = rules["data"]["compare_decimals"]
    pts = rules["macd"]["points"]
    met = {"line_above_signal": fx(line, d) > fx(signal, d), "line_above_zero": fx(line, d) > 0, "hist_rising": fx(hist, d) > fx(hist_prev, d)}
    total = sum((dec(pts[k]) for k, ok in met.items() if ok), Decimal(0))
    return {"score": total, "conditions": {k: {"met": ok, "points": float(dec(pts[k]) if ok else Decimal(0)), "max_points": pts[k]} for k, ok in met.items()}}


def momentum(rules: dict, rsi_pts: Decimal, macd_pts: Decimal, rsi: float, hist_rising: bool) -> dict:
    """Section 4: label from the RSI + MACD points; note keys: improving / weakening from the histogram, overheated from the RSI."""
    m = rules["momentum"]
    s = rsi_pts + macd_pts
    key = "positive" if s >= dec(m["positive_min"]) else "neutral" if s >= dec(m["neutral_min"]) else "negative"
    notes = ["improving" if hist_rising else "weakening"]
    if fx(rsi, rules["data"]["compare_decimals"]) >= m["overheated_rsi_min"]:
        notes.append("overheated")
    return {"score": float(s), "key": key, "label_docx": m["labels"][key], "note_keys": notes, "notes_docx": [m["notes"][n] for n in notes]}


def price_move(close: float, prev_close: float) -> str:
    return "up" if close > prev_close else "down" if close < prev_close else "flat"


def volume_score(rules: dict, close: float, prev_close: float, high: float, low: float, v_rel: float) -> dict:
    """Section 5: one row of the table, the first that fits (rows are in the document's order; the second row is "not the first")."""
    v = rules["volume"]
    d = rules["data"]["compare_decimals"]
    move = price_move(close, prev_close)
    tt = v["top_third"]
    top_third = high > low and fx(tt["denominator"] * (close - low) - tt["numerator"] * (high - low), d) >= 0
    vr = fx(v_rel, d)
    for row in v["rows"]:
        if row["price"] != move:
            continue
        if row["v_min"] is not None and not vr >= row["v_min"]:
            continue
        if row["v_max"] is not None and not vr < row["v_max"]:
            continue
        if row["top_third"] and not top_third:
            continue
        return {"score": dec(row["points"]), "row": row["id"], "price_move": move, "v_rel": v_rel, "close_in_upper_third": top_third}
    raise Refused("RULESET_INVALID", [("volume.rows", f"no row of the volume table fits price {move}, V {v_rel}")])      # the schema cannot prove the rows cover every case
