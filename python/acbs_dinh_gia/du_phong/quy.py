"""Từ lịch công bố và giả định năm, lập lịch dự phóng và tính các tham số từng quý."""

from dataclasses import dataclass, field
import pandas as pd
import numpy as np
from .du_lieu import fiscal_year, shift_label, year_quarters, year_days, period_days
from .nam import Value, ttm_signal
from .bat_thuong import adjustments

HISTORY_QUARTERS = 40
DEFAULT_SPAN = 8


@dataclass
class Plan:
    origin: str
    years: list[str]
    q_origin: str | None = None
    quarters: list[str] = field(default_factory=list)
    q_years: list[str] = field(default_factory=list)
    annual: list[str] = field(default_factory=list)
    actual: dict = field(default_factory=dict)

    @property
    def periods(self) -> list[str]:
        return self.quarters + self.annual

    def year_index(self, label: str) -> int:
        return fiscal_year(label) - int(self.origin) - 1


def make_plan(h, origin: str, horizon: int) -> Plan:
    years = [str(int(origin) + i) for i in range(1, horizon + 1)]
    out = Plan(origin, years, annual=list(years))
    qs = list(h.periods_by("Q"))
    if not qs:
        return out
    last = qs[-1]
    if last < f"{origin}Q4":
        return out
    end_year = min(fiscal_year(last) + 1, int(years[-1]))
    quarters, q = [], shift_label(last, 1)
    while fiscal_year(q) <= end_year:
        quarters.append(q)
        q = shift_label(q, 1)
    if not quarters:
        return out
    q_years = sorted({str(fiscal_year(x)) for x in quarters})
    have = set(qs)
    actual = {}
    for y in q_years:
        done = [x for x in year_quarters(y) if x <= last]
        if any(x not in have for x in done):
            return out
        actual[y] = done
    if int(q_years[0]) != int(origin) + 1:
        return out
    first = [q for q in quarters if fiscal_year(q) == int(q_years[0])]
    miss = [shift_label(q, -4) for q in first if shift_label(q, -4) not in have]
    if miss:
        return out
    return Plan(origin, years, last, quarters, q_years, [y for y in years if int(y) > int(q_years[-1])], actual)


def anchor_weight(plan: Plan, cfg: dict, period: str) -> float:
    an = cfg.get("anchor") or {}
    if not an.get("assumptions") or not plan.quarters:
        return 0.0
    base = float(an.get("weight", 0.0))
    decay = list(an.get("year_decay", [1.0]))
    y0 = fiscal_year(plan.quarters[0])
    k = fiscal_year(period) - y0
    if k <= 0:
        if an.get("weight_by", "remaining") == "horizon" and period in plan.quarters:
            return base * min(plan.quarters.index(period) + 1, 4) / 4.0
        remaining = sum(1 for q in plan.quarters if fiscal_year(q) == y0)
        return base * remaining / 4.0
    return base * float(decay[min(k, len(decay) - 1)])


def _anchor_quarters(plan: Plan, cfg: dict, out: dict, hist: dict) -> None:
    an = cfg.get("anchor") or {}
    for aid, kind in (an.get("assumptions") or {}).items():
        av = out.get(aid)
        if av is None or not av.values:
            continue
        series = hist.get(aid)
        vals = list(av.values)
        done: dict[str, float] = {}
        for i, q in enumerate(plan.quarters):
            x, w = vals[i], anchor_weight(plan, cfg, q)
            ref = None
            if kind == "zero":
                ref = 0.0
            else:
                mp = shift_label(q, -4)
                if mp in done:
                    ref = done[mp]
                elif series is not None and mp in series.index and pd.notna(series[mp]):
                    ref = float(series[mp])
                    den = hist.get(f"{aid}__den")
                    if an.get("den_weighted") and den is not None and mp in den.index and pd.notna(den[mp]):
                        recent = den.loc[: plan.q_origin].dropna().iloc[-4:]
                        if len(recent) and recent.abs().mean() > 0:
                            w = w * min(1.0, abs(float(den[mp])) / float(recent.abs().mean()))
            if x is not None and ref is not None and w > 0:
                x = (1 - w) * x + w * ref
            vals[i] = x
            if x is not None:
                done[q] = x

        av.values = tuple(vals)


def _split(value, q):
    return None if value is None else value * period_days(q) / year_days(fiscal_year(q))


def _ema(values: list[float], span: float) -> float:
    return float(pd.Series(values, dtype="float64").ewm(span=span, adjust=True).mean().iloc[-1])


def _ttm_usable(den_sum: float, e: float, spec) -> bool:
    lo, hi = spec["range"]
    return den_sum > 0 and np.isfinite(e) and (lo is None or e >= lo) and (hi is None or e <= hi)


def _recurring_amount(qm, plan: Plan, st: dict, av: Value, yearly: list) -> Value:
    num, den = qm.pair(st["pair"])
    win = int(st.get("window", 8))
    hist = pd.DataFrame({"x": num.loc[: plan.q_origin], "pbt": den.loc[: plan.q_origin]}).dropna().iloc[-win:]
    n_pos = int((hist["x"] > 0).sum())
    tot, tot_pbt = float(hist["x"].sum()), float(hist["pbt"].sum())
    share = tot / tot_pbt if tot_pbt > 0 else None
    ok = (
        len(hist) == win
        and n_pos >= int(st.get("min_positive", 6))
        and share is not None
        and share >= float(st.get("min_share", 0.10))
    )
    if not ok:
        vals = tuple(_split(v, q) for v, q in zip(yearly, plan.quarters))
        return Value(vals, av.source)
    k, cap_k = int(st.get("level_quarters", 2)), float(st.get("max_to_avg4", 1.5))
    run = float(hist["x"].iloc[-k:].mean())
    avg4 = float(hist["x"].iloc[-4:].mean())
    level = min(run, cap_k * avg4) if avg4 > 0 else run
    return Value((level,) * len(plan.quarters), "history", dict(quarterly="quarter_only", recurring=True))


def quarter_defaults(h, plan, tpl, annual, items):
    cfg = tpl.quarter
    lam, span = cfg["lambda"], cfg["ema_span_quarters"]
    qm = tpl.metrics(h, plan.q_origin, False, adjustments(items, False))
    days = qm.q["days"]
    out, hist = {}, {}
    for aid, d in tpl.specs.items():
        av = annual[aid]
        yearly = [av.values[plan.year_index(q)] for q in plan.quarters]
        st = cfg["quarter_stats"].get(aid, {})
        if st.get("stat") == "recurring_mean":
            out[aid] = _recurring_amount(tpl.metrics(h, plan.q_origin, False), plan, st, av, yearly)
            continue
        if d["unit"] == "VND":
            out[aid] = Value(tuple(_split(v, q) for v, q in zip(yearly, plan.quarters)), av.source)
            continue
        series = pair = None
        if aid not in cfg["annual_only"]:
            if d.get("type") == "history":
                series = qm.series(d["metric"])
                if st.get("pair"):
                    pair = qm.pair(st["pair"])
                elif cfg["weighted_ema"] or st.get("stat") == "ttm_momentum":
                    pair = qm.pair(d["metric"])
            elif d.get("type") == "cost_structure" and d.get("part") == "variable":
                fixed_id = next(
                    (
                        k
                        for k, x in tpl.specs.items()
                        if x.get("type") == "cost_structure"
                        and x.get("part") == "fixed"
                        and x.get("expense_metric") == d["expense_metric"]
                    ),
                    None,
                )
                fixed = annual[fixed_id].values[0] if fixed_id in annual else None
                if fixed is not None:
                    exp = qm.series(d["expense_metric"])
                    rev = qm.series("revenue_amount")
                    series = (exp - fixed * days / 365.0) / rev.where(rev > 0)
                    if cfg["weighted_ema"]:
                        pair = (exp - fixed * days / 365.0, rev.where(rev > 0))
        if series is not None:
            hist[aid] = ((pair[0] / pair[1]) if pair is not None else series).replace([np.inf, -np.inf], np.nan)
            if pair is not None:
                hist[f"{aid}__den"] = pair[1]
        if series is None:
            out[aid] = Value(tuple(yearly), av.source)
            continue
        stat = st.get("stat", "ema")
        if pair is not None:
            num, den = pair
            ok = (
                num.loc[: plan.q_origin].notna()
                & den.loc[: plan.q_origin].notna()
                & (den.loc[: plan.q_origin] != 0)
            )
            idx = list(num.loc[: plan.q_origin][ok].index)[-HISTORY_QUARTERS:]
            cn, cd = [float(num[i]) for i in idx], [float(den[i]) for i in idx]
            chain = [a / b for a, b in zip(cn, cd)]
        else:
            valid = series.loc[: plan.q_origin].iloc[-HISTORY_QUARTERS:].dropna()
            chain = [float(x) for x in valid]
            age = st.get("max_age_quarters")
            if age is not None and len(valid) and valid.index[-1] < shift_label(plan.q_origin, -int(age)):
                chain = []
        win = int(st.get("window", 4))
        short = 0 < len(chain) < (span if stat == "ema" else win)
        lam_a = 1.0 if aid in cfg["quarter_only"] else float(st.get("lambda", lam))
        vals = []
        for y in yearly:
            if not chain:
                e = None
            elif short:
                e = chain[-1]
            elif stat == "ttm_momentum" and pair is not None:
                ttm = sum(cn[-win:]) / sum(cd[-win:])
                if st.get("momentum_by_den"):
                    e = ttm + float(st.get("phi", 0.25)) * (cn[-1] - ttm * cd[-1]) / (sum(cd[-win:]) / win)
                else:
                    e = ttm + float(st.get("phi", 0.25)) * (chain[-1] - ttm)
                if st.get("range_fallback") and not _ttm_usable(sum(cd[-win:]), e, d):
                    e = None
            elif stat == "mean":
                e = float(pd.Series(chain[-win:]).mean())
            elif stat == "wmean":
                c = chain[-win:]
                e = sum((i + 1) * v for i, v in enumerate(c)) / sum(range(1, len(c) + 1))
            elif pair is not None:
                e = _ema(cn, span) / _ema(cd, span)
            else:
                e = _ema(chain, span)
            if e is None:
                x = y
            elif y is None:
                x = e if lam_a == 1.0 else None
            else:
                x = lam_a * e + (1 - lam_a) * y
            vals.append(x)
            if x is not None:
                # Nối cả số dự phóng vào chuỗi, kể cả lợi suất và chi phí vốn ngân hàng.
                chain.append(x)
                if pair is not None:
                    d_bar = (sum(cd[-win:]) / len(cd[-win:])) if stat == "ttm_momentum" else _ema(cd, span)
                    cn.append(x * d_bar)
                    cd.append(d_bar)
        out[aid] = Value(tuple(vals), av.source, dict(quarterly="quarter_only" if lam_a == 1.0 else "blend"))
    rc = cfg.get("revenue_components")
    if rc:
        aid = rc["assumption"]
        signal = rc.get("builder") == "ttm_signal"
        rev = ttm_signal(h, plan, tpl.specs[aid]) if signal else revenue_components(h, plan, rc, annual[aid])
        if rev is not None:
            vals = tuple(b if v is None else v for v, b in zip(rev, out[aid].values))
            out[aid] = Value(vals, "history", dict(quarterly="ttm_signal" if signal else "revenue_components"))
    _anchor_quarters(plan, cfg, out, hist)
    for k, ref in cfg["caps"].items():
        out[k].values = tuple(
            x if x is None or r is None else min(x, r) for x, r in zip(out[k].values, out[ref].values)
        )
    return out


def seasonal_shares(
    rev: pd.Series,
    last: str,
    span_years: float = 5,
    window_years: int = 10,
) -> dict:
    years = sorted({q[:4] for q in rev.index if q <= last})
    rows = {}
    for y in years:
        qs = year_quarters(y)
        if all(q in rev.index and pd.notna(rev[q]) and rev[q] > 0 and q <= last for q in qs):
            tot = sum(float(rev[q]) for q in qs)
            rows[y] = [float(rev[q]) / tot for q in qs]
    rows = dict(list(rows.items())[-window_years:])
    if not rows:
        d = [period_days(f"2025Q{i}") for i in range(1, 5)]
        return {i + 1: d[i] / sum(d) for i in range(4)}
    df = pd.DataFrame(rows).T
    sh = {i + 1: float(df[i].ewm(span=span_years, adjust=True).mean().iloc[-1]) for i in range(4)}
    tot = sum(sh.values())
    return {k: v / tot for k, v in sh.items()}


def revenue_components(h, plan: Plan, rc: dict, annual_av: Value) -> list | None:
    code = rc.get("code", "ISA3")
    flows = h.flows("IS")
    if code not in flows.columns:
        return None
    R = {k: float(v) for k, v in flows[code].loc[: plan.q_origin].items() if pd.notna(v)}
    hist = [q for q in R if q <= plan.q_origin]
    n = int(rc.get("level_quarters", 2))
    if len(hist) < n + 4 or any(shift_label(plan.q_origin, -i) not in R for i in range(max(n, 4))):
        return None
    w = rc.get("weights", {})
    wq, wy, wa = float(w.get("qoq", 0.5)), float(w.get("yoy", 0.15)), float(w.get("year", 0.35))
    span = float(rc.get("ema_span_quarters", DEFAULT_SPAN))
    cap_m = rc.get("max_to_avg4")
    S = seasonal_shares(
        pd.Series(R),
        plan.q_origin,
        float(rc.get("seasonal_span_years", 5)),
        int(rc.get("seasonal_window_years", 10)),
    )
    alpha = rc["seasonal_shrink"]
    S = {k: 0.25 + alpha * (v - 0.25) for k, v in S.items()}

    def sq(q):
        return S[int(q[-1])]

    chain = []
    for q in hist[-HISTORY_QUARTERS:]:
        mp = shift_label(q, -4)
        if mp in R and R[mp] > 0 and R[q] > 0:
            chain.append(R[q] / R[mp] - 1)
    vals = []
    for q in plan.quarters:
        g = annual_av.values[plan.year_index(q)]
        mp, prev = shift_label(q, -4), shift_label(q, -1)
        if g is None or g <= -1 or mp not in R or prev not in R or R[mp] <= 0:
            vals.append(None)
            continue
        last = [shift_label(q, -k) for k in range(1, n + 1)]
        l_run = sum(R[x] / sq(x) for x in last) / n
        d = 4 - (n + 1) / 2
        base = l_run / (1 + g) ** (d / 4) * sq(q)
        if base <= 0:
            vals.append(None)
            continue
        e = (chain[-1] if 0 < len(chain) < span else _ema(chain, span)) if chain else g
        qoq = R[prev] * S[int(q[-1])] / S[(int(q[-1]) - 2) % 4 + 1] * (1 + g) ** 0.25
        yoy = base * (1 + e)
        year = base * (1 + g)
        r = wq * qoq + wy * yoy + wa * year
        last4 = [R.get(shift_label(q, -k)) for k in range(1, 5)]
        cap = None
        if cap_m and all(x is not None for x in last4) and sum(last4) > 0:
            cap = cap_m * sum(last4) / 4 * 4 * sq(q)
        capped = cap is not None and r > cap
        if capped:
            r = cap
        R[q] = r
        chain.append(r / base - 1)
        x = r / R[mp] - 1
        vals.append(x)
    return vals
