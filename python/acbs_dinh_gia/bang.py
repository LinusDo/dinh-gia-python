"""Ánh xạ số cùng đơn vị từ mô hình và kết quả xét công bố sang hợp đồng bảng."""

from .nguon import MUC
from . import hai_lop
from .luong import dg, qm, fa_du_phong

num = dg.num


def chi_tieu(key, doc):
    for table, kind in [("annual", "nam"), ("quarterly", "quy")]:
        block = doc.get(table)
        if not block or not isinstance(block, dict):
            continue
        for row in block.get("rows", []):
            for ky, v in zip(block["columns"], row["values"], strict=True):
                if "T" in ky.split()[0]:
                    continue
                if v is None:
                    continue
                yield dict(
                    **key,
                    ky=ky.replace(" ", ""),
                    loai_ky=kind,
                    chi_tieu=(row.get("statement") or table) + "." + row["line_id"],
                    gia_tri=num(v),
                    la_du_phong=ky.endswith("F"),
                )

    for table, block in (doc.get("ratios") or {}).items():
        for row in block.get("rows", []):
            for ky, v in zip(block["columns"], row["values"], strict=True):
                if "T" in ky.split()[0]:
                    continue
                if v is not None:
                    yield dict(
                        **key,
                        ky=ky.replace(" ", ""),
                        loai_ky="quy" if table == "quarterly" else "nam",
                        chi_tieu="ty_so." + row["ratio"],
                        gia_tri=num(v),
                        la_du_phong=ky.endswith("F"),
                    )


def bang(snap, manual, p, state, start):
    ma, day = snap["ticker"], snap["data_as_of"]
    key = dict(ma=ma, ngay_du_lieu=day)
    z = state["z2"]
    value = z.get("value") or {}
    history = z.get("boi_so_5_nam") or value.get("boi_so_5_nam") or {}
    history = value.get("can_cu_fa") or history
    ref = p.get("ta_reference") or {}
    f, v = p["forecast"], p["valuation"]
    price, fa, ta, tp = (
        p["price"],
        v["fundamental_value"],
        p["technical"]["target"],
        p["tp"],
    )
    reasons = list(p["kdg_reasons"])
    refusal = start.get("tu_choi") or {}
    if refusal:
        reasons.append(refusal["message"])
    if z.get("refusal"):
        reasons.append(z["refusal"])
    flags = [
        r["code"]
        for r in value.get("flags", [])
        if isinstance(r, dict) and r.get("code")
    ]
    flags.extend(p.get("warning_codes", []))
    if p["kdg_reasons"]:
        flags += ["KHONG_DANH_GIA", *p["kdg_reasons"]]
    if refusal:
        flags.append(refusal["code"])
    if not ta:
        flags.append("THIEU_KY_THUAT")
    if not fa:
        flags.append("THIEU_CO_BAN")
    if manual.get("one_offs"):
        flags.append("DIEU_CHINH_MOT_LAN")
    if p["scope_change"]["flag"]:
        flags.append("DOI_PHAM_VI")
    if p["requires_sotp"]:
        flags.append("YEU_CAU_SOTP")
    pending = []
    for k in MUC - {"sotp", "stakes", "cash_dividend_per_share", "shares_outstanding"}:
        if k == "dividend_policy" and (
            "cash_dividend_per_share" in manual or "shares_outstanding" in manual
        ):
            continue
        if k not in manual:
            pending.append("CHUA_XAC_NHAN_" + k.upper())
    if p["requires_sotp"]:
        for k in ("sotp", "stakes"):
            if k not in manual:
                pending.append("CHUA_XAC_NHAN_" + k.upper())
    if p.get("ly_do_chan_bao_cao"):
        flags.append("KHONG_DANH_GIA_TRONG_BAO_CAO")
        reasons.append(p["ly_do_chan_bao_cao"])
    pub = fa_du_phong.co_so(snap["bundle_dir"], ma, day)
    doc = (
        qm.model_doc(snap, z["run_id"])
        if (z.get("run_id") or "").startswith("qmt:")
        else {}
    )
    info = doc.get("meta", {})
    flags.extend(r["code"] for r in doc.get("flags", []) if r.get("code"))
    profile = (start.get("menu") or {}).get("forecast") or {}
    eps = p["earnings"]["eps_core_fwd12m"]
    if eps is None:
        eps = dg.forward(f["eps"], f["weights"])
        if eps is not None:
            flags.append("EPS_BAO_CAO")
    basis, _ = qm.share_basis(state, day)
    if basis:
        flags.extend(i["code"] for i in basis.get("flags", []))
    l1 = dict(
        **key,
        ho_nganh=info.get("family") or snap["company_type"],
        ky_bctc=info.get("last_reported_quarter") or pub.get("period"),
        nam_goc=int(info["origin_year"]) if info.get("origin_year") else None,
        eps_12t=eps,
        bvps_12t=dg.forward(f["bvps"], f["weights"]),
        eps_4q=(
            num(profile.get("eps_ttm"))
            if profile.get("eps_ttm") is not None
            else pub.get("pe")
        ),
        bvps_cong_bo=pub.get("pb"),
        tang_eps_12t=num(profile.get("eps_forward_growth")),
        do_lech_chuan_ln=num(profile.get("past_npat_yoy_std")),
        roe_12t=dg.forward(profile.get("roe", {}), f["weights"]),
        tang_ln_nam=num((profile.get("npat_yoy") or {}).get(day[:4] + "F")),
        so_cp=round(basis["million"] * 1e6) if basis else None,
        trang_thai=(z.get("du_phong") or {}).get("status") or z["status"],
        co=sorted(set(flags) - {"BVPS_12_THANG"}),
        viec_chua_xac_nhan=sorted(set(pending)),
        phien_ban_mo_hinh=info.get("model_version"),
    )
    support = ref.get("support") or [None, None]
    resistance = ref.get("resistance") or [None, None]
    kt = dict(
        **key,
        gia=price,
        ma50=ref.get("ma50"),
        ma50_5p_truoc=ref.get("prev50"),
        chieu=ref.get("direction"),
        ho_tro_duoi=support[0],
        ho_tro_tren=support[1],
        khang_cu_duoi=resistance[0],
        khang_cu_tren=resistance[1],
        muc_tieu_kt=ta,
        can_cu=ref.get("basis"),
        cat_lo=ref.get("stop"),
        la_du_phong=ref.get("ta_du_phong"),
    )
    pp = (v.get("method") or "").lower() or None
    if p.get("ly_do_fa"):
        reasons.append(p["ly_do_fa"])
    for r in (z.get("thuc_don") or {}).get("da_loai") or []:
        reasons.append(f"Loại {r['phuong_phap']} ở mức {r['ty_le_gia']} lần thị giá")
    dg_row = dict(
        **key,
        tinh_huong=(start.get("tinh_huong") or {}).get("ma"),
        phuong_phap=pp,
        boi_so_trung_vi=num(history.get(pp, history).get("p50")),
        boi_so_ap_dung=num(v.get("target_multiple")),
        co_so=num(v.get("base_value")),
        gia_tri_co_ban=fa,
        fa_du_phong=bool(p["fa_du_phong"]),
        ly_do=" | ".join(reasons) or None,
    )
    growth = (history.get("growth") if value.get("can_cu_fa")
              else ((z.get("ma_tran") or {}).get("c1f2") or {}).get("g"))
    dg_row.update(hai_lop.tach(
        pp, dg_row["boi_so_trung_vi"], dg_row["boi_so_ap_dung"],
        dg_row["co_so"], fa, growth, l1["tang_eps_12t"], dg_row["fa_du_phong"],
        bank=l1["ho_nganh"] == "bank",
    ))
    if dg_row["co_hai_lop"]:
        flags.append(hai_lop.CO)
    gmt = dict(
        **key,
        gia=price,
        gia_tri_co_ban=fa,
        muc_tieu_kt=ta,
        trong_so_ta=(
            (p["rules"]["trong_so_ta"] if ta else 0) if tp is not None else None
        ),
        gia_muc_tieu=tp,
        gia_muc_tieu_chinh_xac=p.get("tp_chinh_xac"),
        upside=p["upside_pct"] / 100 if p["upside_pct"] is not None else None,
        co=sorted(set(flags) - {"BVPS_12_THANG"}),
        viec_chua_xac_nhan=sorted(set(pending)),
    )
    return dict(
        du_phong_l1=[l1],
        du_phong_l1_chi_tieu=list(chi_tieu(key, doc)),
        ky_thuat=[kt],
        dinh_gia=[dg_row],
        gia_muc_tieu=[gmt],
    )
