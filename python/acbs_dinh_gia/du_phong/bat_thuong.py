"""Loại khoản bất thường khỏi chuỗi dùng để ước tính. Trả số điều chỉnh theo mã FIIN và kỳ."""

import numpy as np
import pandas as pd


def isolated(s, i, c):
    base = c["base"]
    before = s.iloc[max(0, i - base) : i].dropna()
    if len(before) < base or (m := float(before.median())) <= 0:
        return None
    x = float(s.iloc[i])
    k = c["latest_cap"]
    if i + 1 == len(s) or pd.isna(s.iloc[i + 1]):
        return max(m / k, min(k * m, x)) if x > k * m or x < m / k else None
    tol = min(200_000_000.0, 0.01 * m)
    if x >= c["spike_ratio"] * m and s.iloc[i + 1] <= c["revert_ratio"] * m + tol:
        return m
    if x <= m / c["spike_ratio"] and s.iloc[i + 1] >= m / c["revert_ratio"] - tol:
        return m


def detect(h, c):
    if not (c["auto_history"] or c["auto_current"]):
        return []
    data = h.flows()
    cur = int(h.origin) + 1
    result = []
    # Dùng chuỗi gốc cho mọi năm. Khoản đã loại ở năm trước không đổi mẫu của năm sau.
    series = {}
    for line, spec in c["lines"].items():
        parts = [data[k[1:]] * (-1 if k[0] == "-" else 1) for k in spec["codes"]]
        series[line] = pd.concat(parts, axis=1).sum(axis=1, min_count=1)
    for year in [cur, *range(cur - c["history_years"], cur)]:
        qs = [q for q in data.index if int(q[:4]) == year]
        if not qs:
            continue
        for line, spec in c["lines"].items():
            s = series[line]
            spike = spec.get("rule") == "isolated_spike"
            if not spike:
                before = s[s.index < qs[0]].dropna().iloc[-c["window"] :]
                if len(before) < c["min_obs"]:
                    continue
                x = s.index.get_indexer(before.index).astype(float)
                y = before.to_numpy(dtype=float)
                slope, intercept = np.polyfit(x, y, 1)
                sigma = float((y - (intercept + slope * x)).std(ddof=2))
            for q in qs:
                if pd.isna(s[q]):
                    continue
                i = s.index.get_loc(q)
                if spike:
                    expected = isolated(s, i, spec)
                    if expected is None:
                        continue
                else:
                    dev = float(s[q]) - float(intercept + slope * i)
                    if abs(dev / sigma if sigma > 0 else float("inf") if dev else 0) <= c["threshold"]:
                        continue
                    expected = float(y.mean())
                amount = float(s[q]) - expected
                if abs(amount) >= c["materiality_to_revenue"] * abs(data.at[q, "ISA3"]):
                    result.append((line, spec["codes"][0][1:], q, amount))
    return result


def adjustments(items, annual):
    out = {}
    for _, code, q, x in items:
        key = code, q[:4] if annual else q
        out[key] = out.get(key, 0.0) + x
    return out
