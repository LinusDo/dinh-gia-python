"""Công cụ ba kịch bản định giá 12 tháng (Xấu, Cơ sở, Tốt) dựng từ lịch sử của chính mã trên mô hình L1, không sửa gì của mô hình.

Các bước:
  1. Cơ sở: một lượt `service.forecast` với giả định người gọi đã đặt (`base_overrides`).
  2. Độ nhạy: mỗi giả định ứng viên đặt ở phân vị 25 và 75 lịch sử của chính mã; đo LNST công ty mẹ năm dự phóng đủ đầu tiên so với điểm
     trung tính (mặc định × (1 + nudge)), không so với cơ sở, vì mô hình nhảy bậc khi đặt tay.
  3. Ba giả định nhạy nhất (không có cờ NON_MONOTONIC, đổi LNST từ 1% trở lên) làm biến kịch bản.
  4. Năm tương tự: mỗi năm lịch sử có đủ ba giá trị cho một lượt chạy; kết quả theo phương pháp chênh lệch so với lượt trung tính chung.
  5. Xấu, Tốt: năm đứng thứ m = round(tail × n) từ dưới lên và từ trên xuống, giữ thứ tự Xấu ≤ Cơ sở ≤ Tốt (chủ dự án 03/12/2026): Xấu chỉ nhận
     năm cho LNST công ty mẹ năm xếp hạng (và giá trị, khi có) bằng hoặc thấp hơn Cơ sở, Tốt chỉ nhận năm bằng hoặc cao hơn Cơ sở. Năm thứ m không
     thoả thì lấy năm thoả gần vị trí đó nhất (`pick_analog`); không năm nào thoả thì kịch bản đó vắng, `missing_scenarios` ghi lý do (cờ
     NO_BEAR_ANALOG, NO_BULL_ANALOG), không gắn nhãn Xấu, Tốt cho kết quả ngược phía Cơ sở.
     Giá trị = Σ tỷ trọng × giá trị từng phương pháp: bội số × (EPS | BVPS)
     cho pe, pb; P/B theo ROE (pb_roe, chỉ basis ntm) = (ROE bình quân của chính kịch bản − g) / (ke − g) × BVPS 12 tháng tới, như valuation_tool;
     lợi nhuận thặng dư (residual_income, chỉ basis ntm) trên LNST và vốn chủ mẹ của chính kịch bản, từng bước như valuation_tool.

Năm dở (có số lũy kế thực tế, ví dụ "9T2026 A") không bao giờ bị đặt tay: mô hình coi số đặt tay là mục tiêu cả năm. Máy đo và tính, người gọi chọn:
bội số (hoặc beta, g, rf, erp của P/B theo ROE, lợi nhuận thặng dư) và tỷ trọng do người gọi truyền vào. Không gọi mạng, không gọi mô hình AI, cùng đầu vào cho cùng kết quả."""
from __future__ import annotations

import datetime as dt
import decimal
import math
import pathlib
import re
from decimal import ROUND_HALF_UP, Decimal
from importlib import import_module

from quick_model import service
from quick_model.periods import year_quarters

from . import l1_overlay, settings
from .common import CONTEXT, Fail, Refuse, canonical, clean, dstr, edge, need
from .forecast_tool import check_overrides, dataset_files, route
from .valuation_tool import dividend_adjustments, window

BN = 1e9
MINUS = "−"
NAMES = {"bear": "Xấu", "base": "Cơ sở", "bull": "Tốt"}
PARTIAL = re.compile(r"^\d+T(\d{4}) A$")                     # cột lũy kế thực tế của năm dở: "9T2026 A", "6T2026 A"
CODE_ORDER = ("INPUT_MISSING", "FAMILY_UNSUPPORTED", "INVALID_INPUT", "OVERRIDE_INVALID")
COUNT_VI = {1: "Một", 2: "Hai", 3: "Ba", 4: "Bốn", 5: "Năm"}
SET_VI = {1: "một giá trị thật", 2: "một cặp giá trị thật", 3: "một bộ ba giá trị thật"}


# ------------------------------------------------------------------------------------------------------------ số và chữ
def quantile(xs, q: float) -> float:
    """Phân vị nội suy tuyến tính, cùng công thức mặc định của `numpy.quantile` (vị trí q × (n − 1), nội suy giữa hai điểm kề)."""
    s = sorted(float(x) for x in xs)
    if not s:
        raise ValueError("quantile của dãy rỗng")
    pos = q * (len(s) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    t = pos - lo
    a, b = s[lo], s[hi]
    return b - (b - a) * (1 - t) if t >= 0.5 else a + (b - a) * t     # như numpy._lerp: tính từ đầu gần hơn


def _dec(x, places: int) -> Decimal:
    """Làm tròn nửa lên (xa số 0) đến `places` chữ số thập phân (âm: hàng chục, trăm...)."""
    return Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def so(x, places: int = 0) -> str:
    """Số kiểu Việt: dấu chấm phân cách nghìn, dấu phẩy thập phân, dấu trừ là ký tự −."""
    d = _dec(x, places)
    text = format(abs(d), f",.{max(places, 0)}f").replace(",", "_").replace(".", ",").replace("_", ".")
    return (MINUS if d < 0 and not d.is_zero() else "") + text


def ty_dong(x_bn) -> str:
    """Tỷ đồng làm tròn đến đơn vị: 32.011."""
    return so(x_bn, 0)


def ti_le(x) -> str:
    """Tỷ lệ (phân số) thành phần trăm hai chữ số thập phân: 0,0094 -> 0,94%."""
    return so(float(x) * 100, 2) + "%"


def thay_doi(pct) -> str:
    """Phần trăm thay đổi một chữ số thập phân, có dấu: −4,9%, +8,4%; làm tròn về 0 thì 0,0%."""
    d = _dec(pct, 1)
    if d.is_zero():
        return "0,0%"
    return ("+" if d > 0 else MINUS) + so(abs(d), 1) + "%"


def dong_cp(x) -> str:
    """Đồng/cổ phiếu làm tròn đến trăm đồng: 38.824 -> 38.800."""
    return so(_dec(x, -2), 0)


def gia_tri_gia_dinh(unit: str | None, x) -> str:
    return ti_le(x) if str(unit or "").startswith("ratio") else so(x, 4)


def nearest_year(sample: dict[str, float], x: float) -> str:
    """Năm có giá trị gần `x` nhất; hoà thì năm nhỏ hơn."""
    return min(sample, key=lambda y: (abs(sample[y] - x), y))


def rank_drivers(rows: list[dict]) -> list[dict]:
    """Độ nhạy giảm dần; hoà thì mã giả định tăng dần."""
    return sorted(rows, key=lambda r: (-r["range_pct"], r["id"]))


def order_analogs(rows: list[dict], rank: str) -> list[dict]:
    """LNST năm xếp hạng tăng dần; hoà thì năm nhỏ hơn trước."""
    return sorted(rows, key=lambda r: (r["npat"][rank], r["year"]))


def tail_m(n: int, tail: float) -> int:
    """Vị trí của Xấu (từ dưới lên) và Tốt (từ trên xuống): max(1, round(tail × n)), làm tròn nửa lên; 0 khi không có năm nào."""
    if n <= 0:
        return 0
    m = int((Decimal(str(tail)) * n).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return max(1, min(n, m))


def same_side(key: str, npat: float, value, base_npat: float, base_value) -> bool:
    """Kết quả của một năm tương tự nằm đúng phía Cơ sở: Xấu (`bear`) khi LNST công ty mẹ năm xếp hạng ≤ Cơ sở và giá trị ≤ giá trị Cơ sở,
    Tốt (`bull`) khi ≥ ở cả hai. Giá trị chỉ so khi cả hai bên có (không có phương pháp hay phương pháp không cho giá trị thì chỉ so LNST)."""
    if key == "bear":
        return npat <= base_npat and (value is None or base_value is None or value <= base_value)
    return npat >= base_npat and (value is None or base_value is None or value >= base_value)


def pick_analog(n: int, start: int, key: str, ok) -> int | None:
    """Chỉ số năm tương tự cho Xấu (`bear`) hoặc Tốt (`bull`) trong dãy n năm xếp tăng dần: `start` (năm thứ m từ dưới lên hoặc từ trên
    xuống) khi `ok(start)`; không thì năm thoả `ok` gần `start` nhất (hoà: Xấu lấy năm thấp hơn, Tốt lấy năm cao hơn); None khi không năm nào
    thoả (kịch bản vắng)."""
    if n <= 0:
        return None
    if ok(start):
        return start
    good = [j for j in range(n) if ok(j)]
    if not good:
        return None
    return min(good, key=lambda j: (abs(j - start), j if key == "bear" else -j))


def _cell(x) -> str:
    return str(x).replace("|", "\\|")


# ------------------------------------------------------------------------------------------------------------ đầu vào
def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_input(inp: dict) -> dict:
    """Đầu vào đã kiểm; mọi lỗi được nêu một lần (mã lỗi theo thứ tự INPUT_MISSING, FAMILY_UNSUPPORTED, INVALID_INPUT, OVERRIDE_INVALID)."""
    c = settings.SCENARIOS
    if not isinstance(inp, dict):
        raise Refuse("INVALID_INPUT", [("input", "đầu vào phải là một đối tượng JSON")])
    bad: list[tuple[str, str, str]] = []
    for f in ("ticker", "com_type_code", "icb_code", "dataset_dir"):
        if inp.get(f) in (None, ""):
            bad.append(("INPUT_MISSING", *need(f, "bắt buộc")))
    ticker = str(inp.get("ticker") or "").strip().upper()
    family = None
    if inp.get("com_type_code") not in (None, "") and inp.get("icb_code") not in (None, ""):
        try:
            family = route(ticker, inp["com_type_code"], inp["icb_code"])
        except Refuse as e:
            bad += [(e.code, f, w) for f, w in e.missing]
    folder = None
    if inp.get("dataset_dir") not in (None, ""):
        folder = pathlib.Path(str(inp["dataset_dir"]))
        if not folder.is_dir():
            bad.append(("INPUT_MISSING", *need("dataset_dir", "thư mục dữ liệu không tồn tại")))
        elif ticker and not dataset_files(folder, ticker):
            bad.append(("INPUT_MISSING", *need("dataset_dir", f"không có tệp {ticker.lower()}_is.csv … trong thư mục dữ liệu")))
    yc = c["years"]
    years = inp.get("years", yc["default"])
    if years is None:
        years = yc["default"]
    if isinstance(years, bool) or not isinstance(years, int) or not yc["min"] <= years <= yc["max"]:
        bad.append(("INVALID_INPUT", "years", f"số nguyên từ {yc['min']} đến {yc['max']}"))
    shares, price = inp.get("shares_million"), inp.get("price")
    if shares is not None and not (_number(shares) and shares > 0):
        bad.append(("INVALID_INPUT", "shares_million", "số cổ phiếu (triệu) phải là số lớn hơn 0"))
    if price is not None and not (_number(price) and price > 0):
        bad.append(("INVALID_INPUT", "price", "giá hiện tại (đồng/cp) phải là số lớn hơn 0"))
    methods = None
    val = inp.get("valuation")
    ms = val.get("methods") if isinstance(val, dict) else None
    vc = settings.VALUATION
    if val is not None:
        if not isinstance(ms, dict) or not ms:
            bad.append(("INVALID_INPUT", "valuation/methods", "cần {pe|pb: {weight, multiple}} hoặc {pb_roe|residual_income: {weight, beta, g}}"))
        else:
            ok, total = True, Decimal(0)
            for m in sorted(ms):
                x = ms[m]
                if m not in c["methods"]:
                    bad.append(("INVALID_INPUT", f"valuation/methods/{m}", f"chỉ nhận {', '.join(c['methods'])}"))
                    ok = False
                    continue
                keys = ("multiple",) if m in c["multiple_methods"] else ("beta", "g")
                if not isinstance(x, dict):
                    bad.append(("INVALID_INPUT", f"valuation/methods/{m}", "cần {weight, " + ", ".join(keys) + "}"))
                    ok = False
                    continue
                if not (_number(x.get("weight")) and 0 < x["weight"] <= 1):
                    bad.append(("INVALID_INPUT", f"valuation/methods/{m}/weight", "tỷ trọng phải là số trong (0, 1]"))
                    ok = False
                else:
                    total += Decimal(repr(float(x["weight"])))
                if m in c["multiple_methods"]:
                    if not (_number(x.get("multiple")) and x["multiple"] > 0):
                        bad.append(("INVALID_INPUT", f"valuation/methods/{m}/multiple", "bội số phải là số lớn hơn 0"))
                        ok = False
                    continue
                # beta, g trong cùng khoảng quick_model_valuation nhận (decide), để cùng lựa chọn thì cùng được nhận hay cùng bị từ chối
                for k, (lo, hi), what in (("beta", vc["beta_range"], "beta"), ("g", vc["g_range"], "tăng trưởng dài hạn g (phân số)")):
                    if not (_number(x.get(k)) and Decimal(lo) <= Decimal(repr(float(x[k]))) <= Decimal(hi)):
                        bad.append(("INVALID_INPUT", f"valuation/methods/{m}/{k}", f"{what} phải là số trong {lo}–{hi}, như quick_model_valuation"))
                        ok = False
            # Người dùng 30/11/2026: định giá chọn đúng 1 phương pháp (cùng khoá methods_count của quick_model_valuation), tỷ trọng 1
            lo_n, hi_n = vc["methods_count"]
            one = "chỉ một phương pháp" if lo_n == hi_n == 1 else f"từ {lo_n} đến {hi_n} phương pháp"
            if not lo_n <= len(ms) <= hi_n:
                bad.append(("INVALID_INPUT", "valuation/methods", f"{one} định giá, như quick_model_valuation (người dùng 30/11/2026): có {len(ms)} "
                                                                  f"({', '.join(sorted(ms))}); phương pháp khác chỉ để tham khảo, phản biện"))
            elif ok and abs(total - 1) > Decimal(repr(c["weight_tol"])):
                bad.append(("INVALID_INPUT", "valuation/methods", f"{one}, tỷ trọng bằng 1: tổng tỷ trọng {total.normalize()} khác 1"))
            if ok and not any(e[1].startswith("valuation/methods") for e in bad):
                methods = {m: {"weight": float(ms[m]["weight"]),
                               **({"multiple": float(ms[m]["multiple"])} if m in c["multiple_methods"] else
                                  {"beta": float(ms[m]["beta"]), "g": float(ms[m]["g"])})} for m in sorted(ms)}
    # phương pháp chỉ tính trên basis ntm (P/B theo ROE, lợi nhuận thặng dư): cần market {rf, erp}; P/B theo ROE cần thêm đủ số năm ROE,
    # như quick_model_valuation
    ntm_only = sorted(m for m in (ms if isinstance(ms, dict) else {}) if m in c["ntm_only"])
    roe_years = [m for m in ntm_only if m in c["roe_years_needed"]]
    market, mk = None, inp.get("market")
    if mk is not None:
        if not (isinstance(mk, dict) and all(_number(mk.get(k)) for k in ("rf", "erp"))):
            bad.append(("INVALID_INPUT", "market", "cần {rf, erp} là số (phân số), như quick_model_valuation"))
        else:
            market = {k: float(mk[k]) for k in ("rf", "erp")}
    elif ntm_only:
        bad.append(("INPUT_MISSING", *need("market", f"{', '.join(ntm_only)} cần {{rf, erp}} để dựng chi phí vốn chủ = rf + beta × erp "
                                                     "(như quick_model_valuation; rf, erp do người gọi đưa vào)")))
    if roe_years and isinstance(years, int) and not isinstance(years, bool) and years < vc["pb_roe_years"]:
        bad.append(("INVALID_INPUT", "years", f"{', '.join(roe_years)} cần ít nhất {vc['pb_roe_years']} năm dự phóng (ROE bình quân "
                                              f"{vc['pb_roe_years']} năm dự phóng đầu, như quick_model_valuation)"))
    basis = inp.get("basis") or c["bases"][0]
    if ntm_only and basis in c["bases"] and basis != "ntm":
        bad.append(("INVALID_INPUT", "basis", f"{', '.join(ntm_only)} chỉ tính từ ngày định giá như quick_model_valuation (P/B theo ROE trên "
                                              f"BVPS 12 tháng tới, lợi nhuận thặng dư chiết khấu về ngày định giá): truyền basis = ntm kèm "
                                              f"valuation_date (đang là {basis})"))
    ntm = {"basis": basis}
    extra = ("valuation_date", "dps", "eps_deduction", "keep_one_offs", "dividend_events")
    if basis not in c["bases"]:
        bad.append(("INVALID_INPUT", "basis", f"chọn một trong {', '.join(c['bases'])}"))
    elif basis == "ntm":
        vd = inp.get("valuation_date")
        if vd in (None, ""):
            bad.append(("INPUT_MISSING", *need("valuation_date", "basis ntm cần ngày định giá YYYY-MM-DD (như valuation_tool)")))
        else:
            try:
                ntm["valuation_date"] = dt.date.fromisoformat(str(vd)).isoformat()
            except ValueError:
                bad.append(("INVALID_INPUT", "valuation_date", f"{vd!r} không phải ngày YYYY-MM-DD"))
        dps, ded, keep = inp.get("dps", 0), inp.get("eps_deduction", 0), inp.get("keep_one_offs", False)
        if dps is not None and not (_number(dps) and dps >= 0):
            bad.append(("INVALID_INPUT", "dps", "cổ tức tiền mặt mỗi năm (đồng/cp) phải là số ≥ 0"))
        if ded is not None and not (_number(ded) and 0 <= ded < 1):
            bad.append(("INVALID_INPUT", "eps_deduction", "phần LNST trích quỹ khen thưởng, phúc lợi phải trong [0, 1)"))
        if keep is not None and not isinstance(keep, bool):
            bad.append(("INVALID_INPUT", "keep_one_offs", "true hoặc false"))
        ev = inp.get("dividend_events")
        if ev is not None and not (isinstance(ev, list) and all(isinstance(e, dict) and isinstance(e.get("ex"), str) and _number(e.get("dps"))
                                                                for e in ev)):
            bad.append(("INVALID_INPUT", "dividend_events", "cần [{ex: ngày GDKHQ YYYY-MM-DD, dps: đồng/cp}]"))
            ev = None
        ntm.update(dps=float(dps or 0) if _number(dps or 0) else 0.0, eps_deduction=float(ded or 0) if _number(ded or 0) else 0.0, keep_one_offs=keep is True,
                   dividend_events=ev)
    else:
        bad += [("INVALID_INPUT", f, "chỉ dùng khi basis = ntm") for f in extra if inp.get(f) is not None]
    base_ov = inp.get("base_overrides") or {}
    if not isinstance(base_ov, dict):
        bad.append(("INVALID_INPUT", "base_overrides", "cần {mã giả định: {năm: số}}"))
        base_ov = {}
    elif family and base_ov:
        try:
            base_ov = check_overrides(base_ov, family, years if isinstance(years, int) else None)
        except Refuse as e:
            bad += [(e.code, "base_" + f, w) for f, w in e.missing]
        else:
            credit = base_ov.get("credit_cost")
            values = credit.values() if isinstance(credit, dict) else credit if isinstance(credit, list) else [credit]
            if any(x is not None and x < c["driver_floor"]["credit_cost"] for x in values):
                bad.append(("OVERRIDE_INVALID", "base_overrides/credit_cost", "chi phí tín dụng phải từ 0 trở lên"))
    if bad:
        code = next(k for k in CODE_ORDER + tuple(b[0] for b in bad) if any(b[0] == k for b in bad))
        raise Refuse(code, [(f, w) for _, f, w in bad])
    return {"ticker": ticker, "family": family, "folder": folder, "years": years, "base_overrides": dict(base_ov),
            "shares_million": float(shares) if shares is not None else None, "price": float(price) if price is not None else None, "methods": methods,
            "market": market, "basis": ntm, "q1": inp.get("q1"), "l1": l1_overlay.options(inp.get("l1"))}


# ------------------------------------------------------------------------------------------------------------ lượt chạy mô hình
class Runner:
    """Gọi mô hình với giả định cơ sở cộng giả định của lượt; nhớ kết quả theo nội dung giả định (cùng giả định không chạy lại)."""

    def __init__(self, a: dict, model=None):
        self.a, self.memo, self.calls = a, {}, 0
        self.custom_model = model
        self.l1 = a.get("l1") or l1_overlay.options()
        self.model = service if model is not None else l1_overlay.model(self.l1)
        self.hybrid = import_module(f"{self.model.__package__}.hybrid")

    def output(self, ov: dict):
        a = self.a
        merged = {**a["base_overrides"], **ov}
        try:
            self.calls += 1
            if self.custom_model is not None:
                return self.custom_model(a["ticker"], a["family"], a["folder"], a["years"], merged)
            # lô 8: L1 trực tiếp như lượt của forecast_tool (holding chỉ có KQKD, không nhận overrides)
            return self.model.forecast(a["ticker"], a["family"], folder=a["folder"], years=a["years"], overrides=merged or None,
                                       holding=False, **l1_overlay.forecast_args(self.l1))
        except self.model.ServiceError as e:
            msg = str(e)
            if msg.startswith(("override", "Giả định không tồn tại")):
                raise Refuse("OVERRIDE_INVALID", [("base_overrides", msg)]) from None
            raise Refuse("DATA_INVALID", [("dataset_dir", msg)]) from None
        except Exception as e:                                 # mô hình không có lớp lỗi riêng cho các trường hợp còn lại
            raise Fail("MODEL_FAILED", f"{type(e).__name__}: {str(e)[:200]}") from None

    def lines(self, ov: dict) -> tuple[dict, dict]:
        """(LNST công ty mẹ, vốn chủ công ty mẹ) theo năm dự phóng, đồng."""
        key = canonical(ov)
        if key not in self.memo:
            out = self.output(ov)
            if out.annual is None:
                raise Fail("MODEL_FAILED", f"mô hình không có số khi đặt {', '.join(sorted(ov))}")
            self.memo[key] = _lines(out, ", ".join(sorted(ov)))
        return self.memo[key]


def _lines(out, what: str) -> tuple[dict, dict]:
    a = out.annual.set_index("line_id")
    cols = [c for c in out.annual.columns if c.endswith(" F")]
    res = []
    for line in ("npat_parent", "equity_parent"):
        if line not in a.index:
            raise Fail("MODEL_FAILED", f"kết quả mô hình không có dòng {line}")
        d = {c[:4]: float(a.loc[line, c]) for c in cols}
        if not all(math.isfinite(v) for v in d.values()):
            raise Fail("MODEL_FAILED", f"{line} không có số ở một năm dự phóng ({what or 'cơ sở'})")
        res.append(d)
    return res[0], res[1]


def _needs_input(out) -> list[str]:
    iss = out.issues
    if iss is None or not len(iss):
        return []
    return sorted({str(t) for s, c, t in zip(iss["severity"], iss["code"], iss["target"]) if s == "error" and c == "needs_input" and t})


def fixed_pairs(tpl) -> dict[str, str]:
    """{tỷ lệ biến đổi: chi phí cố định đi kèm} theo `default_specs` của template, cùng cách mô hình ghép cặp (hybrid.period_arrays):
    hai giả định `cost_structure` cùng `expense_metric`, một phần `variable`, một phần `fixed`. Mẫu lịch sử của phần biến đổi là tổng chi phí / doanh thu."""
    ds = getattr(tpl, "default_specs", {}) or {}
    out = {}
    for aid, d in sorted(ds.items()):
        if d.get("type") == "cost_structure" and d.get("part") == "variable":
            fid = next((k for k, x in sorted(ds.items()) if x.get("type") == "cost_structure" and x.get("part") == "fixed"
                        and x.get("expense_metric") == d.get("expense_metric")), None)
            if fid:
                out[aid] = fid
    return out


def _line(out, line: str) -> dict:
    """Một dòng của bảng năm theo năm dự phóng, đồng; {} khi mô hình không có dòng đó."""
    a = out.annual.set_index("line_id")
    if line not in a.index:
        return {}
    return {c[:4]: float(a.loc[line, c]) for c in out.annual.columns if c.endswith(" F")}


def _base_rates(base, tpl, aid, periods, vals, hybrid):
    """Tỷ lệ thực của Cơ sở theo thước đo mà L1 nhận khi đặt mục tiêu năm."""
    result = base._result
    plan = result.plan
    if not plan or not plan.hybrid:
        return vals, set()
    table = base.quarterly.set_index("line_id")
    table.columns = [c.split()[0] for c in table.columns]
    cfg = hybrid.policy(tpl)
    target = cfg["targets"].get(aid) or {}
    stock_growth = (cfg.get("handoff") or {}).get("stock_growth") or {}
    qa = result.quarter_assumptions.get(aid)
    out, measured = dict(vals), set()
    for y in periods:
        if y not in plan.q_years:
            continue
        out.pop(y, None)
        quarters = year_quarters(y)
        if not all(q in table.columns for q in quarters):
            continue
        q_values = tuple(v for q, v in zip(plan.quarters, qa.values) if q[:4] == y) if qa else ()
        try:
            if target.get("kind") == "rate":
                # Tử số gồm tổng chi phí của Cơ sở, kể cả phần cố định.
                num = hybrid._line(table, target["num"], quarters).sum(min_count=4)
                den = hybrid._base(target["base"], y, table)
                rate = num / den if den else None
            elif aid in stock_growth and len(q_values) == 4 and all(_number(v) for v in q_values):
                # Đặt tăng trưởng cho cả bốn quý. Dùng mức trước khi trần cho vay trên huy động nâng số dư cuối năm.
                rate = sum(q_values) / len(q_values)
            else:
                rate, _ = hybrid.handoff_level(tpl, table, y, aid, result.assumptions, plan.year_index(y), q_values)
        except (KeyError, TypeError, ValueError):
            continue
        if _number(rate):
            out[y] = float(rate)
            measured.add(y)
    return out, measured


class Forward:
    """EPS, BVPS 12 tháng tới đúng cách valuation_tool (Case.__init__, Case.forward, decide) tính FA3: tiền làm tròn như bản ghi lượt chạy (tỷ đồng
    6 số lẻ), EPS và BVPS từng năm 2 số lẻ, khoản một lần sau thuế bỏ khỏi LNST mẹ năm dự phóng đầu (trừ ngân hàng hoặc keep_one_offs), cổ tức trừ
    cộng dồn khỏi BVPS, rồi (1 − q/4) × năm n−1 + q/4 × năm n theo cửa sổ của ngày định giá. P/B theo ROE như Case.pb_roe: ROE từng năm của chính
    kịch bản, bình quân `pb_roe_years` năm dự phóng đầu, P/B hợp lý = (ROE bình quân − g) / (ke − g) nhân BVPS 12 tháng tới. Lợi nhuận thặng dư
    như Case.residual_income: giá trị hôm nay = vốn chủ mẹ tại ngày định giá + giá trị hiện tại của lợi nhuận thặng dư từng năm dự phóng còn lại
    + giá trị cuối kỳ, trên LNST và vốn chủ mẹ của chính kịch bản."""

    def __init__(self, base, a: dict, periods: list[str]):
        b = a["basis"]
        self.n, self.periods = Decimal(str(a["shares_million"])), periods
        self.ded, self.dps = Decimal(str(b["eps_deduction"])), Decimal(str(b["dps"]))
        y, q = window(dt.date.fromisoformat(b["valuation_date"]))
        self.weights = {yy: w for yy, w in ((str(y - 1), 1 - Decimal(q) / 4), (str(y), Decimal(q) / 4)) if w > 0}
        lost = [yy for yy in self.weights if yy not in periods]
        if lost:
            raise Refuse("HORIZON_TOO_SHORT", [("valuation_date", f"dự phóng không có năm {', '.join(lost)} cho giá trị 12 tháng tới: tăng years")])
        self.off = Decimal(0) if a["family"] == "bank" or b["keep_one_offs"] else self._one_off(base, periods[0])
        self.market = a.get("market")
        self.eq_prev = self._equity_before(base, periods[0])
        self.vd = dt.date.fromisoformat(b["valuation_date"])
        self.dps_trung = self._dps_trung(base, periods[0], b.get("dividend_events"))
        self.div_adjust = dividend_adjustments(periods, self.dps, self.dps_trung, base.meta)

    def _dps_trung(self, base, first: str, events) -> Decimal:
        """Phần cổ tức năm dự phóng đầu đã nằm trong vốn chủ của mô hình, như Case._dps_trung của valuation_tool (việc 7c, 09/12/2026):
        min(dps, tổng cổ tức có GDKHQ từ 01/01 năm `first` tới cuối quý thực tế cuối). Quý thực tế cuối của năm dở đọc từ cột lũy kế
        "9T2026 A" của lượt cơ sở (cùng quý cột " A" cuối của bảng quý); không có cột năm dở thì năm `first` chưa có quý thực tế nào: 0."""
        if not self.dps or not events:
            return Decimal(0)
        cols = [m for col in base.annual.columns if (m := re.match(r"^(\d+)T(\d{4}) A$", str(col)))]
        cols = [m for m in cols if m.group(2) == first and m.group(1) in ("3", "6", "9")]
        if not cols:
            return Decimal(0)
        cuoi = f"{first}-{dict((('3', '03-31'), ('6', '06-30'), ('9', '09-30')))[max(cols, key=lambda m: int(m.group(1))).group(1)]}"
        da = sum((Decimal(str(e["dps"])) for e in events if f"{first}-01-01" <= str(e["ex"]) <= cuoi), Decimal(0))
        return min(self.dps, da)

    @staticmethod
    def _equity_before(base, first: str) -> dict:
        """{năm: vốn chủ mẹ tỷ đồng} của năm thực tế liền trước năm dự phóng đầu, cột " A" của lượt cơ sở (năm thực tế giống nhau ở mọi kịch
        bản; valuation_tool đọc cùng ô của bản ghi lượt chạy). {} khi mô hình không có ô đó: ROE năm dự phóng đầu thiếu, như valuation_tool."""
        prev = str(int(first) - 1)
        col = f"{prev} A"
        a = base.annual.set_index("line_id")
        if col not in base.annual.columns or "equity_parent" not in a.index:
            return {}
        v = edge(float(a.loc["equity_parent", col]), "VND")
        return {} if v is None else {prev: Decimal(v)}

    @staticmethod
    def _one_off(base, y: str) -> Decimal:
        g = {ln: Decimal(edge(v, "VND")) for ln in ("income_tax", "pbt", "npat_minority", "npat") if (v := _line(base, ln).get(y)) is not None}
        if len(g) < 4:
            return Decimal(0)
        tax = min(Decimal(1), max(Decimal(0), -g["income_tax"] / g["pbt"])) if g["pbt"] > 0 else Decimal(0)
        mi = min(Decimal(1), max(Decimal(0), g["npat_minority"] / g["npat"])) if g["npat"] > 0 else Decimal(0)
        rows = clean(base.one_offs.to_dict("records")) if base.one_offs is not None else []
        total = sum((Decimal(o["amount"]) * (1 if o["line"] == "jv_associates" else 1 - tax) for o in rows if str(o["quarter"]).startswith(y)), Decimal(0))
        return total * (1 - mi)

    def per_share(self, npat: dict, eq: dict) -> dict:
        eps, bvps = {}, {}
        for y in self.periods:
            nt, et = Decimal(edge(npat[y], "VND")), Decimal(edge(eq[y], "VND"))
            eps[y] = Decimal(dstr((nt - (self.off if y == self.periods[0] else 0)) * (1 - self.ded) * 1000 / self.n, 2))
            bvps[y] = Decimal(dstr(et * 1000 / self.n - self.div_adjust[y], 2))
        with decimal.localcontext(CONTEXT):
            fwd = {k: sum((w * v[y] for y, w in self.weights.items()), Decimal(0)) for k, v in (("eps", eps), ("bvps", bvps))}
        return {"eps": fwd["eps"], "bvps": fwd["bvps"], "by_year": {"eps": {y: float(v) for y, v in eps.items()}, "bvps": {y: float(v) for y, v in bvps.items()}}}

    def roe(self, npat: dict, eq: dict) -> dict:
        """ROE từng năm dự phóng như Case.__init__: LNST mẹ × 2 / (vốn chủ mẹ cuối năm + vốn chủ mẹ năm trước), vốn chủ của mô hình chưa trừ cổ
        tức; tiền làm tròn như bản ghi lượt chạy; năm có tổng vốn chủ hai đầu ≤ 0 thì không có ROE. Tính trong ngữ cảnh Decimal mặc định như
        Case.__init__ (Case.pb_roe làm tròn 10 số lẻ trước khi lấy bình quân)."""
        nt = {y: Decimal(edge(npat[y], "VND")) for y in self.periods}
        et = {**self.eq_prev, **{y: Decimal(edge(eq[y], "VND")) for y in self.periods}}
        out = {}
        for y in self.periods:
            prev = str(int(y) - 1)
            if prev in et and et[y] + et[prev] > 0:
                out[y] = nt[y] * 2 / (et[y] + et[prev])
        return out

    def pb_roe(self, x: dict, roe: dict, bvps: Decimal) -> tuple[Decimal | None, dict]:
        """(giá trị/cp, chi tiết) của P/B theo ROE ở một kịch bản, từng bước như Case.pb_roe: ke = rf + beta × erp; ROE bình quân
        `pb_roe_years` năm dự phóng đầu (mỗi năm làm tròn 10 số lẻ); P/B hợp lý = (ROE bình quân − g) / (ke − g); giá trị = P/B hợp lý × BVPS
        12 tháng tới. Thiếu ROE, ke ≤ g, P/B hợp lý ≤ 0 hoặc BVPS ≤ 0 thì (None, {"refused": lý do, ...}): kịch bản đó không có giá trị."""
        n = settings.VALUATION["pb_roe_years"]
        ys = self.periods[:n]
        with decimal.localcontext(CONTEXT):
            ke = Decimal(str(self.market["rf"])) + Decimal(str(x["beta"])) * Decimal(str(self.market["erp"]))
            g = Decimal(str(x["g"]))
            info = {"years": list(ys), "roe": {y: roe[y] for y in ys if y in roe}, "ke": ke, "g": g, "beta": Decimal(str(x["beta"])), "bvps": bvps}
            if len(ys) < n or any(y not in roe for y in ys):
                return None, {**info, "refused": f"thiếu ROE dự phóng {n} năm đầu"}
            avg = sum(Decimal(dstr(roe[y], 10)) for y in ys) / len(ys)
            info["roe_avg"] = avg
            if ke <= g:
                return None, {**info, "refused": "chi phí vốn chủ sở hữu (rf + beta × erp) không lớn hơn tăng trưởng dài hạn g"}
            pbj = (avg - g) / (ke - g)
            info["pb_justified"] = pbj
            if pbj <= 0 or bvps <= 0:
                return None, {**info, "refused": "P/B hợp lý hoặc BVPS 12 tháng tới không dương"}
            v = pbj * bvps
        return v, {**info, "value": v}

    # ---- lợi nhuận thặng dư: chiết khấu theo ngày thật / 365, dòng tiền đặt cuối năm, năm đầu chỉ tính phần sau ngày định giá (như Case._per, _df)
    def _per(self, y: int) -> Decimal:
        return max(Decimal(0), Decimal((dt.date(y, 12, 31) - self.vd).days) / Decimal(365))

    @staticmethod
    def _df(rate: Decimal, per: Decimal) -> Decimal:
        return (-per * (1 + rate).ln()).exp()

    def _div(self, year: str) -> Decimal:
        """Điều chỉnh vốn chủ theo cổ tức chưa hạch toán, tỷ đồng."""
        return -self.div_adjust.get(year, Decimal(0)) * self.n / 1000

    def residual_income(self, x: dict, npat: dict, eq: dict, bvps: Decimal | None = None) -> tuple[Decimal | None, dict]:
        """(giá trị/cp, chi tiết) của lợi nhuận thặng dư ở một kịch bản, từng bước như Case.residual_income: ke = rf + beta × erp; vốn chủ
        tại ngày định giá bv0 = vốn chủ năm trước + (1 − phần năm còn lại) × (vốn chủ cuối năm đầu − năm trước), vốn chủ đã trừ cổ tức cộng
        dồn; lợi nhuận thặng dư từng năm = LNST mẹ − ke × vốn chủ đầu năm, nhân phần năm còn lại và hệ số chiết khấu theo ngày; giá trị cuối
        kỳ = lợi nhuận thặng dư năm cuối × (1 + g) / (ke − g), chiết khấu về ngày định giá; giá trị = (bv0 + tổng hiện giá + giá trị cuối
        kỳ) × 1.000 / số cổ phiếu. Tiền làm tròn như bản ghi lượt chạy (tỷ đồng 6 số lẻ); năm dự phóng đầu lấy vốn chủ năm thực tế liền
        trước của lượt cơ sở. ke ≤ g, ngày định giá sau năm dự phóng cuối, thiếu vốn chủ năm trước hoặc bv0 ≤ 0 thì (None, {"refused": lý
        do, ...}): kịch bản đó không có giá trị. `bvps` (BVPS 12 tháng tới) chỉ để ghi P/B tương đương như valuation_tool."""
        with decimal.localcontext(CONTEXT):
            ke = Decimal(str(self.market["rf"])) + Decimal(str(x["beta"])) * Decimal(str(self.market["erp"]))
            g = Decimal(str(x["g"]))
            info = {"ke": ke, "g": g, "beta": Decimal(str(x["beta"]))}
            if ke <= g:
                return None, {**info, "refused": "chi phí vốn chủ sở hữu (rf + beta × erp) không lớn hơn tăng trưởng dài hạn g"}
            live = [int(y) for y in self.periods if self._per(int(y)) > 0]
            info["years"] = [str(y) for y in live]
            if not live:
                return None, {**info, "refused": "ngày định giá sau năm dự phóng cuối"}
            nt = {y: Decimal(edge(npat[y], "VND")) for y in self.periods}
            et = {**self.eq_prev, **{y: Decimal(edge(eq[y], "VND")) for y in self.periods}}
            first, stub = live[0], min(Decimal(1), self._per(live[0]))
            if str(first - 1) not in et:
                return None, {**info, "refused": f"thiếu vốn chủ công ty mẹ năm {first - 1}"}
            prev = et[str(first - 1)] + self._div(str(first - 1))
            cur = et[str(first)] + self._div(str(first))
            bv0 = prev + (1 - stub) * (cur - prev)
            info["bv0_bn"] = bv0
            if bv0 <= 0:
                return None, {**info, "refused": "vốn chủ công ty mẹ tại ngày định giá không dương"}
            pv, tv_cf, rows = Decimal(0), Decimal(0), {}
            for y in live:
                eq0 = et[str(y - 1)] + self._div(str(y - 1))
                ri = nt[str(y)] - ke * eq0
                pv += ri * min(Decimal(1), self._per(y)) * self._df(ke, self._per(y))
                tv_cf = ri
                rows[str(y)] = ri
            tv = tv_cf * (1 + g) / (ke - g) * self._df(ke, self._per(live[-1]))
            v = (bv0 + pv + tv) * 1000 / self.n
            info.update(residual_bn=rows, pv_bn=pv, tv_bn=tv, value=v)
            if bvps is not None and bvps > 0:
                info["pb_implied"] = v / bvps
        return v, info

    def value(self, methods: dict, fwd: dict, roe: dict | None = None, lines: tuple | None = None) -> dict:
        """Giá trị/cp của một kịch bản = Σ tỷ trọng × giá trị từng phương pháp / tổng tỷ trọng, như decide của valuation_tool:
        {"value", "by_method", "pb_roe" | "residual_income"?} hoặc {"refused", "pb_roe" | "residual_income"} khi phương pháp đó không có
        giá trị ở kịch bản này. `lines` = (LNST mẹ, vốn chủ mẹ) theo năm của kịch bản, cho lợi nhuận thặng dư."""
        total = sum((Decimal(str(x["weight"])) for x in methods.values()), Decimal(0))
        parts, extra = [], {}
        for m, x in methods.items():
            if m in settings.SCENARIOS["multiple_methods"]:
                with decimal.localcontext(CONTEXT):
                    v = Decimal(dstr(x["multiple"], 4)) * fwd["eps" if m == "pe" else "bvps"]
            elif m == "residual_income":
                v, info = self.residual_income(x, *(lines or ({}, {})), bvps=fwd["bvps"])
                extra[m] = info
                if v is None:
                    return {"refused": f"{m}: {info['refused']}", **extra}
            else:
                v, info = self.pb_roe(x, roe or {}, fwd["bvps"])
                extra[m] = info
                if v is None:
                    return {"refused": f"{m}: {info['refused']}", **extra}
            parts.append((m, v, Decimal(str(x["weight"]))))
        return {"value": sum((v * w / total for _, v, w in parts), Decimal(0)), "by_method": {m: v for m, v, _ in parts}, **extra}


def _plain(x):
    """Chi tiết P/B theo ROE ra JSON: Decimal thành số thực (không làm tròn), giữ chữ và danh sách năm."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    return float(x) if isinstance(x, Decimal) else x


# ------------------------------------------------------------------------------------------------------------ thuật toán
Q1_ROE_MIN_GAP = Decimal("0.001")  # ROE Cơ sở phải cao hơn tăng trưởng dài hạn ít nhất 0,1 điểm phần trăm.
Q1_ROE_FLAG = "PB_KICH_BAN_ROE_CO_SO_THAP"
Q1_DATA_FLAG = "PB_KICH_BAN_THIEU_DU_LIEU"


def q1_gap_small(roe_base, g):
    return _number(roe_base) and _number(g) and Decimal(str(roe_base)) - Decimal(str(g)) < Q1_ROE_MIN_GAP


def q1_pb(multiple, roe, roe_base, rule):
    """P/B kịch bản nhân theo tỷ lệ ROE vượt tăng trưởng dài hạn, trong phân vị 10–90."""
    if not rule or not all(_number(x) for x in (multiple, roe, roe_base, rule.get("g"), rule.get("p10"), rule.get("p90"))):
        return None
    g = rule["g"]
    if q1_gap_small(roe_base, g) or not 0 < rule["p10"] <= rule["p90"] or multiple <= 0:
        return None
    return min(rule["p90"], max(rule["p10"], multiple * (roe - g) / (roe_base - g)))


def build(inp: dict, *, model=None) -> dict:
    c = settings.SCENARIOS
    a = check_input(inp)
    fam, ticker = a["family"], a["ticker"]
    runner = Runner(a, model)
    tpl = runner.model.get_template(fam)
    specs, pairs = tpl.specs, fixed_pairs(tpl)

    # 1. Cơ sở
    base = runner.output({})
    if base.annual is None or not base.status.get("usable", base.status.get("ok")):
        ids = _needs_input(base)
        if ids:
            raise Refuse("NEEDS_INPUT", [(f"base_overrides/{i}", "mô hình cần nhập giả định này vì lịch sử không có mẫu hợp lệ: truyền {năm: số} kèm lý do")
                                         for i in ids])
        err = base.issues[base.issues["severity"] == "error"] if base.issues is not None and len(base.issues) else None
        detail = "; ".join(dict.fromkeys(f"{x}: {m}" for x, m in zip(err["code"], err["message"])))[:300] if err is not None and len(err) else "xem forecast_tool view issues"
        raise Fail("MODEL_NOT_USABLE", f"mô hình có lỗi chặn, không có số: {detail}")
    n0, e0 = _lines(base, "")
    runner.memo[canonical({})] = (n0, e0)
    model_npat = n0
    periods = list(n0)
    # Dùng kết quả năm của lượt dự phóng đã chốt làm nền. Chênh lệch giữa hai lượt đặt giả định
    # vẫn đo trên cùng mô hình hiện tại (kể cả lượt trung tính đã lưu trong memo).
    saved = inp.get("saved_base_bn")
    if saved is not None:
        for name in ("npat_parent", "equity_parent"):
            if not isinstance(saved, dict) or not isinstance(saved.get(name), dict) or not all(
                _number(v) for v in saved[name].values()
            ):
                raise Refuse("INVALID_INPUT", [("saved_base_bn", f"dòng {name} cần số theo từng năm dự phóng")])
        n0 = {y: saved["npat_parent"].get(y, v / BN) * BN for y, v in n0.items()}
        e0 = {y: saved["equity_parent"].get(y, v / BN) * BN for y, v in e0.items()}

    # Vốn đã thu độc lập với giả định kinh doanh. Chỉ cộng vào nền, giữ nguyên chênh lệch kịch bản.
    if inp.get("capital_bn"):
        e0 = {y: v + inp["capital_bn"] * BN for y, v in e0.items()}

    # 2. Năm dự phóng đủ
    partial = {m.group(1) for col in base.annual.columns if (m := PARTIAL.match(str(col)))}
    full = [p for p in periods if p not in partial]
    if not full:
        raise Refuse("INVALID_INPUT", [("years", "không còn năm dự phóng đủ nào sau năm dở: tăng years")])
    rank = full[0]
    denom = abs(n0[rank]) or 1.0
    ntm = Forward(base, a, periods) if a["basis"]["basis"] == "ntm" and a["shares_million"] else None   # kiểm năm trước khi chạy ~25 lượt

    # 3. Ứng viên. Tỷ lệ chi phí có phần cố định đi kèm: mẫu lịch sử là TỔNG chi phí / doanh thu, nên mặc định quy về cùng thước đo
    # (biến đổi + cố định / doanh thu cơ sở) và mỗi lượt đặt giá trị cho tỷ lệ cũng đặt phần cố định bằng 0 cho các năm đủ (không tính cố định hai lần).
    dflt = base._result.assumptions
    revenue = _line(base, "net_revenue")
    cands: dict[str, tuple[dict, dict, dict | None]] = {}
    excluded = []
    for aid in c["drivers"][fam]:
        v = dflt.get(aid)
        if v is None or aid in a["base_overrides"] or v.source != "historical_default" or aid not in specs:
            continue
        vals = dict(zip(periods, v.values))
        if any(vals.get(p) is None for p in full):
            continue                                          # mô hình không có mặc định cho năm đủ: không đặt được đường
        s = {str(y): float(x) for y, x in sorted(((v.basis or {}).get("sample") or {}).items()) if _number(x)}
        if len(s) < c["min_sample"]:
            excluded.append({"id": aid, "label": specs[aid].label_vn, "reason": "SHORT_SAMPLE", "n": len(s)})
            continue
        vals_eff, measured = _base_rates(base, tpl, aid, full, vals, runner.hybrid)
        if not all(p in vals_eff for p in full):
            excluded.append({"id": aid, "label": specs[aid].label_vn, "reason": "BASE_RATE_MISSING", "n": len(s)})
            continue
        fixed = None
        fv = dflt.get(pairs[aid]) if aid in pairs else None
        fx = dict(zip(periods, fv.values)) if fv is not None else {}
        if any(fx.get(p) for p in full):
            fid = pairs[aid]
            if fid in a["base_overrides"]:
                excluded.append({"id": aid, "label": specs[aid].label_vn, "reason": "FIXED_PART_OVERRIDDEN", "n": len(s), "fixed_id": fid})
                continue
            if any(not (revenue.get(p) or 0) > 0 for p in full):
                excluded.append({"id": aid, "label": specs[aid].label_vn, "reason": "FIXED_PART_NO_REVENUE", "n": len(s), "fixed_id": fid})
                continue
            fixed = {"id": fid, "label": specs[fid].label_vn if fid in specs else fid,
                     "default_bn": {p: float(fx[p] or 0) / BN for p in full}, "variable": {p: vals[p] for p in full}}
            for p in full:
                if p not in measured:
                    vals_eff[p] += float(fx[p] or 0) / revenue[p]
        cands[aid] = (vals_eff, s, fixed)

    def setting(aid: str, line: dict) -> dict:
        """Giả định đặt cho mô hình khi đặt `line` cho `aid`: kèm phần cố định bằng 0 khi `aid` có phần cố định."""
        fx = cands[aid][2]
        return {aid: line, **({fx["id"]: {p: 0.0 for p in full}} if fx else {})}

    def label_of(aid: str) -> str:
        lb = specs[aid].label_vn
        if not cands.get(aid, (None, None, None))[2]:
            return lb
        return lb.replace(" biến đổi", "") if " biến đổi" in lb else f"{lb} (tổng)"

    def clip(aid: str, x: float) -> float:
        lo, hi = specs[aid].valid_range
        floor = c["driver_floor"].get(aid)
        if floor is not None:
            lo = floor if lo is None else max(lo, floor)
        if lo is not None:
            x = max(lo, x)
        if hi is not None:
            x = min(hi, x)
        return x

    # 4. Đường giả định: năm đủ đầu tiên đúng bằng x, các năm sau giữ cùng khoảng lệch so với mặc định
    def path(aid: str, x: float) -> dict:
        vals = cands[aid][0]
        gap = x - vals[rank]
        return {p: clip(aid, x if p == rank else vals[p] + gap) for p in full}

    # 5. Điểm trung tính
    def neutral(aid: str) -> dict:
        vals = cands[aid][0]
        return {p: clip(aid, vals[p]) for p in full}

    # 6–7. Độ nhạy và cờ
    ranked = []
    tol_m, tol_d = c["monotonic_tol"] * abs(n0[rank]), c["discontinuity_tol"] * abs(n0[rank])
    for aid, (vals, s, fx) in cands.items():
        nn = runner.lines(setting(aid, neutral(aid)))[0]
        q25, q75 = quantile(s.values(), c["q_lo"]), quantile(s.values(), c["q_hi"])
        nl, nh = runner.lines(setting(aid, path(aid, q25)))[0], runner.lines(setting(aid, path(aid, q75)))[0]
        el, eh = nl[rank] - nn[rank], nh[rank] - nn[rank]
        d0, jump, flags = vals[rank], nn[rank] - model_npat[rank], []
        if (q25 - d0) * (q75 - d0) < 0 and el * eh > 0 and abs(el) > tol_m and abs(eh) > tol_m:
            flags.append("NON_MONOTONIC")
        if abs(jump) > tol_d:
            flags.append("OVERRIDE_DISCONTINUITY")
        if fx:
            flags.append("FIXED_COST_ZEROED")
        row = {"id": aid, "label": label_of(aid), "unit": specs[aid].unit, "default_first": d0, "n": len(s),
               "sample_years": [min(s), max(s)], "q25": q25, "q25_year": nearest_year(s, q25), "q75": q75, "q75_year": nearest_year(s, q75),
               "effect_q25_bn": el / BN, "effect_q75_bn": eh / BN, "range_pct": abs(eh - el) / denom * 100,
               "discontinuity_bn": jump / BN, "flags": flags}
        if fx:
            row["fixed_part"] = {"id": fx["id"], "label": fx["label"], "default_bn": fx["default_bn"], "variable_first": fx["variable"][rank],
                                 "set_to": 0.0, "years": list(full)}
        ranked.append(row)

    # 8. Chọn biến
    ranked = rank_drivers(ranked)
    top = [r["id"] for r in ranked if "NON_MONOTONIC" not in r["flags"] and r["range_pct"] >= c["min_range_pct"]][:c["top_k"]]

    # 9. Năm tương tự, phương pháp chênh lệch so với lượt trung tính chung
    years_common = sorted(set.intersection(*[set(cands[x][1]) for x in top])) if top else []
    analogs = []
    neutral_gap_pct = None
    if top:
        nn_all, en_all = runner.lines({k: v for x in top for k, v in setting(x, neutral(x)).items()})
        neutral_gap_pct = (nn_all[rank] - model_npat[rank]) / denom * 100
        for y in years_common:
            used = {x: path(x, cands[x][1][y]) for x in top}
            ny, ey = runner.lines({k: v for x in top for k, v in setting(x, used[x]).items()})
            analogs.append({"year": y, "npat": {p: n0[p] + ny[p] - nn_all[p] for p in periods},
                            "equity": {p: e0[p] + ey[p] - en_all[p] for p in periods},
                            "values": {x: used[x][rank] for x in top}, "history": {x: cands[x][1][y] for x in top}})
    analogs = order_analogs(analogs, rank)

    # 10–11. Xấu, Cơ sở, Tốt; mỗi cổ phiếu và giá trị
    n = len(analogs)
    m = tail_m(n, c["tail"])
    k_base = sum(x["npat"][rank] < n0[rank] for x in analogs)
    label = {r["id"]: r["label"] for r in ranked}
    unit = {r["id"]: r["unit"] for r in ranked}
    intrinsic = [m for m in (a["methods"] or {}) if m in c["ntm_only"]]
    roe_methods = [m for m in intrinsic if m in c["roe_years_needed"]]

    rule = a["q1"]
    q1_method = next(iter(a["methods"] or {}), None)
    q1_active = bool(rule is not None and len(a["methods"] or {}) == 1 and q1_method in ("pb", "pb_roe") and ntm)
    roe_years = periods[:settings.VALUATION["pb_roe_years"]]

    def average_roe(roe):
        if len(roe_years) == settings.VALUATION["pb_roe_years"] and all(y in roe for y in roe_years):
            return float(sum(Decimal(dstr(roe[y], 10)) for y in roe_years) / len(roe_years))
        return None

    def per_share(npat: dict, eq: dict, base_share=None) -> dict:
        out = {"npat_bn": {p: npat[p] / BN for p in periods}, "equity_bn": {p: eq[p] / BN for p in periods},
               "vs_base_pct": (npat[rank] - n0[rank]) / denom * 100}
        sh = a["shares_million"]
        if sh and ntm:
            f = ntm.per_share(npat, eq)
            out["eps"], out["bvps"], out["per_share_by_year"] = float(f["eps"]), float(f["bvps"]), f["by_year"]
            if a["methods"]:
                roe = ntm.roe(npat, eq) if roe_methods or q1_active else {}
                v = ntm.value(a["methods"], f, roe, (npat, eq))
                if "value" in v:
                    out["value"] = float(v["value"])
                    out["value_by_method"] = {m: float(x) for m, x in v["by_method"].items()}
                else:
                    out["value_refused"] = v["refused"]
                for m in intrinsic:
                    if m in v:
                        out[m] = _plain(v[m])
                if q1_active:
                    avg = average_roe(roe)
                    if base_share is None:
                        multiple = (out.get("pb_roe") or {}).get("pb_justified") if q1_method == "pb_roe" else a["methods"]["pb"]["multiple"]
                        out["q1"] = {"roe": avg, "multiple": float(multiple) if multiple is not None else None}
                    else:
                        base_q1 = base_share["q1"]
                        multiple = q1_pb(base_q1["multiple"], avg, base_q1["roe"], rule)
                        flag, reason = None, None
                        if q1_gap_small(base_q1["roe"], rule.get("g")):
                            flag = Q1_ROE_FLAG
                            reason = "ROE Cơ sở chưa cao hơn tăng trưởng dài hạn ít nhất 0,1 điểm phần trăm."
                            multiple = base_q1["multiple"] if (base_q1["multiple"] or 0) > 0 else None
                        elif multiple is None or out["bvps"] <= 0:
                            flag = Q1_DATA_FLAG
                            reason = ("Chưa đủ ROE công ty mẹ hoặc dải P/B lịch sử hợp lệ để điều chỉnh bội số."
                                      if multiple is None else "Giá trị sổ sách mỗi cổ phiếu của kịch bản không dương.")
                        out["q1"] = {"roe": avg, "multiple": multiple}
                        if flag:
                            out["q1"].update(co=flag, ly_do=reason, thieu=True)
                        if multiple is not None and out["bvps"] > 0:
                            out["value"] = multiple * out["bvps"]
                            out["value_by_method"] = {q1_method: out["value"]}
                            out.pop("value_refused", None)
                            if q1_method == "pb_roe":
                                detail = out["pb_roe"]
                                detail.pop("refused", None)
                                detail.update(pb_justified=multiple, value=out["value"])
                        elif flag == Q1_ROE_FLAG:
                            out.pop("value", None)
                            out.pop("value_by_method", None)
                            out["value_refused"] = f"{q1_method}: không có bội số Cơ sở và giá trị sổ sách dương để tính giá trị"
        elif sh:
            out["eps"], out["bvps"] = npat[rank] / (sh * 1e6), eq[rank] / (sh * 1e6)
            if a["methods"]:
                out["value"] = sum(x["weight"] * x["multiple"] * (out["eps"] if meth == "pe" else out["bvps"]) for meth, x in a["methods"].items())
        if "value" in out and a["price"]:
            out["upside_pct"] = (out["value"] / a["price"] - 1) * 100
        return out

    base_ps = per_share(n0, e0)
    shares: dict[int, dict] = {}

    def ps(j: int) -> dict:
        if j not in shares:
            shares[j] = per_share(analogs[j]["npat"], analogs[j]["equity"], base_ps)
        return shares[j]

    def tu_lech(key: str) -> dict | None:
        """Việc 10 (09/12/2026, PROVISIONAL): không năm lịch sử nào đúng phía Cơ sở thì dựng kịch bản từ Cơ sở, mỗi biến chính lệch về phía
        tốt (Tốt) hay xấu (Xấu) đúng nửa khoảng P25–P75 lịch sử của chính biến đó (chiều theo độ nhạy đo ở bước 6–7), cắt trong miền hợp lệ.
        Cùng cách chênh lệch so với lượt trung tính chung như năm tương tự. None khi không có biến."""
        if not top:
            return None
        sign, used, drivers, step = (1 if key == "bull" else -1), {}, [], {}
        for i in top:
            r = next(x for x in ranked if x["id"] == i)
            up = 1 if r["effect_q75_bn"] >= r["effect_q25_bn"] else -1
            step[i] = sign * up * (r["q75"] - r["q25"]) / 2
            x = clip(i, cands[i][0][rank] + step[i])
            used[i] = path(i, x)
            drivers.append({"id": i, "label": label[i], "value": x, "base_value": cands[i][0][rank]})
        ny, ey = runner.lines({k: v for x in top for k, v in setting(x, used[x]).items()})
        out = per_share({p: n0[p] + ny[p] - nn_all[p] for p in periods}, {p: e0[p] + ey[p] - en_all[p] for p in periods}, base_ps)
        return {"analog_year": None, "drivers": drivers, "tu_lech": {"cach": "co_so_cong_nua_iqr", "lech": step,
                "text": f"Không năm nào trong {n} năm ({span}) {'tốt' if key == 'bull' else 'xấu'} hơn Cơ sở. Kịch bản dựng từ Cơ sở, mỗi "
                        f"biến {'tốt' if key == 'bull' else 'xấu'} hơn nửa khoảng dao động điển hình của lịch sử"}, **out}

    # Thứ tự Xấu ≤ Cơ sở ≤ Tốt (chủ dự án 03/12/2026): năm thứ m ngược phía Cơ sở thì lấy năm đúng phía gần nhất; không có thì kịch bản vắng.
    sc, missing, moved = {}, {}, {}
    first, last = (min(x["year"] for x in analogs), max(x["year"] for x in analogs)) if n else ("", "")
    span = f"{first}–{last}" if n else ""                    # năm lịch sử nhỏ nhất – lớn nhất (analogs xếp theo LNST, không theo năm)
    if n:
        for key, start, text in (("bear", m - 1, "bằng hoặc xấu hơn"), ("bull", n - m, "bằng hoặc tốt hơn")):
            j = pick_analog(n, start, key, lambda i, key=key: same_side(key, analogs[i]["npat"][rank], ps(i).get("value"), n0[rank],
                                                                         base_ps.get("value")))
            if j is None and c.get("tu_lech", True):
                alt = tu_lech(key)
                if alt is not None and same_side(key, alt["npat_bn"][rank] * BN, alt.get("value"), n0[rank], base_ps.get("value")):
                    alt["frequency"] = {"k": 0, "n": n, "text": f"0/{n} năm {text}"}
                    sc[key] = alt
                    continue
            if j is None:
                word = "xấu hơn" if key == "bear" else "tốt hơn"
                missing[key] = {"code": "NO_BEAR_ANALOG" if key == "bear" else "NO_BULL_ANALOG", "n": n, "years": [first, last],
                                "tail_year": analogs[start]["year"],
                                "text": f"Lịch sử {n} năm ({span}) không có năm nào {word} giả định Cơ sở"}
                continue
            x = analogs[j]
            k = j + 1 if key == "bear" else n - j
            drivers = []
            for i in top:
                d = {"id": i, "label": label[i], "value": x["values"][i], "base_value": cands[i][0][rank]}
                if x["values"][i] != x["history"][i]:
                    d["history_value"] = x["history"][i]          # giá trị lịch sử nằm ngoài miền hợp lệ của mô hình, đã cắt
                drivers.append(d)
            sc[key] = {"analog_year": x["year"], "frequency": {"k": k, "n": n, "text": f"{k}/{n} năm {text}"}, "drivers": drivers, **ps(j)}
            if j != start:
                moved[key] = {"tail_year": analogs[start]["year"], "tail_k": m, "year": x["year"], "k": k}
                sc[key]["tail_moved"] = moved[key]
    sc["base"] = {"frequency": {"k": k_base, "n": n, "text": f"{k_base}/{n} năm thấp hơn cơ sở"} if n else None, **base_ps}
    sc = {k: sc[k] for k in ("bear", "base", "bull") if k in sc}

    # 12. Cờ chung
    flags = set()
    if (any("OVERRIDE_DISCONTINUITY" in r["flags"] for r in ranked)
            or (neutral_gap_pct is not None and abs(neutral_gap_pct) > c["discontinuity_tol"] * 100)):
        flags.add("OVERRIDE_DISCONTINUITY")
    if n < c["min_analogs"]:
        flags.add("FEW_ANALOGS")
    # Cơ sở ngoài khoảng của năm thứ m từ hai đầu (trước khi giữ thứ tự): giả định mặc định khác hẳn lịch sử
    if n and (analogs[m - 1]["npat"][rank] > n0[rank] or analogs[n - m]["npat"][rank] < n0[rank]):
        flags.add("BASE_OUTSIDE_ANALOGS")
    flags.update(x["code"] for x in missing.values())
    flags.update(("BULL" if k == "bull" else "BEAR") + "_FROM_SPREAD" for k, s in sc.items() if s.get("tu_lech"))
    if moved:
        flags.add("TAIL_MOVED")
    if not top:
        flags.add("NO_DRIVER")
    if a["methods"] and "pe" in a["methods"] and any(s.get("eps", 1) <= 0 for s in sc.values()):
        flags.add("NEGATIVE_EPS")
    if any("FIXED_COST_ZEROED" in r["flags"] for r in ranked):
        flags.add("FIXED_COST_ZEROED")
    if ntm and ntm.off:
        flags.add("ONE_OFF_REMOVED")
    for s in sc.values():                                  # phương pháp không cho giá trị ở một kịch bản: PB_ROE_ | RESIDUAL_INCOME_NOT_APPLICABLE
        if "value_refused" in s:
            flags.add(f"{s['value_refused'].split(':')[0].upper()}_NOT_APPLICABLE")
        if flag := (s.get("q1") or {}).get("co"):
            flags.add(flag)

    if ntm:
        vb = {"basis": "ntm", "valuation_date": a["basis"]["valuation_date"], "weights": {y: float(w) for y, w in ntm.weights.items()},
              "dps": a["basis"]["dps"], "dps_trong_von_chu": float(ntm.dps_trung), "eps_deduction": a["basis"]["eps_deduction"],
              "keep_one_offs": a["basis"]["keep_one_offs"],
              "one_off_removed_bn": float(ntm.off), "one_off_year": periods[0]}
        if "pb_roe" in intrinsic and a["shares_million"]:
            vb["pb_roe"] = {"market": a["market"], "roe_years": periods[:settings.VALUATION["pb_roe_years"]],
                            "equity_before": {y: float(v) for y, v in ntm.eq_prev.items()}}
        if "residual_income" in intrinsic and a["shares_million"]:
            vb["residual_income"] = {"market": a["market"], "equity_before": {y: float(v) for y, v in ntm.eq_prev.items()},
                                     "discount": "ngày thật / 365 từ valuation_date, dòng tiền cuối năm (như valuation_tool)"}
    else:
        vb = {"basis": "rank_year", "year": rank}
    over = sorted(a["base_overrides"])
    ctx = {"ticker": ticker, "rank": rank, "top": top, "label": label, "unit": unit, "n": n, "m": m, "years": years_common, "full": full,
           "missing": missing, "moved": moved,
           "excluded": excluded, "flags": flags, "overrides": [specs[i].label_vn if i in specs else i for i in over], "basis": vb,
           "valued": any("value" in x for x in sc.values()), "methods": a["methods"] or {}, "market": a["market"],
           "q1": q1_active,
           "pb_roe": {k: s["pb_roe"] for k, s in sc.items() if "pb_roe" in s},
           "residual_income": {k: s["residual_income"] for k, s in sc.items() if "residual_income" in s}}
    for key in sc:
        sc[key]["why"] = _why(key, sc[key], ctx)
    return {"ticker": ticker, "family": fam, "model": service.MODEL_VERSION, "data_to": base.meta.get("last_reported_quarter"),
            "model_flags": list(base.status.get("flags") or []),                  # cờ của mô hình ở lượt cơ sở (thiếu vốn...), như forecast_tool
            "rank_period": rank, "full_periods": full, "drivers_ranked": ranked, "excluded": excluded, "top": top, "analog_years": years_common,
            "analogs": [{"year": x["year"], "npat_rank_bn": x["npat"][rank] / BN, "values": x["values"]} for x in analogs],
            "scenarios": sc, "missing_scenarios": missing, "table_md": _table(sc, ctx), "method_md": _method(ranked, ctx), "flags": sorted(flags),
            "valuation_basis": vb, "base_overrides": over, "neutral_gap_pct": neutral_gap_pct,
            "model_runs": runner.calls, "rule_status": c["rule_status"]}


# ------------------------------------------------------------------------------------------------------------ văn bản
def _drivers_text(s: dict, ctx: dict, with_base: bool) -> str:
    parts = []
    for d in s["drivers"]:
        u = ctx["unit"][d["id"]]
        parts.append(f"{d['label']} {gia_tri_gia_dinh(u, d['value'])}" + (f" (cơ sở {gia_tri_gia_dinh(u, d['base_value'])})" if with_base else ""))
    return ", ".join(parts) if with_base else "; ".join(parts)


def _why(key: str, s: dict, ctx: dict) -> str:
    r = ctx["rank"]
    if key == "base":
        head = "Giả định mặc định của mô hình L1" + (f", cộng giả định đặt tay: {', '.join(ctx['overrides'])}" if ctx["overrides"] else "") + "."
        text = f"{head} LNST công ty mẹ {r} {ty_dong(s['npat_bn'][r])} tỷ đồng."
        if s["frequency"]:
            text += f" {s['frequency']['k']}/{s['frequency']['n']} năm lịch sử cho kết quả thấp hơn cơ sở."
        return text
    end = "bằng hoặc xấu hơn" if key == "bear" else "bằng hoặc tốt hơn"
    f = s["frequency"]
    if s.get("tu_lech"):
        return (f"{s['tu_lech']['text']}: {_drivers_text(s, ctx, True)}. LNST công ty mẹ {r} {ty_dong(s['npat_bn'][r])} tỷ đồng "
                f"({thay_doi(s['vs_base_pct'])} so với cơ sở). {f['k']}/{f['n']} năm lịch sử cho kết quả {end}.")
    return (f"Lặp lại điều kiện năm {s['analog_year']}: {_drivers_text(s, ctx, True)}. LNST công ty mẹ {r} {ty_dong(s['npat_bn'][r])} tỷ đồng "
            f"({thay_doi(s['vs_base_pct'])} so với cơ sở). {f['k']}/{f['n']} năm lịch sử cho kết quả {end}.")


def _table(sc: dict, ctx: dict) -> str:
    r = ctx["rank"]
    has = {k: any(k in s for s in sc.values()) for k in ("eps", "value", "upside_pct")}   # kịch bản không có số (P/B theo ROE từ chối) ghi —
    head = ["Kịch bản", "Năm tương tự", "Giả định chính", f"LNST mẹ {r} (tỷ đ)", "So với cơ sở"]
    eps_head = "EPS 12 tháng tới (đ)" if ctx["basis"]["basis"] == "ntm" else "EPS (đ)"
    head += [h for k, h in (("eps", eps_head), ("value", "Giá trị (đ/cp)"), ("upside_pct", "Upside")) if has[k]] + ["Tần suất lịch sử"]
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    gone = ctx.get("missing") or {}
    for key in ("bear", "base", "bull"):
        if key in gone:                                     # kịch bản vắng (không năm nào đúng phía Cơ sở): một dòng nêu lý do, không số
            row = [NAMES[key], "—", gone[key]["text"], "—", "—"] + ["—" for k in ("eps", "value", "upside_pct") if has[k]] + ["—"]
            lines.append("| " + " | ".join(_cell(x) for x in row) + " |")
            continue
        if key not in sc:
            continue
        s = sc[key]
        if key == "base":
            row = [NAMES[key], "—", "Mặc định L1" + (f" (đặt tay: {', '.join(ctx['overrides'])})" if ctx["overrides"] else ""), ty_dong(s["npat_bn"][r]), "—"]
        else:
            row = [NAMES[key], s["analog_year"] or "dựng từ Cơ sở", _drivers_text(s, ctx, False), ty_dong(s["npat_bn"][r]),
                   thay_doi(s["vs_base_pct"])]
        if has["eps"]:
            row.append(so(s["eps"], 0) if "eps" in s else "—")
        if has["value"]:
            row.append(dong_cp(s["value"]) if "value" in s else "—")
        if has["upside_pct"]:
            row.append(thay_doi(s["upside_pct"]) if "upside_pct" in s else "—")
        row.append(s["frequency"]["text"] if s["frequency"] else "—")
        lines.append("| " + " | ".join(_cell(x) for x in row) + " |")
    return "\n".join(lines)


def _span(years: list[str]) -> str:
    ys = [int(y) for y in years]
    if ys == list(range(ys[0], ys[-1] + 1)):
        return f"Mỗi năm {years[0]}–{years[-1]}"
    return f"Mỗi năm trong {', '.join(years)}"


def _method(ranked: list[dict], ctx: dict) -> str:
    c = settings.SCENARIOS
    r, top, n, m = ctx["rank"], ctx["top"], ctx["n"], ctx["m"]
    by = {x["id"]: x for x in ranked}
    out = []
    if top:
        k = len(top)
        listed = ", ".join(f"{by[i]['label']} ({so(by[i]['range_pct'], 2)}%)" for i in top)
        out.append(f"{COUNT_VI.get(k, str(k))} giả định làm LNST công ty mẹ năm {r} thay đổi nhiều nhất khi đi từ phân vị 25 đến phân vị 75 lịch sử "
                   f"của chính {ctx['ticker']}: {listed}.")
        out.append(f"{_span(ctx['years'])} cho {SET_VI.get(k, f'một bộ {k} giá trị thật')}; Xấu và Tốt là năm đứng thứ {m} từ dưới lên và từ trên "
                   f"xuống trong {n} năm.")
        moved, gone = ctx.get("moved") or {}, ctx.get("missing") or {}
        if moved or gone:
            out.append("Xấu chỉ nhận năm cho kết quả bằng hoặc thấp hơn Cơ sở, Tốt chỉ nhận năm bằng hoặc cao hơn Cơ sở.")
        for key, side, where in (("bear", "cao hơn", "từ dưới lên"), ("bull", "thấp hơn", "từ trên xuống")):
            if key in moved:
                x = moved[key]
                out.append(f"Năm đứng thứ {x['tail_k']} {where} ({x['tail_year']}) cho kết quả {side} Cơ sở nên {NAMES[key]} lấy năm {x['year']}, "
                           f"năm gần vị trí đó nhất đúng phía Cơ sở.")
            if key in gone:
                out.append(f"{gone[key]['text']}: không có kịch bản {NAMES[key]}.")
    else:
        out.append(f"Không giả định nào làm LNST công ty mẹ năm {r} đổi từ {so(c['min_range_pct'], 0)}% trở lên khi đi từ phân vị 25 đến phân vị 75 "
                   f"lịch sử của chính {ctx['ticker']}: chỉ có kịch bản Cơ sở.")
    for x in ctx["excluded"]:
        if x["reason"] == "SHORT_SAMPLE":
            out.append(f"{x['label']}: mô hình chỉ giữ {x['n']} năm lịch sử, chưa đủ {c['min_sample']} năm nên chưa đưa vào kịch bản.")
        elif x["reason"] == "FIXED_PART_OVERRIDDEN":
            out.append(f"{x['label']}: phần cố định đi kèm đã đặt tay ở cơ sở, không đổi được thước đo nên chưa đưa vào kịch bản.")
        elif x["reason"] == "BASE_RATE_MISSING":
            out.append(f"{x['label']} chưa có đủ dữ liệu để tính tỷ lệ thực của Cơ sở.")
        else:
            out.append(f"{x['label']}: không có doanh thu dự phóng dương để quy phần cố định về tỷ lệ nên chưa đưa vào kịch bản.")
    for x in (by[i] for i in top):
        fp = x.get("fixed_part")
        if fp:
            out.append(f"{x['label']} của Cơ sở năm {r} là {ti_le(x['default_first'])} doanh thu, gồm cả phần cố định. "
                       f"Lượt đo kịch bản đặt {fp['label']} bằng 0 để chi phí chỉ tính một lần.")
    if "OVERRIDE_DISCONTINUITY" in ctx["flags"]:
        out.append("Lượt đặt lại tỷ lệ thực của Cơ sở cho kết quả chênh với Cơ sở. Kịch bản cộng phần thay đổi từ lượt này vào kết quả Cơ sở.")
    if top and "FEW_ANALOGS" in ctx["flags"]:
        out.append(f"Chỉ có {n} năm tương tự, dưới {c['min_analogs']} năm: tần suất chỉ để tham khảo.")
    if "BASE_OUTSIDE_ANALOGS" in ctx["flags"]:
        out.append("Cơ sở nằm ngoài khoảng Xấu–Tốt của các năm tương tự: giả định mặc định khác hẳn lịch sử, chuyên viên nên xem.")
    if "NEGATIVE_EPS" in ctx["flags"]:
        out.append("Có kịch bản EPS không dương: phần P/E của giá trị không có nghĩa ở kịch bản đó.")
    vb = ctx["basis"]
    if ctx["valued"] and vb["basis"] == "ntm":
        mix = " + ".join(f"{so(w * 100, 0)}% năm {y}" for y, w in vb["weights"].items())
        text = f"Giá trị tính trên EPS, BVPS 12 tháng tới từ ngày {vb['valuation_date']} ({mix}), cùng cách công cụ định giá"
        if vb["dps"]:
            text += f"; BVPS trừ cổ tức {so(vb['dps'], 0)} đ/cp mỗi năm"
        if vb["one_off_removed_bn"]:
            text += f"; LNST mẹ {vb['one_off_year']} đã bỏ {ty_dong(vb['one_off_removed_bn'])} tỷ khoản một lần khi tính EPS"
        out.append(text + ".")
    elif ctx["valued"]:
        out.append(f"Giá trị tính trên EPS, BVPS năm {r}, không phải 12 tháng tới.")
    if ctx.get("q1"):
        if Q1_ROE_FLAG in ctx["flags"]:
            out.append("Kịch bản dùng bội số P/B Cơ sở nếu bội số đó dương. Chênh lệch giữa ROE Cơ sở và tăng trưởng dài hạn "
                       "không đủ 0,1 điểm phần trăm.")
        elif Q1_DATA_FLAG in ctx["flags"]:
            out.append("Kịch bản đủ dữ liệu điều chỉnh P/B theo ROE công ty mẹ. Dải bội số bỏ 10% mức thấp nhất và 10% mức cao nhất. "
                       "Các kịch bản còn lại dùng phương pháp ban đầu với số liệu hiện có.")
        else:
            out.append("P/B kịch bản nhân theo tỷ lệ ROE công ty mẹ sau khi trừ tăng trưởng dài hạn. "
                       "Dải bội số bỏ 10% mức thấp nhất và 10% mức cao nhất trong lịch sử của mã.")
    elif ctx["valued"] and ctx["methods"].keys() <= set(c["multiple_methods"]):
        out.append("Giữa các kịch bản, bội số giữ nguyên, chỉ lợi nhuận và vốn chủ đổi.")
    if not ctx.get("q1"):
        out += _pb_roe_text(ctx)
    out += _residual_income_text(ctx)
    return " ".join(out)


def _pb_roe_text(ctx: dict) -> list[str]:
    """Câu cách tính P/B theo ROE (chỉ khi người gọi chọn): công thức bằng lời, số của lượt, P/B hợp lý từng kịch bản, kịch bản không có giá trị."""
    pr, x, mk = ctx.get("pb_roe") or {}, (ctx.get("methods") or {}).get("pb_roe"), ctx.get("market")
    if not pr or not x or not mk:
        return []
    one = next(iter(pr.values()))
    ys, g = one["years"], ti_le(x["g"])
    text = (f"P/B theo ROE của mỗi kịch bản = (ROE bình quân {ys[0]}–{ys[-1]} của chính kịch bản − tăng trưởng dài hạn {g}) / (chi phí vốn chủ "
            f"sở hữu {ti_le(one['ke'])} − {g}), với chi phí vốn chủ sở hữu = lãi suất phi rủi ro {ti_le(mk['rf'])} + beta {so(x['beta'], 2)} × "
            f"phần bù rủi ro thị trường {ti_le(mk['erp'])}; ROE từng năm là LNST công ty mẹ trên vốn chủ công ty mẹ bình quân đầu và cuối năm; "
            "P/B này nhân BVPS 12 tháng tới của kịch bản, cùng cách công cụ định giá")
    shown = [f"{NAMES[k]} {so(p['pb_justified'], 2)} lần" for k, p in pr.items() if "pb_justified" in p and "refused" not in p]
    out = [text + (f" ({', '.join(shown)})." if shown else ".")]
    out += [f"Kịch bản {NAMES[k]} không có giá trị: {p['refused']}." for k, p in pr.items() if "refused" in p]
    return out


def _residual_income_text(ctx: dict) -> list[str]:
    """Câu cách tính lợi nhuận thặng dư (chỉ khi người gọi chọn): công thức bằng lời, số của lượt, giá trị từng kịch bản, kịch bản không có giá trị."""
    ri, x, mk = ctx.get("residual_income") or {}, (ctx.get("methods") or {}).get("residual_income"), ctx.get("market")
    if not ri or not x or not mk:
        return []
    one = next(iter(ri.values()))
    g = ti_le(x["g"])
    ys = one.get("years") or []
    span = f" {ys[0]}–{ys[-1]}" if ys else ""
    text = (f"Lợi nhuận thặng dư của mỗi kịch bản = vốn chủ công ty mẹ tại ngày định giá + giá trị hiện tại của phần LNST công ty mẹ vượt chi "
            f"phí vốn chủ sở hữu từng năm dự phóng{span} + giá trị cuối kỳ của phần vượt năm cuối tăng {g} mỗi năm, chiết khấu theo chi phí vốn "
            f"chủ sở hữu {ti_le(one['ke'])} = lãi suất phi rủi ro {ti_le(mk['rf'])} + beta {so(x['beta'], 2)} × phần bù rủi ro thị trường "
            f"{ti_le(mk['erp'])}; LNST và vốn chủ là của chính kịch bản, cùng cách công cụ định giá")
    shown = [f"{NAMES[k]} {so(p['pb_implied'], 2)} lần" for k, p in ri.items() if "pb_implied" in p and "refused" not in p]
    out = [text + (f" (P/B tương đương: {', '.join(shown)})." if shown else ".")]
    out += [f"Kịch bản {NAMES[k]} không có giá trị: {p['refused']}." for k, p in ri.items() if "refused" in p]
    return out


# ------------------------------------------------------------------------------------------------------------ điểm vào
def run(inp: dict, *, model=None) -> dict:
    """Điểm vào: một đối tượng JSON vào, một đối tượng JSON ra. Lỗi đầu vào -> {"status": "refused", "code", "missing"};
    mô hình lỗi -> {"status": "error", "code", "detail"}."""
    try:
        return {"status": "ok", "result": build(inp, model=model)}
    except Refuse as e:
        return {"status": "refused", "code": e.code, "missing": [{"field": a, "why": w} for a, w in e.missing]}
    except Fail as e:
        return {"status": "error", "code": e.code, "detail": e.detail}
