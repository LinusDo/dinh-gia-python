"""Dùng số dư đầu kỳ và giả định từng kỳ để tính lợi nhuận, dòng tiền và bảng cân đối cuối kỳ."""

import pandas as pd
from .du_lieu import shift_label, matching_prior, period_days, year_quarters, ThieuDuLieu


def equity(at, v, bal, new, state):
    v["income_tax"] = -at["effective_tax_rate"] * v["pbt"] if v["pbt"] > 0 else 0.0
    v["npat"] = v["pbt"] + v["income_tax"]
    v["npat_minority"] = at["minority_share"] * v["npat"]
    parent = v["npat_parent"] = v["npat"] - v["npat_minority"]
    fixed = at["fixed_cash_dividend"]
    div = -fixed if fixed is not None else -at["cash_dividend_payout"] * max(0.0, parent)
    issue = at["share_issue_proceeds"]
    v["retained_earnings_available"] = state["retained_earnings"] + parent
    state["retained_earnings"] = v["retained_earnings_available"] + div
    v.update(welfare_appropriation=0.0, dividends_paid=div, share_issue=issue)
    new["equity_parent"] = bal["equity_parent"] + parent + issue + div
    new["minority_interest"] = bal["minority_interest"] + v["npat_minority"]


def bank(p, at, bal, new, state, bs):
    days = period_days(p)
    end = len(p) == 4 or p.endswith("Q4")
    prior = state["balances"].get(matching_prior(p))
    if prior is None:
        raise ThieuDuLieu(f"Thiếu số dư cùng kỳ {p}")

    # Vá 03b chỉ đổi gốc tính dư nợ và tiền gửi trong phần chạy theo quý.
    def growth(line, rate):
        if len(p) == 4:
            return prior[line] * (1 + rate) ** 1.0
        if rate < -1:
            raise ThieuDuLieu(line)
        return bal[line] * (1 + rate) ** 0.25

    new["gross_loans"] = growth("gross_loans", at["loan_growth"])
    v = {"avg_loans": (bal["gross_loans"] + new["gross_loans"]) / 2}
    deposits = growth("customer_deposits", at["deposit_growth"])
    cap, r = at["max_ldr"], at["valuable_papers_ratio"]
    entrusted = new.get("entrusted_funds") or 0.0
    need = max(0.0, (new["gross_loans"] / cap - entrusted) / (1 + r)) if cap and cap > 0 and end else 0.0
    v["deposits_before_cap"] = deposits
    v["ldr_cap_uplift"] = max(0.0, need - deposits)
    new["customer_deposits"] = deposits + v["ldr_cap_uplift"]
    new["valuable_papers"] = r * new["customer_deposits"]
    new["sbv_deposits"] = at["sbv_reserve_ratio"] * (new["customer_deposits"] + new["valuable_papers"])
    new["cash"] = at["cash_to_deposits"] * new["customer_deposits"]
    new["investment_securities"] = prior["investment_securities"] * (1 + at["inv_securities_growth"])
    v["provision_expense"] = -at["credit_cost"] * new["gross_loans"] * days / 365
    new["loan_loss_reserve"] = bal["loan_loss_reserve"]
    v["implied_write_off"] = -bal["loan_loss_reserve"] - v["provision_expense"] + new["loan_loss_reserve"]
    new["other_assets"] = at["other_assets_to_loans"] * new["gross_loans"]
    new["other_liabilities"] = at["other_liab_to_deposits"] * new["customer_deposits"]

    def avg(*lines):
        return sum(
            bal[k] if k in ("interbank_assets", "interbank_liabilities") else (bal[k] + new[k]) / 2 for k in lines
        )

    v["avg_iea"] = avg(
        "sbv_deposits",
        "interbank_assets",
        "trading_securities",
        "gross_loans",
        "purchased_debt",
        "investment_securities",
    )
    v["avg_ibl"] = avg(
        "gov_sbv_debt", "interbank_liabilities", "customer_deposits", "entrusted_funds", "valuable_papers"
    )
    v["interest_income"] = at["yield_iea"] * v["avg_iea"] * days / 365
    v["interest_expense"] = -at["cost_of_funds"] * v["avg_ibl"] * days / 365
    v["nii"] = v["interest_income"] + v["interest_expense"]
    v["net_fee_income"] = at["fee_to_loans"] * v["avg_loans"] * days / 365
    v["other_non_interest_income"] = at["other_income_run_rate"] * days / 365
    v["toi"] = v["nii"] + v["net_fee_income"] + v["other_non_interest_income"]
    v["opex"] = -at["cir"] * v["toi"]
    v["ppop"] = v["toi"] + v["opex"]
    v["pbt"] = v["ppop"] + v["provision_expense"]
    equity(at, v, bal, new, state)
    base = state.setdefault("interbank_liab_base", bal["interbank_liabilities"])
    assets = sum(new[k] for k, x in bs.items() if x["side"] == "asset" and k != "interbank_assets")
    resources = sum(new[k] for k, x in bs.items() if x["side"] != "asset" and k != "interbank_liabilities")
    surplus = resources + base - assets
    floor = at["min_interbank_assets_ratio"] * new["customer_deposits"] if end else 0.0
    c = at["max_interbank_liab_to_assets"] if end else 1.0
    room = max(0.0, (c * (assets + surplus) - base) / (1 - c)) if c < 1 else float("inf")
    auto = min(max(0.0, floor - surplus), room)
    new["interbank_liabilities"] = base + auto
    new["interbank_assets"] = surplus + auto
    v.update(
        liquidity_surplus=surplus,
        interbank_floor=floor,
        interbank_cap=c * (assets + new["interbank_assets"]),
        auto_interbank_borrowing=auto,
        funding_gap=max(0.0, floor - new["interbank_assets"]),
    )
    return v


def company(p, at, bal, new, state, bs):
    days = period_days(p)
    revenue = state["revenue"]
    base = revenue.get(matching_prior(p))
    if base is None or base <= 0:
        raise ThieuDuLieu(f"Thiếu doanh thu gốc {p}")
    rev = revenue[p] = base * (1 + at["revenue_yoy_growth"])
    v = {"net_revenue": rev, "cogs": -(1 - at["gross_margin"]) * rev}
    v["gross_profit"] = rev + v["cogs"]
    factor = (1 + (at["fixed_cost_growth"] or 0.0)) ** 0.25
    prev = state.get("fixed_index", 1.0)
    state["fixed_index"] = prev * factor**4 if len(p) == 4 else prev * factor
    idx = prev * sum(factor**i for i in range(1, 5)) / 4 if len(p) == 4 else prev * factor
    for k in ("selling", "admin"):
        v[k + "_expense"] = -(at[k + "_expense_ratio"] * rev + at[k + "_fixed_cost"] * idx)
    fa, cip = bal["fixed_assets"], bal["cip"]
    dep = at["depreciation_rate"] * max(0.0, fa + cip) * days / 365
    capex = at["capex_to_revenue"] * rev
    dep = min(dep, max(0.0, fa + capex))
    new.update(fixed_assets=fa + capex - dep, cip=cip)
    v.update(cip_transfer=0.0, gross_cost=float("nan"), depreciation=dep, capex=-capex, purchases=float("nan"))
    new["trade_receivables"] = rev * at["dso_days"] / days
    new["inventories"] = -v["cogs"] * at["dio_days"] / days
    new["trade_payables"] = -v["cogs"] * at["dpo_days"] / days
    for k in ("prepayments_to_suppliers", "advances_from_customers", "bonus_welfare_fund"):
        new[k] = bal[k]
    v["interest_expense"] = -(at["interest_rate"] * (bal["st_borrowings"] + bal["lt_borrowings"]) * days / 365)
    v["financial_income"] = at["financial_income_run_rate"] * days / 365
    v["other_financial_expense"] = -at["other_financial_expense_ratio"] * rev
    v["jv_associates"] = at["jv_associates_run_rate"] * days / 365
    v["other_profit"] = at["other_profit"]
    v["financial_expense"] = v["interest_expense"] + v["other_financial_expense"]
    v["operating_profit"] = (
        v["gross_profit"]
        + v["financial_income"]
        + v["financial_expense"]
        + v["jv_associates"]
        + v["selling_expense"]
        + v["admin_expense"]
    )
    v["pbt"] = v["operating_profit"] + v["other_profit"]
    equity(at, v, bal, new, state)
    v["cf_other_operating"] = 0.0
    v["cf_pbt"] = v["pbt"]
    v["cf_depreciation"] = v["depreciation"]
    v["cf_chg_receivables"] = -(
        (new["trade_receivables"] - bal["trade_receivables"])
        + (new["prepayments_to_suppliers"] - bal["prepayments_to_suppliers"])
    )
    v["cf_chg_inventories"] = -(new["inventories"] - bal["inventories"])
    v["cf_chg_payables"] = (new["trade_payables"] - bal["trade_payables"]) + (
        new["advances_from_customers"] - bal["advances_from_customers"]
    )
    v["cf_tax_paid"] = v["income_tax"]
    v["cfo"] = (
        v["cf_pbt"]
        + v["cf_depreciation"]
        + v["cf_chg_receivables"]
        + v["cf_chg_inventories"]
        + v["cf_chg_payables"]
        + v["cf_tax_paid"]
        + v["cf_other_operating"]
    )
    v["cfi"] = v["capex"]

    year_end = len(p) == 4 or p.endswith("Q4")
    if p.endswith("Q4"):
        quarters = year_quarters(p[:4])
        if all(q in revenue for q in quarters):
            revenue[p[:4]] = sum(revenue[q] for q in quarters)
    year_rev = rev if len(p) == 4 else revenue.get(p[:4], rev * 4)
    cash_pre = bal["cash"] + v["cfo"] + v["cfi"] + v["share_issue"] + v["dividends_paid"]
    assets_ex_cash = sum(new[k] for k, x in bs.items() if x["side"] == "asset" and k != "cash")
    st, lt = bal["st_borrowings"], bal["lt_borrowings"]
    min_cash = max(0.0, at["min_cash_ratio"] * year_rev) if year_end else 0.0
    cap = at["max_debt_to_assets"]
    # Giảm cổ tức, giãn đầu tư rồi mới rút thêm nợ trong hạn mức.
    need = max(at.get("reserve", 0.0), min_cash - cash_pre)
    cut = min(need, max(0.0, -v["dividends_paid"]))
    if cut:
        v["dividends_paid"] += cut
        new["equity_parent"] += cut
        state["retained_earnings"] += cut
    defer = max(0.0, min(need - cut, -v["capex"], new["fixed_assets"])) if "capex_to_revenue" in at else 0.0
    if defer:
        v["capex"] += defer
        v["cfi"] += defer
        new["fixed_assets"] -= defer
        assets_ex_cash -= defer
    v.update(dividend_cut=cut, capex_deferred=defer)
    cash_pre += cut + defer
    out_st, out_lt = state.get("auto_st", 0.0), state.get("auto_lt", 0.0)
    draw = st_draw = lt_draw = rep_st = rep_lt = 0.0
    assets_pre = assets_ex_cash + cash_pre
    headroom = max(0.0, (cap * assets_pre - (st + lt)) / (1 - cap)) if cap < 1 else float("inf")
    if cash_pre < min_cash:
        need = min_cash - cash_pre
        draw = min(need, headroom)
        st_draw = draw * at["auto_st_share"]
        lt_draw = draw - st_draw
    elif year_end:
        surplus = cash_pre - min_cash
        rep_st = min(surplus, out_st)
        rep_lt = min(surplus - rep_st, out_lt)
    new["st_borrowings"] = st + st_draw - rep_st
    new["lt_borrowings"] = lt + lt_draw - rep_lt
    state["auto_st"], state["auto_lt"] = out_st + st_draw - rep_st, out_lt + lt_draw - rep_lt
    v["borrowings_drawn"] = draw
    v["borrowings_repaid"] = -(rep_st + rep_lt)
    v["lt_borrowing_draw"] = lt_draw
    v.update(
        min_cash_level=min_cash,
        auto_draw=draw,
        auto_repay=rep_st + rep_lt,
        auto_outstanding=state["auto_st"] + state["auto_lt"],
        debt_cap=cap * (assets_ex_cash + cash_pre + draw),
    )
    v["cff"] = v["share_issue"] + v["borrowings_drawn"] + v["borrowings_repaid"] + v["dividends_paid"]
    v["net_cash_flow"] = v["cfo"] + v["cfi"] + v["cff"]
    v["cash_open"] = bal["cash"]
    v["fx_effect"] = 0.0
    v["cash_close"] = v["cash_open"] + v["net_cash_flow"] + v["fx_effect"]
    v["pre_financing_cash"] = v["cash_open"] + v["cfo"] + v["cfi"]
    new["cash"] = v["cash_close"]
    v["funding_gap"] = max(0.0, (v["min_cash_level"] if year_end else 0.0) - v["cash_close"])
    v["total_debt"] = new["st_borrowings"] + new["lt_borrowings"]
    v["ppe_and_cip"] = new["fixed_assets"] + new["cip"]
    return v


def compute(h, plan, a, is_bank):
    origin = plan.q_origin or plan.origin
    freq = "Q" if plan.quarters else "Y"
    periods = plan.periods
    bal = h.opening(origin)
    re = h.flows("BS", freq).loc[origin].get("BSA90")
    state = {"retained_earnings": float("nan") if pd.isna(re) else float(re)}
    if is_bank:
        state["balances"] = {origin: bal}
        if plan.quarters:
            for i in range(1, 4):
                q = shift_label(origin, -i)
                if q in h.flows("BS").index:
                    state["balances"][q] = h.opening(q, strict=False)
    else:
        state["revenue"] = h.flows("IS", freq)["ISA3"].loc[:origin].dropna().to_dict()
    cols = {}
    for t, p in enumerate(periods):
        new = {k: bal[k] for k, x in h.bs.items() if x.get("carry")}
        at = {k: x[t] for k, x in a.items()}
        v = (bank if is_bank else company)(p, at, bal, new, state, h.bs)
        v.update(new)
        v["total_assets"], v["total_resources"] = h.totals(new)
        v["balance_residual"] = v["total_assets"] - v["total_resources"]
        cols[p] = v
        bal = new
        if is_bank:
            state["balances"][p] = new
            if p.endswith("Q4"):
                state["balances"][p[:4]] = new
    # Thiếu tiền cuối quý IV thì lùi về các quý trước cùng năm để giảm chi, chỉ chạy lại một lần.
    if not is_bank and "reserve" not in a:
        reserve = [0.0] * len(periods)
        for i, p in enumerate(periods):
            if not p.endswith("Q4") or cols[p]["cash"] >= -1:
                continue
            gap = cols[p]["funding_gap"]
            for j in range(i - 1, -1, -1):
                if periods[j][:4] != p[:4] or gap <= 0:
                    break
                c = cols[periods[j]]
                extra = min(gap, max(0.0, -c["dividends_paid"] - c["capex"]))
                reserve[j] = c["dividend_cut"] + c["capex_deferred"] + extra
                gap -= extra
        if any(reserve):
            return compute(h, plan, {**a, "reserve": reserve}, is_bank)
    return pd.DataFrame(cols)
