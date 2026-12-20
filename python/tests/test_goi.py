"""Kiểm tra lệnh, dữ liệu FIIN và bảy cột kết quả bằng mẫu ngoại tuyến cùng BigQuery giả lập."""
import csv
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from acbs_dinh_gia import dich, lo, nguon, tac_vu
from acbs_dinh_gia.__main__ import MAU, kiem, main
from acbs_dinh_gia.loi import fiin, ky_thuat, lich

DAY = "2026-12-08"
FIVE = Path(__file__).parent / "mau"


def test_kiem_117(capsys, monkeypatch):
    monkeypatch.setattr(tac_vu, "client", lambda *a: pytest.fail("Đã gọi BigQuery"))
    assert main(["kiem", "--tat-dem-l1"]) == 0
    assert capsys.readouterr().out.strip() == "khớp 117/117"


def test_khong_dung_sai():
    with (MAU / "chuan.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 117
    for key in dich.COT:
        changed = dict(rows[0])
        changed[key] += "1"
        assert kiem([changed, *rows[1:]]) == 1


@pytest.mark.parametrize("ma, workers", [("tat-ca", 2), ("hpg", 1)])
def test_chay_csv(ma, workers, tmp_path):
    args = ["chay", "--ngay", DAY, "--ma", ma, "--song-song", str(workers),
            "--nguon", "csv", "--thu-muc-nguon", str(FIVE), "--dich", "csv", "--thu-muc-dich", str(tmp_path)]
    assert main(args) == 0
    path = tmp_path / "ket_qua.csv"
    assert list(tmp_path.iterdir()) == [path]
    expected = (FIVE / "chuan.csv").read_bytes()
    if ma != "tat-ca":
        expected = b"".join(expected.splitlines(keepends=True)[:2])
    assert path.read_bytes() == expected


def test_trang_thai():
    for values, status in [((1, 2, 0), "ok"), ((None, 2, None), "thieu_fa"),
                           ((1, None, None), "thieu_ta"), ((1, 2, None), "thieu_du_phong")]:
        r = dich.dong("2027-12-31", "ABC", *values)
        assert list(r) == list(dich.COT)
        assert (r["nam_du_phong"], r["trang_thai"]) == (2028, status)
    assert ky_thuat.tinh([], DAY, 20000) is None


def test_tao_bang(capsys):
    assert main(["tao-bang", "--bang-dich", "demo.ds", "--chi-in"]) == 0
    sql = capsys.readouterr().out.strip()
    assert sql == ("CREATE TABLE IF NOT EXISTS `demo.ds.ket_qua` (ngay DATE, ma STRING, fa FLOAT64, "
                   "ta FLOAT64, nam_du_phong INT64, lnst_me_du_phong FLOAT64, trang_thai STRING) "
                   "PARTITION BY ngay CLUSTER BY ma")
    with pytest.raises(SystemExit):
        main(["tao-bang", "--bang-dich", "bad;sql.ds", "--chi-in"])


def test_fiin(tmp_path):
    sql = fiin.recipes("SSI", DAY, 2015)
    data = {
        sql["organization"]: [dict(ORGAN_CODE="SSI", COM_TYPE_CODE="CK", ICB_CODE="8777")],
        sql["ratio_ttm_daily"]: [dict(d=DAY, RTD3=1000, RTD11=20000000, RTD25=2, RTD21=10)],
        sql["prices_adj"]: [dict(d=DAY, o=20, h=21, l=19, c=20)],
        sql["metric_daily"]: [dict(d=f"2025-{m:02d}-{d:02d}", m="PB_TTM", v=1.5)
                              for m in range(1, 13) for d in range(1, 26)],
    }
    snap = nguon.tu_fiin(tmp_path, "SSI", DAY, lambda q: data.get(q, []))
    assert tac_vu.luong.tinh(snap, None, None) == (15000, 21000, None)
    query = lo.gop(sql["ratio_ttm_daily"], ["SSI", "VCB"])
    assert "PARTITION BY TICKER, DATE" in query
    client = MagicMock()
    nguon.bigquery(client, "demo.fiin", DAY, {})(query)
    assert "`demo.fiin.RATIO_TTM_DAILY`" in client.query.call_args.args[0]


def test_ghep_nam():
    rows = {(2025, i): dict(YEAR_REPORT="2025", LENGTH_REPORT=str(i), LENGTH_SERIES="3",
                            ISA3="10", ISA22=str(i)) for i in range(1, 5)}
    tables = {"is": rows, "bs": rows}
    assert lich.ghep(tables, 2025)["is"]["ISA22"] == "10"
    del rows[2025, 1]
    assert not lich.ghep(tables, 2025)


def test_ghi_bigquery():
    pytest.importorskip("google.cloud.bigquery")
    client = MagicMock()
    row = dich.dong(DAY, "SSI", 25342.78, 18032.824731870147, None)
    dich.ghi_bigquery(client, "demo.ds", [row])
    sql = client.query.call_args.args[0]
    assert "MERGE `demo.ds.ket_qua`" in sql and "ON t.ngay=s.ngay AND t.ma=s.ma" in sql
    config = client.query.call_args.kwargs["job_config"].to_api_repr()["query"]
    param, = config["queryParameters"]
    values, = param["parameterValue"]["arrayValues"]
    fields = values["structValues"]
    assert list(fields) == list(dich.COT)
    assert fields["lnst_me_du_phong"]["value"] is None
    assert fields["trang_thai"]["value"] == "thieu_du_phong"
