"""Sửa BVPS FIIN theo ngày quanh đợt phát hành cổ phiếu, khi FIIN cộng hoặc quên cộng tiền phát hành.

Nhận chuỗi tỷ số ngày `{ngày: [số cp, eps, pe, pb, bvps, ...]}` và báo cáo vốn chủ (đồng).
Trả `{ngày: (bvps dùng, bvps FIIN, lỗi)}`, lỗi là "" (giữ số FIIN), "bo_quen", "cong_thua" hoặc "mau_so_cu". BVPS tính bằng đồng.
"""
from datetime import date

from ..cau_hinh import CFG

R = CFG["bv_fiin"]


def biet(r):
    """Báo cáo quý tính từ ngày tạo, báo cáo năm chờ cả ngày công bố."""
    return max(r["cre"], r["pub"] or r["cre"]) if r["q"] == 5 else r["cre"]


def cac_ky(bs):
    # Báo cáo năm đứng sau quý 4 cùng năm. Không dùng ngày cập nhật hàng loạt.
    return sorted(((biet(r), (r["y"], min(r["q"], 4), r["q"] == 5), r) for r in bs if r["eq"]),
                  key=lambda k: k[:2])


def quy_vua_xong(d):
    """Quý vừa kết thúc trước ngày `d` và ngày bắt đầu cửa sổ chờ báo cáo của quý đó."""
    q = (d.month - 1) // 3
    return ((d.year, q) if q else (d.year - 1, 4)), date(d.year, 3 * q + 1, R["ngay_mo_cua_so"])


def _bv_khi_bo_quen(lan_truoc, von_me, so_cp, cp_dieu_le, cp_chenh, von_chenh):
    """FIIN bỏ mất phần vốn đã cộng ở phiên trước khi chờ báo cáo mới: cộng lại phần còn thiếu. None nếu không phải."""
    if not (lan_truoc and lan_truoc[0] > R["dang_ke"] * von_me and lan_truoc[1] > lan_truoc[2]
            and cp_chenh > R["le_cp"] * so_cp and so_cp >= lan_truoc[1] * R["giu_so_cp"]):
        return None
    # Phần cổ phiếu mới chưa vào báo cáo còn lại so với lần trước.
    con = max(0.0, min(1.0, (lan_truoc[1] - cp_dieu_le) / (lan_truoc[1] - lan_truoc[2])))
    if con > 0 and von_chenh < R["tut"] * lan_truoc[0] * con:
        return (von_me + lan_truoc[0] * con) / so_cp
    return None


LECH_CO_PHIEU = .05  # số cổ phiếu đang lưu hành phải hơn số cuối quý trên 5% mới xét lỗi chia số cũ


def sua(ts, bs):
    """Phiên đã sửa giữ nguyên khoản cộng trước đó."""
    kys = cac_ky(bs)
    # lan_truoc: (vốn chênh, số cp, số cp theo vốn điều lệ) của phiên gần nhất có cổ phiếu mới chưa vào báo cáo.
    out, i, cur, lan_truoc, dung_truoc = {}, 0, None, None, None  # dung_truoc: (số cp, bvps, báo cáo) của phiên đúng gần nhất
    for d in sorted(ts):
        so_cp, _, _, pb, bv = ts[d][:5]
        if not so_cp or so_cp <= 0 or not bv or bv <= 0:
            continue
        while i < len(kys) and kys[i][0] < d:
            if cur is None or kys[i][1] >= cur[1]:
                cur = kys[i]
            i += 1
        out[d] = (bv, bv, "")
        if cur is None:
            continue
        r = cur[2]
        von_me = r["eq"] - r["mi"]
        cp_dieu_le = r["von"] / R["menh_gia"]
        cp_chenh, von_chenh = so_cp - cp_dieu_le, bv * so_cp - von_me
        dd = date.fromisoformat(d)
        quy_xong, mo = quy_vua_xong(dd)
        trong_cua_so = dd >= mo and cur[1][:2] < quy_xong
        gia = pb * bv if pb else None
        # FIIN có thể đã chuyển sang báo cáo mới ngay trong phiên.
        cung_ngay = (k["eq"] - k["mi"] for ngay, _, k in kys[i:] if ngay == d)
        khop_moi = any(abs(bv * so_cp - von) <= R["thua"] * von for von in cung_ngay)
        # Từ 25/12/2026 FIIN chia vốn chủ của BID, VPB, HDB, TPB, VIB cho số cổ phiếu cuối quý thay vì số đang lưu hành.
        if (not khop_moi and dung_truoc and dung_truoc[0] == so_cp and dung_truoc[2] is cur[2] and cp_chenh > LECH_CO_PHIEU * cp_dieu_le
                and abs(bv * cp_dieu_le / (dung_truoc[1] * so_cp) - 1) < R["le_cp"]):
            out[d] = (dung_truoc[1], bv, "mau_so_cu")
            continue
        dung_truoc = (so_cp, bv, cur[2])
        ung_vien = (lan_truoc, von_me, so_cp, cp_dieu_le, cp_chenh, von_chenh)
        bv_bo_quen = _bv_khi_bo_quen(*ung_vien) if trong_cua_so and not khop_moi else None
        if bv_bo_quen is not None:
            out[d] = (bv_bo_quen, bv, "bo_quen")
            continue
        # Vốn FIIN vượt báo cáo quá xa so với số cổ phiếu chênh nhân giá trong vài tuần sau báo cáo: cộng thừa.
        if (not khop_moi and gia and von_chenh > R["thua"] * von_me and von_chenh > max(cp_chenh, 0) * gia * R["tran"]
                and (dd - date.fromisoformat(cur[0])).days <= R["ngay_moi"]):
            out[d] = (von_me / so_cp, bv, "cong_thua")
            continue
        lan_truoc = (von_chenh, so_cp, cp_dieu_le) if cp_chenh > R["le_cp"] * so_cp and von_chenh > 0 else None
    return out
