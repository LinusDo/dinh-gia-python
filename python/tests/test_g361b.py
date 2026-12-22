"""Kiểm tra beta bình quân của trần P/B từ FIIN và từ bản lưu."""
import json
import shutil

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.cau_hinh import CFG
from acbs_dinh_gia.loi import dinh_gia, fiin

NGAY = ["2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02",
        "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"]
BETA = [0.825162660, 0.738290015, 0.818640150, 0.940776366, 0.911003977,
        0.825242151, 0.741513958, 0.827238828, 0.952672445]
PHIEN = [dict(d=d, RTD35=b, RTD21=12, RTD25=1.5) for d, b in zip(NGAY, BETA)]


def test_fiin_va_dich_ngay_nam_phien(tmp_path):
    tran = []
    moc = dict(p10=2.1469, p25=2.4, p50=2.8189, p75=3.1, p90=3.3367)
    ramp = dict(roe_12t_toi=0.1698, trong_so_noi_tai=0.25)
    data = dict(ratio_ttm_daily=PHIEN[::-1], metric_daily=[])
    for i in range(4, 9):
        fiin.thi_truong(lambda sql: [], "VCB", "VCB", data, tmp_path, NGAY[i], {})
        market = json.loads((tmp_path / "market_snapshot.json").read_text())
        assert market["beta_2y"] == BETA[i] and market["beta_2y_5p_n"] == 5
        assert market["beta_2y_5p"] == pytest.approx(sum(BETA[i-4:i+1]) / 5)
        snap = dict(market=market, ticker="VCB", data_as_of=NGAY[i], bundle_dir=tmp_path)
        ke = round(0.0395 + 0.0813 * BETA[i], 4)
        pb = dinh_gia.ngan_hang("pb", moc, moc["p50"], False, ramp, ke, False, "VCB", snap)
        tran.append(round(pb, 4))
        del market["beta_2y_5p"], market["beta_2y_5p_n"]
        assert pb == 0.1698 / dinh_gia.chi_phi_tran_pb(snap)
    assert max(tran) / min(tran) - 1 <= 0.02 and tran[-1] == 1.5621


def test_chuoi_thieu_va_trung_ngay():
    rows = PHIEN[:5] + [PHIEN[3], dict(d=NGAY[5], RTD35=None), dict(d=NGAY[6], RTD35="nan"),
                        dict(d=NGAY[7], ticker="BID", RTD35=2), PHIEN[8]]
    assert fiin.beta_5p(rows, "VCB", NGAY[7]) == dict(beta_2y_5p=sum(BETA[:5]) / 5, beta_2y_5p_n=5)
    assert fiin.beta_5p(rows, "VCB", NGAY[1]) == dict(beta_2y_5p=sum(BETA[:2]) / 2, beta_2y_5p_n=2)
    assert fiin.beta_5p([], "VCB", NGAY[-1]) == dict(beta_2y_5p=None, beta_2y_5p_n=0)


def test_ban_luu_0812_va_co_du_phong(tmp_path, mau5, caplog, monkeypatch):
    root = shutil.copytree(mau5 / "VCB", tmp_path / "VCB") / "bundle"
    # Mẫu đã có beta 5 phiên. Bỏ đi để kiểm đường dự phòng khi bản lưu thiếu chuỗi.
    tep = root / "market_snapshot.json"
    market = json.loads(tep.read_text())
    assert market.pop("beta_2y_5p_n") == 5 and market.pop("beta_2y_5p") == pytest.approx(sum(BETA[4:]) / 5)
    tep.write_text(json.dumps(market))
    task = ("VCB", NGAY[-1], tmp_path, {}, None, None)
    cu = tac_vu.tinh_ma(task)
    assert "BETA_TRAN_PB_1P" in caplog.text and cu["fa"] == 1.4513 * 35621.575
    caplog.clear()
    fiin.write_csv(root / "valuation_daily.csv", ["d", "RTD35"], PHIEN[::-1], digits=9)
    moi = tac_vu.tinh_ma(task)
    assert "BETA_TRAN_PB_1P" not in caplog.text and moi == dict(cu, fa=1.5621 * 35621.575)
    monkeypatch.setitem(CFG["update_thuat_toan"]["ngan_hang_tran_roe"], "bat", False)
    assert tac_vu.tinh_ma(task) == dict(cu, fa=2.6509 * 35621.575)


def test_khong_tu_dien_va_khong_doi_phan_tron(tmp_path, caplog):
    snap = dict(ticker="VCB", data_as_of=NGAY[-1], bundle_dir=tmp_path, market={})
    assert dinh_gia.chi_phi_tran_pb(snap) is None and "THIEU_BETA_TRAN_PB" in caplog.text
    snap["market"] = fiin.beta_5p(PHIEN, "VCB", NGAY[-1])
    moc = dict(p10=1, p25=1.1, p50=1.2, p75=1.7, p90=2)
    ramp = dict(roe_12t_toi=0.1698, trong_so_noi_tai=0.25)
    for ma in ("VCB", "ACB"):
        pb = dinh_gia.ngan_hang("pb", moc, moc["p50"], False, ramp, 0.117, False, ma, snap)
        assert pb == pytest.approx(0.75 * 1.2 + 0.25 * 0.1698 / 0.117)
