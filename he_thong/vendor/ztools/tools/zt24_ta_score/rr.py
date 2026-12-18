"""ZT-24 reward / risk (document sections 9 and 10, scored by section 6).

E is the last Close. S is the lower edge of HT1 (HT2's when the HT1 break warning of section 8 fires and HT2 exists), the same for both
horizons. T for one month is the lower edge of KC1 (KC2's when a breakout above KC1 is supported and KC2 exists); T for three months is
the lower edge of KC2. A projected zone (section 10) stands in for a missing KC1, and for a missing KC2 when it lies at least 1 ATR above
KC1. Risk = max(E - S, 0.5 ATR) + the cost at the stop; reward = (T - E) - the cost at the target; the costs are 0 in the ruleset (the
document's version assumes no costs). No HT1: R:R score 0 and the ratio is null. No target: the ratio is null and the horizon has no
total (never 0).

`target_1m` / `target_3m` are the inputs of the 12-month technical price (ZT-27): null when the document says to leave the target empty,
with the reason in `target_*_reason` (codes below)."""
from __future__ import annotations

from decimal import Decimal

from .common import dec, fx


def projected_as_zone(p: dict, dates: list) -> dict:
    return {"lo": p["lo"], "hi": p["hi"], "touches": 0, "last": p["breakout_index"], "projected": True,
            "sources": [{"type": "projected", "breakout_date": dates[p["breakout_index"]], "B": p["B"], "L": p["L"], "H": p["H"], "P": p["P"]}]}


def effective_zones(sel: dict, proj: dict | None, dates: list, close: float, atr: float, rules: dict):
    """(kc1, kc2, info): the selected zones with the projected zone filled in where section 7.2 / 10 say so.
    The projected zone is usable when its lower edge is above the Close and above the current zone; as KC2 it also needs to lie at least
    `min_gap_to_kc1_atr` ATR above KC1's upper edge."""
    d = rules["data"]["compare_decimals"]
    r = lambda x: round(x, d)               # noqa: E731
    cur = sel["current"]
    valid = proj is not None and r(proj["lo"]) > r(close) and (cur is None or r(proj["lo"]) > r(cur["hi"]))
    kc1, kc2 = sel["kc1"], sel["kc2"]
    used = None
    if kc1 is None and valid:
        kc1, used = projected_as_zone(proj, dates), "kc1"
    elif kc2 is None and kc1 is not None and valid and r(proj["lo"]) >= r(kc1["hi"] + rules["projection"]["min_gap_to_kc1_atr"] * atr):
        kc2, used = projected_as_zone(proj, dates), "kc2"
    return kc1, kc2, {"projected_found": proj is not None, "projected_valid": bool(valid), "projected_used_as": used}


def band_points(bands: list, x: float, decimals: int) -> Decimal:
    for b in bands:
        if b["upper"] is None or fx(x, decimals) < b["upper"]:
            return dec(b["points"])
    return dec(bands[-1]["points"])


def targets_and_stop(close, atr, kc1, kc2, ht1, ht2, out: dict, rules: dict) -> dict:
    """Stop and the two targets with their reasons. Reason codes:
    stop: HT1_LOWER_EDGE | HT2_LOWER_EDGE_BREAK_WARNING | HT1_LOWER_EDGE_KEPT_NO_HT2 | NO_HT1 (null)
    target_1m: KC1_LOWER_EDGE | PROJECTED_ZONE_AS_KC1 | KC2_LOWER_EDGE_BREAKOUT_SUPPORTED | PROJECTED_ZONE_AS_KC2_BREAKOUT_SUPPORTED |
               KC1_LOWER_EDGE_KEPT_NO_KC2 | NO_KC1_NO_VALID_PROJECTED_ZONE (null)
    target_3m: KC2_LOWER_EDGE | PROJECTED_ZONE_AS_KC2 | KC1_LOWER_EDGE_NO_KC2 (ruleset target_3m_without_kc2 = kc1) |
               NO_KC2_NO_VALID_PROJECTED_ZONE (null)"""
    # stop
    if ht1 is None:
        stop, stop_reason = None, "NO_HT1"
    elif out["stop_moves_to_ht2"]:
        stop, stop_reason = ht2["lo"], "HT2_LOWER_EDGE_BREAK_WARNING"
    elif out["kind"] == "warns_ht1_break":
        stop, stop_reason = ht1["lo"], "HT1_LOWER_EDGE_KEPT_NO_HT2"
    else:
        stop, stop_reason = ht1["lo"], "HT1_LOWER_EDGE"
    # target, one month
    if kc1 is None:
        t1, t1_reason = None, "NO_KC1_NO_VALID_PROJECTED_ZONE"
    elif out["target_moves_to_kc2"]:
        t1 = kc2["lo"]
        t1_reason = "PROJECTED_ZONE_AS_KC2_BREAKOUT_SUPPORTED" if kc2["projected"] else "KC2_LOWER_EDGE_BREAKOUT_SUPPORTED"
    elif out["kind"] == "supports_kc1_break":
        t1, t1_reason = kc1["lo"], "KC1_LOWER_EDGE_KEPT_NO_KC2"
    else:
        t1, t1_reason = kc1["lo"], ("PROJECTED_ZONE_AS_KC1" if kc1["projected"] else "KC1_LOWER_EDGE")
    # target, three months
    if kc2 is not None:
        t3, t3_reason = kc2["lo"], ("PROJECTED_ZONE_AS_KC2" if kc2["projected"] else "KC2_LOWER_EDGE")
    elif rules["rr"]["target_3m_without_kc2"] == "kc1" and kc1 is not None:
        t3, t3_reason = kc1["lo"], "KC1_LOWER_EDGE_NO_KC2"
    else:
        t3, t3_reason = None, "NO_KC2_NO_VALID_PROJECTED_ZONE"
    return {"stop": stop, "stop_reason": stop_reason, "target_1m": t1, "target_1m_reason": t1_reason, "target_3m": t3, "target_3m_reason": t3_reason}


def ratio_and_score(close: float, atr: float, stop, target, rules: dict) -> dict:
    """R:R of one horizon. status: ok | no_support (no stop: score 0, ratio null) | missing_target (no target: ratio and score null)."""
    r = rules["rr"]
    d = rules["data"]["compare_decimals"]
    if target is None:
        return {"status": "missing_target", "ratio": None, "score": None, "reward": None, "risk": None}
    if stop is None:
        return {"status": "no_support", "ratio": None, "score": dec(rules["rr_score"]["no_support_points"]), "reward": None, "risk": None}
    min_risk = r["min_risk_atr"] * atr
    base_risk = close - stop
    risk = max(base_risk, min_risk) + r["costs"]["at_stop"]
    reward = (target - close) - r["costs"]["at_target"]
    ratio = reward / risk
    return {"status": "ok", "ratio": ratio, "score": band_points(rules["rr_score"]["bands"], ratio, d), "reward": reward, "risk": risk,
            "min_risk": min_risk, "min_risk_applied": base_risk < min_risk, "cost_at_target": r["costs"]["at_target"], "cost_at_stop": r["costs"]["at_stop"]}
