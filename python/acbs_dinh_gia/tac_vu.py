"""Từ mã, ngày và nguồn dữ liệu, tạo thư mục riêng và trả một dòng kết quả."""
from pathlib import Path
from tempfile import TemporaryDirectory
from . import dich, lo, nguon
from .loi import luong


def client(project):
    from google.cloud import bigquery
    return bigquery.Client(project=project)


def tinh_ma(task):
    ma, day, root, proof, source, cache = task
    nguon.hop_le(ma)
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        if root is not None:
            snap = nguon.tu_tep(root / ma, tmp, ma, day)
            values = luong.tinh(dict(snap, cache=cache), None, proof.get(ma))
        else:
            project, dataset, cols, pre = source
            with client(project) as bq:
                query = lo.da_doc(nguon.bigquery(bq, dataset, day, cols), pre)
                snap = nguon.tu_fiin(tmp, ma, day, query)
                values = luong.tinh(dict(snap, cache=cache), query)
        return dich.dong(day, ma, *values)
