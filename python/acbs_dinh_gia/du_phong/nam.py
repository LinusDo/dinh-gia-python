"""Từ chỉ số đã điều chỉnh và khuôn ngành, lập các giả định năm theo đúng thứ tự phụ thuộc.

Khuôn ngành (`Template`) đọc `cau_hinh/<ngành>.json`: `spec` mô tả từng giả định, `quarter` cách lập theo quý.
Trả `{tên giả định: Value}`, mỗi `Value.values` có một số cho mỗi năm dự phóng. Tỷ lệ dạng thập phân, số tiền bằng đồng.
"""

import math
from dataclasses import dataclass, field
import pandas as pd
from .du_lieu import config, shift_label, period_days, ThieuSoLieu
from .chi_so import BankMetrics, NonFinancialMetrics, RealEstateMetrics
from .bat_thuong import adjustments


@dataclass
class Value:
    values: tuple
    source: str = "history"
    basis: dict = field(default_factory=dict)


class Template:
    def __init__(self, family):
        self.family = family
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


def _binh_quan_giam_dan(m, spec, n):
    # Bắt đầu từ năm gần nhất, mỗi năm kéo về bình quân gia quyền nhiều năm theo hệ số `decay`.
    tu, mau = m.pair(spec["metric"])
    dung = tu.notna() & mau.notna() & (mau > 0)
    so_nam = spec["window_years"]
    tu, mau = tu[dung].iloc[-so_nam:], mau[dung].iloc[-so_nam:]
    if mau.empty:
        return (None,) * n
    gan_nhat, neo = float(tu.iloc[-1] / mau.iloc[-1]), float(tu.sum() / mau.sum())
    return tuple(neo + (gan_nhat - neo) * spec["decay"] ** i for i in range(1, n + 1))


def _theo_duong_ema(spec, paths, mau, n, out):
    """Các kiểu bắt đầu từ EMA của lịch sử, rồi đi thẳng về một mốc hoặc giữ nguyên."""
    kieu = spec["stat"]
    span = paths["ema_span_years"]

    def ema(x):
        return float(x.ewm(span=span, adjust=True).mean().iloc[-1])

    # Lịch sử ngắn hơn span thì lấy năm cuối.
    dau = float(mau.iloc[-1]) if len(mau) < span else ema(mau)
    if kieu == "converge":
        # Đi từ năm cuối về giả định neo (thường là tăng trưởng dài hạn) trong `fade_years` năm.
        ten_neo = spec.get("anchor", {}).get("assumption")
        neo = out[ten_neo].values[0] if ten_neo and out[ten_neo].values[0] is not None else dau
        dau = float(mau.iloc[-1])
        if "floor" in spec:
            dau, neo = max(dau, spec["floor"]), max(neo, spec["floor"])
        so_buoc = spec.get("fade_years", paths["fade_years"])
    elif kieu == "ema_decay":
        neo, so_buoc = spec["target"], spec["target_year"] - 1
    elif kieu == "ema_cap_by":
        return tuple(min(dau, x) if x is not None else dau for x in out[spec["cap_by"]].values)
    elif kieu == "ema_rolling" and len(mau) >= span:
        chuoi = list(mau.astype(float))
        for _ in range(n):
            chuoi.append(ema(pd.Series(chuoi[-len(mau) :])))
        return tuple(chuoi[-n:])
    elif kieu in ("ema", "ema_rolling"):
        return (min(dau, spec.get("cap", dau)),) * n
    else:
        raise ValueError(f"Thống kê năm không hợp lệ {kieu}")
    return tuple(dau + (neo - dau) * min(1.0, i / so_buoc) if so_buoc else neo for i in range(n))


def history_values(m, d, paths, origin, n, out):
    """Giả định `n` năm từ lịch sử theo kiểu `d["stat"]`. `out` là các giả định đã tính, dùng làm mốc neo hoặc trần."""
    kieu = d["stat"]
    if kieu == "signal_growth":
        he_so = multiplier(d, m, origin)
        return tuple(next(he_so) - 1 for _ in range(n))
    if kieu == "wavg_decay":
        return _binh_quan_giam_dan(m, d, n)
    chuoi = m.series(d["metric"]).loc[:origin]
    if kieu in ("latest", "mean", "median", "max", "min"):
        mau = (chuoi if kieu == "latest" else chuoi.iloc[-d.get("window_years", 3) :]).dropna()
        if mau.empty:
            return (None,) * n
        return (float(mau.iloc[-1] if kieu == "latest" else getattr(mau, kieu)()),) * n
    mau = chuoi.iloc[-paths["anchor_window_years"] :].dropna()
    if mau.empty:
        return (None,) * n
    return _theo_duong_ema(d, paths, mau, n, out)


def annual(h, tpl, plan, items):
    """Giả định năm `{tên: Value}` theo thứ tự của khuôn ngành."""
    m = tpl.metrics(h, h.origin, True, adjustments(items, True))
    out = {}
    n = len(plan.years)
    duoc_tham_chieu = {d.get("anchor", {}).get("assumption") for d in tpl.specs.values()} | {
        d.get("cap_by") for d in tpl.specs.values()
    }
    # Tính trước các giả định được giả định khác dùng làm neo hoặc trần.
    for aid in sorted(tpl.specs, key=lambda k: k not in duoc_tham_chieu):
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
            raise ThieuSoLieu(aid)
        out[aid] = v
    return {k: out[k] for k in tpl.specs}
