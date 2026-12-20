"""Đối chiếu bảng năm, quý với L1 v2.7.8 đã vá và kiểm tra việc dùng lại kết quả theo đầu vào."""

from collections import Counter
from hashlib import sha256
import json

import pandas as pd
import pytest
from acbs_dinh_gia.__main__ import main
from acbs_dinh_gia.du_phong import dem, route
from acbs_dinh_gia.du_phong.bang import dividends
from acbs_dinh_gia.du_phong.bat_thuong import isolated
from acbs_dinh_gia.du_phong.du_lieu import config, data_contract
from acbs_dinh_gia.du_phong.quy import Plan
from acbs_dinh_gia.loi import mo_hinh


def test_bang_278(tmp_path, monkeypatch):
    args = ["kiem", "--dem-l1", str(tmp_path)]
    assert main(args) == 0
    models = {}
    for path in tmp_path.glob("*.json"):
        model = json.loads(path.read_bytes())["model"]
        models[model["ticker"]] = model
    assert Counter(m["family"] for m in models.values()) == {"nonfinancial": 68, "bank": 18, "real_estate": 14}
    assert models["VIC"]["family"] == "nonfinancial"
    assert {ma for ma, m in models.items() if m["rebased"]} == {"DPG", "FPT", "PVD"}
    # Mã băm từ hai bảng của bản gốc, gồm cả nhãn, đơn vị, thứ tự kỳ và ô trống.
    digest = sha256()
    for ma, model in sorted(models.items()):
        for key in ("annual", "quarterly"):
            data = json.dumps([ma, key, model[key]], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            digest.update(data.encode())
    assert digest.hexdigest() == "ceb3c4b88514e5bbe3e962d3824a4c6b2ce10430997e82f9cb58646eefbca5af"
    # Kiểm cả các cờ định giá và từng khoản bất thường của bản gốc.
    flags = sha256()
    for ma, m in sorted(models.items()):
        row = [ma, m["family"], m["last"], m["publishable"], m["rebased"], m["loss"], sorted(m["one_offs"])]
        flags.update(json.dumps(row, separators=(",", ":")).encode())
    assert flags.hexdigest() == "09f131a52ebe38dc5c846fc8640c433bb411fbc520d82a1578e621d5966abed0"
    monkeypatch.setattr(dem, "forecast", lambda *args: pytest.fail("Đã tính lại dù có đệm hợp lệ"))
    assert main([*args, "--song-song", "1"]) == 0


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
        for table, spec in contract.items():
            sql = mo_hinh._sql(table, spec, "ABC", "2026-12-08")
            assert "TICKER = 'ABC'" in sql and "PARTITION BY YEAR_REPORT, LENGTH_REPORT" in sql
            assert all(column in sql for column in spec["item_columns"])
