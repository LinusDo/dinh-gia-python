"""Đối chiếu bảng năm, quý với L1 v2.7.8 đã vá (kể cả 01b), năm luật chỉnh giả định và số báo cáo ACBS. Kiểm tra việc
dùng lại kết quả theo đầu vào."""

from collections import Counter
from hashlib import sha256
import json

import pandas as pd
import pytest
from acbs_dinh_gia.__main__ import chay, main, tham_so
from acbs_dinh_gia.du_phong import dem, route
from acbs_dinh_gia.du_phong.bang import dividends
from acbs_dinh_gia.du_phong.bat_thuong import isolated
from acbs_dinh_gia.du_phong.du_lieu import config, data_contract
from acbs_dinh_gia.du_phong.quy import Plan
from acbs_dinh_gia.loi import mo_hinh
from chup_moc import tat_luat_du_phong


def _bam(models, chon):
    """(mã băm hai bảng, mã băm cờ) của các mã được chọn."""
    bang, co = sha256(), sha256()
    for ma, m in sorted(models.items()):
        if not chon(ma):
            continue
        for key in ("annual", "quarterly"):
            bang.update(json.dumps([ma, key, m[key]], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
        row = [ma, m["family"], m["last"], m["publishable"], m["rebased"], m["loss"], sorted(m["one_offs"])]
        co.update(json.dumps(row, separators=(",", ":")).encode())
    return bang.hexdigest(), co.hexdigest()


# (mã băm hai bảng, mã băm cờ) của 98 mã không phải công ty mẹ và của VIC, MSN.
# Tắt năm luật chỉnh giả định và số báo cáo ACBS: giữ nguyên từ 3.2.0 (98 mã) và 3.3.0 (VIC, MSN).
BAM_TAT = (
    ("7d06c576b41cf239771dedfaae301d510422baa38afe2b8c688731720b168399",
     "567bc7feb43281bb813a21741fa91ae955163caf4aed8b3a0ce006f2f87d9948"),
    ("87038034d4d6c0e0a9abde150af85b19a6e8c0c38e496207b87be96ff4abd7d1",
     "f740ab27b39a5d720da2a4b32c059db1f27d1dd31a2954894624ad1b0079efd0"))
# Cấu hình mặc định từ 3.4.6: cả 100 mã trùng từng ô với L1 của nền tảng bật cùng luật và cùng số nhập.
BAM_BAT = (
    ("050cb6674ad6e0b4152a9828ae6129bafd347e69f5d7a5198ee29f5d21bbea74",
     "0defdf0e66d8d7e722b40c309d5eb0c3c907d69209e89d8fb08ab8c8c87b7dfc"),
    ("cd6512de9eb6a2a5d0f8f8879008ca22f69b66bc0839f67745d081ffa6cb5bb1",
     "f740ab27b39a5d720da2a4b32c059db1f27d1dd31a2954894624ad1b0079efd0"))


def _mo_hinh(tmp_path):
    return {m["ticker"]: m for m in (json.loads(p.read_bytes())["model"] for p in tmp_path.glob("*.json"))}


def _bam_hai_nhom(models):
    me = {ma for ma, m in models.items() if "cong_ty_me" in m}
    return _bam(models, lambda ma: ma not in me), _bam(models, lambda ma: ma in me)


def test_bang_trung_l1(tmp_path, monkeypatch):
    args = ["kiem", "--dem-l1", str(tmp_path)]
    assert main(args) == 0
    models = _mo_hinh(tmp_path)
    assert Counter(m["family"] for m in models.values()) == {"nonfinancial": 68, "bank": 18, "real_estate": 14}
    assert models["VIC"]["family"] == "nonfinancial"
    assert {ma for ma, m in models.items() if m["rebased"]} == {"DPG", "FPT", "PVD"}
    me = {ma: m["cong_ty_me"] for ma, m in models.items() if "cong_ty_me" in m}
    assert {ma: (x["ap_dung"], x["cat_tu"], x["vo"]) for ma, x in me.items()} == {
        "VIC": (True, "2029", "VEF"), "MSN": (True, None, None)}
    assert {ma: m["so_acbs"] for ma, m in models.items() if "so_acbs" in m} == {
        "MBB": {"2026": "2026-11-19", "2027": "2026-11-19"}, "TCB": {"2026": "2026-10-23", "2027": "2026-10-23"},
        "VIB": {"2026": "2026-11-03", "2027": "2026-11-03"}, "VPB": {"2026": "2026-10-21", "2027": "2026-10-21"}}
    # Mã băm từ hai bảng, gồm cả nhãn, đơn vị, thứ tự kỳ và ô trống, và mã băm các cờ định giá, khoản bất thường.
    assert _bam_hai_nhom(models) == BAM_BAT
    monkeypatch.setattr(dem, "forecast", lambda *args: pytest.fail("Đã tính lại dù có đệm hợp lệ"))
    assert main([*args, "--song-song", "1"]) == 0


def test_tat_het_khoa_trung_ban_3_4_5(tmp_path):
    args = tham_so(["kiem", "--dem-l1", str(tmp_path / "dem"), "--song-song", "1"])
    (tmp_path / "vao").mkdir()
    with tat_luat_du_phong():
        rows = chay(args, tmp_path / "vao")
    assert len(rows) == 117
    models = _mo_hinh(tmp_path / "dem")
    assert not [ma for ma, m in models.items() if "so_acbs" in m]
    assert _bam_hai_nhom(models) == BAM_TAT


def test_dem_theo_dau_vao(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    data = tmp_path / "abc_is.csv"
    data.write_text("a")
    calls = []

    def compute(*args):
        calls.append(args)
        return {"n": len(calls)}

    monkeypatch.setattr(dem, "forecast", compute)
    args = tmp_path, "ABC", "nonfinancial", 5
    assert dem.tinh(*args, None, cache) == dem.tinh(*args, None, cache) == {"n": 1}
    (path,) = cache.iterdir()
    path.write_bytes(b"{}")
    assert dem.tinh(*args, None, cache) == {"n": 2}
    data.write_text("b")
    assert dem.tinh(*args, None, cache) == {"n": 3}
    assert dem.tinh(*args, {"paid_dps": 100}, cache) == {"n": 4}
    assert dem.tinh(*args, None, None) == {"n": 5}
    # Số của báo cáo ACBS còn hạn hay không tuỳ ngày tính, nên phải nằm trong khoá của đệm.
    assert dem.tinh(*args, None, cache, {"2027": {"nim": 5}}) == {"n": 6}
    assert dem.tinh(*args, None, cache) == {"n": 3}


def test_co_tuc_con_lai():
    plan = Plan("2025", ["2026", "2027"], actual={"2026": ["2026Q1", "2026Q2"]})
    policy = dict(
        plans={"2026": 500},
        shares=1000,
        paid_dps=300,
        events=[dict(ex="2026-06-30", dps=200), dict(ex="2026-07-01", dps=100)],
    )
    assert dividends(policy, plan) == {"2026": 300000, "2027": 300000}


@pytest.mark.parametrize("base, tolerance", [(10**9, 10**7), (10**11, 2 * 10**8)])
def test_nguong_khoan_bat_thuong(base, tolerance):
    rule = config("nonfinancial")["one_off"]["lines"]["financial_income"]
    values = pd.Series([base] * 8 + [5 * base, 2 * base + tolerance])
    assert isolated(values, 8, rule) == base
    values.iloc[-1] += 1
    assert isolated(values, 8, rule) is None


@pytest.mark.parametrize(
    "kind, icb, family",
    [
        ("CK", "8777", None),
        ("BH", "8532", None),
        ("NH", "8355", "bank"),
        ("CT", "8633", "real_estate"),
        ("CT", "8637", "real_estate"),
        ("CT", "1757", "nonfinancial"),
    ],
)
def test_nguon_l1(kind, icb, family):
    assert route(kind, icb) == family
    if family:
        contract = data_contract(family)
        assert ("CASH_FLOW" in contract) == (family != "bank")
        assert ("STX_FSC_NOTEBANK" in contract) == (family == "bank")
        for table, spec in contract.items():
            sql = mo_hinh._sql(table, spec, "ABC", "2026-12-08")
            ma, nam, ky = ("Ticker", "YearReport", "LengthReport") if spec.get("optional") else (
                "TICKER", "YEAR_REPORT", "LENGTH_REPORT")
            assert f"{ma} = 'ABC'" in sql and f"PARTITION BY {nam}, {ky}" in sql
            assert all(column in sql for column in spec["item_columns"])
