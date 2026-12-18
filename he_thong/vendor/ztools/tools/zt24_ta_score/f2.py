"""ZT-24 khối `f2` (SPEC-04, việc T09; PROVISIONAL): số của mẫu báo cáo F2 mà vai PTKT trả, tính từ đúng chuỗi giá và chuỗi VN-Index
bộ chấm đã đọc. Chỉ chạy khi bộ quy tắc có mục `f2` (ta_score.ruleset@0.3.0); bộ quy tắc mặc định 0.2.0 không có mục này nên kết quả
của công cụ giữ nguyên từng byte (ví dụ, băm và gói bàn giao G-24 không đổi).

Năm phần, mỗi phần `state` ok hoặc missing kèm `reason` tiếng Việt (một phần thiếu không chặn phần khác):

  performance  thay đổi giá YTD, 1 tháng, 3 tháng, 12 tháng của mã và của VN-Index cùng gốc, và chênh lệch (port của engine khoá
               0.6.4, tools/fullreport/facts/price.py perf_block và index_block): gốc k tháng là phiên cuối cùng có ngày ≤ ngày chốt
               trừ k tháng lịch (chuỗi bắt đầu sau mốc ≤ `approx_days` ngày thì lấy phiên đầu, `approx` true); gốc YTD là phiên cuối
               cùng ≤ 31/12 năm trước; VN-Index là phiên ≤ ngày gốc / ngày chốt, lệch tối đa `index_max_gap_days` ngày.
  range_52w    cao và thấp 52 tuần: các phiên có ngày > ngày chốt − `weeks` tuần, theo giá cao / thấp trong phiên đã điều chỉnh
               (`basis` high_low) hoặc giá đóng cửa (`close`); chuỗi ngắn hơn cửa sổ thì missing.
  adtv_3m      khối lượng bình quân các phiên có ngày > ngày chốt − `months` tháng lịch; một phiên trong cửa sổ thiếu khối lượng thì
               missing (không lấp).
  chart_12m    chuỗi gốc 100 của mã và VN-Index từ phiên gốc 12 tháng: phiên gốc, phiên cuối của mỗi tuần (thứ Hai đến Chủ nhật) sau
               đó, và phiên chốt.
  scenarios    ba kịch bản hành động theo bộ quy tắc PTKT hiện tại (SPEC-04, D12 đã chốt): cơ sở = từ biên dưới hỗ trợ 1 đến biên trên
               kháng cự 1; tăng = vượt biên trên kháng cự 1, hướng tới kháng cự 2, cắt lỗ là mức dừng lỗ của bộ chấm; giảm = đóng cửa
               dưới biên dưới hỗ trợ 1, hướng tới hỗ trợ 2. Kịch bản hiệu lực theo giá đóng cửa. Kết quả bứt phá của bộ chấm cho biết tín hiệu nghiêng về kịch bản nào.
               Không có hỗ trợ 1 ("Cấu trúc đáy bị phá") và khoá `d5.enabled` bật (PROVISIONAL · chờ chốt D5): hỗ trợ tạm là vùng quanh
               mức gần giá hơn giữa đáy 52 tuần (khi dưới giá) và giá − `atr_multiple` × ATR `atr_period` phiên; hỗ trợ 2 tạm là cùng
               luật áp từ biên dưới hỗ trợ 1 tạm (`second_level`). Độ rộng vùng ± `zones.half_width_atr` ATR14 như vùng của bộ chấm.

Không đổi điểm, mức, vùng, R:R, mục tiêu hay mức dừng lỗ của bộ chấm (ZT-26, ZT-27 đọc các trường cũ). Thuần: không đồng hồ, không
ngẫu nhiên, không đọc tệp."""
from __future__ import annotations

import bisect
import datetime as dt
import math

from . import indicators as I

PERIODS = ("ytd", "m1", "m3", "m12")
MONTHS = {"m1": 1, "m3": 3, "m12": 12}


# ------------------------------------------------------------------------------------------------------------------ ngày
def minus_months(d: dt.date, k: int) -> dt.date:
    """Port của engine (_minus_months): cùng ngày của tháng trước k tháng, ngày lớn hơn số ngày của tháng thì lấy ngày cuối tháng."""
    y, m = d.year, d.month - k
    while m <= 0:
        m += 12
        y -= 1
    last = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return dt.date(y, m, min(d.day, last))


def _day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def on_or_before(dates: list[str], target: str) -> int | None:
    """Chỉ số của phiên cuối cùng có ngày ≤ target, None khi không có."""
    i = bisect.bisect_right(dates, target) - 1
    return i if i >= 0 else None


class IndexSeries:
    """VN-Index của bộ chấm (ngày → giá đóng cửa, None là giá không dùng được), tra phiên ≤ một ngày, lệch tối đa `gap` ngày."""

    def __init__(self, index: dict | None, gap: int):
        self.ok = bool(index)
        self.dates = sorted(d for d, v in (index or {}).items() if v is not None)
        self.close = {d: (index or {})[d] for d in self.dates}
        self.gap = gap

    def at(self, day: str):
        if not self.ok:
            return None
        i = on_or_before(self.dates, day)
        if i is None:
            return None
        d = self.dates[i]
        if (_day(day) - _day(d)).days > self.gap:
            return None
        return d, self.close[d]


# ---------------------------------------------------------------------------------------------------------- diễn biến giá
def _missing(reason: str, **kw) -> dict:
    return {"state": "missing", "reason": reason, **kw}


def performance(dates, close, ix: IndexSeries, cfg: dict, texts: dict) -> dict:
    t = len(dates) - 1
    last_d, last_c = dates[t], close[t]
    d_last = _day(last_d)
    il = ix.at(last_d)
    out = {"basis": cfg["basis"], "last_date": last_d, "last_close": last_c,
           "index": {"available": ix.ok, "last_date": il[0] if il else None, "last_close": il[1] if il else None}, "periods": {}}
    for k in PERIODS:
        if k == "ytd":
            target, approx_ok = f"{d_last.year - 1}-12-31", False
        else:
            target, approx_ok = minus_months(d_last, MONTHS[k]).isoformat(), True
        b = on_or_before(dates, target)
        approx = False
        if b is None and approx_ok and (_day(dates[0]) - _day(target)).days <= cfg["approx_days"]:
            b, approx = 0, True
        if b is None:
            out["periods"][k] = _missing(texts["perf_short"].format(target=target), target=target)
            continue
        rec = {"state": "ok", "target": target, "base_date": dates[b], "base_close": close[b], "approx": approx,
               "change": last_c / close[b] - 1.0}
        ib = ix.at(dates[b])
        if not ix.ok:
            rec["index"] = _missing(texts["index_absent"])
        elif il is None or ib is None:
            rec["index"] = _missing(texts["index_gap"].format(days=ix.gap))
        else:
            ch = il[1] / ib[1] - 1.0
            rec["index"] = {"state": "ok", "base_date": ib[0], "base_close": ib[1], "change": ch}
            rec["relative"] = rec["change"] - ch
        out["periods"][k] = rec
    return out


def range_52w(dates, high, low, close, cfg: dict, texts: dict) -> dict:
    t = len(dates) - 1
    start = (_day(dates[t]) - dt.timedelta(weeks=cfg["weeks"])).isoformat()
    if dates[0] > start:
        return _missing(texts["range_short"].format(weeks=cfg["weeks"], first=dates[0]), window_after=start)
    idx = [i for i in range(t + 1) if dates[i] > start]
    hi_s, lo_s = (high, low) if cfg["basis"] == "high_low" else (close, close)
    i_hi = max(idx, key=lambda i: (hi_s[i], i))            # cùng giá: phiên gần nhất
    i_lo = min(idx, key=lambda i: (lo_s[i], -i))
    return {"state": "ok", "basis": cfg["basis"], "window_after": start, "window_start": dates[idx[0]], "window_end": dates[t],
            "sessions": len(idx), "high": {"value": hi_s[i_hi], "date": dates[i_hi]}, "low": {"value": lo_s[i_lo], "date": dates[i_lo]}}


def adtv(dates, volume, cfg: dict, texts: dict, volume_basis: str) -> dict:
    t = len(dates) - 1
    start = minus_months(_day(dates[t]), cfg["months"]).isoformat()
    if dates[0] > start:
        return _missing(texts["adtv_short"].format(first=dates[0]), window_after=start)
    idx = [i for i in range(t + 1) if dates[i] > start]
    gaps = [dates[i] for i in idx if volume[i] is None]
    if gaps:
        return _missing(texts["adtv_gap"].format(n=len(gaps), first=gaps[0], last=gaps[-1]), window_after=start, sessions=len(idx))
    return {"state": "ok", "window_after": start, "window_start": dates[idx[0]], "window_end": dates[t], "sessions": len(idx),
            "value": math.fsum(volume[i] for i in idx) / len(idx), "volume_basis": volume_basis}


def chart_12m(dates, close, ix: IndexSeries, perf: dict, cfg: dict, texts: dict) -> dict:
    p12 = perf["periods"].get("m12") or {}
    if p12.get("state") != "ok":
        return _missing(texts["chart_no_base"])
    b = dates.index(p12["base_date"])
    base_c = close[b]
    ib = ix.at(dates[b])
    keep = [b]
    last_of_week: dict[tuple, int] = {}
    for i in range(b + 1, len(dates)):
        iso = _day(dates[i]).isocalendar()
        last_of_week[(iso[0], iso[1])] = i
    keep += sorted(last_of_week.values())
    points = []
    for i in keep:
        pt = {"date": dates[i], "close": close[i], "stock": close[i] / base_c * cfg["base"]}
        iv = ix.at(dates[i]) if ib is not None else None
        if iv is None:
            pt.update(vni=None, vni_state="missing")
        else:
            pt.update(vni=iv[1] / ib[1] * cfg["base"], vni_close=iv[1], vni_date=iv[0], vni_state="ok")
        points.append(pt)
    return {"state": "ok", "base": cfg["base"], "frequency": cfg["frequency"], "base_date": dates[b], "base_close": base_c,
            "index_base_date": ib[0] if ib else None, "index_base_close": ib[1] if ib else None,
            "index_reason": None if ib else (texts["index_absent"] if not ix.ok else texts["index_gap"].format(days=ix.gap)),
            "points": points}


# ------------------------------------------------------------------------------------------------------------- kịch bản
def _v(value, frm: str) -> dict:
    return {"state": "ok", "value": value, "from": frm}


def d5_level(ref: float, lo52, atr: float, mult: float, half: float, tag: str) -> dict:
    """Mức gần `ref` hơn giữa đáy 52 tuần (khi dưới `ref`) và ref − mult × ATR; vùng ± half quanh mức đó."""
    cands = [{"from": "atr", "value": ref - mult * atr}]
    if lo52 is not None and lo52 < ref:
        cands.append({"from": "lo52", "value": lo52})
    pick = max(cands, key=lambda c: (c["value"], c["from"] == "lo52"))
    lv = pick["value"]
    return {"level": lv, "from": pick["from"], "ref": ref, "candidates": cands, "lo": lv - half, "hi": lv + half, "centre": lv, "tag": tag}


def scenarios(zones: dict, rr: dict, out: dict, close: float, atr14: float, atr_d5, lo52, rules: dict) -> dict:
    f = rules["f2"]
    sc, T = f["scenarios"], f["texts"]
    d5c = sc["d5"]
    half = rules["zones"]["half_width_atr"] * atr14
    ht1, ht2, kc1, kc2 = (zones.get(k) for k in ("ht1", "ht2", "kc1", "kc2"))
    d5 = {"enabled": bool(d5c["enabled"]), "status": d5c["status"], "applies": False}
    s1, s2 = ht1, ht2
    s1_from, s2_from = "ht1", "ht2"
    if ht1 is None and d5c["enabled"]:
        if atr_d5 is None:
            d5["reason"] = T["d5_no_atr"]
        else:
            a = d5_level(close, lo52, atr_d5, d5c["atr_multiple"], half, "ht1")
            d5.update(applies=True, atr=atr_d5, atr_period=d5c["atr_period"], atr_multiple=d5c["atr_multiple"], half_width=half, ht1=a)
            s1, s1_from = a, "d5.ht1"
            if ht2 is None and d5c["second_level"]:
                b = d5_level(a["lo"], lo52, atr_d5, d5c["atr_multiple"], half, "ht2")
                d5["ht2"] = b
                s2, s2_from = b, "d5.ht2"
    no_s1 = T["no_ht1_d5"] if d5c["enabled"] else T["no_ht1"]
    base = {"lo": _v(s1["lo"], f"{s1_from}.lo") if s1 else _missing(no_s1),
            "hi": _v(kc1["hi"], "kc1.hi") if kc1 else _missing(T["no_kc1"])}
    if rr.get("stop") is not None:
        stop = _v(rr["stop"], "rr.stop")
    elif s1 is not None and s1_from.startswith("d5"):
        stop = _v(s1["lo"], f"{s1_from}.lo")
    else:
        stop = _missing(no_s1)
    bull = {"trigger": _v(kc1["hi"], "kc1.hi") if kc1 else _missing(T["no_kc1"]),
            "target_lo": _v(kc2["lo"], "kc2.lo") if kc2 else _missing(T["no_kc2"]),
            "target_hi": _v(kc2["hi"], "kc2.hi") if kc2 else _missing(T["no_kc2"]),
            "stop": stop}
    no_s2 = T["no_ht2"] if s1 is not None else no_s1
    bear = {"trigger": _v(s1["lo"], f"{s1_from}.lo") if s1 else _missing(no_s1),
            "support_lo": _v(s2["lo"], f"{s2_from}.lo") if s2 else _missing(no_s2),
            "support_hi": _v(s2["hi"], f"{s2_from}.hi") if s2 else _missing(no_s2)}
    up, down = bull["trigger"].get("value"), bear["trigger"].get("value")
    if up is not None and close > up:
        active, why, why_vi = "bull", "PRICE_ABOVE_TRIGGER", "giá đóng cửa đã vượt mức giá xác nhận xu hướng tăng"
    elif down is not None and close < down:
        active, why, why_vi = "bear", "PRICE_BELOW_TRIGGER", "giá đóng cửa đã xuống dưới mức giá xác nhận xu hướng giảm"
    else:
        active, why, why_vi = "base", "DEFAULT_BASE", "giá đóng cửa còn trong vùng giá cơ sở"

    # Lấy biên dưới của vùng mục tiêu và giả định vào tại mức giá kích hoạt tăng. Tỷ lệ tính trước chi phí giao dịch.
    target, stop_px = bull["target_lo"].get("value"), stop.get("value")
    if None in (up, target, stop_px):
        bull["reward_risk"] = _missing("thiếu mức giá vào, vùng mục tiêu hoặc mức cắt lỗ")
    elif not stop_px < up <= target:
        bull["reward_risk"] = _missing("các mức giá không xác định được tỷ lệ lời trên lỗ")
    else:
        bull["reward_risk"] = _v((target - up) / (up - stop_px), "scenario_bull")

    vmin = rules["breakout"]["outcome"]["votes_min"]
    if out["kind"] == "supports_kc1_break":
        tilt, tilt_why = "bull", "BREAKOUT_SUPPORTS_KC1"
    elif out["kind"] == "warns_ht1_break":
        tilt, tilt_why = "bear", "BREAKOUT_WARNS_HT1"
    elif ht1 is None and out["total"] <= -vmin:
        tilt, tilt_why = "bear", "NO_HT1_VOTES_AGAINST"
    else:
        tilt, tilt_why = "base", "DEFAULT_BASE"
    return {"base": base, "bull": bull, "bear": bear, "active": active, "active_reason": why, "active_reason_vi": why_vi,
            "tilt": tilt, "tilt_reason": tilt_why, "tilt_reason_vi": T["active_reasons"][tilt_why],
            "breakout_total": out["total"], "breakout_outcome": out["kind"],
            "d5": d5, "provisional": [k for k, on in (("D5", d5["applies"]),) if on]}


# ------------------------------------------------------------------------------------------------------------------ khối
def compute(S, index: dict | None, volume_basis: str, zones: dict, rr: dict, out: dict, atr14: float, rules: dict) -> dict:
    """Khối `f2` của kết quả (chỉ gọi khi bộ quy tắc có mục `f2`)."""
    f = rules["f2"]
    T = f["texts"]
    dates, high, low, close, vol = S.dates, S.high, S.low, S.close, S.volume
    t = len(dates) - 1
    ix = IndexSeries(index, f["performance"]["index_max_gap_days"])
    perf = performance(dates, close, ix, f["performance"], T)
    r52 = range_52w(dates, high, low, close, f["range_52w"], T)
    av = adtv(dates, vol, f["adtv"], T, volume_basis)
    ch = chart_12m(dates, close, ix, perf, f["chart"], T)
    p = f["scenarios"]["d5"]["atr_period"]
    atr_s = I.atr_series(high, low, close, p)
    atr_d5 = atr_s[t]
    lo52 = r52["low"]["value"] if r52["state"] == "ok" else None
    sc = scenarios(zones, rr, out, close[t], atr14, atr_d5, lo52, rules)
    return {"ruleset_section": "f2", "status": f["status"], "as_of": dates[t], "performance": perf, "range_52w": r52, "adtv_3m": av,
            "chart_12m": ch, "atr": {"period": p, "value": atr_d5}, "scenarios": sc}


def check(rules: dict) -> list[tuple[str, str]]:
    """Quan hệ của mục `f2` mà lược đồ của bộ quy tắc không nêu (lược đồ ta_score.ruleset@1 cho phép mục thêm): thiếu khoá hoặc sai
    kiểu thì bộ quy tắc bị từ chối RULESET_INVALID."""
    f = rules.get("f2")
    if f is None:
        return []
    bad = []
    need = {"status": str, "performance": dict, "range_52w": dict, "adtv": dict, "chart": dict, "scenarios": dict, "texts": dict}
    for k, ty in need.items():
        if not isinstance(f.get(k), ty):
            bad.append((f"f2.{k}", f"thiếu hoặc không phải {ty.__name__}"))
    if bad:
        return bad
    pf = f["performance"]
    for k in ("approx_days", "index_max_gap_days"):
        if not isinstance(pf.get(k), int) or pf[k] < 0:
            bad.append((f"f2.performance.{k}", "phải là số nguyên không âm"))
    if f["range_52w"].get("basis") not in ("high_low", "close") or not isinstance(f["range_52w"].get("weeks"), int):
        bad.append(("f2.range_52w", "basis là high_low hoặc close, weeks là số nguyên"))
    if not isinstance(f["adtv"].get("months"), int) or f["adtv"]["months"] < 1:
        bad.append(("f2.adtv.months", "phải là số nguyên dương"))
    if not isinstance(f["chart"].get("base"), (int, float)) or f["chart"].get("frequency") != "weekly":
        bad.append(("f2.chart", "base là số, frequency là weekly"))
    d5 = (f["scenarios"].get("d5") or {})
    if not (isinstance(d5.get("enabled"), bool) and isinstance(d5.get("second_level"), bool) and isinstance(d5.get("atr_period"), int)
            and d5["atr_period"] >= 1 and isinstance(d5.get("atr_multiple"), (int, float)) and d5["atr_multiple"] > 0
            and isinstance(d5.get("status"), str)):
        bad.append(("f2.scenarios.d5", "cần enabled, second_level (bool), atr_period (nguyên dương), atr_multiple (dương), status"))
    for k in ("perf_short", "index_absent", "index_gap", "range_short", "adtv_short", "adtv_gap", "chart_no_base", "no_ht1", "no_ht1_d5",
              "no_kc1", "no_kc2", "no_ht2", "d5_no_atr", "active_reasons"):
        if k not in f["texts"]:
            bad.append((f"f2.texts.{k}", "thiếu câu"))
    ar = f["texts"].get("active_reasons") or {}
    for k in ("BREAKOUT_SUPPORTS_KC1", "BREAKOUT_WARNS_HT1", "NO_HT1_VOTES_AGAINST", "DEFAULT_BASE"):
        if k not in ar:
            bad.append((f"f2.texts.active_reasons.{k}", "thiếu câu"))
    return bad


__all__ = ["compute", "check", "minus_months"]
