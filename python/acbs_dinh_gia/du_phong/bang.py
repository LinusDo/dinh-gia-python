"""Ghép quý thực tế với dự phóng, tổng hợp năm và trả hai bảng chỉ tiêu theo đơn vị tỷ đồng."""

import math
from decimal import Decimal, ROUND_HALF_EVEN
import pandas as pd
from .du_lieu import year_quarters, TOL, ThieuDuLieu
from .noi_ky import apply_handoff, apply_targets, cash_dividend_schedule, period_arrays
from .tinh_ky import compute

BILLION = Decimal(10) ** 9
LAST = {
    "total_assets",
    "total_resources",
    "balance_residual",
    "total_debt",
    "cash_close",
    "ppe_and_cip",
    "gross_cost",
    "retained_earnings_available",
    "deposits_before_cap",
    "ldr_cap_uplift",
    "liquidity_surplus",
    "interbank_floor",
    "interbank_cap",
    "auto_interbank_borrowing",
}
CHECK_BANK = (
    "cash",
    "sbv_deposits",
    "gross_loans",
    "investment_securities",
    "other_assets",
    "customer_deposits",
    "valuable_papers",
    "other_liabilities",
)
CHECK_COMPANY = (
    "trade_receivables",
    "inventories",
    "trade_payables",
    "prepayments_to_suppliers",
    "advances_from_customers",
    "fixed_assets",
    "cip",
    "st_borrowings",
    "lt_borrowings",
    "bonus_welfare_fund",
)


def edge(x):
    if not math.isfinite(x):
        return None
    d = (Decimal(repr(float(x))) / BILLION).quantize(Decimal(".000001"), rounding=ROUND_HALF_EVEN)
    return format(abs(d) if d.is_zero() else d, "f")


def dividends(policy, plan):
    result = {}
    if policy:
        for y in plan.years:
            dps = policy["plans"].get(y, policy["paid_dps"])
            if dps is None:
                continue
            qs = plan.actual.get(y)
            end = f"{y}-{('03-31', '06-30', '09-30', '12-31')[int(qs[-1][-1]) - 1]}" if qs else ""
            paid = sum(e["dps"] for e in policy["events"] if f"{y}-01-01" <= e["ex"] <= end)
            result[y] = max(0.0, dps - paid) * policy["shares"]
            if policy["shares"] < 1 or not math.isfinite(result[y]):
                raise ThieuDuLieu("Cổ tức không hợp lệ")
    return result


def aggregate(q, bs, ytd=False):
    last = LAST | (
        {"pre_financing_cash"} if ytd else {"min_cash_level", "auto_outstanding", "debt_cap", "funding_gap"}
    )
    out = {}
    for k, row in q.iterrows():
        if k in bs or k in last:
            out[k] = row.iloc[-1]
        elif k == "cash_open":
            out[k] = row.iloc[0] if ytd or not row.notna().any() else row.dropna().iloc[0]
        elif k in ("avg_loans", "avg_iea", "avg_ibl"):
            out[k] = row.mean()
        elif k == "funding_gap":
            out[k] = row.max()
        else:
            out[k] = row.sum(min_count=1)
    if not ytd and "pre_financing_cash" in out:
        out["pre_financing_cash"] = out["cash_open"] + out["cfo"] + out["cfi"]
    return pd.Series(out)


def tables(h, plan, tpl, resolved, qdefaults, amounts, is_bank):
    if plan.quarters:
        a, qvals = period_arrays(plan, tpl, resolved, qdefaults)
    else:
        a = {k: list(v.values) for k, v in resolved.items()}
    a["fixed_cash_dividend"] = cash_dividend_schedule(plan, amounts)
    values = compute(h, plan, a, is_bank)
    if plan.quarters:
        qs = [q for q in h.periods_by("Q") if q[:4] >= plan.origin and q <= plan.q_origin]
        hist = h.history("Q", qs, values.index)

        def combined():
            return pd.concat([hist, values[plan.quarters]], axis=1)

        for _ in range(2):
            if not apply_targets(plan, tpl, resolved, qvals, a, combined()):
                break
            values = compute(h, plan, a, is_bank)
        if apply_handoff(plan, tpl, resolved, qvals, qdefaults, a, combined()):
            values = compute(h, plan, a, is_bank)
        table = combined()
        annual = pd.DataFrame({y: aggregate(table[year_quarters(y)], h.bs) for y in plan.q_years})
        annual = pd.concat([annual, values[plan.annual]], axis=1)
    else:
        annual = values
    checks = CHECK_BANK if is_bank else CHECK_COMPANY
    if (values.loc["balance_residual"].abs() > TOL).any() or (values.loc[list(checks)] < -TOL).any().any():
        raise ThieuDuLieu("Số dư âm hoặc lệch bảng cân đối")
    gap = values.loc["funding_gap"]
    material = gap > TOL
    if not is_bank:
        material &= gap / values.loc["total_assets"].abs().clip(lower=1.0) > 0.10
    past = [y for y in h.periods_by("Y") if int(y) >= int(plan.origin) - 4]
    years = h.history("Y", past, h.lines)
    if h.ytd:
        years[f"{3 * len(h.ytd)}T{plan.years[0]}"] = aggregate(h.history("Q", h.ytd, h.lines), h.bs, True)
    quarters = h.history("Q", h.periods_by("Q")[-8:], h.lines)

    def join(actual, future):
        return pd.concat([actual.add_suffix(" A"), future.reindex(h.lines).add_suffix(" F")], axis=1)

    loss = (
        (values.loc["npat"] < 0).any()
        or quarters.loc["npat_parent"].iloc[-1] <= 0
        or (annual.loc["npat_parent"].iloc[:3] <= 0).any()
    )
    return join(years, annual), join(quarters, values[plan.quarters]), not material.any(), bool(loss)


def grid(h, df):
    rows = []
    for k, series in df.iterrows():
        if k.startswith("unclassified_") and series.fillna(0).abs().sum() == 0:
            continue
        st, label, unit, _ = h.lines[k]
        rows.append(dict(line_id=k, label=label, unit=unit, statement=st, values=[edge(x) for x in series]))
    return dict(columns=list(df), rows=rows)
