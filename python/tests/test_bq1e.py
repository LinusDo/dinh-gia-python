"""Kiểm vốn góp, hệ số và nâng bảng mà không kết nối BigQuery."""

import csv
import gzip
import json
from unittest.mock import MagicMock

import pytest
from acbs_dinh_gia import dich, doi_chieu, hai_lop, lo
from acbs_dinh_gia.luong import bundle, dg


@pytest.mark.parametrize("ma,gia", [
    ("MSB", 14822.20), ("SHB", 15026.24), ("SSB", 18906.49),
    ("BID", 38852.07), ("VNM", 72960.92),
])
def test_phien(ma, gia):
    _, row = doi_chieu.chay((ma, None, []))
    assert abs(row["gia_muc_tieu"] - gia) <= 0.01
    assert hai_lop.kiem(row) and not row["co_hai_lop"]


def test_cung_ky():
    sql = bundle.recipes("BID", doi_chieu.DAY, 2015)
    grouped = lo.gop(sql["ratio_ttm_daily"], ["BID", "MSB"])
    assert all(k in grouped for k in ("YEAR_REPORT y", "LENGTH_REPORT q", "RTD7"))
    assert "bs_public" in sql["bs"]
    day = doi_chieu.DAY
    rt = dict(y=2026, q=3, RTD3=120000000, RTD7=10000, RTD11=2400000000000)
    book = dict(period="2026Q3", charter_capital=1000, equity_total=1000, minority_bs=0)

    def amount(rows):
        market = dict(price=20000, ratio_date=day, shares_outstanding=rt["RTD3"],
                      **bundle.von_fiin(rows))
        return dg.von_gop_moi(market, [book], book["period"]).get("amount_bn")

    assert amount({day: rt}) == 200
    assert amount({day: dict(rt, q=4)}) is None
    assert amount({day: dict(rt, RTD7=None)}) is None
    assert amount({"2026-12-07": rt, day: dict(rt, q=4)}) == 200


def test_lich_su_va_he_so():
    with gzip.open(doi_chieu.HISTORY, "rt") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 30303 and all(map(hai_lop.kiem, rows))
    assert sum(not r["co_hai_lop"] for r in rows) == 29151
    latest = {r["ma"]: r for r in rows if r["ngay_du_lieu"] == doi_chieu.DAY}
    assert len(latest) == 117
    assert sum(float(r["he_so_thuong_phat"]) == 0 for r in latest.values()) == 113
    for ma, first, rate, reason in [
        ("BFC", 38005, .25, "tang_truong_cao"),
        ("VNM", 84643, 0, ""),
        ("MCH", 84540, .2949, "loi_nhuan_giam"),
        ("NTP", 64462, .0003, "nang_len_san"),
        ("VCB", 94929, 0, ""),
        ("HPG", 32161, 0, ""),
    ]:
        r = latest[ma]
        assert round(float(r["gia_tri_lop1"])) == first
        assert round(float(r["he_so_thuong_phat"]), 4) == rate
        assert r["ly_do_thuong_phat"] == reason
    assert latest["VCB"]["pb_hop_ly"] == "2.1469"
    for ma, pe, eps in [("VNM", 15.5166, 5455), ("SAB", 16.5159, 3622),
                        ("BFC", 8.4070, 4520.6)]:
        r = latest[ma]
        assert round(float(r["pe_muc_tieu"]), 4) == pe
        assert round(float(r["eps_4_quy"]), 1 if ma == "BFC" else 0) == eps
    assert all(not latest["VCB"][k] for k in hai_lop.PE)
    for k in hai_lop.COT:
        assert not hai_lop.kiem(dict(latest["BFC"], **{k: 99}))
    assert not hai_lop.kiem(dict(latest["VCB"], pe_muc_tieu=1))


def test_tang_truong_va_lam_tron():
    for fallback in (True, False):
        r = hai_lop.tach("pe", 10, 9.0909, 5000, 45454.5, .1, .2, fallback)
        assert r["tang_truong_eps_toi"] == (.1 if fallback else .2)
        assert r["pe_du_phong"] == pytest.approx(10 / 1.1)
        assert r["pe_muc_tieu"] == pytest.approx(9.0909 * (1.1 if fallback else 1.2))
        assert abs(r["pe_muc_tieu"] * r["eps_4_quy"] - 45454.5) <= .01
        assert r["he_so_thuong_phat"] == 0
    for growth in (None, -1, float("nan")):
        assert hai_lop.tach("pe", 10, 10, 1000, 10000, 0, growth)["co_hai_lop"]


def test_merge_lich_su(monkeypatch):
    from google.cloud import bigquery
    from types import SimpleNamespace

    client = MagicMock()
    monkeypatch.setattr(bigquery, "Client", lambda **kwargs: client)
    args = SimpleNamespace(bang_dich="test.ds", du_an_chay=None, chi_in=False)
    assert dich.nap_lich_su(args, doi_chieu.HISTORY) == 0
    sql = client.query.call_args.args[0]
    for k in (*hai_lop.COT, "co_hai_lop"):
        assert f"{k}=b.{k}" in sql and f"b.{k}" in sql.split("VALUES")[1]


def test_thieu():
    for row in (hai_lop.tach("pe", None, 10, 1000, 10000, .2),
                hai_lop.tach("pe", 10, 10, 1000, 10000, None),
                hai_lop.tach("pb", 1, 1, 1000, 1200, None)):
        assert row["co_hai_lop"] == hai_lop.CO
        assert all(row[k] is None for k in hai_lop.COT)


def test_nang_bang():
    sql = dich.tao_bang("test.ds")
    client = MagicMock()
    dich.khoi_tao(client, "test.ds")
    # G214: thêm gia_muc_tieu_chinh_xac vào lich_su_dashboard và gia_muc_tieu
    for statement, count in zip(dich.nang_cap("test.ds"), (11, 15, 1, 2), strict=True):
        assert statement in sql
        assert statement.count("ADD COLUMN IF NOT EXISTS") == count
        client.query.assert_any_call(statement)
    insert = dich.giao_dich("test.ds", {"dinh_gia": "test.ds.tam"})
    for k in hai_lop.COT:
        assert k in insert and "f." + k in sql


def test_anh_dau_vao():
    for folder in (doi_chieu.DATA / "mau").iterdir():
        if not folder.is_dir():
            continue
        with gzip.open(folder / "bundle/market_snapshot.json.gz") as f:
            r = json.load(f)
        assert r["ratio_date"] == r["price_date"] == doi_chieu.DAY
        day, period, equity, price = r["equity_fiin_history"][0]
        assert day == doi_chieu.DAY and period and equity == r["equity_fiin_bn"]
        assert price == pytest.approx(r["price"])
