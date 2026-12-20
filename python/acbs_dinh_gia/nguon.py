"""Đọc dữ liệu theo mã và ngày từ CSV hoặc FIIN, trả bộ đầu vào cho bước tính."""

from datetime import date, datetime
from decimal import Decimal
import gzip
import shutil
import re
from .cau_hinh import NGUON, dataset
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


def bigquery(client, source, day, cols):
    dataset(source)
    date.fromisoformat(day)

    def table(match):
        name = match[1]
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
            from .cau_hinh import P

            if "PUBLICDATE" not in c or not dates:
                raise ValueError("Thiếu ngày công bố hoặc sửa báo cáo")
            tests.append(
                f"DATE_ADD(DATE({c['ENDDATE']}),INTERVAL {P['tre_quy']} DAY)<=DATE '{day}'"
            )
            tests.append(f"DATE({c['ENDDATE']})<=DATE({c['PUBLICDATE']})")
        if not tests:
            return full
        return f"(SELECT * FROM {full} WHERE {' AND '.join(tests)})"

    def native(x):
        if isinstance(x, dict):
            return {k: native(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [native(v) for v in x]
        if isinstance(x, (datetime, date)):
            return x.isoformat()
        if isinstance(x, Decimal):
            return str(x)
        return x

    def query(sql, **kw):
        if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or ";" in sql.rstrip().rstrip(
            ";"
        ):
            raise ValueError("Chỉ nhận một câu đọc dữ liệu")
        sql = re.sub(
            r"`" + re.escape(NGUON) + r"\.([A-Za-z_0-9]+)`", table, sql, flags=re.I
        )
        return [
            {k: native(v) for k, v in row.items()} for row in client.query(sql).result()
        ]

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
