"""Đối chiếu ngoại tuyến. Không đưa chuẩn đầu ra vào hàm tính."""

from concurrent.futures import ProcessPoolExecutor
import csv
import gzip
import json
from decimal import Decimal
from .cau_hinh import ROOT
from . import nguon, hai_lop

DATA = ROOT / "dashboard"
if not DATA.is_dir():
    DATA = ROOT.parents[1] / "doi-chieu/dashboard"
DAY = "2026-12-08"
HISTORY = DATA / "lich_su_dashboard.csv.gz"
FIELDS = ("phuong_phap", "boi_so", "co_so", "gia_tri_co_ban", "muc_tieu_kt", "gia_muc_tieu")


def ghi(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, rows[0])
        w.writeheader()
        w.writerows(rows)


def chay(args):
    from .__main__ import mot_ma

    ma, changes, proof = args
    folder = DATA / "mau" / ma
    batch = mot_ma(
        ma, DAY, folder, nguon.tu_tep(folder / "query"), {}, "dashboard", changes, proof
    )
    a, g = batch["dinh_gia"][0], batch["gia_muc_tieu"][0]
    kt = batch["ky_thuat"][0]
    return ma, dict(
        upside=g["upside"], fa_du_phong=a["fa_du_phong"], ly_do=a["ly_do"],
        viec_chua_xac_nhan="|".join(g["viec_chua_xac_nhan"]),
        **{k: kt[k] for k in ("chieu", "ho_tro_duoi", "ho_tro_tren",
                              "khang_cu_duoi", "khang_cu_tren", "cat_lo")},
        phuong_phap=a["phuong_phap"],
        boi_so=a["boi_so_ap_dung"],
        co_so=a["co_so"],
        gia_tri_co_ban=a["gia_tri_co_ban"],
        muc_tieu_kt=g["muc_tieu_kt"],
        gia_muc_tieu=g["gia_muc_tieu_chinh_xac"],  # đối chiếu dashboard bằng số chính xác
        gia_muc_tieu_cong_bo=g["gia_muc_tieu"],
        co="|".join(g["co"]),
        gia=g["gia"],
        **{k: a[k] for k in (*hai_lop.COT, "co_hai_lop")},
    )


def lech(a, b):
    def different(k):
        x, y = a[k], b[k]
        if k == "phuong_phap" or x is None or y is None:
            return x != y
        limit = Decimal("0.0001" if k == "boi_so" else "0.01")
        return abs(Decimal(str(x)) - Decimal(str(y))) > limit

    return ",".join(k for k in FIELDS if different(k))


def kiem(folder, workers=4):
    folder.mkdir(exist_ok=True, parents=True)
    notes = json.loads((DATA / "lich_g194.json").read_bytes())
    names = sorted(p.name for p in (DATA / "mau").iterdir() if p.is_dir())
    with gzip.open(HISTORY, "rt", encoding="utf-8-sig") as f:
        ref = {r["ma"]: r for r in csv.DictReader(f) if r["ngay_du_lieu"] == DAY}
    for r in ref.values():
        r["gia_tri_co_ban"] = r.pop("fa")
        r["muc_tieu_kt"] = r.pop("ta")
        # Lịch sử ghi giá công bố đã làm tròn trăm đồng; đối chiếu số chính xác, rồi kiểm riêng giá công bố.
        r["gia_muc_tieu_cong_bo"] = r["gia_muc_tieu"]
        r["gia_muc_tieu"] = r.pop("gia_muc_tieu_chinh_xac")
    if len(names) != 117 or sorted(ref) != names:
        raise ValueError("Sai danh mục đối chiếu")
    jobs = [(m, None, [r for r in notes if r["ma"] == m]) for m in names]
    with ProcessPoolExecutor(workers) as pool:
        results = dict(pool.map(chay, jobs))
    rows = []
    for m, row in results.items():
        diff = lech(row, ref[m])
        extra = [k for k in (hai_lop.LY_DO, "co_hai_lop", "fa_du_phong")
                 if str(row[k] if row[k] is not None else "") != ref[m][k]]
        for k in ("gia", *hai_lop.SO):
            if row[k] is None and not ref[m][k]:
                continue
            limit = Decimal("0.01" if k in ("gia", "gia_tri_lop1", "eps_4_quy") else "0.0001")
            if row[k] is None or not ref[m][k] or abs(
                Decimal(str(row[k])) - Decimal(ref[m][k])
            ) > limit:
                extra.append(k)
        if not hai_lop.kiem(row):
            extra.append("tich_he_so")
        cong_bo = ref[m]["gia_muc_tieu_cong_bo"]
        if (row["gia_muc_tieu_cong_bo"] is None) != (not cong_bo) or (
                cong_bo and Decimal(str(row["gia_muc_tieu_cong_bo"])) != Decimal(cong_bo)):
            extra.append("gia_muc_tieu_cong_bo")
        rows.append(dict(ma=m, **row, lech=",".join(filter(None, [diff, *extra]))))
    ghi(folder / "dashboard_0812.csv", rows)
    bad = [r["ma"] for r in rows if r["lech"]]
    print(f"Ngày 08/12/2026 khớp {len(rows)-len(bad)}/117", ", ".join(bad), flush=True)
    print("Mã | Giá trị cơ bản | Mục tiêu kỹ thuật | Giá mục tiêu | Giá công bố")
    for m in ("VNM", "BFC", "VCB", "VHM", "SSI"):
        print(m, *(f"{results[m][k]:,.2f}".translate(str.maketrans(",.", ".,"))
                   if results[m][k] is not None else "Thiếu" for k in FIELDS[-3:]),
              f"{results[m]['gia_muc_tieu_cong_bo']:,}".replace(",", ".") if results[m]["gia_muc_tieu_cong_bo"] is not None else "Thiếu",
              sep=" | ")
    if bad or "VUOT_TRAN_CONG_CU" not in results["MCH"]["co"]:
        raise ValueError("Không đạt đối chiếu dashboard")
    return 0
