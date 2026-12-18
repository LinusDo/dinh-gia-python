"""Mỗi tiến trình có thư mục mô hình và kết nối riêng."""

import gzip
import json
import logging
from . import nguon, dich, lo


def tinh_ma(args, client=None):
    from .__main__ import mot_ma

    ma, a, day, root, confirms, cols, archive, pre = args
    measure = None
    try:
        folder = None
        local = []
        if a.nguon == "csv":
            folder = root / nguon.hop_le(ma)
            query = nguon.tu_tep(folder / "query")
            f = folder / "xac_nhan.json.gz"
            if f.exists():
                local = json.loads(gzip.decompress(f.read_bytes()))
        else:
            if client is None:
                from google.cloud import bigquery

                measure = lo.Do(
                    bigquery.Client(project=a.du_an_chay or a.bang_dich.split(".")[0])
                )
                client = measure
            query = nguon.bigquery(client, a.bang_nguon, day, cols, archive, a.che_do)
            if pre:
                query = lo.da_doc(query, pre)
        manual = nguon.xac_nhan(local + confirms, ma, day)
        batch = mot_ma(ma, day, folder, query, manual, a.che_do, cache=a.dem_l1)
        dich.hop_nhat({ma: batch}, day)
    except Exception:
        logging.exception("%s %s lỗi tính toán, giữ nguyên kết quả cũ", day, ma)
        batch = None
    finally:
        if measure:
            measure.client.close()
    return ma, batch, measure.so() if measure else (0, 0, 0)
