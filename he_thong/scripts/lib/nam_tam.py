"""Năm vừa kết thúc đã có quý 4 mà chưa có báo cáo năm (thường từ cuối tháng 1 tới cuối tháng 3).

L1 (`quick_model/hybrid.py` make_plan) khi đó bỏ cả bốn quý đã công bố và tự đoán lại năm đã xong. Lớp nối xử lý trước khi gọi mô hình, cùng
luật với backtest G213:
1. Đủ bốn quý kết quả kinh doanh, lưu chuyển tiền tệ và bảng cân đối quý 4 thì cộng thành một dòng năm (dòng số dư lấy quý 4).
2. Chưa đủ thì bỏ các quý từ quý 4 năm đó trở đi, mô hình chạy theo quý gần nhất đã đủ số. Không để mô hình đoán lại năm đã kết thúc.
Tệp gốc ở data/ giữ nguyên, bản đã xử lý ở data_nam/. Không có năm nào như vậy thì trả đúng thư mục gốc, kết quả không đổi một byte."""
import csv
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

NGUON = "Ghép từ bốn quý"
TEN = {"is": "kết quả kinh doanh", "bs": "bảng cân đối", "cf": "lưu chuyển tiền tệ"}


def _ten(r, k):
    return k if k in r else k.title().replace("_", "")


def _doc(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def _ghi(path, cols, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)


def _ky(r):
    return int(float(r[_ten(r, "YEAR_REPORT")])), int(float(r[_ten(r, "LENGTH_REPORT")]))


def _co(x):
    return x not in ("", None, "null")


def dong_nam(kind, rows):
    """Một dòng năm từ các dòng quý: cộng luồng (is, cf), số dư lấy quý cuối; chỉ tiêu thiếu ở một quý thì để trống, không coi là 0."""
    out = rows[-1].copy()
    if kind in ("is", "cf"):
        for k in out:
            if re.fullmatch("(?:IS|CF)[A-Z]+[0-9]+", k):
                v = [r[k] for r in rows]
                out[k] = str(sum(map(Decimal, v))) if all(map(_co, v)) else ""
    for name, val in (("LENGTH_REPORT", "5"), ("LENGTH_SERIES", "12"), ("IS_AUDIT", "false" if kind.startswith("note") else "0"),
                      ("SOURCE_NAME", NGUON), ("START_DATE", out[_ten(out, "YEAR_REPORT")] + "-01-01 00:00:00")):
        if _ten(out, name) in out:
            out[_ten(out, name)] = val
    for name in ("PUBLIC_DATE", "UPDATE_DATE", "CREATE_DATE"):
        col = _ten(out, name)
        if col in out:
            out[col] = max((r[col] or "") for r in rows)
    return out


def _ghep(bang, year):
    """({bảng: dòng năm}, lý do chưa ghép được)."""
    parts = {}
    for kind in ("is", "bs", "cf", "note", "notes"):
        tab = bang.get(kind) or {}
        if (year, 5) in tab or (kind not in ("is", "bs") and not tab):
            continue
        quy = (1, 2, 3, 4) if kind in ("is", "cf") else (4,)
        thieu = [q for q in quy if (year, q) not in tab]
        if thieu:
            if kind.startswith("note"):
                continue
            return {}, f"thiếu {TEN[kind]} quý {', '.join(map(str, thieu))}/{year}"
        rows = [tab[year, q] for q in quy]
        if kind in ("is", "cf"):
            if any((r.get("LENGTH_SERIES") or "") not in ("", "3", "3.0") for r in rows):
                return {}, f"số quý của năm {year} không phải số ba tháng"
            nguon = {(r.get("SOURCE_NAME") or "").lower() for r in rows}
            if (any(re.search(r"hợp nhất|hợp nhất|hợp nhât|\bhn\b", s) for s in nguon)
                    and any(re.search(r"riêng|công ty mẹ|\bctm\b", s) for s in nguon)):
                return {}, f"các quý năm {year} lẫn báo cáo riêng và hợp nhất"
        if kind == "is":
            dt = "ISB38" if _co(rows[-1].get("ISB38")) and not _co(rows[-1].get("ISA3")) else "ISA3"
            if any(not _co(r.get("ISA22")) or not _co(r.get(dt)) for r in rows):
                return {}, f"thiếu doanh thu hoặc lợi nhuận của một quý năm {year}"
        parts[kind] = dong_nam(kind, rows)
    return parts, ""


def xu_ly(bang):
    """Sửa tại chỗ {bảng: {(năm, kỳ): dòng}} của một mã; trả {ghep: [năm], cho: năm|None, ly_do}."""
    ket = bang.get("is") or {}
    nam = max((y for y, q in ket if q == 5), default=0)
    out = {"ghep": [], "cho": None, "ly_do": ""}
    if not nam:
        return out
    while True:
        y = nam + 1
        if (y, 4) not in ket and not any(k[0] > y and k[1] <= 4 for k in ket):
            return out
        parts, why = _ghep(bang, y)
        if parts:
            for kind, row in parts.items():
                bang[kind][y, 5] = row
            out["ghep"].append(y)
            nam = y
            continue
        for tab in bang.values():
            for k in [k for k in tab if (k[0], k[1] if k[1] <= 4 else 0) >= (y, 4) or k[0] > y]:
                del tab[k]
        out.update(cho=y, ly_do=why)
        return out


def chuan_bi(folder):
    """(thư mục cho mô hình, {mã: kết quả xu_ly} các mã có xử lý)."""
    folder = Path(folder)
    dich = folder.with_name(folder.name + "_nam")
    tep, bang = {}, {}
    for path in sorted(folder.glob("*_*.csv")):
        ma, kind = path.stem.rsplit("_", 1)
        cols, rows = _doc(path)
        tep[ma, kind] = path, cols
        bang.setdefault(ma, {})[kind] = {_ky(r): r for r in rows}
    ket = {ma: r for ma, b in bang.items() if (r := xu_ly(b))["ghep"] or r["cho"]}
    if dich.exists():
        shutil.rmtree(dich)
    dich.with_suffix(".json").unlink(missing_ok=True)
    if not ket:
        return str(folder), {}
    shutil.copytree(folder, dich)
    for ma in ket:
        for kind, tab in bang[ma].items():
            path, cols = tep[ma, kind]
            if tab:
                _ghi(dich / path.name, cols, tab.values())
            else:
                (dich / path.name).unlink()
    dich.with_suffix(".json").write_text(json.dumps(ket, ensure_ascii=False), encoding="utf-8")
    return str(dich), ket


def co(folder, ma):
    """Cờ cho báo cáo: năm nào cộng từ bốn quý, năm nào còn chờ số."""
    path = Path(folder).with_name(Path(folder).name + "_nam.json")
    if not path.is_file():
        return []
    r = json.loads(path.read_text(encoding="utf-8")).get(ma.lower())
    if not r:
        return []
    out = []
    if r["ghep"]:
        out.append(dict(code="NAM_CONG_TU_BON_QUY", years=r["ghep"],
                        text=f"Số cả năm {', '.join(map(str, r['ghep']))} được cộng từ bốn quý đã công bố, trong lúc chờ báo cáo năm."))
    if r["cho"]:
        out.append(dict(code="CHO_DU_SO_CA_NAM", year=r["cho"],
                        text=f"Chưa đủ số của năm {r['cho']}. Dự phóng dùng các quý trước đó đã đủ số."))
    return out
