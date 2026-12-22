"""Từ mã, ngày và nguồn dữ liệu, tạo thư mục riêng và trả một dòng kết quả.

Mã thiếu hoặc sai dữ liệu thì trả dòng `loi_du_lieu` và ghi log tên mã cùng lý do, để các mã khác vẫn chạy.
Lỗi hệ thống (BigQuery, quyền đọc ghi, cấu hình sai) vẫn ném ra và dừng cả lô.
"""
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from . import dich, lo, nguon
from .loi import luong
from .loi.so_sach import KhongDinhGia

LOG = logging.getLogger("acbs_dinh_gia")
# Lỗi do dữ liệu của riêng một mã: thiếu tệp, thiếu khoá, số không hợp lệ.
# Không gồm OSError khác (quyền, đĩa đầy), lỗi BigQuery và `SaiCauHinh`.
LOI_DU_LIEU = (KeyError, IndexError, ValueError, TypeError, ArithmeticError, FileNotFoundError, KhongDinhGia)


def client(project):
    from google.cloud import bigquery
    return bigquery.Client(project=project)


def _gia_tri(ma, day, root, proof, source, cache, tmp, trang_thai):
    if root is not None:
        snap = nguon.tu_tep(root / ma, tmp, ma, day)
        return luong.tinh(dict(snap, cache=cache, trang_thai=trang_thai), None, proof.get(ma))
    project, dataset, cols, pre = source
    with client(project) as bq:
        query = lo.da_doc(nguon.bigquery(bq, dataset, day, cols), pre)
        snap = nguon.tu_fiin(tmp, ma, day, query)
        return luong.tinh(dict(snap, cache=cache, trang_thai=trang_thai), query)


def tinh_ma(task, trang_thai=None):
    ma, day, root, proof, source, cache = task
    nguon.hop_le(ma)
    with TemporaryDirectory() as folder:
        try:
            values = _gia_tri(ma, day, root, proof, source, cache, Path(folder),
                              {} if trang_thai is None else trang_thai)
        except LOI_DU_LIEU as loi:
            LOG.warning("Lỗi dữ liệu %s: %s: %s", ma, type(loi).__name__, loi)
            return dich.dong_loi(day, ma)
        return dich.dong(day, ma, *values)


def tinh_kem_trang_thai(args):
    task, cu = args
    moi = cu.copy()
    row = tinh_ma(task, moi)
    return row, cu if row["trang_thai"] == dich.LOI_DU_LIEU else moi
