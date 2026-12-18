"""Kiểm ngày, phép ghép năm và hai luồng công bố."""

from unittest.mock import MagicMock
import csv
from acbs_dinh_gia import lich, nguon, doi_chieu
from acbs_dinh_gia.gia import tron_gia
from acbs_dinh_gia.__main__ import main, tham_so


def report(q):
    return dict(
        STATUS="1",
        YEAR_REPORT="2025",
        LENGTH_REPORT=str(q),
        LENGTH_SERIES="3",
        END_DATE="2025-12-31",
        PUBLIC_DATE="2026-01-15",
        UPDATE_DATE="2026-01-25",
        ISA22=str(q),
        ISB38="5",
        ISA3="",
        BSA78=str(2 * q),
        ISA1=str(q) if q != 2 else "",
    )


def test_ngay():
    r = report(4)
    assert lich.ngay_dung(r) == "2026-01-30"
    assert lich.ngay_dung(dict(r, PUBLIC_DATE="2026-02-10")) == "2026-02-10"
    assert lich.ngay_dung(dict(r, UPDATE_DATE="2026-02-11")) == "2026-02-11"
    assert lich.ngay_dung(dict(r, PUBLIC_DATE="")) is None
    assert lich.ngay_dung(dict(r, STATUS="0")) is None


def test_ghep(tmp_path):
    def write(name, rows):
        with (tmp_path / name).open("w") as f:
            w = csv.DictWriter(f, rows[0])
            w.writeheader()
            w.writerows(rows)

    for k in ("is", "bs", "cf"):
        write("abc_" + k + ".csv", [report(q) for q in range(1, 5)])
    assert lich.cat(tmp_path, "2026-01-30") == ["NAM_GHEP_TU_QUY"]
    with (tmp_path / "abc_is.csv").open() as f:
        r = list(csv.DictReader(f))[-1]
    assert (r["ISA22"], r["ISA1"], r["LENGTH_REPORT"]) == ("10", "", "5")
    with (tmp_path / "abc_bs.csv").open() as f:
        assert list(csv.DictReader(f))[-1]["BSA78"] == "8"
    write("abc_is.csv", [report(q) for q in range(1, 6)])
    assert not lich.cat(tmp_path, "2026-02-03")
    rows = {(2025, q): report(q) for q in range(1, 5)}
    rows[2025, 2]["LENGTH_SERIES"] = "6"
    assert not lich.ghep({"is": rows, "bs": rows}, 2025)
    del rows[2025, 2]
    assert not lich.ghep({"is": rows, "bs": rows}, 2025)


def test_history(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("google.cloud.bigquery.Client", client)
    args = ["nap-lich-su", "--bang-dich", "test.ds"]
    assert main(args + ["--chi-in"]) == 0
    client.assert_not_called()
    assert main(args) == 0
    bq = client.return_value
    bq.load_table_from_file.assert_called_once()
    assert "MERGE `test.ds.lich_su_dashboard`" in bq.query.call_args.args[0]
    bq.delete_table.assert_called_once()


def test_mac_dinh():
    assert tham_so(["chay"]).che_do == "dashboard"
    for ma, flags in (
        ("MCH", ["VUOT_TRAN_CONG_CU"]),
        ("PC1", []),
        ("VIC", []),
        ("TCM", ["GIA_TRI_NGOAI_KHOANG"]),
    ):
        _, row = doi_chieu.chay((ma, {}, []))
        assert row["gia_muc_tieu"] and "KHONG_DANH_GIA" not in row["co"].split("|")
        assert all(x in row["co"] for x in flags)
        assert "CHUA_XAC_NHAN_" not in row["co"] and row["viec_chua_xac_nhan"]
        if ma in ("PC1", "VIC"):
            assert "KHONG_DANH_GIA_TRONG_BAO_CAO" in row["co"] and row["ly_do"]
        if ma == "TCM":
            assert row["boi_so"] == 15.2842 and row["phuong_phap"] == "pe"


def test_loc_sql():
    c = MagicMock()
    query = nguon.bigquery(
        c,
        "demo.fiin",
        "2026-02-10",
        {
            "INCOME_STATEMENT": {
                "PUBLICDATE": "PUBLIC_DATE",
                "UPDATEDATE": "UPDATE_DATE",
                "ENDDATE": "END_DATE",
                "LENGTHREPORT": "LENGTH_REPORT",
            }
        },
        mode="dashboard",
    )
    query("SELECT * FROM `data-prod-cura.FIIN.INCOME_STATEMENT`")
    assert "INTERVAL 30 DAY" in c.query.call_args.args[0]


def test_song_song(tmp_path):
    args = [
        "chay",
        "--ngay",
        doi_chieu.DAY,
        "--ma",
        "SSI,HPG",
        "--nguon",
        "csv",
        "--thu-muc-nguon",
        str(doi_chieu.DATA / "mau"),
        "--dich",
        "csv",
        "--tat-dem-l1",
    ]

    def run(n):
        root = tmp_path / str(n)
        assert main(args + ["--song-song", str(n), "--thu-muc-dich", str(root)]) == 0
        return {f.name: f.read_bytes() for f in root.glob("*.csv")}

    a = run(1)
    assert len(a) == 7 and a == run(2)


def test_l1(tmp_path, monkeypatch):
    from acbs_dinh_gia.__main__ import mot_ma
    from acbs_dinh_gia.luong import qm
    from unittest.mock import Mock
    import shutil, gzip, io

    model = qm.tools()["forecast"]
    count = Mock(wraps=model._compute)
    monkeypatch.setattr(model, "_compute", count)
    folder = tmp_path / "FPT"
    shutil.copytree(doi_chieu.DATA / "mau" / "FPT", folder)

    def run(**changes):
        return mot_ma(
            "FPT",
            doi_chieu.DAY,
            folder,
            nguon.tu_tep(folder / "query"),
            {},
            "dashboard",
            changes,
            cache=tmp_path / "kho",
        )

    first = run()
    n = count.call_count
    assert n and first == run()
    run(beta_2y=0.81)
    assert count.call_count == n
    run(shares_outstanding=first["du_phong_l1"][0]["so_cp"] + 1000)
    assert count.call_count > n
    n = count.call_count
    for path in (folder / "qm/data").glob("*.csv.gz"):
        with gzip.open(path, "rt") as f:
            rows = csv.DictReader(f)
            out = io.StringIO()
            w = csv.DictWriter(out, rows.fieldnames)
            w.writeheader()
            w.writerows(
                r
                for r in rows
                if (r.get("YEAR_REPORT"), r.get("LENGTH_REPORT")) != ("2025", "5")
            )
        path.write_bytes(gzip.compress(out.getvalue().encode()))
    assert "NAM_GHEP_TU_QUY" in run()["gia_muc_tieu"][0]["co"]
    assert count.call_count > n
    n = count.call_count
    path = folder / "bundle/dividends.csv.gz"
    path.write_bytes(gzip.compress(gzip.decompress(path.read_bytes()) + b"\n"))
    run()
    assert count.call_count > n


def test_thieu_co_phieu():
    from acbs_dinh_gia.__main__ import mot_ma

    folder = doi_chieu.DATA / "mau" / "HPG"
    out = mot_ma(
        "HPG",
        doi_chieu.DAY,
        folder,
        nguon.tu_tep(folder / "query"),
        {},
        "dashboard",
        {"shares_outstanding": None},
    )
    r = out["gia_muc_tieu"][0]
    assert r["gia_muc_tieu_chinh_xac"] == r["muc_tieu_kt"] > 0 and r["trong_so_ta"] == 1
    assert r["gia_muc_tieu"] == tron_gia(r["muc_tieu_kt"]) and r["gia_muc_tieu"] % 100 == 0
    assert r["gia_tri_co_ban"] is None and "THIEU_SO_CO_PHIEU" in r["co"]


def test_gop(tmp_path):
    from acbs_dinh_gia import lo
    from acbs_dinh_gia.luong import bundle

    names = ["FPT", "SSI"]
    day = doi_chieu.DAY
    rs = {m: bundle.recipes(m, day, 2015) for m in names}
    client = MagicMock()
    count = lo.Do(client)
    client.query.return_value.total_bytes_processed = 123

    def read(sql):
        count.query(sql)
        if " AS ma_lo" in sql:
            return [dict(ma_lo=m, v=m) for m in names]
        return [dict(v=sql)]

    lo.doc_truoc(read, day, names, tmp_path)
    assert count.so() == (22, 22 * 123, 0)  # G214: thêm bv_fiin_bs vào đọc theo lô
    get = lo.da_doc(read, tmp_path)
    for m in names:
        for k in lo.CHUNG:
            assert get(rs[m][k]) == [dict(v=rs[m][k])]
        for k in lo.RIENG:
            assert get(rs[m][k]) == [dict(v=m)]
    assert count.so()[0] == 22
    assert "PARTITION BY TICKER, DATE" in lo.gop(rs["FPT"]["ratio_ttm_daily"], names)
    client.query.return_value = MagicMock(total_bytes_processed=None)
    count.query("SELECT 1")
    assert count.so() == (23, 22 * 123, 1)
    bq = nguon.bigquery(client, "demo.fiin", day, {})
    bq(rs["FPT"]["dl_thi_truong"])


def test_dung_sai():
    r = dict.fromkeys(doi_chieu.FIELDS, 1)
    assert not doi_chieu.lech(r, dict(r, co_so="1.01", boi_so="1.0001"))
    assert doi_chieu.lech(r, dict(r, co_so="1.01001")) == "co_so"


def test_bat_dong_san_thieu_l1(monkeypatch):
    from acbs_dinh_gia.luong import qm

    _, ref = doi_chieu.chay(("VIC", {}, []))
    monkeypatch.setattr(qm, "blocking", lambda *args: ["Không đủ dự phóng"])
    _, row = doi_chieu.chay(("VIC", {}, []))
    assert "BVPS_DU_PHONG" in row["co"] and row["fa_du_phong"] and row["ly_do"]
    assert not doi_chieu.lech(row, ref)


def test_lam_tron_gia_muc_tieu():
    """G214: giá mục tiêu công bố làm tròn trăm đồng như F2 (G215), từ 50 đồng làm tròn lên."""
    assert [tron_gia(x) for x in (55494.11, 10953.61, 61581.53, 1050, 1049.99, None)] == [55500, 11000, 61600, 1100, 1000, None]
