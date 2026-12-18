"""Kiểm kết quả gốc, luật biên, ngày công bố và khả năng chạy lại."""

from datetime import date, timedelta
import csv
import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from acbs_dinh_gia import dich, nguon, trich
from acbs_dinh_gia.__main__ import main, mot_ma
import shutil
import socket
import gzip
import hashlib
from acbs_dinh_gia import cau_hinh
from acbs_dinh_gia.luong import kdp, bundle, config


@pytest.fixture(autouse=True, scope="session")
def cam_mang():
    def stop(*a, **kw):
        pytest.fail("Đã gọi mạng khi kiểm ngoại tuyến")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket.socket, "connect", stop)
        mp.setattr(socket, "getaddrinfo", stop)
        yield


MAU = Path(__file__).parent / "mau"
DAY = "2026-12-08"


@pytest.fixture(scope="module")
def batch():
    return {
        p.name: mot_ma(p.name, DAY, p, nguon.tu_tep(p / "query"), {})
        for p in sorted(MAU.iterdir())
        if p.is_dir()
    }


@pytest.mark.parametrize(
    "ma,th,eps,bv,boi,fa,kt,tp",
    [
        ("HPG", "T3", 3354.339, 20836.11, 1.5435, 32160.54, 19565.1262, 27122.37448),
        ("VCB", "T2", 5744.394, 35809.94, 2.6509, 94928.58, 50592.504, 77194.14962),
        ("MWG", "T3", 8753.025, 38217.90, 3.3016, 126180.20, 69097.61684, 103347.16673),
        ("SSI", "KDP", None, None, 1.9437, 25342.78, 18032.82473, 22418.79789),
        ("VHM", "KDP", 11423.99, 43538.38, 1.5876, 69121.53, 50271.52803, 61581.52808),
    ],
)
def test_mau(batch, ma, th, eps, bv, boi, fa, kt, tp):
    r = batch[ma]
    l1 = r["du_phong_l1"][0]
    dg = r["dinh_gia"][0]
    if eps:
        assert l1["eps_12t"] == pytest.approx(eps, abs=0.2)
        assert l1["bvps_12t"] == pytest.approx(bv, abs=0.1)
        assert any(
            i["la_du_phong"] and i["chi_tieu"] == "IS.npat_parent"
            for i in r["du_phong_l1_chi_tieu"]
        )
    else:
        assert l1["eps_12t"] is None and l1["bvps_cong_bo"] > 0
    assert (
        dg["phuong_phap"] == ("pb_cong_bo_p50" if th == "KDP" else "pb")
        and dg["tinh_huong"] == th
    )
    assert dg["boi_so_ap_dung"] == boi
    assert dg["gia_tri_co_ban"] == pytest.approx(fa, abs=0.01)
    assert r["ky_thuat"][0]["muc_tieu_kt"] == pytest.approx(kt, abs=0.01)
    assert r["gia_muc_tieu"][0]["gia_muc_tieu"] == pytest.approx(tp, abs=0.01)


def test_ghi_lai(batch, tmp_path):
    dich.ghi_csv(tmp_path, DAY, batch)
    dich.ghi_csv(tmp_path, DAY, {"HPG": batch["HPG"]})
    for k in dich.FIELDS:
        with (tmp_path / (k + ".csv")).open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == sum(len(r[k]) for r in batch.values())
        assert set(rows[0]) == set(dich.cot(k))
        assert all(r["phien_ban_luat"] == cau_hinh.VERSION for r in rows)
    assert "CHUA_XAC_NHAN_ONE_OFFS" in json.loads(rows[0]["viec_chua_xac_nhan"])


def test_giao_dich(batch):
    client = MagicMock()
    dich.ghi_bigquery(client, "test.acbs", DAY, {"SSI": batch["SSI"]})
    sql = client.query.call_args.args[0]
    assert sql.count("DELETE FROM") == 5 and sql.count("INSERT INTO") == 4
    assert sql.startswith("BEGIN TRANSACTION") and sql.endswith("COMMIT TRANSACTION;")
    assert sql.count("ngay_du_lieu=@ngay AND ma IN UNNEST(@ma)") == 9
    assert client.delete_table.call_count == 4
    client.reset_mock()
    client.load_table_from_json.side_effect = RuntimeError("Lỗi nạp")
    with pytest.raises(RuntimeError):
        dich.ghi_bigquery(client, "test.acbs", DAY, batch)
    client.query.assert_not_called()
    client.delete_table.assert_called_once()


def test_cli(tmp_path):
    args = [
        "--ma",
        "ZZZ,SSI",
        "--nguon",
        "csv",
        "--dich",
        "csv",
        "--thu-muc-nguon",
        str(MAU),
        "--thu-muc-dich",
        str(tmp_path),
    ]
    assert main(["chay", "--ngay", DAY, *args]) == 1

    assert (
        main(
            ["chay-bu", "--tu", DAY, "--den", "2026-12-09", "--nguong-loi", "2", *args]
        )
        == 1
    )
    with (tmp_path / "gia_muc_tieu.csv").open() as f:
        assert [r["ngay_du_lieu"] for r in csv.DictReader(f)] == [DAY]


def test_anh_gia():
    client = MagicMock()
    dich.khoi_tao(client, "test.acbs")
    tables = {c.args[0].table_id: c.args[0] for c in client.create_table.call_args_list}
    assert set(tables) == set(dich.SCHEMAS)
    for name in [*dich.FIELDS, "anh_gia"]:
        assert tables[name].time_partitioning.field == "ngay_du_lieu"
        assert tables[name].clustering_fields == ["ma"]
    dich.luu_anh_gia(client, "test.fiin", "test.acbs", DAY, ["HPG"])
    sql = client.query.call_args.args[0]
    assert "MERGE `test.acbs.anh_gia`" in sql and "@ngay=CURRENT_DATE" in sql


def test_tao_bang(monkeypatch, capsys):
    client = MagicMock()
    monkeypatch.setattr("google.cloud.bigquery.Client", client)
    args = ["tao-bang", "--bang-dich", "du-an.ds"]
    assert main([*args, "--chi-in"]) == 0
    client.assert_not_called()
    sql = capsys.readouterr().out.rstrip()
    assert sql.count("CREATE TABLE IF NOT EXISTS") == 10
    assert sql.count("PARTITION BY ngay_du_lieu CLUSTER BY ma") == 7
    assert sql.count("OPTIONS(description=") == sum(
        len(dich.cot(k)) for k in dich.SCHEMAS
    )
    assert sql.count("WHEN NOT MATCHED THEN INSERT") == 2
    assert "WHEN MATCHED" not in sql and "DELETE" not in sql and "TRUNCATE" not in sql
    assert "gia_muc_tieu_moi_nhat" in sql and "MAX(ngay_du_lieu)" in sql
    assert "phien_toi_thieu" in sql
    for _ in range(2):
        assert main(args) == 0
        client.return_value.query.assert_called_with(sql)
    assert client.return_value.query.return_value.result.call_count == 2
    with pytest.raises(SystemExit):
        main(["tao-bang", "--bang-dich", "a.b;DROP", "--chi-in"])


def test_xac_nhan():
    row = dict(
        ma="AAA",
        hieu_luc_tu=DAY,
        hieu_luc_den=DAY,
        xac_nhan_luc="2026-12-07T18:00:00Z",
        nguoi_xac_nhan="A",
        noi_dung='{"confirmation":"post"}',
    )
    tomorrow = dict(row, xac_nhan_luc="2026-12-08T17:00:00Z", noi_dung={})
    assert nguon.xac_nhan([row, tomorrow], "AAA", DAY) == {
        "confirmation": {"by": "A", "basis": "post", "at": DAY}
    }
    assert not nguon.xac_nhan([row], "AAA", "2026-12-09")
    assert not nguon.xac_nhan([row], "BBB", DAY)
    with pytest.raises(ValueError):
        nguon.xac_nhan([row, row], "AAA", DAY)
    for wrong in [
        dict(nguoi_xac_nhan=""),
        dict(noi_dung={"gia": 1000}),
        dict(noi_dung={"legal_red_flag": "false"}),
    ]:
        with pytest.raises(ValueError):
            nguon.xac_nhan([dict(row, **wrong)], "AAA", DAY)


def test_nguong_pb(tmp_path):
    path = tmp_path / "valuation_history.csv"
    n = cau_hinh.P["phien_toi_thieu"]
    assert n == 250
    path.write_text(
        "date,pb\n"
        + "".join(f"{date.fromisoformat(DAY) - timedelta(i)},1.2\n" for i in range(n))
    )
    with pytest.raises(kdp.KhongDinhGia):
        kdp.lich_su_pb(path, DAY)
    with path.open("a") as f:
        f.write("2025-01-02,1.2\n")
    result = kdp.lich_su_pb(path, DAY)
    assert result["n"] == 250 and float(result["p50"]) == 1.2


def test_kiem_tra(tmp_path):
    dst = tmp_path / "core"
    shutil.copytree(cau_hinh.CORE, dst)
    cau_hinh.kiem_tra(dst)
    p = dst / "vendor/test.py"
    p.write_text("pass")
    with pytest.raises(RuntimeError):
        cau_hinh.kiem_tra(dst)
    p.unlink()
    p = dst / "scripts/forecast_flow.py"
    p.write_text("#")
    with pytest.raises(RuntimeError):
        cau_hinh.kiem_tra(dst)
    p.unlink()
    with pytest.raises(RuntimeError):
        cau_hinh.kiem_tra(dst)
    (dst / "PHIEN-BAN.json").write_text("{}")
    with pytest.raises(RuntimeError):
        cau_hinh.kiem_tra(dst)


def test_query(tmp_path):
    client = MagicMock()
    client.query.return_value.result.return_value = [dict(d=date.fromisoformat(DAY))]
    q = nguon.bigquery(
        client,
        "demo.fiin",
        DAY,
        {"ORGANIZATION": {"UPDATEDATE": "UPDATE_DATE", "PUBLICDATE": "PUBLIC_DATE"}},
        "demo.ds",
    )
    sql = f"SELECT * FROM `{trich.NGUON}.ORGANIZATION`"
    assert q(sql) == [dict(d=DAY)]
    sent = client.query.call_args.args[0]
    assert (
        "demo.fiin.ORGANIZATION" in sent
        and "UPDATE_DATE" in sent
        and "PUBLIC_DATE" in sent
        and DAY in sent
    )
    q(sql.replace("ORGANIZATION", "SEC_PRICE_ADJ"))
    assert "demo.ds.anh_gia" in client.query.call_args.args[0]
    with pytest.raises(ValueError):
        q("SELECT 1; DROP TABLE a")
    with pytest.raises(RuntimeError):
        q(sql.replace("ORGANIZATION", "PERSON"))
    path = tmp_path / (hashlib.sha256(sql.encode()).hexdigest() + ".json.gz")
    path.write_bytes(gzip.compress(b'[{"id":1}]'))
    assert nguon.tu_tep(tmp_path)(sql) == [dict(id=1)]


def test_dung_bundle(tmp_path):
    assert not config.BUCKET and not config.KB and not config.SETTINGS["fx"]["enabled"]
    sql = bundle.recipes("HPG", DAY, 2015)["organization"]
    path = tmp_path / (hashlib.sha256(sql.encode()).hexdigest() + ".json.gz")
    path.write_bytes(gzip.compress(b"[]"))
    with pytest.raises(ValueError, match="ORGANIZATION"):
        nguon.chuan_bi(tmp_path, "HPG", DAY, nguon.tu_tep(tmp_path), {})


def test_tao_dau_vao(tmp_path):
    org = dict(
        ORGAN_CODE="AAA",
        COM_TYPE_CODE="CT",
        ICB_CODE="1234",
        OUT_STANDING_SHARE=1000000,
        ISSUE_SHARE=1000000,
        CHARTER_CAPITAL=10000000000,
        ORGAN_NAME="AAA",
        ORGAN_SHORT_NAME="AAA",
        NUMBER_OF_SHARE_HOLDER=1000,
        listing_date="2010-01-01",
        holder_date=DAY,
    )
    sqls = {
        v.replace("{organ}", "AAA"): k
        for k, v in bundle.recipes("AAA", DAY, 2015).items()
    }
    rows = [
        dict(
            d=(date.fromisoformat(DAY) - timedelta(i)).isoformat(),
            o=20,
            h=21,
            l=19,
            c=20,
            prev_close=20,
            v=1000,
        )
        for i in range(350)
    ]

    def query(sql, **kw):
        k = sqls.get(sql)
        if k == "organization":
            return [org]
        if k in ("prices_adj", "close_raw", "volume", "index"):
            return rows
        return []

    snap = nguon.chuan_bi(tmp_path, "AAA", DAY, query, {})
    b = Path(snap["bundle_dir"])
    assert (b / "market_snapshot.json").is_file() and (b / "manifest.json").is_file()
    assert "missing" in bundle.usd_vnd_rate(date.fromisoformat(DAY))


def test_chan_thu_cong():
    folder = MAU / "HPG"
    batch = mot_ma(
        "HPG", DAY, folder, nguon.tu_tep(folder / "query"), {"legal_red_flag": True}
    )
    g = batch["gia_muc_tieu"][0]
    assert g["gia_muc_tieu"] is None and g["upside"] is None
    assert "KHONG_DANH_GIA" in g["co"] and "CHUA_XAC_NHAN_LEGAL_RED_FLAG" not in g["viec_chua_xac_nhan"]
    assert "K3 " in batch["dinh_gia"][0]["ly_do"]


def test_bang_xac_nhan():
    client = MagicMock()
    client.query.return_value.result.return_value = [{"ma": "HPG"}]
    assert nguon.doc_xac_nhan(client, "test.ds", ["HPG"], DAY) == [{"ma": "HPG"}]
    sql = client.query.call_args.args[0]
    assert "test.ds.xac_nhan_thu_cong" in sql and "Asia/Ho_Chi_Minh" in sql
    pars = client.query.call_args.kwargs["job_config"].query_parameters
    assert pars[0].name == "d" and pars[1].values == ["HPG"]
