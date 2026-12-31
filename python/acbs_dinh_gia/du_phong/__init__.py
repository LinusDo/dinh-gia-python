"""Từ báo cáo đã chốt và chính sách cổ tức, tính bảng L1 v2.7.8 theo năm và quý cho một mã.

Nhận thư mục CSV FIIN của mã, nhóm ngành ("bank", "nonfinancial", "real_estate"), số năm dự phóng, chính sách cổ tức.
Trả dict của `forecast`: hai bảng dạng `grid` (số tỷ đồng dạng chuỗi), các cờ và khoản bất thường.
Thứ tự: đọc lịch sử (du_lieu) -> khoản bất thường (bat_thuong) -> giả định năm (nam) và quý (quy)
-> tính từng kỳ (tinh_ky, nguon_tien) -> chỉnh và ghép bảng (noi_ky, bang) -> ngân hàng có số của báo cáo ACBS: chạy lại
(bao_cao_acbs) -> mã công ty mẹ: cộng công ty con (cong_ty_me). Năm luật chỉnh giả định quý nằm trong luat_du_phong.
"""

import logging
import statistics
from dataclasses import dataclass
from decimal import Decimal
import pandas as pd
from . import bao_cao_acbs, cong_ty_me
from .du_lieu import History, ThieuDuLieu, config
from .nam import Template, Value, annual
from .bat_thuong import detect
from .quy import make_plan, quarter_defaults
from .bang import BILLION, dividends, tables, grid, edge

LOG = logging.getLogger("acbs_dinh_gia")


def route(com_type, icb):
    kind = str(com_type).strip().upper()
    code = str(icb).strip()
    if not code.isdigit() or len(code) > 4:
        return None
    code = code.zfill(4)
    if kind == "CT" and code in ("8633", "8637"):
        return "real_estate"
    if not code.startswith("86"):
        return {"CT": "nonfinancial", "NH": "bank"}.get(kind)


def scope_break(df, cau_hinh):
    """Tìm quý đầu tiên công ty đổi phạm vi hợp nhất, nhìn qua tỷ trọng lãi thiểu số hoặc lãi liên doanh liên kết.

    Trả nhãn quý ("2025Q3") hoặc None. Ví dụ: công ty con thành liên kết thì lãi thiểu số giảm mạnh, lãi liên kết tăng mạnh.
    """
    cot = [x for x in df.columns if x.endswith(" A")]
    if not {"npat", "npat_minority", "pbt", "jv_associates"} <= set(df.index):
        return None

    def ty_trong(tu, mau):
        return [
            None
            if df.loc[mau, x] != df.loc[mau, x] or df.loc[mau, x] <= 0 or df.loc[tu, x] != df.loc[tu, x]
            else float(df.loc[tu, x] / df.loc[mau, x])
            for x in cot
        ]

    thieu_so, lien_ket = ty_trong("npat_minority", "npat"), ty_trong("jv_associates", "pbt")
    c = cau_hinh
    for k in range(max(c["min_before"], len(cot) - c["max_after"]), len(cot)):
        for chuoi, doi in (
            (thieu_so, lambda trung_vi, x: trung_vi >= c["minority_min_share"] and x <= trung_vi * c["minority_ratio"]),
            (lien_ket, lambda trung_vi, x: x >= c["jv_min_share"] and x >= max(trung_vi, 0.01) * c["jv_ratio"]),
        ):
            truoc, sau = chuoi[:k], chuoi[k:]
            if None in sau or sum(x is not None for x in truoc) < c["min_before"]:
                continue
            trung_vi = statistics.median(x for x in truoc if x is not None)
            # Mọi quý từ k trở đi đều khác hẳn trước đó mới coi là đổi phạm vi.
            if all(doi(trung_vi, x) for x in sau):
                return cot[k][:-2]
    return None


def rebase_overrides(doc: dict, first: str) -> dict:
    """Đo lại tỷ lệ chi phí, thuế, thiểu số và thu nhập tài chính từ các quý kể từ `first`.

    Năm dự phóng đầu giữ cơ cấu của lần chạy trước, các năm sau dùng cơ cấu bình quân năm của các quý mới.
    Trả `{giả định: {năm: giá trị}}`. Đọc từ bảng `grid` nên số tiền là tỷ đồng, đổi lại đồng bằng `BILLION`.
    """
    bang_quy, bang_nam = doc["quarterly"], doc["annual"]
    quy_moi = [i for i, c in enumerate(bang_quy["columns"]) if c.endswith(" A") and c[:-2] >= first]
    nam_du_phong = [c for c in bang_nam["columns"] if c.endswith(" F")]
    cot_nam_dau = bang_nam["columns"].index(nam_du_phong[0])
    now = {
        r["line_id"]: sum(Decimal(r["values"][i]) for i in quy_moi)
        for r in bang_quy["rows"]
        if all(r["values"][i] is not None for i in quy_moi)
    }
    run = {r["line_id"]: Decimal(r["values"][cot_nam_dau]) for r in bang_nam["rows"] if r["values"][cot_nam_dau] is not None}

    def shape(v: dict, yearly) -> dict:
        rev = v["net_revenue"]
        return {
            "gross_margin": v["gross_profit"] / rev,
            "selling_expense_ratio": -v["selling_expense"] / rev,
            "selling_fixed_cost": Decimal(0),
            "admin_expense_ratio": -v["admin_expense"] / rev,
            "admin_fixed_cost": Decimal(0),
            "other_financial_expense_ratio": -v["other_financial_expense"] / rev,
            "minority_share": max(Decimal(0), v["npat_minority"] / v["npat"]),
            "effective_tax_rate": -v["income_tax"] / v["pbt"],
            "jv_associates_run_rate": v["jv_associates"] * yearly * BILLION,
            "financial_income_run_rate": v["financial_income"] * yearly * BILLION,
        }

    nam_dau, ve_sau = shape(run, Decimal(1)), shape(now, Decimal(4) / len(quy_moi))
    return {
        k: {c[:4]: round(float(nam_dau[k] if i == 0 else ve_sau[k]), 10) for i, c in enumerate(nam_du_phong)}
        for k in nam_dau
    }


def _dat_gia_dinh_nam(defaults, overrides, tpl, plan):
    """Thay giả định năm bằng số đo từ phạm vi hợp nhất mới hoặc số của báo cáo ACBS, `{giả định: {năm: số}}`.
    Năm không có trong `overrides` giữ mặc định. Ghi lại năm nào thực sự đổi để chỉ chỉnh các năm đó."""
    resolved = defaults.copy()
    for k, values in overrides.items():
        lo, hi = tpl.specs[k]["range"]
        nam_doi = []
        moi = tuple(values.get(y, cu) for y, cu in zip(plan.years, defaults[k].values))
        for y, x, cu in zip(plan.years, moi, defaults[k].values):
            if y not in values:
                continue
            if (lo is not None and x < lo) or (hi is not None and x > hi):
                raise ThieuDuLieu(k)
            if cu is None or abs(x - cu) > 1e-12 * max(1.0, abs(cu)):
                nam_doi.append(y)
        resolved[k] = Value(moi, "rebase", dict(override_years=nam_doi))
    return resolved


@dataclass
class Bang:
    """Bảng dự phóng của một mã trước khi đổi sang dạng `grid`: số đồng, cột "2025 A", "2026 F", "2026Q4 F"."""

    ma: str
    family: str
    h: History
    annual: pd.DataFrame
    quarterly: pd.DataFrame
    publishable: bool
    loss: bool
    amounts: dict
    rebased: bool
    items: list
    so_acbs: dict | None = None  # Báo cáo ACBS và các năm đã dùng, None khi không dùng.


def _so_bao_cao_acbs(ma, so_acbs, plan, defaults, chay):
    """Chạy lại với số của báo cáo ACBS. Trả (bộ bảng hoặc None, khối ghi nguồn hoặc None). Quy đổi lỗi thì lùi về L1."""
    mac_dinh = {ten: dict(zip(plan.years, v.values)) for ten, v in defaults.items()}
    try:
        kq, nam = bao_cao_acbs.ap_dung(so_acbs, plan.q_origin, mac_dinh, chay)
    except (ThieuDuLieu, ArithmeticError, KeyError, StopIteration) as loi:
        LOG.warning("Số báo cáo ACBS %s: lùi về L1 vì %s: %s", ma, type(loi).__name__, loi)
        return None, None
    if not nam:
        return None, None
    LOG.info("Số báo cáo ACBS %s: dùng cho %s", ma, ", ".join(f"{y} (báo cáo {so_acbs[y]['ngay']})" for y in nam))
    return kq, {y: so_acbs[y]["ngay"] for y in nam}


def tinh_bang(folder, ma, requested, years, policy, so_acbs=None):
    """Tính bảng trực tiếp trên BCTC của mã. Thiếu dữ liệu thì ném ThieuDuLieu.

    `so_acbs` là số của báo cáo ACBS còn hạn (`bao_cao_acbs.con_han`), chỉ dùng cho ngân hàng có dự phóng theo quý.
    """
    # VIC chạy trực tiếp trên số hợp nhất. Chính sách xét thay đổi phạm vi vẫn theo ngành yêu cầu.
    settings = config(requested)
    family = settings.get("ticker_family", {}).get(ma, requested)
    tpl = Template(family)
    h = History(folder, ma, family)
    plan = make_plan(h, h.origin, years)
    if plan.quarters:
        h.opening(h.origin)  # Kiểm tra cả bảng cân đối năm trước khi lấy số dư quý.
    items = detect(h, tpl.one_off)
    defaults = annual(h, tpl, plan, items)
    quarterly = quarter_defaults(h, plan, tpl, defaults, items) if plan.quarters else {}
    amounts = dividends(policy, plan)

    def run(params):
        return tables(h, plan, tpl, params, quarterly, amounts, family == "bank")

    ys, qs, publishable, loss = run(defaults)
    first = scope_break(qs, settings["scope"]) if "scope" in settings else None
    if first:
        # Đổi phạm vi hợp nhất: đo lại giả định từ các quý sau khi đổi rồi lập bảng lần nữa.
        doc = dict(annual=grid(h, ys), quarterly=grid(h, qs))
        ys, qs, publishable, loss = run(_dat_gia_dinh_nam(defaults, rebase_overrides(doc, first), tpl, plan))
    nguon = None
    if so_acbs and family == "bank" and plan.quarters:
        kq, nguon = _so_bao_cao_acbs(
            ma, so_acbs, plan, defaults, lambda ov: run(_dat_gia_dinh_nam(defaults, ov, tpl, plan))
        )
        if kq is not None:
            ys, qs, publishable, loss = kq
    return Bang(ma, family, h, ys, qs, publishable, loss, amounts, bool(first), items, nguon)


def forecast(folder, ma, requested, years, policy, so_acbs=None):
    """Trả dict gồm bảng năm, bảng quý (dạng `grid`), các cờ và khoản bất thường. Thiếu dữ liệu thì ném ThieuDuLieu.

    Mã công ty mẹ đang bật trong `cau_hinh/holdings.json` thì kết quả kinh doanh dự phóng theo cách công ty mẹ (`cong_ty_me`),
    khối `cong_ty_me` ghi đã áp dụng hay lý do lùi về cách trực tiếp. Ngân hàng dùng số của báo cáo ACBS thì có khối
    `so_acbs` `{năm: ngày báo cáo}`.
    """
    b = tinh_bang(folder, ma, requested, years, policy, so_acbs)
    me = cong_ty_me.ap_dung(b, folder, years, tinh_bang) if cong_ty_me.khai_bao(ma) else None
    doc = dict(
        annual=grid(b.h, b.annual),
        quarterly=grid(b.h, b.quarterly),
        publishable=b.publishable,
        loss=b.loss,
        ticker=ma,
        family=b.family,
        last=b.h.periods_by("Q")[-1],
        dividends=list(b.amounts),
        rebased=b.rebased,
        one_offs=[[line, q, edge(x)] for line, _, q, x in b.items],
    )
    if me is not None:
        doc["cong_ty_me"] = me
    if b.so_acbs:
        doc["so_acbs"] = b.so_acbs
    return doc
