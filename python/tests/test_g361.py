"""Trần P/B ngân hàng dùng ROE 12 tháng tới trước khi giới hạn theo lịch sử."""
import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.cau_hinh import CFG
from acbs_dinh_gia.loi.dinh_gia import ngan_hang


def tinh(ma, roe=0.1698, pp="pb"):
    moc = dict(p10=2.1469, p25=2.4, p50=2.8189, p75=3.1, p90=3.3367)
    ramp = dict(roe_12t_toi=roe, trong_so_noi_tai=0.25)
    return round(ngan_hang(pp, moc, moc["p50"], False, ramp, 0.117, False, ma), 4)


def test_dung_chin_ma():
    for ma in "STB TCB MBB VCB CTG VIB BID VPB HDB".split():
        assert tinh(ma) == 1.4513
    assert tinh("ACB") == 2.6509
    assert tinh("VCB", 0.5) == tinh("ACB", 0.5) == 2.9484
    assert tinh("VCB", None) == 2.8189
    assert tinh("VCB", pp="pe") == tinh("ACB", pp="pe")


@pytest.mark.parametrize("khoa", ["bat", "ngan_hang_tran_roe"])
def test_vcb_0812_tat_va_bat(khoa, monkeypatch, mau5):
    task = ("VCB", "2026-12-08", mau5, {}, None, None)
    moi = tac_vu.tinh_ma(task)
    cfg = CFG["update_thuat_toan"]
    monkeypatch.setitem(cfg if khoa == "bat" else cfg[khoa], "bat", False)
    cu = tac_vu.tinh_ma(task)
    assert cu["fa"] == 2.6509 * 35621.575
    assert moi == dict(cu, fa=1.5621 * 35621.575)
