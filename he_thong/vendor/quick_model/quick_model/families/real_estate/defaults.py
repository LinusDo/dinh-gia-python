"""Default năm riêng BĐS phát triển dự án (stat đăng ký vào engine/defaults.py).

signal_growth: tăng trưởng doanh thu năm 1 = exp(g₁) − 1, g₁ = hằng số + Σ hệ số × tín hiệu năm gốc (như builder quý
"ttm_signal"); năm sau chỉ còn hồi về trung bình trên đường doanh thu dự phóng.
wavg_decay: biên năm k = neo + (năm gần nhất − neo) × decayᵏ; neo = Σ tử số / Σ mẫu số của `window_years` năm gần nhất
(bình quân theo trọng số doanh thu: năm bàn giao lớn nặng hơn).
"""

from __future__ import annotations

import pandas as pd

from quick_model.engine.assumptions import AssumptionValue
from quick_model.engine.defaults import register_stat
from quick_model.families.real_estate.revenue import later_model, mean_reversion_value, multiplier, signal_names
from quick_model.periods import shift_label


@register_stat("signal_growth")
def signal_growth(aid, metrics, d, origin, horizon, annual, paths) -> AssumptionValue:
    """Năm 1 = hệ số nhân của mô hình tại năm gốc − 1 (như builder quý "ttm_signal"; yếu tố doanh thu theo quý không có
    ở số năm nên trung tính); năm sau: mô hình `later` (hồi về trung bình) trên đường doanh thu dự phóng."""
    ttm = metrics.ttm_revenue()
    step = 1 if annual else 4
    lv = [ttm.get(shift_label(origin, -2 * step)), ttm.get(shift_label(origin, -step)), ttm.get(origin)]
    vals_in = {n: metrics.series(n)[0].get(origin) for n in signal_names(d)}
    later = later_model(d)
    if lv[-1] is None or pd.isna(lv[-1]) or lv[-1] <= 0:
        x, _ = multiplier(d, {})
        return AssumptionValue(aid, (x - 1,) * horizon, "explicit_policy", {
            "statistic": "signal_growth", "note": "Doanh thu năm gốc ≤ 0 hoặc trống: chỉ dùng hằng số của mô hình."})
    x1, parts = multiplier(d, vals_in)
    levels, steps = list(lv) + [lv[-1] * x1], [{"multiplier": x1, "signals": parts}]
    while len(steps) < horizon:
        x, p = multiplier(later, mean_reversion_value(levels))
        levels.append(levels[-1] * x)
        steps.append({"multiplier": x, "signals": p})
    vals = tuple(s["multiplier"] - 1 for s in steps[:horizon])
    flat = {n: p for c in parts.get("components", [{"signals": parts}]) for n, p in c["signals"].items()}
    contrib = ", ".join(f"{n} {p['used']:+.3f}" for n, p in flat.items())
    basis = {"statistic": "signal_growth", "source_period": origin, "steps": steps, "signals_origin": vals_in,
             "coefficients": {k: d[k] for k in ("form", "const", "signals", "clip_growth", "weights", "components", "later")
                              if k in d},
             "formula": "hệ số nhân mức doanh thu = mô hình nhiều yếu tố (form); năm sau: mô hình hồi về trung bình",
             "note": (f"Năm 1: yếu tố tại năm gốc {contrib} → {vals[0]:+.1%}; các năm sau hồi về trung bình 3 "
                      "năm: " + ", ".join(f"{v:+.1%}" for v in vals) + ".")}
    return AssumptionValue(aid, vals, "historical_default", basis)


@register_stat("wavg_decay")
def wavg_decay(aid, metrics, d, origin, horizon, annual, paths) -> AssumptionValue:
    num, den = metrics.pair(d["metric"])
    n = int(d.get("window_years", 5)) * (1 if annual else 4)
    ok = num.loc[:origin].notna() & den.loc[:origin].notna() & (den.loc[:origin] > 0)
    cn, cd = num.loc[:origin][ok].iloc[-n:], den.loc[:origin][ok].iloc[-n:]
    if not len(cd):
        return AssumptionValue(aid, (None,) * horizon, "needs_input", {"note": "Không có kỳ doanh thu dương."})
    latest = float(cn.iloc[-1] / cd.iloc[-1])
    anchor = float(cn.sum() / cd.sum())
    decay = float(d.get("decay", 0.5))
    vals = tuple(anchor + (latest - anchor) * decay ** k for k in range(1, horizon + 1))
    basis = {"statistic": "wavg_decay", "source_period": cn.index[-1], "used_periods": list(cd.index),
             "latest": latest, "anchor": anchor, "decay": decay,
             "sample": {p: float(a / b) for p, a, b in zip(cd.index, cn, cd)},
             "formula": f"neo = Σ tử số / Σ mẫu số {len(cd)} kỳ; kỳ k = neo + (gần nhất − neo) × {decay:g}^k",
             "note": (f"Gần nhất {latest:.1%}, bình quân theo trọng số doanh thu {anchor:.1%}; năm 1 = "
                      f"{vals[0]:.1%}, chênh lệch giảm {1 - decay:.0%} mỗi năm.")}
    return AssumptionValue(aid, vals, "historical_default", basis)
