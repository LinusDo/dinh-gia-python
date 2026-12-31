"""Năm luật chỉnh giả định quý mặc định của L1, bật tắt trong `cau_hinh/luat_du_phong.json`.

Bốn luật sửa giả định quý ngay sau `quy.quarter_defaults` (hàm `ap_dung`). Luật thứ năm, trả nợ theo đà, chạy trong từng
kỳ trước bước nguồn tiền (`da_tra_no`, `tra_no`). Luật chỉ đọc BCTC của chính mã đến quý công bố mới nhất.
Thiếu dữ liệu hoặc ra số không hợp lệ thì giữ số L1.
"""

import numpy as np

from .du_lieu import config, period_days, shift_label


def cau_hinh(ten):
    """Tham số của luật khi khoá `bat` bật, None khi tắt."""
    c = config("luat_du_phong")[ten]
    return c if c["bat"] else None


def _thay(out, ten, vals):
    """Thay giá trị quý của giả định `ten`. Thiếu số hoặc số không hữu hạn thì giữ nguyên."""
    cu = out.get(ten)
    if cu is None or None in vals or len(vals) != len(cu.values) or not np.isfinite(vals).all():
        return
    cu.values = tuple(float(v) for v in vals)


def _di_dan(cuoi, nen):
    """Quý tới đi nửa đường từ mức quý gần nhất `cuoi` về mức nền, mỗi quý sau đi tiếp nửa đoạn còn lại."""
    return [0.5 ** (i + 1) * cuoi + (1 - 0.5 ** (i + 1)) * x for i, x in enumerate(nen)]


def _cot(qm, plan, ma):
    return qm.c(ma).loc[: plan.q_origin]


def _chuoi(qm, plan, ten):
    """Chuỗi tỷ lệ theo quý, bỏ ô trống. Thiếu đúng quý công bố mới nhất thì coi như không có chuỗi."""
    s = qm.series(ten).loc[: plan.q_origin].replace([np.inf, -np.inf], np.nan).dropna()
    return s if len(s) and s.index[-1] == plan.q_origin else s.iloc[:0]


# ---------- Ngân hàng ----------


def co_dong_thieu_so(h, plan, qm, out, c):
    # ISA21 của ngân hàng mang dấu âm.
    phan, lnst = -_cot(qm, plan, "ISA21").iloc[-4:], _cot(qm, plan, "ISA20").iloc[-4:]
    if len(lnst) < 4 or lnst.isna().any() or phan.isna().all() or lnst.sum() <= 0:
        return
    ty_le = float(phan.fillna(0).sum() / lnst.sum())
    if 0 <= ty_le < c["ty_le_tran"]:
        _thay(out, "minority_share", [ty_le] * len(plan.quarters))


def _thu_dich_vu_nhay_vot(qm, plan, s, c):
    if len(s) < 6 or not _cot(qm, plan, "ISB30").iloc[-1] >= c["nhay_ty_trong"] * _cot(qm, plan, "ISB38").iloc[-1]:
        return False
    moi, cu = float(s.iloc[-2:].mean()), float(s.iloc[-6:-2].mean())
    return cu > 0 and moi >= c["nhay_gap"] * cu


def thu_dich_vu(h, plan, qm, out, c):
    s = _chuoi(qm, plan, "fee_to_loans")
    if len(s) >= c["so_quy_toi_thieu"] and not _thu_dich_vu_nhay_vot(qm, plan, s, c):
        _thay(out, "fee_to_loans", _di_dan(float(s.iloc[-1]), out["fee_to_loans"].values))


def du_phong_quy_4(h, plan, qm, out, c):
    s = _chuoi(qm, plan, "credit_cost")
    if not plan.quarters[0].endswith("Q4") or len(s) < 5:
        return
    no_truoc, no_nay = (h.no_nhom_2_den_5(q) for q in (shift_label(plan.q_origin, -1), plan.q_origin))
    vals = list(out["credit_cost"].values)
    cuoi, nen = float(s.iloc[-1]), float(s.iloc[-5:-1].mean())
    muc = min(cuoi, c["tran_boi"] * nen) if nen > 0 else cuoi
    if not no_truoc or not no_nay or vals[0] is None:
        return
    if no_nay > no_truoc * c["no_tang"] and vals[0] < c["thap_hon"] * cuoi and muc > vals[0]:
        _thay(out, "credit_cost", [(vals[0] + muc) / 2, *vals[1:]])


# ---------- Doanh nghiệp phi tài chính ----------


def _luong_bon_quy(plan, qm, out):
    """(doanh thu, giá vốn, số ngày) theo quý, gồm quý thực tế và quý dự phóng theo giả định hiện có.
    Trả None khi thiếu bốn quý thực tế liền nhau hoặc thiếu giả định."""
    tang, bien = out["revenue_yoy_growth"].values, out["gross_margin"].values
    thu, von = _cot(qm, plan, "ISA3"), -_cot(qm, plan, "ISA4")
    if None in (*tang, *bien) or list(thu.index[-4:]) != [shift_label(plan.quarters[0], -i) for i in (4, 3, 2, 1)]:
        return None
    thu, von, ngay = dict(thu), dict(von), dict(qm.q["days"].loc[: plan.q_origin])
    for q, g, b in zip(plan.quarters, tang, bien):
        thu[q] = thu.get(shift_label(q, -4), np.nan) * (1 + g)
        von[q], ngay[q] = thu[q] * (1 - b), period_days(q)
    return thu, von, ngay


def _moi_ngay(luong, ngay, q, n):
    """Mức bình quân mỗi ngày của `n` quý đến hết quý `q`. Có quý thiếu số hoặc không dương thì NaN."""
    qs = [shift_label(q, -i) for i in range(n)]
    if not all(luong.get(k, 0) > 0 and k in ngay for k in qs):
        return np.nan
    return sum(luong[k] for k in qs) / sum(ngay[k] for k in qs)


def von_luu_dong(h, plan, qm, out, c):
    luong = _luong_bon_quy(plan, qm, out)
    if luong is None:
        return
    thu, von, ngay = luong
    for ten, ma, dong in (("dso_days", "BSA9", thu), ("dio_days", "BSA15", von), ("dpo_days", "BSA57", von)):
        so_du = _cot(qm, plan, ma).iloc[-4:]
        if len(so_du) < 4 or so_du.isna().any() or (so_du < 0).any():
            continue
        # Số ngày tính trên bốn quý, đi dần từ quý gần nhất về bình quân bốn quý.
        so_ngay = [x / _moi_ngay(dong, ngay, q, 4) for q, x in so_du.items()]
        dan = _di_dan(so_ngay[-1], [float(np.mean(so_ngay))] * len(plan.quarters))
        # L1 nhân số ngày với mức của riêng quý, nên đổi về đơn vị đó.
        _thay(out, ten, [d * _moi_ngay(dong, ngay, q, 4) / _moi_ngay(dong, ngay, q, 1) for d, q in zip(dan, plan.quarters)])


NGAN_HANG = {"co_dong_thieu_so": co_dong_thieu_so, "thu_dich_vu": thu_dich_vu, "du_phong_quy_4": du_phong_quy_4}
PHI_TAI_CHINH = {"von_luu_dong": von_luu_dong}
THEO_NHOM = {"bank": NGAN_HANG, "nonfinancial": PHI_TAI_CHINH}


def ap_dung(h, plan, tpl, qm, out):
    """Sửa tại chỗ giả định quý `out` `{tên: Value}`. `qm` là chỉ số quý đã loại khoản bất thường."""
    for ten, luat in THEO_NHOM.get(tpl.family, {}).items():
        if (c := cau_hinh(ten)) is not None:
            luat(h, plan, qm, out, c)


# ---------- Trả nợ theo đà, chạy trong từng kỳ ----------


def da_tra_no(h, goc):
    """Tốc độ đổi nợ vay bình quân một quý (số âm) khi công ty đang trả nợ đều đến quý gốc `goc`. Không đạt thì 0."""
    c = cau_hinh("tra_no_theo_da")
    bs = h.flows("BS", "Q")
    if c is None or goc not in bs.index:
        return 0.0
    n = c["so_quy"]
    quy = [shift_label(goc, -i) for i in range(n, -1, -1)]
    if not set(quy) <= set(bs.index):
        return 0.0
    no = bs.loc[quy, ["BSA56", "BSA71"]].fillna(0.0).sum(axis=1)
    # Cuối kỳ phải thấp hơn cùng kỳ năm trước, để đà trả nợ còn tiếp diễn trong năm gần nhất.
    if (no <= 0).any() or not no.iloc[-1] < no.iloc[-5]:
        return 0.0
    da = float((no.iloc[-1] / no.iloc[0]) ** (1 / n) - 1)
    return da if -c["giam_toi_da"] <= da < 0 and (no.diff().iloc[1:] < 0).sum() >= c["so_quy_giam"] else 0.0


def tra_no(da, no_dau_ky, tien, tien_toi_thieu, so_ngay):
    """Số nợ trả theo đà trong kỳ (số dương), không quá phần tiền trên mức tối thiểu."""
    if not da or no_dau_ky <= 0:
        return 0.0
    theo_da = -no_dau_ky * ((1 + da) ** (so_ngay / 365 * 4) - 1)
    return max(0.0, min(theo_da, max(0.0, tien - tien_toi_thieu)))
