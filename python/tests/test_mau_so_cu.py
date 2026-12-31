"""Từ 25/12/2026 FIIN chia vốn chủ của năm ngân hàng cho số cổ phiếu cũ. Số của BID."""
from acbs_dinh_gia.loi import fiin

N = 9175440719
BS = [dict(y=2026, q=3, bs_create="2026-10-30", bs_public="2026-10-30", BSA78=203019891e6, BSA210=5856569e6, BSA80=77782295e6)]


def test_sua_ve_so_co_phieu_dang_luu_hanh():
    rtd = {d: dict(RTD3=N, RTD7=bv, RTD25=pb) for d, bv, pb in (
        ("2026-12-23", 21488.158, 1.0773), ("2026-12-24", 21488.158, 1.0727), ("2026-12-25", 25348.098, .9074), ("2026-12-29", 25348.098, .9093))}
    metric = {"2026-12-29": {"PB_TTM": .9093}}
    fiin.sua_mau_so_cu(rtd, metric, BS)
    assert [round(rtd[d]["RTD7"]) for d in sorted(rtd)] == [21488] * 4
    assert round(rtd["2026-12-29"]["RTD25"], 2) == round(metric["2026-12-29"]["PB_TTM"], 2) == 1.07


def test_doi_so_co_phieu_that_giu_nguyen():
    rtd = {"2026-12-24": dict(RTD3=7778229473, RTD7=25348.1, RTD25=.95), "2026-12-25": dict(RTD3=N, RTD7=21488.2, RTD25=1.07)}
    fiin.sua_mau_so_cu(rtd, {}, BS)
    assert rtd["2026-12-25"]["RTD7"] == 21488.2
