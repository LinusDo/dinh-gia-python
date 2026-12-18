"""Đối chiếu giá trị sổ sách FIIN với tiền thu từ cổ phiếu mới phát hành."""
from datetime import date

MENH_GIA, LE_CP, DANG_KE, TUT, TRAN, NGAY_CUA_SO, MOI, THUA = 1e4, .005, .05, .3, 2.5, 13, 30, .08


def biet(r):
    """Báo cáo quý tính từ ngày tạo, báo cáo năm chờ cả ngày công bố."""
    return max(r["cre"], r["pub"] or r["cre"]) if r["q"] == 5 else r["cre"]


def cac_ky(bs):
    # Báo cáo năm đứng sau quý 4 cùng năm. Không dùng ngày cập nhật hàng loạt.
    return sorted(((biet(r), (r["y"], min(r["q"], 4), r["q"] == 5), r) for r in bs if r["eq"]),
                  key=lambda k: k[:2])


def bao_cao(bs, ngay):
    """Báo cáo dùng để ghi rõ kỳ khi FIIN tính trùng tiền phát hành."""
    return max((k for k in cac_ky(bs) if k[0] < ngay), key=lambda k: (k[1], k[0]))[2]


def quy_vua_xong(d):
    q = (d.month - 1) // 3
    return ((d.year, q) if q else (d.year - 1, 4)), date(d.year, 3 * q + 1, NGAY_CUA_SO)


def sua(ts, bs):
    """Nhận {ngày: [n, eps, pe, pb, bv, ...]} và báo cáo tính bằng đồng.
    Trả {ngày: (bv_dùng, bv_fiin, lỗi)}. Phiên đã sửa giữ nguyên khoản cộng trước đó.
    """
    kys = cac_ky(bs)
    out, i, cur, Xa = {}, 0, None, None
    for d in sorted(ts):
        n, _, _, pb, bv = ts[d][:5]
        if not n or n <= 0 or not bv or bv <= 0:
            continue
        while i < len(kys) and kys[i][0] < d:
            if cur is None or kys[i][1] >= cur[1]:
                cur = kys[i]
            i += 1
        out[d] = (bv, bv, "")
        if cur is None:
            continue
        r = cur[2]
        S = r["eq"] - r["mi"]
        cp = r["von"] / MENH_GIA
        e, X = n - cp, bv * n - S
        dd = date.fromisoformat(d)
        qx, mo = quy_vua_xong(dd)
        cua_so = dd >= mo and cur[1][:2] < qx
        gia = pb * bv if pb else None
        # FIIN có thể đã chuyển sang báo cáo mới ngay trong phiên.
        cung_ngay = (k["eq"] - k["mi"] for ngay, _, k in kys[i:] if ngay == d)
        khop_moi = any(abs(bv * n - von) <= THUA * von for von in cung_ngay)
        if (cua_so and not khop_moi and Xa and Xa[0] > DANG_KE * S and Xa[1] > Xa[2]
                and e > LE_CP * n and n >= Xa[1] * .995):
            con = max(0.0, min(1.0, (Xa[1] - cp) / (Xa[1] - Xa[2])))
            if con > 0 and X < TUT * Xa[0] * con:
                out[d] = ((S + Xa[0] * con) / n, bv, "bo_quen")
                continue
        if (not khop_moi and gia and X > THUA * S and X > max(e, 0) * gia * TRAN
                and (dd - date.fromisoformat(cur[0])).days <= MOI):
            out[d] = (S / n, bv, "cong_thua")
            continue
        Xa = (X, n, cp) if e > LE_CP * n and X > 0 else None
    return out
