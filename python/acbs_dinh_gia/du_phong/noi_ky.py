"""Ghép giả định quý với giả định năm thành một mảng theo kỳ, rồi chỉnh theo kết quả đã tính.

Nhận lịch kỳ (`Plan`), khuôn ngành, giả định năm và quý `{tên: Value}`.
Trả và ghi đè mảng giả định `a = {tên: [giá trị theo plan.periods]}`, quý trước rồi tới năm.
- `apply_targets`: khi năm có mục tiêu (do đổi phạm vi hợp nhất hoặc số của báo cáo ACBS), giải lại các quý còn lại để cả năm khớp mục tiêu.
- `apply_handoff`: các năm sau phần quý bắt đầu từ mức bốn quý vừa dự phóng rồi nhạt dần về giả định năm.
"""

import pandas as pd
import numpy as np
from .du_lieu import fiscal_year, year_quarters, year_days, period_days
from .nam import Value
from .quy import Plan, anchor_weight, chia_theo_ngay


def _quy_khi_doi_pham_vi(plan, tpl, ten, gia_tri, mac_dinh_quy):
    # Năm bị đổi thì chia số năm theo ngày. Năm giữ nguyên thì dùng giả định quý gốc nếu có.
    q = []
    for ky, goc in zip(plan.quarters, mac_dinh_quy[ten].values):
        v = gia_tri.values[plan.year_index(ky)]
        doi = ky[:4] in gia_tri.basis["override_years"]
        if tpl.specs[ten]["unit"] == "VND":
            so_ngay = sum(period_days(x) for x in plan.quarters if x[:4] == ky[:4])
            v = v * period_days(ky) / so_ngay if doi else chia_theo_ngay(v, ky)
        elif not doi and goc is not None:
            v = goc
        q.append(v)
    return Value(tuple(q), gia_tri.source)


def _neo_nam(plan, cfg, kieu, gia_tri_quy, theo_nam):
    # Các năm sau phần quý cũng kéo về mức bốn quý cuối, trọng số giảm theo năm.
    bon_quy = [v for v in gia_tri_quy.values[-4:] if v is not None]
    truoc = 0.0 if kieu == "zero" else (sum(bon_quy) / len(bon_quy) if bon_quy else None)
    for j, y in enumerate(plan.annual):
        w = anchor_weight(plan, cfg, y)
        if truoc is not None and theo_nam[j] is not None and w > 0:
            theo_nam[j] = (1 - w) * theo_nam[j] + w * truoc
        if kieu != "zero" and theo_nam[j] is not None:
            truoc = theo_nam[j]


def period_arrays(plan, tpl, resolved, qdefaults):
    """Trả (mảng giả định theo kỳ, giả định quý đã dùng)."""
    cfg = tpl.quarter
    a, gia_tri_quy = {}, {}
    for ten, gia_tri in resolved.items():
        theo_nam = [gia_tri.values[plan.year_index(y)] for y in plan.annual]
        if gia_tri.source == "rebase":
            gia_tri_quy[ten] = _quy_khi_doi_pham_vi(plan, tpl, ten, gia_tri, qdefaults)
        else:
            gia_tri_quy[ten] = qdefaults[ten]
            gq = gia_tri_quy[ten].values
            # Chỉ tiêu chỉ có ý nghĩa theo quý thì các năm sau giữ số quý cuối.
            if ten in cfg["quarter_only"] and gq and gq[-1] is not None:
                theo_nam = [gq[-1]] * len(plan.annual)
            kieu = (cfg["anchor"].get("assumptions") or {}).get(ten)
            if kieu and plan.annual:
                _neo_nam(plan, cfg, kieu, gia_tri_quy[ten], theo_nam)
        a[ten] = list(gia_tri_quy[ten].values) + theo_nam
    return a, gia_tri_quy


def ky_tinh_tu_cung_ky(plan: Plan, gia_tri: Value) -> list[bool]:
    """Kỳ nào có tăng trưởng nhập cho cả năm. Số dư quý đó tính từ cùng quý năm trước, để quý IV khớp đúng số năm."""
    nam = gia_tri.basis["override_years"] if gia_tri.source == "rebase" else ()
    return [q[:4] in nam for q in plan.quarters] + [False] * len(plan.annual)


def cash_dividend_schedule(plan: Plan, amounts: dict[str, float]) -> list[float | None]:
    """Cổ tức tiền mặt còn phải chi của năm chia cho các quý dự phóng theo số ngày (vá 02)."""
    so_ngay = {y: sum(period_days(q) for q in plan.quarters if q[:4] == y) for y in plan.q_years}
    quy = [amounts[q[:4]] * period_days(q) / so_ngay[q[:4]] if q[:4] in amounts else None for q in plan.quarters]
    return quy + [amounts.get(y) for y in plan.annual]


def _dau(bieu_thuc: str) -> tuple[int, str]:
    """"-cogs" -> (-1, "cogs")."""
    return (-1, bieu_thuc[1:]) if bieu_thuc.startswith("-") else (1, bieu_thuc)


def _dong(bang: pd.DataFrame, bieu_thuc: str, cot) -> pd.Series:
    dau, dong = _dau(bieu_thuc)
    return dau * bang.loc[dong, list(cot)].astype(float)


def _tong_mau_so(muc_tieu: dict, y: str, bang: pd.DataFrame) -> float:
    """Mẫu số cả năm: tổng luồng bốn quý, số dư cuối năm, hoặc bình quân số dư cuối năm trước và cuối năm nay."""
    (kieu, dong), = muc_tieu["base"].items()
    if kieu == "flow":
        return float(bang.loc[dong, year_quarters(y)].astype(float).sum().sum())
    cuoi = bang.loc[dong, f"{y}Q4"].astype(float).sum()
    if kieu == "close":
        return float(cuoi)
    return float((bang.loc[dong, f"{int(y) - 1}Q4"].astype(float).sum() + cuoi) / 2)


def fixed_quarters(muc_tieu: dict, resolved: dict, plan: Plan, y: str) -> pd.Series:
    """Phần chi phí cố định của từng quý năm `y`, tăng theo `fixed_growth` như trong tinh_ky."""
    ca_nam = year_quarters(y)
    if not muc_tieu.get("fixed"):
        return pd.Series(0.0, index=ca_nam)
    co_dinh = resolved[muc_tieu["fixed"]].values[plan.year_index(y)] or 0.0
    ten_tang, chi_so, theo_quy = muc_tieu.get("fixed_growth"), 1.0, {}
    for q in plan.quarters:
        if q > ca_nam[-1]:
            break
        g = (resolved[ten_tang].values[plan.year_index(q)] or 0.0) if ten_tang in resolved else 0.0
        chi_so *= (1 + g) ** 0.25
        if q in ca_nam:
            theo_quy[q] = chi_so
    return pd.Series({q: co_dinh * period_days(q) / year_days(y) * theo_quy.get(q, 1.0) for q in ca_nam})


def _giai_quy_con_lai(muc_tieu, gia_tri_nam, y, quy_con, quy_xong, bang, resolved, plan, vals):
    """Giá trị chung cho các quý còn lại để cả năm `y` đạt `gia_tri_nam`. Trả None khi không giải được."""
    kieu = muc_tieu["kind"]
    ca_nam = year_quarters(y)
    if kieu == "rate":
        x0 = [vals[plan.quarters.index(q)] for q in quy_con]
        if any(x is None or abs(x) < 1e-12 for x in x0):
            return None
        tu = _dong(bang, muc_tieu["num"], ca_nam)
        co_dinh = fixed_quarters(muc_tieu, resolved, plan, y)
        mau = _tong_mau_so(muc_tieu, y, bang)
        tu_thuc_te = float(tu[quy_xong].sum()) if quy_xong else 0.0
        # Phần biến đổi của tử số tỷ lệ thuận với giá trị giả định, nên quy về "đơn vị" rồi giải tuyến tính.
        # Tỷ lệ năm tính trên phần biến đổi: (tử số cả năm - chi phí cố định cả năm) / mẫu số, như `handoff_level`.
        # Ví dụ chi phí bán hàng, doanh thu cả năm `mau` = 1.000, chi phí cố định 10 mỗi quý.
        # - Quý I, II đã có: chi phí 30 và 40, nên `tu_thuc_te` = 70, phần biến đổi 70 - 20 = 50.
        # - Quý III, IV còn lại, doanh thu 200 và 300, giả định đang là `x0` = 5%: chi phí 20 và 25.
        #   `don_vi` = (20 - 10) / 5% + (25 - 10) / 5% = 500, tức phần biến đổi khi tỷ lệ bằng 1.
        # - Mục tiêu năm 8%: `c` = (8% × 1.000 + 40 - 70 - 20) / 500 = 6%.
        #   Kiểm lại: phần biến đổi cả năm 50 + 6% × 500 = 80 = 8% × 1.000.
        don_vi = sum((float(tu[q]) - co_dinh[q]) / x for q, x in zip(quy_con, x0))
        if abs(don_vi) < 1e-9:
            return None
        c = (gia_tri_nam * mau + float(co_dinh.sum()) - tu_thuc_te - float(co_dinh[quy_con].sum())) / don_vi
        return [c] * len(quy_con)
    if kieu == "run_rate":
        dau, dong = _dau(muc_tieu["line"])
        luy_ke = float((dau * bang.loc[dong, quy_xong].astype(float)).sum()) if quy_xong else 0.0
        so_ngay = sum(period_days(q) for q in quy_con)
        return [(gia_tri_nam * year_days(y) / 365.0 - luy_ke) * 365.0 / so_ngay] * len(quy_con)
    return None


def apply_targets(plan: Plan, tpl, resolved: dict, qvals: dict, a: dict, quarter_table: pd.DataFrame) -> list[str]:
    """Trả tên các giả định đã chỉnh."""
    cfg = tpl.quarter
    da_chinh = []
    so_quy = len(plan.quarters)
    for ten, gia_tri in resolved.items():
        if gia_tri.source != "rebase" or ten not in cfg["targets"]:
            continue
        muc_tieu = cfg["targets"][ten]
        vals = list(qvals[ten].values)
        doi = False
        nam_doi = gia_tri.basis["override_years"]
        for y in plan.q_years:
            gia_tri_nam = gia_tri.values[plan.year_index(y)]
            if gia_tri_nam is None or (nam_doi is not None and y not in nam_doi):
                continue
            quy_con = [q for q in plan.quarters if str(fiscal_year(q)) == y]
            quy_xong = plan.actual.get(y, [])
            try:
                moi = _giai_quy_con_lai(muc_tieu, gia_tri_nam, y, quy_con, quy_xong, quarter_table, resolved, plan, vals)
            except (KeyError, ZeroDivisionError, TypeError, ValueError):
                moi = None  # Thiếu dòng hoặc mẫu số bằng 0 thì giữ giá trị cũ.
            if moi is None:
                continue
            for q, x in zip(quy_con, moi):
                vals[plan.quarters.index(q)] = x
            doi = True
        if doi:
            qvals[ten] = Value(tuple(vals), gia_tri.source)
            a[ten][:so_quy] = vals
            da_chinh.append(ten)
    return da_chinh


HANDOFF_BASIS = ("blend", "quarter_only", "revenue_components")


def handoff_weight(j: int, hold_years: int, fade_years: int) -> float:
    if j <= hold_years:
        return 1.0
    return max(0.0, 1.0 - (j - hold_years) / float(fade_years)) if fade_years > 0 else 0.0


def _binh_quan_bon_quy(values):
    bon_quy = [v for v in values[-4:] if v is not None]
    return sum(bon_quy) / 4.0 if len(bon_quy) == 4 else None


def handoff_level(tpl, table: pd.DataFrame, y: str, aid: str, resolved: dict, q_values: tuple, plan: Plan) -> float | None:
    """Mức của giả định `aid` đo trên cả năm `y` vừa tính xong. Không đo được thì lấy bình quân bốn quý."""
    cfg = tpl.quarter
    noi = cfg.get("handoff") or {}
    binh_quan = _binh_quan_bon_quy(q_values)
    ca_nam = year_quarters(y)
    q4_truoc = f"{int(y) - 1}Q4"
    muc_tieu = cfg["targets"].get(aid)
    so_du = (noi.get("stock_growth") or {}).get(aid)
    try:
        if so_du:
            dau, cuoi = float(table.loc[so_du, q4_truoc]), float(table.loc[so_du, f"{y}Q4"])
            return cuoi / dau - 1.0 if dau > 0 else None
        # Tỷ lệ trên số dư (lợi suất, chi phí tín dụng) lấy thẳng bình quân bốn quý của giả định.
        if muc_tieu is None or (muc_tieu.get("base") and "flow" not in muc_tieu["base"]):
            return binh_quan
        kieu = muc_tieu["kind"]
        if kieu == "rate":
            tu = float(_dong(table, muc_tieu["num"], ca_nam).sum())
            co_dinh = float(fixed_quarters(muc_tieu, resolved, plan, y).sum())
            mau = _tong_mau_so(muc_tieu, y, table)
            return (tu - co_dinh) / mau if mau else None
        if kieu == "amount":
            return float(_dong(table, muc_tieu["line"], ca_nam).sum())
        if kieu == "days":
            dong_chay = float(_dong(table, muc_tieu["flow"], ca_nam).sum())
            return float(table.loc[muc_tieu["balance"], f"{y}Q4"]) / dong_chay * 365.0 if dong_chay else None
        if kieu == "flow_growth":
            dau, dong = _dau(muc_tieu["line"])
            nay = float((dau * table.loc[dong, ca_nam].astype(float)).sum())
            truoc = float((dau * table.loc[dong, year_quarters(q4_truoc[:4])].astype(float)).sum())
            return nay / truoc - 1.0 if truoc > 0 else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    return binh_quan


def _duoc_noi(ten, gia_tri, gia_tri_quy, qdefaults, a, cfg):
    # Chỉ nối giả định lấy từ lịch sử (hoặc khoản lặp lại), có dự phóng quý và không bị khoá theo quý hay năm.
    if gia_tri_quy is None or ten not in qdefaults or ten not in a:
        return False
    lap_lai = bool(gia_tri_quy.basis.get("recurring")) and gia_tri.source != "rebase"
    return (
        (gia_tri.source == "history" or lap_lai)
        and ten not in cfg["quarter_only"]
        and ten not in cfg["annual_only"]
        and gia_tri_quy.basis.get("quarterly") in HANDOFF_BASIS
    )


def apply_handoff(plan: Plan, tpl, resolved: dict, qvals: dict, qdefaults: dict, a: dict, table: pd.DataFrame) -> bool:
    """Trả True khi có giả định năm bị ghi đè."""
    cfg = tpl.quarter
    noi = cfg.get("handoff") or {}
    if not noi or not plan.annual or not plan.quarters:
        return False
    giu, nhat = int(noi.get("hold_years", 1)), int(noi.get("fade_years", 0))
    y = str(fiscal_year(plan.quarters[-1]))
    so_quy = len(plan.quarters)
    doi = False
    for ten, gia_tri in resolved.items():
        gia_tri_quy = qvals.get(ten)
        if not _duoc_noi(ten, gia_tri, gia_tri_quy, qdefaults, a, cfg):
            continue
        muc = handoff_level(tpl, table, y, ten, resolved, gia_tri_quy.values, plan)
        lo, hi = tpl.specs.get(ten)["range"]
        if muc is None or not np.isfinite(muc) or (lo is not None and muc < lo) or (hi is not None and muc > hi):
            muc = _binh_quan_bon_quy(gia_tri_quy.values)
        if muc is None:
            continue
        for j, nam in enumerate(plan.annual, 1):
            goc = gia_tri.values[plan.year_index(nam)]
            if goc is None:
                continue
            w = handoff_weight(j, giu, nhat)
            a[ten][so_quy + j - 1] = w * muc + (1.0 - w) * goc
            doi = True
    return doi
