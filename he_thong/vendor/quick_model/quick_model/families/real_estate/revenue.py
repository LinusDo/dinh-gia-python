"""Doanh thu quý BĐS phát triển dự án (builder "ttm_signal" của revenue_components).

Mức doanh thu năm của 4 quý tới L₁ = TTM_t × m₁, m₁ = hệ số nhân từ mô hình nhiều yếu tố tại quý gốc t:
- dạng "ratio" (v0.2, 2026-12-02): m = hằng số + Σ hệ số × yếu tố (fit theo mức, không lệch về trung vị như log);
- dạng "log" (v0.1): m = exp(hằng số + Σ hệ số × yếu tố).
Yếu tố cắt theo khoảng khai báo; thiếu = 0 (yếu tố doanh thu khai báo dạng độ lệch so với TTM / 4 nên 0 là trung tính);
m cắt theo `clip` (ratio: khoảng hệ số nhân; log: khoảng g). Khối 4 quý tiếp theo dùng mô hình `later` (mặc định: cùng
mô hình, chỉ còn yếu tố hồi về trung bình trên đường doanh thu dự phóng). Mỗi quý = mức × số ngày / 365 (không mùa vụ:
tỷ trọng quý của BĐS không ổn định). Giá trị giả định = doanh thu quý / cùng quý năm trước − 1, để method L1 tái tạo
đúng doanh thu quý.
"""

from __future__ import annotations

import math

import pandas as pd

from quick_model.engine.assumptions import AssumptionValue
from quick_model.hybrid import register_revenue_builder
from quick_model.periods import period_days, shift_label

MEAN_REVERSION = "re_revenue_vs_mean3"


def _clip(x: float, rng) -> float:
    lo, hi = rng
    return min(max(x, lo), hi)


def growth(const: float, signals: dict, values: dict, clip_growth) -> tuple[float, dict]:
    """g = hằng số + Σ hệ số × clip(yếu tố); yếu tố thiếu = 0 (không điều chỉnh). Trả (g đã cắt, chi tiết)."""
    parts, g = {}, const
    for name, spec in signals.items():
        raw = values.get(name)
        x = 0.0 if raw is None or pd.isna(raw) else _clip(float(raw), spec["clip"])
        parts[name] = {"value": None if raw is None or pd.isna(raw) else float(raw), "used": x,
                       "coef": spec["coef"], "contribution": spec["coef"] * x}
        g += spec["coef"] * x
    return _clip(g, clip_growth), parts


def multiplier(model: dict, values: dict) -> tuple[float, dict]:
    """Hệ số nhân mức doanh thu năm so với TTM theo mô hình khai báo: ratio | log | blend (bình quân có trọng số các
    mô hình thành phần, owner 2026-12-02: ½ log v0.1 + ½ mức v0.2)."""
    if model.get("form") == "blend":
        xs = [(w, *multiplier(c, values)) for w, c in zip(model["weights"], model["components"])]
        x = sum(w * v for w, v, _ in xs) / sum(w for w, _, _ in xs)
        return x, {"components": [{"form": c.get("form", "log"), "weight": w, "multiplier": v, "signals": p}
                                  for (w, v, p), c in zip(xs, model["components"])]}
    g, parts = growth(float(model["const"]), model["signals"], values, model["clip_growth"])
    return (g if model.get("form", "log") == "ratio" else math.exp(g)), parts


def signal_names(model: dict) -> list[str]:
    """Tên các yếu tố mô hình dùng (gộp các mô hình thành phần của blend)."""
    if model.get("form") == "blend":
        return list(dict.fromkeys(n for c in model["components"] for n in signal_names(c)))
    return list(model["signals"])


def later_model(model: dict) -> dict:
    """Mô hình cho các khối 4 quý sau khối đầu: khai báo `later`, mặc định chỉ giữ yếu tố hồi về trung bình."""
    if model.get("later"):
        return model["later"]
    return {**model, "signals": {MEAN_REVERSION: model["signals"][MEAN_REVERSION]}}


def mean_reversion_value(levels: list) -> dict:
    prev = [x for x in levels[-3:] if x is not None and not pd.isna(x) and x > 0]
    return {MEAN_REVERSION: math.log(levels[-1] / (sum(prev) / len(prev)))} if len(prev) == 3 else {}


@register_revenue_builder("ttm_signal")
def ttm_signal(h, plan, rc: dict, annual_av: AssumptionValue) -> AssumptionValue | None:
    from quick_model.families.real_estate.metrics import RealEstateMetrics
    t = plan.q_origin
    m = RealEstateMetrics(h, t, False)
    ttm = m.ttm_revenue()
    T = ttm.get(t)
    if T is None or pd.isna(T) or T <= 0:
        return None
    x1, parts = multiplier(rc, {n: m.series(n)[0].get(t) for n in signal_names(rc)})
    levels = [ttm.get(shift_label(t, -4)), T, T * x1]
    steps = [{"level": levels[-1], "multiplier": x1, "signals": parts}]
    later = later_model(rc)
    R = {k: float(v) for k, v in m.c("ISA3").items() if pd.notna(v)}
    vals, per = [], {}
    for i, q in enumerate(plan.quarters):
        k = i // 4
        while len(steps) <= k:  # khối 4 quý tiếp theo: mô hình `later` trên đường doanh thu dự phóng
            x, p = multiplier(later, mean_reversion_value(levels))
            levels.append(levels[-1] * x)
            steps.append({"level": levels[-1], "multiplier": x, "signals": p})
        r = steps[k]["level"] * period_days(q) / 365.0
        R[q] = r
        prior = R.get(shift_label(q, -4))
        val = r / prior - 1 if prior is not None and prior > 0 else None
        vals.append(val)
        per[q] = {"revenue": r, "level": steps[k]["level"], "block": k + 1, "prior": prior, "value": val}
    form = {"ratio": "hằng số + Σ hệ số × yếu tố", "blend": "bình quân hệ số nhân của các mô hình thành phần"}.get(
        rc.get("form"), "exp(hằng số + Σ hệ số × yếu tố)")
    basis = {**annual_av.basis, "quarterly": "ttm_signal", "ttm_origin": T, "steps": steps, "per_quarter": per,
             "coefficients": {k: rc[k] for k in ("form", "const", "signals", "clip_growth", "weights", "components", "later")
                              if k in rc},
             "formula_q": (f"Doanh thu quý = mức năm × ngày / 365; mức 4 quý tới = TTM × ({form}); yếu tố: Δ trả trước "
                           "/ TTM, tăng trưởng tồn kho, TTM so bình quân 3 năm và mức doanh thu gần đây; 4 quý sau: mô "
                           "hình hồi về trung bình; giả định = doanh thu quý / cùng quý năm trước − 1"),
             "note_q": "BĐS phát triển dự án: không dùng mùa vụ, không neo năm trước."}
    return AssumptionValue(annual_av.assumption_id, tuple(vals), annual_av.source, basis)
