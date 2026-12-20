"""Từ ngành, dự phóng và lịch sử bội số, chọn P/E hoặc P/B và tính FA."""

from datetime import date, timedelta

from ..cau_hinh import P, KHOANG
from . import co_phieu, du_phong, so_lieu as dg


def tang_truong(snap, fc):
    """Chỉ nhận báo cáo năm trong chính bộ dữ liệu đã dùng cho L1."""
    path = snap["qm"] / "data" / (snap["ticker"].lower() + "_is.csv")
    cutoff = date.fromisoformat(snap["data_as_of"])
    points = {}
    for r in dg.rows(path):
        if r.get("STATUS") != "1" or r.get("LENGTH_REPORT") != "5":
            continue
        try:
            end, public, update = (
                date.fromisoformat((x or "")[:10])
                for x in (r.get("END_DATE"), r.get("PUBLIC_DATE"), r.get("UPDATE_DATE") or r.get("CREATE_DATE"))
            )
        except ValueError:
            continue
        if end <= public < cutoff and max(end + timedelta(days=P["tre_nam"]), update) <= cutoff:
            points[end.year] = dg.num(fc["npat_parent"].get(f"{end.year}A"))
    return dg.tang_truong(points)


def tinh_huong(fc, methods, negative, family, year):
    profit = fc.get("npat_parent") or {}
    cur, prev = dg.num(profit.get(f"{year}F")), dg.num(profit.get(f"{year - 1}A", profit.get(f"{year - 1}F")))
    yoy = dg.num((fc.get("npat_yoy") or {}).get(f"{year}F"))
    g = dg.num(fc.get("eps_forward_growth"))
    loss = (dg.num(fc.get("eps_forward")) or 0) <= 0 or negative
    if not methods:
        return "T1", loss
    if family == "bank":
        return "T2", loss
    volatile = (
        loss
        or not -0.3 <= (g or 0) <= 0.5
        or abs(yoy or 0) > 1
        or (cur is not None and prev is not None and (prev <= 0 < cur or cur <= 0 < prev))
        or (dg.num(fc.get("past_npat_yoy_std")) or 0) > P["nguong_std"]
    )
    return ("T3" if volatile else "T4"), loss


def ngan_hang(pp, a, t, below, ramp, ke, volatile):
    """Pha bội số theo ROE với giá trị nội tại đã chặn trong P10–P90."""
    w = 0 if below else float(ramp.get("he_so_nang") or 0)
    if t < a["p10"]:
        x = a["p10"]
    elif t > a["p50"]:
        lo = round(a["p50"] + P["he_so_nang"] * (t - a["p50"]), 4)
        x = lo + w * (min(t, a["p75"]) - lo)
    else:
        x = t + w * max(0.0, a["p25" if volatile else "p50"] - t)
    if below:
        x = min(x, t)
    roe = dg.num(ramp.get("roe_12t_toi"))
    iw = float(ramp.get("trong_so_noi_tai") or 0)
    if iw and ke > 0 and (pp == "pe" or roe is not None):
        intrinsic = (1 if pp == "pe" else roe) / ke
        x = (1 - iw) * x + iw * min(max(intrinsic, a["p10"]), a["p90"])
    return min(x, t) if below else x


def boi_so(pp, a, t, fc, rules, ke, year):
    roe = dg.num((fc.get("roe") or {}).get(year + "F"))
    ramp = rules.get("roe_ramp")
    if pp == "pe" and "roe_pe" in rules:
        roe = dg.num(rules["roe_pe"].get(year))
        ramp = rules.get("roe_ramp_pe", ramp)
    below = roe is not None and roe < ke
    volatile = (dg.num(fc.get("past_npat_yoy_std")) or 0) > P["nguong_std"]
    if ramp:
        return ngan_hang(pp, a, t, below, ramp, ke, volatile)
    growth = dg.num(fc.get("eps_forward_growth"))
    high = growth is not None and growth >= float(rules.get("eps_growth_min", 0.20))
    mid = a["p50"]
    today = a.get("today") or 0
    raised = round(mid + P["he_so_nang"] * (today - mid), 4) if today > mid else mid
    if below:
        return min(raised, t) if t > mid else t
    if t < a["p10"]:
        return a["p10"]
    if t > mid:
        return min(t, a["p75"]) if high else raised
    return max(t, a["p25" if volatile else "p50"]) if high else t


def dinh_gia(snap, books, model):
    if books is None:
        return du_phong.thay_the(snap, 3)
    fc, anchors, methods, rules = co_phieu.inputs(snap, model, books)
    year = snap["data_as_of"][:4]
    th, loss = tinh_huong(fc, methods, model["loss"], model["family"], int(year))
    if th == "T1":
        return du_phong.thay_the(snap, 2)
    if th == "T4" and "pe" in methods:
        pp = "pe"
    elif "pb" in methods:
        pp = "pb"
    elif th == "T3" and (loss or snap.get("sector_key") in ("realestate", "securities", "insurance")):
        return du_phong.thay_the(snap)
    else:
        pp = "pe"
    beta = dg.num(snap["market"].get("beta_2y"))
    beta = beta if beta and 0.3 <= beta <= 2.5 else 1.0
    ke = round(P["rf"] + beta * P["erp"], 4)
    a = anchors[pp]
    anchor = round(a["p50"] / (1 + tang_truong(snap, fc)), 4) if pp == "pe" else a["p50"]
    mult = round(float(boi_so(pp, a, anchor, fc, rules, ke, year)), 4)
    fa = mult * float(methods[pp])
    if KHOANG[0] <= fa / snap["price"] <= KHOANG[1]:
        return fa
    return du_phong.thay_the(snap)
