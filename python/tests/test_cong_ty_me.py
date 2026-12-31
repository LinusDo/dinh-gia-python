"""Cách công ty mẹ (G349): VIC, MSN cộng mô hình công ty con và phần còn lại, theo L1 v2.7.8 và G338, G338B của nền tảng."""

import json
import logging
import math
import shutil
from zipfile import ZipFile

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.__main__ import MAU
from acbs_dinh_gia.du_phong import cong_ty_me, dem, forecast, grid, tinh_bang
from acbs_dinh_gia.du_phong.du_lieu import config
from acbs_dinh_gia.loi import co_phieu, lich, mo_hinh

NGAY = "2026-12-08"
NAM = 5
ME = {"VIC": "real_estate", "MSN": "nonfinancial"}


@pytest.fixture(scope="module")
def mau(tmp_path_factory):
    """Mẫu 117 mã đã giải nén và thư mục BCTC đã cắt theo ngày của VIC, MSN (gồm cả công ty con)."""
    root = tmp_path_factory.mktemp("mau117_me")
    with ZipFile(MAU / "dau_vao.zip") as z:
        z.extractall(root)
    for ma in ME:
        lich.cat(root / ma / "qm" / "data", NGAY)
    return root


@pytest.fixture(scope="module")
def ket_qua(mau):
    """(bảng trực tiếp, bảng công ty mẹ, khối thông tin, bảng công ty con) của VIC, MSN."""
    out = {}
    for ma, nhom in ME.items():
        folder = mau / ma / "qm" / "data"
        truc_tiep = tinh_bang(folder, ma, nhom, NAM, None)
        b = tinh_bang(folder, ma, nhom, NAM, None)
        con = {}

        def ghi(f, m, n, y, p, _con=con):
            _con[m] = tinh_bang(f, m, n, y, p)
            return _con[m]

        me = cong_ty_me.ap_dung(b, folder, NAM, ghi)
        out[ma] = truc_tiep, b, me, con
    return out


def _du_phong(df):
    return [c for c in df.columns if c.endswith(" F")]


def test_khai_bao():
    assert set(cong_ty_me.cong_ty_con("VIC")) == {"VHM", "VPL", "VEF", "VNB"}
    assert cong_ty_me.cong_ty_con("MSN") == {"MCH": "nonfinancial", "MML": "nonfinancial", "MSR": "nonfinancial"}
    # GEX khai báo nhưng tắt: không cộng, không lấy BCTC công ty con.
    assert "GEX" in config("holdings")["holdings"] and cong_ty_me.khai_bao("GEX") is None
    assert cong_ty_me.cong_ty_con("GEX") == {} and cong_ty_me.cong_ty_con("HPG") == {}
    assert cong_ty_me.khai_bao("VIC").con[0] == cong_ty_me.CongTyCon("VHM", "real_estate", 0.7168, "2026-12-03", "owner")


def test_ap_dung_va_chot_chan(ket_qua):
    for ma, (_, b, me, con) in ket_qua.items():
        assert me["ap_dung"] and list(con) == [s.ma for s in cong_ty_me.khai_bao(ma).con]
        assert b.publishable is False
    # VEF vỡ từ 2029 (LNST mẹ dự phóng vượt 5 lần quy mô lịch sử lớn nhất): từ năm đó mọi dòng để trống.
    _, b, me, con = ket_qua["VIC"]
    assert (me["cat_tu"], me["vo"]) == ("2029", "VEF")
    a = con["VEF"].annual
    thuc = [c for c in a.columns if c.endswith(" A") and "T" not in c]
    quy_mo = a.loc[["net_revenue", "pbt", "npat_parent"], thuc].abs().max().max()
    assert abs(a.loc["npat_parent", "2029 F"]) > 5 * quy_mo >= abs(a.loc["npat_parent", "2028 F"])
    assert b.annual[["2029 F", "2030 F"]].isna().all().all()
    assert b.annual.loc["npat_parent", ["2026 F", "2027 F", "2028 F"]].notna().all()
    assert ket_qua["MSN"][2]["cat_tu"] is None and ket_qua["MSN"][1].annual.loc["npat_parent", _du_phong(b.annual)].notna().all()


def test_tong_cac_phan_bang_hop_nhat(ket_qua):
    """LNST mẹ dự phóng năm không có quý = Σ tỷ lệ × LNST mẹ công ty con + 4 × bình quân phần còn lại; mẹ + KKS = LNST."""
    for ma, (_, b, _, con) in ket_qua.items():
        spec = cong_ty_me.khai_bao(ma)
        lines = [k for k, v in b.h.lines.items() if v[0] == "IS"]
        cua_so = b.h.periods_by("Q")[-spec.so_quy:]
        R = b.h.history("Q", cua_so, lines).astype(float)
        for s in spec.con:
            sh = con[s.ma].h.history("Q", cua_so, lines).fillna(0.0)
            for ln in lines:
                R.loc[ln] -= cong_ty_me.phan_cua_con(ln, sh.loc[ln], sh.loc["npat_parent"], s.ty_le)
        nam = "2028 F"
        ky_vong = sum(s.ty_le * con[s.ma].annual.loc["npat_parent", nam] for s in spec.con) + 4 * R.loc["npat_parent"].mean()
        assert math.isclose(b.annual.loc["npat_parent", nam], ky_vong, rel_tol=1e-12)
        for c in _du_phong(b.annual) + _du_phong(b.quarterly):
            t = b.annual if c in b.annual.columns else b.quarterly
            if t[c].notna().any():
                assert math.isclose(t.loc["npat_parent", c] + t.loc["npat_minority", c], t.loc["npat", c],
                                    rel_tol=1e-9, abs_tol=1.0)


def test_chi_co_ket_qua_kinh_doanh(ket_qua):
    """Kỳ dự phóng: dòng ngoài kết quả kinh doanh để trống; kỳ thực tế giữ nguyên lượt trực tiếp."""
    for ma, (truc_tiep, b, _, _) in ket_qua.items():
        for ten in ("annual", "quarterly"):
            moi, cu = getattr(b, ten), getattr(truc_tiep, ten)
            ngoai = [k for k, v in b.h.lines.items() if v[0] != "IS" and k in moi.index]
            assert moi.loc[ngoai, _du_phong(moi)].isna().all().all()
            thuc = [c for c in moi.columns if c.endswith(" A")]
            assert moi[thuc].equals(cu[thuc]) and list(moi.columns) == list(cu.columns)


def _bo_vnb(mau, tmp_path):
    folder = tmp_path / "data"
    shutil.copytree(mau / "VIC" / "qm" / "data", folder)
    for p in folder.glob("vnb_*.csv"):
        p.unlink()
    return folder


def test_thieu_bctc_cong_ty_con_lui_ve(mau, tmp_path, ket_qua):
    folder = _bo_vnb(mau, tmp_path)
    model = forecast(folder, "VIC", "real_estate", NAM, None)
    assert model["cong_ty_me"]["ap_dung"] is False and "VNB" in model["cong_ty_me"]["ly_do"]
    truc_tiep = ket_qua["VIC"][0]
    assert model["annual"] == grid(truc_tiep.h, truc_tiep.annual) and model["quarterly"] == grid(truc_tiep.h, truc_tiep.quarterly)


def test_lui_ve_ghi_log(mau, tmp_path, monkeypatch, caplog):
    snap = dict(ticker="VIC", data_as_of=NGAY, qm=tmp_path, basis=dict(million=1.0), proof=None)
    shutil.copytree(_bo_vnb(mau, tmp_path / "x"), tmp_path / "data")
    monkeypatch.setattr(mo_hinh, "chinh_sach", lambda *a: None)
    with caplog.at_level(logging.INFO, logger="acbs_dinh_gia"):
        mo_hinh.forecast(snap, None, "real_estate")
    assert any(r.levelno == logging.WARNING and "Công ty mẹ VIC: lùi về dự phóng trực tiếp" in r.getMessage()
               and "VNB" in r.getMessage() for r in caplog.records)


def test_vo_som_lui_ve(mau, monkeypatch):
    # Công ty con vỡ ngay trong hai năm dự phóng đầu thì lùi về cách trực tiếp.
    monkeypatch.setitem(config("holdings"), "vo", 1e-9)
    model = forecast(mau / "MSN" / "qm" / "data", "MSN", "nonfinancial", NAM, None)
    assert model["cong_ty_me"]["ap_dung"] is False and "LNST bất thường năm 2026" in model["cong_ty_me"]["ly_do"]


def test_tat_khoa_y_het_truc_tiep(mau, monkeypatch, ket_qua):
    monkeypatch.setitem(config("holdings")["holdings"]["MSN"], "bat", False)
    model = forecast(mau / "MSN" / "qm" / "data", "MSN", "nonfinancial", NAM, None)
    truc_tiep = ket_qua["MSN"][0]
    assert "cong_ty_me" not in model and model["publishable"] == truc_tiep.publishable
    assert model["annual"] == grid(truc_tiep.h, truc_tiep.annual)
    assert cong_ty_me.cong_ty_con("MSN") == {}


def test_dem_bam_ca_cong_ty_con(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dem, "forecast", lambda *a: calls.append(a) or {"n": len(calls)})
    for ten in ("vic_is.csv", "vnb_is.csv", "abc_is.csv"):
        (tmp_path / ten).write_text("a")
    cache = tmp_path / "dem"
    assert dem.tinh(tmp_path, "VIC", "real_estate", NAM, None, cache) == {"n": 1}
    assert dem.tinh(tmp_path, "VIC", "real_estate", NAM, None, cache) == {"n": 1}
    (tmp_path / "vnb_is.csv").write_text("b")
    assert dem.tinh(tmp_path, "VIC", "real_estate", NAM, None, cache) == {"n": 2}
    assert dem.tinh(tmp_path, "ABC", "nonfinancial", NAM, None, cache) == {"n": 3}
    (tmp_path / "vnb_is.csv").write_text("c")  # BCTC công ty con không ảnh hưởng mã khác
    assert dem.tinh(tmp_path, "ABC", "nonfinancial", NAM, None, cache) == {"n": 3}


def test_bigquery_lay_ca_cong_ty_con(tmp_path, monkeypatch):
    lay = []
    monkeypatch.setattr(mo_hinh, "_fetch", lambda q, ma, contract, day, path: lay.append((ma, "CASH_FLOW" in contract)))
    monkeypatch.setattr(lich, "cat", lambda *a: None)
    for ma, kq in (("MSN", ["MSN", "MCH", "MML", "MSR"]), ("VIC", ["VIC", "VHM", "VPL", "VEF", "VNB"]),
                   ("GEX", ["GEX"]), ("HPG", ["HPG"])):
        lay.clear()
        mo_hinh.dataset(dict(ticker=ma, data_as_of=NGAY, qm=tmp_path / ma), object(), "nonfinancial")
        assert [m for m, _ in lay] == kq


def _chay(mau, ma, monkeypatch, cach):
    monkeypatch.setitem(config("holdings"), "bvps_12t", cach)
    ghi = {}
    goc_book, goc_inputs = co_phieu.book, co_phieu.inputs

    def book(snap, model):
        ghi["books"] = goc_book(snap, model)
        return ghi["books"]

    def inputs(snap, model, books):
        ghi["inputs"] = goc_inputs(snap, model, books)
        return ghi["inputs"]

    monkeypatch.setattr(co_phieu, "book", book)
    monkeypatch.setattr(co_phieu, "inputs", inputs)
    proof = json.loads((mau / "xac_minh.json").read_bytes())
    return tac_vu.tinh_ma((ma, NGAY, mau, proof, None, None)), ghi


@pytest.mark.parametrize("cach", ["cong_lai_giu_lai", "hien_tai"])
def test_fa_bvps_12_thang_toi(mau, monkeypatch, cach):
    row, ghi = _chay(mau, "MSN", monkeypatch, cach)
    years, _, _, bvps = ghi["books"]
    co_so = ghi["inputs"][2]
    b0 = bvps[years[0]]
    assert set(bvps.values()) == {b0} and str(b0) == "29942.34"  # vốn chủ mẹ cuối 2026Q3 / số cổ phiếu
    if cach == "cong_lai_giu_lai":
        # BVPS 12 tháng tới = BVPS hiện tại + EPS 12 tháng tới − cổ tức tiền (MSN: 0).
        assert co_so["pb"] == b0 + co_so["pe"] - 0
        assert row["fa"] == pytest.approx(132413.4769265, abs=1e-6)
    else:
        assert co_so["pb"] == b0
        assert row["fa"] < 110000


def test_fa_vic_giu_nhanh_hien_nay(mau):
    proof = json.loads((mau / "xac_minh.json").read_bytes())
    row = tac_vu.tinh_ma(("VIC", NGAY, mau, proof, None, None))
    assert row["fa"] == 54321.23 and row["lnst_me_du_phong"] == pytest.approx(38026.344299, abs=1e-6)


def test_cau_hinh_sai(monkeypatch):
    monkeypatch.setitem(config("holdings"), "bvps_12t", "khac")
    with pytest.raises(ValueError, match="bvps_12t"):
        cong_ty_me.cau_hinh()
    monkeypatch.setitem(config("holdings"), "bvps_12t", "hien_tai")
    monkeypatch.setitem(config("holdings")["holdings"]["MSN"]["subsidiaries"][0], "share", 1.2)
    with pytest.raises(ValueError, match="tỷ lệ sở hữu"):
        cong_ty_me.khai_bao("MSN")
