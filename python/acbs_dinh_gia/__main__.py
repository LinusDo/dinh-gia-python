"""Đọc tham số dòng lệnh, tạo bảng, ghi kết quả ngày hoặc đối chiếu với mẫu đóng trong wheel."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
import multiprocessing
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from . import dich, lo, nguon, tac_vu, trang_thai
from .cau_hinh import NHOM, ROOT, NGUON, dataset
from .loi.so_lieu import read_json

MAU = ROOT / "mau"


def tham_so(argv):
    parser = argparse.ArgumentParser(description="FA, TA và dự phóng năm sau")
    commands = parser.add_subparsers(dest="lenh", required=True)
    create = commands.add_parser("tao-bang", help="Tạo bảng ket_qua trên BigQuery")
    create.add_argument("--chi-in", action="store_true", help="Chỉ in SQL")
    run = commands.add_parser("chay", help="Tính một ngày")
    check = commands.add_parser("kiem", help="Kiểm 117 mã ngoại tuyến")
    for p in (create, run):
        p.add_argument("--bang-dich", type=dataset, required=p is create)
        p.add_argument("--du-an-chay")
    for p in (run, check):
        cache = p.add_mutually_exclusive_group()
        cache.add_argument("--dem-l1", type=Path, help="Lưu và dùng lại dự phóng trong thư mục này")
        cache.add_argument("--tat-dem-l1", action="store_true", help="Tính lại từ đầu (mặc định)")
        p.add_argument("--song-song", type=int, choices=range(1, 17), default=4 if p is check else 1)
    run.add_argument("--ngay", type=date.fromisoformat, default=datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date())
    run.add_argument("--ma", default="tat-ca")
    run.add_argument("--nguon", choices=["bigquery", "csv"], default="bigquery")
    run.add_argument("--dich", choices=["bigquery", "csv"], default="bigquery")
    run.add_argument("--thu-muc-nguon", type=Path, default=Path("dau_vao"))
    run.add_argument("--thu-muc-dich", type=Path, default=Path("ket_qua"))
    run.add_argument("--trang-thai", type=Path, help="Tệp JSON lưu tín hiệu quý và FA đủ dự phóng giữa các ngày")
    run.add_argument("--bang-nguon", type=dataset, default=NGUON)
    a = parser.parse_args(argv)
    if a.lenh == "chay":
        if a.dich == "bigquery" and not a.bang_dich:
            parser.error("Cần --bang-dich DU_AN.DATASET")
        if a.ma != "tat-ca":
            a.ma = nguon.hop_le(a.ma.upper())
    return a


def tinh(names, args, workers, so=None):
    tasks = [(ma, *args) for ma in names]
    if not tasks:
        raise ValueError("Danh mục trống")
    ham = tac_vu.tinh_ma
    if so is not None:
        ham = tac_vu.tinh_kem_trang_thai
        tasks = [(task, so.get(task[0], {})) for task in tasks]
    if workers == 1 or len(tasks) == 1:
        ket_qua = list(map(ham, tasks))
    else:
        with ProcessPoolExecutor(min(workers, len(tasks)), mp_context=multiprocessing.get_context("spawn")) as pool:
            ket_qua = list(pool.map(ham, tasks))
    if so is None:
        return ket_qua
    so.update({r["ma"]: tt for r, tt in ket_qua if tt})
    return [r for r, _ in ket_qua]


def chay(a, tmp, so=None):
    check = a.lenh == "kiem"
    day = "2026-12-08" if check else a.ngay.isoformat()
    proof, source = {}, None
    if check or a.nguon == "csv":
        root = MAU if check else a.thu_muc_nguon
        if (root / day).is_dir():
            root /= day
        if (root / "dau_vao.zip").is_file():
            with ZipFile(root / "dau_vao.zip") as z:
                z.extractall(tmp)
            root = tmp
        if check:
            proof = read_json(root / "xac_minh.json")
        names = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name.isalnum())
    else:
        root = None
        names = sorted({ma for group in NHOM.values() for ma in group})
    if not check and a.ma != "tat-ca":
        names = [a.ma]
    if root is None:
        project = a.du_an_chay or (a.bang_dich or a.bang_nguon).split(".")[0]
        with tac_vu.client(project) as client:
            cols = nguon.phien_ban_bang(client, a.bang_nguon)
            if len(names) > 1:
                lo.doc_truoc(nguon.bigquery(client, a.bang_nguon, day, cols), day, names, tmp)
        source = project, a.bang_nguon, cols, tmp
    return tinh(names, (day, root, proof, source, a.dem_l1), a.song_song, so)


def kiem(rows):
    expected = (MAU / "chuan.csv").read_bytes().splitlines()
    actual = dich.csv_bytes(rows).splitlines()
    if len(expected) != 118 or actual[0] != expected[0] or len({r["ma"] for r in rows}) != 117:
        raise ValueError("Sai cấu trúc hoặc danh mục kiểm")
    bad = [r["ma"] for r, x, y in zip(rows, actual[1:], expected[1:], strict=True) if x != y]
    print(f"khớp {117 - len(bad)}/117", *bad)
    return int(bool(bad))


def main(argv=None):
    a = tham_so(argv)
    if a.lenh == "tao-bang":
        sql = dich.tao_bang(a.bang_dich)
        if a.chi_in:
            print(sql)
        else:
            with tac_vu.client(a.du_an_chay or a.bang_dich.split(".")[0]) as client:
                client.query(sql).result()
        return 0
    tep = trang_thai.duong_dan(a)
    so = read_json(tep) if tep else None
    with TemporaryDirectory() as tmp:
        rows = chay(a, Path(tmp), so)
    loi = [r["ma"] for r in rows if r["trang_thai"] == dich.LOI_DU_LIEU]
    if loi:
        print(f"{len(loi)}/{len(rows)} mã lỗi dữ liệu:", *loi, file=sys.stderr)
    if a.lenh == "kiem":
        return kiem(rows)
    if len(loi) == len(rows):
        # Không mã nào chạy được thì không ghi, tránh đè kết quả cũ bằng toàn dòng lỗi.
        print("Không mã nào tính được, không ghi kết quả", file=sys.stderr)
        return 1
    if a.dich == "csv":
        a.thu_muc_dich.mkdir(parents=True, exist_ok=True)
        (a.thu_muc_dich / "ket_qua.csv").write_bytes(dich.csv_bytes(rows))
    else:
        with tac_vu.client(a.du_an_chay or a.bang_dich.split(".")[0]) as client:
            dich.ghi_bigquery(client, a.bang_dich, rows)
    if tep and so:
        trang_thai.ghi(tep, so)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
