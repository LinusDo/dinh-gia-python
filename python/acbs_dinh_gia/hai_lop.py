"""Giải thích giá trị cơ bản sau khi đã chốt giá."""

from math import isclose, isfinite

PE = ("tang_truong_eps_toi", "tang_truong_da_qua", "pe_muc_tieu", "eps_4_quy", "pe_du_phong")
SO = ("boi_so_trung_vi_5n", *PE, "pb_hop_ly", "gia_tri_lop1", "he_so_thuong_phat")
LY_DO = "ly_do_thuong_phat"
COT = (*SO, LY_DO)
CO = "KHONG_TACH_DUOC_FA"


def tach(pp, p50, multiple, base, fa, growth, forward=None, fallback=False, bank=False):
    from .luong import dg

    thieu = dict.fromkeys(COT) | {"co_hai_lop": CO}
    if pp not in ("pe", "pb", "pb_cong_bo_p50") or any(
        not x or not isfinite(x) for x in (p50, multiple, base, fa)
    ):
        return thieu
    if fallback:
        forward = growth
    if pp == "pe" and any(g is None or not isfinite(g) or g <= -1 for g in (growth, forward)):
        return thieu
    parts = dg.tach_dinh_gia(pp, multiple, base, p50, growth, forward)
    first = parts["gia_tri_lop1"]
    rate = parts["he_so_thuong_phat"]
    if not first or not abs(first * (1 + rate) - fa) <= .01:
        return thieu
    if parts[LY_DO] == "thuong_tang_truong":
        parts[LY_DO] = "tang_truong_cao"
    if pp == "pe":
        # Dùng bội số đã chốt ở bốn chữ số theo chuẩn dashboard.
        parts["pe_muc_tieu"] = first / parts["eps_4_quy"]
    else:
        parts["gia_tri_lop1"] = fa
    return dict(boi_so_trung_vi_5n=p50, **parts,
                pe_du_phong=p50 / (1 + growth) if pp == "pe" else None,
                pb_hop_ly=round(4 * multiple - 3 * p50, 4) if bank and pp == "pb" else None,
                co_hai_lop=None)


def kiem(row):
    """Kiểm công thức từng cột và sai số tuyệt đối của hai phép nhân."""
    try:
        if row.get("co_hai_lop"):
            return row["co_hai_lop"] == CO and all(row[k] in ("", None) for k in COT)
        v = {k: None if row[k] in ("", None) else float(row[k]) for k in SO}
        fa = float(row.get("gia_tri_co_ban", row.get("fa"))) / float(row.get("ty_le_noi_muot") or 1)
        pp = row["phuong_phap"]
        multiple = float(row["boi_so"])
        p50 = v["boi_so_trung_vi_5n"]
        expected = tach(pp, p50, multiple, float(row["co_so"]), fa,
                        v["tang_truong_da_qua"], v["tang_truong_eps_toi"],
                        row.get("fa_du_phong") in (True, "True", "1"),
                        pp == "pb" and (multiple != p50 or v["pb_hop_ly"] is not None))
        if expected["co_hai_lop"] or (row[LY_DO] or None) != expected[LY_DO] or any(
            v[k] is not expected[k] if expected[k] is None else
            not isclose(v[k], expected[k], rel_tol=1e-12) for k in SO
        ):
            return False
        first = v["gia_tri_lop1"]
        return ((pp != "pe" or abs(v["pe_muc_tieu"] * v["eps_4_quy"] - first) <= .01)
                and abs(first * (1 + v["he_so_thuong_phat"]) - fa) <= .01)
    except (KeyError, ValueError, TypeError):
        return False
