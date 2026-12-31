"""Tính từng kỳ dự phóng: lợi nhuận, dòng tiền và bảng cân đối cuối kỳ.

Nhận lịch kỳ (`Plan`), giả định theo kỳ `{tên: [giá trị từng kỳ]}` và lịch sử báo cáo (`History`).
Trả DataFrame, mỗi cột một kỳ ("2026Q4", "2028"), mỗi dòng một chỉ tiêu. Đơn vị: đồng, tỷ lệ để dạng thập phân.

Tên dùng trong mọi hàm:
- `ky`: nhãn kỳ. Bốn ký tự là năm, có "Q" là quý.
- `gia_dinh`: giả định của riêng kỳ này, `{tên: số}`.
- `dau_ky`, `cuoi_ky`: số dư bảng cân đối đầu và cuối kỳ, `{dòng: số}`.
- `chi_tieu`: các chỉ tiêu phát sinh trong kỳ (lãi lỗ, dòng tiền), sau đó gộp với `cuoi_ky`.
- `trang_thai`: số mang từ kỳ trước sang kỳ sau (lợi nhuận giữ lại, doanh thu, dư nợ tự vay...).
- `can_doi`: cấu trúc bảng cân đối trong `cau_hinh/*_bs.json`.
"""

from dataclasses import replace

import pandas as pd
from . import luat_du_phong
from .du_lieu import config, shift_label, matching_prior, period_days, year_quarters, ThieuDuLieu, ThieuSoLieu
from .nguon_tien import DauVao, chon_cach, thieu_von

LIEN_NGAN_HANG = ("interbank_assets", "interbank_liabilities")


def von_chu(gia_dinh, chi_tieu, dau_ky, cuoi_ky, trang_thai):
    """Từ lợi nhuận trước thuế, tính thuế, phần cổ đông thiểu số, cổ tức và vốn chủ cuối kỳ."""
    # Lỗ thì không tính thuế, không có khoản lỗ chuyển sang.
    chi_tieu["income_tax"] = -gia_dinh["effective_tax_rate"] * chi_tieu["pbt"] if chi_tieu["pbt"] > 0 else 0.0
    chi_tieu["npat"] = chi_tieu["pbt"] + chi_tieu["income_tax"]
    chi_tieu["npat_minority"] = gia_dinh["minority_share"] * chi_tieu["npat"]
    lnst_me = chi_tieu["npat_parent"] = chi_tieu["npat"] - chi_tieu["npat_minority"]
    # Có lịch cổ tức tiền mặt thì dùng đúng số đó. Không có thì chia theo tỷ lệ trên lãi, lỗ thì không chia.
    co_dinh = gia_dinh["fixed_cash_dividend"]
    co_tuc = -co_dinh if co_dinh is not None else -gia_dinh["cash_dividend_payout"] * max(0.0, lnst_me)
    phat_hanh = gia_dinh["share_issue_proceeds"]
    chi_tieu["retained_earnings_available"] = trang_thai["retained_earnings"] + lnst_me
    trang_thai["retained_earnings"] = chi_tieu["retained_earnings_available"] + co_tuc
    chi_tieu.update(welfare_appropriation=0.0, dividends_paid=co_tuc, share_issue=phat_hanh)
    cuoi_ky["equity_parent"] = dau_ky["equity_parent"] + lnst_me + phat_hanh + co_tuc
    cuoi_ky["minority_interest"] = dau_ky["minority_interest"] + chi_tieu["npat_minority"]


# ---------- Ngân hàng ----------


def _tang_truong_so_du(ky, dong, ty_le, dau_ky, cung_ky_truoc, tu_cung_ky=False):
    # Kỳ năm tăng từ cùng kỳ năm trước. Kỳ quý tăng từ đầu quý với hệ số năm mũ 1/4 (vá 03b), trừ khi tăng trưởng
    # là số nhập cho cả năm.
    if len(ky) == 4 or tu_cung_ky:
        return cung_ky_truoc[dong] * (1 + ty_le) ** 1.0
    if ty_le < -1:
        raise ThieuDuLieu(dong)
    return dau_ky[dong] * (1 + ty_le) ** 0.25


def _ngan_hang_so_du(ky, gia_dinh, dau_ky, cuoi_ky, cung_ky_truoc, cuoi_nam, so_ngay):
    """Dư nợ, tiền gửi và các khoản theo tỷ lệ của chúng. Trả các chỉ tiêu trung gian."""
    cuoi_ky["gross_loans"] = _tang_truong_so_du(
        ky, "gross_loans", gia_dinh["loan_growth"], dau_ky, cung_ky_truoc, gia_dinh.get("loan_growth_cung_ky", False)
    )
    chi_tieu = {"avg_loans": (dau_ky["gross_loans"] + cuoi_ky["gross_loans"]) / 2}
    tien_gui = _tang_truong_so_du(ky, "customer_deposits", gia_dinh["deposit_growth"], dau_ky, cung_ky_truoc)
    tran_ldr, ty_le_giay_to = gia_dinh["max_ldr"], gia_dinh["valuable_papers_ratio"]
    uy_thac = cuoi_ky.get("entrusted_funds") or 0.0
    # Cuối năm, nếu dư nợ vượt trần LDR thì nâng tiền gửi lên đủ mức cần.
    can = (
        max(0.0, (cuoi_ky["gross_loans"] / tran_ldr - uy_thac) / (1 + ty_le_giay_to))
        if tran_ldr and tran_ldr > 0 and cuoi_nam
        else 0.0
    )
    chi_tieu["deposits_before_cap"] = tien_gui
    chi_tieu["ldr_cap_uplift"] = max(0.0, can - tien_gui)
    cuoi_ky["customer_deposits"] = tien_gui + chi_tieu["ldr_cap_uplift"]
    cuoi_ky["valuable_papers"] = ty_le_giay_to * cuoi_ky["customer_deposits"]
    cuoi_ky["sbv_deposits"] = gia_dinh["sbv_reserve_ratio"] * (cuoi_ky["customer_deposits"] + cuoi_ky["valuable_papers"])
    cuoi_ky["cash"] = gia_dinh["cash_to_deposits"] * cuoi_ky["customer_deposits"]
    cuoi_ky["investment_securities"] = cung_ky_truoc["investment_securities"] * (1 + gia_dinh["inv_securities_growth"])
    chi_tieu["provision_expense"] = -gia_dinh["credit_cost"] * cuoi_ky["gross_loans"] * so_ngay / 365
    # Dự phòng giữ nguyên số dư, phần trích trong kỳ coi như đã xoá nợ.
    cuoi_ky["loan_loss_reserve"] = dau_ky["loan_loss_reserve"]
    chi_tieu["implied_write_off"] = (
        -dau_ky["loan_loss_reserve"] - chi_tieu["provision_expense"] + cuoi_ky["loan_loss_reserve"]
    )
    cuoi_ky["other_assets"] = gia_dinh["other_assets_to_loans"] * cuoi_ky["gross_loans"]
    cuoi_ky["other_liabilities"] = gia_dinh["other_liab_to_deposits"] * cuoi_ky["customer_deposits"]
    return chi_tieu


def _ngan_hang_lai_lo(gia_dinh, dau_ky, cuoi_ky, chi_tieu, so_ngay):
    """Thu nhập lãi tính trên số dư bình quân, rồi tới lợi nhuận trước thuế."""

    def binh_quan(*dong):
        # Liên ngân hàng chỉ biết số đầu kỳ vì số cuối kỳ là phần cân đối, tính sau cùng.
        return sum(dau_ky[k] if k in LIEN_NGAN_HANG else (dau_ky[k] + cuoi_ky[k]) / 2 for k in dong)

    chi_tieu["avg_iea"] = binh_quan(
        "sbv_deposits", "interbank_assets", "trading_securities", "gross_loans", "purchased_debt", "investment_securities"
    )
    chi_tieu["avg_ibl"] = binh_quan(
        "gov_sbv_debt", "interbank_liabilities", "customer_deposits", "entrusted_funds", "valuable_papers"
    )
    chi_tieu["interest_income"] = gia_dinh["yield_iea"] * chi_tieu["avg_iea"] * so_ngay / 365
    chi_tieu["interest_expense"] = -gia_dinh["cost_of_funds"] * chi_tieu["avg_ibl"] * so_ngay / 365
    chi_tieu["nii"] = chi_tieu["interest_income"] + chi_tieu["interest_expense"]
    chi_tieu["net_fee_income"] = gia_dinh["fee_to_loans"] * chi_tieu["avg_loans"] * so_ngay / 365
    chi_tieu["other_non_interest_income"] = gia_dinh["other_income_run_rate"] * so_ngay / 365
    chi_tieu["toi"] = chi_tieu["nii"] + chi_tieu["net_fee_income"] + chi_tieu["other_non_interest_income"]
    chi_tieu["opex"] = -gia_dinh["cir"] * chi_tieu["toi"]
    chi_tieu["ppop"] = chi_tieu["toi"] + chi_tieu["opex"]
    chi_tieu["pbt"] = chi_tieu["ppop"] + chi_tieu["provision_expense"]


def _ngan_hang_lien_ngan_hang(gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, cuoi_nam):
    """Cân đối bảng bằng tiền gửi và tiền vay liên ngân hàng."""
    vay_goc = trang_thai.setdefault("interbank_liab_base", dau_ky["interbank_liabilities"])
    tai_san = sum(cuoi_ky[k] for k, x in can_doi.items() if x["side"] == "asset" and k != "interbank_assets")
    nguon_von = sum(cuoi_ky[k] for k, x in can_doi.items() if x["side"] != "asset" and k != "interbank_liabilities")
    thang_du = nguon_von + vay_goc - tai_san
    # Cuối năm giữ tối thiểu một tỷ lệ tiền gửi liên ngân hàng, vay thêm nếu thiếu nhưng không quá trần.
    san = gia_dinh["min_interbank_assets_ratio"] * cuoi_ky["customer_deposits"] if cuoi_nam else 0.0
    tran = gia_dinh["max_interbank_liab_to_assets"] if cuoi_nam else 1.0
    han_muc = max(0.0, (tran * (tai_san + thang_du) - vay_goc) / (1 - tran)) if tran < 1 else float("inf")
    vay_them = min(max(0.0, san - thang_du), han_muc)
    cuoi_ky["interbank_liabilities"] = vay_goc + vay_them
    cuoi_ky["interbank_assets"] = thang_du + vay_them
    chi_tieu.update(
        liquidity_surplus=thang_du,
        interbank_floor=san,
        interbank_cap=tran * (tai_san + cuoi_ky["interbank_assets"]),
        auto_interbank_borrowing=vay_them,
        funding_gap=max(0.0, san - cuoi_ky["interbank_assets"]),
    )


def ngan_hang(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi):
    so_ngay = period_days(ky)
    cuoi_nam = len(ky) == 4 or ky.endswith("Q4")
    cung_ky_truoc = trang_thai["balances"].get(matching_prior(ky))
    if cung_ky_truoc is None:
        raise ThieuDuLieu(f"Thiếu số dư cùng kỳ {ky}")
    chi_tieu = _ngan_hang_so_du(ky, gia_dinh, dau_ky, cuoi_ky, cung_ky_truoc, cuoi_nam, so_ngay)
    _ngan_hang_lai_lo(gia_dinh, dau_ky, cuoi_ky, chi_tieu, so_ngay)
    von_chu(gia_dinh, chi_tieu, dau_ky, cuoi_ky, trang_thai)
    _ngan_hang_lien_ngan_hang(gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, cuoi_nam)
    return chi_tieu


# ---------- Doanh nghiệp phi tài chính ----------


def _doanh_thu(ky, gia_dinh, trang_thai):
    doanh_thu = trang_thai["revenue"]
    goc = doanh_thu.get(matching_prior(ky))
    if goc is None:
        raise ThieuSoLieu(f"Thiếu doanh thu gốc {ky}")
    if goc <= 0:
        raise ThieuDuLieu(f"Thiếu doanh thu gốc {ky}")
    doanh_thu[ky] = goc * (1 + gia_dinh["revenue_yoy_growth"])
    if ky.endswith("Q4"):
        # Đủ bốn quý thì ghi cả năm để kỳ năm sau tăng trưởng từ đó.
        quy = year_quarters(ky[:4])
        if all(q in doanh_thu for q in quy):
            doanh_thu[ky[:4]] = sum(doanh_thu[q] for q in quy)
    return doanh_thu[ky]


def _chi_so_chi_phi_co_dinh(ky, gia_dinh, trang_thai):
    # Chi phí cố định tăng theo quý với hệ số năm mũ 1/4. Kỳ năm lấy bình quân bốn quý của năm đó.
    he_so = (1 + (gia_dinh["fixed_cost_growth"] or 0.0)) ** 0.25
    truoc = trang_thai.get("fixed_index", 1.0)
    trang_thai["fixed_index"] = truoc * he_so**4 if len(ky) == 4 else truoc * he_so
    return truoc * sum(he_so**i for i in range(1, 5)) / 4 if len(ky) == 4 else truoc * he_so


def _lai_lo(ky, gia_dinh, dau_ky, trang_thai, doanh_thu, so_ngay, lai_mat):
    """Từ doanh thu tới lợi nhuận trước thuế. `lai_mat` (có thể None) trả phần doanh thu tài chính mất đi."""
    chi_tieu = {"net_revenue": doanh_thu, "cogs": -(1 - gia_dinh["gross_margin"]) * doanh_thu}
    chi_tieu["gross_profit"] = doanh_thu + chi_tieu["cogs"]
    chi_so = _chi_so_chi_phi_co_dinh(ky, gia_dinh, trang_thai)
    for k in ("selling", "admin"):
        chi_tieu[k + "_expense"] = -(gia_dinh[k + "_expense_ratio"] * doanh_thu + gia_dinh[k + "_fixed_cost"] * chi_so)
    # Lãi vay tính trên nợ đầu kỳ, nên khoản vay thêm trong kỳ không làm đổi lãi của chính kỳ đó.
    chi_tieu["interest_expense"] = -(
        gia_dinh["interest_rate"] * (dau_ky["st_borrowings"] + dau_ky["lt_borrowings"]) * so_ngay / 365
    )
    chi_tieu["financial_income"] = gia_dinh["financial_income_run_rate"] * so_ngay / 365
    if lai_mat is not None:
        # Đã bán đầu tư ngắn hạn ở các kỳ trước thì mất phần lãi tương ứng.
        mat = lai_mat(trang_thai, gia_dinh["financial_income_run_rate"], so_ngay)
        if mat:
            chi_tieu["financial_income"] -= mat
    chi_tieu["other_financial_expense"] = -gia_dinh["other_financial_expense_ratio"] * doanh_thu
    chi_tieu["jv_associates"] = gia_dinh["jv_associates_run_rate"] * so_ngay / 365
    chi_tieu["other_profit"] = gia_dinh["other_profit"]
    chi_tieu["financial_expense"] = chi_tieu["interest_expense"] + chi_tieu["other_financial_expense"]
    chi_tieu["operating_profit"] = (
        chi_tieu["gross_profit"]
        + chi_tieu["financial_income"]
        + chi_tieu["financial_expense"]
        + chi_tieu["jv_associates"]
        + chi_tieu["selling_expense"]
        + chi_tieu["admin_expense"]
    )
    chi_tieu["pbt"] = chi_tieu["operating_profit"] + chi_tieu["other_profit"]
    return chi_tieu


def _tai_san_co_dinh(gia_dinh, dau_ky, cuoi_ky, chi_tieu, doanh_thu, so_ngay):
    """Chi đầu tư theo tỷ lệ doanh thu, khấu hao theo tỷ lệ trên tài sản cố định và xây dựng dở dang đầu kỳ."""
    tscd, xddd = dau_ky["fixed_assets"], dau_ky["cip"]
    khau_hao = gia_dinh["depreciation_rate"] * max(0.0, tscd + xddd) * so_ngay / 365
    chi_dau_tu = gia_dinh["capex_to_revenue"] * doanh_thu
    # Không khấu hao quá giá trị đang có.
    khau_hao = min(khau_hao, max(0.0, tscd + chi_dau_tu))
    cuoi_ky.update(fixed_assets=tscd + chi_dau_tu - khau_hao, cip=xddd)
    chi_tieu.update(
        cip_transfer=0.0, gross_cost=float("nan"), depreciation=khau_hao, capex=-chi_dau_tu, purchases=float("nan")
    )


def _von_luu_dong(gia_dinh, dau_ky, cuoi_ky, chi_tieu, doanh_thu, so_ngay):
    """Phải thu, tồn kho, phải trả theo số ngày quay vòng. Các khoản còn lại giữ số đầu kỳ."""
    cuoi_ky["trade_receivables"] = doanh_thu * gia_dinh["dso_days"] / so_ngay
    cuoi_ky["inventories"] = -chi_tieu["cogs"] * gia_dinh["dio_days"] / so_ngay
    cuoi_ky["trade_payables"] = -chi_tieu["cogs"] * gia_dinh["dpo_days"] / so_ngay
    for k in ("prepayments_to_suppliers", "advances_from_customers", "bonus_welfare_fund"):
        cuoi_ky[k] = dau_ky[k]


def _dong_tien_kinh_doanh_dau_tu(chi_tieu, dau_ky, cuoi_ky):
    """Dòng tiền kinh doanh theo phương pháp gián tiếp và dòng tiền đầu tư trước khi xét nguồn tiền."""
    chi_tieu["cf_other_operating"] = 0.0
    chi_tieu["cf_pbt"] = chi_tieu["pbt"]
    chi_tieu["cf_depreciation"] = chi_tieu["depreciation"]
    chi_tieu["cf_chg_receivables"] = -(
        (cuoi_ky["trade_receivables"] - dau_ky["trade_receivables"])
        + (cuoi_ky["prepayments_to_suppliers"] - dau_ky["prepayments_to_suppliers"])
    )
    chi_tieu["cf_chg_inventories"] = -(cuoi_ky["inventories"] - dau_ky["inventories"])
    chi_tieu["cf_chg_payables"] = (cuoi_ky["trade_payables"] - dau_ky["trade_payables"]) + (
        cuoi_ky["advances_from_customers"] - dau_ky["advances_from_customers"]
    )
    chi_tieu["cf_tax_paid"] = chi_tieu["income_tax"]
    chi_tieu["cfo"] = (
        chi_tieu["cf_pbt"]
        + chi_tieu["cf_depreciation"]
        + chi_tieu["cf_chg_receivables"]
        + chi_tieu["cf_chg_inventories"]
        + chi_tieu["cf_chg_payables"]
        + chi_tieu["cf_tax_paid"]
        + chi_tieu["cf_other_operating"]
    )
    chi_tieu["cfi"] = chi_tieu["capex"]


def _dau_vao_nguon_tien(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, doanh_thu):
    # Giữa năm chưa biết đủ doanh thu năm thì tạm lấy bốn lần doanh thu quý.
    doanh_thu_nam = doanh_thu if len(ky) == 4 else trang_thai["revenue"].get(ky[:4], doanh_thu * 4)
    return DauVao(
        tien_truoc_tai_tro=dau_ky["cash"] + chi_tieu["cfo"] + chi_tieu["cfi"] + chi_tieu["share_issue"]
        + chi_tieu["dividends_paid"],
        co_tuc_dinh_chi=chi_tieu["dividends_paid"],
        chi_dau_tu_dinh_chi=chi_tieu["capex"],
        tai_san_co_dinh=cuoi_ky["fixed_assets"],
        tai_san_ngoai_tien=sum(cuoi_ky[k] for k, x in can_doi.items() if x["side"] == "asset" and k != "cash"),
        vay_ngan_han_dau_ky=dau_ky["st_borrowings"],
        vay_dai_han_dau_ky=dau_ky["lt_borrowings"],
        tu_vay_ngan_han=trang_thai.get("auto_st", 0.0),
        tu_vay_dai_han=trang_thai.get("auto_lt", 0.0),
        doanh_thu_nam=doanh_thu_nam,
        cuoi_nam=len(ky) == 4 or ky.endswith("Q4"),
        ty_le_tien_toi_thieu=gia_dinh["min_cash_ratio"],
        tran_no_tren_tai_san=gia_dinh["max_debt_to_assets"],
        ty_trong_vay_ngan_han=gia_dinh["auto_st_share"],
        giu_lai_lui_quy=gia_dinh.get("reserve", 0.0),
        dau_tu_ngan_han=cuoi_ky["st_investments"],
        khau_hao=chi_tieu["depreciation"],
        so_ngay=period_days(ky),
        chi_dau_tu_moi_ngay=trang_thai.get("chi_dau_tu_moi_ngay"),
    )


def _tra_no_theo_da(vao, da, doanh_thu):
    """Trả bớt nợ có sẵn theo đà `da` trước khi xét thiếu tiền. Trả (đầu vào mới, số nợ đã trả)."""
    ngan, dai = vao.vay_ngan_han_dau_ky, vao.vay_dai_han_dau_ky
    # Tiền tối thiểu ở đây tính trên doanh thu của kỳ quy ra năm, và áp cho cả quý giữa năm.
    giu = max(0.0, vao.ty_le_tien_toi_thieu * doanh_thu * 365 / vao.so_ngay)
    tra = luat_du_phong.tra_no(da, ngan + dai, vao.tien_truoc_tai_tro, giu, vao.so_ngay)
    if not tra:
        return vao, 0.0
    return replace(
        vao,
        tien_truoc_tai_tro=vao.tien_truoc_tai_tro - tra,
        vay_ngan_han_dau_ky=ngan - tra * ngan / (ngan + dai),
        vay_dai_han_dau_ky=dai - tra * dai / (ngan + dai),
    ), tra


def _nguon_tien(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, doanh_thu, cach):
    """Gọi cách nguồn tiền đã chọn rồi ghi kết quả vào cổ tức, chi đầu tư, nợ vay và vốn chủ. Trả cờ cuối năm."""
    vao = _dau_vao_nguon_tien(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, doanh_thu)
    vao, tra_theo_da = _tra_no_theo_da(vao, trang_thai.get("da_tra_no"), doanh_thu)
    kq = cach(vao)
    # Cộng có điều kiện để giữ đúng dấu của số 0 như bản gốc. Bán đầu tư ngắn hạn cộng vào dòng tiền đầu tư
    # trước phần giãn chi, đúng thứ tự cộng của L1.
    if kq.ban_dau_tu_ngan_han:
        cuoi_ky["st_investments"] -= kq.ban_dau_tu_ngan_han
        chi_tieu["cfi"] += kq.ban_dau_tu_ngan_han
        trang_thai["da_ban_dtnh"] = trang_thai.get("da_ban_dtnh", 0.0) + kq.ban_dau_tu_ngan_han
    if kq.giam_co_tuc:
        chi_tieu["dividends_paid"] += kq.giam_co_tuc
        cuoi_ky["equity_parent"] += kq.giam_co_tuc
        trang_thai["retained_earnings"] += kq.giam_co_tuc
    if kq.gian_chi_dau_tu:
        chi_tieu["capex"] += kq.gian_chi_dau_tu
        chi_tieu["cfi"] += kq.gian_chi_dau_tu
        cuoi_ky["fixed_assets"] -= kq.gian_chi_dau_tu
    chi_tieu.update(dividend_cut=kq.giam_co_tuc, capex_deferred=kq.gian_chi_dau_tu)
    cuoi_ky["st_borrowings"] = vao.vay_ngan_han_dau_ky + kq.vay_ngan_han - kq.tra_ngan_han
    cuoi_ky["lt_borrowings"] = vao.vay_dai_han_dau_ky + kq.vay_dai_han - kq.tra_dai_han
    trang_thai["auto_st"] = vao.tu_vay_ngan_han + kq.vay_ngan_han - kq.tra_ngan_han
    trang_thai["auto_lt"] = vao.tu_vay_dai_han + kq.vay_dai_han - kq.tra_dai_han
    chi_tieu["borrowings_drawn"] = kq.vay_them
    chi_tieu["borrowings_repaid"] = -(kq.tra_ngan_han + kq.tra_dai_han)
    if tra_theo_da:
        chi_tieu["borrowings_repaid"] -= tra_theo_da
    chi_tieu["lt_borrowing_draw"] = kq.vay_dai_han
    chi_tieu.update(
        min_cash_level=kq.tien_toi_thieu,
        auto_draw=kq.vay_them,
        auto_repay=kq.tra_ngan_han + kq.tra_dai_han,
        auto_outstanding=trang_thai["auto_st"] + trang_thai["auto_lt"],
        debt_cap=kq.tran_no,
    )
    if kq.no_vuot_tran is not None:
        chi_tieu.update(st_investments_sold=kq.ban_dau_tu_ngan_han, over_cap_debt=kq.no_vuot_tran)
    return vao.cuoi_nam


def _dong_tien_cuoi_ky(chi_tieu, dau_ky, cuoi_ky, cuoi_nam):
    """Dòng tiền tài chính, tiền cuối kỳ và phần còn thiếu so với mức tiền tối thiểu."""
    chi_tieu["cff"] = (
        chi_tieu["share_issue"] + chi_tieu["borrowings_drawn"] + chi_tieu["borrowings_repaid"] + chi_tieu["dividends_paid"]
    )
    chi_tieu["net_cash_flow"] = chi_tieu["cfo"] + chi_tieu["cfi"] + chi_tieu["cff"]
    chi_tieu["cash_open"] = dau_ky["cash"]
    chi_tieu["fx_effect"] = 0.0
    chi_tieu["cash_close"] = chi_tieu["cash_open"] + chi_tieu["net_cash_flow"] + chi_tieu["fx_effect"]
    chi_tieu["pre_financing_cash"] = chi_tieu["cash_open"] + chi_tieu["cfo"] + chi_tieu["cfi"]
    cuoi_ky["cash"] = chi_tieu["cash_close"]
    chi_tieu["funding_gap"] = max(0.0, (chi_tieu["min_cash_level"] if cuoi_nam else 0.0) - chi_tieu["cash_close"])
    if "over_cap_debt" in chi_tieu:
        chi_tieu["funding_gap"] = thieu_von(chi_tieu["funding_gap"], chi_tieu["over_cap_debt"])
    chi_tieu["total_debt"] = cuoi_ky["st_borrowings"] + cuoi_ky["lt_borrowings"]
    chi_tieu["ppe_and_cip"] = cuoi_ky["fixed_assets"] + cuoi_ky["cip"]


def doanh_nghiep(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, cach):
    """`cach` là `nguon_tien.Cach` đã chọn theo `funding.method`."""
    so_ngay = period_days(ky)
    doanh_thu = _doanh_thu(ky, gia_dinh, trang_thai)
    chi_tieu = _lai_lo(ky, gia_dinh, dau_ky, trang_thai, doanh_thu, so_ngay, cach.lai_mat)
    von_chu(gia_dinh, chi_tieu, dau_ky, cuoi_ky, trang_thai)
    _tai_san_co_dinh(gia_dinh, dau_ky, cuoi_ky, chi_tieu, doanh_thu, so_ngay)
    _von_luu_dong(gia_dinh, dau_ky, cuoi_ky, chi_tieu, doanh_thu, so_ngay)
    _dong_tien_kinh_doanh_dau_tu(chi_tieu, dau_ky, cuoi_ky)
    cuoi_nam = _nguon_tien(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, can_doi, chi_tieu, doanh_thu, cach.mot_ky)
    _dong_tien_cuoi_ky(chi_tieu, dau_ky, cuoi_ky, cuoi_nam)
    return chi_tieu


# ---------- Chạy cả lịch kỳ ----------


def _trang_thai_dau(h, plan, dau_ky, la_ngan_hang, cach=None):
    goc = plan.q_origin or plan.origin
    tan_suat = "Q" if plan.quarters else "Y"
    loi_nhuan_giu_lai = h.flows("BS", tan_suat).loc[goc].get("BSA90")
    trang_thai = {"retained_earnings": float("nan") if pd.isna(loi_nhuan_giu_lai) else float(loi_nhuan_giu_lai)}
    if la_ngan_hang:
        # Ngân hàng tăng trưởng theo cùng kỳ năm trước nên cần số dư ba quý trước kỳ gốc.
        trang_thai["balances"] = {goc: dau_ky}
        if plan.quarters:
            for i in range(1, 4):
                q = shift_label(goc, -i)
                if q in h.flows("BS").index:
                    trang_thai["balances"][q] = h.opening(q, strict=False)
    else:
        trang_thai["revenue"] = h.flows("IS", tan_suat)["ISA3"].loc[:goc].dropna().to_dict()
        trang_thai["da_tra_no"] = luat_du_phong.da_tra_no(h, goc)
        if cach.lich_su is not None:
            trang_thai.update(cach.lich_su(h, goc))
    return trang_thai


def tinh_cac_ky(h, plan, a, is_bank):
    """Chạy lần lượt các kỳ của `plan` với giả định `a`. Doanh nghiệp có thể tính lại một lần theo cách nguồn tiền."""
    # Ngân hàng không có bước nguồn tiền nên không đọc khoá `funding`.
    if not is_bank:
        cai_dat = config("nonfinancial")["funding"]
        cach = chon_cach(cai_dat["method"])
    dau_ky = h.opening(plan.q_origin or plan.origin)
    trang_thai = _trang_thai_dau(h, plan, dau_ky, is_bank, None if is_bank else cach)
    cot = {}
    for t, ky in enumerate(plan.periods):
        # Dòng có "carry" mặc định giữ số đầu kỳ, hàm tính kỳ ghi đè những dòng có công thức.
        cuoi_ky = {k: dau_ky[k] for k, x in h.bs.items() if x.get("carry")}
        gia_dinh = {k: x[t] for k, x in a.items()}
        if is_bank:
            chi_tieu = ngan_hang(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, h.bs)
        else:
            chi_tieu = doanh_nghiep(ky, gia_dinh, dau_ky, cuoi_ky, trang_thai, h.bs, cach)
        chi_tieu.update(cuoi_ky)
        chi_tieu["total_assets"], chi_tieu["total_resources"] = h.totals(cuoi_ky)
        chi_tieu["balance_residual"] = chi_tieu["total_assets"] - chi_tieu["total_resources"]
        cot[ky] = chi_tieu
        dau_ky = cuoi_ky
        if is_bank:
            trang_thai["balances"][ky] = cuoi_ky
            if ky.endswith("Q4"):
                trang_thai["balances"][ky[:4]] = cuoi_ky
    if not is_bank and "reserve" not in a:
        reserve = cach.tinh_lai(plan.periods, cot, cai_dat["rerun_if_q4_cash_below"])
        if reserve is not None:
            return tinh_cac_ky(h, plan, {**a, "reserve": reserve}, is_bank)
    return pd.DataFrame(cot)
