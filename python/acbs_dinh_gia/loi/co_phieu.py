"""Từ bảng năm và quý của L1 cùng dữ liệu thị trường, tính EPS, BVPS, ROE và các phân vị P/E, P/B."""

import statistics
from decimal import Context, Decimal as D, ROUND_HALF_EVEN, localcontext
from . import mo_hinh, so_lieu as dg, so_sach
from ..cau_hinh import P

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
    adjusted = equity.copy()
    dps = D(str(mo_hinh.dividend(snap)[0]))
    last = model["last"]
    end = f"{last[:4]}-{('03-31', '06-30', '09-30', '12-31')[int(last[-1]) - 1]}"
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


def inputs(snap, model, books):
    years, equity, adjusted, bvps = books
    n = D(str(snap["basis"]["million"]))
    day = snap["data_as_of"]
    profit = {
        c[:4]: D(x) for c, x in series(model["annual"], "npat_parent").items() if x is not None and "T" not in c
    }
    past = sorted(profit.keys() - set(years))
    shown = past[-3:] + years[:3]
    growth = {
        y: profit[y] / profit[prev] - 1 for y in sorted(profit) if profit.get(prev := str(int(y) - 1), 0) > 0
    }

    def profile(data, n):
        return {y + ("F" if y in years else "A"): rounded(data[y], n) for y in shown if y in data}

    def roe(eq):
        return {
            y: profit[y] * 2 / total
            for y in sorted(profit)
            if y in eq and (prev := str(int(y) - 1)) in eq and (total := eq[y] + eq[prev]) > 0
        }

    original, current = roe(equity), roe(adjusted)
    weights = {y[:4]: D(str(w)) for y, w in dg.weights(day).items()}

    def forward(values):
        if weights.keys() <= values.keys():
            return sum(values[y] * w for y, w in weights.items())

    def ramp(data):
        fwd = forward(data)
        hist = [current[y] for y in sorted(current) if y not in years][-5:]
        med = statistics.median(hist) if len(hist) >= 2 else None
        w = 0 if fwd is None or not med or med <= 0 else min(1, max(0, (fwd / med - 1) / D(".20")))
        return dict(
            roe_12t_toi=None if fwd is None else rounded(fwd, 4), he_so_nang=rounded(w, 4), trong_so_noi_tai=0.25
        )

    rules = {}
    if model["family"] == "bank":
        rules.update(roe_ramp=ramp(current), roe_ramp_pe=ramp(original))
    if adjusted != equity:
        rules["roe_pe"] = {y: rounded(x, 4) for y, x in original.items() if y in years}
    off = one_off(model, years[0])
    eps = {y: rounded((profit[y] - (off if y == years[0] else 0)) * 1000 / n, 2) for y in years}
    last = [x for c, x in series(model["quarterly"], "npat_parent").items() if c.endswith(" A")][-4:]
    ttm = sum(map(D, last)) * 1000 / n if len(last) == 4 and None not in last else None
    with localcontext(CONTEXT):
        pe, pb = forward(eps), forward(bvps)
    methods = anchors(snap["bundle_dir"] / "valuation_history.csv", day, snap["price"], ttm)
    bases = {k: x for k, x in (("pe", pe), ("pb", pb)) if x is not None and x > 0 and k in methods}
    valid = pe is not None and pe > 0
    fc = dict(
        npat_parent=profile(profit, 0),
        npat_yoy=profile(growth, 4),
        roe=profile(current, 4),
        eps_forward=rounded(pe, 0) if valid else None,
        eps_forward_growth=rounded(pe / ttm - 1, 4) if valid and ttm and ttm > 0 else None,
        past_npat_yoy_std=growth_std({y: x for y, x in growth.items() if y in past}),
    )
    return fc, methods, bases, rules
