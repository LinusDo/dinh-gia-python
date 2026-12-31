"""Cách `vay_truoc` (khoá 01b của L1, G336B), chuyển từ tests/test_g336.py của research-tools.

Phần một kỳ kiểm bằng số giả lập, đơn vị tỷ đồng nhân 1e9. Phần chạy thật dùng mẫu 117 mã ngày 08/12/2026.
"""

from dataclasses import replace
import json
from zipfile import ZipFile

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.__main__ import MAU
from acbs_dinh_gia.du_phong import cong_ty_me, du_lieu, nguon_tien, tinh_ky
from acbs_dinh_gia.du_phong.du_lieu import config
from acbs_dinh_gia.loi import mo_hinh
from acbs_dinh_gia.du_phong.nguon_tien import (
    CACH, Cach, DauVao, giam_chi_roi_vay, lai_mat_vay_truoc, lich_su_vay_truoc, thieu_von, vay_truoc,
)
from chup_moc import tat_luat_du_phong

TY = 1e9
NGAY = "2026-12-08"

# Quý II (giữa năm, tiền tối thiểu 0). Cổ tức 10, chi đầu tư 100, khấu hao 30, đầu tư ngắn hạn 20, nợ 200.
GOC = DauVao(
    tien_truoc_tai_tro=0.0,
    co_tuc_dinh_chi=-10 * TY,
    chi_dau_tu_dinh_chi=-100 * TY,
    tai_san_co_dinh=500 * TY,
    tai_san_ngoai_tien=1000 * TY,
    vay_ngan_han_dau_ky=100 * TY,
    vay_dai_han_dau_ky=100 * TY,
    tu_vay_ngan_han=0.0,
    tu_vay_dai_han=0.0,
    doanh_thu_nam=0.0,
    cuoi_nam=False,
    ty_le_tien_toi_thieu=0.05,
    tran_no_tren_tai_san=0.4,
    ty_trong_vay_ngan_han=0.5,
    dau_tu_ngan_han=20 * TY,
    khau_hao=30 * TY,
    so_ngay=91,
)


def chay(tien, **sua):
    d = replace(GOC, tien_truoc_tai_tro=tien * TY, **sua)
    kq = vay_truoc(d)
    sau = (d.tien_truoc_tai_tro + kq.ban_dau_tu_ngan_han + kq.giam_co_tuc + kq.gian_chi_dau_tu + kq.vay_them
           - kq.tra_ngan_han - kq.tra_dai_han)
    return kq, sau / TY


def ty(*x):
    return tuple(v / TY for v in x)


# ---------- Thứ tự nguồn trong một kỳ ----------


def test_con_cho_vay_thi_khong_cat_dau_tu():
    # Trần 40% còn khoảng trống: bán 20 đầu tư ngắn hạn, vay 30, không giảm cổ tức, không giãn đầu tư.
    kq, tien = chay(-50)
    assert ty(kq.ban_dau_tu_ngan_han, kq.vay_them) == pytest.approx((20, 30))
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.no_vuot_tran) == (0.0, 0.0, 0.0)
    assert tien == pytest.approx(0.0)


def test_het_tran_thi_gian_toi_khau_hao_roi_vay_vuot_tran():
    # Trần 20% đã chạm: giảm cổ tức 10, giãn đầu tư 20, chưa phải vay vượt trần.
    kq, tien = chay(-30, tran_no_tren_tai_san=0.2, dau_tu_ngan_han=0.0)
    assert ty(kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.vay_them) == pytest.approx((10, 20, 0))
    assert tien == pytest.approx(0.0)
    # Thiếu 200: bán 20, giảm cổ tức 10, giãn đến mức khấu hao (chi còn 30, không về 0), vay vượt trần 100.
    kq, tien = chay(-200, tran_no_tren_tai_san=0.2)
    assert ty(kq.ban_dau_tu_ngan_han, kq.giam_co_tuc, kq.gian_chi_dau_tu) == pytest.approx((20, 10, 70))
    assert (GOC.chi_dau_tu_dinh_chi + kq.gian_chi_dau_tu) / TY == pytest.approx(-30)
    assert kq.vay_them / TY == pytest.approx(100)
    # Trần cuối kỳ = 20% × (1.000 − 20 bán − 70 giãn + tiền 0) = 182; nợ 300 vượt trần 118.
    assert ty(kq.tran_no, kq.no_vuot_tran) == pytest.approx((182, 118))
    assert tien == pytest.approx(0.0)


def test_giam_co_tuc_xong_vay_them_trong_tran_truoc_khi_gian():
    # Nợ 190 đúng trần 20% × 950. Giảm cổ tức 10 làm tài sản lên 960, trần 192: vay thêm 2,5
    # (nợ 192,5 = 20% × 962,5 sau vay), rồi mới giãn đầu tư 37,5.
    kq, tien = chay(-50, tran_no_tren_tai_san=0.2, dau_tu_ngan_han=0.0, vay_ngan_han_dau_ky=95 * TY,
                    vay_dai_han_dau_ky=95 * TY)
    assert ty(kq.giam_co_tuc, kq.vay_them, kq.gian_chi_dau_tu) == pytest.approx((10, 2.5, 37.5))
    assert (190 * TY + kq.vay_them) == pytest.approx(kq.tran_no)
    assert kq.no_vuot_tran == pytest.approx(0.0, abs=1) and tien == pytest.approx(0.0)
    # Trần 50%: giảm cổ tức 5 nới trần đúng 5, vay thêm 5 là đủ, không giãn đầu tư.
    kq, tien = chay(-10, tran_no_tren_tai_san=0.5, dau_tu_ngan_han=0.0, co_tuc_dinh_chi=-5 * TY,
                    vay_ngan_han_dau_ky=250 * TY, vay_dai_han_dau_ky=245 * TY)
    assert ty(kq.giam_co_tuc, kq.vay_them) == pytest.approx((5, 5)) and kq.gian_chi_dau_tu == 0.0
    assert tien == pytest.approx(0.0)


def test_thieu_so_voi_tien_toi_thieu_chi_bao_khong_cat_chi():
    # Cuối năm cần giữ 50, trần đã chạm, tiền 10: không cắt cổ tức, không giãn, chỉ còn thiếu 40.
    kq, tien = chay(10, cuoi_nam=True, doanh_thu_nam=1000 * TY, tran_no_tren_tai_san=0.2, dau_tu_ngan_han=0.0,
                    vay_ngan_han_dau_ky=125 * TY, vay_dai_han_dau_ky=125 * TY)
    assert kq.tien_toi_thieu / TY == pytest.approx(50)
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.vay_them) == (0.0, 0.0, 0.0)
    assert tien == pytest.approx(10)


# ---------- Trần đo trên tài sản cuối kỳ, sau trả nợ ----------


def test_tran_no_tinh_tren_tai_san_cuoi_ky_sau_khi_tra_no():
    sua = dict(cuoi_nam=True, tran_no_tren_tai_san=0.2, tu_vay_ngan_han=50 * TY, tu_vay_dai_han=50 * TY)
    kq, tien = chay(80, **sua)
    assert ty(kq.tra_ngan_han, kq.tra_dai_han) == pytest.approx((50, 30))
    assert kq.tran_no / TY == pytest.approx(0.2 * (1000 + tien))  # 200, không phải 216 như trước trả nợ
    # Cách cũ giữ nguyên công thức trước trả nợ.
    cu = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=80 * TY, **sua))
    assert (cu.tra_ngan_han + cu.tra_dai_han) / TY == pytest.approx(80) and cu.tran_no / TY == pytest.approx(216)
    assert cu.no_vuot_tran is None


def test_co_vay_thi_khong_tra_no():
    # Đã phải vay trong kỳ thì không trả nợ tự vay, kể cả cuối năm.
    kq, _ = chay(-50, cuoi_nam=True, tu_vay_ngan_han=50 * TY, dau_tu_ngan_han=0.0)
    assert kq.vay_them > 0 and (kq.tra_ngan_han, kq.tra_dai_han) == (0.0, 0.0)


# ---------- Thiếu vốn = thiếu tiền + nợ cuối kỳ vượt trần ----------


def test_no_san_co_vuot_tran_tinh_vao_thieu_von():
    # Không vay thêm, nhưng nợ có sẵn 300 vượt trần 20% × 1.010.
    kq, _ = chay(10, tran_no_tren_tai_san=0.2, vay_ngan_han_dau_ky=150 * TY, vay_dai_han_dau_ky=150 * TY)
    assert kq.vay_them == 0.0 and kq.no_vuot_tran / TY == pytest.approx(300 - 202)
    assert thieu_von(0.0, kq.no_vuot_tran) == kq.no_vuot_tran
    assert thieu_von(40 * TY, kq.no_vuot_tran) == 40 * TY + kq.no_vuot_tran


def test_thieu_von_duoi_1_trieu_la_0():
    assert config("nonfinancial")["funding"]["vay_truoc"]["gap_ignore_below"] == 1e6
    assert thieu_von(0.0, 0.5e6) == 0.0
    assert thieu_von(0.4e6, 0.5e6) == 0.0
    assert thieu_von(0.6e6, 0.5e6) == 1.1e6


# ---------- Sàn giãn chi đầu tư khi khấu hao bằng 0 ----------


def test_khau_hao_bang_0_thi_san_la_muc_chi_thap_nhat_lich_su_hoac_khong_gian():
    sua = dict(tran_no_tren_tai_san=0.2, khau_hao=0.0, co_tuc_dinh_chi=0.0, dau_tu_ngan_han=0.0)
    kq, tien = chay(-150, chi_dau_tu_moi_ngay=0.2 * TY, **sua)
    san = 0.2 * 91
    assert (GOC.chi_dau_tu_dinh_chi + kq.gian_chi_dau_tu) / TY == pytest.approx(-san)
    assert kq.vay_them / TY == pytest.approx(150 - (100 - san)) and tien == pytest.approx(0.0)
    # Không có mức chi dương trong lịch sử: không giãn, vay vượt trần cả phần thiếu.
    kq, tien = chay(-150, **sua)
    assert kq.gian_chi_dau_tu == 0.0 and kq.vay_them / TY == pytest.approx(150) and tien == pytest.approx(0.0)


# ---------- Lãi mất đi sau khi bán đầu tư ngắn hạn ----------


def test_lai_mat_sau_khi_ban_dau_tu_ngan_han():
    def mat(muc_nam, **trang_thai):
        tt = dict(trang_thai)
        return lai_mat_vay_truoc(tt, muc_nam, 91), tt["loi_suat_dtnh"]

    # Lợi suất lịch sử 50 / 1.000 = 5%: mất 100 × 5% × 91 / 365.
    assert mat(50 * TY, da_ban_dtnh=100 * TY, tien_dtnh_binh_quan=1000 * TY) == pytest.approx(
        (100 * TY * 0.05 * 91 / 365, 0.05))
    assert mat(200 * TY, da_ban_dtnh=100 * TY, tien_dtnh_binh_quan=1000 * TY)[1] == 0.07  # chặn trần
    assert mat(30 * TY, da_ban_dtnh=100 * TY)[1] == 0.05  # không có số dư lịch sử: lợi suất chung
    assert mat(float("nan"), tien_dtnh_binh_quan=1000 * TY)[1] == 0.05
    assert mat(-10 * TY, tien_dtnh_binh_quan=1000 * TY)[1] == 0.0  # chặn sàn
    # Không quá doanh thu tài chính của kỳ.
    assert mat(1 * TY, da_ban_dtnh=1000 * TY, tien_dtnh_binh_quan=10 * TY)[0] == pytest.approx(1 * TY * 91 / 365)
    assert mat(50 * TY, tien_dtnh_binh_quan=1000 * TY)[0] == 0.0  # chưa bán thì không mất
    # Lợi suất tính một lần ở kỳ đầu, các kỳ sau giữ nguyên.
    tt = dict(da_ban_dtnh=100 * TY, tien_dtnh_binh_quan=1000 * TY)
    lai_mat_vay_truoc(tt, 50 * TY, 91)
    lai_mat_vay_truoc(tt, 60 * TY, 92)
    assert tt["loi_suat_dtnh"] == 0.05


class _LichSu:
    def __init__(self, bs, cf_q, cf_y):
        self.bang = {("BS", "Q"): bs, ("CF", "Q"): cf_q, ("CF", "Y"): cf_y}

    def flows(self, key, freq):
        return self.bang[key, freq]


def test_lich_su_vay_truoc():
    import pandas as pd

    quy = [f"2025Q{i}" for i in range(1, 5)] + [f"2026Q{i}" for i in range(1, 4)]
    bs = pd.DataFrame({"BSA2": [10.0] * 7, "BSA5": [None, 1, 2, 3, 4, 5, 100]}, index=quy)
    cf = pd.DataFrame({"CFA19": [-91.0, 0, -50, None, -182, -10, 5]}, index=quy)
    nam = pd.DataFrame({"CFA19": [-365.0, -730.0]}, index=["2024", "2025"])
    out = lich_su_vay_truoc(_LichSu(bs, cf, nam), "2026Q2")
    # Năm cuối quý đến 2026Q2: (10+1) … (10+5), bình quân 13. Không lấy 2026Q3.
    assert out["tien_dtnh_binh_quan"] == pytest.approx(13.0)
    # Mức chi dương thấp nhất mỗi ngày trong 8 quý: 10 / 91 (2026Q2).
    assert out["chi_dau_tu_moi_ngay"] == pytest.approx(10 / 91)
    # Không có quý nào chi dương thì lấy theo năm: 365 / 365.
    out = lich_su_vay_truoc(_LichSu(bs, cf.assign(CFA19=0.0), nam), "2025")
    assert out["chi_dau_tu_moi_ngay"] == pytest.approx(1.0)
    out = lich_su_vay_truoc(_LichSu(bs.drop(columns="BSA2"), cf.drop(columns="CFA19"), nam.iloc[:0]), "2025")
    assert out == {}


# ---------- Cấu hình ----------


def test_mac_dinh_la_vay_truoc_va_van_chon_duoc_cach_cu():
    assert config("nonfinancial")["funding"]["method"] == "vay_truoc"
    assert nguon_tien.chon_cach("vay_truoc") == Cach(
        vay_truoc, nguon_tien.khong_tinh_lai, lich_su_vay_truoc, lai_mat_vay_truoc)
    assert nguon_tien.chon_cach("cut_defer_borrow") == Cach(giam_chi_roi_vay, nguon_tien.giu_lai_lui_quy)


def _doi_cach(monkeypatch, ten):
    goc = du_lieu.config("nonfinancial")
    sua = {**goc, "funding": {**goc["funding"], "method": ten}}
    monkeypatch.setattr(tinh_ky, "config", lambda n: sua if n == "nonfinancial" else du_lieu.config(n))


def test_cach_cu_ra_so_cu(monkeypatch, mau5):
    # Số HPG của bản 3.1.x (mẫu 5 mã trước G348), khi chưa có năm luật chỉnh giả định.
    _doi_cach(monkeypatch, "cut_defer_borrow")
    with tat_luat_du_phong():
        row = tac_vu.tinh_ma(("HPG", NGAY, mau5, {}, None, None))
    assert (row["fa"], row["lnst_me_du_phong"]) == (32206.6169775, 29583.025835)


# ---------- Chạy thật trên mẫu 117 mã ----------


@pytest.fixture(scope="module")
def mau117(tmp_path_factory):
    root = tmp_path_factory.mktemp("mau117")
    with ZipFile(MAU / "dau_vao.zip") as z:
        z.extractall(root)
    return root, json.loads((root / "xac_minh.json").read_bytes())


# Các mã cách cũ để tiền âm hoặc cắt chi đầu tư về 0, và cách mới phải bán đầu tư ngắn hạn, giãn hay vay vượt trần.
MA_THIEU_TIEN = ["CTD", "GEE", "HHS", "TAL", "VIC", "VJC"]


@pytest.fixture(scope="module")
def chay_that(mau117):
    """Chạy các mã thiếu tiền, ghi lại đầu vào, kết quả từng kỳ, lãi mất và bảng dự phóng."""
    root, proof = mau117
    ghi, mat, bang = [], [], {}
    goc = CACH["vay_truoc"]

    def mot_ky(d):
        kq = goc.mot_ky(d)
        ghi.append((d, kq))
        return kq

    def lai_mat(tt, muc, ngay):
        x = goc.lai_mat(tt, muc, ngay)
        mat.append(x)
        return x

    tinh = mo_hinh.tinh

    def lay_bang(*args):
        model = tinh(*args)
        bang[args[1]] = model
        return model

    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(CACH, "vay_truoc", Cach(mot_ky, goc.tinh_lai, goc.lich_su, lai_mat))
        mp.setattr(mo_hinh, "tinh", lay_bang)
        # VIC chạy trực tiếp: bài này kiểm nguồn tiền trên bảng cân đối dự phóng, mà cách công ty mẹ để trống bảng này.
        mp.setattr(cong_ty_me, "khai_bao", lambda ma: None)
        for ma in MA_THIEU_TIEN:
            row = tac_vu.tinh_ma((ma, NGAY, root, proof, None, None))
            if ma == "HHS":
                assert row["trang_thai"] == "thieu_fa"
                assert row["fa"] is None and row["lnst_me_du_phong"] is None and row["ta"] > 0
            else:
                assert row["trang_thai"] == "ok", ma
    return ghi, mat, bang


def test_tien_khong_am_dau_tu_khong_ve_0_lai_mat_va_thieu_von(chay_that):
    ghi, mat, bang = chay_that
    assert sorted(bang) == MA_THIEU_TIEN
    gian = 0
    for d, kq in ghi:
        tien = (d.tien_truoc_tai_tro + kq.ban_dau_tu_ngan_han + kq.giam_co_tuc + kq.gian_chi_dau_tu + kq.vay_them
                - kq.tra_ngan_han - kq.tra_dai_han)
        assert tien >= -1.0  # tiền cuối kỳ không âm (dung sai 1 đồng)
        if kq.gian_chi_dau_tu:
            gian += 1
            # Giãn không đưa chi đầu tư về 0: còn ít nhất khấu hao kỳ.
            assert -(d.chi_dau_tu_dinh_chi + kq.gian_chi_dau_tu) >= min(-d.chi_dau_tu_dinh_chi, d.khau_hao) - 1.0
            assert d.chi_dau_tu_dinh_chi + kq.gian_chi_dau_tu < 0
        no = d.vay_ngan_han_dau_ky + d.vay_dai_han_dau_ky + kq.vay_them - kq.tra_ngan_han - kq.tra_dai_han
        assert kq.no_vuot_tran == pytest.approx(max(0.0, no - kq.tran_no), abs=1.0)
    assert gian and any(kq.ban_dau_tu_ngan_han for _, kq in ghi) and any(kq.no_vuot_tran for _, kq in ghi)
    assert any(mat)  # các kỳ sau khi bán có trừ lãi


def test_bang_thieu_von_mot_dinh_nghia(chay_that):
    _, _, bang = chay_that
    for ma, model in bang.items():
        quy = [c for c in model["quarterly"]["columns"] if c.endswith(" F")]
        for ten in ("quarterly", "annual"):
            g = model[ten]
            dong = {r["line_id"]: r["values"] for r in g["rows"]}
            for i, c in enumerate(g["columns"]):
                if not c.endswith(" F") or ten == "annual" and any(q.startswith(c[:4]) for q in quy):
                    continue
                gap, cash = float(dong["funding_gap"][i]), float(dong["cash"][i])
                vuot = max(0.0, float(dong["total_debt"][i]) - float(dong["debt_cap"][i]))
                assert cash >= -1e-6, (ma, c)
                assert gap == 0.0 or gap >= 0.001, (ma, c)  # bỏ phần dưới 1 triệu đồng
                assert gap >= vuot - 0.001 if gap else vuot < 0.001, (ma, c)
                if "Q" in c and not c[:6].endswith("Q4") and gap:
                    assert gap == pytest.approx(vuot, abs=0.001)  # quý I–III không có tiền tối thiểu
