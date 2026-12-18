"""Công cụ định giá: máy đo và tính, AI chọn. Từ một lượt dự phóng đã lưu (`forecast_tool`):
  không có `choice`   bảng đo: hồ sơ dự phóng, phương pháp nào dữ liệu này chở được (và vì sao phương pháp khác không), các mốc bội số đo được kèm
                      giá trị của mỗi mốc, hôm nay ở đâu trong 5 năm, trần tái định giá. Không có giá nào, không có mặc định nào.
  có `choice`         phương pháp, tỷ trọng, bội số (hoặc beta, g) và lý do do AI chọn; công cụ kiểm rồi tính.
Luật trần: bội số trên max(hôm nay, P10 5 năm) phải có lý do dẫn mã chất xúc tác người gọi đưa vào, hoặc EPS 12 tháng tới tăng đủ ngưỡng. rf và
ERP do người gọi đưa vào (AI không đặt). Lượt không qua cổng thì không có bảng và không có giá trị. Luật định giá là luật tạm thời, chưa phải công
thức cuối cùng Phòng Phân tích chốt."""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import decimal
import pathlib
import re
import statistics
from decimal import Decimal

from . import forecast_tool, settings
from .common import CONTEXT, D, Refuse, canonical, dstr, need, pctile, sha_file, sha_hex, vi

MULTIPLE = {"pe": "eps_forward", "pb": "bvps_forward"}
INTRINSIC = ("pb_roe", "residual_income")
ONE, ZERO = D(1), D(0)


def dividend_in_equity(doc, year, dps, events) -> Decimal:
    """Cổ tức trong năm đã nằm trong vốn chủ của quý thực tế cuối."""
    cols = [re.match(r"(\d{4})Q([1-4]) A$", c) for c in (doc.get("quarterly") or {}).get("columns") or []]
    cols = [m for m in cols if m]
    if not cols:
        return ZERO
    y, q = cols[-1].group(1), int(cols[-1].group(2))
    end = f"{y}-{('03-31', '06-30', '09-30', '12-31')[q - 1]}"
    paid = sum((D(str(e.get("dps") or 0)) for e in events if f"{year}-01-01" <= str(e.get("ex") or "") <= end), ZERO)
    return min(dps, paid)


def dividend_adjustments(years, dps, already_paid, meta):
    """Cổ tức cộng dồn mỗi cổ phiếu cần trừ thêm ngoài số L1 đã hạch toán."""
    modeled = (meta or {}).get("cash_dividend_amounts") or {}
    result, paid = {}, ZERO
    for i, year in enumerate(years):
        if year not in modeled:
            paid += dps - (already_paid if i == 0 else ZERO)
        result[year] = paid
    return result


def window(day: dt.date) -> tuple[int, int]:
    """(năm, quý) của quý trọn cuối cùng kết thúc trước hoặc đúng ngày định giá + 365 ngày.
    Ngày + 365 rơi đúng ngày cuối quý thì quý đó tính là trọn (sửa 01/12/2026: trước đó các mốc 30/06 đếm thiếu một quý)."""
    end = day + dt.timedelta(days=365)
    q = (end.month - 1) // 3
    qe = (q + 1) * 3
    if end.month == qe and end.day == calendar.monthrange(end.year, qe)[1]:
        q += 1
    return (end.year, q) if q > 0 else (end.year - 1, 4)


def history(path, day: str, flags: list, min_days=None) -> tuple[dict, dict]:
    """{pe|pb: {mốc, phân vị hôm nay, trần, n}} trong cửa sổ 5 năm kết thúc ngày định giá; CSV có cột date, pe, pb. min_days: số phiên tối
    thiểu (mặc định settings.VALUATION['min_days']; ceiling_min_days cho trần lịch sử ngắn của phương pháp nội tại)."""
    c = settings.VALUATION
    p = pathlib.Path(path)
    if not p.is_file():
        raise Refuse("INPUT_MISSING", [need("multiples_csv", "không có tệp lịch sử bội số (date, pe, pb)")])
    d1 = dt.date.fromisoformat(day)
    d0 = d1.replace(year=d1.year - c["window_years"], day=min(d1.day, 28)).isoformat()
    cols: dict[str, list] = {"pe": [], "pb": []}
    with open(p, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            # Cùng cửa sổ với dashboard. Tỷ số phiên chốt chỉ dùng để so sánh.
            if d0 <= (r.get("date") or "") < day:
                for k in cols:
                    if (r.get(k) or "").strip() and D(r[k]) > 0:
                        cols[k].append((r["date"], D(r[k])))
    out = {}
    for k, xs in cols.items():
        if len(xs) < (c["min_days"] if min_days is None else min_days):
            continue
        xs.sort()
        vals, cur = [x for _, x in xs], xs[-1][1]
        a = {n: dstr(pctile(vals, D(q)), 4) for n, q in c["stats"]}
        out[k] = {"today": dstr(cur, 4), "today_percentile": dstr(D(sum(1 for v in vals if v <= cur)) / D(len(vals)), 2), "anchors": a,
                  "min": dstr(min(vals), 4), "max": dstr(max(vals), 4), "cap": dstr(max(D(a["p10"]), cur), 4),
                  "ceiling": dstr(max(D(a[c["ceiling_stat"]]), cur), 4), "n": len(xs), "first": xs[0][0], "last": xs[-1][0],
                  "mean": str(statistics.mean(vals)), "stdev": str(statistics.stdev(vals)) if len(vals) > 1 else None}
        if (d1 - dt.date.fromisoformat(xs[-1][0])).days > c["stale_days"]:
            flags.append({"code": "MULTIPLES_STALE", "text": f"bội số {k} chỉ đến {xs[-1][0]}, ngày định giá {day}"})
    return out, {"name": p.name, "sha256": sha_file(p)}


def multiple_flags(method, multiple, hist, today=None):
    """Kiểm bội số áp dụng so với trung bình lịch sử và so với hiện tại, cùng đơn vị độ lệch chuẩn."""
    if not hist or hist.get("stdev") is None or multiple is None:
        return []
    lim, applied = 2 * D(hist["stdev"]), D(str(multiple))
    name = "P/E" if method == "pe" else "P/B"
    flags = []
    if abs(applied - D(hist["mean"])) > lim:
        flags.append({"code": "MULTIPLE_OUTSIDE_2SD", "text": f"{name} áp dụng nằm ngoài vùng hai độ lệch chuẩn quanh trung bình 5 năm"})
    if today is not None and abs(applied - D(str(today))) > lim:
        flags.append({"code": "MULTIPLE_GAP_2SD", "text": f"{name} áp dụng cách {name} hiện tại quá hai độ lệch chuẩn của chuỗi 5 năm"})
    return flags


def _npat_yoy(npat):
    return {y: npat[y] / npat[str(int(y) - 1)] - 1 for y in sorted(npat)
            if str(int(y) - 1) in npat and npat[str(int(y) - 1)] > 0}


def annual_growth(doc):
    """Tăng trưởng từng năm thực hiện của LNST cổ đông mẹ."""
    grid = forecast_tool.Grid(doc, "year")
    npat = {p[:4]: D(grid.v("npat_parent", p)) for p in grid.actual() if grid.v("npat_parent", p) is not None}
    return _npat_yoy(npat)


def growth_std(growth, rule):
    """Độ lệch chuẩn mẫu. Khi MAD bằng 0, chỉ xét độ lệch hơn một điểm phần trăm."""
    if len(growth) < 3:
        return None, None
    values = {y: D(str(x)) for y, x in growth.items()}
    std = statistics.stdev(values.values())
    if not (rule or {}).get("bat"):
        return std, None
    center = statistics.median(values.values())
    errors = {y: abs(x - center) for y, x in values.items()}
    year = max(errors, key=lambda y: (errors[y], y))
    mad = statistics.median(errors.values())
    scale = D(str(rule["he_so_mad"])) * mad
    threshold = D(str(rule["nguong_z"])) * scale
    if errors[year] <= (threshold if mad else D("0.01")):
        return std, None
    filtered = statistics.stdev(x for y, x in values.items() if y != year)
    return filtered, {"nam": int(year), "tang_truong": float(values[year]), "do_lech_chuan_goc": float(std),
                      "do_lech_chuan": float(filtered), "z": float(errors[year] / scale) if scale else None}


def growth_flags(doc, rule=None):
    """Cùng dãy tăng trưởng LNST thực tế với hồ sơ định giá, kiểm ảnh hưởng của từng năm."""
    return growth_series_flags(annual_growth(doc), rule)


def growth_series_flags(growth, rule):
    if (rule or {}).get("bat"):
        sd, outlier = growth_std(growth, rule)
        if outlier is None:
            return []
        text = (f"Đã bỏ năm {outlier['nam']} khi đo biến động tăng trưởng lợi nhuận công ty mẹ. "
                f"Độ lệch chuẩn còn {vi(sd * 100, 1)}%.")
        return [{"code": "NPAT_GROWTH_ONE_YEAR", "text": text, "q2": outlier}]
    if len(growth) < 3 or statistics.stdev(growth.values()) <= 1:
        return []
    sd, year = min((statistics.stdev(v for y, v in growth.items() if y != omit), omit) for omit in growth)
    if sd >= 1:
        return []
    text = f"độ lệch chuẩn tăng trưởng LNST vượt 100% do năm {year}. Khi bỏ năm này, độ lệch chuẩn còn {vi(sd * 100, 1)}%"
    return [{"code": "NPAT_GROWTH_ONE_YEAR", "text": text}]


class Case:
    """Mọi thứ đo được từ một lượt và một tệp bội số, một lần."""

    def __init__(self, doc: dict, inp: dict):
        self.c, self.doc, self.inp, self.day = settings.VALUATION, doc, inp, inp["valuation_date"]
        self.vd, self.fam, self.flags = dt.date.fromisoformat(self.day), doc["key"]["family"], []
        miss = [need(f, "bắt buộc") for f in ("shares_million", "shares_source") if inp.get(f) in (None, "")]
        if miss:
            raise Refuse("INPUT_MISSING", miss)
        self.n = D(str(inp["shares_million"]))
        if self.n <= 0:
            raise Refuse("INVALID_INPUT", [("shares_million", "phải lớn hơn 0")])
        self.mult, self.source = history(inp["multiples_csv"], self.day, self.flags)
        # trần lịch sử ngắn (09/12/2026, PROVISIONAL): bội số chưa đủ min_days phiên nhưng có từ ceiling_min_days phiên; chỉ dùng làm trần P/B của
        # pb_roe, residual_income (pb_ceiling), không mở pe, pb
        short = history(inp["multiples_csv"], self.day, [], self.c.get("ceiling_min_days") or self.c["min_days"])[0]
        self.mult_short = {m: x for m, x in short.items() if m not in self.mult}
        self.catalysts = [x for x in (inp.get("catalysts") or []) if x.get("code") and x.get("text")]
        self.market = {k: D(str(inp["market"][k])) for k in ("rf", "erp")} if inp.get("market") else None
        self.g = g = forecast_tool.Grid(doc, "year")
        self.fc = [x[:4] for x in g.forecast()]
        ded, self.dps = D(str(inp.get("eps_deduction", 0))), D(str(inp.get("dps", 0)))
        if not ded:
            self._flag("EPS_BEFORE_WELFARE_FUND", "EPS chưa trừ trích quỹ khen thưởng, phúc lợi (eps_deduction = 0)")
        if not self.dps and not (doc.get("meta") or {}).get("cash_dividend_amounts"):
            self._flag("DIVIDEND_ZERO", "mô hình đặt cổ tức bằng 0: BVPS các năm sau cao hơn thực tế nếu có chia")
        self.dps_trung = self._dps_trung(doc, inp.get("dividend_events"))
        rebased = [r for r in doc["flags"] if r["code"] == "REBASED"]
        for r in doc["flags"]:                                     # the forecast's own flags travel with the value
            if r["code"] not in ("NOT_PUBLISHABLE", "LATEST_QUARTER_NOT_USED", "FUNDING_GAP_MINOR"):  # thiếu vốn nhỏ: chỉ là thông tin (v2.7.0)
                self._flag(r["code"], r["text"])
        self.off = ZERO if inp.get("keep_one_offs") or rebased or self.fam == "bank" else self._one_off()
        if self.off:
            self._flag("ONE_OFF_REMOVED", f"EPS cốt lõi dùng cho định giá đã loại {vi(float(self.off))} tỷ đồng khoản một lần sau thuế khỏi LNST mẹ {self.fc[0]}")
        self.npat = {x[:4]: D(g.v("npat_parent", x)) for x in (*g.actual(), *g.forecast()) if g.v("npat_parent", x) is not None}
        self.flags.extend(growth_flags(doc, inp.get("q2")))
        self.eq = {x[:4]: D(g.v("equity_parent", x)) for x in (*g.actual(), *g.forecast()) if g.v("equity_parent", x) is not None}

        def returns():
            return {y: self.npat[y] * 2 / (self.eq[y] + self.eq[str(int(y) - 1)]) for y in sorted(self.npat)
                    if str(int(y) - 1) in self.eq and y in self.eq and self.eq[y] + self.eq[str(int(y) - 1)] > 0}

        # P/E vẫn xét điều kiện nâng bội số trên dự phóng gốc.
        self.roe_pe = returns()
        self.roe = self.roe_pe
        if inp.get("capital_bn"):
            for y in self.fc:
                self.eq[y] += D(str(inp["capital_bn"]))
            self.roe = returns()
        self.div_adjust = dividend_adjustments(self.fc, self.dps, self.dps_trung, doc.get("meta"))
        self.eps, self.bvps = {}, {}
        for y in self.fc:
            self.eps[y] = D(dstr((self.npat[y] - (self.off if y == self.fc[0] else ZERO)) * (ONE - ded) * 1000 / self.n, 2))
            self.bvps[y] = D(dstr(self.eq[y] * 1000 / self.n - self.div_adjust[y], 2))
        q = doc["quarterly"]
        vals = next(r["values"] for r in q["rows"] if r["line_id"] == "npat_parent")
        last = [vals[k] for k, col in enumerate(q["columns"]) if col.endswith(" A")][-4:]
        self.eps_ttm = None if len(last) < 4 or any(x is None for x in last) else sum(D(x) for x in last) * 1000 / self.n
        if "price" in inp and "pe" in self.mult:
            pe = self.mult["pe"]
            price = D(str(inp.get("price") or 0))
            if price > 0 and self.eps_ttm is not None and self.eps_ttm > 0:
                today = price / self.eps_ttm
                anchors = pe["anchors"]
                pe.update(today=dstr(today, 4), cap=dstr(max(D(anchors["p10"]), today), 4),
                          ceiling=dstr(max(D(anchors[self.c["ceiling_stat"]]), today), 4))
                pe["today_percentile"] = None  # Khác cơ sở cổ phiếu với chuỗi lịch sử của nhà cung cấp.
                pe["basis_note"] = "P/E hiện tại dùng EPS bốn quý tính trên số cổ phiếu hiện tại. Các mốc 5 năm dùng chuỗi P/E của nhà cung cấp."
            else:
                del self.mult["pe"]
                self.pe_missing = "thiếu giá đóng cửa hoặc EPS bốn quý trên số cổ phiếu hiện tại không dương hay chưa có"

    def _flag(self, code, text):
        self.flags.append({"code": code, "text": text})

    def _dps_trung(self, doc, events) -> Decimal:
        """Phần cổ tức tiền của năm fc[0] đã nằm trong vốn chủ của mô hình (09/12/2026, việc 7c, PROVISIONAL): vốn chủ năm fc[0] = vốn chủ
        quý thực tế cuối (đã trừ cổ tức có ngày GDKHQ trong năm, tới cuối quý đó) + LNST các quý dự phóng, nên trừ trọn dps ở năm fc[0] là
        trừ hai lần phần đã chia. Trả min(dps, tổng cổ tức có GDKHQ từ 01/01 năm fc[0] tới cuối quý thực tế cuối). `events`: [{ex, dps}] của
        người gọi; None thì không kiểm (cờ DIVIDEND_OVERLAP_UNCHECKED)."""
        if not self.dps or not self.fc:
            return ZERO
        if events is None:
            self._flag("DIVIDEND_OVERLAP_UNCHECKED", "chưa có các đợt cổ tức đã chia nên chưa kiểm phần cổ tức năm đầu đã nằm trong vốn chủ")
            return ZERO
        return dividend_in_equity(doc, self.fc[0], self.dps, events)

    def _one_off(self) -> Decimal:
        y = self.fc[0]
        v = lambda ln: D(self.g.v(ln, f"{y} F"))  # noqa: E731
        tax = min(ONE, max(ZERO, -v("income_tax") / v("pbt"))) if v("pbt") > 0 else ZERO
        mi = min(ONE, max(ZERO, v("npat_minority") / v("npat"))) if v("npat") > 0 else ZERO
        total = ZERO
        for o in self.doc["one_offs"]:
            if str(o["quarter"]).startswith(y):
                total += D(o["amount"]) * (ONE if o["line"] == "jv_associates" else ONE - tax)
        return total * (ONE - mi)

    def forward(self, per_share: dict) -> Decimal:
        """Giá trị 12 tháng tới = (1 − q/4) × năm n−1 + q/4 × năm n, với (n, q) của cửa sổ."""
        y, q = window(self.vd)
        out = ZERO
        for yy, w in ((str(y - 1), ONE - D(q) / 4), (str(y), D(q) / 4)):
            if w > 0:
                if yy not in per_share:
                    raise Refuse("HORIZON_TOO_SHORT", [("valuation_date", f"dự phóng không có năm {yy} cho giá trị 12 tháng tới")])
                out += w * per_share[yy]
        return out

    # ---- chiết khấu theo ngày thật / 365, dòng tiền đặt cuối năm, năm đầu chỉ tính phần sau ngày định giá
    def _per(self, y: int) -> Decimal:
        return max(ZERO, D((dt.date(y, 12, 31) - self.vd).days) / D(365))

    def _df(self, rate: Decimal, per: Decimal) -> Decimal:
        return (-per * (ONE + rate).ln()).exp()

    def ke(self, beta) -> Decimal:
        if self.market is None:
            raise Refuse("INPUT_MISSING", [need("market", "cần rf và erp để dựng chi phí vốn chủ")])
        return self.market["rf"] + D(str(beta)) * self.market["erp"]

    def pe(self, m: Decimal) -> tuple[Decimal, dict]:
        e = self.forward(self.eps)
        if e <= 0:
            raise Refuse("METHOD_NOT_APPLICABLE", [("pe", "EPS 12 tháng tới ≤ 0")])
        return m * e, {"eps_forward": e}

    def pb(self, m: Decimal) -> tuple[Decimal, dict]:
        b = self.forward(self.bvps)
        if b <= 0:
            raise Refuse("METHOD_NOT_APPLICABLE", [("pb", "BVPS 12 tháng tới ≤ 0")])
        return m * b, {"bvps_forward": b}

    def pb_roe(self, beta, g) -> tuple[Decimal, dict]:
        ke, g = self.ke(beta), D(str(g))
        ys = self.fc[:self.c["pb_roe_years"]]
        if any(y not in self.roe for y in ys) or len(ys) < self.c["pb_roe_years"]:
            raise Refuse("METHOD_NOT_APPLICABLE", [("pb_roe", "thiếu ROE dự phóng")])
        roe = sum(D(dstr(self.roe[y], 10)) for y in ys) / len(ys)
        if ke <= g:
            raise Refuse("METHOD_NOT_APPLICABLE", [("pb_roe", "ke ≤ g")])
        pbj = (roe - g) / (ke - g)
        b = self.forward(self.bvps)
        if pbj <= 0 or b <= 0:
            raise Refuse("METHOD_NOT_APPLICABLE", [("pb_roe", "P/B hợp lý hoặc BVPS ≤ 0")])
        return pbj * b, {"ke": ke, "bvps_forward": b, "roe": roe, "pb_justified": pbj}

    def residual_income(self, beta, g) -> tuple[Decimal, dict]:
        ke, g = self.ke(beta), D(str(g))
        if ke <= g:
            raise Refuse("METHOD_NOT_APPLICABLE", [("residual_income", "ke ≤ g")])
        live = [int(y) for y in self.fc if self._per(int(y)) > 0]
        if not live:
            raise Refuse("HORIZON_TOO_SHORT", [("valuation_date", "ngày định giá sau kỳ dự phóng cuối")])
        first, stub = live[0], min(ONE, self._per(live[0]))
        prev = self.eq[str(first - 1)] + self._div(str(first - 1))
        cur = self.eq[str(first)] + self._div(str(first))
        bv0 = prev + (ONE - stub) * (cur - prev)
        if bv0 <= 0:
            raise Refuse("METHOD_NOT_APPLICABLE", [("residual_income", "vốn chủ mẹ ≤ 0")])
        pv, tv_cf = ZERO, ZERO
        for y in live:
            eq0 = self.eq[str(y - 1)] + self._div(str(y - 1))
            ri = self.npat[str(y)] - ke * eq0
            pv += ri * min(ONE, self._per(y)) * self._df(ke, self._per(y))
            tv_cf = ri
        tv = tv_cf * (ONE + g) / (ke - g) * self._df(ke, self._per(live[-1]))
        return (bv0 + pv + tv) * 1000 / self.n, {"ke": ke, "bvps_at_valuation": bv0 * 1000 / self.n}

    def _div(self, year: str) -> Decimal:
        """Điều chỉnh vốn chủ theo cổ tức chưa hạch toán, tỷ đồng."""
        return -self.div_adjust.get(year, ZERO) * self.n / 1000

    def run(self, m: str, *, multiple=None, beta=None, g=None) -> dict:
        try:
            with decimal.localcontext(CONTEXT):
                v, inp = getattr(self, m)(D(dstr(multiple, 4))) if m in MULTIPLE else getattr(self, m)(beta, g)
            return {"per_share": v, "inputs": inp}
        except Refuse as e:
            if e.code in ("METHOD_NOT_APPLICABLE", "INPUT_MISSING", "HORIZON_TOO_SHORT"):
                return {"refused": e.missing[0][1]}
            raise


def _profile(k: Case) -> dict:
    """Dự phóng thành các con số để chọn (tỷ đồng; tỷ lệ là phân số)."""
    ys = sorted(k.npat)
    yoy = _npat_yoy(k.npat)
    past = [float(v) for y, v in yoy.items() if y not in k.fc]
    sd = statistics.stdev(past) if len(past) >= 3 else None
    q2 = k.inp.get("q2") or {}
    if q2.get("bat"):
        sd, _ = growth_std(annual_growth(k.doc), q2)
    show = [y for y in ys if y not in k.fc][-3:] + k.fc[:3]
    num = lambda d, n: {y + ("F" if y in k.fc else "A"): dstr(d[y], n) for y in show if y in d}  # noqa: E731
    r = k.run("pe", multiple="1")
    eb = None if "refused" in r else r["inputs"]["eps_forward"]
    share = forecast_tool.thesis(k.doc)["associates_share_of_pbt"]
    return {"npat_parent": num(k.npat, 0), "npat_yoy": num(yoy, 4), "roe": num(k.roe, 4), "eps_ttm": None if k.eps_ttm is None else dstr(k.eps_ttm, 0), "eps_forward": None if eb is None else dstr(eb, 0),
            "eps_forward_growth": None if eb is None or not k.eps_ttm or k.eps_ttm <= 0 else dstr(eb / k.eps_ttm - 1, 4), "past_npat_yoy_std": None if sd is None else dstr(sd, 4),
            "associates_share_of_pbt": share, "one_off_removed_bn": dstr(k.off, 1), "typical_npat_error": k.c["typical_npat_error"][k.fam], "warnings": sorted({i["code"] for i in k.doc["issues"]})[:8]}


def _bvps_forward(k: Case):
    """BVPS 12 tháng tới (như phương pháp pb tính), để đổi giá trị của pb_roe, residual_income ra P/B tương đương."""
    r = k.run("pb", multiple="1")
    return None if "refused" in r else r["inputs"]["bvps_forward"]


def pb_ceiling(k: Case) -> tuple:
    """(trần P/B của pb_roe, residual_income, nguồn) theo lịch sử của chính mã: ("5y", trần lịch sử max(hôm nay, P90 5 năm)) khi P/B đủ min_days
    phiên; ("ngan", max(hôm nay, P90 của số phiên có được)) khi chỉ có từ ceiling_min_days phiên; (None, None) khi không có lịch sử để kiểm."""
    if "pb" in k.mult:
        return D(k.mult["pb"]["ceiling"]), "5y"
    if "pb" in k.mult_short:
        return D(k.mult_short["pb"]["ceiling"]), "ngan"
    return None, None


def growth_ramp(k: Case) -> tuple:
    """(g0, g1) của họ: EPS tới tăng từ g0 tới g1 thì hệ số nâng bội số đi từ 0 tới 1 (luật liền mạch, 03/12/2026, PROVISIONAL).
    Họ không có trong eps_growth_ramp: g0 = g1 = eps_growth_min (bậc thang cũ)."""
    lo, hi = (k.c.get("eps_growth_ramp") or {}).get(k.fam) or (k.c["eps_growth_min"], k.c["eps_growth_min"])
    return D(str(lo)), D(str(hi))


def rerating_weight(k: Case, growth) -> Decimal:
    """Hệ số nâng w trong [0, 1] theo tăng EPS tới: bội số được vượt trần (max hôm nay, P10) tới trần + w × (trần lịch sử − trần).
    Bậc thang (g0 = g1): w = 1 khi tăng ≥ g0, không thì 0, đúng như luật cũ eps_growth_min."""
    if growth is None:
        return D(0)
    lo, hi = growth_ramp(k)
    if hi <= lo:
        return D(1) if growth >= lo else D(0)
    return min(D(1), max(D(0), (D(str(growth)) - lo) / (hi - lo)))


def roe_ramp(k: Case, *, pe=False) -> dict | None:
    """Luật bội số theo ROE của họ có trong settings.VALUATION['roe_ramp'] (ngân hàng; nhánh toi-uu-v273, 03/12/2026, PROVISIONAL); None với họ
    khác. ROE 12 tháng tới trộn năm theo cửa sổ như EPS, BVPS 12 tháng tới; trung vị ROE các năm thực tế đủ năm gần nhất (tối đa `years`, ít
    nhất 2); tỷ lệ = ROE tới ÷ trung vị − 1; hệ số nâng w từ ramp[0] (0) tới ramp[1] (1). Thiếu số (hoặc trung vị ≤ 0) thì w = 0."""
    c = (k.c.get("roe_ramp") or {}).get(k.fam)
    if not c:
        return None
    r0, r1 = D(str(c["ramp"][0])), D(str(c["ramp"][1]))
    y, q = window(k.vd)
    ws = [(yy, w) for yy, w in ((str(y - 1), ONE - D(q) / 4), (str(y), D(q) / 4)) if w > 0]
    roe = k.roe_pe if pe else k.roe
    fwd = sum(roe[yy] * w for yy, w in ws) if all(yy in roe for yy, _ in ws) else None
    hist = [k.roe[yy] for yy in sorted(k.roe) if yy not in k.fc][-int(c["years"]):]
    med = statistics.median(hist) if len(hist) >= 2 else None
    ty = None if fwd is None or med is None or med <= 0 else fwd / med - 1
    if ty is None:
        w = ZERO
    elif r1 > r0:
        w = min(ONE, max(ZERO, (ty - r0) / (r1 - r0)))
    else:
        w = ONE if ty >= r0 else ZERO
    return {"roe_12t_toi": None if fwd is None else dstr(fwd, 4), "roe_trung_vi": None if med is None else dstr(med, 4), "so_nam": len(hist),
            "ty_le": None if ty is None else dstr(ty, 4), "he_so_nang": dstr(w, 4), "dai": [dstr(r0, 4), dstr(r1, 4)],
            "trong_so_noi_tai": str(c["intrinsic_weight"])}


def gate_weight(k: Case, growth, *, pe=False) -> tuple:
    """(w, câu giải thích, khối roe_ramp hoặc None) của cổng vượt trần: bội số được tới cap + w × (ceiling − cap) khi không dẫn chất xúc tác.
    Họ có roe_ramp (ngân hàng, toi-uu-v273): w = (1 − tỷ trọng nội tại) × hệ số theo ROE tới + tỷ trọng nội tại, vì bội số nội tại (kẹp P10–P90)
    có thể tới ceiling; họ khác: hệ số theo tăng EPS tới (rerating_weight)."""
    rr = roe_ramp(k, pe=pe)
    if rr:
        iw = D(rr["trong_so_noi_tai"])
        w = (ONE - iw) * D(rr["he_so_nang"]) + iw
        return w, (f"hệ số {dstr(w, 4)} = (1 − {rr['trong_so_noi_tai']}) × hệ số theo ROE tới {rr['he_so_nang']} + {rr['trong_so_noi_tai']} "
                   "(neo nội tại)"), rr
    return rerating_weight(k, growth), f"hệ số theo EPS tới tăng {'?' if growth is None else dstr(growth, 4)}", None


def _cited(k: Case, reason) -> list:
    return [z["code"] for z in k.catalysts if re.search(rf"(?<![0-9A-Za-z]){re.escape(z['code'])}(?![0-9])", str(reason))]


def _ceil_basis(k: Case, src) -> str:
    """Câu nói trần P/B của phương pháp nội tại lấy từ đâu (in ở menu cạnh pb_ceiling)."""
    if src == "5y":
        return f"max(hôm nay, {k.c['ceiling_stat'].upper()} 5 năm) của P/B chính mã"
    if src == "ngan":
        x = k.mult_short["pb"]
        return (f"max(hôm nay, {k.c['ceiling_stat'].upper()}) của {x['n']} phiên P/B có được ({x['first']}..{x['last']}), chưa đủ "
                f"{k.c['min_days']} phiên")
    return (f"không có lịch sử P/B của chính mã (dưới {k.c.get('ceiling_min_days') or k.c['min_days']} phiên): không kiểm được trần, "
            "phương pháp nội tại chỉ nhận khi lý do dẫn mã chất xúc tác")


def menu(k: Case) -> dict:
    rows = []
    bv = _bvps_forward(k)
    pb_ceil, ceil_src = pb_ceiling(k)
    for m, base_key in MULTIPLE.items():
        if m not in k.mult:
            why = getattr(k, "pe_missing", None) if m == "pe" else None
            rows.append({"id": m, "available": False, "why": why or f"không đủ {k.c['min_days']} phiên để đo bội số"})
            continue
        r = k.run(m, multiple=k.mult[m]["today"])
        if "refused" in r:
            rows.append({"id": m, "available": False, "why": r["refused"]})
            continue
        b, x = r["inputs"][base_key], k.mult[m]
        rows.append({"id": m, "available": True, "base": {base_key: dstr(b, 2)}, "today": x["today"], "today_percentile": x["today_percentile"], "cap": x["cap"],
                     "ceiling": x["ceiling"], "window": f"{x['first']}..{x['last']} ({x['n']} phiên)",
                     "anchors": [[a, v, dstr(D(v) * b, 0)] for a, v in (*x["anchors"].items(), ("today", x["today"]))],
                     **({"basis_note": x["basis_note"]} if x.get("basis_note") else {})})
    for m in INTRINSIC:
        got = [(b, g, k.run(m, beta=b, g=g)) for b in k.c["beta_trial"] for g in k.c["g_trial"]]
        if all("refused" in r for *_, r in got):
            rows.append({"id": m, "available": False, "why": got[0][2]["refused"]})
            continue
        pbx = lambda r: None if "refused" in r or not bv or bv <= 0 else dstr(r["per_share"] / bv, 4)  # noqa: E731
        rows.append({"id": m, "available": True, "needs": ["beta", "g"], "basis": "giá trị hôm nay" if m == "residual_income" else "12 tháng tới",
                     "trial": [[b, g, None if "refused" in r else dstr(r["per_share"], 0), pbx(r)] for b, g, r in got],
                     "trial_cols": ["beta", "g", "giá trị/cp", "P/B tương đương"], "pb_ceiling": None if pb_ceil is None else dstr(pb_ceil, 4),
                     "pb_ceiling_basis": _ceil_basis(k, ceil_src)})
    rows += [{"id": m, "available": False, "why": w} for m, w in k.c["unavailable"][k.fam].items()]
    return {"status": "need_choice", "unit": "đồng/cp", "shares_million": dstr(k.n, 6), "forecast": _profile(k), "methods": rows,
            "params": {"market": None if k.market is None else {x: str(v) for x, v in k.market.items()}, "ke": "rf + beta × erp"},
            "rerating": {"rule": "bội số trên cap cần lý do dẫn mã chất xúc tác hoặc EPS tới tăng: tăng từ eps_growth_ramp[0] tới eps_growth_ramp[1] "
                                 "thì được vượt cap tới cap + w × (ceiling − cap), w = (tăng − ramp[0]) ÷ (ramp[1] − ramp[0]); từ ramp[1] trở lên thì "
                                 "tới ceiling (hai mốc bằng nhau là bậc thang eps_growth_min); họ có roe_ramp (ngân hàng) thì w theo ROE tới so với "
                                 "trung vị ROE thực tế (roe_ramp.he_so_nang) và được tới cap + ((1 − trong_so_noi_tai) × w + trong_so_noi_tai) × "
                                 f"(ceiling − cap); trên ceiling (max hôm nay, {k.c['ceiling_stat'].upper()} 5 năm) chỉ khi dẫn mã chất xúc tác, kể cả "
                                 "P/B tương đương của pb_roe, residual_income",
                         "eps_growth_min": k.c["eps_growth_min"], "eps_growth_ramp": [dstr(x, 4) for x in growth_ramp(k)], "roe_ramp": roe_ramp(k),
                         **({"roe_pe": {y: dstr(v, 4) for y, v in k.roe_pe.items() if y in k.fc},
                             "roe_ramp_pe": roe_ramp(k, pe=True)} if k.inp.get("capital_bn") else {}),
                         "catalysts": k.catalysts}, "flags": k.flags, "rule_status": settings.VALUATION["rule_status"],
            "choice_form": {"decided_by": "vai", "methods": {"<id>": {"weight": "1", "multiple": "pe|pb", "beta, g": "pb_roe|residual_income", "reason": "vì sao hợp với dự phóng này, ít nhất 30 ký tự"}},
                            "phan_bien": f"không bắt buộc: các phương pháp khác nói gì, vì sao không chọn; ít nhất {k.c['phan_bien_min_chars']} ký tự",
                            "rules": f"đúng {k.c['methods_count'][0]} phương pháp có trong bảng và available, tỷ trọng 1; phương pháp khác chỉ để tham khảo và phản biện; "
                                     "bội số không quá cap trừ khi rerating cho phép, không quá ceiling trừ khi dẫn chất xúc tác; giá trị phải > 0"}}


def decide(k: Case, choice: dict) -> dict:
    ms, bad, rows, over = choice["methods"], [], [], []
    total = sum(D(str(x["weight"])) for x in ms.values())
    lo_n, hi_n = k.c["methods_count"]
    if not lo_n <= len(ms) <= hi_n:
        bad.append(("choice/methods", f"chọn {lo_n if lo_n == hi_n else f'{lo_n} đến {hi_n}'} phương pháp, có {len(ms)}: phương pháp khác chỉ để tham "
                                      "khảo, phản biện (ghi vào phan_bien)"))
    if abs(total - 1) > D("0.000001"):
        bad.append(("choice/methods", f"tổng tỷ trọng {total} khác 1"))
    pbn = choice.get("phan_bien")
    if pbn is not None and len(str(pbn)) < k.c["phan_bien_min_chars"]:
        bad.append(("choice/phan_bien", f"phản biện cần ít nhất {k.c['phan_bien_min_chars']} ký tự, hoặc bỏ trống"))
    table = menu(k)["methods"]
    avail = {r["id"]: r for r in table}
    bv = _bvps_forward(k)
    pb_ceil, ceil_src = pb_ceiling(k)
    fw = k.run("pe", multiple="1")
    growth = None if "refused" in fw or not k.eps_ttm or k.eps_ttm <= 0 else fw["inputs"]["eps_forward"] / k.eps_ttm - 1
    for m, x in ms.items():
        if len(str(x.get("reason", ""))) < 30:
            bad.append((f"choice/methods/{m}/reason", "cần lý do ít nhất 30 ký tự"))
        if m not in avail or not avail[m]["available"]:
            bad.append((f"choice/methods/{m}", f"phương pháp không dùng được: {(avail.get(m) or {}).get('why', 'không có trong bảng')}"))
            continue
        if m in MULTIPLE:
            if x.get("multiple") is None:
                bad.append((f"choice/methods/{m}/multiple", "cần bội số"))
                continue
            t, cap, ceil = D(str(x["multiple"])), D(k.mult[m]["cap"]), D(k.mult[m]["ceiling"])
            # Chỉ đổi mốc của cổng nâng cho lựa chọn C1F2-tối ưu đã khớp ma trận.
            # Giữ trần lịch sử, bội số thị trường, cờ và phép tính giá đối chiếu.
            anchor = (k.inp.get("moc_c1f") or {}).get(m)
            if anchor is not None and 0 < D(str(anchor)):
                # Tăng trưởng âm có thể đưa mốc lên trên trung vị. Vẫn kiểm trần lịch sử.
                cap = min(ceil, max(D(str(anchor)), D(k.mult[m]["anchors"]["p10"])))
            if t > cap:
                cited = _cited(k, x["reason"])
                if t > ceil and not cited:
                    bad.append((f"choice/methods/{m}/multiple", f"RERATING_UNSUPPORTED: {t} vượt trần lịch sử {ceil} = max(hôm nay {k.mult[m]['today']}, "
                                                                f"{k.c['ceiling_stat'].upper()} 5 năm {k.mult[m]['anchors'][k.c['ceiling_stat']]}): chỉ vượt khi dẫn mã chất xúc tác"))
                    continue
                w, he_so, rr = gate_weight(k, growth, pe=m == "pe")
                cho = cap + w * (ceil - cap) + D("0.0001")  # mức bội số cho phép theo luật nâng (dung sai làm tròn 4 chữ số)
                if not cited and w == 0:
                    bad.append((f"choice/methods/{m}/multiple", f"RERATING_UNSUPPORTED: {t} vượt trần {cap} = max(hôm nay {k.mult[m]['today']}, P10 {k.mult[m]['anchors']['p10']}): nêu mã chất xúc tác hoặc hạ về trần"))
                    continue
                if not cited and t > cho:
                    bad.append((f"choice/methods/{m}/multiple", f"RERATING_UNSUPPORTED: {t} vượt mức cho phép {dstr(cho - D('0.0001'), 4)} = trần {cap} + "
                                                                f"{dstr(w, 4)} × (trần lịch sử {ceil} − {cap}), {he_so}: nêu mã chất xúc tác hoặc hạ bội số"))
                    continue
                if rr:
                    over.append(f"{m}: {', '.join(cited) or f'ROE tới so với trung vị và neo nội tại, hệ số nâng {dstr(w, 4)}'}")
                else:
                    over.append(f"{m}: {', '.join(cited) or ('EPS tới tăng đủ ngưỡng' if w == 1 else f'EPS tới tăng, hệ số nâng {dstr(w, 4)}')}")
            if not D(k.mult[m]["min"]) <= t <= D(k.mult[m]["max"]):
                k._flag("OUTSIDE_5Y_RANGE", f"{m}: bội số {t} ngoài khoảng 5 năm {k.mult[m]['min']}–{k.mult[m]['max']}")
            r = k.run(m, multiple=t)
        else:
            lo, hi, gl, gh = (D(v) for v in (*k.c["beta_range"], *k.c["g_range"]))
            if x.get("beta") is None or x.get("g") is None:
                bad.append((f"choice/methods/{m}", "cần beta và g"))
                continue
            if not lo <= D(str(x["beta"])) <= hi or not gl <= D(str(x["g"])) <= gh:
                bad.append((f"choice/methods/{m}", f"beta trong {lo}–{hi}, g trong {gl}–{gh}"))
                continue
            r = k.run(m, beta=x["beta"], g=x["g"])
        if "refused" in r:
            bad.append((f"choice/methods/{m}", r["refused"]))
            continue
        if r["per_share"] <= 0:
            bad.append((f"choice/methods/{m}", f"giá trị {dstr(r['per_share'], 0)} đồng/cp ≤ 0: không dùng được làm giá; bỏ phương pháp này hoặc đổi tham số"))
            continue
        imp = None
        if m in INTRINSIC:
            if bv and bv > 0:
                imp = r["per_share"] / bv
                if pb_ceil is not None and imp > pb_ceil and not _cited(k, x["reason"]):
                    hom_nay = (k.mult if ceil_src == "5y" else k.mult_short)["pb"]["today"]
                    bad.append((f"choice/methods/{m}", f"RERATING_UNSUPPORTED: P/B tương đương {dstr(imp, 2)} vượt trần lịch sử P/B {dstr(pb_ceil, 2)} = max(hôm nay "
                                                       f"{hom_nay}, {k.c['ceiling_stat'].upper()} "
                                                       f"{'5 năm' if ceil_src == '5y' else str(k.mult_short['pb']['n']) + ' phiên có được'}): đổi beta, "
                                                       "g hoặc chọn phương pháp khác; chỉ vượt khi dẫn mã chất xúc tác"))
                    continue
            if pb_ceil is None:  # 09/12/2026: không có lịch sử P/B của chính mã thì không nhận nếu không dẫn chất xúc tác (luật trần mọi phương pháp)
                if not _cited(k, x["reason"]):
                    bad.append((f"choice/methods/{m}", f"RERATING_UNSUPPORTED: {_ceil_basis(k, None)}; chọn phương pháp khác hoặc dẫn mã chất xúc tác"))
                    continue
                k._flag("CEILING_UNCHECKED", f"{m}: không có lịch sử P/B của chính mã để kiểm trần; nhận vì lý do dẫn mã chất xúc tác")
            elif ceil_src == "ngan":
                x_ = k.mult_short["pb"]
                k._flag("CEILING_SHORT_HISTORY", f"{m}: trần P/B {dstr(pb_ceil, 4)} theo {x_['n']} phiên có được ({x_['first']}..{x_['last']}), chưa "
                                                 f"đủ {k.c['min_days']} phiên")
        row = {"id": m, "weight": dstr(x["weight"], 4), "value": dstr(r["per_share"], 2), "reason": x["reason"]}
        if m in MULTIPLE:
            b = r["inputs"][MULTIPLE[m]]
            row.update(multiple=dstr(t, 4), base=dstr(b, 2), at_p10=dstr(D(k.mult[m]["anchors"]["p10"]) * b, 2), at_today=dstr(D(k.mult[m]["today"]) * b, 2))
            k.flags.extend(multiple_flags(m, t, k.mult[m], today=k.mult[m]["today"]))
        else:
            row.update(beta=str(x["beta"]), g=str(x["g"]), ke=dstr(r["inputs"]["ke"], 4), **({} if imp is None else {"pb_implied": dstr(imp, 4)}))
            if imp is not None:
                hist = k.mult.get("pb")
                k.flags.extend(multiple_flags("pb", imp, hist, today=hist["today"] if hist else None))
            if m == "residual_income":
                try:
                    roe = k.forward(k.roe)
                except Refuse:
                    roe = None
                ri = r["inputs"]
                if roe is not None and roe > ri["ke"] and r["per_share"] < ri["bvps_at_valuation"]:
                    k._flag("RI_BELOW_BOOK_WITH_HIGH_ROE", "ROE 12 tháng tới cao hơn chi phí vốn nhưng giá trị thu nhập thặng dư thấp hơn BVPS tại ngày định giá")
        rows.append((row, r))
    if bad:
        raise Refuse("RERATING_UNSUPPORTED" if any("RERATING_UNSUPPORTED" in w for _, w in bad) else "CHOICE_INVALID", bad)
    fa = sum(D(str(r["per_share"])) * D(str(ms[row["id"]]["weight"])) / total for row, r in rows)
    span = {}
    if all(row["id"] in MULTIPLE for row, _ in rows):
        for name, key in (("at_p10_multiple", "at_p10"), ("at_today_multiple", "at_today")):
            span[name] = dstr(sum(D(row[key]) * D(row["weight"]) for row, _ in rows), 2)
        now = D(span["at_today_multiple"])
        if now and abs(fa / now - 1) > D(k.c["rerating_flag"]):
            k._flag("RERATING_IN_VALUE", f"giá ở bội số đã chọn lệch {vi(float((fa / now - 1) * 100), 1)}% so với giá ở bội số hôm nay: phần này là giả định tái định giá")
    if "residual_income" in ms and len(ms) > 1:
        k._flag("MIXED_HORIZON", "trộn lợi nhuận thặng dư (giá trị hôm nay) với phương pháp 12 tháng tới")
    sp = forecast_tool.thesis(k.doc)["associates_share_of_pbt"]
    if sp is not None and sp > k.c["associates_flag"]:
        k._flag("ASSOCIATES_SHARE_HIGH", f"lãi công ty liên kết chiếm {vi(sp * 100, 1)}% LNTT quý: một bội số cho cả lợi nhuận là giản lược, nên tách phần")
    err = D(k.c["typical_npat_error"][k.fam])
    # Phương pháp không chọn: chỉ để tham khảo, phản biện (người dùng 30/11). Mốc đo được, không phải giá.
    ref = []
    for x in table:
        if not x["available"] or x["id"] in ms:
            continue
        if x["id"] in MULTIPLE:
            a = {n: v for n, _, v in x["anchors"]}
            ref.append({"id": x["id"], "today": x["today"], "ceiling": x["ceiling"], "value_at": {n: a[n] for n in ("p10", "p50", "p90", "today") if n in a}})
        else:
            vals = [D(v) for _, _, v, *_ in x["trial"] if v is not None]
            ref.append({"id": x["id"], "trial_low": dstr(min(vals), 0) if vals else None, "trial_high": dstr(max(vals), 0) if vals else None,
                        "pb_ceiling": x.get("pb_ceiling")})
    return {"status": "ok", "value_per_share": dstr(fa, 2), "unit": "đồng/cp", **span, "methods": [r for r, _ in rows], "over_cap": over, "decided_by": choice.get("decided_by"),
            "phan_bien": pbn, "tham_khao": ref,
            "choice_sha256": sha_hex(canonical(choice)), "shares_million": dstr(k.n, 6), "shares_source": k.inp["shares_source"], "multiples_source": k.source,
            "eps": {y: dstr(k.eps[y], 0) for y in k.fc[:3]}, "bvps": {y: dstr(k.bvps[y], 0) for y in k.fc[:3]},
            "dps_trong_von_chu": dstr(k.dps_trung, 0),
            "range": {"low": dstr(fa * (1 - err), 0), "high": dstr(fa * (1 + err), 0), "basis": k.c["typical_npat_error"]["basis"]},
            "flags": k.flags, "rule_status": settings.VALUATION["rule_status"]}


def value(doc: dict, inp: dict) -> dict:
    head = {"ticker": doc["key"]["ticker"], "run_id": doc["run_id"], "valuation_date": inp["valuation_date"]}
    if not doc["key"].get("org") or "usable" not in doc:
        return {**head, "status": "refused", "reasons": ["lượt chạy tạo bằng bản công cụ cũ: gọi op run lại (com_type_code, icb_code)"]}
    if not doc["usable"] or doc["annual"] is None:
        return {**head, "status": "refused", "reasons": [r["text"] for r in doc["reasons"]] or ["mô hình không có số"]}
    k = Case(doc, inp)
    return {**head, **(decide(k, inp["choice"]) if inp.get("choice") else menu(k))}


def run(inp: dict) -> dict:
    """Điểm vào: một đối tượng JSON vào, một đối tượng JSON ra."""
    try:
        miss = [need(n, "bắt buộc") for n in ("run_id", "store", "valuation_date", "multiples_csv", "shares_million", "shares_source") if inp.get(n) in (None, "")]
        if miss:
            raise Refuse("INPUT_MISSING", miss)
        dt.date.fromisoformat(inp["valuation_date"])
        res = value(forecast_tool.read(inp["store"], inp["run_id"]), inp)
        return {"status": "ok" if res["status"] != "refused" else "refused", "result": res} if res["status"] != "refused" else {"status": "refused", "code": "FORECAST_NOT_OK", "result": res}
    except Refuse as e:
        return {"status": "refused", "code": e.code, "missing": [{"field": a, "why": w} for a, w in e.missing]}
    except ValueError as e:
        return {"status": "refused", "code": "INVALID_INPUT", "missing": [{"field": "valuation_date", "why": str(e)[:120]}]}
