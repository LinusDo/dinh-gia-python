"""ZT-24 section 13, the numeric part (H1, approved 16/11/2026): the last sessions up to the evaluated one and the comparison of the last
`sessions` with the `previous_sessions` before them ("câu nhận xét 5 phiên gần nhất so với 5 phiên trước").

The document's client view shows a daily candle chart with volume and MA20 / MA50, and one comment sentence on the 5 most recent sessions
against the 5 before (price change under +-1 % is flat, volume change under +-10 % is unchanged). The tool returns the numbers only
(K-ta_score-26): the rows of the last sessions with the columns the chart names, the two changes and their keys. No sentence, no display
rounding, no chart series (presentation stays another team's, K-ta_score-20). Every number and word is a ruleset value (`last_sessions`).

Readings (PROVISIONAL, K-ta_score-26):
- price change (`price_change_basis` close_vs_last_close_before) = Close(t) / Close(t - sessions) - 1: the move over the last
  `sessions` sessions, measured from the last close of the `previous_sessions` block (alternative mean_close_vs_mean_close_before: the
  mean close of the two blocks); volume change = mean volume of the last `sessions` / mean volume of the `previous_sessions` before - 1;
- "dưới ±1%" is strict: |change| < 1 % is flat, exactly 1 % is a move; both changes are rounded to `data.compare_decimals` first;
- a column the price file does not give for a session (in practice `open`, which older bundle rows lack) is null and named in `missing`
  with "THIẾU ĐẦU VÀO"; nothing is filled. Pure: no clock, no file access."""
from __future__ import annotations

import math

from . import indicators as I
from .common import fx


def last_sessions(S, rules: dict) -> dict:
    ls = rules["last_sessions"]
    n, m = ls["sessions"], ls["previous_sessions"]
    dec_n = rules["data"]["compare_decimals"]
    t = len(S) - 1
    cols = ls["columns"]
    ma_cols = {f"ma{p}": p for p in ls["ma_periods"]}
    rows = []
    for i in range(t - n + 1, t + 1):
        row = {"date": S.dates[i]}
        for c in cols:
            row[c] = getattr(S, c)[i]
        for name, p in ma_cols.items():
            row[name] = I.sma_at(S.close, p, i)
        rows.append(row)
    missing = []
    for c in list(cols) + list(ma_cols):
        dates = [r["date"] for r in rows if r[c] is None]
        if dates:
            missing.append({"column": c, "dates": dates, "reason": ls["missing_text"].format(column=c, n=len(dates))})

    close, vol = S.close, S.volume
    base = t - n
    if ls["price_change_basis"] == "close_vs_last_close_before":
        now, then = close[t], close[base]
    else:                                                    # mean_close_vs_mean_close_before (the alternative reading)
        now, then = math.fsum(close[t - n + 1:t + 1]) / n, math.fsum(close[base - m + 1:base + 1]) / m
    price_change = now / then - 1.0
    pc = fx(price_change, dec_n)
    p_key = "flat" if abs(pc) < ls["price_flat_below"] else ("up" if pc > 0 else "down")
    recent = vol[t - n + 1:t + 1]
    before = vol[base - m + 1:base + 1]
    v_mean, v_before = math.fsum(recent) / n, math.fsum(before) / m
    if v_before > 0:
        vc = fx(v_mean / v_before - 1.0, dec_n)
        v_key = "unchanged" if abs(vc) < ls["volume_unchanged_below"] else ("up" if vc > 0 else "down")
        v_change, v_reason = v_mean / v_before - 1.0, None
    else:
        v_change, v_key, v_reason = None, None, ls["volume_undefined_text"]
    labels = ls["labels_docx"]
    return {
        "sessions": rows,
        "missing": missing,
        "compare": {
            "sessions": n, "previous_sessions": m,
            "first_date_before": S.dates[base - m + 1], "last_date_before": S.dates[base],
            "price": {"basis": ls["price_change_basis"], "value": now, "value_before": then, "change": price_change,
                      "flat_below": ls["price_flat_below"], "key": p_key, "label_docx": labels.get(p_key)},
            "volume": {"basis": ls["volume_change_basis"], "mean": v_mean, "mean_before": v_before,
                       "change": v_change, "unchanged_below": ls["volume_unchanged_below"], "key": v_key,
                       "label_docx": None if v_key is None else labels.get(v_key), "reason": v_reason},
        },
    }
