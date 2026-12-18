"""Chạy tại máy, Cloud Run Job hoặc trên driver Spark."""

import argparse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import logging
from pathlib import Path
from . import dich, trich
from .cau_hinh import NHOM
from tempfile import TemporaryDirectory
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from . import lo, tac_vu
import json
from . import nguon


def mot_ma(
    ma, day, folder, query, manual, mode="bao-cao", replay=None, proof=(), cache=None
):
    from contextlib import ExitStack
    from . import luong, dem
    from .bang import bang

    with TemporaryDirectory() as tmp, ExitStack() as stack:
        luong.config.ROOT = tmp
        if mode == "dashboard":
            manual = {
                k: v for k, v in manual.items() if k in ("sector_key", "peers_extra")
            }
        snap = nguon.chuan_bi(Path(tmp), ma, day, query, manual, folder, mode)
        snap["lich_g194"] = proof
        if replay:
            path = Path(snap["bundle_dir"]) / "market_snapshot.json"
            data = json.loads(path.read_bytes())
            data.update(replay)
            path.write_text(json.dumps(data))
        snap["dau_vao_dinh_gia"] = luong.qm.dau_vao_dinh_gia(snap)
        dem.lap(stack, cache, snap, mode)
        p, state, start = luong.tinh(snap, manual, query, mode)
        return bang(snap, manual, p, state, start)


def tham_so(argv):
    parser = argparse.ArgumentParser(
        description="Dự phóng, định giá và tính mục tiêu kỹ thuật."
    )
    parser.add_argument(
        "lenh",
        choices=["chay", "chay-bu", "tao-bang", "doi-chieu-dashboard", "nap-lich-su"],
    )
    parser.add_argument(
        "--che-do", choices=["dashboard", "bao-cao"], default="dashboard"
    )
    parser.add_argument("--ngay", type=date.fromisoformat)
    parser.add_argument("--tu", type=date.fromisoformat)
    parser.add_argument("--den", type=date.fromisoformat)
    parser.add_argument("--ma", default="tat-ca")
    parser.add_argument("--nguon", choices=["bigquery", "csv"], default="bigquery")
    parser.add_argument("--dich", choices=["bigquery", "csv"], default="bigquery")
    parser.add_argument("--thu-muc-nguon", type=Path, default=Path("dau_vao"))
    parser.add_argument("--thu-muc-dich", type=Path, default=Path("ket_qua"))
    parser.add_argument("--bang-nguon", default=trich.NGUON)
    parser.add_argument("--bang-dich", default=trich.DICH)
    parser.add_argument("--du-an-chay")
    parser.add_argument(
        "--bo-sung", type=Path, help="Tệp JSON chứa danh sách xác nhận thủ công."
    )
    parser.add_argument(
        "--anh-gia", help="Dự án.dataset lưu bảng anh_gia tại ngày chốt."
    )
    parser.add_argument(
        "--nguong-loi",
        type=int,
        default=0,
        help="Số lượt mã và ngày lỗi được chấp nhận.",
    )
    parser.add_argument(
        "--chi-in",
        action="store_true",
        help="In lệnh tạo bảng mà không kết nối BigQuery.",
    )
    parser.add_argument(
        "--song-song", type=int, default=None, help="Số tiến trình, tối đa 16."
    )
    parser.add_argument(
        "--dem-l1", type=Path, default=Path.home() / ".cache/acbs_dinh_gia/l1"
    )
    parser.add_argument("--tat-dem-l1", action="store_true")
    parser.add_argument(
        "--khong-gop", action="store_true", help="Đọc riêng từng mã để kiểm chứng."
    )
    a = parser.parse_args(argv)
    if a.song_song is None:
        a.song_song = 4 if a.lenh == "doi-chieu-dashboard" else 1
    if not 1 <= a.song_song <= 16:
        parser.error("Cần từ 1 đến 16 tiến trình.")
    if a.tat_dem_l1:
        a.dem_l1 = None
    if a.lenh == "doi-chieu-dashboard":
        return a
    if a.lenh in ("tao-bang", "nap-lich-su"):
        if a.bang_dich == trich.DICH:
            parser.error("Cần --bang-dich DU_AN.DATASET để tạo bảng.")
        try:
            trich.dataset(a.bang_dich)
        except ValueError as exc:
            parser.error(str(exc))
        return a
    if a.chi_in:
        parser.error("--chi-in chỉ dùng với tao-bang.")
    if a.nguong_loi < 0:
        parser.error("Ngưỡng lỗi phải không âm.")
    if a.lenh == "chay":
        if a.tu or a.den:
            parser.error("Dùng chay-bu để chạy cả khoảng ngày.")
        a.tu = a.den = a.ngay or datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
    elif not a.tu or not a.den or a.tu > a.den or a.ngay:
        parser.error("Cần --tu và --den theo thứ tự thời gian.")
    if a.ma != "tat-ca":
        a.ma = sorted({nguon.hop_le(m.strip().upper()) for m in a.ma.split(",")})
    return a


def ngay_chay(a, day, client):
    root = a.thu_muc_nguon
    if (root / day).is_dir():
        root = root / day
    names = a.ma
    if names == "tat-ca":
        names = (
            sorted(
                p.name
                for p in root.iterdir()
                if p.is_dir() and p.name.isalnum() and 3 <= len(p.name) <= 5
            )
            if a.nguon == "csv"
            else sorted(set(m for g in NHOM.values() for m in g))
        )
    if not names:
        raise ValueError("Không có mã trong danh mục.")
    errors = 0
    confirms = []
    cols = archive = None
    if a.nguon == "bigquery":
        archive = a.anh_gia
        today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()
        if a.dich == "bigquery" and not archive:
            archive = a.bang_dich
            if day == today:
                dich.luu_anh_gia(client, a.bang_nguon, archive, day, names)
        if day != today and not archive:
            raise ValueError("Chạy bù cần --anh-gia đúng ngày")
        cols = nguon.phien_ban_bang(client, a.bang_nguon)
        query = nguon.bigquery(client, a.bang_nguon, day, cols, archive, a.che_do)
        if a.bang_dich != trich.DICH:
            confirms = nguon.doc_xac_nhan(client, a.bang_dich, names, day)
    if a.bo_sung:
        confirms += json.loads(a.bo_sung.read_bytes())
    results = {}
    counts = []
    with TemporaryDirectory() as tmp:
        pre = None
        if a.nguon == "bigquery" and len(names) > 1 and not a.khong_gop:
            lo.doc_truoc(query, day, names, tmp)
            pre = tmp
        tasks = [(m, a, day, root, confirms, cols, archive, pre) for m in names]

        def collect(rows):
            nonlocal errors
            for ma, batch, count in rows:
                counts.append(count)
                if batch is None:
                    errors += 1
                    continue
                if batch["gia_muc_tieu"][0]["gia_muc_tieu"] is None:
                    logging.warning(
                        "%s %s không công bố giá mục tiêu, %s",
                        day,
                        ma,
                        batch["dinh_gia"][0]["ly_do"],
                    )
                results[ma] = batch

        if a.song_song == 1:
            collect(tac_vu.tinh_ma(t, client) for t in tasks)
        else:
            with ProcessPoolExecutor(
                min(len(names), a.song_song),
                mp_context=multiprocessing.get_context("spawn"),
            ) as pool:
                collect(pool.map(tac_vu.tinh_ma, tasks))
    a.thong_ke.extend(counts)
    if results:
        if a.dich == "csv":
            dich.ghi_csv(a.thu_muc_dich, day, results)
        else:
            dich.ghi_bigquery(client, a.bang_dich, day, results)
    logging.info("%s đã ghi %d mã, lỗi %d mã", day, len(results), errors)
    return errors


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    a = tham_so(argv)
    if a.lenh == "doi-chieu-dashboard":
        from .doi_chieu import kiem

        return kiem(a.thu_muc_dich, a.song_song)
    if a.lenh == "nap-lich-su":
        from .doi_chieu import HISTORY

        return dich.nap_lich_su(a, HISTORY)
    if a.lenh == "tao-bang":
        sql = dich.tao_bang(a.bang_dich)
        if a.chi_in:
            print(sql)
        else:
            from google.cloud import bigquery

            project = a.du_an_chay or a.bang_dich.split(".")[0]
            bigquery.Client(project=project).query(sql).result()
        return 0
    client = None
    if "bigquery" in (a.nguon, a.dich):
        from google.cloud import bigquery

        project = a.du_an_chay or trich.dataset(a.bang_dich).split(".")[0]
        client = lo.Do(bigquery.Client(project=project))
    if a.dich == "bigquery":
        dich.khoi_tao(client, a.bang_dich)

    a.thong_ke = []
    errors = 0
    failed = False
    for i in range((a.den - a.tu).days + 1):
        day = (a.tu + timedelta(days=i)).isoformat()
        try:
            errors += ngay_chay(a, day, client)
        except Exception:
            logging.exception(
                "Không hoàn tất ngày %s. Kiểm tra nguồn dữ liệu và quyền ghi.", day
            )
            failed = True
    if client:
        lo.thong_ke(client, a.thong_ke)
    else:
        logging.info("Ngoại tuyến, 0 truy vấn BigQuery, 0 byte quét")
    return int(failed or errors > a.nguong_loi)


if __name__ == "__main__":
    raise SystemExit(main())
