"""ZT-24 ruleset: load, validate (schema + the few relations a schema cannot state), hash."""
from __future__ import annotations

import hashlib
import json
import pathlib

from decimal import Decimal

from .common import Refused, dec

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_PATH = HERE / "ruleset" / "ta_score.ruleset@0.2.0.json"
SCHEMA_PATH = HERE / "schemas" / "ta_score.ruleset@1.json"


def ma_periods(rules: dict) -> list[int]:
    """Every MA period the tool needs: the two horizons' sets, the zone families and the trend-cap MA."""
    ps = set()
    for h in rules["ma"]["horizons"].values():
        ps |= {h["fast"], h["slow"], h["ref"]}
    ps |= set(rules["zones"]["ma_sets"]["short"]) | set(rules["zones"]["ma_sets"]["long"]) | {rules["levels"]["trend_cap"]["ma"]}
    return sorted(ps)


def _relations(r: dict) -> list[tuple[str, str]]:
    bad = []
    for name, bands in (("rsi.bands", r["rsi"]["bands"]), ("rr_score.bands", r["rr_score"]["bands"])):
        ups = [b["upper"] for b in bands]
        if ups[-1] is not None or any(u is None for u in ups[:-1]) or ups[:-1] != sorted(ups[:-1]):
            bad.append((name, "upper bounds must ascend and the last band must be open (upper null)"))
    w = r["zones"]["windows"]
    if w[-1] is not None or any(x is None for x in w[:-1]) or w[:-1] != sorted(set(w[:-1])):
        bad.append(("zones.windows", "windows must ascend and end with null (all stored sessions)"))
    if r["breakout"]["structure"]["window"] != 2 * r["breakout"]["structure"]["half"]:
        bad.append(("breakout.structure", "window must be twice the half"))
    need = max(ma_periods(r)) + r["ma"]["slope_sessions"]
    if need > r["data"]["min_sessions"]:
        bad.append(("data.min_sessions", f"{r['data']['min_sessions']} sessions cannot give the longest MA ({max(ma_periods(r))}) and its slope ({need} needed)"))
    if r["data"]["max_sessions"] < r["data"]["min_sessions"]:
        bad.append(("data.max_sessions", "below min_sessions"))
    ls = r["last_sessions"]
    if ls["sessions"] + ls["previous_sessions"] + 1 > r["data"]["min_sessions"]:
        bad.append(("last_sessions", f"{r['data']['min_sessions']} sessions cannot give the last {ls['sessions']} and the {ls['previous_sessions']} before them"))
    if ls["ma_periods"] and max(ls["ma_periods"]) + ls["sessions"] - 1 > r["data"]["min_sessions"]:
        bad.append(("last_sessions.ma_periods", f"{r['data']['min_sessions']} sessions cannot give MA{max(ls['ma_periods'])} on each of the last {ls['sessions']} sessions"))
    levels = [x["level"] for x in r["levels"]["prelim"]]
    mins = [x["min_total"] for x in r["levels"]["prelim"]]
    if levels != sorted(levels, reverse=True) or mins != sorted(mins, reverse=True) or mins[-1] != 0:
        bad.append(("levels.prelim", "rows must run from the highest level down with falling lower bounds, the last one 0"))
    for k in r["levels"]["hurdles"]:
        if not any(x["level"] == int(k) for x in r["levels"]["prelim"]):
            bad.append((f"levels.hurdles.{k}", "no such level in levels.prelim"))
    if r["levels"]["trend_cap"]["level"] not in levels or r["levels"]["fallback_level"] not in levels:
        bad.append(("levels", "trend_cap.level and fallback_level must be levels of levels.prelim"))
    # section 1 of the document: each table adds up to (or reaches) its component's maximum, and the components to the total
    c = r["components"]
    reach = {"ma": sum((dec(v) for k, v in r["ma"]["points"].items() if k != "_src"), Decimal(0)),
             "macd": sum((dec(v) for k, v in r["macd"]["points"].items() if k != "_src"), Decimal(0)),
             "rsi": max(dec(b["points"]) for b in r["rsi"]["bands"]),
             "volume": max(dec(x["points"]) for x in r["volume"]["rows"]),
             "rr": max(dec(b["points"]) for b in r["rr_score"]["bands"])}
    for name, top in reach.items():
        if top != dec(c[name]["max"]):
            bad.append((f"components.{name}.max", f"is {c[name]['max']}, but the points of its table reach {top}"))
    total = sum((dec(c[name]["max"]) for name in reach), Decimal(0))
    if total != dec(c["total"]["max"]):
        bad.append(("components.total.max", f"is {c['total']['max']}, but the five components add up to {total}"))
    if dec(c["total"]["max"]) - dec(c["rr"]["max"]) != dec(c["total"]["max_without_rr"]):
        bad.append(("components.total.max_without_rr", "must be the total maximum less the R:R maximum"))
    six = Decimal("0.000001")                                # a share such as 29.292929...% cannot be written exactly: compared at 6 decimals
    for name in reach:
        if dec(c["total"]["max"]) > 0 and (dec(c[name]["max"]) * dec(c["total"]["weight_pct"]) / dec(c["total"]["max"])).quantize(six) != dec(c[name]["weight_pct"]).quantize(six):
            bad.append((f"components.{name}.weight_pct", "is not this component's share of the total maximum"))
    return bad


def load(path=None):
    """→ (ruleset dict, raw bytes, sha256). Refused RULESET_INVALID when the file is unreadable, not JSON, breaks the schema or a relation."""
    p = pathlib.Path(path) if path else DEFAULT_PATH
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise Refused("RULESET_INVALID", [("ruleset", f"cannot read {p.name}: {type(e).__name__}")])
    try:
        rules = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("RULESET_INVALID", [("ruleset", "not JSON")])
    import jsonschema
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(rules), key=lambda e: [str(x) for x in e.absolute_path])
    if errs:
        raise Refused("RULESET_INVALID", [("ruleset/" + "/".join(str(x) for x in e.absolute_path), e.message[:200]) for e in errs[:20]])
    rel = _relations(rules)
    from .f2 import check as f2_check                        # mục `f2` (SPEC-04, bộ quy tắc 0.3.0): kiểm bằng code, lược đồ không nêu
    rel += f2_check(rules)
    if rel:
        raise Refused("RULESET_INVALID", [("ruleset/" + f, why) for f, why in rel])
    return rules, raw, hashlib.sha256(raw).hexdigest()
