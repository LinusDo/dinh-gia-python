"""Kiểm phần nguồn tiền (vá 01) tách riêng: đủ tiền, thiếu ít, thiếu nhiều, chạm trần nợ, lượt tính lại,
cấu hình sai và ví dụ thêm cách mới trong README."""

from dataclasses import replace
from pathlib import Path
import re

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.du_phong import du_lieu, nguon_tien, tinh_ky
from acbs_dinh_gia.du_phong.du_lieu import config
from acbs_dinh_gia.du_phong.nguon_tien import CACH, DauVao, SaiCauHinh, giam_chi_roi_vay, giu_lai_lui_quy

README = Path(__file__).resolve().parents[2] / "README.md"
NGAY = "2026-12-08"

# Cuối năm, doanh thu 1.000, sàn tiền 10% nên cần giữ 100.
GOC = DauVao(
    tien_truoc_tai_tro=150.0,
    co_tuc_dinh_chi=-50.0,
    chi_dau_tu_dinh_chi=-80.0,
    tai_san_co_dinh=500.0,
    tai_san_ngoai_tien=1000.0,
    vay_ngan_han_dau_ky=100.0,
    vay_dai_han_dau_ky=100.0,
    tu_vay_ngan_han=0.0,
    tu_vay_dai_han=0.0,
    doanh_thu_nam=1000.0,
    cuoi_nam=True,
    ty_le_tien_toi_thieu=0.1,
    tran_no_tren_tai_san=0.6,
    ty_trong_vay_ngan_han=0.25,
)


def test_du_tien_tra_no_tu_vay():
    kq = giam_chi_roi_vay(replace(GOC, tu_vay_ngan_han=30.0, tu_vay_dai_han=40.0))
    assert kq.tien_toi_thieu == 100.0
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.vay_them) == (0.0, 0.0, 0.0)
    # Dư 50 so với sàn: trả hết 30 ngắn hạn tự vay trước, rồi 20 dài hạn.
    assert (kq.tra_ngan_han, kq.tra_dai_han) == (30.0, 20.0)


def test_du_tien_giua_nam_khong_tra_no():
    kq = giam_chi_roi_vay(replace(GOC, cuoi_nam=False, tu_vay_ngan_han=30.0))
    assert kq.tien_toi_thieu == 0.0
    assert (kq.tra_ngan_han, kq.tra_dai_han, kq.vay_them) == (0.0, 0.0, 0.0)


def test_thieu_it_chi_cat_co_tuc():
    kq = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=80.0))
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.vay_them) == (20.0, 0.0, 0.0)


def test_thieu_nhieu_cat_gian_roi_vay():
    kq = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=-100.0))
    # Thiếu 200: cắt hết 50 cổ tức, giãn hết 80 chi đầu tư, vay nốt 70.
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu) == (50.0, 80.0)
    assert kq.vay_them == 70.0
    assert kq.vay_ngan_han == pytest.approx(17.5)
    assert kq.vay_ngan_han + kq.vay_dai_han == kq.vay_them
    assert (kq.tra_ngan_han, kq.tra_dai_han) == (0.0, 0.0)


def test_khong_gian_qua_tai_san_co_dinh():
    kq = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=-100.0, tai_san_co_dinh=30.0))
    assert kq.gian_chi_dau_tu == 30.0
    assert kq.vay_them == 120.0


def test_cham_tran_no():
    kq = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=-100.0, tran_no_tren_tai_san=0.5,
                                  vay_ngan_han_dau_ky=250.0, vay_dai_han_dau_ky=200.0))
    # Sau khi cắt và giãn: tài sản = (1.000 - 80) + 30 = 950. Hạn mức = (0,5 × 950 - 450) / 0,5 = 50.
    assert kq.vay_them == 50.0
    assert kq.tran_no == 0.5 * (920.0 + 30.0 + 50.0)
    # Nợ sau khi vay đúng bằng trần trên tài sản đã tăng thêm khoản vay.
    assert 450.0 + kq.vay_them == kq.tran_no


def test_vuot_tran_khong_vay_them():
    # Nợ đầu kỳ 200 đã vượt 20% của tài sản 950.
    kq = giam_chi_roi_vay(replace(GOC, tien_truoc_tai_tro=-100.0, tran_no_tren_tai_san=0.2))
    assert kq.vay_them == 0.0


def test_giu_lai_lui_quy():
    ky = ["2027Q1", "2027Q2", "2027Q3", "2027Q4", "2028"]

    def cot(cash=0.0, gap=0.0, div=0.0, capex=0.0, cut=0.0, defer=0.0):
        return dict(cash=cash, funding_gap=gap, dividends_paid=div, capex=capex, dividend_cut=cut, capex_deferred=defer)

    cols = {
        "2027Q1": cot(div=-40.0),
        "2027Q2": cot(div=-30.0, cut=5.0),
        "2027Q3": cot(div=-20.0, capex=-10.0),
        "2027Q4": cot(cash=-10.0, gap=50.0),
        "2028": cot(cash=-100.0, gap=100.0),
    }
    # Quý III còn chi 30, quý II còn 30 nhưng chỉ cần thêm 20. Giữ cả phần đã cắt ở lượt đầu.
    assert giu_lai_lui_quy(ky, cols, -1.0) == [0.0, 25.0, 30.0, 0.0, 0.0]
    cols["2027Q4"]["cash"] = -1.0
    assert giu_lai_lui_quy(ky, cols, -1.0) is None


def test_cach_mac_dinh():
    # Từ 3.2.0 mặc định là vay_truoc (xem test_vay_truoc.py). Cách cũ vẫn có trong CACH.
    assert config("nonfinancial")["funding"]["method"] == "vay_truoc"
    assert CACH["cut_defer_borrow"][:2] == (giam_chi_roi_vay, giu_lai_lui_quy)


def test_tinh_lai_giu_ca_phan_gian():
    # Quý III đã cắt 5 cổ tức, giãn 7 chi đầu tư, còn chi 30 cổ tức. Quý IV tiền -10, thiếu 20.
    ky = ["2027Q3", "2027Q4"]
    cols = {
        "2027Q3": dict(cash=0.0, funding_gap=0.0, dividends_paid=-30.0, capex=0.0, dividend_cut=5.0, capex_deferred=7.0),
        "2027Q4": dict(cash=-10.0, funding_gap=20.0, dividends_paid=0.0, capex=0.0, dividend_cut=0.0, capex_deferred=0.0),
    }
    # Giữ 5 + 7 đã có và thêm 20. Bỏ phần giãn chi đầu tư sẽ ra 25.
    assert giu_lai_lui_quy(ky, cols, -1.0) == [32.0, 0.0]


def test_giu_lai_lui_quy_duoc_dung():
    # Đủ tiền nhưng lượt tính lại yêu cầu giữ 25 thì vẫn cắt 25 cổ tức.
    kq = giam_chi_roi_vay(replace(GOC, giu_lai_lui_quy=25.0))
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu, kq.vay_them) == (25.0, 0.0, 0.0)
    # Giữ quá cổ tức thì giãn nốt chi đầu tư.
    kq = giam_chi_roi_vay(replace(GOC, giu_lai_lui_quy=60.0))
    assert (kq.giam_co_tuc, kq.gian_chi_dau_tu) == (50.0, 10.0)


def _doi_cach(monkeypatch, ten):
    goc = du_lieu.config("nonfinancial")
    sua = {**goc, "funding": {**goc["funding"], "method": ten}}
    monkeypatch.setattr(tinh_ky, "config", lambda n: sua if n == "nonfinancial" else du_lieu.config(n))


def _mot_ma(ma, root):
    return tac_vu.tinh_ma((ma, NGAY, root, {}, None, None))


def test_ngan_hang_khong_doc_cach_nguon_tien(monkeypatch, mau5):
    _doi_cach(monkeypatch, "typo")
    assert _mot_ma("VCB", mau5)["fa"] == 55537.770687000004
    with pytest.raises(SaiCauHinh, match="Tên hợp lệ: cut_defer_borrow"):
        _mot_ma("HPG", mau5)


def test_ham_tinh_lai_sai_so_doi_so(monkeypatch, mau5):
    # Cách viết theo hướng dẫn cũ, hàm tính lại chỉ có hai đối số: dừng cả lô, không thành lỗi dữ liệu của mã.
    monkeypatch.setitem(CACH, "cut_defer_borrow", (giam_chi_roi_vay, lambda periods, cols: None))
    _doi_cach(monkeypatch, "cut_defer_borrow")
    with pytest.raises(SaiCauHinh, match="phải nhận 3 đối số"):
        _mot_ma("HPG", mau5)


def test_ham_lai_mat_sai_so_doi_so(monkeypatch, mau5):
    vay_truoc = nguon_tien.CACH["vay_truoc"]
    monkeypatch.setitem(CACH, "vay_truoc", vay_truoc._replace(lai_mat=lambda trang_thai, muc_nam: 0.0))
    with pytest.raises(SaiCauHinh, match="phải nhận 3 đối số"):
        _mot_ma("HPG", mau5)


def test_vi_du_cach_moi(monkeypatch, mau5):
    vi_du, = re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), re.S)
    # Chú thích đầu nguon_tien.py chép đúng ví dụ này, thụt bốn dấu cách.
    assert "\n".join("    " + d if d else "" for d in vi_du.splitlines()) in nguon_tien.__doc__
    monkeypatch.setattr(nguon_tien, "CACH", dict(CACH))
    exec(vi_du, {})
    ham, tinh_lai = nguon_tien.CACH["keep_dividend"]
    assert ham(replace(GOC, tien_truoc_tai_tro=-100.0)).giam_co_tuc == 0.0
    assert tinh_lai(["2027Q4"], {}, -1.0) is None
    _doi_cach(monkeypatch, "keep_dividend")
    row = _mot_ma("HPG", mau5)
    assert row["trang_thai"] == "ok"
