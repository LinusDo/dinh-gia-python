"""Nguồn tiền của doanh nghiệp phi tài chính trong một kỳ dự phóng (vá 01).

Nhận `DauVao`: tiền còn lại sau kinh doanh, đầu tư, phát hành và cổ tức định chi, cùng dư nợ và hạn mức.
Trả `KetQua`: số cổ tức cắt, chi đầu tư giãn, đầu tư ngắn hạn bán, tiền vay thêm hoặc trả bớt. Đơn vị: đồng.

Khoá `funding.method` trong `cau_hinh/nonfinancial.json` chọn cách. Ngân hàng không dùng khoá này.
- `vay_truoc` (mặc định từ 3.2.0, khoá 01b của L1): bán đầu tư ngắn hạn, vay trong trần, giảm cổ tức,
  giãn chi đầu tư không dưới mức duy trì, cuối cùng vay vượt trần để tiền không âm. Tham số ở `funding.vay_truoc`.
- `cut_defer_borrow` (cách cũ đến 3.1.x): cắt cổ tức, giãn chi đầu tư, rồi vay trong trần.

Mỗi cách là một `Cach`. Hai hàm bắt buộc:
- hàm một kỳ `(DauVao) -> KetQua`;
- hàm tính lại `(periods, cols, nguong_tien) -> list | None`, ba đối số, trả None nếu không cần tính lại.
Hai hàm tuỳ chọn (cách mới dùng):
- `lich_su(h, goc) -> dict`: số lịch sử cần cho các kỳ, ghi vào trạng thái đầu;
- `lai_mat(trang_thai, muc_nam, so_ngay) -> float`: doanh thu tài chính mất đi trong kỳ.

Ví dụ chạy được (bài `test_vi_du_cach_moi` chạy đúng đoạn này):

    from dataclasses import replace
    from acbs_dinh_gia.du_phong import nguon_tien

    def giu_co_tuc(d):
        # Không cắt cổ tức. Thiếu tiền thì giãn chi đầu tư rồi vay.
        return nguon_tien.giam_chi_roi_vay(replace(d, co_tuc_dinh_chi=0.0))

    def khong_tinh_lai(periods, cols, nguong_tien):
        return None

    nguon_tien.CACH["keep_dividend"] = (giu_co_tuc, khong_tinh_lai)

Rồi đặt `"method": "keep_dividend"` trong khoá `funding`. Khi chạy thật, viết hai hàm ngay trong tệp này
và thêm vào dòng `CACH` ở cuối, vì tiến trình con chỉ thấy những gì có trong tệp.
"""

from dataclasses import dataclass
from inspect import signature
from typing import Callable, NamedTuple

import pandas as pd

from .du_lieu import config, period_days


@dataclass(frozen=True)
class DauVao:
    tien_truoc_tai_tro: float  # Tiền đầu kỳ + CFO + CFI + phát hành + cổ tức định chi (mang dấu âm).
    co_tuc_dinh_chi: float  # Số âm.
    chi_dau_tu_dinh_chi: float  # Số âm.
    tai_san_co_dinh: float  # Đã cộng chi đầu tư và trừ khấu hao của kỳ.
    tai_san_ngoai_tien: float  # Tổng tài sản cuối kỳ trừ tiền.
    vay_ngan_han_dau_ky: float
    vay_dai_han_dau_ky: float
    tu_vay_ngan_han: float  # Phần dư nợ do mô hình tự vay ở các kỳ trước.
    tu_vay_dai_han: float
    doanh_thu_nam: float
    cuoi_nam: bool  # Quý IV hoặc kỳ năm.
    ty_le_tien_toi_thieu: float  # Nhân doanh thu năm.
    tran_no_tren_tai_san: float
    ty_trong_vay_ngan_han: float
    giu_lai_lui_quy: float = 0.0  # Phần phải giữ lại do quý IV cùng năm thiếu tiền, xem `giu_lai_lui_quy`.
    # Các ô dưới chỉ cách `vay_truoc` dùng.
    dau_tu_ngan_han: float = 0.0  # Số dư đầu tư ngắn hạn trước khi bán (giữ bằng đầu kỳ).
    khau_hao: float = 0.0  # Khấu hao của kỳ, là mức chi đầu tư tối thiểu khi giãn.
    so_ngay: int = 0  # Số ngày của kỳ.
    chi_dau_tu_moi_ngay: float | None = None  # Từ `lich_su_vay_truoc`, dùng khi khấu hao bằng 0.


@dataclass(frozen=True)
class KetQua:
    tien_toi_thieu: float
    giam_co_tuc: float  # Số dương, cộng lại vào cổ tức đã chi.
    gian_chi_dau_tu: float  # Số dương, cộng lại vào chi đầu tư.
    vay_them: float
    vay_ngan_han: float
    vay_dai_han: float
    tra_ngan_han: float
    tra_dai_han: float
    tran_no: float
    ban_dau_tu_ngan_han: float = 0.0  # Số dương, cộng vào dòng tiền đầu tư.
    no_vuot_tran: float | None = None  # Nợ cuối kỳ vượt trần. None: cách này không tính phần vượt trần vào thiếu vốn.


def _tien_toi_thieu(d: DauVao) -> float:
    # Giữa năm chỉ cần không âm. Cuối năm giữ một tỷ lệ doanh thu để cân đối như số lịch sử.
    return max(0.0, d.ty_le_tien_toi_thieu * d.doanh_thu_nam) if d.cuoi_nam else 0.0


def _han_muc_vay(tran: float, tai_san: float, no_hien_co: float) -> float:
    """Vay thêm tối đa để nợ sau vay chia cho tài sản (đã tăng đúng khoản vay) không vượt trần."""
    return max(0.0, (tran * tai_san - no_hien_co) / (1 - tran)) if tran < 1 else float("inf")


# ---------- Cách cũ: cắt cổ tức, giãn chi đầu tư, rồi vay ----------


def giam_chi_roi_vay(d: DauVao) -> KetQua:
    """Thiếu tiền thì cắt cổ tức, giãn chi đầu tư, cuối cùng mới vay trong trần nợ. Dư tiền cuối năm thì trả nợ tự vay."""
    tien_toi_thieu = _tien_toi_thieu(d)
    tien = d.tien_truoc_tai_tro
    can = max(d.giu_lai_lui_quy, tien_toi_thieu - tien)
    giam_co_tuc = min(can, max(0.0, -d.co_tuc_dinh_chi))
    # Không giãn quá phần tài sản cố định còn lại để tài sản không âm.
    gian = max(0.0, min(can - giam_co_tuc, -d.chi_dau_tu_dinh_chi, d.tai_san_co_dinh))
    tai_san_ngoai_tien = d.tai_san_ngoai_tien - gian if gian else d.tai_san_ngoai_tien
    tien += giam_co_tuc + gian

    tran = d.tran_no_tren_tai_san
    han_muc = _han_muc_vay(tran, tai_san_ngoai_tien + tien, d.vay_ngan_han_dau_ky + d.vay_dai_han_dau_ky)
    vay = vay_ngan = vay_dai = tra_ngan = tra_dai = 0.0
    if tien < tien_toi_thieu:
        vay = min(tien_toi_thieu - tien, han_muc)
        vay_ngan = vay * d.ty_trong_vay_ngan_han
        vay_dai = vay - vay_ngan
    elif d.cuoi_nam:
        # Chỉ trả phần mô hình tự vay, ngắn hạn trước. Nợ có sẵn từ báo cáo giữ nguyên.
        du = tien - tien_toi_thieu
        tra_ngan = min(du, d.tu_vay_ngan_han)
        tra_dai = min(du - tra_ngan, d.tu_vay_dai_han)
    return KetQua(
        tien_toi_thieu, giam_co_tuc, gian, vay, vay_ngan, vay_dai, tra_ngan, tra_dai,
        tran_no=tran * (tai_san_ngoai_tien + tien + vay),
    )


def giu_lai_lui_quy(periods, cols, nguong_tien):
    """Quý IV còn âm tiền dưới ngưỡng thì giữ lại thêm cổ tức và chi đầu tư ở các quý trước cùng năm.

    Trả danh sách số tiền giữ lại theo từng kỳ để tính lại một lần, hoặc None nếu không cần.
    """
    reserve = [0.0] * len(periods)
    for i, p in enumerate(periods):
        if not p.endswith("Q4") or cols[p]["cash"] >= nguong_tien:
            continue
        gap = cols[p]["funding_gap"]
        for j in range(i - 1, -1, -1):
            if periods[j][:4] != p[:4] or gap <= 0:
                break
            c = cols[periods[j]]
            extra = min(gap, max(0.0, -c["dividends_paid"] - c["capex"]))
            # Giữ cả phần đã cắt ở lượt đầu để lượt sau không chi lại.
            reserve[j] = c["dividend_cut"] + c["capex_deferred"] + extra
            gap -= extra
    return reserve if any(reserve) else None


# ---------- Cách mới (khoá 01b): bán đầu tư ngắn hạn, vay trước, rồi mới cắt chi ----------


def tham_so():
    """Tham số của cách `vay_truoc`, giải thích trong README và trong khoá `funding.vay_truoc.ghi_chu`."""
    return config("nonfinancial")["funding"]["vay_truoc"]


def san_chi_dau_tu(d: DauVao) -> float | None:
    """Mức chi đầu tư không giãn xuống dưới: khấu hao kỳ. Khấu hao bằng 0 thì mức chi dương thấp nhất của lịch sử
    gần đây, quy theo số ngày của kỳ. Không có cả hai thì None: không giãn, thiếu bao nhiêu vay vượt trần bấy nhiêu."""
    if d.khau_hao > 0:
        return d.khau_hao
    return d.chi_dau_tu_moi_ngay * d.so_ngay if d.chi_dau_tu_moi_ngay else None


def _tra_no_tu_vay(d: DauVao, du: float) -> tuple[float, float]:
    # Chỉ trả phần mô hình tự vay, ngắn hạn trước. Nợ có sẵn từ báo cáo giữ nguyên.
    tra_ngan = min(du, d.tu_vay_ngan_han)
    return tra_ngan, min(du - tra_ngan, d.tu_vay_dai_han)


def _han_muc_trong_tran(d: DauVao, tai_san: float) -> float:
    return _han_muc_vay(d.tran_no_tren_tai_san, tai_san, d.vay_ngan_han_dau_ky + d.vay_dai_han_dau_ky)


def _gian_chi_dau_tu(d: DauVao, can: float) -> float:
    """Giãn tối đa `can`, giữ chi đầu tư không dưới sàn và không quá tài sản cố định còn lại."""
    san = san_chi_dau_tu(d)
    if san is None:
        return 0.0
    return max(0.0, min(can, -d.chi_dau_tu_dinh_chi - san, d.tai_san_co_dinh))


def _bu_tien_am(d: DauVao, tien: float, tai_san_ngoai_tien: float, vay: float):
    """Bước 3–5 của `vay_truoc`, khi tiền còn âm sau khi đã vay `vay` trong trần.

    Trả (giảm cổ tức, vay thêm trong trần, giãn chi đầu tư, vay vượt trần, tiền, tài sản ngoài tiền).
    """
    am = max(0.0, -(tien + vay))
    giam_co_tuc = min(am, max(0.0, -d.co_tuc_dinh_chi))
    if giam_co_tuc:
        tien += giam_co_tuc
    # Tiền giữ lại làm tổng tài sản và trần tăng: vay thêm phần còn vay được trước khi giãn đầu tư.
    vay_them = max(0.0, min(am - giam_co_tuc, _han_muc_trong_tran(d, tai_san_ngoai_tien + tien) - vay))
    gian = _gian_chi_dau_tu(d, am - giam_co_tuc - vay_them)
    if gian:
        tai_san_ngoai_tien -= gian
        tien += gian
    vuot_tran = max(0.0, am - giam_co_tuc - vay_them - gian)
    return giam_co_tuc, vay_them, gian, vuot_tran, tien, tai_san_ngoai_tien


def vay_truoc(d: DauVao) -> KetQua:
    """Thứ tự khi thiếu tiền, dừng ở bước nào đủ thì thôi:

    1. Bán đầu tư ngắn hạn, tối đa bằng phần thiếu so với tiền tối thiểu.
    2. Vay trong trần nợ/tổng tài sản, đến tiền tối thiểu.
    3–5. Còn âm tiền thì giảm cổ tức rồi vay thêm phần trần nới ra, giãn chi đầu tư, vay vượt trần (`_bu_tien_am`).
    Không vay gì và cuối năm dư tiền thì trả nợ tự vay. Thiếu so với tiền tối thiểu chỉ báo thiếu vốn, không cắt chi.
    """
    tien_toi_thieu = _tien_toi_thieu(d)
    tien, tai_san_ngoai_tien = d.tien_truoc_tai_tro, d.tai_san_ngoai_tien
    ban = min(max(0.0, tien_toi_thieu - tien), max(0.0, d.dau_tu_ngan_han))
    if ban:
        tai_san_ngoai_tien -= ban
        tien += ban
    vay = min(max(0.0, tien_toi_thieu - tien), _han_muc_trong_tran(d, tai_san_ngoai_tien + tien))
    giam_co_tuc, vay_them, gian, vuot_tran, tien, tai_san_ngoai_tien = _bu_tien_am(d, tien, tai_san_ngoai_tien, vay)
    vay = vay + vay_them + vuot_tran
    tran = d.tran_no_tren_tai_san
    tra_ngan = tra_dai = 0.0
    if d.cuoi_nam and not vay and tien > tien_toi_thieu:
        tra_ngan, tra_dai = _tra_no_tu_vay(d, tien - tien_toi_thieu)
    vay_ngan = vay * d.ty_trong_vay_ngan_han
    vay_dai = vay - vay_ngan
    # Trần đo trên tổng tài sản cuối kỳ, sau vay và trả.
    tran_no = tran * (tai_san_ngoai_tien + tien + vay - tra_ngan - tra_dai)
    no_cuoi_ky = (d.vay_ngan_han_dau_ky + vay_ngan - tra_ngan) + (d.vay_dai_han_dau_ky + vay_dai - tra_dai)
    return KetQua(
        tien_toi_thieu, giam_co_tuc, gian, vay, vay_ngan, vay_dai, tra_ngan, tra_dai, tran_no,
        ban_dau_tu_ngan_han=ban, no_vuot_tran=max(0.0, no_cuoi_ky - tran_no),
    )


def khong_tinh_lai(periods, cols, nguong_tien):
    """`vay_truoc` luôn giữ tiền không âm nên không cần lùi về các quý trước."""
    return None


def thieu_von(thieu_tien: float, no_vuot_tran: float) -> float:
    """Thiếu vốn = thiếu tiền so với tiền tối thiểu + nợ cuối kỳ vượt trần. Dưới ngưỡng (1 triệu đồng) coi là 0."""
    tong = thieu_tien + no_vuot_tran
    return tong if tong >= tham_so()["gap_ignore_below"] else 0.0


def lich_su_vay_truoc(h, goc) -> dict:
    """Hai số lịch sử tính đến kỳ gốc `goc`:

    - `tien_dtnh_binh_quan`: tiền + đầu tư ngắn hạn, bình quân các cuối quý gần nhất. Mẫu số của lợi suất.
    - `chi_dau_tu_moi_ngay`: mức chi đầu tư dương thấp nhất mỗi ngày trong các quý gần nhất. Không có số quý thì
      lấy các năm gần nhất. Dùng làm sàn giãn chi khi khấu hao bằng 0.
    """
    ts, out = tham_so(), {}
    cuoi = goc if "Q" in goc else f"{goc}Q4"
    bs = h.flows("BS", "Q")
    bs = bs[bs.index <= cuoi].tail(ts["yield_base_quarters"])
    if len(bs) and "BSA2" in bs:
        tien_dtnh = bs["BSA2"].fillna(0.0) + (bs["BSA5"].fillna(0.0) if "BSA5" in bs else 0.0)
        out["tien_dtnh_binh_quan"] = float(tien_dtnh.mean())

    def muc_chi(freq, den, so_ky, ngay):
        cf = h.flows("CF", freq)
        if "CFA19" not in cf:
            return []
        chi = cf.loc[cf.index <= den, "CFA19"].tail(so_ky)
        return [-float(x) / ngay(p) for p, x in chi.items() if pd.notna(x) and x < 0]

    muc = muc_chi("Q", cuoi, ts["capex_floor_quarters"], period_days)
    muc = muc or muc_chi("Y", cuoi[:4], ts["capex_floor_years"], lambda p: 365)
    if muc:
        out["chi_dau_tu_moi_ngay"] = min(muc)
    return out


def lai_mat_vay_truoc(trang_thai, muc_nam, so_ngay) -> float:
    """Doanh thu tài chính mất đi vì đã bán đầu tư ngắn hạn ở các kỳ trước:
    lũy kế đã bán × lợi suất × ngày / 365, không quá doanh thu tài chính của kỳ.

    Lợi suất tính một lần ở kỳ dự phóng đầu: mức doanh thu tài chính năm / `tien_dtnh_binh_quan`, chặn trong
    [yield_floor, yield_cap]. Không tính được thì dùng `yield_default`.
    """
    if "loi_suat_dtnh" not in trang_thai:
        ts, mau = tham_so(), trang_thai.get("tien_dtnh_binh_quan")
        tinh_duoc = mau is not None and mau > 0 and muc_nam == muc_nam
        trang_thai["loi_suat_dtnh"] = (
            min(max(muc_nam / mau, ts["yield_floor"]), ts["yield_cap"]) if tinh_duoc else ts["yield_default"]
        )
    mat = trang_thai.get("da_ban_dtnh", 0.0) * trang_thai["loi_suat_dtnh"] * so_ngay / 365
    return min(mat, max(0.0, muc_nam * so_ngay / 365))


# ---------- Danh mục cách ----------


class Cach(NamedTuple):
    mot_ky: Callable  # (DauVao) -> KetQua
    tinh_lai: Callable  # (periods, cols, nguong_tien) -> list | None
    lich_su: Callable | None = None  # (h, goc) -> dict
    lai_mat: Callable | None = None  # (trang_thai, muc_nam, so_ngay) -> float


CACH = {
    "vay_truoc": Cach(vay_truoc, khong_tinh_lai, lich_su_vay_truoc, lai_mat_vay_truoc),
    "cut_defer_borrow": Cach(giam_chi_roi_vay, giu_lai_lui_quy),
}


class SaiCauHinh(Exception):
    """Lỗi cấu hình, dừng cả lô. Không kế thừa ValueError để không bị coi là lỗi dữ liệu của một mã."""


def chon_cach(ten) -> Cach:
    """Trả `Cach` theo tên. Tên sai hoặc hàm nhận sai số đối số thì báo lỗi kèm các tên hợp lệ."""
    if ten not in CACH:
        raise SaiCauHinh(f"funding.method = {ten!r} không có trong CACH. Tên hợp lệ: {', '.join(sorted(CACH))}")
    cach = Cach(*CACH[ten])
    # Kiểm số đối số ngay từ đầu, để hàm viết sai không bị coi là lỗi dữ liệu của từng mã.
    for f, so_doi_so in zip(cach, (1, 3, 2, 3)):
        if f is None:
            continue
        try:
            signature(f).bind(*[None] * so_doi_so)
        except TypeError:
            raise SaiCauHinh(f"CACH[{ten!r}]: {f.__name__} phải nhận {so_doi_so} đối số") from None
    return cach
