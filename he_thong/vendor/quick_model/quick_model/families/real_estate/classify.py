"""Phân nhóm DN ngành BĐS theo cấu trúc tài sản, chỉ để công bố (RE-CLS-01, mức thông tin): từ v2.7.2 mọi DN ngành
BĐS dùng chung một L1 (owner 2026-12-02).

Trung vị 12 quý gần nhất (số dư cuối quý):
- KCN / cho thuê: doanh thu chưa thực hiện (BSA167 + BSA76) ≥ 8% tổng TS, hoặc BĐS đầu tư (BSA40) ≥ 15% và tồn kho < 25%;
- còn lại: phát triển dự án (owner 2026-12-02: các DN ngành BĐS không thuộc KCN / cho thuê đều là DN phát triển BĐS, kể cả
  tồn kho dưới 25% tổng TS như VHM, CEO).
Ngưỡng tạm đặt (nghiên cứu 2026-12-01), chưa phải quyết định cuối.
"""

from __future__ import annotations

import pandas as pd

DEVELOPER, INDUSTRIAL = "phat_trien", "kcn_cho_thue"
GROUP_LABELS = {DEVELOPER: "phát triển dự án", INDUSTRIAL: "KCN / cho thuê"}
WINDOW_QUARTERS = 12
INV_MIN, UNEARNED_MIN, IP_MIN = 0.25, 0.08, 0.15


def classify(h, window: int = WINDOW_QUARTERS) -> dict:
    bal = h.balances().iloc[-window:]
    ta = bal["BSA53"].where(bal["BSA53"] > 0) if "BSA53" in bal else pd.Series(dtype="float64")

    def share(*codes):
        s = sum(bal[c].fillna(0) for c in codes if c in bal)
        return float((s / ta).median()) if len(ta.dropna()) else float("nan")

    inv, ip, unearned = share("BSA15"), share("BSA40"), share("BSA167", "BSA76")
    group = INDUSTRIAL if unearned >= UNEARNED_MIN or (ip >= IP_MIN and inv < INV_MIN) else DEVELOPER
    note = (f"tồn kho {inv:.0%}, BĐS đầu tư {ip:.0%}, doanh thu chưa thực hiện {unearned:.0%} tổng TS "
            f"(trung vị {len(bal)} quý)")
    return {"group": group, "inventory_to_assets": inv, "investment_property_to_assets": ip,
            "unearned_to_assets": unearned, "quarters": len(bal), "note": note}
