"""Từ báo cáo đã chốt và chính sách cổ tức, tính bảng L1 v2.7.8 theo năm và quý cho một mã."""

import statistics
from decimal import Decimal
from .du_lieu import History, ThieuDuLieu, config
from .nam import Template, Value, annual
from .bat_thuong import detect
from .quy import make_plan, quarter_defaults
from .bang import BILLION, dividends, tables, grid, edge


def route(com_type, icb):
    kind = str(com_type).strip().upper()
    code = str(icb).strip()
    if not code.isdigit() or len(code) > 4:
        return None
    code = code.zfill(4)
    if kind == "CT" and code in ("8633", "8637"):
        return "real_estate"
    if not code.startswith("86"):
        return {"CT": "nonfinancial", "NH": "bank"}.get(kind)


def scope_break(df, c):
    cols = [x for x in df.columns if x.endswith(" A")]
    if not {"npat", "npat_minority", "pbt", "jv_associates"} <= set(df.index):
        return None

    def share(a, b):
        return [
            None
            if df.loc[b, x] != df.loc[b, x] or df.loc[b, x] <= 0 or df.loc[a, x] != df.loc[a, x]
            else float(df.loc[a, x] / df.loc[b, x])
            for x in cols
        ]

    mi, jv = share("npat_minority", "npat"), share("jv_associates", "pbt")
    for k in range(max(c["min_before"], len(cols) - c["max_after"]), len(cols)):
        for v, test in (
            (mi, lambda m, x: m >= c["minority_min_share"] and x <= m * c["minority_ratio"]),
            (jv, lambda m, x: x >= c["jv_min_share"] and x >= max(m, 0.01) * c["jv_ratio"]),
        ):
            before, after = v[:k], v[k:]
            if None in after or sum(x is not None for x in before) < c["min_before"]:
                continue
            m = statistics.median(x for x in before if x is not None)
            if all(test(m, x) for x in after):
                return cols[k][:-2]
    return None


def rebase_overrides(doc: dict, first: str) -> dict:
    q, y = doc["quarterly"], doc["annual"]
    qs = [i for i, c in enumerate(q["columns"]) if c.endswith(" A") and c[:-2] >= first]
    fc = [c for c in y["columns"] if c.endswith(" F")]
    now = {
        r["line_id"]: sum(Decimal(r["values"][i]) for i in qs)
        for r in q["rows"]
        if all(r["values"][i] is not None for i in qs)
    }
    run = {
        r["line_id"]: Decimal(r["values"][y["columns"].index(fc[0])])
        for r in y["rows"]
        if r["values"][y["columns"].index(fc[0])] is not None
    }

    def shape(v: dict, yearly) -> dict:
        rev = v["net_revenue"]
        return {
            "gross_margin": v["gross_profit"] / rev,
            "selling_expense_ratio": -v["selling_expense"] / rev,
            "selling_fixed_cost": Decimal(0),
            "admin_expense_ratio": -v["admin_expense"] / rev,
            "admin_fixed_cost": Decimal(0),
            "other_financial_expense_ratio": -v["other_financial_expense"] / rev,
            "minority_share": max(Decimal(0), v["npat_minority"] / v["npat"]),
            "effective_tax_rate": -v["income_tax"] / v["pbt"],
            "jv_associates_run_rate": v["jv_associates"] * yearly * BILLION,
            "financial_income_run_rate": v["financial_income"] * yearly * BILLION,
        }

    a, b = shape(run, Decimal(1)), shape(now, Decimal(4) / len(qs))
    return {k: {c[:4]: round(float(a[k] if i == 0 else b[k]), 10) for i, c in enumerate(fc)} for k in a}


def forecast(folder, ma, requested, years, policy):
    # VIC chạy trực tiếp trên số hợp nhất. Chính sách xét thay đổi phạm vi vẫn theo ngành yêu cầu.
    settings = config(requested)
    family = settings.get("ticker_family", {}).get(ma, requested)
    tpl = Template(family)
    h = History(folder, ma, family)
    plan = make_plan(h, h.origin, years)
    if plan.quarters:
        h.opening(h.origin)  # Kiểm tra cả bảng cân đối năm trước khi lấy số dư quý.
    items = detect(h, tpl.one_off)
    defaults = annual(h, tpl, plan, items)
    quarterly = quarter_defaults(h, plan, tpl, defaults, items) if plan.quarters else {}
    amounts = dividends(policy, plan)

    def run(params):
        ys, qs, publishable, loss = tables(h, plan, tpl, params, quarterly, amounts, family == "bank")
        return dict(annual=grid(h, ys), quarterly=grid(h, qs), publishable=publishable, loss=loss), qs

    doc, qs = run(defaults)
    first = scope_break(qs, settings["scope"]) if "scope" in settings else None
    if first:
        resolved = defaults.copy()
        for k, values in rebase_overrides(doc, first).items():
            lo, hi = tpl.specs[k]["range"]
            changed = []
            for y, old in zip(plan.years, defaults[k].values):
                x = values[y]
                if (lo is not None and x < lo) or (hi is not None and x > hi):
                    raise ThieuDuLieu(k)
                if old is None or abs(x - old) > 1e-12 * max(1.0, abs(old)):
                    changed.append(y)
            resolved[k] = Value(tuple(values[y] for y in plan.years), "rebase", dict(override_years=changed))
        doc, _ = run(resolved)
    return dict(
        **doc,
        ticker=ma,
        family=family,
        last=h.periods_by("Q")[-1],
        dividends=list(amounts),
        rebased=bool(first),
        one_offs=[[line, q, edge(x)] for line, _, q, x in items],
    )
