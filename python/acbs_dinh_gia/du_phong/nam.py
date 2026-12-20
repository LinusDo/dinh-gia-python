"""Từ chỉ số đã điều chỉnh và khuôn ngành, lập các giả định năm theo đúng thứ tự phụ thuộc."""

import math
from dataclasses import dataclass, field
import pandas as pd
from .du_lieu import config, shift_label, period_days, ThieuDuLieu
from .chi_so import BankMetrics, NonFinancialMetrics, RealEstateMetrics
from .bat_thuong import adjustments


@dataclass
class Value:
    values: tuple
    source: str = "history"
    basis: dict = field(default_factory=dict)


class Template:
    def __init__(self, family):
        self.metrics = {
            "bank": BankMetrics,
            "nonfinancial": NonFinancialMetrics,
            "real_estate": RealEstateMetrics,
        }[family]
        base = config("bank" if family == "bank" else "nonfinancial")
        # Bất động sản chỉ thay một số giả định năm và quý của nhóm phi tài chính.
        custom = config(family) if family == "real_estate" else {}
        self.specs = {**base["spec"], **custom.get("spec", {})}
        self.paths = base["paths"]
        self.one_off = base["one_off"]
        self.quarter = {"weighted_ema": False, "anchor": {}, "caps": {}, **base["quarter"], **custom.get("quarter", {})}


def multiplier(model, metrics, t):
    def predict(c, values):
        g = float(c["const"])
        for name, s in c["signals"].items():
            raw = values.get(name)
            lo, hi = s["clip"]
            x = 0.0 if pd.isna(raw) else min(max(float(raw), lo), hi)
            g += s["coef"] * x
        lo, hi = c["clip_growth"]
        g = min(max(g, lo), hi)
        return g if c["form"] == "ratio" else math.exp(g)

    ttm = metrics.ttm_revenue()
    step = 1 if metrics.annual else 4
    levels = [ttm.get(shift_label(t, -step)), ttm.get(t)]
    missing = pd.isna(levels[-1]) or levels[-1] <= 0
    names = {n for c in model["components"] for n in c["signals"]}
    signals = {} if missing else {n: metrics.series(n).get(t) for n in names}
    weights = model["weights"]
    x = sum(w * predict(c, signals) for w, c in zip(weights, model["components"])) / sum(weights)
    while True:
        yield x
        if not missing:
            levels.append(levels[-1] * x)
            prev = [v for v in levels[-3:] if pd.notna(v) and v > 0]
            values = (
                {"re_revenue_vs_mean3": math.log(levels[-1] / (sum(prev) / len(prev)))} if len(prev) == 3 else {}
            )
            x = predict(model["later"], values)


def ttm_signal(h, plan, rc):
    t = plan.q_origin
    m = RealEstateMetrics(h, t, False)
    level = m.ttm_revenue().get(t)
    if pd.isna(level) or level <= 0:
        return None
    factors = multiplier(rc, m, t)
    sales = m.c("ISA3").dropna().to_dict()
    vals = []
    for i, q in enumerate(plan.quarters):
        if i % 4 == 0:
            level *= next(factors)
        sales[q] = level * period_days(q) / 365.0
        prior = sales.get(shift_label(q, -4))
        vals.append(sales[q] / prior - 1 if prior is not None and prior > 0 else None)
    return vals


def cost(m, d, paths):
    n = paths["cost_structure_window_years"]
    exp = m.series(d["expense_metric"])
    rev = m.series("revenue_amount")
    levels = pd.concat({"exp": exp, "rev": rev}, axis=1)
    diff = (levels - levels.shift(1)).dropna().iloc[-n:]
    denom = (diff.rev**2).sum()
    if len(diff) >= paths["cost_structure_min_obs"] and denom > 0:
        rate = float((diff.exp * diff.rev).sum() / denom)
        last = levels.dropna().iloc[-1]
        fixed = float(last.exp) - rate * float(last.rev)
        if rate >= 0 and fixed >= 0:
            return fixed if d["part"] == "fixed" else rate
    ratios = m.series(d["ratio_metric"]).iloc[-n:].dropna()
    return 0.0 if d["part"] == "fixed" else float(ratios.median()) if len(ratios) else None


def history_values(m, d, paths, origin, n, out):
    stat = d["stat"]
    if stat == "signal_growth":
        factors = multiplier(d, m, origin)
        return tuple(next(factors) - 1 for _ in range(n))
    if stat == "wavg_decay":
        num, den = m.pair(d["metric"])
        ok = num.notna() & den.notna() & (den > 0)
        size = d["window_years"]
        cn, cd = num[ok].iloc[-size:], den[ok].iloc[-size:]
        if cd.empty:
            return (None,) * n
        latest, anchor = float(cn.iloc[-1] / cd.iloc[-1]), float(cn.sum() / cd.sum())
        return tuple(anchor + (latest - anchor) * d["decay"] ** i for i in range(1, n + 1))
    s = m.series(d["metric"]).loc[:origin]
    if stat in ("latest", "mean", "median", "max", "min"):
        sample = (s if stat == "latest" else s.iloc[-d.get("window_years", 3) :]).dropna()
        if sample.empty:
            return (None,) * n
        return (float(sample.iloc[-1] if stat == "latest" else getattr(sample, stat)()),) * n
    sample = s.iloc[-paths["anchor_window_years"] :].dropna()
    if sample.empty:
        return (None,) * n
    span = paths["ema_span_years"]

    def ema(x):
        return float(x.ewm(span=span, adjust=True).mean().iloc[-1])

    start = float(sample.iloc[-1]) if len(sample) < span else ema(sample)
    if stat == "converge":
        ref = d.get("anchor", {}).get("assumption")
        anchor = out[ref].values[0] if ref and out[ref].values[0] is not None else start
        start = float(sample.iloc[-1])
        if "floor" in d:
            start, anchor = max(start, d["floor"]), max(anchor, d["floor"])
        steps = d.get("fade_years", paths["fade_years"])
    elif stat == "ema_decay":
        anchor, steps = d["target"], d["target_year"] - 1
    elif stat == "ema_cap_by":
        return tuple(min(start, x) if x is not None else start for x in out[d["cap_by"]].values)
    elif stat == "ema_rolling" and len(sample) >= span:
        chain = list(sample.astype(float))
        for _ in range(n):
            chain.append(ema(pd.Series(chain[-len(sample) :])))
        return tuple(chain[-n:])
    elif stat in ("ema", "ema_rolling"):
        return (min(start, d.get("cap", start)),) * n
    else:
        raise ValueError(f"Thống kê năm không hợp lệ {stat}")
    return tuple(start + (anchor - start) * min(1.0, i / steps) if steps else anchor for i in range(n))


def annual(h, tpl, plan, items):
    m = tpl.metrics(h, h.origin, True, adjustments(items, True))
    out = {}
    n = len(plan.years)
    refs = {d.get("anchor", {}).get("assumption") for d in tpl.specs.values()} | {
        d.get("cap_by") for d in tpl.specs.values()
    }
    for aid in sorted(tpl.specs, key=lambda k: k not in refs):
        d = tpl.specs[aid]
        if d["type"] == "explicit":
            v = Value((float(d["value"]),) * n, "policy")
        elif d["type"] == "cost_structure":
            v = Value((cost(m, d, tpl.paths),) * n)
        else:
            v = Value(history_values(m, d, tpl.paths, h.origin, n, out))
            if v.values[0] is None and "if_no_history" in d:
                v = Value((float(d["if_no_history"]["value"]),) * n, "policy")
        if not d.get("optional") and None in v.values:
            raise ThieuDuLieu(aid)
        out[aid] = v
    return {k: out[k] for k in tpl.specs}
