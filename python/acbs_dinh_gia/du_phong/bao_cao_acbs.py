"""Đưa số dự phóng trong báo cáo ACBS đã phát hành vào mô hình ngân hàng (`cau_hinh/bao_cao_acbs.json`).

`con_han(ma, ngay)` trả `{năm: {dòng: số, "ngay": ngày báo cáo}}` của những số dùng được tại ngày tính: báo cáo đã phát hành và chưa
quá `han_ngay`, báo cáo mới thay báo cáo cũ theo từng năm. `ap_dung` đổi các số đó thành giả định của L1.

Tín dụng và CIR là giả định sẵn có. NIM, dự phòng, thu dịch vụ là kết quả, nên quy ngược ra lợi suất tài sản sinh lãi,
chi phí tín dụng, thu dịch vụ trên dư nợ rồi chạy lại ba lượt cho khớp, đúng cách của nền tảng phân tích.
Các năm sau năm cuối của báo cáo đi tiếp từ mức của báo cáo rồi nhạt dần về mặc định của L1 (`_noi_nam_sau`).
"""

from datetime import date
from functools import lru_cache
import logging
import math

from .du_lieu import config
from .nguon_tien import SaiCauHinh
from .noi_ky import handoff_weight

LOG = logging.getLogger("acbs_dinh_gia")
DONG = ("tin_dung", "nim", "cir", "du_phong", "thu_dich_vu")
# Khoảng hợp lý của từng dòng, để bắt lỗi nhầm đơn vị: tỷ lệ nhập bằng %, số tiền nhập bằng tỷ đồng, số dương.
MIEN = {"tin_dung": (-50, 100), "nim": (0.5, 20), "cir": (5, 100), "du_phong": (10, 1e6), "thu_dich_vu": (10, 1e6)}
SO_LUOT = 3
TAI_SAN_SINH_LAI = [
    "sbv_deposits", "interbank_assets", "trading_securities", "gross_loans", "purchased_debt", "investment_securities"
]


def _kiem_mot_nam(ma, ngay, nam, so):
    vi_tri = f"bao_cao_acbs.json: {ma}, báo cáo {ngay}, năm {nam}"
    if not (len(nam) == 4 and nam.isdigit() and int(nam) >= int(ngay[:4])):
        raise SaiCauHinh(f"{vi_tri}: năm dự phóng không hợp lệ")
    if set(so) != set(DONG):
        thieu, thua = sorted(set(DONG) - set(so)), sorted(set(so) - set(DONG))
        raise SaiCauHinh(f"{vi_tri}: cần đúng năm dòng {', '.join(DONG)}. Thiếu {thieu or 'không'}, thừa {thua or 'không'}")
    for k, v in so.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise SaiCauHinh(f"{vi_tri}: {k} phải là số, nhận {v!r}")
    sai = [k for k, (thap, cao) in MIEN.items() if not thap < so[k] < cao]
    if sai:
        raise SaiCauHinh(f"{vi_tri}: {', '.join(sai)} ngoài khoảng hợp lý, kiểm lại đơn vị (%, tỷ đồng, số dương)")


def kiem_cau_hinh(c):
    """Dừng cả lô khi tệp nhập thiếu dòng, sai ngày hoặc nhầm đơn vị, để lỗi chép số không lẫn vào kết quả."""
    for ma, cac in c["bao_cao"].items():
        for b in cac:
            try:
                date.fromisoformat(b["ngay"])
            except (KeyError, TypeError, ValueError):
                raise SaiCauHinh(f"bao_cao_acbs.json: {ma} có báo cáo thiếu hoặc sai ngày (YYYY-MM-DD)") from None
            if not b.get("nguon") or not b.get("du_phong"):
                raise SaiCauHinh(f"bao_cao_acbs.json: {ma}, báo cáo {b['ngay']} thiếu nguon hoặc du_phong")
            for nam, so in b["du_phong"].items():
                _kiem_mot_nam(ma, b["ngay"], nam, so)
    return c


@lru_cache
def _cau_hinh():
    return kiem_cau_hinh(config("bao_cao_acbs"))


def con_han(ma, ngay, c=None):
    """Số dùng được của mã tại `ngay` (YYYY-MM-DD). Không có hoặc đã quá hạn thì trả {} và mô hình dùng số L1."""
    c = _cau_hinh() if c is None else c
    if not c["bat"]:
        return {}
    ra, qua_han = {}, None
    for b in sorted(c["bao_cao"].get(ma, ()), key=lambda x: x["ngay"]):
        tuoi = (date.fromisoformat(ngay) - date.fromisoformat(b["ngay"])).days
        if 0 <= tuoi <= c["han_ngay"]:
            ra.update({nam: dict(so, ngay=b["ngay"]) for nam, so in b["du_phong"].items()})
        elif tuoi > c["han_ngay"]:
            qua_han = b["ngay"]
    if qua_han and not ra:
        LOG.warning("Số báo cáo ACBS %s: báo cáo %s đã quá %s ngày, dùng số L1", ma, qua_han, c["han_ngay"])
    return dict(sorted(ra.items()))


def _tu_ket_qua(bang, nam, so):
    """Từ bảng năm vừa tính, tìm lợi suất, chi phí tín dụng và tỷ lệ thu dịch vụ cho ra NIM, dự phòng, thu dịch vụ đã nhập."""
    truoc = str(int(nam) - 1)
    cot, cot_truoc = f"{nam} F", next(c for c in bang.columns if c in (f"{truoc} F", f"{truoc} A"))
    du_no, du_no_truoc = float(bang.loc["gross_loans", cot]), float(bang.loc["gross_loans", cot_truoc])
    tai_san = [bang.loc[TAI_SAN_SINH_LAI, c].sum(min_count=1) for c in (cot_truoc, cot)]
    binh_quan = float(sum(tai_san) / 2)
    loi_suat, nim = (float(bang.loc[k, cot]) / binh_quan * 100 for k in ("interest_income", "nii"))
    return {
        "yield_iea": (loi_suat + so["nim"] - nim) / 100,
        "credit_cost": so["du_phong"] * 1e9 / du_no,
        "fee_to_loans": so["thu_dich_vu"] * 2e9 / (du_no + du_no_truoc),
    }


def _noi_nam_sau(gia_dinh, mac_dinh):
    """Điền các năm sau năm cuối của báo cáo, cùng trọng số với bước nối năm của L1 (`noi_ky.apply_handoff`).

    L1 bỏ bước nối năm ở dòng nhập tay. Không điền thì năm kế tiếp rơi thẳng về mặc định lịch sử và lợi nhuận gãy.
    `mac_dinh` là `{giả định: {năm: số}}` của L1. Năm không có mặc định thì bỏ qua.
    """
    noi = config("bank")["quarter"]["handoff"]
    for ten, nam in gia_dinh.items():
        cuoi = max(nam)
        for y, goc in mac_dinh[ten].items():
            if y > cuoi and goc is not None and math.isfinite(goc):
                w = handoff_weight(int(y) - int(cuoi), noi["hold_years"], noi["fade_years"])
                nam[y] = round(w * nam[cuoi] + (1 - w) * goc, 10)


def ap_dung(so_nhap, quy_cuoi, mac_dinh, chay):
    """Trả (kết quả của lượt chạy cuối, các năm đã dùng). Không có năm nào còn cần dự phóng thì trả (None, []).

    `so_nhap` từ `con_han`, `quy_cuoi` là quý công bố mới nhất, `mac_dinh` là giả định năm của L1 `{tên: {năm: số}}`,
    `chay({giả định: {năm: số}})` trả bộ bảng có bảng năm ở đầu.
    """
    cac_nam = set(mac_dinh["loan_growth"])
    # Năm đã đủ bốn quý thực tế thì thôi dùng số nhập.
    nhap = {nam: so for nam, so in so_nhap.items() if nam in cac_nam and quy_cuoi < f"{nam}Q4"}
    if not nhap:
        return None, []
    gia_dinh = {
        "loan_growth": {nam: round(so["tin_dung"] / 100, 10) for nam, so in nhap.items()},
        "cir": {nam: round(so["cir"] / 100, 10) for nam, so in nhap.items()},
    }
    for _ in range(SO_LUOT):
        bang = chay(gia_dinh)[0]
        for nam, so in nhap.items():
            for ten, x in _tu_ket_qua(bang, nam, so).items():
                if not math.isfinite(x):
                    raise ArithmeticError(f"{ten} năm {nam} không tính được")
                gia_dinh.setdefault(ten, {})[nam] = round(x, 10)
    _noi_nam_sau(gia_dinh, mac_dinh)
    return chay(gia_dinh), list(nhap)
