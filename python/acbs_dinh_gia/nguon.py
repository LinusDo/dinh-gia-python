"""Đọc dữ liệu theo mã và ngày từ CSV hoặc FIIN, trả bộ đầu vào cho bước tính."""

from datetime import date, datetime
from decimal import Decimal
import gzip
import shutil
import re
from .cau_hinh import NGUON, P, dataset
from .loi.so_lieu import read_json


def hop_le(m):
    if not re.fullmatch("[A-Z0-9]{3,5}", m):
        raise ValueError("Sai mã chứng khoán")
    return m


def phien_ban_bang(client, source):
    sql = f"SELECT table_name,column_name FROM `{dataset(source)}.INFORMATION_SCHEMA.COLUMNS`"
    cols = {}
    for r in client.query(sql).result():
        if re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", r.column_name):
            cols.setdefault(r.table_name.upper(), {})[
                r.column_name.upper().replace("_", "")
            ] = r.column_name
    if not cols:
        raise ValueError("Không đọc được cấu trúc bảng nguồn")
    return cols


def bang_da_loc(source, name, day, cols):
    """Thay bảng FIIN bằng truy vấn con chỉ giữ các dòng đã biết tại `day`, theo những cột ngày bảng có."""
    full = f"`{source}.{name}`"
    c = cols.get(name.upper(), {})
    dates = [c[k] for k in ("UPDATEDATE", "CREATEDATE") if k in c]
    tests = []
    if dates:
        expr = dates[0] if len(dates) == 1 else f"COALESCE({','.join(dates)})"
        tests.append(f"DATE({expr})<=DATE '{day}'")
    if "PUBLICDATE" in c:
        tests.append(f"DATE({c['PUBLICDATE']})<=DATE '{day}'")
    if "ENDDATE" in c and "LENGTHREPORT" in c:
        # Báo cáo tài chính: chỉ dùng sau hạn nộp tính từ cuối kỳ, và không công bố trước khi kỳ kết thúc.
        if "PUBLICDATE" not in c or not dates:
            raise ValueError("Thiếu ngày công bố hoặc sửa báo cáo")
        tests.append(f"DATE_ADD(DATE({c['ENDDATE']}),INTERVAL {P['tre_quy']} DAY)<=DATE '{day}'")
        tests.append(f"DATE({c['ENDDATE']})<=DATE({c['PUBLICDATE']})")
    if not tests:
        return full
    return f"(SELECT * FROM {full} WHERE {' AND '.join(tests)})"


def kieu_python(x):
    """Đổi ngày và Decimal của BigQuery sang chuỗi để ghi CSV/JSON giống nguồn CSV."""
    if isinstance(x, dict):
        return {k: kieu_python(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [kieu_python(v) for v in x]
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    if isinstance(x, Decimal):
        return str(x)
    return x


def bigquery(client, source, day, cols):
    """Trả hàm `query(sql)` chạy một câu SELECT trên dataset `source`, đã lọc theo ngày `day`."""
    dataset(source)
    date.fromisoformat(day)

    def query(sql, **kw):
        if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or ";" in sql.rstrip().rstrip(";"):
            raise ValueError("Chỉ nhận một câu đọc dữ liệu")
        sql = re.sub(
            r"`" + re.escape(NGUON) + r"\.([A-Za-z_0-9]+)`", lambda m: bang_da_loc(source, m[1], day, cols), sql,
            flags=re.I,
        )
        return [{k: kieu_python(v) for k, v in row.items()} for row in client.query(sql).result()]

    return query


def tu_tep(folder, tmp, ma, day):
    for p in folder.rglob("*"):
        if p.is_file():
            out = tmp / p.relative_to(folder)
            out.parent.mkdir(parents=True, exist_ok=True)
            if p.suffix == ".gz":
                out.with_suffix("").write_bytes(gzip.decompress(p.read_bytes()))
            else:
                shutil.copyfile(p, out)
    meta = read_json(tmp / "meta.json")
    if (meta.get("ticker"), meta.get("data_as_of")) != (ma, day):
        raise ValueError(f"Sai mã hoặc ngày của mẫu {ma}")
    record = read_json(tmp / "qm/data/fetch.json")
    if record and record.get("data_as_of") != day:
        raise ValueError("Sai ngày BCTC")
    return dict(ticker=ma, data_as_of=day, sector_key=meta.get("sector_key"),
                bundle_dir=tmp / "bundle", qm=tmp / "qm", org=read_json(tmp / "qm/organization.json"))


def tu_fiin(tmp, ma, day, query):
    from .loi import fiin
    from .cau_hinh import NGOAI_LE

    org = fiin.build(query, ma, day, tmp / "bundle")
    sector = NGOAI_LE.get(ma, {}).get("sector_key") or fiin.NGANH.get(ma)
    return dict(ticker=ma, data_as_of=day, sector_key=sector,
                bundle_dir=tmp / "bundle", qm=tmp / "qm", org=org)
