"""Chỉ số lịch sử riêng BĐS phát triển dự án: tín hiệu dự phóng doanh thu (nghiên cứu docs/nghien_cuu_bds_L1.md).

Cùng công thức cho năm (số cả năm, số dư 31/12) và quý (TTM = tổng 4 quý liên tiếp đến t, số dư cuối quý t);
"năm trước" = matching_prior (năm trước / cùng quý năm trước). Thiếu dữ liệu -> NaN, không thay bằng 0.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quick_model.families.nonfinancial.metrics import NonFinancialMetrics
from quick_model.periods import matching_prior, shift_label


class RealEstateMetrics(NonFinancialMetrics):

    def ttm_revenue(self) -> pd.Series:
        """Doanh thu năm (năm) hoặc tổng 4 quý liên tiếp đến t (quý); thiếu quý -> NaN."""
        rev = self.c("ISA3")
        if self.annual:
            return rev
        vals = {t: sum(rev.get(shift_label(t, -k), np.nan) for k in range(4)) for t in rev.index}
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
        adv = self.c("BSA58").add(self.c("BSA170"), fill_value=0).where(self.c("BSA58").notna() | self.c("BSA170").notna())
        ttm = self.ttm_revenue()
        return (adv - self._prior(adv)) / ttm.where(ttm > 0), \
            "(Người mua trả trước [BSA58 + BSA170] − cùng kỳ năm trước) / doanh thu năm (quý: TTM)"

    def m_re_inventory_growth(self):
        inv = self.pos(self.c("BSA16"))
        return np.log(inv / self._prior(inv)), "log(Tồn kho gộp BSA16 / cùng kỳ năm trước)"

    def m_re_revenue_vs_mean3(self):
        ttm = self.pos(self.ttm_revenue())
        mean3 = (ttm + self._prior(ttm, 1) + self._prior(ttm, 2)) / 3
        return np.log(ttm / mean3), "log(doanh thu năm (quý: TTM) / bình quân 3 năm gần nhất)"

    # yếu tố mức doanh thu gần đây (chỉ theo quý; số năm không có -> NaN, mô hình coi là trung tính), dạng độ lệch so với
    # mức bình quân quý của TTM: 0 = quý gần đây đúng bằng TTM / 4
    def _vs_ttm(self, x: pd.Series, formula: str):
        if self.annual:
            return pd.Series(np.nan, index=self.q.index), formula + " (chỉ có theo quý)"
        ttm = self.pos(self.ttm_revenue())
        return x / (ttm / 4) - 1, formula

    def _lag_q(self, s: pd.Series, k: int) -> pd.Series:
        return pd.Series({t: s.get(shift_label(t, -k), np.nan) for t in s.index}, dtype="float64").reindex(s.index)

    def m_re_rev_last(self):
        return self._vs_ttm(self.c("ISA3"), "Doanh thu quý t / (TTM / 4) − 1")

    def m_re_rev_level2(self):
        r = self.c("ISA3")
        return self._vs_ttm((r + self._lag_q(r, 1)) / 2, "Bình quân doanh thu quý t, t−1 / (TTM / 4) − 1")

    def m_re_rev_same_q_last_year(self):
        return self._vs_ttm(self._lag_q(self.c("ISA3"), 3), "Doanh thu quý t−3 (cùng quý năm trước của quý t+1) / (TTM / 4) − 1")
