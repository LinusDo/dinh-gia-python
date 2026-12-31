"""Đọc báo cáo FIIN, quy đổi cổ tức theo số cổ phiếu và trả dự phóng L1."""
import calendar
import csv
import datetime as dt
import logging
import math
import os
import re
from pathlib import Path
from decimal import Decimal, InvalidOperation
from concurrent.futures import ThreadPoolExecutor
from ..du_phong import bao_cao_acbs, cong_ty_me
from ..du_phong.du_lieu import SUFFIX, data_contract, ten_cot
from ..du_phong.dem import tinh
from ..cau_hinh import P, doc
from . import lich

LOG = logging.getLogger("acbs_dinh_gia")
T = "`data-prod-cura.FIIN."
DATE_COLUMNS = ("START_DATE", "END_DATE", "PUBLIC_DATE", "CREATE_DATE", "UPDATE_DATE")
PERIOD_END_MONTH = {1: 3, 2: 6, 3: 9, 4: 12, 5: 12, 6: 6, 9: 9}
PLANS = doc("loi/co_tuc")


class ThieuTepL1(ValueError):
    """Nguồn CSV không có báo cáo kết quả kinh doanh để dự phóng."""


def _sql(table, spec, ticker, as_of):
    # Bảng thuyết minh đặt tên cột kiểu "YearReport", các bảng khác kiểu "YEAR_REPORT".
    cot = {ten_cot(c): c for c in spec["metadata_columns"]}
    ma, nam, ky, cong_bo, sua = (cot[k] for k in ("TICKER", "YEAR_REPORT", "LENGTH_REPORT", "PUBLIC_DATE", "UPDATE_DATE"))
    ident = spec["id_column"]
    cols = [f"FORMAT_TIMESTAMP('%F %T', {c}) AS {c}" if ten_cot(c) in DATE_COLUMNS else c
            for c in (ident, *spec["metadata_columns"], *spec["item_columns"])]
    # Lấy bản mới nhất đến ngày chốt, thiếu thì dùng bản đầu tiên.
    order = f"IF(DATE({sua}) <= '{as_of}', {sua}, NULL) DESC NULLS LAST, {sua} ASC NULLS LAST, {ident} DESC"
    return (f"SELECT {', '.join(cols)} FROM {T}{table}` WHERE {ma} = '{ticker}' AND {cot['STATUS']} = 1 "
            f"AND {nam} >= {int(P['nam_dau'])} AND ({cong_bo} IS NULL OR DATE({cong_bo}) <= '{as_of}') "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {nam}, {ky} ORDER BY {order}) = 1")


def _ended(row, as_of):
    row = {ten_cot(k): v for k, v in row.items()}
    try:
        year, length = int(float(row["YEAR_REPORT"])), int(float(row["LENGTH_REPORT"]))
    except (TypeError, ValueError):
        return False
    month = PERIOD_END_MONTH.get(length)
    return month is not None and dt.date(year, month, calendar.monthrange(year, month)[1]) <= as_of


def _fetch(query, ticker, contract, data_as_of, target):
    files = {tb: os.path.join(target, f"{ticker.lower()}_{SUFFIX[tb]}.csv") for tb in contract}
    as_of = dt.date.fromisoformat(data_as_of)
    sqls = {tb: _sql(tb, spec, ticker, data_as_of) for tb, spec in contract.items()}

    def fetch(tb):
        try:
            return query(sqls[tb])
        except Exception as loi:  # noqa: BLE001 - bảng không bắt buộc lỗi thì mô hình vẫn chạy với số L1
            if not contract[tb].get("optional"):
                raise
            LOG.warning("Không lấy được %s của %s: %s: %s", tb, ticker, type(loi).__name__, loi)
            return []

    with ThreadPoolExecutor(len(sqls)) as pool:
        fetched = dict(zip(sqls, pool.map(fetch, sqls)))
    for tb, spec in contract.items():
        rows = [r for r in fetched[tb] if _ended(r, as_of)]
        if not rows:
            continue
        header = [spec["id_column"], *spec["metadata_columns"], *spec["item_columns"]]
        with open(files[tb] + ".tmp", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, header, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({k: "" if r.get(k) is None else r.get(k) for k in header} for r in rows)
        os.replace(files[tb] + ".tmp", files[tb])


def _bundle(snap, name):
    return os.path.join(snap["bundle_dir"], name)


def _share_splits(snap):
    splits = set()
    try:
        with open(_bundle(snap, "share_issues.csv"), newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ex = (r.get("exright_date") or "").strip()
                method = (r.get("method") or "").strip().lower()
                if not ex or ex > snap["data_as_of"] or method not in ("div", "bonus"):
                    continue
                try:
                    ratio = Decimal(r.get("exercise_ratio") or "")
                    price = Decimal(r.get("issue_price") or "")
                except InvalidOperation:
                    continue
                if ratio.is_finite() and ratio > 0 and price == 0:
                    splits.add((ex, method, ratio))
    except FileNotFoundError:
        return None
    return sorted(splits)


def _dividend_splits(snap):
    splits = {}
    for ex, _, ratio in _share_splits(snap) or []:
        splits[ex] = splits.get(ex, Decimal(0)) + ratio
    return splits


def _current_dps(amount, day, splits):
    factor = Decimal(1)
    for ex, ratio in splits.items():
        if ex >= day:
            factor *= 1 + ratio
    return float(amount / factor)


def _dividend_rows(snap):
    try:
        with open(_bundle(snap, "dividends.csv"), newline="", encoding="utf-8-sig") as f:
            rows = [r for r in csv.DictReader(f) if r.get("ex_right_date") and r["ex_right_date"] <= snap["data_as_of"]]
    except FileNotFoundError:
        return []
    splits = _dividend_splits(snap)
    for r in rows:
        r["dps"] = _current_dps(Decimal(r.get("value_per_share") or "0"), r["ex_right_date"], splits)
    return rows


def dividend(snap, *, paid_only=False):
    by_year = {}
    for r in _dividend_rows(snap):
        paid = r.get("payment_date") or ""
        eligible = (re.fullmatch(r"\d{4}-\d{2}-\d{2}", paid) and paid <= snap["data_as_of"]
                    and re.fullmatch(r"\d{4}", r.get("source_year") or "") and math.isfinite(r["dps"]) and r["dps"] > 0)
        if r.get("source_year") and (not paid_only or eligible):
            by_year.setdefault(r["source_year"], []).append(r)
    if not by_year:
        return 0.0, None
    current = int(snap["data_as_of"][:4])
    year = max(by_year)
    if int(year) < current - 2:
        return 0.0, None
    totals = {y: sum(r["dps"] for r in rs) for y, rs in by_year.items()}
    rounds = {str(r.get("duration") or "").strip().upper() for r in by_year[year]}
    # Một năm có thể chốt bằng đợt đánh số vào năm sau, như IDC trả đợt 2/2025 vào tháng 7/2026.
    paid_after_year = len(rounds) > 1 and any(r["ex_right_date"][:4] > year for r in by_year[year])
    previous = str(int(year) - 1)
    if (not paid_after_year and int(year) >= current - 1
            and rounds and all(re.fullmatch(r"P\d+", code) for code in rounds)
            and previous in totals and totals[year] < totals[previous]):
        for y in sorted(by_year, reverse=True):
            if y >= year or int(y) < current - 2:
                continue
            paid_rounds = {str(r.get("duration") or "").strip().upper() for r in by_year[y]}
            if "YY" in paid_rounds or len({code for code in paid_rounds if re.fullmatch(r"P\d+", code)}) > 1:
                year = y
                break
    return totals[year], year


def dividend_events(snap):
    return [{"ex": r["ex_right_date"], "dps": r["dps"]} for r in _dividend_rows(snap)]


def dataset(snap, query, fam):
    """Chốt báo cáo hợp nhất tại ngày chạy. Mã công ty mẹ đang bật thì lấy thêm BCTC công ty con vào cùng thư mục,
    kể cả công ty con không nằm trong danh mục chạy (VEF, VNB, MML, MSR)."""
    ma, day = snap["ticker"], snap["data_as_of"]
    path = Path(snap["qm"]) / "data"
    path.mkdir(parents=True, exist_ok=True)
    if query is not None:
        _fetch(query, ma, data_contract(fam), day, path)
        for con, nhom in cong_ty_me.cong_ty_con(ma).items():
            _fetch(query, con, data_contract(nhom), day, path)
    elif not list(path.glob("*_is.csv")):
        raise ThieuTepL1(f"Thiếu đầu vào L1 của {ma}")
    lich.cat(path, day, snap.get("proof"))
    return str(path)


def chinh_sach(snap, basis):
    # Chỉ nhận kế hoạch đã duyệt và đã có tin tại ngày chạy.
    plans = {}
    day = snap["data_as_of"]
    splits = _dividend_splits(snap)
    for year, stamp, approved, dps in PLANS.get(snap["ticker"], []):
        if stamp <= day and (not approved or approved <= day) and stamp >= plans.get(year, ("",))[0]:
            plans[year] = stamp, _current_dps(Decimal(str(dps)), stamp, splits)
    paid, source_year = dividend(snap, paid_only=True)
    if not plans and not paid:
        return None
    events = [e for e in dividend_events(snap) if math.isfinite(e["dps"]) and e["dps"] > 0]
    return dict(shares=basis["million"] * 1e6, shares_source="FIIN RTD3",
                plans={y: r[1] for y, r in plans.items()}, paid_dps=paid or None, paid_source_year=source_year, events=events)


def forecast(snap, query, fam):
    ma = snap["ticker"]
    folder = Path(dataset(snap, query, fam))
    so_acbs = bao_cao_acbs.con_han(ma, snap["data_as_of"]) if fam == "bank" else {}
    model = tinh(folder, ma, fam, P["nam_du_phong"], chinh_sach(snap, snap["basis"]), snap.get("cache"), so_acbs or None)
    me = model.get("cong_ty_me")
    if me and me["ap_dung"]:
        con = ", ".join(f"{c['ma']} {c['ty_le']:.2%}".replace(".", ",") for c in me["cong_ty_con"])
        cat = f"; từ {me['cat_tu']} mô hình {me['vo']} vỡ nên để trống" if me["cat_tu"] else ""
        LOG.info("Công ty mẹ %s: cộng %s và phần còn lại bình quân %s quý%s", ma, con, me["so_quy"], cat)
    elif me:
        LOG.warning("Công ty mẹ %s: lùi về dự phóng trực tiếp vì %s", ma, me["ly_do"])
    return model
