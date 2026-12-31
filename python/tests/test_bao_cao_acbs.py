"""Số dự phóng của báo cáo ACBS: khớp năm dòng đã nhập, không nhìn trước, tự hết hạn, báo cáo mới thay cũ, nhập sai thì dừng."""
from copy import deepcopy
from datetime import date, timedelta
import logging

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.du_phong import bao_cao_acbs as bc, forecast
from acbs_dinh_gia.du_phong.du_lieu import config
from acbs_dinh_gia.du_phong.nguon_tien import SaiCauHinh

BON_MA = ("MBB", "TCB", "VIB", "VPB")
NGAY = "2026-12-08"
NAM_DONG = dict(tin_dung=20, nim=4, cir=30, du_phong=5000, thu_dich_vu=3000)


def bang_nam(doc):
    return {r["line_id"]: {c: None if v is None else float(v) for c, v in zip(doc["annual"]["columns"], r["values"])}
            for r in doc["annual"]["rows"]}


def chay(mau117, ma, so_acbs):
    return forecast(mau117 / ma / "qm/data", ma, "bank", 5, None, so_acbs)


def cau_hinh(*bao_cao):
    return dict(bat=True, han_ngay=365, bao_cao={"ABC": [
        dict(ngay=ngay, nguon="Báo cáo ABC", du_phong={nam: dict(so) for nam, so in du_phong.items()}) for ngay, du_phong in bao_cao]})


def test_tep_dong_kem_hop_le():
    c = bc.kiem_cau_hinh(config("bao_cao_acbs"))
    assert c["bat"] is True and tuple(sorted(c["bao_cao"])) == BON_MA
    for cac in c["bao_cao"].values():
        for b in cac:
            assert b["url"].startswith("https://acbs.com.vn/") and set(b["du_phong"]) == {"2026", "2027"}


@pytest.mark.parametrize("ma", BON_MA)
def test_du_phong_khop_nam_dong_da_nhap(ma, mau117):
    nhap = bc.con_han(ma, NGAY)
    doc = chay(mau117, ma, nhap)
    assert doc["so_acbs"] == {y: so["ngay"] for y, so in nhap.items()}
    b = bang_nam(doc)
    for y, truoc in (("2026", "2025 A"), ("2027", "2026 F")):
        so, c = nhap[y], f"{y} F"
        sinh_lai = sum((b[k][c] or 0) + (b[k][truoc] or 0) for k in bc.TAI_SAN_SINH_LAI) / 2
        assert (b["gross_loans"][c] / b["gross_loans"][truoc] - 1) * 100 == pytest.approx(so["tin_dung"], abs=1e-4)
        assert -b["opex"][c] / b["toi"][c] * 100 == pytest.approx(so["cir"], abs=1e-3)
        assert b["nii"][c] / sinh_lai * 100 == pytest.approx(so["nim"], abs=0.005)
        assert -b["provision_expense"][c] == pytest.approx(so["du_phong"], rel=0.001)
        assert b["net_fee_income"][c] == pytest.approx(so["thu_dich_vu"], rel=0.001)


def test_lnst_va_fa_vpb(mau117, monkeypatch, caplog):
    caplog.set_level(logging.INFO, "acbs_dinh_gia")
    task = ("VPB", NGAY, mau117, {}, None, None)
    moi = tac_vu.tinh_ma(task)
    assert "Số báo cáo ACBS VPB: dùng cho 2026 (báo cáo 2026-10-21), 2027 (báo cáo 2026-10-21)" in caplog.text
    monkeypatch.setitem(config("bao_cao_acbs"), "bat", False)
    cu = tac_vu.tinh_ma(task)
    assert round(moi["lnst_me_du_phong"]) == 41137 and moi["lnst_me_du_phong"] > 1.2 * cu["lnst_me_du_phong"]
    assert moi["fa"] > cu["fa"] and moi["ta"] == cu["ta"]


def test_chi_ngan_hang_co_bao_cao(mau117):
    # STB có báo cáo ACBS nhưng không nhập: dự phóng theo L1.
    assert bc.con_han("STB", NGAY) == bc.con_han("VCB", NGAY) == {}
    assert "so_acbs" not in chay(mau117, "STB", None)


def test_khong_nhin_truoc_va_tu_het_han(caplog):
    ngay = date(2026, 10, 21)
    assert bc.con_han("VPB", (ngay - timedelta(1)).isoformat()) == {}
    assert set(bc.con_han("VPB", ngay.isoformat())) == {"2026", "2027"}
    assert set(bc.con_han("VPB", (ngay + timedelta(365)).isoformat())) == {"2026", "2027"}
    assert not caplog.records
    assert bc.con_han("VPB", (ngay + timedelta(366)).isoformat()) == {}
    assert "báo cáo 2026-10-21 đã quá 365 ngày, dùng số L1" in caplog.text


def test_bao_cao_moi_thay_bao_cao_cu():
    moi = dict(NAM_DONG, nim=3.5)
    # Thứ tự trong tệp không quan trọng. Năm báo cáo mới không nêu thì giữ báo cáo cũ còn hạn.
    c = bc.kiem_cau_hinh(cau_hinh(("2027-02-01", {"2027": moi, "2028": moi}), ("2026-10-21", {"2026": NAM_DONG, "2027": NAM_DONG})))
    assert {y: (so["nim"], so["ngay"]) for y, so in bc.con_han("ABC", "2027-01-31", c).items()} == {
        "2026": (4, "2026-10-21"), "2027": (4, "2026-10-21")}
    assert {y: (so["nim"], so["ngay"]) for y, so in bc.con_han("ABC", "2027-02-01", c).items()} == {
        "2026": (4, "2026-10-21"), "2027": (3.5, "2027-02-01"), "2028": (3.5, "2027-02-01")}
    assert bc.con_han("ABC", "2027-02-01", dict(c, bat=False)) == {}


def test_nam_da_du_so_thi_thoi():
    def cam(gia_dinh):
        raise AssertionError("Không được chạy lại")

    nhap = {"2026": dict(NAM_DONG, ngay="2026-10-21")}
    for cac_nam in (["2027", "2028"], ["2026", "2027"]):
        assert bc.ap_dung(nhap, "2026Q4", {"loan_growth": dict.fromkeys(cac_nam, 0.15)}, cam) == (None, [])


def test_nam_sau_bao_cao_nhat_dan_ve_mac_dinh():
    # Ngân hàng giữ mức của báo cáo một năm rồi nhạt dần trong bốn năm: trọng số 1; 0,75; 0,5.
    mac_dinh = {"cir": dict.fromkeys(["2026", "2027", "2028", "2029", "2030"], 0.4)}
    gia_dinh = {"cir": {"2026": 0.3, "2027": 0.2}}
    bc._noi_nam_sau(gia_dinh, mac_dinh)
    assert gia_dinh == {"cir": {"2026": 0.3, "2027": 0.2, "2028": 0.2, "2029": 0.25, "2030": 0.3}}
    # Báo cáo chỉ nêu 2027 thì không điền ngược 2026.
    gia_dinh = {"cir": {"2027": 0.2}}
    bc._noi_nam_sau(gia_dinh, mac_dinh)
    assert sorted(gia_dinh["cir"]) == ["2027", "2028", "2029", "2030"]


@pytest.mark.parametrize("thieu", [None, float("nan")])
def test_nam_sau_thieu_mac_dinh_thi_bo_qua(thieu):
    gia_dinh = {"cir": {"2027": 0.2}}
    bc._noi_nam_sau(gia_dinh, {"cir": {"2026": 0.4, "2027": 0.4, "2028": thieu, "2029": 0.4}})
    assert gia_dinh == {"cir": {"2027": 0.2, "2029": 0.25}}


def test_vpb_2028_khong_gay_va_giu_2026_2027(mau117, monkeypatch):
    nhap = bc.con_han("VPB", NGAY)
    moi = chay(mau117, "VPB", nhap)
    monkeypatch.setattr(bc, "_noi_nam_sau", lambda *a: None)
    cu = chay(mau117, "VPB", nhap)
    a, b = bang_nam(cu), bang_nam(moi)
    assert moi["quarterly"] == cu["quarterly"]
    assert all(a[k][c] == b[k][c] for k in a for c in cu["annual"]["columns"] if c not in ("2028 F", "2029 F", "2030 F"))
    # Không nối thì 2028 còn một phần ba 2027.
    lnst_cu, lnst_moi = a["npat_parent"], b["npat_parent"]
    assert lnst_cu["2028 F"] < 0.4 * lnst_cu["2027 F"]
    assert lnst_moi["2027 F"] < lnst_moi["2028 F"] < 1.2 * lnst_moi["2027 F"]
    assert (b["gross_loans"]["2028 F"] / b["gross_loans"]["2027 F"] - 1) * 100 == pytest.approx(34.6, abs=1e-4)


def test_quy_doi_loi_thi_lui_ve_l1(mau117, caplog, monkeypatch):
    goc = chay(mau117, "VPB", None)

    def hong(*a):
        raise ZeroDivisionError("tài sản sinh lãi bằng 0")

    monkeypatch.setattr(bc, "_tu_ket_qua", hong)
    assert chay(mau117, "VPB", bc.con_han("VPB", NGAY)) == goc
    assert "Số báo cáo ACBS VPB: lùi về L1 vì ZeroDivisionError" in caplog.text


@pytest.mark.parametrize("sua, loi", [
    (lambda b: b["du_phong"]["2027"].pop("nim"), "năm 2027: cần đúng năm dòng"),
    (lambda b: b["du_phong"]["2027"].update(eps=1), "thừa ['eps']"),
    (lambda b: b["du_phong"]["2027"].update(cir="30"), "cir phải là số"),
    (lambda b: b["du_phong"]["2027"].update(cir=float("nan")), "cir phải là số"),
    (lambda b: b["du_phong"]["2027"].update(nim=0.04), "nim ngoài khoảng hợp lý"),
    (lambda b: b["du_phong"]["2027"].update(du_phong=-5000), "du_phong ngoài khoảng hợp lý"),
    (lambda b: b["du_phong"].update({"2025": dict(NAM_DONG)}), "năm 2025: năm dự phóng không hợp lệ"),
    (lambda b: b.update(ngay="21/10/2026"), "thiếu hoặc sai ngày"),
    (lambda b: b.update(nguon=""), "thiếu nguon"),
])
def test_nhap_sai_thi_dung_ca_lo(sua, loi):
    c = cau_hinh(("2026-10-21", {"2027": NAM_DONG}))
    assert bc.kiem_cau_hinh(deepcopy(c)) == c
    sua(c["bao_cao"]["ABC"][0])
    with pytest.raises(SaiCauHinh) as e:
        bc.kiem_cau_hinh(c)
    assert loi in str(e.value) and "ABC" in str(e.value)
