"""Quý 4 đã có mà chưa có báo cáo năm, và hai cột mới của lịch sử."""

import csv
import gzip

from acbs_dinh_gia import dich, doi_chieu, hai_lop, lich, luong  # noqa: F401
from lib import nam_tam
from test_dashboard import report


def viet(folder, bo=()):
    for k in ("is", "bs", "cf"):
        rows = [dict(report(5), YEAR_REPORT="2024", END_DATE="2024-12-31")]
        rows += [report(q) for q in range(1, 5) if (k, q) not in bo]
        with (folder / f"abc_{k}.csv").open("w") as f:
            w = csv.DictWriter(f, rows[0])
            w.writeheader()
            w.writerows(rows)


def test_khac_mau_bao_cao_van_cong(tmp_path):
    rows = {(2025, q): dict(report(q), REPORT_FORM_TYPE_CODE="ES"[q == 4], ISA102="9" * q) for q in range(1, 5)}
    assert set(lich.ghep({"is": rows, "bs": rows}, 2025)) == {"is", "bs"}


def test_thieu_so_thi_giu_quy_truoc(tmp_path):
    viet(tmp_path, bo=[("cf", 2)])
    assert not lich.cat(tmp_path, "2026-01-30")
    folder, ket = nam_tam.chuan_bi(tmp_path)
    assert ket["abc"]["cho"] == 2025
    with open(folder + "/abc_is.csv") as f:
        assert max((r["YEAR_REPORT"], r["LENGTH_REPORT"]) for r in csv.DictReader(f)) == ("2025", "3")


def test_lich_su():
    with gzip.open(doi_chieu.HISTORY, "rt") as f:
        rows = {(r["ma"], r["ngay_du_lieu"]): r for r in csv.DictReader(f)}
    assert list(next(iter(rows.values()))) == list(dich.cot("lich_su_dashboard"))
    fpt = rows["FPT", "2022-02-11"]
    assert round(float(fpt["fa"])) == 71208 and abs(float(fpt["tang_truong_eps_toi"]) - .1841) < .001
    cho = rows["HDG", "2022-04-01"]
    assert cho["cho_du_so_nam"] == "2021" and not cho["ty_le_noi_muot"]
    tuan = [rows["HDG", d] for d in ("2022-04-08", "2022-04-15", "2022-04-22", "2022-04-29")]
    ty = [float(r["ty_le_noi_muot"] or 1) for r in tuan]
    assert ty == sorted(ty) and ty[-1] == 1 and all(map(hai_lop.kiem, tuan))
    assert not any(r["cho_du_so_nam"] or r["ty_le_noi_muot"] for (m, d), r in rows.items() if d == doi_chieu.DAY)
