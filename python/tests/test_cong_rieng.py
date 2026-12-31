"""Phần cộng riêng của STB: thu hồi khoản nợ được bảo đảm bằng 32,1% cổ phần STB."""
import copy
import json

import pytest

from acbs_dinh_gia import tac_vu
from acbs_dinh_gia.cau_hinh import CFG
from acbs_dinh_gia.loi.cong_rieng import cong, dong

SO_CP = 1_885_215_716


def test_chi_stb_va_tu_ngay_bao_cao():
    assert dong("STB", "2026-12-08", SO_CP) == 12374
    assert dong("STB", "2025-11-21", SO_CP) == 12374
    assert dong("STB", "2025-11-20", SO_CP) == 0
    assert dong("TCB", "2026-12-08", SO_CP) == 0


def test_chia_them_co_phieu_thi_giam_theo():
    assert dong("STB", "2026-12-31", 1_885_200_000 * 1.2) == pytest.approx(12374 / 1.2)
    assert dong("STB", "2026-12-31", None) == 0


def test_het_han_hoac_tat():
    bang = copy.deepcopy(CFG["cong_rieng"])
    bang["STB"]["den_ngay"] = "2026-12-31"
    assert dong("STB", "2026-12-31", SO_CP, bang) == 12374
    assert dong("STB", "2027-01-01", SO_CP, bang) == 0
    bang["STB"]["bat"] = False
    assert dong("STB", "2026-12-31", SO_CP, bang) == 0


def test_thieu_fa_thi_khong_cong():
    assert cong(None, "STB", "2026-12-08", SO_CP) is None
    assert cong(100.0, "TCB", "2026-12-08", SO_CP) == 100.0



def test_luong_cong_sau_khi_dinh_gia(monkeypatch, mau5):
    """Cộng ở bước cuối của luồng: FA tăng đúng số đồng, TA và LNST mẹ không đổi."""
    task = ("VCB", "2026-12-08", mau5, {}, None, None)
    cu = tac_vu.tinh_ma(task)
    monkeypatch.setitem(CFG["cong_rieng"], "VCB", dict(CFG["cong_rieng"]["STB"], so_cp_goc=0.0))
    n = float(json.loads((mau5 / "VCB" / "bundle" / "market_snapshot.json").read_text())["shares_outstanding"])
    CFG["cong_rieng"]["VCB"]["so_cp_goc"] = n
    moi = tac_vu.tinh_ma(task)
    assert moi["fa"] == pytest.approx(cu["fa"] + 12374, abs=1e-6)
    assert (moi["ta"], moi["lnst_me_du_phong"]) == (cu["ta"], cu["lnst_me_du_phong"])
