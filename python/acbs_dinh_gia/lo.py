"""Gộp các câu đọc có cùng tập cột và tách dữ liệu theo mã."""

from collections import defaultdict
from pathlib import Path
from threading import Lock
import json
import hashlib
import logging
import re

from .nguon import hop_le

CHUNG = (
    "index",
    "index_volume",
    "icb_names",
    "commodity_codes",
    "commodity_monthly",
    "dl_don_gia",
    "dl_duoc",
    "dl_thuong_mai",
    "dl_oni",
    "dl_thi_truong",
    "dl_nh",
    "dl_ck",
    "dl_bh",
    "dl_bds",
)
RIENG = (
    "organization",
    "general",
    "ratio_ttm_daily",
    "metric_daily",
    "volume",
    "close_raw",
    "prices_adj",
    "bv_fiin_bs",
)


def gop(sql, names):
    """Giữ nguyên cửa sổ xếp hạng trên từng mã khi mở rộng WHERE."""
    for ma in names:
        hop_le(ma)
    match = re.search(r"WHERE (TICKER|SEC_CD) = '" + names[0] + r"'", sql, re.I)
    if (
        not match
        or not sql.startswith("SELECT ")
        or sql.count("'" + names[0] + "'") != 1
    ):
        raise ValueError("Mẫu truy vấn không hỗ trợ gộp")
    col = match[1]
    query = (
        sql[: match.start()]
        + f"WHERE {col} IN ({','.join(map(repr,names))})"
        + sql[match.end() :]
    )
    if "PARTITION BY TICKER " not in sql:
        query = query.replace("PARTITION BY ", f"PARTITION BY {col}, ")
    return query.replace("SELECT ", f"SELECT {col} AS ma_lo, ", 1)


def tep(root, sql):
    return Path(root) / hashlib.sha256(sql.encode()).hexdigest()


def doc_truoc(query, day, names, root):
    from .luong import bundle

    recipes = {ma: bundle.recipes(ma, day, int(day[:4]) - 11) for ma in names}
    first = recipes[names[0]]

    def save(sql, data):
        tep(root, sql).write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        )

    for key in CHUNG:
        sql = first[key]
        if all(x[key] == sql for x in recipes.values()):
            try:
                rows = query(sql)
            except Exception:
                logging.warning("Không đọc trước được %s, thử lại theo mã", key)
                continue
            save(sql, rows)
    for key in RIENG:
        grouped = defaultdict(list)
        try:
            rows = query(gop(first[key], names))
        except Exception:
            logging.warning("Không gộp được %s, thử lại theo mã", key)
            continue
        for row in rows:
            ma = row.pop("ma_lo")
            if ma not in recipes:
                raise ValueError("Sai mã khi đọc theo lô")
            grouped[ma].append(row)
        for ma in names:
            save(recipes[ma][key], grouped[ma])


def da_doc(query, root):
    def get(sql, **kw):
        path = tep(root, sql)
        if path.is_file():
            return json.loads(path.read_bytes())
        return query(sql, **kw)

    return get


class Do:
    """Đếm cả truy vấn lỗi. Không gán 0 byte cho job thiếu thống kê."""

    def __init__(self, client):
        self.client = client
        self.jobs = []
        self.lock = Lock()

    def __getattr__(self, key):
        return getattr(self.client, key)

    def query(self, *args, **kw):
        job = None
        try:
            job = self.client.query(*args, **kw)
            return job
        finally:
            with self.lock:
                self.jobs.append(job)

    def so(self):
        sizes = [getattr(j, "total_bytes_processed", None) for j in self.jobs]
        return len(sizes), sum(v or 0 for v in sizes), sizes.count(None)


def thong_ke(do, parts):
    count, size, unknown = map(sum, zip(do.so(), *parts))
    logging.info(
        "BigQuery đã gửi %d câu, quét %d byte đã ghi nhận, %d câu thiếu thống kê",
        count,
        size,
        unknown,
    )
    return count, size, unknown
