"""Kiểm chốt BVPS, cột phục vụ dashboard và hệ số thưởng phạt."""

import pytest
from acbs_dinh_gia import dich, doi_chieu, hai_lop
from acbs_dinh_gia.luong import dg


def test_chan_bvps():
    assert dg.dung_bvps_toi("8633")
    for book, backup in [(89.99, True), (90, False), (300, False), (301, True)]:
        used, why = dg.bvps_bds(doi_chieu.DAY, 100, {"2026F": book, "2027F": book}, {})
        assert used == (100 if backup else book) and bool(why) == backup
    for series, brief in [({"2026F": 110}, {}),
                          ({"2026F": 110, "2027F": 120}, {"flags": ["NOT_PUBLISHABLE"]})]:
        used, why = dg.bvps_bds(doi_chieu.DAY, 100, series, brief)
        assert used == 100 and why


@pytest.mark.parametrize("ma,tp,backup", [
    ("VHM", 61581.53, False), ("KBC", 32825.11, False), ("IDC", 51971.15, False),
    ("TAL", 24106.56, True), ("VIC", 130422.49, True), ("VPL", 107239.45, True),
])
def test_bds(ma, tp, backup):
    _, r = doi_chieu.chay((ma, None, []))
    assert r["gia_muc_tieu"] == pytest.approx(tp, abs=.01)
    assert r["phuong_phap"] == ("pb_cong_bo_p50" if backup else "pb")
    assert r["fa_du_phong"] is backup and (not backup or r["ly_do"])
    assert r["he_so_thuong_phat"] == 0 and r["pb_hop_ly"] is None
    assert hai_lop.kiem(r)


def test_view_va_csv():
    view = dich.tao_bang("test.ds").split("CREATE OR REPLACE VIEW")[-1]
    _, r = doi_chieu.chay(("VCB", None, []))
    fields = set("""gia gia_muc_tieu upside gia_tri_co_ban muc_tieu_kt phuong_phap
        chieu ho_tro_duoi ho_tro_tren khang_cu_duoi khang_cu_tren cat_lo
        fa_du_phong co viec_chua_xac_nhan ly_do""".split()) | set(hai_lop.COT)
    assert fields <= r.keys() and not {"fa", "ta"}.intersection(r)
    assert "g.*" in view
    for key in fields - dich.cot("gia_muc_tieu").keys():
        assert "f." + key in view or "k." + key in view
    assert r["pb_hop_ly"] == 2.1469 and not r["pe_du_phong"]
    for name in ("gia_muc_tieu", "du_phong_l1"):
        assert dich.cot(name)["viec_chua_xac_nhan"] == "a"
