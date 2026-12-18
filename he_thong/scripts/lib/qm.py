"""Z2 on the analysis desk's L1 model (vendor/quick_model, flow.json z2.quick_model): forecast, then valuation the model chooses.

The raw statements come from FIIN in the model's data contract: STATUS = 1, published on or before data_as_of, period ended by
then. FIIN keeps one version of IS/BS/CF per period, so a rerun of a past date gets later revisions and can miss a quarter whose
publish date moved to its audited report; the notes tables keep versions and take the newest one updated by data_as_of.
Runs live under runs/<sid>/z2/qm/store, synced like every job file.
"""
import calendar
import hashlib
import csv
import datetime as dt
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from statistics import median

from lib.label import PHAT_LAI_G87
from lib import config, fiin, job, nam_tam, so_co_phieu, ztools
from lib.roles import FLOW, resolve

QM = FLOW["z2"]["quick_model"]
T = "`data-prod-cura.FIIN."
DATE_COLUMNS = ("START_DATE", "END_DATE", "PUBLIC_DATE", "CREATE_DATE", "UPDATE_DATE",
                "StartDate", "EndDate", "PublicDate", "CreateDate", "UpdateDate")
PERIOD_END_MONTH = {1: 3, 2: 6, 3: 9, 4: 12, 5: 12, 6: 6, 9: 9}
_tools = {}


def tools():
    """The vendored package, imported on first use so a broken copy only fails the L1 path."""
    if not _tools:
        sys.path.insert(0, os.path.join(config.VENDOR, "quick_model"))
        from quick_model import service
        from quick_model_tools import common, forecast_tool, valuation_tool
        _tools.update(service=service, common=common, forecast=forecast_tool, valuation=valuation_tool)
    return _tools


def organization(snap):
    """COM_TYPE_CODE and ICB_CODE of the ticker's current ORGANIZATION row (what the tool routes by), fetched once per job."""
    record = os.path.join(folder(snap["snapshot_id"]), "organization.json")
    if os.path.exists(record):
        with open(record) as f:
            return json.load(f)
    rows = fiin.query(f"SELECT COM_TYPE_CODE, ICB_CODE FROM {T}ORGANIZATION` WHERE TICKER = '{snap['ticker']}' AND STATUS = 1 "
                      "QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY UPDATE_DATE DESC NULLS LAST) = 1")
    org = {"com_type_code": (rows[0].get("COM_TYPE_CODE") if rows else None) or "",
           "icb_code": (rows[0].get("ICB_CODE") if rows else None) or ""}
    if org["com_type_code"]:  # lô 38: ORGANIZATION rỗng không lưu (lần sau truy vấn lại), không để mã COMPANY rơi nhầm nhánh khác
        with open(record, "w") as f:
            json.dump(org, f)
    return org


def family(snap):
    """(L1 family, None) when the tool's own routing takes the ticker, else (None, why): the tool refuses securities,
    insurance and ICB 86xx outside 8633, 8637 (FAMILY_UNSUPPORTED) until the model has them. l1-v273: CT + ICB 8633, 8637 is
    `real_estate` (L1 v2.7.3; tool key ROUTING real_estate_on, on by default); its value stays on the no-forecast branch
    (lib/khong_du_phong.bds_giu)."""
    t = tools()
    org = organization(snap)
    try:
        return t["forecast"].route(snap["ticker"], org["com_type_code"], org["icb_code"]), None
    except t["common"].Refuse as refusal:
        return None, f"{refusal.code}: " + "; ".join(why for _, why in refusal.missing)


def folder(sid, *parts):
    target = os.path.join(config.ROOT, "runs", sid, "z2", "qm", *parts)
    os.makedirs(target, exist_ok=True)
    return target


def reason_text(out):
    """One line of why a tool call did not give a result, whatever shape the tool used."""
    parts = [m.get("why", "") for m in out.get("missing") or []] or (out.get("result") or {}).get("reasons") or []
    return "; ".join(parts) or out.get("detail") or out.get("code") or "không rõ lý do"


def _sql(table, spec, ticker, as_of):
    meta = spec["metadata_columns"]
    camel = "Ticker" in meta
    name = dict(zip(("ticker", "year", "length", "public", "status", "update"),
                    ("Ticker", "YearReport", "LengthReport", "PublicDate", "Status", "UpdateDate") if camel else
                    ("TICKER", "YEAR_REPORT", "LENGTH_REPORT", "PUBLIC_DATE", "STATUS", "UPDATE_DATE")))
    cols = [f"FORMAT_TIMESTAMP('%F %T', {c}) AS {c}" if c in DATE_COLUMNS else c
            for c in (spec["id_column"], *meta, *spec["item_columns"])]
    update, ident = name["update"], spec["id_column"]
    # The newest version updated by data_as_of, else the oldest one (rows loaded later keep their first values).
    order = f"IF(DATE({update}) <= '{as_of}', {update}, NULL) DESC NULLS LAST, {update} ASC NULLS LAST, {ident} DESC"
    return (f"SELECT {', '.join(cols)} FROM {T}{table}` WHERE {name['ticker']} = '{ticker}' AND {name['status']} = 1 "
            f"AND {name['year']} >= {int(QM['first_year'])} AND ({name['public']} IS NULL OR DATE({name['public']}) <= '{as_of}') "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY {name['year']}, {name['length']} ORDER BY {order}) = 1"), name


def _ended(row, name, as_of):
    try:
        year, length = int(float(row[name["year"]])), int(float(row[name["length"]]))
    except (TypeError, ValueError):
        return False
    month = PERIOD_END_MONTH.get(length)
    return month is not None and dt.date(year, month, calendar.monthrange(year, month)[1]) <= as_of


def _fetch(ticker, contract, data_as_of, target, required=True):
    """BCTC của `ticker` trong hợp đồng dữ liệu `contract` vào target/<mã>_<is|bs|cf|note|notes>.csv; trả {bảng: lý do} các bảng bỏ ra. Bảng
    không bắt buộc (hay mọi bảng khi `required` false: BCTC công ty con) lỗi hoặc rỗng thì bỏ ra và nêu lý do."""
    t = tools()
    files = {tb: os.path.join(target, f"{ticker.lower()}_{t['forecast'].SUFFIX[tb]}.csv") for tb in contract}
    as_of = dt.date.fromisoformat(data_as_of)
    sqls = {tb: _sql(tb, spec, ticker, data_as_of) for tb, spec in contract.items()}

    def fetch(tb):
        try:
            return fiin.query(sqls[tb][0])
        except Exception as error:  # noqa: BLE001 - an optional table is not worth the run
            if required and contract[tb]["required"]:
                raise
            return error

    with ThreadPoolExecutor(len(sqls)) as pool:
        fetched = dict(zip(sqls, pool.map(fetch, sqls)))
    left_out = {}
    for tb, spec in contract.items():
        if isinstance(fetched[tb], Exception):
            left_out[tb] = f"lỗi truy vấn: {fetched[tb]}"[:200]
            continue
        rows = [r for r in fetched[tb] if _ended(r, sqls[tb][1], as_of)]
        if not rows:
            left_out[tb] = "không có kỳ nào đến ngày dữ liệu"
            continue
        header = [spec["id_column"], *spec["metadata_columns"], *spec["item_columns"]]
        with open(files[tb] + ".tmp", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, header, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({k: "" if r.get(k) is None else r.get(k) for k in header} for r in rows)
        os.replace(files[tb] + ".tmp", files[tb])
    return left_out


def cong_ty_con(ticker):
    """Lô 8 (L1 v2.7.6): {mã công ty con: nhóm BCTC} mà mô hình cần BCTC kèm theo khi dự phóng mã công ty mẹ (quick_model/config/holdings.json,
    hiện VIC: VHM, VPL, VEF, VNB); {} với mã khác."""
    return tools()["forecast"].holding_subs(ticker)


def dataset(snap, fam):
    """(folder, left out): runs/<sid>/z2/qm/data/<ticker>_<is|bs|cf|note|notes>.csv for the family, fetched once per job
    (fetch.json says which tables). An optional table that fails or is empty is left out and named; the model runs without it.
    Lô 8 (10/12/2026, PROVISIONAL): mã công ty mẹ kéo kèm BCTC mọi công ty con khai báo (cong_ty_con) vào cùng thư mục, cùng ngày dữ liệu, cùng
    luật kỳ; công ty con thiếu bảng hay lỗi không chặn (mô hình để công ty con đó trong phần còn lại), lý do ghi ở fetch.json `cong_ty_con`.
    fetch.json của job dựng trước lô 8 không có khoá đó thì kéo bổ sung phần công ty con."""
    t = tools()
    sid, ticker = snap["snapshot_id"], snap["ticker"]
    target = folder(sid, "data")
    record = os.path.join(target, "fetch.json")
    subs = cong_ty_con(ticker)
    if os.path.exists(record):
        with open(record) as f:
            rec = json.load(f)
        if not subs or "cong_ty_con" in rec:
            return target, rec["left_out"]
    else:
        rec = {"data_as_of": snap["data_as_of"],
               "left_out": _fetch(ticker, t["service"].data_contract(fam), snap["data_as_of"], target)}
    if subs:  # lần lượt từng công ty con (mỗi công ty con các bảng song song như mã chính): không dồn quá 4 truy vấn cùng lúc
        rec["cong_ty_con"] = {s: {"family": fam_s, "left_out": _fetch(s, t["service"].data_contract(fam_s), snap["data_as_of"], target,
                                                                       required=False)} for s, fam_s in subs.items()}
    with open(record, "w") as f:
        json.dump(rec, f, ensure_ascii=False)
    return target, rec["left_out"]


def market():
    """rf, ERP and their terms from the owner's market config (ztools valuation.market): one source for Z2."""
    with open(os.path.join(ztools.package_path(), QM["market"])) as f:
        doc = json.load(f)
    values = {k: float(doc["params"][k]["value"]) for k in ("rf", "erp")}
    return values, {"currency": doc.get("currency"), "status": doc.get("status"), "decided": doc.get("decided")}


UNCONFIRMED = FLOW["z2"].get("share_basis_unconfirmed") or {}
EXTRA_FLAGS = "_extra_flags"  # khoá riêng của valuation_input: cờ của lớp nối đi kèm kết quả công cụ định giá, không gửi vào công cụ


def _vi_int(n):
    return f"{int(n):,}".replace(",", ".")


def unconfirmed_basis(doc, as_of):
    """({million, source, basis, flags}, None) khi share basis còn chờ chuyên viên xác nhận và khoá z2.share_basis_unconfirmed bật
    (PROVISIONAL): số cổ phiếu lưu hành ngày dữ liệu của FIIN mà share basis đọc từ bundle (`shares_reported`, market_snapshot.json
    shares_outstanding), ngày phải bằng `as_of`. Kèm cờ SHARE_BASIS_UNCONFIRMED (số, ngày, số sau sự kiện nếu có). (None, lý do) khi khoá
    tắt hoặc không có số đó."""
    if not UNCONFIRMED.get("enabled"):
        return None, "khoá z2.share_basis_unconfirmed tắt"
    rep = doc.get("shares_reported") or {}
    shares, day = rep.get("value"), rep.get("date")
    if not isinstance(shares, (int, float)) or isinstance(shares, bool) or shares <= 0 or day != as_of:
        return None, f"share_basis không có số cổ phiếu lưu hành ngày {as_of} (shares_reported: {day}, {shares})"
    post = ((doc.get("candidates") or {}).get("post") or {}).get("shares")
    events = ", ".join(sorted({e.get("type") for e in doc.get("events") or [] if e.get("type")}))
    text = (f"số cổ phiếu chưa được chuyên viên xác nhận (share_basis {doc.get('basis')}"
            + (f": sự kiện {events} chưa hoàn tất" if events else "") + f"); tạm dùng {_vi_int(shares)} cổ phiếu lưu hành ngày {as_of} "
            "của FIIN" + (f", sau sự kiện là {_vi_int(post)} cổ phiếu" if post and post != shares else "")
            + "; chuyên viên xác nhận số khác thì Z2 tính lại")
    flag = {"code": UNCONFIRMED.get("flag") or "SHARE_BASIS_UNCONFIRMED", "text": text, "shares": shares, "date": as_of,
            **({"shares_after_events": post} if post and post != shares else {})}
    return {"million": shares / 1e6, "source": f"số cổ phiếu lưu hành FIIN ngày {as_of}, chưa xác nhận (share_basis {doc.get('basis')})",
            "basis": "unconfirmed", "flags": [flag]}, None


def share_basis(state, as_of):
    """({million, source, basis[, flags]}, None) from the confirmed share basis of the job, or (None, why). A basis still waiting for the
    analyst falls back to the FIIN count of the data date when z2.share_basis_unconfirmed is on (PROVISIONAL, unconfirmed_basis).
    Lô 4: gói của vai thiếu share basis vì ZT-04 dừng SHARE_COUNT_CONFLICT (ORGANIZATION đã cộng đợt phát hành chưa niêm yết) thì
    lib/so_co_phieu áp luật NIEM_YET_HIEU_LUC_TAI_NGAY_DU_LIEU (gói dựng trước lô 4 được bổ sung ở đây); share basis đó mang cờ
    SO_CP_GHI_DE_CHO_PHAT_HANH_MOI."""
    source = FLOW["z2"]["inputs"]["share_basis"]
    file, lacking = resolve(source, state, need_pass=False)
    if lacking:
        file = so_co_phieu.bo_sung((state.get(source["from"]) or {}).get("pack_dir"))
        if not file:
            return None, "chưa có share_basis của vai " + ", ".join(lacking)
    with open(file) as f:
        doc = json.load(f)
    if doc.get("schema") != "share_basis.output@1":
        return None, f"share_basis schema {doc.get('schema')!r} không phải share_basis.output@1"
    if doc.get("valid_until") and doc["valid_until"] < as_of:
        return None, f"share_basis hết hạn {doc['valid_until']} trước ngày định giá {as_of}"
    extra = so_co_phieu.co(file)  # [] với mã không xung đột: kết quả như trước lô 4
    if doc.get("basis") not in ("pre", "post") or not doc.get("shares_used"):
        basis, why = unconfirmed_basis(doc, as_of)
        if basis:
            return ({**basis, "flags": [*extra, *basis["flags"]]} if extra else basis), None
        return None, f"share_basis {doc.get('basis')!r} chưa chốt số cổ phiếu (chờ chuyên viên xác nhận; {why})"
    when = (doc.get("dates") or {}).get("count_date")
    out = {"million": doc["shares_used"] / 1e6, "source": f"share_basis {doc['basis']} ({when})", "basis": doc["basis"]}
    if extra:
        if extra[0]["code"] == so_co_phieu.CO_QUYEN:
            out["source"] += " · đã điều chỉnh theo quyền nhận cổ phiếu"
        else:
            out["source"] += "; chưa cộng đợt phát hành chưa niêm yết tại ngày dữ liệu"
        out["flags"] = extra
    return out, None


def _bundle(snap, name):
    return os.path.join(snap["bundle_dir"], name)


def _share_splits(snap):
    """Các đợt cổ tức cổ phiếu và cổ phiếu thưởng đã qua ngày hưởng quyền. None khi thiếu tệp."""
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


def dividend_basis(snap):
    """Ghi chú cơ sở cổ tức và cờ khi thiếu dữ liệu phát hành cổ phiếu."""
    splits = _share_splits(snap)
    if splits is None:
        flag = {"code": "DIVIDEND_SHARE_ISSUES_MISSING", "text": "thiếu dữ liệu phát hành cổ phiếu để quy đổi cổ tức tiền"}
        return "", [flag]
    return "Cổ tức tiền đã quy đổi theo số cổ phiếu hiện tại.", []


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


def _dividend_rows(snap, normalize=True):
    """Cổ tức từng đợt tính theo số cổ phiếu ngày dữ liệu."""
    try:
        with open(_bundle(snap, "dividends.csv"), newline="", encoding="utf-8-sig") as f:
            rows = [r for r in csv.DictReader(f) if r.get("ex_right_date") and r["ex_right_date"] <= snap["data_as_of"]]
    except FileNotFoundError:
        return []
    splits = _dividend_splits(snap) if normalize else {}
    for r in rows:
        r["dps"] = _current_dps(Decimal(r.get("value_per_share") or "0"), r["ex_right_date"], splits)
    return rows


def dividend(snap, *, keep_latest=False, normalize=True, paid_only=False):
    """Cổ tức tiền mỗi cổ phiếu và năm nguồn, xét các đợt đã qua ngày giao dịch không hưởng quyền."""
    by_year = {}
    for r in _dividend_rows(snap, normalize):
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
    if (not keep_latest and not (normalize and paid_after_year) and int(year) >= current - 1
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


def dividend_events(snap, *, normalize=True):
    """[{ex, dps}] các đợt cổ tức tiền có ngày GDKHQ tới ngày dữ liệu (bundle dividends.csv), để công cụ định giá không trừ lại phần cổ tức
    năm đầu đã nằm trong vốn chủ quý thực tế cuối (việc 7c, 09/12/2026). [] khi bundle không có tệp."""
    return [{"ex": r["ex_right_date"], "dps": r["dps"]} for r in _dividend_rows(snap, normalize)]


def _plan_cash_dps(snap):
    """Số đồng/cp đã công bố trong D2. Với dòng tỷ lệ, dùng số đồng/cp ghi trong câu nguồn."""
    plans = {}
    equivalent = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[. ]\d{3})+|\d+)(?:,\d+)?(?=\s*(?:đồng|VND)\s*"
                            r"(?:/\s*|(?:cho\s+)?mỗi\s+)(?:cp|cổ phiếu)\b)", re.I)
    path = os.path.join(config.REFERENCES, "ke-hoach-nam.csv")
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("ma") != snap["ticker"] or row.get("chi_tieu") not in ("dividend_cash", "co_tuc_tien"):
                    continue
                if (row.get("trang_thai") or "dang_dung") != "dang_dung" or row.get("tinh_chat") == "de_xuat":
                    continue
                year, news, approved = row.get("nam") or "", row.get("ngay_tin") or row.get("ngay"), row.get("ngay")
                if not (re.fullmatch(r"\d{4}", year) and news and news <= snap["data_as_of"]
                        and (not approved or approved <= snap["data_as_of"]) and row.get("nguon")):
                    continue
                unit, value = (row.get("don_vi") or "").strip().lower(), row.get("gia_tri")
                if row.get("moc") == "không chia":
                    value = "0"
                elif unit == "%" and value:
                    amounts = set(equivalent.findall(row.get("trich_dan") or ""))
                    value = amounts.pop().replace(".", "").replace(" ", "").replace(",", ".") if len(amounts) == 1 else None
                elif unit not in ("đồng/cp", "đồng/cổ phiếu", "vnd/cp", "vnd/share"):
                    continue
                try:
                    dps = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(dps) and dps >= 0 and (year not in plans or plans[year][0] <= news):
                    plans[year] = (news, dps)
    except FileNotFoundError:
        pass
    splits = _dividend_splits(snap) if plans else {}
    return {year: _current_dps(Decimal(str(dps)), news, splits) for year, (news, dps) in plans.items()}


def dividend_policy(snap, basis=None):
    """Ưu tiên D2 theo năm. Các năm còn lại dùng mức chi thực trả gần nhất nếu có."""
    plans = _plan_cash_dps(snap)
    paid, source_year = dividend(snap, paid_only=True)
    if not plans and not paid:
        return None
    if basis:
        shares, source = basis["million"] * 1e6, basis["source"]
    else:
        try:
            with open(_bundle(snap, "market_snapshot.json"), encoding="utf-8") as f:
                market = json.load(f)
        except (OSError, ValueError):
            return None
        day = market.get("ratio_date") or market.get("price_date")
        shares, source = market.get("shares_outstanding"), "Số cổ phiếu lưu hành tại ngày dữ liệu"
        if not day or day > snap["data_as_of"]:
            return None
    if not isinstance(shares, (int, float)) or not math.isfinite(shares) or shares < 1:
        return None
    events = [{"ex": r["ex_right_date"], "dps": r["dps"]}
              for r in _dividend_rows(snap) if math.isfinite(r["dps"]) and r["dps"] > 0]
    return {"shares": shares, "shares_source": source, "plans": plans, "paid_dps": paid if paid else None,
            "paid_source_year": source_year, "events": events}


def dau_vao_dinh_gia(snap):
    """Khóa đúng phiên RTD35, RTD3, quyền và lịch sử dùng cho cả hai vai."""
    day = snap["data_as_of"]
    with open(_bundle(snap, "market_snapshot.json"), encoding="utf-8") as f:
        market = json.load(f)
    if market.get("ticker", snap["ticker"]) != snap["ticker"]:
        raise ValueError("Sai mã ở bảng thị trường")
    for key in ("ratio_date", "price_date"):
        if (market.get(key) or "") > day:
            raise ValueError("Dữ liệu thị trường sau ngày chốt")
    hashes = {}
    for name in ("market_snapshot.json", "dividends.csv", "share_issues.csv", "valuation_history.csv",
                 "valuation_daily.csv", "fa_cong_bo.json", "shares_history.csv"):
        try:
            with open(_bundle(snap, name), "rb") as f:
                hashes[name] = hashlib.sha256(f.read()).hexdigest()
        except FileNotFoundError:
            continue
    return dict(ticker=snap["ticker"], day=day, ratio_date=market.get("ratio_date"),
                beta_2y=market.get("beta_2y"), shares=market.get("shares_outstanding"), sha256=hashes)


def beta(snap):
    """Beta hai năm của FIIN tại phiên tỷ số gần nhất không sau ngày chốt."""
    try:
        with open(_bundle(snap, "market_snapshot.json"), encoding="utf-8") as f:
            market = json.load(f)
        stamp = market.get("ratio_date") or market.get("price_date")
        if snap.get("data_as_of") and (not stamp or stamp > snap["data_as_of"]):
            return None
        if snap.get("ticker") and market.get("ticker", snap["ticker"]) != snap["ticker"]:
            return None
        return market.get("beta_2y")
    except (OSError, ValueError):
        return None


def forecast(snap, fam, *, l1=None):
    """forecast_tool op run with the brief view; the full run stays in the store. A usable run flagged SCOPE_SUSPECT (suspected
    change of consolidation scope) runs again with `rebase` (the tool's own remedy): its value carries REBASED for review."""
    t = tools()
    data_dir, left_out = dataset(snap, fam)
    data_dir, _ = nam_tam.chuan_bi(data_dir)  # quý 4 đã có mà chưa có báo cáo năm: cộng bốn quý, không để L1 đoán lại năm đã xong
    overlay = t["forecast"].l1_overlay
    l1 = overlay.options(l1)
    if l1["switches"]["02"] and not (l1.keys() & {"cash_dividend_per_share", "shares_outstanding", "dividend_policy"}):
        try:
            basis, _ = share_basis(job.run_state(snap["snapshot_id"]), snap["data_as_of"])
        except (OSError, ValueError):
            basis = None
        if policy := dividend_policy(snap, basis):
            l1["dividend_policy"] = policy
    inp = {"op": "run", "ticker": snap["ticker"], **organization(snap), "family": fam, "dataset_dir": data_dir,
           "store": folder(snap["snapshot_id"], "store"), "years": QM["years"], "view": "brief", "l1": l1}
    out = {**t["forecast"].run(inp), **({"left_out": left_out} if left_out else {})}
    brief = out.get("result") or {}
    if out.get("status") == "ok" and brief.get("usable"):
        codes = {r["code"] for r in t["forecast"].read(inp["store"], brief["run_id"])["flags"]}
        if "SCOPE_SUSPECT" in codes:
            out = {**t["forecast"].run({**inp, "rebase": True}), "rebased_from": brief["run_id"],
                   **({"left_out": left_out} if left_out else {})}
    return out


def blocking(snap, run_id):
    """The reasons that stop the valuation: only a run the model says is not usable; its flags travel with the value."""
    doc = tools()["forecast"].read(folder(snap["snapshot_id"], "store"), run_id)
    return [] if doc.get("usable") else [r["text"] for r in doc["reasons"]] or ["mô hình không có số"]


def von_gop_moi(snap, run_id, doc=None):
    from pathlib import Path
    from lib import dinh_gia_v2 as dg

    if not snap.get("bundle_dir"):
        return {}
    root = Path(snap["bundle_dir"])
    market = dg.read_json(root / "market_snapshot.json")
    if "equity_fiin_bn" not in market or not dg.CFG["von_gop_moi"]["bat"]:
        return {}
    if (market.get("ticker", snap.get("ticker")) != snap.get("ticker")
            or (market.get("ratio_date") or "") > snap["data_as_of"]):
        return dict(code="VON_FIIN_LECH_BCTC", text="Cần kiểm tra mã và phiên tỷ số của vốn chủ.")
    doc = doc or model_doc(snap, run_id)
    period = doc["meta"].get("last_reported_quarter")
    reports = dg.rows(root / "fundamentals_quarterly.csv") + dg.rows(root / "fundamentals_annual.csv")
    return dg.von_gop_moi(market, reports, period)


def valuation_input(snap, basis, run_id):
    """The valuation tool's input of a run, without a choice (basis from share_basis()). EPS is before the bonus and welfare
    fund (the tool flags it): FIIN's trailing EPS counts shares differently, so the share is not estimated from it."""
    try:
        price, _ = close(snap)
    except (OSError, RuntimeError):
        price = None
    flags = [*(basis.get("flags") or []), *dividend_basis(snap)[1]]
    capital = von_gop_moi(snap, run_id)
    if capital:
        flags.append(capital)
    flags += nam_tam.co(os.path.join(config.ROOT, "runs", snap["snapshot_id"], "z2", "qm", "data"), snap["ticker"])
    return {**({"capital_bn": capital["amount_bn"]} if capital.get("amount_bn") else {}),
            "run_id": run_id, "store": folder(snap["snapshot_id"], "store"), "valuation_date": snap["data_as_of"], "price": price,
            "multiples_csv": _bundle(snap, QM["multiples"]), "shares_million": basis["million"], "shares_source": basis["source"],
            "market": market()[0], "dps": dividend(snap)[0], "dividend_events": dividend_events(snap),
            **({"q2": config.LO9F_Q["q2"]} if config.LO9F_Q["q2"]["bat"] else {}),
            **({EXTRA_FLAGS: flags} if flags else {})}


def eps_bvps(snap, basis, run_id, *, decimals=0):
    """l1-v273: {eps, bvps} các năm dự phóng (3 năm đầu) của lượt L1 theo đúng phép của công cụ định giá (valuation_tool.Case: EPS năm đầu
    bỏ khoản một lần, BVPS trừ cổ tức đã chia; số cổ phiếu của `basis`), không cần lựa chọn phương pháp; như `eps`, `bvps` của kết quả
    định giá L1. Dùng cho bất động sản có dự phóng L1 mà giá trị theo nhánh không dự phóng (bài Định giá, F2 in EPS, BVPS, P/E, P/B năm
    dự phóng như phi tài chính). {} khi công cụ từ chối."""
    t = tools()
    inp = {k: v for k, v in valuation_input(snap, basis, run_id).items() if k != EXTRA_FLAGS}
    try:
        k = t["valuation"].Case(t["forecast"].read(inp["store"], run_id), inp)
    except t["common"].Refuse:
        return {}
    dstr = t["common"].dstr
    return {"eps": {y: dstr(k.eps[y], 0) for y in k.fc[:3]}, "bvps": {y: dstr(k.bvps[y], decimals) for y in k.fc[:3]}}


def valuation(inp, choice=None):
    """valuation_tool: the measure table without a choice, the value with one. Flags of the share basis (SHARE_BASIS_UNCONFIRMED) go
    first in the result's flags, so the value, the Z2 article and F2 carry them; the tool itself never sees them."""
    extra = inp.get(EXTRA_FLAGS) or []
    out = tools()["valuation"].run({**{k: v for k, v in inp.items() if k != EXTRA_FLAGS}, **({"choice": choice} if choice else {})})
    if extra and out.get("status") == "ok" and isinstance(out.get("result"), dict):
        codes = {f.get("code") for f in extra}
        out["result"]["flags"] = [*extra, *[f for f in out["result"].get("flags") or [] if f.get("code") not in codes]]
    return out


# Tăng trưởng dài hạn dùng chung cho phép đo định giá và kịch bản P/B.
DO_THEM_G = 0.03


def co_nam_ngoai_lai(snap, run_id):
    if not (run_id or "").startswith("qmt:"):
        return []
    rule = config.LO9F_Q["q2"]
    tool = tools()["valuation"]
    if not rule["bat"]:
        return tool.growth_flags(model_doc(snap, run_id))
    try:
        growth = tool.annual_growth(model_doc(snap, run_id))
    except (OSError, ArithmeticError, ValueError, KeyError, tools()["common"].Refuse):
        return [{"code": "NPAT_GROWTH_HISTORY_MISSING",
                 "text": "Chưa có dãy lợi nhuận công ty mẹ theo năm để đo độ lệch chuẩn tăng trưởng."}]
    return tool.growth_series_flags(growth, rule)


LAYER_CONFIG = "ztools/tools/zt75_forecast_run/config/forecast_run.config@0.1.0.json"


def _sha(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def standard_layer(snap, value, run_id):
    """The L1 value as ZT-27's standard layer (valuation_layer.result@1, the form ZT-75 writes): fa_price = FA3, the TA and
    the 12-month price left to ZT-27; methods, anchors and the hashes of what the value came from. Returns the file path."""
    sid = snap["snapshot_id"]
    with open(os.path.join(ztools.package_path(), LAYER_CONFIG)) as f:
        lay = json.load(f)["layer"]
    store = folder(sid, "store")
    run_file = os.path.join(store, run_id[4:], "run.json")
    drafted = os.path.join(config.ROOT, "drafts", sid, "z2.quick_model.json")
    inputs = [{"name": os.path.basename(p) if n is None else n, "sha256": _sha(p)}
              for n, p in (("quick_model_run", run_file), ("quick_model_value", drafted),
                           ("multiples", _bundle(snap, QM["multiples"]))) if os.path.exists(p)]
    doc = {"schema": lay["schema"], "layer_id": lay["layer_id"], "layer_version": f"quick_model ({QM['source']})",
           "ticker": snap["ticker"], "as_of": snap["data_as_of"], "status": "ok", "reason": None,
           "fa_price": float(value["value_per_share"]), "ta_price": None, "tp_12m": None,
           "blanks": [{"field": k, "code": lay["blanks"][k]["code"], "detail": lay["blanks"][k]["detail"]} for k in ("ta_price", "tp_12m")],
           "case": None, "weights": None,
           "methods": [{"id": m["id"], "weight": float(m["weight"]), "value": float(m["value"]), "label": m["id"],
                        "multiple": float(m["multiple"]) if m.get("multiple") else None,
                        "base": float(m["base"]) if m.get("base") else None} for m in value["methods"]],
           "anchors": {"unit": lay["unit"], "valuation_date": snap["data_as_of"], "run_id": run_id,
                       "eps": value.get("eps"), "bvps": value.get("bvps"), "range": value.get("range"),
                       "shares_million": value.get("shares_million"), "rule_status": value.get("rule_status")},
           "provenance": {"inputs": sorted(inputs, key=lambda i: i["name"])}, "visibility": lay["visibility"]}
    target = os.path.join(folder(sid, "layer"), "standard_layer.quick_model.json")
    with open(target, "w") as f:
        json.dump(doc, f, ensure_ascii=False)
    return target


if PHAT_LAI_G87:
    NOTE_12M = ("Giá 12 tháng của Z2: FA3 theo luật định giá tạm của mô hình L1 × trọng số trường hợp 3, ghép mục tiêu kỹ thuật. "
                "Đây là giá mục tiêu của mọi bản (quyết định D1, 30/11/2026); giá ruleset đã tắt.")
else:
    NOTE_12M = "Giá mục tiêu 12 tháng bằng giá trị cơ bản."


def kc1_thay_kc2(ta_path):
    """Lô 41b (PROVISIONAL, flow.json z2.ta_khong_kc2): mục tiêu kỹ thuật dự phòng khi ta_score.json không có kháng cự 2. Trả
    {ma, tu, co_so, kc1_lo, trang_thai} khi rr.target_3m trống với lý do `tu`, có zones.kc1 và rr.target_1m bằng zones.kc1.lo; None khi
    khoá tắt, có mục tiêu 3 tháng hoặc không đọc được tệp (không tự đặt mục tiêu nào khác)."""
    rule = FLOW["z2"].get("ta_khong_kc2") or {}
    if not rule.get("bat") or not ta_path:
        return None
    try:
        with open(ta_path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    rr, kc1 = doc.get("rr") or {}, (doc.get("zones") or {}).get("kc1") or {}
    lo, t1 = kc1.get("lo"), rr.get("target_1m")
    if rr.get("target_3m") is not None or rr.get("target_3m_reason") != rule.get("tu"):
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in (lo, t1)) or abs(lo - t1) > 1e-6 * max(lo, 1):
        return None
    return {"ma": rule.get("co"), "tu": rule.get("tu"), "co_so": rule.get("co_so") or "target_1m", "kc1_lo": float(lo),
            "trang_thai": rule.get("trang_thai")}


def price_12m(snap, state, value, run_id, layer=None, note=None):
    """Chỉ giữ mức ba tháng từ chuỗi giá cho kịch bản hành động. Thiếu số này vẫn tính được giá cơ bản."""
    if PHAT_LAI_G87:
        from lib import phu_thi_truong
        out = phu_thi_truong.ap(snap, state, value, _price_12m_zt27(snap, state, value, run_id, layer, note))
    else:
        path, lacking = resolve(FLOW["z2"]["inputs"]["ta_score"], state, need_pass=False)
        ta = None
        if path and not lacking:
            try:
                with open(path, encoding="utf-8") as f:
                    score = json.load(f)
            except (OSError, ValueError):
                score = {}
            if score.get("ticker") == snap["ticker"] and score.get("as_of") == snap["data_as_of"]:
                ta = (score.get("rr") or {}).get("target_3m")
        from lib import hai_chieu
        ref = hai_chieu.tu_snap(snap)
        if ref:
            ta = ref["target_3m"]
        out = thu_hep_gia({"fa3": value["value_per_share"], "ta": ta, "active_layer": "standard"})
        if ref:
            out["ta_reference"] = ref
        # Lưu cùng số đã tính để bài dự phóng và Bảng 5 không đọc lại tệp giá ghép của lượt trước.
        folder = job.next_dir("runs", snap["snapshot_id"], "z2", "qm", "target_price")
        out["file"] = os.path.relpath(os.path.join(folder, "stage", "target_price.json"), config.ROOT)
        job.save({"ticker": snap["ticker"], "reference_date": snap["data_as_of"], "tp": out["tp"],
                  "weights": out["weights"], "fa": {"value": out["fa3"]},
                  "ta": {"value": out["ta"], "basis": (ref or {}).get("basis", "target_3m")}}, out["file"])
    one_off = khoan_mot_lan(snap, (state.get("z2") or {}).get("run_id") or run_id)
    if PHAT_LAI_G87:
        if one_off:
            out = {**out, "khoan_mot_lan": one_off}
            if out.get("phu_thi_truong"):
                out["phu_thi_truong"] = phu_thi_truong.do_tin_du_lieu(out["phu_thi_truong"], snap.get("bundle_dir"), True)
        return thu_hep_gia(out)
    else:
        if one_off:
            out["khoan_mot_lan"] = one_off
        return out


def muc_ky_thuat(fa, ta):
    """Mức từ chuỗi giá độc lập với giá trị cơ bản."""
    if PHAT_LAI_G87:
        rule = FLOW["lech_co_ban_ky_thuat"]
        if rule["hanh_dong"] != "thu_hep" or not all(
                isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in (fa, ta)):
            return ta
        n = rule["nguong"]
        return min(fa * n, max(fa / n, ta))
    else:
        if isinstance(ta, (float, int)) and not isinstance(ta, bool) and math.isfinite(ta) and ta > 0:
            return ta
        return None


def thu_hep_gia(price):
    """Đọc cả lượt cũ đã kẹp mục tiêu kỹ thuật, khôi phục mức gốc nếu có."""
    if PHAT_LAI_G87:
        if not price or price.get("thu_hep"):
            return price
        w = price.get("weights") or {}
        try:
            fa, ta, tp = (float(price[k]) for k in ("fa3", "ta", "tp"))
            a, b = float(w["fa"]), float(w["ta"])
        except (KeyError, TypeError, ValueError):
            return price
        used = muc_ky_thuat(fa, ta)
        if (used == ta or not all(math.isfinite(v) and v > 0 for v in (fa, ta, tp, a, b))
                or abs(a + b - 1) > 1e-9 or abs(a * fa + b * ta - tp) > 0.01):
            return price
        target = a * fa + b * used
        out = {**price, "ta": used, "tp": target, "thu_hep": {"ta_goc": ta, "tp_goc": tp,
                "ty_le": max(ta, fa) / min(ta, fa), "trang_thai": FLOW["lech_co_ban_ky_thuat"]["trang_thai"]}}
        bac = price.get("phu_thi_truong") or {}
        if bac.get("gia_muc_tieu") is not None:
            out["phu_thi_truong"] = {**bac, "gia_muc_tieu": target}
    else:
        if not price or price.get("fa3") is None:
            return price
        out = dict(price)
        cap = out.pop("thu_hep", None) or {}
        ta = muc_ky_thuat(None, cap.get("ta_goc", out.get("ta")))
        if out.pop("ta_du_phong", None):
            ta = None
        for key in ("missing", "refused", "status", "ta_status"):
            out.pop(key, None)
        from lib.dinh_gia_v2 import rules, target, ty_trong_vn
        weight = rules()["trong_so_ta"] if ta else 0
        fa_pct, ta_pct = ty_trong_vn(weight)
        out.update(tp=target(out["fa3"], ta, weight), weights={"fa": 1-weight, "ta": weight}, ta=ta,
                   note_vi=f"Giá mục tiêu 12 tháng gồm {fa_pct} giá trị cơ bản và {ta_pct} mục tiêu kỹ thuật." if weight else NOTE_12M)
        if ta is None:
            out["ta_status"] = "chưa xác định"
        if out.get("phu_thi_truong"):
            out["phu_thi_truong"] = {**out["phu_thi_truong"], "gia_muc_tieu": out["tp"]}
    return out


def _price_12m_zt27(snap, state, value, run_id, layer=None, note=None):
    """Giá 12 tháng ZT-27 trường hợp 3 (như lô 41b, không đổi): xem price_12m."""
    ta, lacking = resolve(FLOW["z2"]["inputs"]["ta_score"], state, need_pass=False)
    if lacking:
        return {"status": "missing", "tp": None, "fa3": value["value_per_share"], "missing": "ta_score (" + ", ".join(lacking) + ")",
                "note_vi": "Thiếu kết quả kỹ thuật (ta_score) của vai " + ", ".join(lacking) + ": giá 12 tháng trường hợp 3 để trống, "
                           "giữ FA3; không tự đặt mục tiêu kỹ thuật."}
    inp = {"ticker": snap["ticker"], "reference_date": snap["data_as_of"], "ta_score": ta,
           "layer_results": {"standard": layer or standard_layer(snap, value, run_id)},
           "layers_config": os.path.join(ztools.package_path(), FLOW["z2"]["layers_config"])}
    # Lô 41b (PROVISIONAL): không có kháng cự 2 thì mục tiêu kỹ thuật = biên dưới kháng cự 1 (ZT-27 đọc rr.target_1m của cùng tệp).
    fallback = kc1_thay_kc2(ta)
    if fallback:
        inp["ta_basis"] = fallback["co_so"]
    result, files = ztools.run("target_price", inp, job.next_dir("runs", snap["snapshot_id"], "z2", "qm", "target_price"))
    if result.get("status") != "ok" or "target_price.json" not in files:
        return {"refused": ztools.refusal_text(result)}
    with open(files["target_price.json"]) as f:
        doc = json.load(f)
    return {"case": doc.get("case"), "tp": doc.get("tp"), "active_layer": doc.get("active_layer"), "fa3": value["value_per_share"],
            "ta": ((doc.get("ta") or {}).get("scale") or {}).get("value_on_adjusted_scale"), "weights": doc.get("weights"),
            "file": os.path.relpath(files["target_price.json"], config.ROOT), "note_vi": note or NOTE_12M,
            **({"ta_du_phong": fallback} if fallback else {})}


def value_gap_flags(fa, ta):
    """Lưu ý khi hai thành phần của giá mục tiêu chênh nhau quá hai lần."""
    try:
        fa, ta = float(fa), float(ta)
    except (ValueError, TypeError):
        return []
    if not (fa > 0 and ta > 0 and max(fa, ta) > 2 * min(fa, ta)):
        return []
    return [{"code": "FA_TA_GAP", "text": "giá trị cơ bản và mục tiêu kỹ thuật chênh nhau quá hai lần"}]


CURRENT_MULTIPLE_NOTE = "Giá trị cơ bản neo theo bội số hiện tại."


def anchored_to_current(method):
    """Giá trị ở bội số đã chọn trùng với giá trị tại bội số hiện tại của cùng lượt."""
    if method.get("id") not in ("pe", "pb") or method.get("at_today") is None or method.get("value") is None:
        return False
    return Decimal(str(method["value"])) == Decimal(str(method["at_today"]))


def multiple_display_flags(snap, state, value):
    """Đo độ lệch cho bài Định giá, kể cả nhánh trung vị và các lượt đã lưu."""
    saved = (state.get("z2") or {}).get("boi_so_5_nam") or {}
    used = [m for m in value.get("methods") or [] if m.get("id") in ("pe", "pb", "pb_cong_bo_p50") or m.get("pb_implied") is not None]
    path = _bundle(snap, QM["multiples"])
    if not used or not os.path.isfile(path):
        return []
    t = tools()["valuation"]
    try:
        hist, _ = t.history(path, snap["data_as_of"], [])
    except (OSError, ValueError, InvalidOperation):
        return []
    flags = []
    for m in used:
        mid = m["id"]
        method = "pe" if mid == "pe" else "pb"
        h = hist.get(method) or {}
        if mid == "pb_cong_bo_p50":
            today = (value.get("boi_so_5_nam") or {}).get("hom_nay", h.get("today"))
        else:
            today = (saved.get(method) or {}).get("today", h.get("today"))
        flags += t.multiple_flags(method, m.get("multiple", m.get("pb_implied")), h, today)
    return flags


# ------------------------------------------------------------------------------------------- bài Z2 (SPEC-07): số đọc lại từ lượt L1
def view(snap, run_id, name):
    """quick_model_forecast op view (`table`, `ratios`, `thesis`, `brief`) của một lượt đã lưu trong store của job."""
    out = tools()["forecast"].run({"op": "view", "run_id": run_id, "store": folder(snap["snapshot_id"], "store"), "view": name})
    if out.get("status") != "ok":
        raise RuntimeError(f"quick_model_forecast view {name}: {reason_text(out)}")
    return out["result"]


def model_doc(snap, run_id):
    return tools()["forecast"].read(folder(snap["snapshot_id"], "store"), run_id)


CO_KHOAN_MOT_LAN = "KHOAN_MOT_LAN_NGHI_LAP"
CAU_KHOAN_MOT_LAN = "Dự phóng có thể lặp lại khoản phát sinh một lần. Lợi nhuận dự phóng có thể đang cao hơn thực chất."
_DONG_KHOAN_MOT_LAN = {
    "financial_income": "Doanh thu tài chính",
    "other_financial_expense": "Chi phí tài chính khác",
    "other_profit": "Lợi nhuận khác",
    "jv_associates": "Lãi liên doanh, liên kết",
}


def khoan_mot_lan(snap, run_id, bao_thieu=False):
    """Dò trên bộ BCTC của lượt L1 vì bảng quý đã lưu chỉ giữ tám quý thực tế."""
    if not (run_id or "").startswith("qmt:"):
        return None if bao_thieu else []
    qt = tools()
    from quick_model.oneoff import line_specs, quarter_series
    from quick_model.service import get_template

    try:
        doc = model_doc(snap, run_id)
        family = doc["key"]["family"]
        if family == "bank":
            return None if bao_thieu else []
        if not doc.get("quarterly"):
            return None if bao_thieu else []
        grid = qt["forecast"].Grid(doc, "quarter")
        ticker = snap["ticker"]
        dataset = doc["dataset"]["id"].split(":", 1)[1]
        if not re.fullmatch(r"[a-f0-9]{64}", dataset):
            return None if bao_thieu else []
        raw = os.path.join(folder(snap["snapshot_id"], "store"), "data", dataset)
        hist = qt["service"]._load(ticker, family, None, raw)
    except (OSError, ValueError, TypeError, KeyError, IndexError, qt["common"].Refuse):
        return None if bao_thieu else []  # Job cũ có thể chỉ lưu kết quả, thiếu bộ BCTC của lượt.
    specs = line_specs(get_template(family))
    da_loai = {(o["line"], o["quarter"]) for o in doc.get("one_offs") or []
               if o.get("status", "confirmed") == "confirmed" and o.get("amount")}
    out = []
    for line, name in _DONG_KHOAN_MOT_LAN.items():
        if line not in specs or line not in grid.rows:
            continue
        series = quarter_series(hist, specs[line]["codes"]) / 1e9
        sign = -1 if line == "other_financial_expense" else 1  # Chi phí được ghi âm trong bảng L1.
        for col in grid.actual()[-4:]:
            q = col.split()[0]
            if (line, q) in da_loai:
                continue
            year, quarter = int(q[:4]), int(q[-1])
            index = year * 4 + quarter - 1
            base = [series.get(f"{i // 4}Q{i % 4 + 1}", math.nan) for i in range(index - 8, index)]
            if not all(math.isfinite(x) for x in base):
                continue
            m = median(abs(x) for x in base)
            fq = f"{year + 1}Q{quarter}"
            actual, forecast = grid.v(line, col), grid.v(line, fq + " F")
            if m <= 0 or actual is None or forecast is None:
                continue
            a, f = float(actual) * sign, float(forecast) * sign
            if math.isfinite(a) and math.isfinite(f) and a > 5 * m and f > 3 * m:
                out.append({"dong": line, "ten": name, "quy": f"Q{quarter}/{year}", "quy_du_phong": f"Q{quarter}/{year + 1}",
                            "thuc_te": a, "du_phong": f, "trung_vi": m})
    return out


def dividend_adjustments(snap, doc, shares, dps):
    """Số cổ tức chưa có trong bảng L1, cộng dồn theo năm dự phóng, đơn vị tỷ đồng."""
    if not shares or not dps:
        return {}
    t = tools()
    years = t["forecast"].Grid(doc, "year").forecast()
    if not years:
        return {}
    dps = t["common"].D(str(dps))
    paid = t["valuation"].dividend_in_equity(doc, years[0][:4], dps, dividend_events(snap))
    adjustments = t["valuation"].dividend_adjustments([p[:4] for p in years], dps, paid, doc.get("meta"))
    return {int(y): float(amount) * shares / 1000 for y, amount in adjustments.items()}


def modeled_dps(doc):
    """Số cổ tức tiền mỗi cổ phiếu đã hạch toán trong từng năm dự phóng."""
    l1 = (doc.get("key") or {}).get("l1") or {}
    shares = l1.get("shares_outstanding") or (l1.get("dividend_policy") or {}).get("shares")
    amounts = (doc.get("meta") or {}).get("cash_dividend_amounts") or {}
    return {int(y): float(amount) / float(shares) for y, amount in amounts.items()} if shares else {}


def value_of(snap, state):
    """Kết quả định giá L1 đã chốt của job (drafts/<sid>/z2.quick_model.json). Thiếu tệp (job dựng lại ở máy) thì tính lại đúng lựa
    chọn đã lưu trong state (cùng phương pháp, tỷ trọng, bội số, lý do, phản biện): công cụ cho cùng số, và số phải trùng FA3 đã lưu.
    Lượt chọn trước 30/11/2026 có thể còn nhiều phương pháp; lượt mới có đúng 1 (forecast_flow.check_choice)."""
    sid = snap["snapshot_id"]
    kept = job.load("drafts", sid, "z2.quick_model.json")
    if kept:
        return kept
    z2 = state.get("z2") or {}
    saved = z2.get("value") or {}
    basis, why = share_basis(state, snap["data_as_of"])
    if basis is None or not saved.get("methods"):
        raise RuntimeError(f"không dựng lại được giá trị L1: {why or 'state không có phương pháp đã chọn'}")
    want = int(QM.get("methods_count", 1))
    if len(saved["methods"]) != want:  # người dùng 30/11/2026: định giá đúng 1 phương pháp; không nới luật để tính lại lựa chọn cũ
        ids = ", ".join(str(m.get("id")) for m in saved["methods"])
        raise RuntimeError(f"lựa chọn cũ có {len(saved['methods'])} phương pháp ({ids}), định giá nay chỉ nhận {want}: "
                           "chạy lại forecast_flow op start rồi op choose với một phương pháp")
    inp = valuation_input(snap, basis, z2["run_id"])
    out, _ = replay_valuation(snap, inp, z2)
    if out.get("status") != "ok":
        raise RuntimeError(f"tính lại giá trị L1 bị từ chối: {reason_text(out)}")
    value = {**out["result"], **({"needs_review": saved["needs_review"]} if saved.get("needs_review") else {})}
    if value.get("phan_bien") in (None, "") and saved.get("phan_bien"):  # công cụ bản cũ không trả phan_bien
        value["phan_bien"] = saved["phan_bien"]
    if saved.get("nhan_dinh"):  # lô 39: nhận định của agent không qua công cụ định giá
        value["nhan_dinh"] = saved["nhan_dinh"]
    if str(value.get("value_per_share")) != str(z2.get("fa3")):
        raise RuntimeError(f"giá trị tính lại {value.get('value_per_share')} khác FA3 đã lưu {z2.get('fa3')}")
    job.save(value, "drafts", sid, "z2.quick_model.json")
    return value


def replay_valuation(snap, inp, z2):
    """Tìm bộ đầu vào cổ tức tái lập đúng giá trị cơ bản đã chốt, kể cả lượt trước khi quy đổi cổ tức."""
    choice = lua_chon_da_luu(z2["value"])
    out = valuation(inp, choice)

    def matches(result):
        return (result.get("result") or {}).get("value_per_share") == z2.get("fa3")

    if z2.get("fa3") is not None and not matches(out):
        legacy = {**inp, "dividend_events": dividend_events(snap, normalize=False)}
        for latest in (False, True):
            legacy["dps"] = dividend(snap, keep_latest=latest, normalize=False)[0]
            if latest:
                legacy.pop("price", None)
            old = valuation(legacy, choice)
            if matches(old):
                return old, legacy
    return out, inp


def lua_chon_da_luu(saved):
    """Giữ đúng phương pháp và các tham số đã được chốt khi định giá lại."""
    methods = {}
    for m in saved["methods"]:
        row = {"weight": float(m["weight"]), "reason": m.get("reason") or ""}
        for k in ("multiple", "beta", "g"):
            if m.get(k) not in (None, ""):
                row[k] = float(m[k])
        methods[m["id"]] = row
    return {"decided_by": saved.get("decided_by"), "methods": methods,
            **({"phan_bien": saved["phan_bien"]} if saved.get("phan_bien") else {})}


def close(snap):
    """(giá đóng cửa ngày dữ liệu, nguồn): market_snapshot.json khi price_date là ngày dữ liệu, else dòng prices_daily.csv của ngày đó."""
    try:
        with open(_bundle(snap, "market_snapshot.json")) as f:
            ms = json.load(f)
        if ms.get("price_date") == snap["data_as_of"] and ms.get("price"):
            return float(ms["price"]), "market_snapshot.json"
    except (OSError, ValueError):
        pass
    with open(_bundle(snap, "prices_daily.csv"), newline="", encoding="utf-8") as f:
        row = next((r for r in csv.DictReader(f) if r.get("date") == snap["data_as_of"]), None)
    if not row or not row.get("close"):
        raise RuntimeError(f"bundle không có giá đóng cửa ngày {snap['data_as_of']}")
    return float(row["close"]), "prices_daily.csv"


def dividends_by_year(snap):
    """{năm nguồn: cổ tức tiền mỗi cổ phiếu} của các đợt có ngày GDKHQ đến ngày dữ liệu (dividends.csv)."""
    out = {}
    for r in _dividend_rows(snap):
        if r.get("source_year"):
            out[r["source_year"]] = out.get(r["source_year"], 0.0) + r["dps"]
    return out


def dps_12m(snap):
    """(cổ tức tiền 12 tháng, các đợt): tổng value_per_share có ngày GDKHQ trong (ngày dữ liệu − 365 ngày, ngày dữ liệu].
    PROVISIONAL · chờ chốt D4 (flow.json z2.document.dps_12m)."""
    end = dt.date.fromisoformat(snap["data_as_of"])
    start = (end - dt.timedelta(days=365)).isoformat()
    rows = [r for r in _dividend_rows(snap) if start < r["ex_right_date"]]
    return sum(r["dps"] for r in rows), [r["ex_right_date"] for r in rows]
