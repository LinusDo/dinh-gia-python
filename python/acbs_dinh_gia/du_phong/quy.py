"""Lập lịch kỳ dự phóng và giả định cho từng quý.

Nhận lịch sử báo cáo (`History`), khuôn ngành (`Template`) và giả định năm `{tên: Value}`.
Trả `Plan` (quý dự phóng nối tiếp quý công bố cuối, rồi các năm còn lại) và giả định quý `{tên: Value}`,
mỗi `Value.values` có một số cho mỗi quý trong `plan.quarters`. Số tiền tính bằng đồng.
"""

from dataclasses import dataclass, field
import pandas as pd
import numpy as np
from .du_lieu import fiscal_year, shift_label, year_quarters, year_days, period_days
from .nam import Value, ttm_signal
from .bat_thuong import adjustments
from .luat_du_phong import ap_dung

SO_QUY_LICH_SU = 40
SPAN_MAC_DINH = 8


@dataclass
class Plan:
    origin: str  # Năm báo cáo đầy đủ cuối cùng.
    years: list[str]  # Mọi năm dự phóng.
    q_origin: str | None = None  # Quý công bố cuối cùng, None nếu chỉ chạy theo năm.
    quarters: list[str] = field(default_factory=list)  # Quý dự phóng.
    q_years: list[str] = field(default_factory=list)  # Năm có quý dự phóng.
    annual: list[str] = field(default_factory=list)  # Năm dự phóng chạy theo năm, sau phần quý.
    actual: dict = field(default_factory=dict)  # {năm: quý đã công bố trong năm}.

    @property
    def periods(self) -> list[str]:
        return self.quarters + self.annual

    def year_index(self, label: str) -> int:
        return fiscal_year(label) - int(self.origin) - 1


def make_plan(h, origin: str, horizon: int) -> Plan:
    """Chạy theo quý khi đã có quý IV năm gốc và đủ quý cùng kỳ năm trước. Không đủ thì chỉ chạy theo năm."""
    years = [str(int(origin) + i) for i in range(1, horizon + 1)]
    chi_nam = Plan(origin, years, annual=list(years))
    da_cong_bo = list(h.periods_by("Q"))
    if not da_cong_bo:
        return chi_nam
    quy_cuoi = da_cong_bo[-1]
    if quy_cuoi < f"{origin}Q4":
        return chi_nam
    # Dự phóng quý đến hết năm sau năm của quý cuối, không quá năm dự phóng cuối.
    nam_ket_thuc = min(fiscal_year(quy_cuoi) + 1, int(years[-1]))
    quarters, q = [], shift_label(quy_cuoi, 1)
    while fiscal_year(q) <= nam_ket_thuc:
        quarters.append(q)
        q = shift_label(q, 1)
    if not quarters:
        return chi_nam
    q_years = sorted({str(fiscal_year(x)) for x in quarters})
    co = set(da_cong_bo)
    actual = {}
    for y in q_years:
        da_xong = [x for x in year_quarters(y) if x <= quy_cuoi]
        if any(x not in co for x in da_xong):
            return chi_nam
        actual[y] = da_xong
    if int(q_years[0]) != int(origin) + 1:
        return chi_nam
    nam_dau = [q for q in quarters if fiscal_year(q) == int(q_years[0])]
    if any(shift_label(q, -4) not in co for q in nam_dau):
        return chi_nam
    annual = [y for y in years if int(y) > int(q_years[-1])]
    return Plan(origin, years, quy_cuoi, quarters, q_years, annual, actual)


def anchor_weight(plan: Plan, cfg: dict, period: str) -> float:
    """Trọng số kéo dự phóng về số cùng kỳ năm trước. Năm đầu tăng dần theo quý, các năm sau giảm theo `year_decay`."""
    neo = cfg.get("anchor") or {}
    if not neo.get("assumptions") or not plan.quarters:
        return 0.0
    goc = float(neo.get("weight", 0.0))
    giam = list(neo.get("year_decay", [1.0]))
    so_nam = fiscal_year(period) - fiscal_year(plan.quarters[0])
    if so_nam <= 0:
        return goc * min(plan.quarters.index(period) + 1, 4) / 4.0
    return goc * float(giam[min(so_nam, len(giam) - 1)])


def _neo_cung_ky(plan: Plan, cfg: dict, out: dict, lich_su: dict) -> None:
    """Pha giả định quý với số cùng quý năm trước (thực tế hoặc vừa dự phóng). Ghi đè `out`."""
    neo = cfg.get("anchor") or {}
    for ten, kieu in (neo.get("assumptions") or {}).items():
        gia_tri = out.get(ten)
        if gia_tri is None or not gia_tri.values:
            continue
        chuoi = lich_su.get(ten)
        mau_so = lich_su.get(f"{ten}__den")
        vals = list(gia_tri.values)
        da_tinh: dict[str, float] = {}
        for i, q in enumerate(plan.quarters):
            x, w = vals[i], anchor_weight(plan, cfg, q)
            ref = None
            if kieu == "zero":
                ref = 0.0
            else:
                cung_ky = shift_label(q, -4)
                if cung_ky in da_tinh:
                    ref = da_tinh[cung_ky]
                elif chuoi is not None and cung_ky in chuoi.index and pd.notna(chuoi[cung_ky]):
                    ref = float(chuoi[cung_ky])
                    # Quý cùng kỳ có quy mô nhỏ so với bốn quý gần nhất thì tin ít hơn.
                    if neo.get("den_weighted") and mau_so is not None and cung_ky in mau_so.index and pd.notna(mau_so[cung_ky]):
                        gan_day = mau_so.loc[: plan.q_origin].dropna().iloc[-4:]
                        if len(gan_day) and gan_day.abs().mean() > 0:
                            w = w * min(1.0, abs(float(mau_so[cung_ky])) / float(gan_day.abs().mean()))
            if x is not None and ref is not None and w > 0:
                x = (1 - w) * x + w * ref
            vals[i] = x
            if x is not None:
                da_tinh[q] = x
        gia_tri.values = tuple(vals)


def chia_theo_ngay(value, q):
    """Phần của quý `q` trong số tiền cả năm, theo số ngày."""
    return None if value is None else value * period_days(q) / year_days(fiscal_year(q))


def _ema(values: list[float], span: float) -> float:
    return float(pd.Series(values, dtype="float64").ewm(span=span, adjust=True).mean().iloc[-1])


def _ttm_dung_duoc(tong_mau_so: float, e: float, spec) -> bool:
    lo, hi = spec["range"]
    return tong_mau_so > 0 and np.isfinite(e) and (lo is None or e >= lo) and (hi is None or e <= hi)


def _khoan_lap_lai(qm, plan: Plan, thong_ke: dict, gia_tri_nam: Value, theo_nam: list) -> Value:
    """Lợi nhuận khác chỉ lấy mức gần đây khi đủ quý dương và đủ lớn so với lợi nhuận trước thuế."""
    tu, mau = qm.pair(thong_ke["pair"])
    cua_so = int(thong_ke.get("window", 8))
    bang = pd.DataFrame({"x": tu.loc[: plan.q_origin], "pbt": mau.loc[: plan.q_origin]}).dropna().iloc[-cua_so:]
    so_quy_duong = int((bang["x"] > 0).sum())
    tong, tong_pbt = float(bang["x"].sum()), float(bang["pbt"].sum())
    ty_trong = tong / tong_pbt if tong_pbt > 0 else None
    dung = (
        len(bang) == cua_so
        and so_quy_duong >= int(thong_ke.get("min_positive", 6))
        and ty_trong is not None
        and ty_trong >= float(thong_ke.get("min_share", 0.10))
    )
    if not dung:
        return Value(tuple(chia_theo_ngay(v, q) for v, q in zip(theo_nam, plan.quarters)), gia_tri_nam.source)
    k, tran = int(thong_ke.get("level_quarters", 2)), float(thong_ke.get("max_to_avg4", 1.5))
    gan_day = float(bang["x"].iloc[-k:].mean())
    bon_quy = float(bang["x"].iloc[-4:].mean())
    muc = min(gan_day, tran * bon_quy) if bon_quy > 0 else gan_day
    return Value((muc,) * len(plan.quarters), "history", dict(quarterly="quarter_only", recurring=True))


def _chuoi_quy(ten, spec, thong_ke, cfg, qm, tpl, annual):
    """Chọn chuỗi tỷ lệ lịch sử theo quý. Trả (chuỗi, (tử, mẫu) hoặc None). Không có chuỗi thì trả (None, None)."""
    if ten in cfg["annual_only"]:
        return None, None
    if spec.get("type") == "history":
        chuoi = qm.series(spec["metric"])
        if thong_ke.get("pair"):
            return chuoi, qm.pair(thong_ke["pair"])
        if cfg["weighted_ema"] or thong_ke.get("stat") == "ttm_momentum":
            return chuoi, qm.pair(spec["metric"])
        return chuoi, None
    if spec.get("type") == "cost_structure" and spec.get("part") == "variable":
        # Phần biến đổi của chi phí = (chi phí - phần cố định) / doanh thu.
        ten_co_dinh = next(
            (
                k
                for k, x in tpl.specs.items()
                if x.get("type") == "cost_structure"
                and x.get("part") == "fixed"
                and x.get("expense_metric") == spec["expense_metric"]
            ),
            None,
        )
        co_dinh = annual[ten_co_dinh].values[0] if ten_co_dinh in annual else None
        if co_dinh is not None:
            so_ngay = qm.q["days"]
            chi_phi = qm.series(spec["expense_metric"])
            doanh_thu = qm.series("revenue_amount")
            chuoi = (chi_phi - co_dinh * so_ngay / 365.0) / doanh_thu.where(doanh_thu > 0)
            cap = (chi_phi - co_dinh * so_ngay / 365.0, doanh_thu.where(doanh_thu > 0)) if cfg["weighted_ema"] else None
            return chuoi, cap
    return None, None


def _chuoi_ban_dau(chuoi, cap, thong_ke, q_origin):
    """Lấy tối đa 40 quý đến quý gốc. Trả (tỷ lệ, tử, mẫu); tử và mẫu là None khi không dùng cặp."""
    if cap is not None:
        tu, mau = cap
        dung = tu.loc[:q_origin].notna() & mau.loc[:q_origin].notna() & (mau.loc[:q_origin] != 0)
        ky = list(tu.loc[:q_origin][dung].index)[-SO_QUY_LICH_SU:]
        ds_tu, ds_mau = [float(tu[i]) for i in ky], [float(mau[i]) for i in ky]
        return [a / b for a, b in zip(ds_tu, ds_mau)], ds_tu, ds_mau
    con = chuoi.loc[:q_origin].iloc[-SO_QUY_LICH_SU:].dropna()
    ty_le = [float(x) for x in con]
    tuoi = thong_ke.get("max_age_quarters")
    # Số cuối quá cũ thì bỏ, dùng giả định năm.
    if tuoi is not None and len(con) and con.index[-1] < shift_label(q_origin, -int(tuoi)):
        ty_le = []
    return ty_le, None, None


def _uoc_luong(kieu, ty_le, tu, mau, thong_ke, spec, cua_so, span, qua_ngan):
    """Một giá trị ước lượng từ chuỗi hiện có theo kiểu thống kê `kieu`."""
    if not ty_le:
        return None
    if qua_ngan:
        return ty_le[-1]
    if kieu == "ttm_momentum" and tu is not None:
        ttm = sum(tu[-cua_so:]) / sum(mau[-cua_so:])
        phi = float(thong_ke.get("phi", 0.25))
        if thong_ke.get("momentum_by_den"):
            e = ttm + phi * (tu[-1] - ttm * mau[-1]) / (sum(mau[-cua_so:]) / cua_so)
        else:
            e = ttm + phi * (ty_le[-1] - ttm)
        if thong_ke.get("range_fallback") and not _ttm_dung_duoc(sum(mau[-cua_so:]), e, spec):
            return None
        return e
    if kieu == "mean":
        return float(pd.Series(ty_le[-cua_so:]).mean())
    if kieu == "wmean":
        c = ty_le[-cua_so:]
        return sum((i + 1) * v for i, v in enumerate(c)) / sum(range(1, len(c) + 1))
    if tu is not None:
        return _ema(tu, span) / _ema(mau, span)
    return _ema(ty_le, span)


def _cuon_quy(theo_nam, ty_le, tu, mau, kieu, thong_ke, spec, span, lam):
    """Ước lượng từng quý, pha với giả định năm theo `lam`, rồi nối số vừa dự phóng vào chuỗi cho quý sau."""
    cua_so = int(thong_ke.get("window", 4))
    qua_ngan = 0 < len(ty_le) < (span if kieu == "ema" else cua_so)
    vals = []
    for y in theo_nam:
        e = _uoc_luong(kieu, ty_le, tu, mau, thong_ke, spec, cua_so, span, qua_ngan)
        if e is None:
            x = y
        elif y is None:
            x = e if lam == 1.0 else None
        else:
            x = lam * e + (1 - lam) * y
        vals.append(x)
        if x is not None:
            # Nối cả số dự phóng vào chuỗi, kể cả lợi suất và chi phí vốn ngân hàng.
            ty_le.append(x)
            if tu is not None:
                mau_tb = (sum(mau[-cua_so:]) / len(mau[-cua_so:])) if kieu == "ttm_momentum" else _ema(mau, span)
                tu.append(x * mau_tb)
                mau.append(mau_tb)
    return vals


def _doanh_thu_quy(h, plan, tpl, cfg, annual, out):
    """Tăng trưởng doanh thu quý theo cách riêng của ngành, ghi đè các quý tính được."""
    rc = cfg.get("revenue_components")
    if not rc:
        return
    ten = rc["assumption"]
    tin_hieu = rc.get("builder") == "ttm_signal"
    tang_truong = ttm_signal(h, plan, tpl.specs[ten]) if tin_hieu else revenue_components(h, plan, rc, annual[ten])
    if tang_truong is not None:
        vals = tuple(b if v is None else v for v, b in zip(tang_truong, out[ten].values))
        out[ten] = Value(vals, "history", dict(quarterly="ttm_signal" if tin_hieu else "revenue_components"))


def quarter_defaults(h, plan, tpl, annual, items):
    cfg = tpl.quarter
    qm = tpl.metrics(h, plan.q_origin, False, adjustments(items, False))
    out, lich_su = {}, {}
    for ten, spec in tpl.specs.items():
        gia_tri_nam = annual[ten]
        theo_nam = [gia_tri_nam.values[plan.year_index(q)] for q in plan.quarters]
        thong_ke = cfg["quarter_stats"].get(ten, {})
        if thong_ke.get("stat") == "recurring_mean":
            # Dùng số chưa loại khoản bất thường vì chính khoản này là đối tượng cần đo.
            qm_goc = tpl.metrics(h, plan.q_origin, False)
            out[ten] = _khoan_lap_lai(qm_goc, plan, thong_ke, gia_tri_nam, theo_nam)
            continue
        if spec["unit"] == "VND":
            out[ten] = Value(tuple(chia_theo_ngay(v, q) for v, q in zip(theo_nam, plan.quarters)), gia_tri_nam.source)
            continue
        chuoi, cap = _chuoi_quy(ten, spec, thong_ke, cfg, qm, tpl, annual)
        if chuoi is None:
            out[ten] = Value(tuple(theo_nam), gia_tri_nam.source)
            continue
        lich_su[ten] = ((cap[0] / cap[1]) if cap is not None else chuoi).replace([np.inf, -np.inf], np.nan)
        if cap is not None:
            lich_su[f"{ten}__den"] = cap[1]
        ty_le, tu, mau = _chuoi_ban_dau(chuoi, cap, thong_ke, plan.q_origin)
        lam = 1.0 if ten in cfg["quarter_only"] else float(thong_ke.get("lambda", cfg["lambda"]))
        kieu = thong_ke.get("stat", "ema")
        vals = _cuon_quy(theo_nam, ty_le, tu, mau, kieu, thong_ke, spec, cfg["ema_span_quarters"], lam)
        out[ten] = Value(tuple(vals), gia_tri_nam.source, dict(quarterly="quarter_only" if lam == 1.0 else "blend"))
    _doanh_thu_quy(h, plan, tpl, cfg, annual, out)
    _neo_cung_ky(plan, cfg, out, lich_su)
    for k, ref in cfg["caps"].items():
        out[k].values = tuple(
            x if x is None or r is None else min(x, r) for x, r in zip(out[k].values, out[ref].values)
        )
    ap_dung(h, plan, tpl, qm, out)
    return out


def seasonal_shares(rev: pd.Series, last: str, span_years: float = 5, window_years: int = 10) -> dict:
    """Tỷ trọng doanh thu từng quý trong năm, bình quân EMA trên các năm đủ bốn quý dương."""
    years = sorted({q[:4] for q in rev.index if q <= last})
    rows = {}
    for y in years:
        qs = year_quarters(y)
        if all(q in rev.index and pd.notna(rev[q]) and rev[q] > 0 and q <= last for q in qs):
            tot = sum(float(rev[q]) for q in qs)
            rows[y] = [float(rev[q]) / tot for q in qs]
    rows = dict(list(rows.items())[-window_years:])
    if not rows:
        # Không có năm đủ số thì chia theo số ngày của một năm không nhuận.
        d = [period_days(f"2025Q{i}") for i in range(1, 5)]
        return {i + 1: d[i] / sum(d) for i in range(4)}
    df = pd.DataFrame(rows).T
    sh = {i + 1: float(df[i].ewm(span=span_years, adjust=True).mean().iloc[-1]) for i in range(4)}
    tot = sum(sh.values())
    return {k: v / tot for k, v in sh.items()}


def _ty_trong_mua_vu(doanh_thu, plan, rc):
    ty_trong = seasonal_shares(
        pd.Series(doanh_thu),
        plan.q_origin,
        float(rc.get("seasonal_span_years", 5)),
        int(rc.get("seasonal_window_years", 10)),
    )
    # Kéo tỷ trọng về 1/4 để một năm bất thường không làm lệch mùa vụ quá mức.
    alpha = rc["seasonal_shrink"]
    return {k: 0.25 + alpha * (v - 0.25) for k, v in ty_trong.items()}


def revenue_components(h, plan: Plan, rc: dict, annual_av: Value) -> list | None:
    """Doanh thu quý = pha ba cách: từ quý liền trước, từ cùng kỳ năm trước, từ tăng trưởng năm. Trả tăng trưởng so cùng kỳ."""
    code = rc.get("code", "ISA3")
    flows = h.flows("IS")
    if code not in flows.columns:
        return None
    doanh_thu = {k: float(v) for k, v in flows[code].loc[: plan.q_origin].items() if pd.notna(v)}
    lich_su = [q for q in doanh_thu if q <= plan.q_origin]
    n = int(rc.get("level_quarters", 2))
    if len(lich_su) < n + 4 or any(shift_label(plan.q_origin, -i) not in doanh_thu for i in range(max(n, 4))):
        return None
    mua = _ty_trong_mua_vu(doanh_thu, plan, rc)
    tang_cung_ky = []
    for q in lich_su[-SO_QUY_LICH_SU:]:
        cung_ky = shift_label(q, -4)
        if cung_ky in doanh_thu and doanh_thu[cung_ky] > 0 and doanh_thu[q] > 0:
            tang_cung_ky.append(doanh_thu[q] / doanh_thu[cung_ky] - 1)
    vals = []
    for q in plan.quarters:
        g = annual_av.values[plan.year_index(q)]
        cung_ky, quy_truoc = shift_label(q, -4), shift_label(q, -1)
        if g is None or g <= -1 or cung_ky not in doanh_thu or quy_truoc not in doanh_thu or doanh_thu[cung_ky] <= 0:
            vals.append(None)
            continue
        ket_qua = _doanh_thu_mot_quy(q, g, doanh_thu, mua, tang_cung_ky, rc, n)
        if ket_qua is None:
            vals.append(None)
            continue
        r, nen = ket_qua
        doanh_thu[q] = r
        tang_cung_ky.append(r / nen - 1)
        vals.append(r / doanh_thu[cung_ky] - 1)
    return vals


def _doanh_thu_mot_quy(q, g, doanh_thu, mua, tang_cung_ky, rc, n):
    """Trả (doanh thu quý q, mức nền) hoặc None khi mức nền không dương."""
    w = rc.get("weights", {})
    w_quy, w_cung_ky, w_nam = float(w.get("qoq", 0.5)), float(w.get("yoy", 0.15)), float(w.get("year", 0.35))
    span = float(rc.get("ema_span_quarters", SPAN_MAC_DINH))
    tran_boi = rc.get("max_to_avg4")

    def mua_cua(x):
        return mua[int(x[-1])]

    # Mức nền: bình quân n quý gần nhất đã bỏ mùa vụ, lùi về giữa năm rồi nhân lại mùa vụ của quý này.
    gan_nhat = [shift_label(q, -k) for k in range(1, n + 1)]
    muc_chay = sum(doanh_thu[x] / mua_cua(x) for x in gan_nhat) / n
    lui = 4 - (n + 1) / 2
    nen = muc_chay / (1 + g) ** (lui / 4) * mua_cua(q)
    if nen <= 0:
        return None
    e = (tang_cung_ky[-1] if 0 < len(tang_cung_ky) < span else _ema(tang_cung_ky, span)) if tang_cung_ky else g
    quy_truoc = shift_label(q, -1)
    theo_quy = doanh_thu[quy_truoc] * mua[int(q[-1])] / mua[(int(q[-1]) - 2) % 4 + 1] * (1 + g) ** 0.25
    theo_cung_ky = nen * (1 + e)
    theo_nam = nen * (1 + g)
    r = w_quy * theo_quy + w_cung_ky * theo_cung_ky + w_nam * theo_nam
    # Không vượt `max_to_avg4` lần bình quân bốn quý gần nhất (đã nhân mùa vụ).
    bon_quy = [doanh_thu.get(shift_label(q, -k)) for k in range(1, 5)]
    if tran_boi and all(x is not None for x in bon_quy) and sum(bon_quy) > 0:
        tran = tran_boi * sum(bon_quy) / 4 * 4 * mua_cua(q)
        if r > tran:
            r = tran
    return r, nen
