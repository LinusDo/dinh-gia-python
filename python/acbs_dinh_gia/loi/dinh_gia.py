"""Chọn P/E hoặc P/B, tính bội số mục tiêu và FA (đồng/cổ phiếu) từ dự phóng L1 và lịch sử bội số.

Tình huống: T1 không có bội số lịch sử, T2 ngân hàng, T3 lợi nhuận biến động, T4 lợi nhuận ổn định.
`phan_vi` là các phân vị P10–P90 và giá trị hôm nay của bội số đang dùng (xem `co_phieu.anchors`).
Không định giá được hoặc FA lệch quá xa thị giá thì chuyển sang `fa_thay_the`.
"""

import logging
from datetime import date, timedelta

from ..cau_hinh import CFG, P, KHOANG
from . import co_phieu, fa_thay_the, luat_chon_pp as luat, on_dinh, so_lieu as dg

NGANH_KHONG_DUNG_PE_KHI_BIEN_DONG = ("realestate", "securities", "insurance")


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


def tinh_huong(fc, co_so, negative, family, year):
    """Trả (mã tình huống T1–T4, có lỗ)."""
    profit = fc.get("npat_parent") or {}
    cur, prev = dg.num(profit.get(f"{year}F")), dg.num(profit.get(f"{year - 1}A", profit.get(f"{year - 1}F")))
    yoy = dg.num((fc.get("npat_yoy") or {}).get(f"{year}F"))
    g = dg.num(fc.get("eps_forward_growth"))
    loss = (dg.num(fc.get("eps_forward")) or 0) <= 0 or negative
    if not co_so:
        return "T1", loss
    if family == "bank":
        return "T2", loss
    # Biến động: lỗ, tăng trưởng EPS ngoài [-30%, 50%], lợi nhuận đổi hơn gấp đôi, đổi dấu, hoặc lịch sử dao động mạnh.
    volatile = (
        loss
        or not P["eps_tang_min"] <= (g or 0) <= P["eps_tang_max"]
        or abs(yoy or 0) > P["lnst_doi_max"]
        or (cur is not None and prev is not None and (prev <= 0 < cur or cur <= 0 < prev))
        or (dg.num(fc.get("past_npat_yoy_std")) or 0) > P["nguong_std"]
    )
    return ("T3" if volatile else "T4"), loss


def dung_tran_pb_roe(ma):
    # Cấu hình ổn định phương pháp trên snap chỉ dành cho doanh nghiệp phi tài chính.
    cfg = CFG.get("update_thuat_toan")
    return luat.bat(cfg, "ngan_hang_tran_roe") and ma in cfg["ngan_hang_tran_roe"].get("ma", ())


def chi_phi_tran_pb(snap):
    """Chỉ dùng cho trần P/B. Ghi cờ trong nhật ký để giữ nguyên 7 cột kết quả."""
    from .fiin import beta_5p

    market, ma, day = snap["market"], snap["ticker"], snap["data_as_of"]
    beta, n = dg.num(market.get("beta_2y_5p")), market.get("beta_2y_5p_n")
    if beta is None:
        data = beta_5p(dg.rows(snap["bundle_dir"] / "valuation_daily.csv"), ma, day)
        beta, n = data["beta_2y_5p"], data["beta_2y_5p_n"]
    if beta is None:
        beta = dg.num(market.get("beta_2y"))
        n = 1 if beta is not None else 0
    log = logging.getLogger("acbs_dinh_gia")
    if n == 1:
        log.warning("BETA_TRAN_PB_1P %s %s thiếu chuỗi beta, trần P/B dùng beta một phiên.", ma, day)
    if beta is None:
        log.warning("THIEU_BETA_TRAN_PB %s %s thiếu beta để tính trần P/B.", ma, day)
        return None
    return round(P["rf"] + beta * P["erp"], 4)


def ngan_hang(phuong_phap, phan_vi, muc_tieu, duoi_chi_phi_von, ramp, chi_phi_von, volatile, ma=None, snap=None):
    """Pha bội số với mức nội tại trong P10–P90, sau đó xét trần P/B theo ROE chưa giới hạn."""
    w = 0 if duoi_chi_phi_von else float(ramp.get("he_so_nang") or 0)
    if muc_tieu < phan_vi["p10"]:
        x = phan_vi["p10"]
    elif muc_tieu > phan_vi["p50"]:
        thap = round(phan_vi["p50"] + P["he_so_nang"] * (muc_tieu - phan_vi["p50"]), 4)
        x = thap + w * (min(muc_tieu, phan_vi["p75"]) - thap)
    else:
        x = muc_tieu + w * max(0.0, phan_vi["p25" if volatile else "p50"] - muc_tieu)
    if duoi_chi_phi_von:
        x = min(x, muc_tieu)
    roe = dg.num(ramp.get("roe_12t_toi"))
    trong_so = float(ramp.get("trong_so_noi_tai") or 0)
    if trong_so and chi_phi_von > 0 and (phuong_phap == "pe" or roe is not None):
        # Bội số nội tại: P/E = 1 / ke, P/B = ROE / ke.
        noi_tai = (1 if phuong_phap == "pe" else roe) / chi_phi_von
        x = (1 - trong_so) * x + trong_so * min(max(noi_tai, phan_vi["p10"]), phan_vi["p90"])
        if phuong_phap == "pb" and dung_tran_pb_roe(ma):
            ke_tran = chi_phi_tran_pb(snap) if snap is not None else chi_phi_von
            if ke_tran and ke_tran > 0:
                x = min(x, roe / ke_tran)
    return min(x, muc_tieu) if duoi_chi_phi_von else x


def boi_so(phuong_phap, phan_vi, muc_tieu, fc, rules, chi_phi_von, year, cfg=None, ma=None, snap=None):
    """Bội số cuối cùng từ mốc `muc_tieu`, theo ROE so với chi phí vốn và tăng trưởng EPS."""
    roe = dg.num((fc.get("roe") or {}).get(year + "F"))
    ramp = rules.get("roe_ramp")
    if phuong_phap == "pe" and "roe_pe" in rules:
        roe = dg.num(rules["roe_pe"].get(year))
        ramp = rules.get("roe_ramp_pe", ramp)
    duoi_chi_phi_von = roe is not None and roe < chi_phi_von
    volatile = (dg.num(fc.get("past_npat_yoy_std")) or 0) > P["nguong_std"]
    if ramp:
        return ngan_hang(phuong_phap, phan_vi, muc_tieu, duoi_chi_phi_von, ramp, chi_phi_von, volatile, ma, snap)
    growth = dg.num(fc.get("eps_forward_growth"))
    tang_cao = growth is not None and growth >= float(rules.get("eps_growth_min", 0.20))
    trung_vi = phan_vi["p50"]
    hom_nay = phan_vi.get("today") or 0
    # Thị trường đang trả cao hơn trung vị thì nâng mốc lên một phần chênh lệch.
    nang = round(trung_vi + P["he_so_nang"] * (hom_nay - trung_vi), 4) if hom_nay > trung_vi else trung_vi
    if duoi_chi_phi_von:
        return min(nang, muc_tieu) if muc_tieu > trung_vi else muc_tieu
    if muc_tieu < phan_vi["p10"]:
        return phan_vi["p10"]
    if muc_tieu > trung_vi:
        thap, cao = nang, min(muc_tieu, phan_vi["p75"])
    else:
        thap, cao = muc_tieu, max(muc_tieu, phan_vi["p25" if volatile else "p50"])
    if phuong_phap == "pe" and luat.bat(cfg, "thuong_pe"):
        return luat.boi_so_pe(thap, cao, growth, cfg)
    return cao if tang_cao else thap


def _chon_phuong_phap(snap, tinh_huong_, loss, co_so):
    """Trả "pe", "pb", hoặc None khi phải chuyển sang FA thay thế."""
    if tinh_huong_ == "T4" and "pe" in co_so:
        return "pe"
    if "pb" in co_so:
        return "pb"
    if tinh_huong_ == "T3" and (loss or snap.get("sector_key") in NGANH_KHONG_DUNG_PE_KHI_BIEN_DONG):
        return None
    return "pe"


def dinh_gia(snap, books, model):
    if books is None:
        return fa_thay_the.thay_the(snap, 3)
    # phan_vi_boi_so: {"pe"/"pb": phân vị lịch sử}. co_so: {"pe": EPS, "pb": BVPS} dự phóng 12 tháng tới.
    fc, phan_vi_boi_so, co_so, rules = co_phieu.inputs(snap, model, books)
    year = snap["data_as_of"][:4]
    tinh_huong_, loss = tinh_huong(fc, co_so, model["loss"], model["family"], int(year))
    if tinh_huong_ == "T1":
        return fa_thay_the.thay_the(snap, 2)
    goc = _chon_phuong_phap(snap, tinh_huong_, loss, co_so)
    if goc is None:
        return fa_thay_the.thay_the(snap)
    pp = on_dinh.chon(snap, model, goc, "pb" in co_so)
    # Chi phí vốn chủ theo CAPM. Beta ngoài khoảng tin cậy coi là nhiễu, dùng 1.
    beta = dg.num(snap["market"].get("beta_2y"))
    beta = beta if beta and P["beta_min"] <= beta <= P["beta_max"] else 1.0
    chi_phi_von = round(P["rf"] + beta * P["erp"], 4)

    def tinh(k, cfg):
        pv = phan_vi_boi_so[k]
        # P/E mốc chia (1 + tăng trưởng) vì nhân với EPS năm tới.
        moc = round(pv["p50"] / (1 + tang_truong(snap, fc)), 4) if k == "pe" else pv["p50"]
        mult = round(float(boi_so(k, pv, moc, fc, rules, chi_phi_von, year, cfg, snap["ticker"], snap)), 4)
        return mult * float(co_so[k])

    cfg = snap.get("luat")
    fa = tinh(pp, cfg)
    co_doi = pp != goc or (pp == "pe" and luat.bat(cfg, "thuong_pe"))
    if co_doi and not KHOANG[0] <= fa / snap["price"] <= KHOANG[1]:
        # Như mot_moc của G356: nếu thay đổi bị chặn thì thử lại đúng kết quả gốc.
        pp, fa = goc, tinh(goc, None)
    if KHOANG[0] <= fa / snap["price"] <= KHOANG[1]:
        on_dinh.ghi_nhan(snap, pp, fa)
        return fa
    return fa_thay_the.thay_the(snap)
