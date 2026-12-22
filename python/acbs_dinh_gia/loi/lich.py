"""Lọc báo cáo theo ngày công bố, ghi lại các kỳ đủ điều kiện và năm ghép từ bốn quý."""

import csv
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import re
from ..cau_hinh import P


def ten(r, k):
    return k if k in r else k.title().replace("_", "")


def ngay_dung(r):
    def ngay(k):
        return (r.get(ten(r, k)) or "")[:10]

    try:
        end = date.fromisoformat(ngay("END_DATE"))
        pub = date.fromisoformat(ngay("PUBLIC_DATE"))
        upd = date.fromisoformat(ngay("UPDATE_DATE") or ngay("CREATE_DATE"))
    except ValueError:
        return None
    if end > pub or r.get(ten(r, "STATUS")) != "1":
        return None
    delay = P["tre_nam" if r[ten(r, "LENGTH_REPORT")] == "5" else "tre_quy"]
    return max(end + timedelta(days=delay), pub, upd).isoformat()


def nam(kind, rows):
    out = rows[-1].copy()
    if kind in ("is", "cf"):
        for k in out:
            if re.fullmatch("(?:IS|CF)[A-Z]+[0-9]+", k):
                values = [r[k] for r in rows]
                out[k] = str(sum(map(Decimal, values))) if all(x not in ("", None, "null") for x in values) else ""
    for name, val in (
        ("LENGTH_REPORT", "5"),
        ("LENGTH_SERIES", "12"),
        ("IS_AUDIT", "false" if kind.startswith("note") else "0"),
        ("SOURCE_NAME", "Ghép từ bốn quý"),
        ("START_DATE", out[ten(out, "YEAR_REPORT")] + "-01-01 00:00:00"),
    ):
        if ten(out, name) in out:
            out[ten(out, name)] = val
    for k in ("PUBLIC_DATE", "UPDATE_DATE", "CREATE_DATE"):
        col = ten(out, k)
        if col in out:
            out[col] = max((r[col] or "") for r in rows)
    return out


def ghep(tables, year):
    parts = {}
    for kind in ("is", "bs", "cf", "note", "notes"):
        tab = tables.get(kind, {})
        if (year, 5) in tab or (kind not in ("is", "bs") and not tab):
            continue
        flow = kind in ("is", "cf")
        rows = [tab.get((year, q)) for q in ((1, 2, 3, 4) if flow else (4,))]
        if not all(rows):
            if kind.startswith("note"):
                continue
            return {}
        if flow:
            if any(r.get("LENGTH_SERIES") not in ("", "3", "3.0") for r in rows):
                return {}
            scope = {(r.get("SOURCE_NAME") or "").lower() for r in rows}
            if any(re.search(r"hợp nhất|hợp nhất|hợp nhât|\bhn\b", s) for s in scope) and any(
                re.search(r"riêng|công ty mẹ|\bctm\b", s) for s in scope
            ):
                return {}
        if kind == "is":
            bank = "ISB38" in rows[0]
            if any(not r.get("ISA22") or not r.get("ISB38" if bank else "ISA3") for r in rows):
                return {}
        parts[kind] = nam(kind, rows)
    return parts


def _doc_da_cong_bo(folder, day, proof):
    """Đọc mọi `<mã>_<loại>.csv`, giữ bản mới nhất của mỗi kỳ đã dùng được tại `day`.

    Trả (tệp và cột theo (mã, loại), {mã: {loại: {(năm, kỳ): dòng}}}).
    """
    files, groups = {}, {}
    for path in sorted(Path(folder).glob("*_*.csv")):
        m, k = path.stem.rsplit("_", 1)
        tab = groups.setdefault(m, {}).setdefault(k, {})
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            files[m, k] = path, reader.fieldnames
            for r in reader:
                stamp = ngay_dung(r)
                # Chỉ bộ kiểm có ngày đã xác minh cho một kỳ báo cáo cụ thể.
                if proof and m.upper() == proof[0] and stamp and [
                    k, r.get("YEAR_REPORT"), r.get("LENGTH_REPORT"),
                    r.get("UPDATE_DATE", "")[:10], r.get("PUBLIC_DATE", "")[:10]
                ] == proof[1:]:
                    stamp = day
                if stamp and stamp <= day:
                    key = int(r[ten(r, "YEAR_REPORT")]), int(r[ten(r, "LENGTH_REPORT")])
                    if key not in tab or stamp >= ngay_dung(tab[key]):
                        tab[key] = r
    return files, groups


def _ghep_nam_con_thieu(tables):
    """Năm chưa có báo cáo năm thì ghép từ bốn quý. Rồi bỏ các kỳ sau năm gốc + quý III năm sau."""
    income = tables.get("is", {})
    last = max((y for y, q in income if q == 5), default=0)
    for y in sorted(y for y, q in income if q == 4 and y > last):
        parts = ghep(tables, y)
        if not parts:
            break
        for k, row in parts.items():
            tables[k][y, 5] = row
    last = max((y for y, q in income if q == 5), default=0)
    if last:
        # Khi quý IV chưa đủ để ghép năm, chỉ dùng đến quý III.
        for tab in tables.values():
            for key in list(tab):
                if key[0] > last + 1 or key == (last + 1, 4):
                    del tab[key]


def cat(folder, day, proof=None):
    """Ghi đè các CSV trong `folder` chỉ còn những kỳ đã công bố tại `day`. Tệp không còn dòng nào thì xoá."""
    files, groups = _doc_da_cong_bo(folder, day, proof)
    for m, tables in groups.items():
        _ghep_nam_con_thieu(tables)
        for k, tab in tables.items():
            path, cols = files[m, k]
            if not tab:
                path.unlink()
                continue
            with path.open("w", encoding="utf8", newline="") as f:
                w = csv.DictWriter(f, cols)
                w.writeheader()
                w.writerows(tab.values())
