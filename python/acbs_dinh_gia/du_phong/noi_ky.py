"""Phân bổ mục tiêu năm cho quý còn lại và nối kết quả bốn quý vào các năm kế tiếp."""

import pandas as pd
import numpy as np
from .du_lieu import fiscal_year, year_quarters, year_days, period_days
from .nam import Value
from .quy import Plan, anchor_weight, _split


def period_arrays(plan, tpl, resolved, qdefaults):
    cfg = tpl.quarter
    a, qvals = {}, {}
    for aid, av in resolved.items():
        ann = [av.values[plan.year_index(y)] for y in plan.annual]
        if av.source == "rebase":
            q = []
            for label, base in zip(plan.quarters, qdefaults[aid].values):
                v = av.values[plan.year_index(label)]
                changed = label[:4] in av.basis["override_years"]
                if tpl.specs[aid]["unit"] == "VND":
                    days = sum(period_days(x) for x in plan.quarters if x[:4] == label[:4])
                    v = v * period_days(label) / days if changed else _split(v, label)
                elif not changed and base is not None:
                    v = base
                q.append(v)
            qvals[aid] = Value(tuple(q), av.source)
        else:
            qvals[aid] = qdefaults[aid]
            if aid in cfg["quarter_only"] and qvals[aid].values and qvals[aid].values[-1] is not None:
                ann = [qvals[aid].values[-1]] * len(plan.annual)
            kind = (cfg["anchor"].get("assumptions") or {}).get(aid)
            if kind and plan.annual:
                last4 = [v for v in qvals[aid].values[-4:] if v is not None]
                prev = 0.0 if kind == "zero" else (sum(last4) / len(last4) if last4 else None)
                for j, y in enumerate(plan.annual):
                    w = anchor_weight(plan, cfg, y)
                    if prev is not None and ann[j] is not None and w > 0:
                        ann[j] = (1 - w) * ann[j] + w * prev
                    if kind != "zero" and ann[j] is not None:
                        prev = ann[j]
        a[aid] = list(qvals[aid].values) + ann
    return a, qvals


def cash_dividend_schedule(plan: Plan, amounts: dict[str, float]) -> list[float | None]:
    totals = {y: sum(period_days(q) for q in plan.quarters if q[:4] == y) for y in plan.q_years}
    quarters = [
        amounts[q[:4]] * period_days(q) / totals[q[:4]] if q[:4] in amounts else None for q in plan.quarters
    ]
    return quarters + [amounts.get(y) for y in plan.annual]


def _signed(expr: str) -> tuple[int, str]:
    return (-1, expr[1:]) if expr.startswith("-") else (1, expr)


def apply_targets(
    plan: Plan, tpl, resolved: dict, qvals: dict, a: dict, quarter_table: pd.DataFrame
) -> list[str]:
    cfg = tpl.quarter
    notes = []
    nq = len(plan.quarters)
    for aid, av in resolved.items():
        if av.source != "rebase" or aid not in cfg["targets"]:
            continue
        t = cfg["targets"][aid]
        vals = list(qvals[aid].values)
        changed = False
        oy = av.basis["override_years"]
        for y in plan.q_years:
            T = av.values[plan.year_index(y)]
            if T is None or (oy is not None and y not in oy):
                continue
            rem = [q for q in plan.quarters if str(fiscal_year(q)) == y]
            done = plan.actual.get(y, [])
            idx = [plan.quarters.index(q) for q in rem]
            try:
                new = _solve(t, T, y, rem, done, quarter_table, resolved, plan, vals)
            except (KeyError, ZeroDivisionError, TypeError, ValueError):
                new = None
            if new is None:
                continue
            for i, x in zip(idx, new):
                vals[i] = x
            changed = True
        if changed:
            qvals[aid] = Value(tuple(vals), av.source)
            a[aid][:nq] = vals
            notes.append(aid)
    return notes


HANDOFF_BASIS = ("blend", "quarter_only", "revenue_components")


def handoff_weight(j: int, hold_years: int, fade_years: int) -> float:
    if j <= hold_years:
        return 1.0
    return max(0.0, 1.0 - (j - hold_years) / float(fade_years)) if fade_years > 0 else 0.0


def fixed_quarters(t: dict, resolved: dict, plan: Plan, y: str) -> pd.Series:
    allq = year_quarters(y)
    if not t.get("fixed"):
        return pd.Series(0.0, index=allq)
    fv = resolved[t["fixed"]].values[plan.year_index(y)] or 0.0
    gid, idx, out = t.get("fixed_growth"), 1.0, {}
    for q in plan.quarters:
        if q > allq[-1]:
            break
        g = (resolved[gid].values[plan.year_index(q)] or 0.0) if gid in resolved else 0.0
        idx *= (1 + g) ** 0.25
        if q in allq:
            out[q] = idx
    return pd.Series({q: fv * period_days(q) / year_days(y) * out.get(q, 1.0) for q in allq})


def handoff_level(
    tpl, table: pd.DataFrame, y: str, aid: str, resolved: dict, q_values: tuple, plan: Plan
) -> float | None:
    cfg = tpl.quarter
    ho = cfg.get("handoff") or {}
    last4 = [v for v in q_values[-4:] if v is not None]
    mean4 = sum(last4) / 4.0 if len(last4) == 4 else None
    allq = year_quarters(y)
    prior = f"{int(y) - 1}Q4"
    t = cfg["targets"].get(aid)
    stock = (ho.get("stock_growth") or {}).get(aid)
    try:
        if stock:
            a0, a1 = float(table.loc[stock, prior]), float(table.loc[stock, f"{y}Q4"])
            return a1 / a0 - 1.0 if a0 > 0 else None
        if t is None:
            return mean4
        kind = t["kind"]
        if kind == "rate":
            ((base_kind, _),) = t["base"].items()
            if base_kind != "flow":
                return mean4
            num = float(_line(table, t["num"], allq).sum())
            fixed = float(fixed_quarters(t, resolved, plan, y).sum())
            base = _base(t["base"], y, table)
            return (num - fixed) / base if base else None
        if kind == "run_rate":
            return float(_line(table, t["line"], allq).sum()) * 365.0 / year_days(y)
        if kind == "amount":
            return float(_line(table, t["line"], allq).sum())
        if kind == "days":
            fy = float(_line(table, t["flow"], allq).sum())
            return float(table.loc[t["balance"], f"{y}Q4"]) / fy * 365.0 if fy else None
        if kind == "flow_growth":
            sg, line = _signed(t["line"])
            cur = float((sg * table.loc[line, allq].astype(float)).sum())
            last = float((sg * table.loc[line, year_quarters(prior[:4])].astype(float)).sum())
            return cur / last - 1.0 if last > 0 else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    return mean4


def apply_handoff(
    plan: Plan, tpl, resolved: dict, qvals: dict, qdefaults: dict, a: dict, table: pd.DataFrame
) -> bool:
    cfg = tpl.quarter
    ho = cfg.get("handoff") or {}
    if not ho or not plan.annual or not plan.quarters:
        return False
    hold, fade = int(ho.get("hold_years", 1)), int(ho.get("fade_years", 0))
    y = str(fiscal_year(plan.quarters[-1]))
    nq = len(plan.quarters)
    changed = False
    for aid, av in resolved.items():
        qa = qvals.get(aid)
        recurring = bool(qa is not None and qa.basis.get("recurring")) and av.source != "rebase"
        if (
            aid not in qdefaults
            or aid not in a
            or qa is None
            or (av.source != "history" and not recurring)
            or aid in cfg["quarter_only"]
            or aid in cfg["annual_only"]
            or qa.basis.get("quarterly") not in HANDOFF_BASIS
        ):
            continue
        level = handoff_level(tpl, table, y, aid, resolved, qa.values, plan)
        spec = tpl.specs.get(aid)
        lo, hi = spec["range"]
        if (
            level is None
            or not np.isfinite(level)
            or (lo is not None and level < lo)
            or (hi is not None and level > hi)
        ):
            last4 = [v for v in qa.values[-4:] if v is not None]
            level = sum(last4) / 4.0 if len(last4) == 4 else None
        if level is None:
            continue
        for j, yy in enumerate(plan.annual, 1):
            k = plan.year_index(yy)
            d = av.values[k]
            if d is None:
                continue
            w = handoff_weight(j, hold, fade)
            x = w * level + (1.0 - w) * d
            a[aid][nq + j - 1] = x
            changed = True
    return changed


def _line(table: pd.DataFrame, expr: str, cols) -> pd.Series:
    sg, line = _signed(expr)
    return sg * table.loc[line, list(cols)].astype(float)


def _solve(
    t: dict,
    T: float,
    y: str,
    rem: list[str],
    done: list[str],
    table: pd.DataFrame,
    resolved: dict,
    plan: Plan,
    vals: list,
) -> list[float] | None:
    kind = t["kind"]
    allq = year_quarters(y)
    if kind == "rate":
        x0 = [vals[plan.quarters.index(q)] for q in rem]
        if any(x is None or abs(x) < 1e-12 for x in x0):
            return None
        num = _line(table, t["num"], allq)
        fixed_q = fixed_quarters(t, resolved, plan, y)
        base = _base(t["base"], y, table)
        n_act = float(num[done].sum()) if done else 0.0
        units = [(float(num[q]) - fixed_q[q]) / x for q, x in zip(rem, x0)]
        u = sum(units)
        if abs(u) < 1e-9:
            return None
        c = (T * base + float(fixed_q.sum()) - n_act - float(fixed_q[rem].sum())) / u
        return [c] * len(rem)
    if kind == "run_rate":
        sg, line = _signed(t["line"])
        ytd = float((sg * table.loc[line, done].astype(float)).sum()) if done else 0.0
        tot = sum(period_days(q) for q in rem)
        return [(T * year_days(y) / 365.0 - ytd) * 365.0 / tot] * len(rem)
    return None


def _base(spec: dict, y: str, table: pd.DataFrame) -> float:
    return float(table.loc[spec["flow"], year_quarters(y)].astype(float).sum().sum())
