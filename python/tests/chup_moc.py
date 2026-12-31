"""Chụp và so từng ô của hai mẫu ngoại tuyến ngày 08/12/2026.

Mốc mặc định là `mau/moc.json.gz` cạnh tệp này, chụp với cách nguồn tiền mặc định `vay_truoc` và cách công ty mẹ
của VIC, MSN và luật ổn định phương pháp (3.4.0, G359). So mốc 3.3.0 bằng --tat-thuat-toan.
Mốc của cách cũ `cut_defer_borrow` (3.1.x, G342) là `mau/moc_3.1.json.gz`, so bằng
`so --cach cut_defer_borrow --tat-cong-ty-me --tat-thuat-toan --tat-luat-du-phong --moc python/tests/mau/moc_3.1.json.gz`.
Mốc trước 3.4.6 chưa có năm luật chỉnh giả định và số của báo cáo ACBS, so bằng --tat-luat-du-phong.

Mốc chụp khi có Bottleneck. Thiếu Bottleneck hoặc tắt `compute.use_bottleneck` thì pandas cộng ra +0,0 thay vì -0,0
ở vài ô, nên lúc đó `so` coi hai số 0 là bằng nhau.
"""

import argparse
from contextlib import contextmanager, nullcontext
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from acbs_dinh_gia import __main__ as cli, dich, du_phong, tac_vu
from acbs_dinh_gia.cau_hinh import CFG
from acbs_dinh_gia.du_phong import bang, cong_ty_me, du_lieu, tinh_ky
from acbs_dinh_gia.loi import mo_hinh
from acbs_dinh_gia.tac_vu import tinh_ma

NGAY = "2026-12-08"
MAU_5 = Path(__file__).resolve().with_name("mau")
MOC = MAU_5 / "moc.json.gz"
TIEN = {"cash", "st_investments", "st_borrowings", "lt_borrowings", "capex", "dividends_paid"}
# Dòng điều chỉnh nguồn tiền lấy riêng từ bảng kỳ. Hai dòng sau chỉ cách vay_truoc ghi.
DIEU_CHINH = ("dividend_cut", "capex_deferred", "st_investments_sold", "over_cap_debt")
CACH = "CHUP_MOC_CACH"  # Biến môi trường chuyển `--cach` sang tiến trình con.
TAT_ME = "CHUP_MOC_TAT_CONG_TY_ME"  # Như trên, cho `--tat-cong-ty-me`.
TAT_LUAT = "CHUP_MOC_TAT_THUAT_TOAN"
TAT_346 = "CHUP_MOC_TAT_LUAT_DU_PHONG"  # Như trên, cho `--tat-luat-du-phong`.
THIEU = object()


def bits(x):
    return pack(">d", x).hex()  # Giữ cả dấu của số 0 và mẫu bit NaN.


HAI_SO_0 = {bits(0.0), bits(-0.0)}


def co_bottleneck():
    return importlib.util.find_spec("bottleneck") is not None and pd.get_option("compute.use_bottleneck")


def bang_xuat(grid):
    ky = grid["columns"]
    out = {"@ky": {k: i for i, k in enumerate(ky)}}
    for i, row in enumerate(grid["rows"]):
        meta = {k: v for k, v in row.items() if k not in ("values", "line_id")}
        out[row["line_id"]] = {"@dong": i, **meta, **dict(zip(ky, row["values"], strict=True))}
    if len(out) != len(grid["rows"]) + 1 or len(set(ky)) != len(ky):
        raise ValueError("Trùng dòng hoặc kỳ trong bảng L1")
    return out


def _ghi_bang(out, b):
    """Bảng cuối của chính mã (sau cách công ty mẹ nếu có), dòng tiền chuyển sang `dong_tien`."""
    for ten, df in (("nam_goc", b.annual), ("quy_goc", b.quarterly)):
        out[ten] = {k: dict(zip(df.columns, map(bits, v))) for k, v in zip(df.index, df.to_numpy())}
    for k in TIEN:
        if k in out["quy_goc"]:
            out["dong_tien"][k] = out["quy_goc"].pop(k)


def chup_ma(task):
    """Giữ kết quả lần tính cuối của chính mã, kể cả khi lập lại bảng do đổi phạm vi hợp nhất.

    Mã công ty mẹ còn tính bảng của công ty con. Các lần đó không ghi vào mốc của mã.
    """
    out = {}
    doc_dem = False
    tinh = mo_hinh.tinh
    lap_bang, tinh_ky, phat_hien = du_phong.tinh_bang, bang.tinh_cac_ky, du_phong.detect
    cua_ma, dang_tinh_con = [], [0]

    def lay_bang(folder, ma, *rest):
        if ma == task[0]:
            cua_ma.append(lap_bang(folder, ma, *rest))
            return cua_ma[-1]
        dang_tinh_con[0] += 1
        try:
            return lap_bang(folder, ma, *rest)
        finally:
            dang_tinh_con[0] -= 1

    def lay_dieu_chinh(*args):
        df = tinh_ky(*args)
        if not dang_tinh_con[0]:
            out["dong_tien"] = {
                k: {q + " F": bits(x) for q, x in df.loc[k].items() if "Q" in q}
                for k in DIEU_CHINH if k in df.index
            }
        return df

    def lay_bat_thuong(*args):
        items = phat_hien(*args)
        if not dang_tinh_con[0]:
            out["bat_thuong_goc"] = {f"{i}.{k}.{code}": {q: bits(x)} for i, (k, code, q, x) in enumerate(items)}
        return items

    def lay_mo_hinh(*args):
        nonlocal doc_dem
        model = tinh(*args)
        if not cua_ma:
            # Đệm chỉ lưu bảng đã làm tròn. Tính riêng phần gốc, vẫn trả model đọc từ đệm.
            doc_dem = True
            du_phong.forecast(*args[:5], *args[6:])
        out["nam"] = bang_xuat(model["annual"])
        out["quy"] = bang_xuat(model["quarterly"])
        out["co"] = {k: {NGAY: v} for k, v in model.items() if k not in ("annual", "quarterly", "one_offs")}
        out["bat_thuong"] = {f"{i}.{k}": {q: x} for i, (k, q, x) in enumerate(model["one_offs"])}
        return model

    with (
        _doi_cach(os.environ.get(CACH)),
        tat_luat_du_phong() if os.environ.get(TAT_346) else nullcontext(),
        patch.dict(CFG["update_thuat_toan"], bat=False) if os.environ.get(TAT_LUAT) else nullcontext(),
        patch.dict(CFG["cong_rieng"], clear=True) if os.environ.get(TAT_LUAT) else nullcontext(),  # mốc trước 3.4.0 chưa có
        patch.object(cong_ty_me, "khai_bao", lambda ma: None) if os.environ.get(TAT_ME) else nullcontext(),
        patch.object(mo_hinh, "tinh", lay_mo_hinh),
        patch.object(du_phong, "tinh_bang", lay_bang),
        patch.object(bang, "tinh_cac_ky", lay_dieu_chinh),
        patch.object(du_phong, "detect", lay_bat_thuong),
    ):
        row = tinh_ma(task)
    if cua_ma:
        _ghi_bang(out, cua_ma[-1])
    return task[0], row, out, doc_dem


@contextmanager
def tat_luat_du_phong():
    """Tắt năm luật chỉnh giả định và số của báo cáo ACBS. Bảng dự phóng khi đó trùng bản 3.4.5."""
    luat = du_lieu.config("luat_du_phong")
    with (
        patch.dict(luat, {k: {**v, "bat": False} for k, v in luat.items() if isinstance(v, dict)}),
        patch.dict(du_lieu.config("bao_cao_acbs"), bat=False),
    ):
        yield


def _doi_cach(ten):
    if not ten:
        return nullcontext()
    goc = du_lieu.config("nonfinancial")
    sua = {**goc, "funding": {**goc["funding"], "method": ten}}
    return patch.object(tinh_ky, "config", lambda n: sua if n == "nonfinancial" else du_lieu.config(n))


def chay(args, n):
    cmd = ["kiem"] if n == 117 else [
        "chay", "--ngay", NGAY, "--nguon", "csv", "--thu-muc-nguon", str(MAU_5), "--dich", "csv"
    ]
    opts = cli.tham_so(cmd + ["--song-song", str(args.song_song)])
    opts.dem_l1 = args.dem_l1 / str(n) if args.dem_l1 else None
    with TemporaryDirectory() as tmp, patch.object(tac_vu, "tinh_ma", chup_ma):
        records = cli.chay(opts, Path(tmp))
    data = {}
    for i, (ma, row, out, _) in enumerate(records):
        out["ket_qua"] = {k: {NGAY: repr(v)} for k, v in row.items()}
        out["ket_qua"]["@thu_tu"] = {NGAY: [i, *dich.COT]}
        data[ma] = out
    so_bang = sum("nam" in d for d in data.values())
    if args.lenh == "chup":
        if so_bang != {117: 100, 5: 4}[n]:
            raise ValueError(f"Mẫu {n} chỉ thu được {so_bang} bộ bảng. Kiểm tra chỗ lấy mô hình L1.")
        csv = dich.csv_bytes([row for _, row, _, _ in records])
        if len(data) != n or csv != ((cli.MAU if n == 117 else MAU_5) / "chuan.csv").read_bytes():
            raise ValueError(f"Bảy cột khác mẫu {n} mã. Dùng so để xem chênh lệch.")
    print(f"Mẫu {n} · {len(data)} mã, {so_bang} có bảng, "
          f"{sum(r[3] for r in records)} đọc đệm")
    return data


def hien(x):
    if x is THIEU:
        return "<thiếu>"
    return f"<{len(x)} mục>" if isinstance(x, dict) else repr(x)


def so(cu, moi, path=(), bo_dau_0=False):
    # Khi cả dòng bị thêm hoặc mất, vẫn nêu rõ từng kỳ bị ảnh hưởng.
    if len(path) == 4:
        if cu is THIEU and moi:
            cu = {}
        if moi is THIEU and cu:
            moi = {}
    if isinstance(cu, dict) and isinstance(moi, dict):
        return sum(so(cu.get(k, THIEU), moi.get(k, THIEU), (*path, k), bo_dau_0) for k in sorted(cu.keys() | moi.keys()))
    if type(cu) is type(moi) and cu == moi:
        return 0
    if bo_dau_0 and {cu, moi} == HAI_SO_0:
        return 0
    mau, ma, ten, dong, ky = (path + ("-",) * 5)[:5]
    print(f"Mẫu {mau} | {ma} | bảng {ten} | dòng {dong} | kỳ {ky} | {hien(cu)} -> {hien(moi)}")
    return 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("lenh", choices=("chup", "so"))
    p.add_argument("--moc", type=Path, default=MOC)
    p.add_argument("--song-song", type=int, choices=range(1, 17), default=4)
    p.add_argument("--cach", help="Ghi đè funding.method khi so, ví dụ cut_defer_borrow")
    p.add_argument("--tat-cong-ty-me", action="store_true",
                   help="Khi so: VIC, MSN chạy trực tiếp như trước 3.3.0, để so với mốc 3.1 hay 3.2")
    p.add_argument("--tat-thuat-toan", action="store_true", help="So với mốc trước 3.4.0")
    p.add_argument("--tat-luat-du-phong", action="store_true",
                   help="Khi so: tắt năm luật chỉnh giả định và số báo cáo ACBS, để so với mốc trước 3.4.6")
    cache = p.add_mutually_exclusive_group()
    cache.add_argument("--dem-l1", type=Path)
    cache.add_argument("--tat-dem-l1", action="store_true", help="Tính mới (mặc định)")
    args = p.parse_args()
    bo_dau_0 = not co_bottleneck()
    if args.tat_thuat_toan:
        if args.lenh == "chup":
            raise SystemExit("Chỉ chụp mốc với luật mặc định")
        os.environ[TAT_LUAT] = "1"
    if args.cach:
        if args.lenh == "chup":
            raise SystemExit("Chỉ chụp mốc với cách mặc định trong cấu hình")
        os.environ[CACH] = args.cach
    if args.tat_cong_ty_me:
        if args.lenh == "chup":
            raise SystemExit("Chỉ chụp mốc với cấu hình công ty mẹ mặc định")
        os.environ[TAT_ME] = "1"
    if args.tat_luat_du_phong:
        if args.lenh == "chup":
            raise SystemExit("Chỉ chụp mốc với luật mặc định")
        os.environ[TAT_346] = "1"
    if args.lenh == "chup" and bo_dau_0:
        raise SystemExit("Cần Bottleneck để chụp mốc, giống lúc chụp mốc 08/12/2026")
    if args.lenh == "so":
        cu = json.loads(gzip.decompress(args.moc.read_bytes()))
        if bo_dau_0:
            print("Thiếu Bottleneck: coi -0,0 bằng +0,0 khi so")
    data = {str(n): chay(args, n) for n in (117, 5)}
    if args.lenh == "so":
        count = so(cu, data, bo_dau_0=bo_dau_0)
        print(f"Có {count} khác biệt" if count else "Khớp cả hai mẫu")
        return int(bool(count))
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    blob = gzip.compress(raw.encode(), compresslevel=6, mtime=0)
    args.moc.parent.mkdir(parents=True, exist_ok=True)
    args.moc.write_bytes(blob)
    print(hashlib.sha256(blob).hexdigest(), args.moc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
