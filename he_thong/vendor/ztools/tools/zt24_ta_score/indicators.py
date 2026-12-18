"""ZT-24 indicators: SMA, Wilder RSI / ATR / DMI, standard MACD, on plain lists of floats (oldest first). Pure functions, no clock, no
randomness. The arithmetic is written out here and checked against an independent implementation in native/oracle/report2p_ta_indicators.py.

Conventions (PROVISIONAL, K-ta_score-5; the document says "Wilder" and "standard 12-26-9" but not how the first average is seeded):
- SMA(n) at index i is fsum(x[i-n+1..i]) / n, defined from i = n-1.
- Wilder average of n values x: the first average is the plain mean of the first n values, then avg_i = (avg_(i-1) * (n-1) + x_i) / n.
  RSI, ATR and the DMI smoothing use the changes / true ranges from index 1 on (index 0 has no previous close), so the first value is at
  index n.
- EMA(n): the first value is the plain mean of the first n values, then ema_i = ema_(i-1) + 2/(n+1) * (x_i - ema_(i-1)). MACD line = EMA(fast)
  - EMA(slow) from index slow-1; the signal line is EMA(signal) of the MACD line seeded the same way; histogram = MACD - signal.
- True range at i >= 1: max(H-L, |H-C_prev|, |L-C_prev|).
"""
from __future__ import annotations

import math


def sma_at(values, n: int, i: int):
    """Mean of values[i-n+1..i], or None when fewer than n values end at i."""
    if i < n - 1 or i >= len(values):
        return None
    return math.fsum(values[i - n + 1:i + 1]) / n


def sma_series(values, n: int):
    return [sma_at(values, n, i) for i in range(len(values))]


def wilder_average(xs, n: int):
    """Wilder smoothing of xs[1:] (xs[0] is unused: the first change / true range needs a previous close). Result aligned with xs:
    None before index n, the mean of xs[1..n] at index n, then the recursion."""
    out = [None] * len(xs)
    if len(xs) <= n:
        return out
    avg = math.fsum(xs[1:n + 1]) / n
    out[n] = avg
    for i in range(n + 1, len(xs)):
        avg = (avg * (n - 1) + xs[i]) / n
        out[i] = avg
    return out


def rsi_series(closes, n: int):
    """Wilder RSI. None before index n; 100 when the average loss is 0 and the average gain is positive; 0 in the mirror case. Both
    averages 0 (no move at all) gives None: the tool refuses rather than invent a value (K-ta_score-5)."""
    gains = [0.0] + [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [0.0] + [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = wilder_average(gains, n), wilder_average(losses, n)
    out = []
    for g, l in zip(ag, al):
        if g is None:
            out.append(None)
        elif l == 0.0:
            out.append(None if g == 0.0 else 100.0)
        else:
            out.append(100.0 - 100.0 / (1.0 + g / l))
    return out


def true_range(highs, lows, closes):
    """TR aligned with the inputs; index 0 has no previous close and is H-L (it is never used by the Wilder averages)."""
    tr = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return tr


def atr_series(highs, lows, closes, n: int):
    return wilder_average(true_range(highs, lows, closes), n)


def dmi_series(highs, lows, closes, n: int):
    """(+DI, -DI) series, Wilder, no ADX. +DM_i = up if up > down and up > 0 else 0 (up = H_i - H_(i-1), down = L_(i-1) - L_i); -DM_i
    = down if down > up and down > 0 else 0; DI = 100 * smoothed DM / smoothed TR. None before index n, or where the smoothed TR is 0."""
    plus, minus = [0.0], [0.0]
    for i in range(1, len(closes)):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        plus.append(up if (up > down and up > 0.0) else 0.0)
        minus.append(down if (down > up and down > 0.0) else 0.0)
    sp, sm, st = wilder_average(plus, n), wilder_average(minus, n), wilder_average(true_range(highs, lows, closes), n)
    pdi, mdi = [], []
    for a, b, t in zip(sp, sm, st):
        if a is None or t is None or t == 0.0:
            pdi.append(None)
            mdi.append(None)
        else:
            pdi.append(100.0 * a / t)
            mdi.append(100.0 * b / t)
    return pdi, mdi


def ema_series(values, n: int, first: int = 0):
    """EMA of values[first:], seeded with the plain mean of its first n values; None before first+n-1. `values` may start with Nones
    only before `first`."""
    out = [None] * len(values)
    if len(values) - first < n:
        return out
    ema = math.fsum(values[first:first + n]) / n
    out[first + n - 1] = ema
    k = 2.0 / (n + 1)
    for i in range(first + n, len(values)):
        ema = ema + k * (values[i] - ema)
        out[i] = ema
    return out


def macd_series(closes, fast: int, slow: int, signal: int):
    """(macd line, signal line, histogram) aligned with closes; None where undefined."""
    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    line = [None if (a is None or b is None) else a - b for a, b in zip(ef, es)]
    first = slow - 1                                                    # the line exists from the slow EMA's first value
    sig = ema_series([x if x is not None else 0.0 for x in line], signal, first)
    hist = [None if (m is None or s is None) else m - s for m, s in zip(line, sig)]
    return line, sig, hist
