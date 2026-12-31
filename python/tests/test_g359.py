"""Đối chiếu G356 với 804 mốc review-v2 và kiểm luồng IT qua nhiều ngày, không dùng mạng."""
from collections import Counter
from datetime import date, timedelta
import csv
import gzip
import json
from pathlib import Path
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest

from acbs_dinh_gia import dich, nguon, tac_vu
from acbs_dinh_gia.__main__ import main, MAU
from acbs_dinh_gia.cau_hinh import CFG
from acbs_dinh_gia.du_phong.du_lieu import ThieuDuLieu, ThieuSoLieu
from acbs_dinh_gia.loi import dinh_gia, luat_chon_pp as luat, luong, on_dinh

NGAY = "2026-12-08"
MOC = json.loads(gzip.decompress(Path(__file__).with_name("mau").joinpath("moc-thuat-toan.json.gz").read_bytes()))
CAU_HINH = CFG["update_thuat_toan"]


def test_moc_g356():
    cfg = luat.cau_hinh(CAU_HINH)
    ls = on_dinh.lich_su()["ma"]
    assert len(MOC) == len(ls) == 117 and sum(x["khoa"] for x in ls.values()) == 24
    dem, doi = Counter(), Counter()
    for ma, cac_ngay in MOC.items():
        for ngay, x in cac_ngay.items():
            truoc, sau, ly = x["truoc"], x["sau"], x["ly_do"]
            if 5 in ly:
                dem["giu"] += 1
                assert x["ma_thieu"] == 1
                cu = dict(ngay=(date.fromisoformat(ngay) - timedelta(days=7)).isoformat(), gia_tri=sau["fa"])
                assert luat.giu_gia_tri(cu, ngay, x["gia"], True, cfg)
                assert not luat.giu_gia_tri(cu, ngay, x["gia"], False, cfg)
                continue
            if truoc["pp"] not in (1, 2) or x["pe_co_so"] is None and x["pb_co_so"] is None:
                dem["ngoai"] += 1
                assert truoc["pp"] == sau["pp"] and truoc["fa"] == pytest.approx(sau["fa"])
                continue
            # Các ngày cũ thiếu chuỗi tuần, lấy trạng thái khoá từ lý do 1 như test G356.
            khoa = ls[ma]["khoa"] if ngay == NGAY else 1 in ly
            if ngay == NGAY and sau["pp"] == 2 and x["pb_boi_so"]:
                assert khoa == (1 in ly), ma
            r = luat.mot_moc(x, cfg, khoa)
            assert r["pp"] == sau["pp"] and r["fa"] == pytest.approx(sau["fa"], rel=1e-4, abs=0.01), (ma, ngay)
            if sau["pp"] == 2 or 4 in ly:
                assert set(r["ly_do"]) - {1} == set(ly) - {1}
            if r["pp"] != truoc["pp"] or 4 in r["ly_do"]:
                doi[tuple(r["ly_do"])] += 1
            dem["khop"] += 1
    assert dem == {"khop": 434, "ngoai": 361, "giu": 9}
    assert doi == {(1,): 46, (1, 2): 16, (3,): 13, (2,): 12, (1, 3): 7, (4,): 42}


def test_cau_hinh_va_ngoai_le(monkeypatch):
    cfg = on_dinh.cau_hinh("HAH", "nonfinancial")
    assert all(luat.bat(cfg, k) for k in luat.DIEM)
    for ma in ("VIC", "MSN", "PNJ"):
        assert not on_dinh.cau_hinh(ma, "nonfinancial")
    for fam in ("real_estate", "bank", None):
        assert not on_dinh.cau_hinh("ABC", fam)
    monkeypatch.setitem(CAU_HINH, "bat", False)
    assert not on_dinh.cau_hinh("HAH", "nonfinancial")


def test_noi_quy_va_xet_dau_nam(monkeypatch):
    cfg = luat.cau_hinh(dict(CAU_HINH, loi_nhuan_lech={"bat": False}))
    s = dict(ticker="ABC", data_as_of=NGAY, luat=cfg, trang_thai={})
    monkeypatch.setattr(on_dinh, "lich_su", lambda: {})
    monkeypatch.setattr(on_dinh, "_dao_dong", lambda *_: 1.2)

    def chon(ngay, ky, pp):
        s["data_as_of"] = ngay
        return on_dinh.chon(s, {"last": ky}, pp, True)

    assert chon(NGAY, "2026Q3", "pe") == "pe"  # thiếu lịch sử
    assert chon("2027-02-10", "2026Q4", "pb") == "pb"
    assert chon("2027-05-10", "2027Q1", "pe") == "pb"
    assert chon("2027-05-11", "2027Q1", "pb") == "pb"
    ls = s["trang_thai"]["tin_hieu"]
    assert ls["doi"] == [8108, 8109] and ls["tin_hieu_cuoi"] == 1 and ls["khoa"]
    monkeypatch.setattr(on_dinh, "_dao_dong", lambda *_: 0.8)
    assert chon("2027-12-30", "2027Q3", "pe") == "pb"
    assert chon("2028-01-03", "2027Q3", "pe") == "pe"
    assert not s["trang_thai"]["tin_hieu"]["khoa"]
    assert chon(NGAY, "2026Q3", "pe") == "pe"
    assert s["trang_thai"]["tin_hieu"]["ngay"] == "2028-01-03"


def test_roe_va_khoa_con(monkeypatch):
    s = dict(ticker="HAH", data_as_of=NGAY, luat=luat.cau_hinh(CAU_HINH))
    monkeypatch.setattr(on_dinh, "_dao_dong", lambda *_: 0.5)
    monkeypatch.setattr(on_dinh, "_roe", lambda *_: (0.09, 0.12))
    model = {"last": "2026Q3"}
    assert on_dinh.chon(s, model, "pe", True) == "pb" and s["ly_do"] == [1, 2]
    s["luat"]["doi_nhieu"]["bat"] = False
    assert on_dinh.chon(s, model, "pe", True) == "pb" and s["ly_do"] == [2]
    assert on_dinh.chon(s, model, "pe", False) == "pe"
    monkeypatch.setattr(on_dinh, "_roe", lambda *_: (0.12, 0.12))
    assert on_dinh.chon(s, model, "pe", True) == "pe"
    monkeypatch.setattr(on_dinh, "_roe", lambda *_: (0.18, 0.12))
    assert on_dinh.chon(s, model, "pe", True) == "pb" and s["ly_do"] == [3]
    s["luat"]["loi_nhuan_lech"]["bat"] = False
    assert on_dinh.chon(s, model, "pe", True) == "pe"


def test_so_do_hah_tu_bctc(tmp_path):
    with ZipFile(MAU / "dau_vao.zip") as z:
        z.extractall(tmp_path, [n for n in z.namelist() if n.startswith("HAH/")])
    s = dict(ticker="HAH", data_as_of=NGAY, bundle_dir=tmp_path / "HAH/bundle", qm=tmp_path / "HAH/qm")
    cfg = luat.cau_hinh(CAU_HINH)
    moc = MOC["HAH"][NGAY]
    q = moc["quy"]
    assert on_dinh._dao_dong(s, q, cfg) == pytest.approx(moc["ti_dao_dong"], abs=0.005)
    assert on_dinh._roe(s, q, cfg) == pytest.approx((moc["roe"], moc["roe_tb"]), abs=1e-4)
    assert on_dinh._roe(s, q + 1, cfg) == (None, None)


def test_thuong_pe():
    pv = dict(p10=5, p25=7, p50=10, p75=13, today=12)
    cfg = luat.cau_hinh(CAU_HINH)

    def boi(g, moc=8, roe=0.2):
        fc = dict(roe={"2026F": roe}, eps_forward_growth=g)
        return dinh_gia.boi_so("pe", pv, moc, fc, {}, 0.12, "2026", cfg)

    assert [boi(g) for g in (0.1, 0.15, 0.2, 0.3)] == [8, 8.5, 9, 10]
    assert boi(0.2, 14) == 12 and boi(0.2, 4) == 5 and boi(0.2, roe=0.1) == 8
    cfg["thuong_pe"]["bat"] = False
    assert [boi(g) for g in (0.1999, 0.2)] == [8, 10]


def _snap():
    return dict(ticker="HAH", data_as_of=NGAY, price=100, market={"shares_outstanding": 1000},
                org={"com_type_code": "CT", "icb_code": "2777"}, luat=luat.cau_hinh(CAU_HINH))


def test_giu_dung_han_va_khoang():
    s = _snap()
    on_dinh.ghi_nhan(s, "pb", 120)
    assert on_dinh.giu(s) is None
    s["data_as_of"] = "2027-01-05"
    for price in (40, 600):
        s["price"] = price
        assert on_dinh.giu(s) == 120 and s["phuong_phap"] == "pb"
    for price in (39, 601, None):
        s["price"] = price
        assert on_dinh.giu(s) is None
    s["price"] = 100
    s["market"]["shares_outstanding"] = 1200
    assert on_dinh.giu(s) is None
    s["market"]["shares_outstanding"] = 1000
    s["luat"]["giu_gia_tri"]["bat"] = False
    assert on_dinh.giu(s) is None
    s["luat"]["giu_gia_tri"]["bat"] = True
    s["data_as_of"] = "2027-01-06"
    assert on_dinh.giu(s) is None
    assert s["trang_thai"]["du_phong"]["ngay"] == NGAY


def test_chi_giu_khi_thieu(monkeypatch):
    s = _snap()
    on_dinh.ghi_nhan(s, "pe", 110)
    s["data_as_of"] = "2026-12-09"
    monkeypatch.setattr(luong.fa_thay_the, "thay_the", lambda *_: 80)

    def loi(*args):
        raise error

    monkeypatch.setattr(luong.mo_hinh, "forecast", loi)
    error = ThieuDuLieu("Số dư âm hoặc lệch bảng cân đối")
    assert luong.co_ban(s, None) == (80, None)
    error = ThieuSoLieu("Thiếu năm gốc")
    assert luong.co_ban(s, None) == (110, None)


def test_ngoai_khoang_quay_lai_goc_khong_giu(monkeypatch):
    s = _snap()
    on_dinh.ghi_nhan(s, "pb", 110)
    s["data_as_of"] = "2026-12-09"
    pv = {"pe": dict(p10=4, p50=10, p75=12), "pb": dict(p10=1, p50=2, p75=3)}
    co_so = {"pe": 12, "pb": 200}
    fc = {"eps_forward": 12}
    model = dict(family="nonfinancial", last="2026Q3", loss=False)
    monkeypatch.setattr(on_dinh, "_dao_dong", lambda *_: 1.5)
    monkeypatch.setattr(on_dinh, "_roe", lambda *_: (None, None))
    monkeypatch.setattr(dinh_gia.co_phieu, "inputs", lambda *_: (fc, pv, co_so, {}))
    monkeypatch.setattr(dinh_gia, "tang_truong", lambda *_: 0)
    monkeypatch.setattr(dinh_gia.fa_thay_the, "thay_the", lambda *_: 80)
    co_so["pe"] = 40
    assert dinh_gia.dinh_gia(s, (), model) == 80
    assert s["trang_thai"]["du_phong"]["ngay"] == NGAY
    co_so["pe"] = 12
    assert dinh_gia.dinh_gia(s, (), model) == 120
    assert s["trang_thai"]["du_phong"]["pp"] == "pe"


def test_chay_nhieu_ngay_song_song(tmp_path, monkeypatch):
    root, out, tep = tmp_path / "vao", tmp_path / "ra", tmp_path / "so.json"
    with ZipFile(MAU / "dau_vao.zip") as z:
        z.extractall(root, [n for n in z.namelist() if n.startswith(("HAH/", "BMP/"))])
    args = ["chay", "--nguon", "csv", "--thu-muc-nguon", str(root), "--dich", "csv",
            "--thu-muc-dich", str(out), "--trang-thai", str(tep), "--ngay"]
    assert main([*args, NGAY, "--song-song", "2"]) == 0
    cu = tep.read_bytes()
    so = json.loads(cu)
    assert set(so) == {"BMP", "HAH"}
    assert so["HAH"]["du_phong"]["pp"] == "pb" and so["HAH"]["du_phong"]["gia_tri"] == 65987.341875
    assert so["BMP"]["du_phong"]["pp"] == "pe" and so["BMP"]["du_phong"]["gia_tri"] == 150605.76233675
    monkeypatch.setitem(CAU_HINH, "bat", False)
    assert main([*args, NGAY, "--ma", "HAH"]) == 0
    assert "50823.377696" in (out / "ket_qua.csv").read_text() and tep.read_bytes() == cu
    monkeypatch.setitem(CAU_HINH, "bat", True)
    for ma, k in (("HAH", "bs"), ("BMP", "is")):
        (root / ma / "qm/data" / f"{ma.lower()}_{k}.csv").unlink()
        for name in ("meta.json", "qm/data/fetch.json", "bundle/market_snapshot.json"):
            p = root / ma / name
            p.write_text(p.read_text().replace(NGAY, "2027-01-05"))
    assert main([*args, "2027-01-05"]) == 0
    with (out / "ket_qua.csv").open() as f:
        for row in csv.DictReader(f):
            assert float(row["fa"]) == so[row["ma"]]["du_phong"]["gia_tri"]
            assert row["trang_thai"] == "thieu_du_phong" and not row["lnst_me_du_phong"]
    assert tep.read_bytes() == cu


def test_bigquery_gia_chi_ghi_so_sau_khi_xuat(tmp_path, monkeypatch, mau5):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(tac_vu, "client", MagicMock())
    monkeypatch.setattr(nguon, "phien_ban_bang", lambda *_: {})
    monkeypatch.setattr(nguon, "tu_fiin", lambda tmp, ma, day, query: nguon.tu_tep(mau5 / ma, tmp, ma, day))
    monkeypatch.setattr(luong.mo_hinh, "_fetch", lambda *_: None)
    ghi = MagicMock(side_effect=OSError("Lỗi ghi bảng đích"))
    monkeypatch.setattr(dich, "ghi_bigquery", ghi)
    args = ["chay", "--ngay", NGAY, "--ma", "HPG", "--bang-dich", "demo.ds"]
    tep = tmp_path / ".acbs_dinh_gia/demo.ds.json"
    with pytest.raises(OSError):
        main(args)
    assert not tep.exists()
    ghi.side_effect = None
    assert main(args) == 0
    row, = ghi.call_args.args[-1]
    assert list(row) == list(dich.COT)
    assert json.loads(tep.read_bytes())["HPG"]["du_phong"]["gia_tri"] == row["fa"] == 31895.458953750003
