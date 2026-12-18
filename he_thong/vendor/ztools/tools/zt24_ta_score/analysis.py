"""ZT-24 analysis: the whole computation of the technical scoring document (sections 1 to 12, and the numbers of section 13's 5-session
comment) from validated series and a ruleset.
Returns the result document `ta_score.result@1` as a dict (data only: no presentation, no display text beyond the document's own labels
carried as data). Pure: no clock, no randomness, no file access."""
from __future__ import annotations

import math
from decimal import Decimal

from . import breakout as B
from . import f2 as F2
from . import indicators as I
from . import levels as LV
from . import rr as RR
from . import scoring as SC
from . import sessions as SS
from . import zones as Z
from .common import Refused, dec, fx
from .ruleset import ma_periods

SCHEMA = "ta_score.result@1"


def _need(value, what: str):
    if value is None:
        raise Refused("INDICATOR_UNDEFINED", [(what, "cannot be computed from the series (no move at all, or too few sessions)")])
    return value


def _zone_out(z: dict | None, close: float, label: str) -> dict | None:
    if z is None:
        return None
    role = "price_inside" if z["lo"] <= close <= z["hi"] else "resistance" if z["lo"] > close else "support"
    return {"lo": z["lo"], "hi": z["hi"], "centre": (z["lo"] + z["hi"]) / 2.0, "touches": z["touches"], "projected": bool(z["projected"]),
            "label_docx": label if z["projected"] else None, "role": role, "sources": z["sources"]}


def indicators_at(S, rules: dict) -> dict:
    """The raw indicator values at the last session (and the earlier values the document compares with)."""
    t = len(S) - 1
    close, high, low, vol = S.close, S.high, S.low, S.volume
    slope_n = rules["ma"]["slope_sessions"]
    ma = {}
    for n in ma_periods(rules):
        cur, prev = I.sma_at(close, n, t), I.sma_at(close, n, t - slope_n)
        ma[n] = {"value": _need(cur, f"MA{n}"), "prev": _need(prev, f"MA{n} {slope_n} sessions earlier")}
    atr_p = rules["indicators"]["atr_period"]
    atr_s = I.atr_series(high, low, close, atr_p)
    atr = _need(atr_s[t], f"ATR{atr_p}")
    if atr <= 0:
        raise Refused("INDICATOR_UNDEFINED", [(f"ATR{atr_p}", "is 0: every session has High = Low and no gap")])
    rsi_s = I.rsi_series(close, rules["rsi"]["period"])
    rsi = _need(rsi_s[t], f"RSI{rules['rsi']['period']}")
    m = rules["macd"]
    line, sig, hist = I.macd_series(close, m["fast"], m["slow"], m["signal"])
    lb = m["hist_lookback"]
    macd = {"line": _need(line[t], "MACD line"), "signal": _need(sig[t], "MACD signal"), "hist": _need(hist[t], "MACD histogram"),
            "hist_prev": _need(hist[t - lb], f"MACD histogram {lb} sessions earlier")}
    pdi, mdi = I.dmi_series(high, low, close, rules["breakout"]["dmi"]["period"])
    v = rules["volume"]
    ma_s, ma_l = I.sma_at(vol, v["short_ma"], t), I.sma_at(vol, v["long_ma"], t)
    if ma_s is None or ma_l is None or ma_l <= 0:
        raise Refused("INDICATOR_UNDEFINED", [(f"volume MA{v['long_ma']}", "is missing or 0")])
    return {"t": t, "ma": ma, "atr": atr, "atr_series": atr_s, "rsi": rsi, "macd": macd, "pdi": pdi, "mdi": mdi,
            "vol": {"ma_short": ma_s, "ma_long": ma_l, "v_rel": ma_s / ma_l}}


def _ma_out(ma: dict) -> dict:
    return {f"ma{n}": {"value": d["value"], "prev": d["prev"], "slope": SC.slope(d["value"], d["prev"])} for n, d in sorted(ma.items())}


def compute(L, rules: dict, ruleset_ref: dict) -> dict:
    S = L.series
    n = len(S)
    ind = indicators_at(S, rules)
    t, atr, ma = ind["t"], ind["atr"], ind["ma"]
    close, high, low, vol, dates = S.close, S.high, S.low, S.volume, S.dates
    dec_n = rules["data"]["compare_decimals"]
    E = close[t]

    # --- component scores that do not depend on the horizon
    rsi_pts = SC.rsi_score(rules, ind["rsi"])
    mc = SC.macd_score(rules, ind["macd"]["line"], ind["macd"]["signal"], ind["macd"]["hist"], ind["macd"]["hist_prev"])
    vs = SC.volume_score(rules, E, close[t - 1], high[t], low[t], ind["vol"]["v_rel"])
    mom = SC.momentum(rules, rsi_pts, mc["score"], ind["rsi"], mc["conditions"]["hist_rising"]["met"])

    # --- zones (section 7), projected zone (section 10)
    ma_now = {p: d["value"] for p, d in ma.items()}
    sel = Z.find_zones(dates, high, low, close, t, atr, ma_now, rules)
    proj = Z.projected_zone(high, low, close, ind["atr_series"], t, rules)
    kc1, kc2, pinfo = RR.effective_zones(sel, proj, dates, E, atr, rules)
    ht1, ht2 = sel["ht1"], sel["ht2"]

    # --- breakout support (section 8) and R:R (section 9)
    vt = B.votes(dates, high, low, close, vol, L.index, ind["pdi"], ind["mdi"], t, atr, rules)
    out = B.outcome(vt["total"], kc1, ht1, kc2, ht2, E, atr, L.ticker, rules)
    ts = RR.targets_and_stop(E, atr, kc1, kc2, ht1, ht2, out, rules)
    rr = {"1m": RR.ratio_and_score(E, atr, ts["stop"], ts["target_1m"], rules), "3m": RR.ratio_and_score(E, atr, ts["stop"], ts["target_3m"], rules)}

    # --- horizons: scores, totals (section 6), levels (section 11)
    cap = LV.trend_cap_applies(rules, E, ma)
    comp_max8 = rules["components"]["total"]["max_without_rr"]
    horizons = {}
    for h in ("1m", "3m"):
        mas = SC.ma_score(rules, h, E, ma)
        four = {"ma": mas["score"], "rsi": rsi_pts, "macd": mc["score"], "volume": vs["score"]}
        r = rr[h]
        sub = sum(four.values(), Decimal(0))
        doc = {"components": {"ma": float(four["ma"]), "rsi": float(four["rsi"]), "macd": float(four["macd"]), "volume": float(four["volume"]),
                              "rr": None if r["score"] is None else float(r["score"])},
               "ma_detail": {"periods": mas["periods"], "conditions": mas["conditions"]},
               "trend": SC.trend_label(rules, h, mas["score"], E, ma),
               "rr_status": r["status"]}
        if r["status"] == "missing_target":
            doc.update(total=None, total_max8=float(sub), insufficient_basis=True, insufficient_text_docx=rules["components"]["total"]["insufficient_text_docx"],
                       level_prelim=None, level=None, label_key=None, label_docx=None, label_prelim_key=None, label_prelim_docx=None,
                       min_conditions=None, downgrade_reason=None)
        else:
            total = sub + r["score"]
            cl = LV.classify(rules, total, four, ind["rsi"], ind["macd"]["line"], ind["macd"]["signal"], r["ratio"], r["status"], cap)
            doc.update(total=float(total), total_max8=None, insufficient_basis=False, insufficient_text_docx=None, **cl)
        horizons[h] = doc
    basis = rules["s4_basis"]
    s4 = horizons[basis]["total"]

    # --- the document
    current = sel["current"]
    zone_lists = {}
    for name in ("u1", "u2"):
        zone_lists[name] = [_zone_out(z, E, rules["projection"]["label_docx"]) for z in sel[name]]
    label = rules["projection"]["label_docx"]
    rr_doc = {
        "1m": rr["1m"]["ratio"], "3m": rr["3m"]["ratio"], "status_1m": rr["1m"]["status"], "status_3m": rr["3m"]["status"],
        "entry": E, "stop": ts["stop"], "stop_reason": ts["stop_reason"],
        "target_1m": ts["target_1m"], "target_1m_reason": ts["target_1m_reason"],
        "target_3m": ts["target_3m"], "target_3m_reason": ts["target_3m_reason"],
        "atr14": atr, "costs": {"at_target": rules["rr"]["costs"]["at_target"], "at_stop": rules["rr"]["costs"]["at_stop"]},
        "detail": {h: {k: v for k, v in rr[h].items() if k not in ("score", "status", "ratio")} for h in ("1m", "3m")},
        "ta_inputs_of": "ZT-27: target_1m and target_3m are the technical inputs of the 12-month price; null means the document leaves the target empty",
    }
    for h in ("1m", "3m"):
        rr_doc["detail"][h]["score"] = None if rr[h]["score"] is None else float(rr[h]["score"])
    ind_doc = {
        "close": E, "prev_close": close[t - 1], "ma": _ma_out(ma),
        "rsi14": ind["rsi"], "macd": ind["macd"], "atr14": atr,
        "dmi": {"plus_di": ind["pdi"][t], "minus_di": ind["mdi"][t],
                "difference": None if ind["pdi"][t] is None else ind["pdi"][t] - ind["mdi"][t]},
        "volume": {"ma_short": ind["vol"]["ma_short"], "ma_long": ind["vol"]["ma_long"], "v_rel": ind["vol"]["v_rel"], "row": vs["row"],
                   "price_move": vs["price_move"], "close_in_upper_third": vs["close_in_upper_third"]},
        "close_below_falling_ma50": bool(cap),
    }
    zones_doc = {"current": _zone_out(current, E, label), "kc1": _zone_out(kc1, E, label), "kc2": _zone_out(kc2, E, label),
                 "ht1": _zone_out(ht1, E, label), "ht2": _zone_out(ht2, E, label)}
    doc = {
        "schema": SCHEMA, "ticker": L.ticker, "as_of": L.as_of, "as_of_requested": L.as_of_requested,
        "ruleset": ruleset_ref,
        # one data source (owner decision 10/11): where each series was read; a flat note the other report2p tools pass on
        "data_source": {"one_source": True, "prices": L.source["prices"], "index": L.source["index"],
                        "adjusted_over_raw_at_as_of": None if L.price_scale is None else L.price_scale["adjusted_over_raw"]},
        "data": {"sessions_available": L.sessions_available, "sessions_used": n, "first_date": dates[0],
                 "price_columns": "close, high, low as supplied by the source (adjusted); open is not used",
                 "volume_basis": L.volume_basis, "index_sessions": None if L.index is None else len(L.index),
                 "rows_without_ohlc_skipped": L.rows_skipped, "price_scale": L.price_scale},
        "s4": s4, "s4_basis": basis,
        "horizons": horizons,
        "momentum": mom,
        "indicators": ind_doc,
        "zones": {**zones_doc,
                  "no_ht1": ht1 is None, "no_ht1_text_docx": rules["zones"]["no_ht1_text_docx"] if ht1 is None else None,
                  "window_sessions": sel["window_sessions"], "windows_tried": sel["windows_tried"],
                  "projected": None if proj is None else {**{k: proj[k] for k in ("B", "L", "H", "P", "lo", "hi", "atr_at_breakout")}, "breakout_date": dates[proj["breakout_index"]],
                                                         "valid": pinfo["projected_valid"], "used_as": pinfo["projected_used_as"], "label_docx": label,
                                                         "fibonacci_applied": False},
                  "family_short": zone_lists["u1"], "family_long": zone_lists["u2"]},
        "rr": rr_doc,
        "breakout": {"votes": vt["votes"], "total": vt["total"], "detail": vt["detail"], "missing": vt["missing"], "outcome": out["kind"],
                     "distance_atr": out["distance_atr"], "target_moves_to_kc2": out["target_moves_to_kc2"], "stop_moves_to_ht2": out["stop_moves_to_ht2"],
                     "note": out["note"], "note_key": out["note_key"]},
        # section 13, the numeric part (H1, K-ta_score-26): the last sessions and the comparison with the sessions before them
        "last_sessions": SS.last_sessions(S, rules),
        "notice_docx": rules["data"]["usage_notice_docx"],
    }
    # SPEC-04 (T09, PROVISIONAL): khối số của mẫu F2, chỉ khi bộ quy tắc có mục `f2` (0.3.0); bộ quy tắc 0.2.0 cho kết quả như cũ
    if "f2" in rules:
        doc["f2"] = F2.compute(S, L.index, L.volume_basis, zones_doc, rr_doc, {"kind": out["kind"], "total": vt["total"]}, atr, rules)
    return doc
