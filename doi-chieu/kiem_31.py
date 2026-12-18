"""Chạy đủ 31 mã, so cả ô trống và lý do không đánh giá."""

import argparse
import csv
import json
from pathlib import Path
import sys
import tempfile
from acbs_dinh_gia import __version__
from acbs_dinh_gia.__main__ import main

ROOT = Path(__file__).resolve().parent
DAY = "2026-12-08"


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("Đối chiếu ngoại tuyến cấm mạng")


def doc(path, table):
    with (path / (table + ".csv")).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 31 or len(set(r["ma"] for r in rows)) != 31:
        raise ValueError("Sai số dòng " + table)
    if any(
        r["phien_ban_luat"] != __version__ or r["ngay_du_lieu"] != DAY for r in rows
    ):
        raise ValueError("Sai phiên bản hoặc ngày")
    return {r["ma"]: r for r in rows}


def so(path, output):
    l1, kt, dg, gia = [
        doc(path, t) for t in ("du_phong_l1", "ky_thuat", "dinh_gia", "gia_muc_tieu")
    ]
    ref = json.loads((ROOT / "chuan.json").read_bytes())
    if set(ref) != set(gia) or {m for m, c in ref.items() if c["chan"]} != {
        "PC1",
        "VIC",
    }:
        raise ValueError("Sai danh mục chuẩn hoặc mã bị chặn")
    rows = []
    for m, c in sorted(ref.items()):
        actual = dict(
            pp=dg[m]["phuong_phap"].upper(),
            boi=dg[m]["boi_so_ap_dung"],
            eps=l1[m]["eps_12t"],
            bvps=l1[m]["bvps_12t"],
            fa=dg[m]["gia_tri_co_ban"],
            ta=kt[m]["muc_tieu_kt"],
            tp=gia[m]["gia_muc_tieu"],
            gia=gia[m]["gia"],
        )
        row = dict(ma=m, phien_ban_luat=__version__)
        diff = []
        for k, a in actual.items():
            expected = c[k]
            if k != "pp":
                a = float(a) if a else None
            row[k + "_chuan"] = expected
            row[k] = a
            if a != expected:
                diff.append(k)
        flags = json.loads(gia[m]["co"])
        row["chan_chuan"] = " | ".join(c["chan"])
        row["chan"] = dg[m]["ly_do"] if "KHONG_DANH_GIA" in flags else ""
        if (
            ("KHONG_DANH_GIA" in flags) != bool(c["chan"])
            or not set(c["chan"]).issubset(flags)
            or (
                c["chan"]
                and (
                    gia[m]["upside"]
                    or gia[m]["trong_so_ta"]
                    or row["chan"] != row["chan_chuan"]
                )
            )
        ):
            diff.append("chan")
        row["lech"] = ",".join(diff)
        rows.append(row)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, rows[0])
        w.writeheader()
        w.writerows(rows)
    bad = [(r["ma"], r["lech"]) for r in rows if r["lech"]]
    print(
        f"Khớp {31 - len(bad)}/31 mã, {sum(bool(r['chan']) for r in rows)} mã bị chặn. {output}"
    )
    if bad:
        raise ValueError(bad)


if __name__ == "__main__":
    sys.addaudithook(offline)
    parser = argparse.ArgumentParser()
    parser.add_argument("--ra", type=Path, default=Path("doi_chieu_31.csv"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        if main(
            [
                "chay", "--che-do", "bao-cao",
                "--ngay",
                DAY,
                "--nguon",
                "csv",
                "--thu-muc-nguon",
                str(ROOT / "mau"),
                "--dich",
                "csv",
                "--thu-muc-dich",
                tmp,
            ]
        ):
            raise SystemExit(1)
        so(Path(tmp), args.ra)
