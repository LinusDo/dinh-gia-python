"""Từ bảng năm và quý của L1 cùng dữ liệu thị trường, tính EPS, BVPS, ROE và các phân vị P/E, P/B.

Bảng L1 tính bằng tỷ đồng, số cổ phiếu bằng triệu, nên EPS và BVPS ra đồng/cổ phiếu. Dùng Decimal để làm tròn như L1.
"""

import statistics
from decimal import Context, Decimal as D, ROUND_HALF_EVEN, localcontext
from . import mo_hinh, so_lieu as dg, so_sach
from ..cau_hinh import P
from ..du_phong.cong_ty_me import cau_hinh as cau_hinh_me
from ..du_phong.du_lieu import ngay_cuoi_quy

CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)


def rounded(x, n):
    return D(str(x)).quantize(D(1).scaleb(-n), rounding=ROUND_HALF_EVEN, context=CONTEXT)


def series(table, line):
    row = next(r for r in table["rows"] if r["line_id"] == line)
    return dict(zip(table["columns"], row["values"], strict=True))


def growth_std(growth):
    if len(growth) < 3:
        return None
    center = statistics.median(growth.values())
    errors = {y: abs(x - center) for y, x in growth.items()}
    year = max(errors, key=lambda y: (errors[y], y))
    mad = statistics.median(errors.values())
    scale = D(str(P["he_so_mad"])) * mad
    if errors[year] > (D(str(P["nguong_z"])) * scale if mad else D("0.01")):
        del growth[year]
    return rounded(statistics.stdev(growth.values()), 4)


def anchors(path, day, price, eps):
    start = so_sach.cua_so(day, P["nam"])
    history = [r for r in dg.rows(path) if start <= (r.get("date") or "") < day]
    result = {}
    for key in ("pe", "pb"):
        if key == "pe" and (eps is None or eps <= 0):
            continue
        pairs = sorted((r["date"], D(r[key])) for r in history if (r.get(key) or "").strip() and D(r[key]) > 0)
        if len(pairs) < P["phien_toi_thieu"]:
            continue
        xs = [x for _, x in pairs]
        a = {f"p{q}": float(rounded(so_sach.pctile(xs, D(q) / 100), 4)) for q in (10, 25, 50, 75, 90)}
        a["today"] = float(rounded(D(str(price)) / eps if key == "pe" else xs[-1], 4))
        result[key] = a
    return result


def one_off(model, y):
    if model["rebased"] or model["family"] == "bank":
        return D(0)

    def v(k):
        return D(series(model["annual"], k)[y + " F"])

    tax = min(1, max(0, -v("income_tax") / v("pbt"))) if v("pbt") > 0 else 0
    mi = min(1, max(0, v("npat_minority") / v("npat"))) if v("npat") > 0 else 0
    total = sum(
        D(x) * (1 if k == "jv_associates" else 1 - tax) for k, q, x in model["one_offs"] if q.startswith(y)
    )
    return total * (1 - mi)


def cong_ty_me(model):
    """True khi bảng dự phóng theo cách công ty mẹ: có kết quả kinh doanh, không có vốn chủ dự phóng."""
    return bool((model.get("cong_ty_me") or {}).get("ap_dung"))


def bvps_hien_tai(model, n, capital):
    """BVPS hiện tại: vốn chủ công ty mẹ quý thực tế cuối (cộng vốn góp mới nếu có) / số cổ phiếu, như nền tảng G338."""
    quy = [x for c, x in series(model["quarterly"], "equity_parent").items() if c.endswith(" A") and x is not None]
    if not quy:
        raise ValueError("Thiếu vốn chủ quý thực tế của mã công ty mẹ")
    return rounded((D(quy[-1]) + (D(str(capital)) if capital else 0)) * 1000 / n, 2)


def book(snap, model):
    root = snap["bundle_dir"]
    market = snap["market"]
    n = D(str(snap["basis"]["million"]))
    years = [c[:4] for c in model["annual"]["columns"] if c.endswith(" F")]
    equity = {
        c[:4]: D(x) for c, x in series(model["annual"], "equity_parent").items() if x is not None and "T" not in c
    }
    capital = None
    if "equity_fiin_bn" in market:
        reports = dg.rows(root / "fundamentals_quarterly.csv") + dg.rows(root / "fundamentals_annual.csv")
        capital = dg.von_gop_moi(market, reports, model["last"])
    if cong_ty_me(model):
        # Không có vốn chủ dự phóng: năm nào còn LNST mẹ thì BVPS = BVPS hiện tại (cách tính 12 tháng tới ở `inputs`).
        years = [y for y in years if series(model["annual"], "npat_parent")[y + " F"] is not None]
        bvps = dict.fromkeys(years, bvps_hien_tai(model, n, capital))
        return years, equity, equity.copy(), bvps
    adjusted = equity.copy()
    dps = D(str(mo_hinh.dividend(snap)[0]))
    last = model["last"]
    end = ngay_cuoi_quy(last)
    paid = sum(
        (D(str(e["dps"])) for e in mo_hinh.dividend_events(snap) if years[0] + "-01-01" <= e["ex"] <= end), D(0)
    )
    bvps, extra = {}, D(0)
    for y in years:
        if capital:
            adjusted[y] += D(str(capital))
        if y not in model["dividends"]:
            extra += dps - (min(dps, paid) if y == years[0] else 0)
        bvps[y] = rounded(adjusted[y] * 1000 / n - extra, 2)
    return years, equity, adjusted, bvps


def _roe(loi_nhuan, von_chu):
    # ROE năm = lợi nhuận / vốn chủ bình quân đầu và cuối năm.
    return {
        y: loi_nhuan[y] * 2 / total
        for y in sorted(loi_nhuan)
        if y in von_chu and (prev := str(int(y) - 1)) in von_chu and (total := von_chu[y] + von_chu[prev]) > 0
    }


def _tong_trong_so(trong_so, gia_tri):
    """Bình quân gia quyền các năm theo số quý trọn còn lại trong 12 tháng tới (`so_lieu.weights`). Thiếu năm thì trả None."""
    if trong_so.keys() <= gia_tri.keys():
        return sum(gia_tri[y] * w for y, w in trong_so.items())


def _quy_tac_roe(roe_ky, roe_dieu_chinh, trong_so, years):
    """Hệ số nâng bội số ngân hàng: ROE 12 tháng tới cao hơn trung vị năm năm gần nhất bao nhiêu phần 20%."""
    toi = _tong_trong_so(trong_so, roe_ky)
    hist = [roe_dieu_chinh[y] for y in sorted(roe_dieu_chinh) if y not in years][-5:]
    med = statistics.median(hist) if len(hist) >= 2 else None
    buoc = D(str(P["tang_roe_day_nang"]))
    w = 0 if toi is None or not med or med <= 0 else min(1, max(0, (toi / med - 1) / buoc))
    return dict(
        roe_12t_toi=None if toi is None else rounded(toi, 4),
        he_so_nang=rounded(w, 4),
        trong_so_noi_tai=P["trong_so_noi_tai"],
    )


def inputs(snap, model, books):
    """Trả (fc, phân vị bội số, EPS/BVPS cơ sở, quy tắc ROE).

    fc: lợi nhuận, tăng trưởng, ROE theo năm ("2026A", "2027F"), EPS dự phóng và độ lệch chuẩn tăng trưởng quá khứ.
    Lợi nhuận và vốn chủ tính bằng tỷ đồng, số cổ phiếu bằng triệu, nên EPS = tỷ × 1000 / triệu = đồng.
    """
    years, equity, adjusted, bvps = books
    n = D(str(snap["basis"]["million"]))
    day = snap["data_as_of"]
    profit = {
        c[:4]: D(x) for c, x in series(model["annual"], "npat_parent").items() if x is not None and "T" not in c
    }
    original, current = _roe(profit, equity), _roe(profit, adjusted)
    weights = {y[:4]: D(str(w)) for y, w in dg.weights(day).items()}
    rules = {}
    if model["family"] == "bank":
        rules.update(
            roe_ramp=_quy_tac_roe(current, current, weights, years),
            roe_ramp_pe=_quy_tac_roe(original, current, weights, years),
        )
    if adjusted != equity:
        # Vốn chủ đã cộng vốn góp mới: P/E vẫn so ROE trên vốn chủ gốc.
        rules["roe_pe"] = {y: rounded(x, 4) for y, x in original.items() if y in years}
    off = one_off(model, years[0])
    eps = {y: rounded((profit[y] - (off if y == years[0] else 0)) * 1000 / n, 2) for y in years}
    last = [x for c, x in series(model["quarterly"], "npat_parent").items() if c.endswith(" A")][-4:]
    ttm = sum(map(D, last)) * 1000 / n if len(last) == 4 and None not in last else None
    with localcontext(CONTEXT):
        eps_toi, bvps_toi = _tong_trong_so(weights, eps), _tong_trong_so(weights, bvps)
        if cong_ty_me(model) and eps_toi is not None and cau_hinh_me()["bvps_12t"] == "cong_lai_giu_lai":
            # G338B: BVPS 12 tháng tới = BVPS hiện tại + EPS 12 tháng tới − cổ tức tiền mỗi cổ phiếu. Phép cộng, không dự phóng vốn chủ.
            bvps_toi = bvps[years[0]] + eps_toi - D(str(mo_hinh.dividend(snap)[0]))
    phan_vi = anchors(snap["bundle_dir"] / "valuation_history.csv", day, snap["price"], ttm)
    co_so = {k: x for k, x in (("pe", eps_toi), ("pb", bvps_toi)) if x is not None and x > 0 and k in phan_vi}
    return _ho_so(profit, current, years, eps_toi, ttm), phan_vi, co_so, rules


def _ho_so(profit, roe, years, eps_toi, ttm):
    """Ba năm thực tế và ba năm dự phóng của lợi nhuận, tăng trưởng, ROE; EPS 12 tháng tới và tăng trưởng so EPS bốn quý."""
    past = sorted(profit.keys() - set(years))
    shown = past[-3:] + years[:3]
    growth = {
        y: profit[y] / profit[prev] - 1 for y in sorted(profit) if profit.get(prev := str(int(y) - 1), 0) > 0
    }

    def profile(data, n):
        return {y + ("F" if y in years else "A"): rounded(data[y], n) for y in shown if y in data}

    valid = eps_toi is not None and eps_toi > 0
    return dict(
        npat_parent=profile(profit, 0),
        npat_yoy=profile(growth, 4),
        roe=profile(roe, 4),
        eps_forward=rounded(eps_toi, 0) if valid else None,
        eps_forward_growth=rounded(eps_toi / ttm - 1, 4) if valid and ttm and ttm > 0 else None,
        past_npat_yoy_std=growth_std({y: x for y, x in growth.items() if y in past}),
    )
