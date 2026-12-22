"""Từ báo cáo thực tế và khoản bất thường, tính chuỗi chỉ tiêu dùng cho giả định năm và quý.

Mỗi chỉ số là một phương thức `m_<tên>` trả Series theo kỳ; cặp tử/mẫu là `p_<tên>`. Khuôn ngành gọi theo tên
qua `series(tên)` và `pair(tên)`. Mã cột là mã FIIN (ISA3 doanh thu thuần, BSA2 tiền...). Cột `open_<mã>` là số dư đầu kỳ.
"""

import pandas as pd
import numpy as np
from .du_lieu import matching_prior, shift_label


class MetricsBase:
    def __init__(self, h, origin, annual, adjustments=None):
        self.annual = annual
        freq = "Y" if annual else "Q"
        bal = h.flows("BS", freq)
        data = pd.concat([h.flows("IS", freq), h.flows("CF", freq)], axis=1)
        data = pd.concat([data, bal.reindex(data.index) if annual else bal], axis=1)
        data["days"] = 365.0 if annual else h.days
        opening = bal.reindex([shift_label(k, -1) for k in data.index])
        opening.index = data.index
        if not annual:
            opening.loc[~opening.index.isin(bal.index)] = float("nan")
        self.q = pd.concat([data, opening.add_prefix("open_")], axis=1).loc[:origin].copy()
        for (code, period), amount in (adjustments or {}).items():
            if code in self.q and period in self.q.index and pd.notna(self.q.loc[period, code]):
                self.q.loc[period, code] -= amount
        self._cache = {}

    def c(self, code: str) -> pd.Series:
        q = self.q
        return q[code] if code in q.columns else pd.Series(float("nan"), index=q.index)

    @staticmethod
    def pos(s: pd.Series) -> pd.Series:
        return s.where(s > 0)

    def series(self, name: str) -> pd.Series:
        if name not in self._cache:
            fn = getattr(self, f"m_{name}", None)
            if fn is None:
                raise KeyError(f"Chỉ số lịch sử không có: {name}")
            self._cache[name] = fn()
        return self._cache[name]

    def pair(self, name: str) -> tuple[pd.Series, pd.Series] | None:
        fn = getattr(self, f"p_{name}", None)
        return None if fn is None else fn()

    def m_effective_tax_rate(self):
        return -self.c("ISA19") / self.pos(self.c("ISA16"))

    def avg_of(self, *terms: tuple[int, str]) -> pd.Series:
        close = sum((sg * self.c(c).fillna(0) for sg, c in terms))
        opening = sum((sg * self.c("open_" + c).fillna(0) for sg, c in terms))
        has_open = pd.concat([self.c("open_" + c).notna() for _, c in terms], axis=1).any(axis=1)
        return ((close + opening) / 2).where(has_open)


IEA_CODES = ((1, "BSB97"), (1, "BSB98"), (1, "BSB99"), (1, "BSB104"), (1, "BSB261"), (1, "BSB106"))
IBL_CODES = ((1, "BSB111"), (1, "BSB112"), (1, "BSB113"), (1, "BSB115"), (1, "BSB116"))
OTHER_INCOME_CODES = ("ISB31", "ISB32", "ISB33", "ISB36", "ISB37")


class BankMetrics(MetricsBase):
    def annualise(self) -> pd.Series:
        return 365 / self.q["days"]

    def yoy(self, s: pd.Series) -> pd.Series:
        out = pd.Series(index=s.index, dtype="float64")
        for lab in s.index:
            prev = matching_prior(lab)
            if prev in s.index and pd.notna(s[lab]) and pd.notna(s[prev]) and (s[prev] > 0):
                out[lab] = s[lab] / s[prev] - 1
        return out

    def m_loan_yoy(self):
        return self.yoy(self.c("BSB104"))

    def m_deposit_yoy(self):
        return self.yoy(self.c("BSB113"))

    def funding(self) -> pd.Series:
        return self.c("BSB113") + self.c("BSB115").fillna(0) + self.c("BSB116").fillna(0)

    def m_ldr(self):
        return self.c("BSB104") / self.pos(self.funding())

    def m_valuable_papers_ratio(self):
        return self.c("BSB116") / self.pos(self.c("BSB113"))

    def m_cash_to_deposits(self):
        return self.c("BSA2") / self.pos(self.c("BSB113"))

    def m_inv_securities_yoy(self):
        return self.yoy(self.c("BSB106"))

    def m_other_assets_to_loans(self):
        return self.c("BSB110") / self.pos(self.c("BSB104"))

    def m_other_liab_to_deposits(self):
        return self.c("BSB117") / self.pos(self.c("BSB113"))

    def m_interbank_assets_to_deposits(self):
        return self.c("BSB98") / self.pos(self.c("BSB113"))

    def m_interbank_liab_to_assets(self):
        return self.c("BSB112") / self.pos(self.c("BSA53"))

    def m_credit_cost(self):
        return -self.c("ISB41") / self.pos(self.c("BSB104")) * self.annualise()

    def m_yield_iea(self):
        return self.c("ISB25") / self.pos(self.avg_of(*IEA_CODES)) * self.annualise()

    def m_cost_of_funds(self):
        return -self.c("ISB26") / self.pos(self.avg_of(*IBL_CODES)) * self.annualise()

    def m_fee_to_loans(self):
        return self.c("ISB30") / self.pos(self.avg_of((1, "BSB104"))) * self.annualise()

    def other_income(self) -> pd.Series:
        parts = pd.concat([self.c(c) for c in OTHER_INCOME_CODES], axis=1)
        return parts.sum(axis=1, min_count=1)

    def m_other_income_run_rate(self):
        return self.other_income() * self.annualise()

    def m_cir(self):
        return -self.c("ISB39") / self.pos(self.c("ISB38"))

    def m_minority_share(self):
        return -self.c("ISA21") / self.pos(self.c("ISA20"))


class NonFinancialMetrics(MetricsBase):
    def m_revenue_yoy(self):
        rev = self.c("ISA3")
        yoy = pd.Series(index=rev.index, dtype="float64")
        for lab in rev.index:
            prev = matching_prior(lab)
            if prev in rev.index and rev[lab] > 0 and (rev[prev] > 0):
                yoy[lab] = rev[lab] / rev[prev] - 1
        return yoy

    def m_gross_margin(self):
        return self.c("ISA5") / self.pos(self.c("ISA3"))

    def m_selling_expense_ratio(self):
        return -self.c("ISA9") / self.pos(self.c("ISA3"))

    def m_admin_expense_ratio(self):
        return -self.c("ISA10") / self.pos(self.c("ISA3"))

    def m_revenue_amount(self):
        return self.pos(self.c("ISA3"))

    def m_selling_expense_amount(self):
        return -self.c("ISA9")

    def m_admin_expense_amount(self):
        return -self.c("ISA10")

    def m_other_financial_expense_ratio(self):
        return -(self.c("ISA7") - self.c("ISA8")) / self.pos(self.c("ISA3"))

    def m_minority_share(self):
        return self.c("ISA21") / self.pos(self.c("ISA20"))

    def p_tax_pbt(self):
        return (-self.c("ISA19"), self.c("ISA16"))

    def p_other_profit_pbt(self):
        return (self.c("ISA14"), self.c("ISA16"))

    def p_minority_profit(self):
        return (self.c("ISA21"), self.c("ISA20"))

    def _cogs(self):
        return -self.c("ISA4")

    def m_dso_days(self):
        return self.c("BSA9") / self.pos(self.c("ISA3")) * self.q["days"]

    def m_dio_days(self):
        return self.c("BSA15") / self.pos(self._cogs()) * self.q["days"]

    def m_dpo_days(self):
        return self.c("BSA57") / self.pos(self._cogs()) * self.q["days"]

    def m_capex_to_revenue(self):
        return -self.c("CFA19") / self.pos(self.c("ISA3"))

    def m_depreciation_rate(self):
        base = self.pos(self.c("open_BSA29") + self.c("open_BSA163"))
        return self.c("CFA2") / base * 365 / self.q["days"]

    def m_interest_rate_avg(self):
        avg = (self.c("open_BSA56") + self.c("open_BSA71") + self.c("BSA56") + self.c("BSA71")) / 2
        return -self.c("ISA8") / self.pos(avg) * 365 / self.q["days"]

    def m_financial_income_run_rate(self):
        return self.c("ISA6") * 365 / self.q["days"]

    def m_jv_associates_run_rate(self):
        return self.c("ISA102") * 365 / self.q["days"]

    def _per_day(self, s: pd.Series) -> pd.Series:
        return self.pos(s) / self.q["days"]

    def p_gross_margin(self):
        return (self.c("ISA5"), self.pos(self.c("ISA3")))

    def p_other_financial_expense_ratio(self):
        return (-(self.c("ISA7") - self.c("ISA8")), self.pos(self.c("ISA3")))

    def p_dso_days(self):
        return (self.c("BSA9"), self._per_day(self.c("ISA3")))

    def p_dio_days(self):
        return (self.c("BSA15"), self._per_day(self._cogs()))

    def p_dpo_days(self):
        return (self.c("BSA57"), self._per_day(self._cogs()))

    def m_cash_to_revenue(self):
        return self.c("BSA2") / self.pos(self.c("ISA3"))

    def m_st_debt_share(self):
        total = self.c("BSA56").fillna(0) + self.c("BSA71").fillna(0)
        return self.c("BSA56") / self.pos(total)

    def m_debt_to_assets(self):
        total = self.c("BSA56").fillna(0) + self.c("BSA71").fillna(0)
        return total / self.pos(self.c("BSA53"))


class RealEstateMetrics(NonFinancialMetrics):
    def ttm_revenue(self) -> pd.Series:
        rev = self.c("ISA3")
        if self.annual:
            return rev
        vals = {t: sum((rev.get(shift_label(t, -k), np.nan) for k in range(4))) for t in rev.index}
        return pd.Series(vals, dtype="float64").reindex(rev.index)

    def _prior(self, s: pd.Series, years: int = 1) -> pd.Series:
        out = {}
        for t in s.index:
            p = t
            for _ in range(years):
                p = matching_prior(p)
            out[t] = s.get(p, np.nan)
        return pd.Series(out, dtype="float64").reindex(s.index)

    def m_re_adv_change(self):
        adv = (
            self.c("BSA58")
            .add(self.c("BSA170"), fill_value=0)
            .where(self.c("BSA58").notna() | self.c("BSA170").notna())
        )
        ttm = self.ttm_revenue()
        return (adv - self._prior(adv)) / ttm.where(ttm > 0)

    def m_re_inventory_growth(self):
        inv = self.pos(self.c("BSA16"))
        return np.log(inv / self._prior(inv))

    def m_re_revenue_vs_mean3(self):
        ttm = self.pos(self.ttm_revenue())
        mean3 = (ttm + self._prior(ttm, 1) + self._prior(ttm, 2)) / 3
        return np.log(ttm / mean3)
