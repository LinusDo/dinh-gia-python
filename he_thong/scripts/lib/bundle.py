"""Builds the ztools bundle `data/<T>/bundle/<YYYYMMDD>/` and its `extra_history/` from FIIN on BigQuery.

The layout follows tai-lieu/14-DU-LIEU-CAN-KEO.md and the readers of the ztools package (17/11/2026). The engine that
normally writes it is not shipped, so the statement codes below were matched on FPT 2025 against accounting identities.
Đơn vị là tỷ đồng cho BCTC và đồng/cổ phiếu cho giá.
"""
import csv
from bisect import bisect_left, bisect_right
import datetime as dt
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from lib import boi_so_tu_tinh, config, dai_chung, dong_luc
from rut_ke_hoach_nam import select as select_plan

T = "`data-prod-cura.FIIN."
with open(Path(config.REFERENCES) / "cong-thuc-chuan.json", encoding="utf-8") as f:
    FORMULA_BOOK = json.load(f)
FORMULA_METRICS = {row["metric_code"]: row for row in FORMULA_BOOK["metrics"]}

COMPANY_TYPES = {"CT": "COMPANY", "NH": "BANK", "BH": "INSURANCE", "CK": "SECURITIES"}
VOLUME_NOTE = "close = SEC_PRICE_ADJ (đã điều chỉnh). volume = STOCK_PRICE.TOTAL_MAT_QTY × 10 (chỉ khớp lệnh)."
# Phiên có giá điều chỉnh và thiếu dòng khớp lệnh được ghi khối lượng 0, kèm ngày trong manifest.
NO_MATCH_TAIL = 20  # số phiên cuối của prices_daily.csv dùng để đếm phiên không khớp (cờ ít giao dịch của F2)

# COMPANY template: column -> FIIN code (ANL_V_STG_IS / BS / CF).
IS = {"revenue": "ISA3", "cogs": "ISA4", "gross_profit": "ISA5", "fin_income": "ISA6", "fin_expense": "ISA7",
      "interest_expense": "ISA8", "jv_income": "ISA102", "selling_exp": "ISA9", "ga_exp": "ISA10", "op_profit": "ISA11",
      "other_net": "ISA14", "pbt": "ISA16", "tax": "ISA19", "npat": "ISA20", "npat_parent": "ISA22"}
BS = {"cash": "BSA2", "st_investments": "BSA5", "receivables": "BSA8", "inventory": "BSA15", "current_assets": "BSA1",
      "fixed_assets": "BSA29", "cip": "BSA163", "total_assets": "BSA53", "trade_payables": "BSA57",
      "advances_from_customers": "BSA58", "st_debt": "BSA56", "lt_debt": "BSA71", "current_liabilities": "BSA55",
      "total_liabilities": "BSA54", "equity_total": "BSA78", "minority_bs": "BSA210", "charter_capital": "BSA80",
      "retained_earnings": "BSA90", "htm_long": "BSA165"}
CF = {"cfo": "CFA18", "dep_amort": "CFA2", "capex": "CFA19", "cfi": "CFA26", "dividends_paid": "CFA32", "cff": "CFA34"}
# ratios.csv field <- METRIC_CODE of the data team's ANL_V_METRIC_NONBANK (fractions there, percent here).
RATIO_METRICS = {"GROSS_MARGIN": "gross_margin", "NET_MARGIN": "net_margin", "DEBT_TO_ASSET": "debt_to_assets",
                 "LIAB_TO_EQUITY": "liab_to_equity", "ROE_TTM": "roe", "ROA_TTM": "roa"}
FUND_HEADER = ["period", "audit", *IS, *BS, *CF, "htm_short", "defect"]
EXTRA_FUND_HEADER = ["period", "revenue", "npat_parent", "equity_total", "minority_bs", "charter_capital"]
# statements/*.csv rows the tools look up (zt54, zt64, zt65, zt93), with their FIIN code.
STATEMENTS = {
    "is": {"net_sales": "ISA3", "cost_of_sales": "ISA4", "gross_profit": "ISA5", "selling_expenses": "ISA9",
           "general_and_admin_expenses": "ISA10", "net_other_income_expenses.other_incomes": "ISA12",
           "net_other_income_expenses.other_expenses": "ISA13", "gain_loss_from_joint_ventures_from_2015": "ISA102",
           "net_profit_loss_after_tax": "ISA20", "minority_interests": "ISA21", "attributable_to_parent_company": "ISA22"},
    "bs": {"owner_s_equity": "BSA78", "capital_and_reserves.minority_interests": "BSA210",
           "current_liabilities.short_term_borrowings": "BSA56", "long_term_liabilities.long_term_borrowings": "BSA71",
           "cash_and_cash_equivalents.total_cash_and_cash_equivalents": "BSA2",
           "short_term_investments.total_short_term_investments": "BSA5",
           "accounts_receivable.total_accounts_receivable": "BSA8", "accounts_receivable.other_receivables": "BSA13",
           "accounts_receivable.provision_for_doubtful_debts": "BSA14",
           "long_term_investments.investments_in_associates": "BSA45", "total_assets": "BSA53",
           "accounts_receivable.short_term_lending": "BSA159", "long_term_receivables.long_term_lending": "BSA162"},
    "cf": {"depreciation_and_amortization": "CFA2", "net_cash_flows_from_operating_activities": "CFA18",
           "profit_before_tax": "CFA1", "provisions": "CFA3", "foreign_exchange_gain_loss": "CFA4", "gains_losses_from_investing_activities": "CFA6",
           "gain_loss_from_disposals": "CFA5", "interest_and_dividends_received": "CFA8", "interest_expense": "CFA7",
           "other_adjustments": "CFA104", "changes_in_receivables": "CFA10", "changes_in_inventories": "CFA11",
           "changes_in_payables": "CFA12", "changes_in_prepayments": "CFA13", "changes_in_trading_securities": "CFA105",
           "interest_paid": "CFA14", "corporate_income_tax_paid": "CFA15",
           "other_cash_receipts_from_operating_activities": "CFA16", "other_cash_payments_for_operating_activities": "CFA17"},
}
INDEX_DAYS = 1100  # vnindex_daily.csv: đủ phủ 500 phiên của prices_daily.csv
PEERS_HEADER = ["ticker", "pb", "pe", "market_cap_bn", "close", "free_float_ratio", "beta", "avg_matched_value_bn", "name",
                "exchange_code", "as_of", "ratio_date", "mcap_bn", "ev_ebitda", "avg_matched_value_20d_bn", "fy", "revenue",
                "npat", "gross_margin", "revenue_growth", "rev_growth", "roe", "last_quarter", "revenue_ttm_bn",
                "npat_ttm_bn", "toi_ttm_bn", "gross_margin_ttm_pct", "revenue_growth_ttm_pct", "npat_growth_ttm_pct",
                "roe_ttm_pct", "bank_ratio_quarter", "nim", "npl", "coverage", "cir", "credit_growth", "loans_bn"]


def num(value):
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def text(value, digits=6):
    """A plain decimal: no exponent, no trailing zeros, blank for missing."""
    if value is None:
        return ""
    if isinstance(value, float):
        out = f"{value:.{digits}f}".rstrip("0").rstrip(".")
        return "0" if out in ("-0", "") else out
    return str(value)


def bn(value):
    v = num(value)
    return None if v is None else v / 1e9


def day(value):
    """FIIN's placeholder dates (1753, 1953) mean no date."""
    return "" if not value or str(value)[:4] in ("1753", "1953", "1900") else str(value)[:10]


def write_csv(path, header, rows, digits=6):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([text(row.get(k), digits) for k in header])
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(buffer.getvalue())


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)


def quarter_end(y, q):
    return dt.date(int(y), 3 * int(q), 30 if int(q) in (2, 3) else 31)


def bs_dates(as_of):
    return (f"AND DATE(PUBLIC_DATE) <= '{as_of}' AND DATE(END_DATE) <= '{as_of}' "
            "AND DATE(END_DATE) = LAST_DAY(DATE(YEAR_REPORT, CASE LENGTH_REPORT "
            "WHEN 5 THEN 12 WHEN 6 THEN 6 WHEN 9 THEN 9 ELSE 3 * LENGTH_REPORT END, 1)) ")


def latest_rows(table, cols, ticker, first_year, *, as_of=None):
    """One row per (year, period): STATUS = 1, the newest UPDATE_DATE (N4, N5 of tai-lieu/14)."""
    return (f"SELECT YEAR_REPORT y, LENGTH_REPORT q, IS_AUDIT audit, {', '.join(cols)} FROM {T}{table}` "
            f"WHERE TICKER = '{ticker}' AND STATUS = 1 AND YEAR_REPORT >= {first_year} AND LENGTH_REPORT BETWEEN 1 AND 5 "
            + (bs_dates(as_of) if as_of else "") +
            "QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC"
            + (", BALANCE_SHEET_ID DESC" if as_of else "") + ") = 1")


def bs_cumulative(ticker, columns, first_year, as_of, many=False):
    """Bản chính thức cuối 6T, 9T hoặc cả năm, đã công bố tại ngày dữ liệu."""
    match = f"TICKER IN ({ticker})" if many else f"TICKER = '{ticker}'"
    return (f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, IS_AUDIT audit, {columns} FROM {T}BALANCE_SHEET` "
            f"WHERE {match} AND STATUS = 1 AND YEAR_REPORT >= {first_year} AND LENGTH_REPORT IN (5, 6, 9) "
            f"{bs_dates(as_of)}"
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC, "
            f"BALANCE_SHEET_ID DESC) = 1")


def bs_with_cumulative(quarters, cumulative=(), many=False):
    """Dòng quý có sẵn được ưu tiên nguyên dòng, kể cả khi một ô của dòng để trống."""
    def key(r):
        return (r.get("t") if many else None, int(r["y"]), int(r["q"]))

    rows = []
    quarter_of = {5: 4, 6: 2, 9: 3}
    for r in [*quarters, *cumulative]:
        y, length = int(r["y"]), int(r["q"])
        q = quarter_of.get(length, length)
        if (str(r.get("status", "1")) == "1" and 1 <= q <= 4
                and (not r.get("end") or str(r["end"])[:10] == quarter_end(y, q).isoformat())):
            rows.append(r)
    out = {}
    for r in rows:
        if int(r["q"]) <= 5:
            out.setdefault(key(r), r)
    for r in rows:
        y, length = int(r["y"]), int(r["q"])
        if q := quarter_of.get(length):
            copy = {**r, "q": q, "nguon_bcdkt": 12 if length == 5 else length}
            out.setdefault(key(copy), copy)
    return list(out.values())


def bs_source(row):
    length = row.get("nguon_bcdkt")
    return f"Bảng cân đối lấy từ báo cáo chính thức kỳ {length} tháng cùng ngày chốt." if length else ""


# Dựng quý thiếu từ hai kỳ lũy kế đã duyệt khi có phép đối chiếu độc lập khớp CUMULATIVE_TOL.
CUMULATIVE_SPANS = {1: (1,), 2: (2,), 3: (3,), 4: (4,), 5: (1, 2, 3, 4), 6: (1, 2), 9: (1, 2, 3)}
CUMULATIVE_TOL = 1_000_000  # đồng (0,001 tỷ, độ chính xác của các tệp CSV)


def cumulative_rows(cols, first_year):
    """Kỳ 6 tháng, 9 tháng của bảng gốc INCOME_STATEMENT (STATUS 1, dòng UPDATE_DATE mới nhất); mã công ty là {organ}."""
    return (f"SELECT YEAR_REPORT y, LENGTH_REPORT q, IS_AUDIT audit, {', '.join(cols)} FROM {T}INCOME_STATEMENT` "
            f"WHERE ORGAN_CODE = '{{organ}}' AND STATUS = 1 AND YEAR_REPORT >= {first_year} AND LENGTH_REPORT IN (6, 9) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC, "
            f"INCOME_STATEMENT_ID DESC) = 1")


def _int_value(v):
    if v is None or str(v).strip() == "":
        return None
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(v).strip())
    except InvalidOperation:
        return None


def _quarter_ways(q, have):
    """Các cách dựng quý q: (kỳ lớn, [kỳ trừ đi]) với kỳ lớn ⊇ {q} ∪ các kỳ trừ, rời nhau; `have` là các kỳ có dòng. Cách đầu dùng
    một kỳ luỹ kế trừ một kỳ (luỹ kế hoặc quý); sau đó kỳ lớn trừ các quý lẻ."""
    ways = []
    for big in (6, 9, 5):
        span = set(CUMULATIVE_SPANS[big])
        if big not in have or q not in span:
            continue
        rest = span - {q}
        for small in (6, 9, 1, 2, 3, 4):
            if small in have and small != big and set(CUMULATIVE_SPANS[small]) == rest:
                ways.append((big, [small]))
        if rest and all(x in have for x in rest) and len(rest) > 1:
            ways.append((big, sorted(rest)))
    return ways


def fill_quarters(rows, cum_rows, codes, as_of):
    """rows: dòng kỳ 1–5 của view (y, q, audit, mã…); cum_rows: dòng kỳ 6, 9 của bảng gốc. Trả (dòng kỳ 1–5 có thêm quý dựng được,
    ghi chú từng quý). Quý dựng mang audit "0" và khoá `derived` (cách dựng)."""
    by = {}
    for r in list(rows) + list(cum_rows):
        by[(int(r["y"]), int(r["q"]))] = r
    out, notes = list(rows), []
    for y in sorted({int(r["y"]) for r in cum_rows}):
        have = {q for (yy, q) in by if yy == y}
        for q in (1, 2, 3, 4):
            if q in have or quarter_end(y, q) > as_of:
                continue
            ways = _quarter_ways(q, have)
            label = f"{y}Q{q}"
            if len(ways) < 2:
                if ways:
                    notes.append({"period": label, "state": "not_filled", "reason": "chỉ có một cách dựng từ luỹ kế, không đối chiếu được"})
                continue
            values, bad = [], []
            for big, smalls in ways:
                vals = {}
                for c in codes:
                    a = _int_value(by[(y, big)].get(c))
                    bs = [_int_value(by[(y, s)].get(c)) for s in smalls]
                    vals[c] = None if a is None or None in bs else a - sum(bs)
                values.append(vals)
            for c in codes:
                xs = [v[c] for v in values if v[c] is not None]
                if xs and max(xs) - min(xs) > CUMULATIVE_TOL:
                    bad.append(c)
            name = lambda k: {5: "năm", 6: "6 tháng", 9: "9 tháng"}.get(k, f"Q{k}")  # noqa: E731
            how = [f"{name(b)} − " + " − ".join(name(s) for s in ss) for b, ss in ways]
            if bad:
                notes.append({"period": label, "state": "not_filled", "rule": how[0], "check": how[1:],
                              "reason": f"các cách dựng lệch nhau ở {', '.join(bad)}"})
                continue
            row = {"y": y, "q": q, "audit": "0", "derived": how[0]}
            for c in codes:
                v = values[0][c]
                row[c] = None if v is None else format(v, "f")
            out.append(row)
            notes.append({"period": label, "state": "filled", "rule": how[0], "check": how[1:],
                          "source": "FIIN.INCOME_STATEMENT kỳ 6, 9 tháng + ANL_V_STG_IS kỳ 1–5, STATUS 1"})
    out.sort(key=lambda r: (int(r["y"]), int(r["q"])))
    return out, notes


def quarter_public_dates(rows, filled, as_of):
    """Giữ ngày công bố trực tiếp. Quý III dựng từ 9T trừ 6T chỉ biết khi cả hai báo cáo đã công bố."""
    dates = {(int(r["y"]), int(r["q"])): day(r["public_date"]) for r in rows if r.get("public_date")}
    for item in filled:
        if (item.get("state") != "filled" or item.get("rule") != "9 tháng − 6 tháng"
                or not item.get("check") or not item["period"].endswith("Q3")):
            continue
        year = int(item["period"][:4])
        half, nine = (dates.get((year, q)) for q in (6, 9))
        if half and nine and half <= nine <= as_of and quarter_end(year, 3).isoformat() <= nine:
            dates.setdefault((year, 3), nine)
    return [{"year": y, "quarter": q, "public_date": d} for (y, q), d in sorted(dates.items()) if 1 <= q <= 4]


def cumulative_codes(is_codes):
    """Mã của khối is (mẫu công ty) và is_bank (ngân hàng) cho truy vấn luỹ kế."""
    return sorted(set(is_codes) | set(BANK_STATEMENTS["is"].values()), key=lambda c: (c[:3], len(c), c))


def income_codes(kind=None):
    return sorted(set(IS.values()) | set(STATEMENTS["is"].values()) | ({"ISS148"} if kind == "SECURITIES" else set()))


def with_htm(sql, names, first_year, as_of, many=False):
    """Ghép thuyết minh đúng kỳ. Không coi thiếu thuyết minh là số dư bằng 0."""
    keys = "t, y, q" if many else "y, q"
    return (f"SELECT bs.*, notes.NOC156 FROM ({sql}) bs LEFT JOIN ("
            f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, NOC156 FROM {T}ANL_V_STG_NOTE_COMPANY` "
            f"WHERE TICKER IN ({names}) AND Status = 1 AND YEAR_REPORT >= {first_year} "
            f"AND DATE(PublicDate) <= '{as_of}' AND DATE(UpdateDate) <= '{as_of}' "
            "QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT "
            f"ORDER BY UpdateDate DESC, NoteCompanyId DESC) = 1) notes USING ({keys})")


def recipes(ticker, as_of, first_year, kind=None):
    d5 = f"DATE '{int(as_of[:4]) - 6}-01-01'"
    is_codes = income_codes(kind)
    bs_codes = sorted(set(BS.values()) | set(STATEMENTS["bs"].values()))
    bs_codes.append("FORMAT_DATE('%F', DATE(PUBLIC_DATE)) bs_public")
    dates = ["FORMAT_DATE('%F', DATE(PUBLIC_DATE)) bs_public", "FORMAT_DATE('%F', DATE(CREATE_DATE)) bs_create"]
    bs_sql = latest_rows("BALANCE_SHEET", bs_codes, ticker, first_year, as_of=as_of)
    if kind == "COMPANY":
        bs_sql = with_htm(bs_sql, f"'{ticker}'", first_year, as_of)
    cf_codes = sorted(set(CF.values()) | set(STATEMENTS["cf"].values()))
    return {
        "organization": f"SELECT ORGAN_CODE, COM_TYPE_CODE, ICB_CODE, OUT_STANDING_SHARE, ISSUE_SHARE, CHARTER_CAPITAL, "
                        f"FORMAT_DATE('%F', DATE(LISTING_DATE)) listing_date, NUMBER_OF_SHARE_HOLDER, "
                        f"FORMAT_DATE('%F', DATE(EXDATE_SHARE_HOLDER)) holder_date, ORGAN_NAME, ORGAN_SHORT_NAME "
                        f"FROM {T}ORGANIZATION` WHERE TICKER = '{ticker}' AND STATUS = 1 "
                        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY UPDATE_DATE DESC) = 1",
        "general": f"SELECT exchange, industry, sector, short_name FROM {T}GENERAL_INFO` WHERE ticker = '{ticker}'",
        "is": latest_rows("ANL_V_STG_IS", is_codes, ticker, first_year),
        "bs": bs_sql,
        # FIIN có thể dùng báo cáo quý trước ngày công bố. Tách riêng để giữ nguyên ngày chốt của các bảng khác.
        "bv_fiin_bs": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, {', '.join(dates)}, BSA78, BSA210, BSA80 "
                      f"FROM {T}BALANCE_SHEET` WHERE TICKER = '{ticker}' AND STATUS = 1 AND YEAR_REPORT >= {first_year} "
                      f"AND LENGTH_REPORT BETWEEN 1 AND 5 AND DATE(CREATE_DATE) <= '{as_of}' AND DATE(END_DATE) <= '{as_of}' "
                      f"AND (LENGTH_REPORT < 5 OR DATE(PUBLIC_DATE) <= '{as_of}' OR PUBLIC_DATE IS NULL) "
                      "QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC, "
                      "BALANCE_SHEET_ID DESC) = 1",
        "bs_cumulative": bs_cumulative(ticker, ", ".join(bs_codes), first_year, as_of),
        "cf": latest_rows("ANL_V_STG_CF", cf_codes, ticker, first_year),
        "is_cumulative": cumulative_rows(cumulative_codes(is_codes), first_year),
        "npat_quarterly": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, ISA22 npat FROM {T}ANL_V_STG_IS` WHERE TICKER = '{ticker}' "
                          f"AND STATUS = 1 AND LENGTH_REPORT BETWEEN 1 AND 4 "
                          f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC) = 1",
        "prices_adj": f"SELECT FORMAT_DATE('%F', TRADE_DATE) d, OPEN_PRICE o, HIGHEST_PRICE h, LOWEST_PRICE l, CLOSE_PRICE c, "
                      f"PREV_CLOSE_PRICE prev_close FROM {T}SEC_PRICE_ADJ` WHERE SEC_CD = '{ticker}' AND TRADE_DATE <= '{as_of}'",
        "volume": f"SELECT FORMAT_DATE('%F', TRADE_DATE) d, MAT_PRICE c, HIGHEST_PRICE h, LOWEST_PRICE l, TOTAL_MAT_QTY v "
                  f"FROM {T}STOCK_PRICE` WHERE SEC_CD = '{ticker}' "
                  f"AND TRADE_DATE BETWEEN '2022-12-01' AND '{as_of}'",
        "close_raw": f"SELECT FORMAT_DATE('%F', DATE(TRADING_DATE)) d, RYD11 / NULLIF(RYD1, 0) c FROM {T}RATIO_YEAR_DAILY` "
                     f"WHERE TICKER = '{ticker}' AND RYD1 > 0 AND RYD11 > 0 AND DATE(TRADING_DATE) BETWEEN {d5} AND '{as_of}' "
                     f"QUALIFY ROW_NUMBER() OVER (PARTITION BY DATE(TRADING_DATE) ORDER BY YEAR_REPORT DESC, UPDATE_DATE DESC) = 1",
        "index": f"SELECT FORMAT_DATE('%F', TRADE_DATE) d, MARKET_INDEX c FROM {T}MARKET_INDEX` WHERE CODE = 'VNINDEX' "
                 f"AND TRADE_DATE <= '{as_of}'",
        "ratio_ttm_daily": f"SELECT FORMAT_DATE('%F', DATE(TRADING_DATE)) d, YEAR_REPORT y, LENGTH_REPORT q, RTD3, RTD5, RTD7, RTD11, RTD14, RTD21, RTD25, RTD30, RTD35 "
                           f"FROM {T}RATIO_TTM_DAILY` WHERE TICKER = '{ticker}' AND DATE(TRADING_DATE) BETWEEN "
                           f"{d5} AND '{as_of}' AND DATE(COALESCE(UPDATE_DATE,CREATE_DATE)) <= '{as_of}' "
                           f"QUALIFY ROW_NUMBER() OVER (PARTITION BY DATE(TRADING_DATE) ORDER BY UPDATE_DATE DESC) = 1",
        # The live view behind ANL_FIN_METRIC_DAILY (a copy that stops 2026-09-29); same values on common days.
        "metric_daily": f"SELECT FORMAT_DATE('%F', DATE(TRADING_DATE)) d, METRIC_CODE m, VALUE v FROM {T}ANL_V_METRIC_DAILY` "
                        f"WHERE TICKER = '{ticker}' AND METRIC_CODE IN ('PE_TTM', 'PB_TTM', 'PS_TTM') "
                        f"AND DATE(TRADING_DATE) BETWEEN {d5} AND '{as_of}'",
        "ratios": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, METRIC_CODE m, VALUE v FROM {T}ANL_V_METRIC_NONBANK` "
                  f"WHERE TICKER = '{ticker}' AND YEAR_REPORT >= {first_year} "
                  f"AND METRIC_CODE IN ({', '.join(repr(m) for m in RATIO_METRICS)})",
        "share_issues": f"SELECT FORMAT_DATE('%F', DATE(s.PUBLIC_DATE)) public_date, FORMAT_DATE('%F', DATE(s.EXRIGHT_DATE)) "
                        f"exright_date, FORMAT_DATE('%F', DATE(s.ISSUE_DATE)) issue_date, s.ISSUE_METHOD_CODE method, "
                        f"s.SHARE_TYPE_CODE share_type, s.EXERCISE_RATIO exercise_ratio, s.PLAN_VOLUMN plan_volume, "
                        f"s.ISSUE_VOLUMN issue_volume, s.ISSUE_PRICE issue_price, s.ISSUE_STATUS_CODE issue_status, "
                        f"s.ISSUE_YEAR issue_year FROM {T}CORPORATEACTION_SHAREISSUE` s WHERE s.ORGAN_CODE = '{{organ}}' "
                        f"AND s.STATUS = 1 AND DATE(s.PUBLIC_DATE) <= '{as_of}' AND DATE(s.PUBLIC_DATE) >= {d5}",
        "events": f"SELECT FORMAT_DATE('%F', DATE(PUBLICDATE)) date, FORMAT_DATE('%F', DATE(EXRIGHTDATE)) exright_date, "
                  f"FORMAT_DATE('%F', DATE(RECORDDATE)) record_date, EVENTLISTCODE type, EVENTTITLE event, RATIO exercise_ratio, "
                  f"VALUE value_per_share, SOURCEURL source FROM {T}CORPORATEACTION_EVENT` WHERE ORGANCODE = '{{organ}}' "
                  f"AND STATUS = 1 AND DATE(PUBLICDATE) <= '{as_of}' AND DATE(PUBLICDATE) >= DATE_SUB(DATE '{as_of}', INTERVAL 730 DAY)",
        # Lô lln10: ngày công bố BCTC từng quý (sớm nhất) cho trường demo trọng số FA-TA; chỉ đọc.
        "bctc_public": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, FORMAT_DATE('%F', IF(LENGTH_REPORT IN (6, 9), MAX(DATE(PUBLIC_DATE)), MIN(DATE(PUBLIC_DATE)))) public_date "
                       f"FROM {T}INCOME_STATEMENT` WHERE ORGAN_CODE = '{{organ}}' AND STATUS = 1 AND LENGTH_REPORT IN (1, 2, 3, 4, 6, 9) "
                       f"AND PUBLIC_DATE IS NOT NULL AND DATE(PUBLIC_DATE) <= '{as_of}' AND YEAR_REPORT >= {first_year} "
                       f"GROUP BY YEAR_REPORT, LENGTH_REPORT",
        "dividends": f"SELECT FORMAT_DATE('%F', DATE(PUBLIC_DATE)) public_date, FORMAT_DATE('%F', DATE(EXRIGHT_DATE)) ex_right_date, "
                     f"FORMAT_DATE('%F', DATE(PAYOUT_DATE)) payment_date, EXERCISE_RATE * 100 exercise_rate, VALUE_PERSHARE "
                     f"value_per_share, DIVIDEND_YEAR source_year, DIVIDEND_STAGE_CODE duration FROM {T}CASH_DIVIDEND_PAYOUT` "
                     f"WHERE ORGAN_CODE = '{{organ}}' AND STATUS = 1 AND DATE(PUBLIC_DATE) <= '{as_of}' AND DATE(PUBLIC_DATE) >= {d5}",
        "owner_ship": f"SELECT FORMAT_DATE('%F', DATE(TRADING_DATE)) date, OUTSTANDING_SHARE share_base, FOREIGNER_VOLUMN "
                      f"foreign_owned, FOREIGNER_PERCENTAGE * 100 foreign_pct, FOREIGNER_ROOM room_left, TOTAL_FOREIGN_ROOM "
                      f"total_room, MAXIMUM_FOREIGN_PERCENTAGE * 100 fol, STATE_PERCENTAGE * 100 state_pct FROM {T}OWNER_SHIP` "
                      f"WHERE ORGAN_CODE = '{{organ}}' AND STATUS = 1 AND DATE(TRADING_DATE) BETWEEN "
                      f"DATE_SUB(DATE '{as_of}', INTERVAL 60 DAY) AND '{as_of}'",
        # GET_NEWS keeps Vietnam local time under a UTC label: the date is read as stored, no time zone shift.
        "news": f"SELECT NEWS_ID id, FORMAT_DATE('%F', DATE(PUBLIC_DATE)) public_date, NEWS_SOURCE source, "
                f"NEWS_CATEGORY_CODE category, NEWS_TITLE title, NEWS_SOURCE_LINK url FROM {T}GET_NEWS` WHERE TICKER = '{ticker}' "
                f"AND STATUS = 1 AND DATE(PUBLIC_DATE) BETWEEN DATE_SUB(DATE '{as_of}', INTERVAL 90 DAY) AND '{as_of}'",
        # Tin kết quả cũ chỉ dùng xác nhận quyền. Giữ nguyên cửa sổ 90 ngày của vai Tin tức.
        "issue_results": f"SELECT NEWS_ID id, FORMAT_DATE('%F', DATE(PUBLIC_DATE)) public_date, NEWS_TITLE title "
                         f"FROM {T}GET_NEWS` WHERE TICKER = '{ticker}' AND STATUS = 1 AND DATE(PUBLIC_DATE) BETWEEN "
                         f"DATE_SUB(DATE '{as_of}', INTERVAL 730 DAY) AND '{as_of}' "
                         f"AND LOWER(NEWS_TITLE) LIKE '%kết quả%phát hành%'",
        **dai_chung.recipes(ticker, as_of, T),
        **dong_luc.recipes(as_of, T),
        # ZT-06 tool.py docstring: CTE gc (STATUS 1, ≥ 0,9 %), gca (every STATUS), b_par (≥ 20 %, one level), b_ih (≥ 0,9 %).
        "holders": f"SELECT h.MASTER_ORGAN_CODE holder_code, o.ORGAN_NAME name, o.TICKER holder_ticker, o.COUNTRY_LOCATION_CODE "
                   f"country, o.ORGAN_TYPE_CODE organ_type, h.OWNER_SHIP_TYPE_CODE ownership_type, h.QUANTITY quantity, "
                   f"h.PERCENTAGE pct, FORMAT_DATE('%F', DATE(h.PUBLIC_DATE)) public_date, h.STATUS status "
                   f"FROM {T}CORPORATE_SHARE_HOLDER` h LEFT JOIN {T}ORGANIZATION` o ON o.ORGAN_CODE = h.MASTER_ORGAN_CODE "
                   f"AND o.STATUS = 1 WHERE h.SLAVE_ORGAN_CODE = '{{organ}}' AND DATE(h.PUBLIC_DATE) <= '{as_of}' "
                   f"QUALIFY ROW_NUMBER() OVER (PARTITION BY h.MASTER_ORGAN_CODE, h.STATUS ORDER BY h.PUBLIC_DATE DESC, "
                   f"h.UPDATE_DATE DESC) = 1",
        "holder_parents": f"SELECT p.SLAVE_ORGAN_CODE child_code, p.MASTER_ORGAN_CODE parent_code, o.ORGAN_NAME parent_name, "
                          f"o.TICKER parent_ticker, p.PERCENTAGE pct, FORMAT_DATE('%F', DATE(p.PUBLIC_DATE)) public_date "
                          f"FROM {T}CORPORATE_SHARE_HOLDER` p LEFT JOIN {T}ORGANIZATION` o ON o.ORGAN_CODE = p.MASTER_ORGAN_CODE "
                          f"AND o.STATUS = 1 WHERE p.STATUS = 1 AND p.PERCENTAGE >= 0.2 AND DATE(p.PUBLIC_DATE) <= '{as_of}' "
                          f"AND p.SLAVE_ORGAN_CODE IN (SELECT MASTER_ORGAN_CODE FROM {T}CORPORATE_SHARE_HOLDER` "
                          f"WHERE SLAVE_ORGAN_CODE = '{{organ}}' AND STATUS = 1 AND PERCENTAGE >= 0.009) "
                          f"QUALIFY ROW_NUMBER() OVER (PARTITION BY p.SLAVE_ORGAN_CODE, p.MASTER_ORGAN_CODE "
                          f"ORDER BY p.PUBLIC_DATE DESC, p.UPDATE_DATE DESC) = 1",
        "subsidiaries": f"SELECT o.ORGAN_NAME name, o.ORGAN_SHORT_NAME short_name, o.TICKER ticker, h.SLAVE_ORGAN_CODE organ_code, "
                        f"h.PERCENTAGE pct, h.QUANTITY quantity, FORMAT_DATE('%F', DATE(h.PUBLIC_DATE)) public_date "
                        f"FROM {T}CORPORATE_SHARE_HOLDER` h LEFT JOIN {T}ORGANIZATION` o ON o.ORGAN_CODE = h.SLAVE_ORGAN_CODE "
                        f"AND o.STATUS = 1 WHERE h.MASTER_ORGAN_CODE = '{{organ}}' AND h.STATUS = 1 AND DATE(h.PUBLIC_DATE) <= '{as_of}' "
                        f"QUALIFY ROW_NUMBER() OVER (PARTITION BY h.SLAVE_ORGAN_CODE ORDER BY h.PUBLIC_DATE DESC, h.UPDATE_DATE DESC) = 1",
        "individuals": individual_recipe("{organ}", as_of, named=True),
        "icb_names": f"SELECT DISTINCT ICB_CODE, ICB_NAME FROM {T}MARKET_INDUSTRY`",
        # bundle_version 7 (03/12/2026): lịch sự kiện doanh nghiệp cho ô Chất xúc tác của F2 (su_kien.csv): ngày FIIN công bố giữ nguyên,
        # kể cả ngày sau data_as_of (lịch đã công bố, như ĐHĐCĐ, ngày không hưởng quyền); lọc theo mã qua ORGANIZATION, không cần {organ}.
        "su_kien": su_kien_recipe(ticker, as_of),
        # T05 (30/11/2026): khối lượng, giá trị của VN-Index cho vnindex_daily.csv; khối mới, các khối trên giữ nguyên.
        "index_volume": f"SELECT FORMAT_DATE('%F', TRADE_DATE) d, MARKET_INDEX c, TOTAL_QTY q, TOTAL_AMT v FROM {T}MARKET_INDEX` "
                        f"WHERE CODE = 'VNINDEX' AND TRADE_DATE BETWEEN DATE_SUB(DATE '{as_of}', INTERVAL {INDEX_DAYS} DAY) "
                        f"AND '{as_of}'",
    }


def rows_by(rows, key):
    return {r[key]: r for r in rows}


def periods(statement_rows, as_of):
    """{label: row}: quarters `YYYYQn` and years `YYYY` that ended on or before data_as_of."""
    out = {}
    for r in statement_rows:
        y, q = int(r["y"]), int(r["q"])
        end = dt.date(y, 12, 31) if q == 5 else quarter_end(y, q)
        if end <= as_of:
            out[str(y) if q == 5 else f"{y}Q{q}"] = r
    return out


def lai_vay(value, st_debt, lt_debt, kind):
    """Số 0 ở dòng lãi vay của công ty chứng khoán có dư nợ cùng kỳ được coi là thiếu."""
    v = num(value)
    if kind == "SECURITIES" and v == 0 and (num(st_debt) or 0) + (num(lt_debt) or 0) > 0:
        return None
    return v


def fundamentals(is_rows, bs_rows, cf_rows, as_of, kind=None):
    i, b, c = periods(is_rows, as_of), periods(bs_rows, as_of), periods(cf_rows, as_of)
    income_fields = IS | ({"interest_expense": "ISS148"} if kind == "SECURITIES" else {})
    out = {}
    for label in sorted(set(i) | set(b) | set(c)):
        audits = [x.get(label, {}).get("audit") for x in (i, b, c)]
        row = {"period": label, "audit": "A" if "1" in audits else "U"}
        for src, codes in ((i, income_fields), (b, BS), (c, CF)):
            for column, code in codes.items():
                row[column] = bn((src.get(label) or {}).get(code))
        row["htm_short"] = bn(b.get(label, {}).get("NOC156"))
        if source := bs_source(b.get(label, {})):
            row["defect"] = source
        elif "Q" in label and label not in b:
            row["defect"] = "Thiếu bảng cân đối chính thức và báo cáo luỹ kế cùng ngày chốt."
        row["interest_expense"] = lai_vay(row["interest_expense"], row["st_debt"], row["lt_debt"], kind)
        out[label] = row
    quarters = [out[k] for k in out if "Q" in k]
    years = [out[k] for k in out if "Q" not in k]
    return quarters, years, (i, b, c)


def contiguous_tail(quarters):
    """The quarters after the last gap: a gap in the series is never bridged."""
    keys = [int(r["period"][:4]) * 4 + int(r["period"][-1]) for r in quarters]
    start = 0
    for n in range(1, len(keys)):
        if keys[n] - keys[n - 1] != 1:
            start = n
    return quarters[start:]


def statements(folder, sources, as_of, kind=None):
    is_paths = STATEMENTS["is"] | ({"interest_expense": "ISS148"} if kind == "SECURITIES" else {})
    for name, (paths, rows) in {"is": (is_paths, sources[0]), "bs": (STATEMENTS["bs"], sources[1]),
                                "cf": (STATEMENTS["cf"], sources[2])}.items():
        labels = sorted(rows, key=lambda k: (int(k[:4]), int(k[-1]) if "Q" in k else 5))
        header = ["path", *labels]
        lines = [{"path": "_audit", **{k: "Đã kiểm toán" if rows[k].get("audit") == "1" else "Chưa kiểm toán" for k in labels}}]
        for path_name, code in paths.items():
            values = {k: bn(rows[k].get(code)) for k in labels}
            if name == "is" and path_name == "interest_expense":
                for k, value in values.items():
                    debt = sources[1].get(k) or {}
                    values[k] = lai_vay(value, debt.get(BS["st_debt"]), debt.get(BS["lt_debt"]), kind)
            lines.append({"path": path_name, **values})
        write_csv(os.path.join(folder, "statements", f"{name}.csv"), header, lines)
        with open(os.path.join(folder, "statements", f"{name}.codes.json"), "w", encoding="utf-8") as f:
            json.dump(paths, f, ensure_ascii=False, indent=1)


def raw_block(folder, ticker, name, body, n):
    """raw/<name>.gbq.json: zt05/zt06 recompute sha256(body) and the row count n."""
    write_json(os.path.join(folder, "raw", f"{name}.gbq.json"),
               {"queryId": f"rt:{name}", "ticker": ticker, "name": name, "n": n,
                "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(), "body": body})


def csv_body(header, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for r in rows:
        writer.writerow([text(num(r.get(k)) if k in ("pct", "quantity") else r.get(k)) for k in header])
    return buffer.getvalue()


MAJOR_HOLDER = 0.009  # ZT-06: holders and individuals at 0,9 % or more


def individual_recipe(organ, as_of, named=False):
    """Cùng cơ sở số cổ phiếu cho truy vấn chính và truy vấn dự phòng không có tên."""
    quantity = "CASE WHEN h.QUANTITY_ADJUSTED > 0 THEN h.QUANTITY_ADJUSTED ELSE h.QUANTITY END"
    name = ", NULLIF(TRIM(p.FULL_NAME), '') name" if named else ""
    join = f" LEFT JOIN {T}PERSON` p ON p.PERSON_ID = h.PERSON_ID" if named else ""
    latest = (f"QUALIFY h.PERSON_ID IS NULL OR ROW_NUMBER() OVER (PARTITION BY h.PERSON_ID "
              f"ORDER BY h.PUBLIC_DATE DESC, ({quantity}) DESC) = 1" if named else "")
    return (f"WITH holders AS (SELECT h.STATUS status, h.APPOINTMENT_STATUS_CODE appointment_status_code, "
            f"h.IS_FOUNDER is_founder, h.STATE_ORGAN_CODE state_organ_code, {quantity} quantity, "
            f"h.PERCENTAGE * 100 percentage, FORMAT_DATE('%F', DATE(h.PUBLIC_DATE)) public_date{name} "
            f"FROM {T}INDIVIDUAL_SHARE_HOLDER` h{join} WHERE h.ORGAN_CODE = '{organ}' AND h.STATUS = 1 "
            f"AND DATE(h.PUBLIC_DATE) <= '{as_of}' {latest}) "
            f"SELECT ROW_NUMBER() OVER (ORDER BY quantity DESC, public_date DESC"
            f"{', name' if named else ''}) holder_no, holders.* FROM holders WHERE quantity > 0")


def individual_fetch(query, organ, as_of, sources, warnings):
    named_sql = individual_recipe(organ, as_of, named=True)
    try:
        rows = query(named_sql)
    except Exception as error:  # noqa: BLE001 - FIIN.PERSON là dữ liệu bổ sung.
        warnings.append(f"Chưa lấy được tên cổ đông cá nhân từ FIIN.PERSON ({type(error).__name__}). Dùng truy vấn cổ đông cũ.")
        old_sql = individual_recipe(organ, as_of)
        try:
            rows = query(old_sql)
        except Exception as fallback_error:  # noqa: BLE001 - báo thiếu dữ liệu thay vì dừng dựng bundle.
            warnings.append(f"Chưa thu thập được dữ liệu cổ đông cá nhân ({type(fallback_error).__name__}).")
            return None
        sources.append(source_of("individuals", old_sql, rows))
    else:
        sources.append(source_of("individuals", named_sql, rows))
    return rows


def individual_pct(quantity, outstanding):
    qty, shares = num(quantity), num(outstanding)
    if qty is None or shares is None or not (0 <= qty <= shares and shares > 0):
        return None
    return qty / shares * 100


def individual_write(folder, ticker, rows, outstanding):
    data = []
    for r in rows:
        pct = individual_pct(r.get("quantity"), outstanding) if outstanding else num(r.get("percentage"))
        if pct is not None and 0 < pct <= 100:
            data.append({**r, "percentage": pct})
    cols = ["holder_no", "status", "appointment_status_code", "is_founder", "state_organ_code", "quantity", "percentage", "public_date"]
    if any("name" in r for r in rows):
        cols.append("name")
    raw_block(folder, ticker, "individual_holders", csv_body(cols, data), len(data))


def ownership_blocks(folder, ticker, holders, parents, owner_ship, individuals, subsidiaries, outstanding=None):
    active = [h for h in holders if str(h.get("status")) == "1"]
    corp = [{"name": h["name"] or h["holder_code"], "holder_code": h["holder_code"], "country": h["country"],
             "organ_type": h["organ_type"], "ownership_type": h["ownership_type"], "quantity": int(num(h["quantity"]) or 0),
             "pct": num(h["pct"]), "public_date": h["public_date"]} for h in active if (num(h["pct"]) or 0) >= MAJOR_HOLDER]
    room = [{"date": r["date"], "foreign_owned": int(num(r["foreign_owned"]) or 0)} for r in owner_ship[-1:]]
    check = {"corp_rows": len(corp), "corp_quantity": sum(c["quantity"] for c in corp), "room_rows": len(room),
             "room_foreign_owned": sum(r["foreign_owned"] for r in room)}
    body = [{"k": "corp", "v": json.dumps(c, ensure_ascii=False)} for c in corp] + \
           [{"k": "room", "v": json.dumps(r, ensure_ascii=False)} for r in room] + [{"k": "chk", "v": json.dumps(check)}]
    raw_block(folder, ticker, "ownership_gbq", json.dumps(body, ensure_ascii=False), len(body))
    body = csv_body(["child_code", "parent_code", "parent_name", "parent_ticker", "pct", "public_date"], parents)
    raw_block(folder, ticker, "holder_parents", body, len(parents))
    all_rows = holders
    body = csv_body(["holder_code", "name", "holder_ticker", "country", "organ_type", "ownership_type", "quantity", "pct",
                     "public_date", "status"], all_rows)
    raw_block(folder, ticker, "corp_holders_all", body, len(all_rows))
    individual_write(folder, ticker, individuals, outstanding)
    subs = [{"name": s["name"] or s["organ_code"], "short_name": s["short_name"], "ticker": s["ticker"],
             "organ_code": s["organ_code"], "pct": num(s["pct"]), "quantity": int(num(s["quantity"]) or 0),
             "public_date": s["public_date"]} for s in subsidiaries]
    check = {"sub_rows": len(subs), "sub_pct_sum": round(math.fsum(s["pct"] or 0 for s in subs), 10)}
    body = [{"k": "sub", "v": json.dumps(s, ensure_ascii=False)} for s in subs] + [{"k": "chk", "v": json.dumps(check)}]
    raw_block(folder, ticker, "subsidiaries_gbq", json.dumps(body, ensure_ascii=False), len(body))
    return subs


def peer_recipes(tickers, as_of):
    names = ", ".join(f"'{t}'" for t in tickers)
    quarter_bs = (f"SELECT b.TICKER t, b.YEAR_REPORT y, b.LENGTH_REPORT q, b.IS_AUDIT audit, b.BSA78 eq, b.BSA210 mi "
                  f"FROM {T}ANL_V_STG_BS` b WHERE b.TICKER IN ({names}) AND b.STATUS = 1 "
                  f"AND b.YEAR_REPORT >= EXTRACT(YEAR FROM DATE '{as_of}') - 4 AND b.LENGTH_REPORT BETWEEN 1 AND 4 "
                  f"{bs_dates(as_of)}"
                  f"QUALIFY ROW_NUMBER() OVER (PARTITION BY b.TICKER, b.YEAR_REPORT, b.LENGTH_REPORT ORDER BY b.UPDATE_DATE DESC) = 1")
    return {
        "peer_ratios": f"SELECT TICKER t, FORMAT_DATE('%F', DATE(TRADING_DATE)) d, RTD3, RTD5, RTD11, RTD25, RTD30, RTD35 "
                       f"FROM {T}RATIO_TTM_DAILY` WHERE TICKER IN ({names}) AND DATE(TRADING_DATE) <= '{as_of}' "
                       f"AND DATE(TRADING_DATE) >= DATE_SUB(DATE '{as_of}', INTERVAL 30 DAY) "
                       f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY TRADING_DATE DESC, UPDATE_DATE DESC) = 1",
        "peer_is": f"SELECT i.TICKER t, i.YEAR_REPORT y, i.LENGTH_REPORT q, i.ISA3 rev, i.ISA5 gp, i.ISA22 np FROM {T}ANL_V_STG_IS` i "
                   f"WHERE i.TICKER IN ({names}) AND i.STATUS = 1 AND i.YEAR_REPORT >= EXTRACT(YEAR FROM DATE '{as_of}') - 3 "
                   f"QUALIFY ROW_NUMBER() OVER (PARTITION BY i.TICKER, i.YEAR_REPORT, i.LENGTH_REPORT ORDER BY i.UPDATE_DATE DESC) = 1",
        "peer_bs": f"{quarter_bs} UNION ALL " + bs_cumulative(names, "BSA78 eq, BSA210 mi", as_of.year - 4, as_of, many=True),
        "peer_org": f"SELECT o.TICKER t, o.ORGAN_SHORT_NAME name, g.exchange FROM {T}ORGANIZATION` o LEFT JOIN {T}GENERAL_INFO` g "
                    f"ON g.ticker = o.TICKER WHERE o.TICKER IN ({names}) AND o.STATUS = 1 "
                    f"QUALIFY ROW_NUMBER() OVER (PARTITION BY o.TICKER ORDER BY o.UPDATE_DATE DESC) = 1",
    }


def pct(a, b):
    return None if a is None or b is None or b <= 0 else (a / b - 1) * 100


def growth_cell(a, b):
    return "n.m." if a is not None and b is not None and b <= 0 else pct(a, b)


def pe_current(row):
    cap, profit = num(row.get("market_cap_bn")), num(row.get("npat_ttm_bn"))
    if cap is None or cap <= 0 or profit is None:
        return None
    return cap / profit if profit > 0 else "n.m."


PHAP_LY = dai_chung.PHAP_LY


def phap_ly_recipe(ticker, as_of):
    return dai_chung.recipes(ticker, as_of, T)["phap_ly"]


def phap_ly_write(folder, rows, as_of):
    start = (as_of - dt.timedelta(days=365)).isoformat()
    header = ["ngay", "tieu_de", "nguon"]
    hits = {(day(r.get("ngay")), r.get("tieu_de") or "", r.get("nguon") or "") for r in rows
            if r.get("muc") == "nang" or re.search(PHAP_LY, unicodedata.normalize("NFC", r.get("tieu_de") or ""), re.I)}
    write_csv(os.path.join(folder, "phap_ly.csv"), header, [
        dict(zip(header, row)) for row in sorted(hits)
        if start <= row[0] <= as_of.isoformat()
    ])


def plan_data(ticker, as_of, tin=()):
    path = os.path.join(config.REFERENCES, "ke-hoach-nam.csv")
    items, candidates = {}, {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if (r.get("ma") or "").strip().upper() != ticker:
                    continue
                metric, unit, source = ((r.get(k) or "").strip() for k in ("chi_tieu", "don_vi", "nguon"))
                if not (metric and unit and source) or (r.get("nam") or "").strip() != str(as_of.year):
                    continue
                try:
                    approved = dt.date.fromisoformat(r["ngay"].strip()) if r.get("ngay") else None
                    published = dt.date.fromisoformat(r["ngay_tin"].strip()) if r.get("ngay_tin") else None
                except ValueError:
                    continue
                if not (approved or published) or max(d for d in (approved, published) if d) > as_of:
                    continue
                if published:
                    # Tờ trình và số cũ được lưu trong CSV để đối chiếu. ZT-64 nhận mục tiêu đã công bố.
                    if r.get("tinh_chat") not in {"de_xuat", "ghi_lai_so_cu"}:
                        candidates.setdefault(metric, []).append(r)
                    continue
                value = num(r.get("gia_tri"))
                if value is None or not math.isfinite(value):
                    continue
                if metric not in items or items[metric]["ngay"] <= approved.isoformat():
                    items[metric] = {"metric": metric, "value": value, "unit": unit, "nguon": source, "ngay": approved.isoformat()}
    for r in tin:
        if r["tinh_chat"] not in {"de_xuat", "ghi_lai_so_cu"}:
            candidates.setdefault(r["chi_tieu"], []).append(r)
    other = []
    for metric, rows in candidates.items():
        r = select_plan(rows)
        if r is None:
            continue
        value = num(r.get("gia_tri"))
        if value is not None and not math.isfinite(value):
            continue
        record = {"metric": metric, "value": value, "unit": r["don_vi"], "nguon": r["nguon"], "ngay": r["ngay"],
                  "loai": r["loai"], "news_id": r["news_id"], "link": r["link"], "ngay_tin": r["ngay_tin"],
                  "trich_dan": r["trich_dan"], "approved": r["tinh_chat"] in {"da_thong_qua", "da_dieu_chinh"} or None}
        for column, key in (("tang_truong_pct", "growth_pct"), ("gia_tri_tu", "value_low"), ("gia_tri_den", "value_high")):
            if (number := num(r.get(column))) is not None and math.isfinite(number):
                record[key] = number
        if bound := r.get("moc"):
            record["moc"] = bound
            # Số giới hạn hoặc một kịch bản riêng không dùng làm mẫu số hoàn thành KHKD.
            if r["don_vi"] == "tỷ đồng":
                record["value"], record["bound_value"] = None, value
        if value is None and not any(key in record for key in ("growth_pct", "value_low")) and bound != "không chia":
            continue
        if metric in {"revenue", "toi", "pbt", "npat", "npat_parent"}:
            items[metric] = record
        else:
            other.append(record)
    if items or other:
        return {"year": as_of.year, "items": list(items.values()), **({"other_items": other} if other else {})}
    return None


def plan_info(data):
    if data is None:
        return {"state": "missing", "reason": "Chưa thu thập được kế hoạch năm cho mã và năm này"}
    return {"state": "ok", "file": "plan.json", "year": data["year"], "rows": len(data["items"]) + len(data.get("other_items", [])),
            "sha256": hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()}


def plan_write(folder, ticker, as_of, old_info=None):
    data = plan_data(ticker, as_of)
    path = os.path.join(folder, "plan.json")
    if data:
        write_json(path, data)
    elif (old_info or {}).get("sha256") and os.path.isfile(path):
        os.remove(path)  # Bảng kế hoạch đã rút các dòng từng được bundle ghi.
    return plan_info(data)


NHOM_LABELS = {"industrial_park": "Khu công nghiệp", "residential": "Nhà ở", "2773": "Vận tải biển",
               "ports": "Cảng biển", "pipes": "Ống nhựa", "power_construction": "Xây lắp điện",
               "securities_large": "Công ty chứng khoán vốn hóa lớn"}
SECURITIES_MIN_CAP_BN = 10_000


def peer_override(ticker, rows=(), *, for_table=False):
    """Rổ đã khai cho mã. Rổ theo ngành lấy từ bảng phân ngành, rổ chuyên biệt dùng danh sách mã đã đối chiếu."""
    path = config.TICKER_PARAMS
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig", newline="") as f:
        row = next((r for r in csv.DictReader(f) if r.get("ma") == ticker), {})
    group, _, explicit = (row.get("nhom_so_sanh") or "").partition(":")
    if for_table:
        # Rổ trình bày theo hoạt động. Giữ nguyên rổ đầu vào của mô hình định giá.
        from lib.dinh_gia_v2 import CFG
        if ticker in CFG["policy"]["requires_sotp"]:
            return {"ten": "Tập đoàn đa ngành", "ma": [ticker], "co_dinh": True, "da_nganh": True}
    if group not in NHOM_LABELS:
        return None
    omit = {t.strip() for t in (row.get("bo_ma") or "").split(",") if t.strip()}
    if explicit:
        members = {t.strip() for t in explicit.split(",") if t.strip()}
    else:
        with open(config.SECTOR_KEYS, encoding="utf-8-sig", newline="") as f:
            sectors = [r for r in csv.DictReader(f) if r["san"] in ("HOSE", "HNX", "UPCOM")]
        if group == "2773":
            members = {r["ma"] for r in sectors if r["icb4"] == group}
        elif group == "industrial_park":
            members = {r["ma"] for r in sectors if r["nhom_chu_ky"] == group}
        else:
            members = {r["ma"] for r in sectors if r["icb4"] == "8633" and r["nhom_chu_ky"] == "realestate"}
        with open(os.path.join(config.REFERENCES, "nhom-so-sanh.json"), encoding="utf-8") as f:
            ngoai_le = json.load(f).get(group, {})
        members.update(ngoai_le.get("them", []))
        members.difference_update(ngoai_le.get("bo", []))
    info = {"ten": NHOM_LABELS[group]}
    if for_table:
        with open(os.path.join(config.REFERENCES, "nhom-so-sanh.json"), encoding="utf-8") as f:
            groups = json.load(f).get("bang_11", {})
        if group in groups:
            # null giữ danh sách chuyên ngành đã khai. Không mở rộng để đủ ba mã.
            info["co_dinh"] = True
            if groups[group] is not None and not explicit:
                members = set(groups[group])
                icb = {r["ma"]: r["icb4"] for r in sectors}
                info["khac_icb"] = sorted(t for t in members if icb.get(t) != icb.get(ticker))
    if group == "securities_large":
        info["nguong_von_hoa_ty"] = SECURITIES_MIN_CAP_BN
        info["ma_bat_buoc"] = [t.strip() for t in explicit.split(",") if t.strip()]
        members |= {r["ticker"] for r in rows if (num(r.get("market_cap_bn")) or 0) >= SECURITIES_MIN_CAP_BN}
    return {**info, "ma": sorted((members - omit) | {ticker})}


def listed_icb_members(query, icb4):
    group = query(f"SELECT DISTINCT o.TICKER t FROM {T}ORGANIZATION` o JOIN {T}GENERAL_INFO` g ON g.ticker = o.TICKER "
                  f"WHERE o.ICB_CODE = '{icb4}' AND o.STATUS = 1 AND g.exchange IN ('HOSE', 'HNX', 'UPCOM')")
    return {r["t"] for r in group}


def sotp_fetch(query, ticker, as_of, units, sources, warnings):
    """Lấy riêng vốn hóa vì rổ so sánh đã loại công ty con. Không trộn nợ hợp nhất."""
    from lib.dinh_gia_v2 import listed_stakes, sotp_queries
    stakes = listed_stakes(units, ticker, as_of)
    result = {}
    for key, sql in sotp_queries(ticker, as_of, stakes).items():
        try:
            data = query(sql)
        except Exception as error:  # Thiếu một khối phải giữ các số đã xác nhận.
            warnings.append(f"Thiếu dữ liệu định giá từng phần ({key}, {type(error).__name__}).")
            continue
        sources.append(source_of("sotp_" + key, sql, data))
        if key in ("market", "books"):
            result[key] = data
        elif len(data) == 1 and data[0].get("ticker") == ticker:
            result[key] = dict(data[0], consolidated=False)
    return result


def related_peers(ticker, units, as_of):
    """Tỷ lệ trực tiếp theo điểm %, bổ sung sở hữu gián tiếp."""
    with open(os.path.join(config.REFERENCES, "nhom-so-sanh.json"), encoding="utf-8") as f:
        indirect = json.load(f).get("so_huu_gian_tiep", {}).get(ticker, [])
    latest = {}
    for r in units:
        t, day = r.get("ticker"), r.get("public_date") or ""
        if t and t != ticker and day <= as_of and day >= latest.get(t, ("", None))[0]:
            latest[t] = day, num(r.get("pct"))
    return set(indirect) | {t for t, (_, pct) in latest.items() if pct is not None and pct >= 20}


def peer_group(query, ticker, icb4, peers_extra, sources, omit=()):
    omit = set(omit)
    custom = peer_override(ticker)
    if custom:
        members = set(custom["ma"]) - omit
        if custom.get("nguong_von_hoa_ty"):
            members |= listed_icb_members(query, icb4) - omit
        custom["ma"] = sorted(set(custom["ma"]) - omit)
        if len(members - {ticker}) >= NHOM_TOI_THIEU or icb4 in (None, "", "0000"):
            return sorted(members), [], {"tuy_chon": custom}
        members |= listed_icb_members(query, icb4) - omit
    else:
        members = (listed_icb_members(query, icb4) - omit) | {ticker}
    members = sorted(members)
    added = [t for t in peers_extra if t not in members and t not in omit]
    them, info = nhom_icb2_fetch(query, ticker, icb4, members, sources)
    them = [x for x in them if x["ticker"] not in added and x["ticker"] not in omit]
    if custom:
        info["tuy_chon"] = custom
    if info.get("them"):
        info["them"] = [x["ticker"] for x in them]
    extra = [{"ticker": t, "in_icb_group": False, "why": "peers_extra"} for t in added] + nhom_icb2_added(them)
    return members + added + [x["ticker"] for x in them], extra, info


def run_all(query, sqls):
    """Independent queries side by side; the result keeps the order of sqls, so the bundle bytes do not change."""
    with ThreadPoolExecutor(config.QUERY_WORKERS) as pool:
        return dict(zip(sqls, pool.map(query, sqls.values())))


def bundle_rows(query, sqls, warnings):
    """Đọc các khối của bundle mới. Mất dữ liệu bổ sung thì giữ trạng thái thiếu của từng khối."""
    optional = {sql for name, sql in sqls.items() if name in dai_chung.NGUON or name in ("share_issues", "issue_results") or name.startswith("dl_")}

    def fetch(sql):
        if sql not in optional:
            return query(sql)
        try:
            return query(sql)
        except Exception:  # noqa: BLE001 - lỗi khối bổ sung không làm mất dữ liệu chính
            return None

    data = run_all(fetch, sqls)
    if any(name.startswith("dl_") and not rows for name, rows in data.items()):
        warnings.append("Thiếu một số chuỗi động lực. Xem danh sách nguồn thiếu trong thông tin gói dữ liệu.")
    for name, message in (("phap_ly", "Chưa kiểm tra được tin pháp lý."),
                          ("issue_results", "Chưa lấy được tin kết quả phát hành để đối chiếu quyền."),
                          ("share_issues", "Chưa lấy được dữ liệu phát hành cổ phiếu.")):
        if name in data and data[name] is None:
            warnings.append(message)
    for name, label in dai_chung.NGUON.items():
        if name != "phap_ly" and name in data and data[name] is None:
            warnings.append(f"Chưa lấy được {label}.")
    return data


def peer_rows(query, tickers, as_of):
    """peers.csv: bội số tại ngày giá, số năm gần nhất và số 4 quý."""
    data = run_all(query, peer_recipes(tickers, as_of))
    ratios, orgs = rows_by(data["peer_ratios"], "t"), rows_by(data["peer_org"], "t")
    stmt = {}
    for r in data["peer_is"]:
        stmt.setdefault(r["t"], {}).setdefault((int(r["y"]), int(r["q"])), {}).update(rev=bn(r["rev"]), gp=bn(r["gp"]), np=bn(r["np"]))
    for r in bs_with_cumulative(data["peer_bs"], many=True):
        mi = bn(r["mi"]) or 0.0
        eq = bn(r["eq"])
        stmt.setdefault(r["t"], {}).setdefault((int(r["y"]), int(r["q"])), {}).update(eq=None if eq is None else eq - mi)
    out = []
    for t in tickers:
        s, rt, org = stmt.get(t, {}), ratios.get(t), orgs.get(t, {})
        row = {"ticker": t, "name": org.get("name"), "exchange_code": org.get("exchange"), "as_of": as_of.isoformat()}
        if rt:
            shares = num(rt["RTD3"])
            mcap = bn(rt["RTD11"])
            row.update(pb=num(rt["RTD25"]), ev_ebitda=num(rt["RTD30"]), beta=num(rt["RTD35"]),
                       market_cap_bn=mcap, mcap_bn=mcap, ratio_date=rt["d"],
                       close=None if not shares or mcap is None else mcap * 1e9 / shares,
                       free_float_ratio=None if not shares or num(rt["RTD5"]) is None else num(rt["RTD5"]) / shares)
        years = sorted(k[0] for k in s if k[1] == 5 and dt.date(k[0], 12, 31) + dt.timedelta(days=90) <= as_of)
        if years:
            fy = years[-1]
            cur, prev = s[(fy, 5)], s.get((fy - 1, 5), {})
            avg_eq = (cur.get("eq"), prev.get("eq"))
            row.update(fy=fy, revenue=cur.get("rev"), npat=cur.get("np"),
                       gross_margin=None if not cur.get("rev") or cur.get("gp") is None else cur["gp"] / cur["rev"] * 100,
                       revenue_growth=pct(cur.get("rev"), prev.get("rev")), rev_growth=pct(cur.get("rev"), prev.get("rev")),
                       roe=None if None in avg_eq or not sum(avg_eq) or cur.get("np") is None
                       else 200 * cur["np"] / sum(avg_eq))
        quarters = sorted(k for k, v in s.items() if k[1] <= 4 and "np" in v and quarter_end(*k) <= as_of)
        if quarters:
            y, q = quarters[-1]
            idx = y * 4 + q - 1
            period = [s.get((i // 4, i % 4 + 1), {}) for i in range(idx - 7, idx + 1)]

            def total(rows, field):
                vals = [r.get(field) for r in rows]
                return sum(vals) if all(v is not None for v in vals) else None

            last, before = period[4:], period[:4]
            rev, np_, gp = (total(last, f) for f in ("rev", "np", "gp"))
            eq0, eq1 = before[-1].get("eq"), last[-1].get("eq")
            avg = (eq0 + eq1) / 2 if eq0 is not None and eq1 is not None else None
            row.update(last_quarter=f"{y}Q{q}", revenue_ttm_bn=rev, npat_ttm_bn=np_, toi_ttm_bn=0.0,
                       gross_margin_ttm_pct=None if not rev or gp is None else gp / rev * 100,
                       revenue_growth_ttm_pct=growth_cell(rev, total(before, "rev")),
                       npat_growth_ttm_pct=growth_cell(np_, total(before, "np")),
                       roe_ttm_pct=None if not avg or np_ is None else np_ / avg * 100)
            row["pe"] = pe_current(row)
        out.append(row)
    return out


def prices_daily(rows_adj, rows_raw, rows_traded, as_of_date, warnings, market_days=()):
    """Nối OHLC đã điều chỉnh và phần giá cũ. Khối lượng chỉ gồm lệnh khớp."""
    adjusted = {r["d"]: r for r in rows_adj}
    raw = {r["d"]: num(r["c"]) for r in rows_raw}
    traded = {r["d"]: r for r in rows_traded}
    first_adj = min(adjusted) if adjusted else None
    factor = None
    older = sorted(d for d in traded if first_adj is None or d < first_adj)
    if first_adj and (older or any(d < first_adj for d in raw)):
        previous = older[-1] if older else None
        market_at = bisect_left(market_days, first_adj)
        prev_session = market_days[market_at - 1] if market_at else max((d for d in raw if d < first_adj), default=previous)
        previous_close = num((traded.get(previous) or {}).get("c"))
        adjusted_previous = num(adjusted[first_adj].get("prev_close"))
        if adjusted_previous and adjusted_previous > 0 and previous_close and previous_close > 0 and previous == prev_session:
            # Cả hai bảng dùng nghìn đồng. Nhân × 1.000 khi ghi OHLC, sau khi áp dụng hệ số.
            factor = adjusted_previous / previous_close
            note = "giá tham chiếu phiên đầu trên giá đóng cửa phiên liền trước"
        else:
            warnings.append(f"Thiếu giá tham chiếu hoặc giá đóng cửa phiên liền trước {first_adj}. Dùng tỷ lệ hai giá cùng phiên nếu có.")
            close_adj = num(adjusted[first_adj]["c"])
            close_traded = num((traded.get(first_adj) or {}).get("c"))
            if close_adj and close_adj > 0 and close_traded and close_traded > 0:
                factor = close_adj / close_traded
                note = "tỷ lệ hai giá cùng phiên đầu"
    older = [d for d in older if d >= "2023-01-03"]
    unusable = [d for d in older if None in (num(traded[d]["c"]), num(traded[d]["h"]), num(traded[d]["l"]))
                or not num(traded[d]["l"]) <= num(traded[d]["c"]) <= num(traded[d]["h"])]
    if unusable:
        warnings.append(f"STOCK_PRICE: {len(unusable)} phiên trước {first_adj} có giá đóng cửa ngoài [thấp, cao] hoặc trống; "
                        f"OHLC chỉ dựng từ sau phiên {unusable[-1]}")
    sessions = sorted(set(adjusted) | set(raw) | set(older))
    start5 = dt.date(as_of_date.year - 6, 1, 1)
    full, no_match = [], []
    for d in sessions:
        if d < start5.isoformat():
            continue
        row = {"date": d, "close_raw": None if raw.get(d) is None else round(raw[d], 2)}
        t, a = traded.get(d), adjusted.get(d)
        v = None if t is None or num(t["v"]) is None else int(num(t["v"]) * 10)
        if t is None and a:  # lô 41b: phiên không có lệnh khớp (STOCK_PRICE không có dòng) → khối lượng khớp 0
            v = 0
            no_match.append(d)
        if a:
            row.update(open=1000 * num(a["o"]), high=1000 * num(a["h"]), low=1000 * num(a["l"]), close=1000 * num(a["c"]),
                       volume=v)
        elif d in older and factor and (not unusable or d > unusable[-1]):
            row.update(high=round(1000 * num(t["h"]) * factor, 2), low=round(1000 * num(t["l"]) * factor, 2),
                       close=round(1000 * num(t["c"]) * factor, 2), volume=v)
        full.append(row)
    if factor:
        warnings.append(f"OHLC trước {first_adj} = STOCK_PRICE × {factor:.6f} ({note}), không có giá mở cửa")
    return full, no_match


CO_GIA_DIEU_CHINH = "GIA_DIEU_CHINH_NGHI_SAI"
BIEN_DO_SAN = {"HOSE": 7, "HSX": 7, "HNX": 10, "UPCOM": 15}


def bo_sung_quyen(data, as_of):
    """Đối chiếu từng loại quyền với tin kết quả và tổng mức tăng RTD3 cùng ngày."""
    groups = {}
    for row in data.get("events") or []:
        ex, public = row.get("exright_date"), row.get("date")
        if row.get("type") != "ISS" or not ex or not public or not public <= ex <= as_of:
            continue
        title = re.search(r"Issues (dividend|bonus) shares at (\d+(?:\.\d+)?)%", row.get("event") or "", re.I)
        rate = num(row.get("exercise_ratio"))
        if not title or not rate or rate <= 0 or not math.isclose(float(title[2])/100, rate):
            continue
        method = "DIV" if title[1].lower() == "dividend" else "Bonus"
        groups.setdefault(ex, {})[method, rate] = row
    shares = {r["d"]: num(r["RTD3"]) for r in data.get("ratio_ttm_daily") or [] if r.get("RTD3")}
    issues = list(data.get("share_issues") or [])
    proof = []
    for ex, events in sorted(groups.items()):
        before = shares.get(max((d for d in shares if d < ex), default=""))
        after = shares.get(ex)
        if not before or not after or not math.isfinite(before) or not math.isfinite(after) or before <= 0:
            continue
        known = {(str(r.get("method")).lower(), num(r.get("exercise_ratio"))) for r in issues
                 if r.get("exright_date") == ex and r.get("issue_status") == "D"}
        rights = {(m.lower(), v) for m, v in events} | known
        if any(m not in ("div", "bonus") or not v or not math.isfinite(v) or v <= 0 for m, v in rights) or len({m for m, v in rights}) != len(rights):
            continue
        if abs(after / before - 1 - sum(v for _, v in rights)) >= .0001:
            continue
        for (method, rate), row in events.items():
            if (method.lower(), rate) in known:
                continue
            kind = r"trả cổ tức|chia cổ tức" if method == "DIV" else r"cổ phiếu thưởng|tăng vốn cổ phần từ|nguồn vốn chủ sở hữu"
            news = [r for r in data.get("issue_results") or [] if r.get("id") and ex <= (r.get("public_date") or "") <= as_of
                    and (dt.date.fromisoformat(r["public_date"]) - dt.date.fromisoformat(ex)).days <= 90
                    and re.search(r"kết quả (?:đợt )?phát hành (?:cổ phiếu|cp)\b", r.get("title") or "", re.I)
                    and re.search(kind, r["title"], re.I)]
            if not news:
                continue
            result = min(news, key=lambda r: (r["public_date"], str(r["id"])))
            issues.append(dict(public_date=row["date"], exright_date=ex, issue_date=None, method=method,
                               share_type=None, exercise_ratio=rate, plan_volume=None, issue_volume=None,
                               issue_price=row.get("value_per_share"), issue_status="D", issue_year=None))
            proof.append(dict(exright_date=ex, method=method, exercise_ratio=rate, news_id=result["id"],
                              result_date=result["public_date"], rtd3_before=before, rtd3_after=after))
    if proof:
        data["share_issues"] = issues
    return proof


def dieu_chinh_gia_quyen(rows, issues, events, exchange, as_of, warnings, market_days=(), *, tham_chieu=None):
    """Quy đổi bước nhảy vượt biên độ theo điều khoản quyền hoặc giá tham chiếu đã điều chỉnh của FIIN."""
    from lib.su_kien import CO_PHIEU_TU_VON_CHU

    limit = BIEN_DO_SAN.get(str(exchange or "").strip().upper())
    if limit is None:
        return
    free, paid, cash = {}, {}, {}

    def add(target, row, value):
        date = day(row.get("exright_date"))
        if date and date <= as_of:
            target.setdefault(date, set()).add(value)

    for r in issues or []:
        method, ratio, price = r.get("method"), num(r.get("exercise_ratio")), num(r.get("issue_price"))
        if r.get("issue_status") != "D" or ratio is None or not math.isfinite(ratio) or ratio <= 0:
            continue
        if method in ("Bonus", "DIV") and price in (None, 0):
            add(free, r, ratio)
        elif method == "Rights" and price and math.isfinite(price) and price > 0:
            add(paid, r, (ratio, price))
    for r in events or []:
        ratio, cash_per_share = num(r.get("exercise_ratio")), num(r.get("value_per_share"))
        if CO_PHIEU_TU_VON_CHU.search(r.get("event") or ""):
            if ratio and math.isfinite(ratio) and ratio > 0:
                add(free, r, ratio)
        elif r.get("type") == "DIV" and cash_per_share and math.isfinite(cash_per_share) and cash_per_share > 0:
            add(cash, r, cash_per_share)

    sessions = [r for r in rows if r.get("close")]
    limit_ratio = (limit + 0.5) / 100
    tham_chieu = tham_chieu or {}
    for prev, cur in zip(sessions, sessions[1:]):
        date = cur["date"]
        if abs(cur["close"] / prev["close"] - 1) <= limit_ratio:
            continue
        if market_days and bisect_left(market_days, date) - bisect_right(market_days, prev["date"]):
            continue
        reference = num(tham_chieu.get(date))
        source = "giá tham chiếu điều chỉnh của FiinGroup"
        if (date in free or date in paid) and all(len(group.get(date, ())) <= 1 for group in (free, paid, cash)):
            raw0, raw1 = (num(r.get("close_raw")) for r in (prev, cur))
            if raw0 and raw1 and min(raw0, raw1) > 0:
                bonus = next(iter(free.get(date, ())), 0)
                ratio, price = next(iter(paid.get(date, ())), (0, 0))
                dividend = next(iter(cash.get(date, ())), 0)
                theoretical = (raw0 - dividend + ratio * price) / (1 + bonus + ratio)
                if theoretical > 0 and abs(raw1 / theoretical - 1) <= limit_ratio:
                    reference = theoretical * cur["close"] / raw1
                    source = "điều khoản thực hiện quyền cổ phiếu"
        if not reference or reference <= 0 or not math.isfinite(reference) or abs(cur["close"] / reference - 1) > limit_ratio:
            continue
        factor = reference / prev["close"]
        for r in rows:
            if r["date"] >= date:
                break
            for col in ("open", "high", "low", "close"):
                if r.get(col) is not None:
                    r[col] = round(r[col] * factor, 2)
        warnings.append(f"Giá trước ngày {date} nhân {factor:.6f} theo {source}.")


def gia_dieu_chinh_nghi_sai(rows, exchange, listing_date=None, market_days=(), resume_dates=()):
    """Kiểm các bước giá đã điều chỉnh. Bỏ phiên chào sàn và phiên sau ít nhất 25 phiên thị trường không có giao dịch."""
    limit = BIEN_DO_SAN.get(str(exchange or "").strip().upper())
    if limit is None:
        return []
    excluded = set(resume_dates) | {listing_date}
    previous = None
    flags = []
    for row in sorted(rows, key=lambda r: r["date"]):
        close = num(row.get("close"))
        if close is None or close <= 0:
            continue
        current = row["date"]
        if previous:
            last_day, last_close = previous
            missing = bisect_left(market_days, current) - bisect_right(market_days, last_day)
            change = (close / last_close - 1) * 100
            if current not in excluded and missing < 25 and abs(change) > limit + 0.5 + 1e-9:
                flags.append({"ngay": current, "thay_doi_pct": change})
        previous = current, close
    return flags


def ghi_bv_fiin(folder, rtd, bs):
    """Giữ nguyên số đồng trước khi bảng cơ bản làm tròn đến triệu đồng."""
    write_csv(os.path.join(folder, "bv_fiin_ngay.csv"), ["date", "RTD3", "RTD7", "RTD25"],
              [dict(rtd[d], date=d) for d in sorted(rtd)[-60:]], digits=15)
    write_csv(os.path.join(folder, "bv_fiin_bs.csv"), ["y", "q", "bs_create", "bs_public", "BSA78", "BSA210", "BSA80"], bs)


def von_fiin(rtd):
    """Vốn tỷ đồng và các phiên liên tiếp có cùng số cổ phiếu, mới nhất trước."""
    history = []
    shares = num(rtd[max(rtd)].get("RTD3")) if rtd else None
    for day in sorted(rtd, reverse=True):
        r = rtd[day]
        n, bv, cap = (num(r.get(k)) for k in ("RTD3", "RTD7", "RTD11"))
        if not n or n <= 0 or n != shares:
            break
        eq = round(n * bv / 1e9, 6) if bv is not None else None
        period = f"{r['y']}Q{r['q']}" if r.get("y") and r.get("q") else None
        price = cap / n if cap else None
        # Với cùng kỳ và vốn, phiên mới hơn có giá cao hơn đã đủ để kiểm trần phát hành.
        if history and history[-1][1:3] == [period, eq] and (history[-1][3] or 0) >= (price or 0):
            continue
        history.append([day, period, eq, price])
    return {"equity_fiin_bn": history[0][2] if history else None, "equity_fiin_history": history}


def phien_khong_khop(dates, recent, tail=NO_MATCH_TAIL):
    """Lô 41b: phiên không có lệnh khớp (SEC_PRICE_ADJ có, STOCK_PRICE không có dòng; volume = 0) của prices_daily.csv. None khi không
    có phiên nào; else {so_phien, trong_20_phien_cuoi, so_phien_cuoi, ngay_trong_20_phien_cuoi, ngay_dau, ngay_cuoi, canh_bao}."""
    shown = {r["date"] for r in recent}
    days = sorted(d for d in dates if d in shown)
    if not days:
        return None
    last = {r["date"] for r in recent[-tail:]}
    inside = [d for d in days if d in last]
    return {"so_phien": len(days), "trong_20_phien_cuoi": len(inside), "so_phien_cuoi": min(tail, len(recent)),
            "ngay_trong_20_phien_cuoi": inside, "ngay_dau": days[0], "ngay_cuoi": days[-1],
            "canh_bao": f"{len(days)} phiên không có giao dịch khớp lệnh (STOCK_PRICE không có dòng, {days[0]} đến {days[-1]}): volume = 0; "
                        f"trong {min(tail, len(recent))} phiên cuối: {len(inside)}"}


def build(query, ticker, as_of, root, peers_extra=(), sector=None, sector_configs=None, fx_fetch=None, fx_cache=None):
    """Writes the bundle and extra_history under root; returns their paths and what was read.

    sector: {"cycle_group", "sector_key"} của mã (panel ngành ZT-73); sector_configs: cấu hình ZT-73/ZT-90 (load_sector_configs)
    hoặc {"error": lý do}. Không có thì panel ngành vắng, kèm lý do trong manifest.extras. fx_fetch: hàm (url, timeout) -> JSON
    của bảng tỷ giá (mặc định http_get_json; kiểm thử thay bằng fixture). fx_cache: thư mục tỷ giá dùng chung giữa các job
    (usd_vnd_rate), None thì không dùng.
    """
    as_of_date = dt.date.fromisoformat(as_of)
    first_year = as_of_date.year - 11
    data, sources, optional_warnings = {}, [], []
    org_sql = recipes(ticker, as_of, first_year)
    data["organization"] = query(org_sql["organization"])
    if not data["organization"]:
        raise ValueError(f"THIẾU ĐẦU VÀO: ticker — {ticker} không có trong ORGANIZATION. Không suy diễn.")
    org = data["organization"][0]
    organ = org["ORGAN_CODE"]
    kind = COMPANY_TYPES.get(org["COM_TYPE_CODE"], "COMPANY")
    all_sql = recipes(ticker, as_of, first_year, kind) if kind == "SECURITIES" else org_sql
    sqls = {name: sql.replace("{organ}", organ) for name, sql in all_sql.items() if name not in ("organization", "individuals")}
    data.update(bundle_rows(query, sqls, optional_warnings))
    data["individuals"] = individual_fetch(query, organ, as_of, sources, optional_warnings)
    for name, sql in sqls.items():
        if name == "is_cumulative" or data[name] is None:
            continue  # chỉ ghi khi có quý trống (bundle không có quý trống giữ nguyên manifest như trước 01/12/2026)
        sources.append({"block": name, "rows": len(data[name]), "query_sha256": hashlib.sha256(sql.encode()).hexdigest()[:16],
                        "rows_sha256": hashlib.sha256(json.dumps(data[name], sort_keys=True).encode()).hexdigest()[:16]})
    bank_data = bank_fetch(query, ticker, as_of, kind, sources)  # bundle_version 5: dòng BCTC, tỷ lệ riêng của ngân hàng
    notes_data = notes_fetch(query, ticker, as_of, kind, sources)  # bundle_version 6: dư nợ theo ngành, doanh thu theo loại
    # Quý thiếu ở view dựng từ báo cáo luỹ kế STATUS 1 của chính công ty, có đối chiếu (CUMULATIVE_SPANS, BID 2025Q3).
    is_codes = income_codes(kind)
    data["is"], filled = fill_quarters(data["is"], data.get("is_cumulative") or [], is_codes, as_of_date)
    data["bs"] = bs_with_cumulative(data["bs"], data["bs_cumulative"])
    if bank_data is not None:
        bank_data["bank_is"], _ = fill_quarters(bank_data["bank_is"], data.get("is_cumulative") or [],
                                                sorted(BANK_STATEMENTS["is"].values()), as_of_date)
    have_npat = {(int(r["y"]), int(r["q"])) for r in data["npat_quarterly"]}
    data["npat_quarterly"] = list(data["npat_quarterly"]) + [
        {"y": r["y"], "q": r["q"], "npat": r.get("ISA22")} for r in data["is"]
        if r.get("derived") and int(r["q"]) <= 4 and (int(r["y"]), int(r["q"])) not in have_npat]
    folder = os.path.join(root, "data", ticker, "bundle", as_of.replace("-", ""))
    extra = os.path.join(root, "data", ticker, "extra_history", as_of.replace("-", ""))
    if os.path.exists(os.path.join(folder, "manifest.json")):
        raise FileExistsError(f"{folder} đã có bundle; một bundle một ngày dữ liệu (N9): kéo lại vào thư mục mới")
    warnings = [VOLUME_NOTE]

    general = (data["general"] or [{}])[0]
    market_days = sorted({r["d"] for r in data["index"]})
    full, no_match = prices_daily(data["prices_adj"], data["close_raw"], data["volume"], as_of_date, warnings, market_days)
    references = {r["d"]: 1000 * price for r in data["prices_adj"] if (price := num(r.get("prev_close"))) is not None}
    rights = bo_sung_quyen(data, as_of)
    dieu_chinh_gia_quyen(full, data["share_issues"], data["events"], general.get("exchange"), as_of, warnings, market_days,
                        tham_chieu=references)
    price_flags = gia_dieu_chinh_nghi_sai(full, general.get("exchange"), day(org["listing_date"]), market_days)
    if price_flags:
        warnings.append(CO_GIA_DIEU_CHINH + ": " + ", ".join(r["ngay"] for r in price_flags))
    price_header = ["date", "open", "high", "low", "close", "close_raw", "volume", "value_bn", "foreign_net_bn",
                    "foreign_net_proxy_bn"]
    write_csv(os.path.join(extra, "prices_daily.csv"), price_header, full)
    recent = [r for r in full if r.get("close") is not None][-500:]
    write_csv(os.path.join(folder, "prices_daily.csv"), price_header, recent)
    no_match_info = phien_khong_khop(no_match, recent)
    if no_match_info:
        warnings.append(no_match_info["canh_bao"])
    index = [{"date": r["d"], "close": num(r["c"])} for r in sorted(data["index"], key=lambda r: r["d"])]
    write_csv(os.path.join(folder, "index_daily.csv"), ["date", "close"], index[-500:])
    write_csv(os.path.join(extra, "index_daily.csv"), ["date", "close"], index)

    # statements: quarters and years that ended by data_as_of (the quarter's own date, not FIIN's PUBLIC_DATE).
    quarters, years, by_period = fundamentals(data["is"], data["bs"], data["cf"], as_of_date, kind)
    quarters = contiguous_tail(quarters)
    write_csv(os.path.join(folder, "fundamentals_quarterly.csv"), FUND_HEADER, quarters, digits=3)
    write_csv(os.path.join(folder, "fundamentals_annual.csv"), FUND_HEADER, years, digits=3)
    write_csv(os.path.join(extra, "fundamentals_quarterly.csv"), EXTRA_FUND_HEADER, quarters, digits=3)
    statements(folder, by_period, as_of_date, kind)
    npat = sorted(((int(r["y"]), int(r["q"]), bn(r["npat"])) for r in data["npat_quarterly"]
                   if quarter_end(r["y"], r["q"]) <= as_of_date))
    write_csv(os.path.join(folder, "npat_quarterly.csv"), ["quarter", "npat_bn"],
              [{"quarter": f"{y}Q{q}", "npat_bn": v} for y, q, v in npat])
    # Only the periods of the fundamentals, so the data_as_of cut is the same.
    known = {r["period"] for r in quarters + years}
    ratio_rows = []
    for r in data["ratios"]:
        period = f"{r['y']}" if int(r["q"]) == 5 else f"{r['y']}Q{r['q']}"
        if period in known and (value := ratio_number(r["v"])) is not None:
            ratio_rows.append({"period": period, "field": RATIO_METRICS[r["m"]], "value": value * 100})
    if kind != "BANK":
        ratio_rows = nonbank_ratio_rows(ratio_rows, quarters, years, (p for p, r in by_period[1].items() if r.get("nguon_bcdkt")))
    write_ratio_rows(os.path.join(folder, "ratios.csv"), ratio_rows, kind)

    # multiples: provider series (ANL_V_METRIC_DAILY), EV/EBITDA RTD30, today's snapshot from RATIO_TTM_DAILY.
    rtd = {r["d"]: r for r in data["ratio_ttm_daily"] if r["d"] <= as_of}
    ghi_bv_fiin(folder, rtd, data.get("bv_fiin_bs") or [])
    write_csv(os.path.join(folder, "shares_history.csv"), ["date", "shares"],
              [{"date": d, "shares": num(rtd[d].get("RTD3"))} for d in sorted(rtd)])
    metric = {}
    for r in data["metric_daily"]:
        metric.setdefault(r["d"], {})[r["m"]] = num(r["v"])
    history = [{"date": d, "pe": metric[d].get("PE_TTM"), "pb": metric[d].get("PB_TTM"), "ps": metric[d].get("PS_TTM"),
                "ev_ebitda": num((rtd.get(d) or {}).get("RTD30"))} for d in sorted(metric)]
    # Việc 7d (09/12/2026, PROVISIONAL): P/E, P/B trễ quá 10 ngày (ANL dừng 15/04/2026 ở mã chỉ có dòng LFY) nối phần tự tính, có cảnh báo
    history = boi_so_tu_tinh.noi_dai(query, ticker, organ, as_of_date, history, sources, warnings)
    write_csv(os.path.join(folder, "valuation_history.csv"), ["date", "pe", "pb", "ps", "ev_ebitda"], history)
    daily = [{"ticker": ticker, "date": d, "pe": num(r["RTD21"]), "pb": num(r["RTD25"])} for d, r in sorted(rtd.items())]
    write_csv(os.path.join(folder, "valuation_daily.csv"), ["ticker", "date", "pe", "pb"], daily[-500:])
    last = rtd[max(rtd)] if rtd else {}
    from lib import fa_du_phong
    queries = []
    def query_backup(sql):
        queries.append(sql)
        return query(sql)
    try:
        backup = fa_du_phong.lay(query_backup, ticker, as_of)
    except RuntimeError as exc:
        warnings.append(f"Thiếu nguồn bổ sung định giá FIIN ({type(exc).__name__}).")
    else:
        write_json(os.path.join(folder, fa_du_phong.FILE), backup)
        sources.append({"block": "fa_cong_bo", "query_sha256": hashlib.sha256("\n".join(queries).encode()).hexdigest()[:16],
                        "rows": len(backup["statements"])+len(backup["ratios"]),
                        "rows_sha256": hashlib.sha256(json.dumps(backup, sort_keys=True).encode()).hexdigest()[:16]})
        if not last.get("RTD3"):
            today = next((r for r in backup["ratios"] if r["ma"] == ticker and r["d"] == as_of), {})
            if today.get("n") and last.get("d") == as_of:
                last = dict(last, RTD3=today["n"])
    shares = num(last.get("RTD3"))
    snapshot = {"ticker": ticker, "price_date": max(rtd) if rtd else None, "ratio_date": max(rtd) if rtd else None,
                "price": None if not shares or not num(last.get("RTD11")) else round(num(last["RTD11"]) / shares, 2),
                "shares_outstanding": None if shares is None else int(shares), "listed_shares": int(num(org["ISSUE_SHARE"])),
                "pe": num(last.get("RTD21")), "pb": num(last.get("RTD25")), "ev_ebitda": num(last.get("RTD30")),
                "beta_2y": num(last.get("RTD35")), "eps_ttm": num(last.get("RTD14")),
                "free_float_ratio": None if not shares or num(last.get("RTD5")) is None else num(last["RTD5"]) / shares}
    snapshot.update(von_fiin(rtd))
    snapshot["bs_public_dates"] = {k: r["bs_public"] for k, r in by_period[1].items() if r.get("bs_public")}
    extras = {"market_snapshot": stock_info(snapshot, general.get("exchange"), usd_vnd_rate(as_of_date, fx_fetch, cache=fx_cache))}
    write_json(os.path.join(folder, "market_snapshot.json"), snapshot)
    extras["vnindex_daily"] = vnindex_daily(folder, recent, data["index_volume"])
    if filled or _gap_quarters(folder):
        # Có quý trống KQKD: ghi kết quả xét (kể cả không dựng được) để lần dùng lại không truy vấn lại (fill_upgrade).
        extras["quarters_from_cumulative"] = filled
        sources.append(source_of("is_cumulative", sqls["is_cumulative"], data["is_cumulative"]))
    for f in filled:
        if f["state"] == "filled":
            warnings.append(f"BCTC quý {f['period']}: FIIN không có dòng STATUS 1 của quý; dựng = {f['rule']} (báo cáo luỹ kế "
                            f"STATUS 1), đối chiếu {'; '.join(f['check'])} khớp")
        else:
            warnings.append(f"BCTC quý {f['period']}: không có dòng STATUS 1, không dựng được từ luỹ kế ({f['reason']})")

    # share events. Announced by data_as_of but due later: the later dates are not facts yet (tier A A5).
    def known(row, announced):
        return {k: v if k == announced or not k.endswith("date") or not v or v <= as_of else "" for k, v in row.items()}

    issues, seen = [], set()
    for r in sorted(data["share_issues"] or [], key=lambda r: (r["public_date"] or "", r["exright_date"] or "")):
        row = known({k: day(v) if k.endswith("date") else v for k, v in r.items()}, "public_date")
        key = json.dumps(row, sort_keys=True)
        if key not in seen:
            seen.add(key)
            issues.append({**row, "exercise_ratio": num(row["exercise_ratio"]), "plan_volume": num(row["plan_volume"]),
                           "issue_volume": num(row["issue_volume"]), "issue_price": num(row["issue_price"])})
    if data["share_issues"] is not None:
        write_csv(os.path.join(folder, "share_issues.csv"), ["public_date", "exright_date", "issue_date", "method", "share_type",
                                                             "exercise_ratio", "plan_volume", "issue_volume", "issue_price",
                                                             "issue_status", "issue_year"], issues)
    events, seen = [], set()
    for r in sorted(data["events"], key=lambda r: r["date"]):
        e = known({k: day(v) if k.endswith("date") else v for k, v in r.items()}, "date")
        e["exercise_ratio"], e["value_per_share"] = num(e["exercise_ratio"]), num(e["value_per_share"])
        key = json.dumps(e, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            events.append(e)
    write_csv(os.path.join(folder, "events.csv"), ["date", "exright_date", "record_date", "type", "event", "exercise_ratio",
                                                   "value_per_share", "source"], events)
    write_csv(os.path.join(folder, "bctc_cong_bo.csv"), ["year", "quarter", "public_date"],
              quarter_public_dates(data.get("bctc_public") or [], filled, as_of))
    dividends = [known({k: day(v) if k.endswith("date") else v for k, v in r.items()}, "public_date")
                 for r in sorted(data["dividends"], key=lambda r: r["public_date"])]
    for dv in dividends:
        dv["exercise_rate"], dv["value_per_share"] = num(dv["exercise_rate"]), num(dv["value_per_share"])
    write_csv(os.path.join(folder, "dividends.csv"), ["public_date", "ex_right_date", "payment_date", "exercise_rate",
                                                      "value_per_share", "source_year", "duration"], dividends)
    news = sorted(data["news"], key=lambda r: (r["public_date"], r["id"]))
    write_csv(os.path.join(folder, "news.csv"), ["public_date", "source", "category", "title", "url", "id"], news)
    su_kien_info = su_kien_write(folder, data["su_kien"], as_of)
    # bundle_version 8 (03/12/2026): ba khối của thẻ bối cảnh (lib/the_gbq.py); lỗi khối nào thì khối đó vắng kèm lý do.
    boi_canh_info = boi_canh_write(folder, boi_canh_fetch(query, ticker, as_of, (sector or {}).get("sector_key"), sources))

    # profile and ownership.
    icb4 = org["ICB_CODE"] or ""
    icb2 = icb4[:2] + "00" if len(icb4) == 4 else ""
    icb_names = {r["ICB_CODE"]: r["ICB_NAME"] for r in data["icb_names"]}
    profile = {"ticker": ticker, "company_type": kind, "organization_name": org["ORGAN_NAME"],
               "organization_short_name": org["ORGAN_SHORT_NAME"], "exchange_code": general.get("exchange"),
               "listing_date": day(org["listing_date"]) or None, "industry_level_2": icb_names.get(icb2) or general.get("industry"),
               "icb2_code": icb2 or None, "industry_level_4": icb_names.get(icb4) or (f"ICB {icb4}" if icb4 else None),
               "icb_code": icb4 or None, "charter_capital_vnd": num(org["CHARTER_CAPITAL"]),
               "number_of_shareholders": num(org["NUMBER_OF_SHARE_HOLDER"]),
               "shareholder_list_date": day(org["holder_date"]) or None, "sector": general.get("sector")}
    write_json(os.path.join(folder, "profile.json"), profile)
    owner_ship = sorted(data["owner_ship"], key=lambda r: r["date"])
    warnings.extend(optional_warnings)
    subs = ownership_blocks(folder, ticker, data["holders"], data["holder_parents"], owner_ship, data["individuals"] or [],
                            data["subsidiaries"], snapshot["shares_outstanding"])
    ownership = {"share_basis": [{"outstanding_shares": snapshot["shares_outstanding"], "listed_shares": snapshot["listed_shares"]}],
                 "gbq": {"organization": {"outstanding_shares": int(num(org["OUT_STANDING_SHARE"])),
                                          "issue_shares": int(num(org["ISSUE_SHARE"]))},
                         "owner_ship": [{k: (num(v) if k != "date" else v) for k, v in r.items()} for r in owner_ship]},
                 "gbq_subsidiaries": {"units": [{**s, "pct": None if s["pct"] is None else s["pct"] * 100} for s in subs]}}
    write_json(os.path.join(folder, "ownership.json"), ownership)
    if kind == "COMPANY":
        valuations = sotp_fetch(query, ticker, as_of, ownership["gbq_subsidiaries"]["units"], sources, warnings)
        write_json(os.path.join(folder, "sotp.json"), valuations)
    if snapshot["shares_outstanding"] != ownership["gbq"]["organization"]["outstanding_shares"]:
        warnings.append(f"RATIO_TTM_DAILY.RTD3 {snapshot['shares_outstanding']} khác ORGANIZATION.OUT_STANDING_SHARE "
                        f"{ownership['gbq']['organization']['outstanding_shares']}: ZT-04 sẽ báo SHARE_COUNT_CONFLICT")

    omit = related_peers(ticker, ownership["gbq_subsidiaries"]["units"], as_of)
    members, extra_peers, nhom_info = peer_group(query, ticker, icb4, peers_extra, sources, omit)
    peers = peer_rows(query, members, as_of_date)
    if (nhom_info.get("tuy_chon") or {}).get("nguong_von_hoa_ty"):
        custom = peer_override(ticker, peers)
        peers = [r for r in peers if r["ticker"] in custom["ma"]]
        nhom_info["tuy_chon"] = custom
    write_csv(os.path.join(folder, "peers.csv"), PEERS_HEADER, peers)
    # bundle_version 4: tỷ lệ ngân hàng và phi tài chính của nhóm so sánh vào tệp mới (peers.csv giữ nguyên).
    peer_ratio_rows, peer_ratio_info = peer_ratios_fetch(query, folder, as_of_date, kind, sources)

    stale = (as_of_date - dt.date.fromisoformat(history[-1]["date"])).days if history else None
    if stale and stale > 7:
        warnings.append(f"valuation_history dừng {history[-1]['date']} (ANL_V_METRIC_DAILY), trễ {stale} ngày so data_as_of")

    # B5 (30/11/2026): panel BCTC quý của nhóm ngành cho ZT-73; các khối không có nguồn trong FIIN ghi lý do.
    extras["sector_panel"] = sector_panel(query, folder, as_of_date, sector or {}, sector_configs, sources)
    extras["plan"] = plan_write(folder, ticker, as_of_date)
    dai_chung.ghi(folder, data, ticker, as_of_date, extras)
    dong_luc.ghi(folder, data, as_of, extras)
    extras["consensus"] = dict(NOT_IN_FIIN["consensus"])
    extras["quarter_check"] = quarter_check(quarters, as_of_date)
    extras["nguon_bang_can_doi_quy"] = {r["period"]: r["defect"] for r in quarters if r.get("defect")}
    extras["peers_ratios"] = peer_ratios_write(folder, peer_ratio_rows, peer_ratio_info)
    if rights:
        extras["bo_sung_quyen"] = rights
    extras["su_kien"] = su_kien_info
    extras["boi_canh"] = boi_canh_info
    extras["nhom_so_sanh"] = nhom_info
    # Kỳ của fundamentals (như ratios.csv); tên `known` ở trên đã bị hàm cùng tên của khối sự kiện che.
    fund_periods = {r["period"] for r in quarters + years}
    extras["bank_statements"], extras["ratios_bank"] = bank_write(folder, bank_data, as_of_date, fund_periods)
    extras["loans_by_industry"], extras["revenue_by_type"] = notes_write(folder, notes_data, kind)
    if not extras["quarter_check"]["present"]:
        warnings.append(f"quý BCTC gần nhất {extras['quarter_check']['required']} chưa có (quý cuối "
                        f"{extras['quarter_check']['last'] or 'không có'})")
    if price_flags:
        extras["gia_dieu_chinh"] = {"co": CO_GIA_DIEU_CHINH, "phien": price_flags}
    if no_match_info:  # chỉ khi có phiên không khớp: bundle khác giữ nguyên từng byte
        extras["phien_khong_khop"] = {k: v for k, v in no_match_info.items() if k != "canh_bao"}
    manifest = {"ticker": ticker, "company_type": kind, "today": as_of, "provider": "gbq-fiin", "status": "ok",
                "refusals": [], "defects": [], "warnings": warnings, "built_by": "rt_bundle (harness acbs 1.1)",
                "bundle_version": BUNDLE_VERSION, "formula_version": FORMULA_BOOK["version"],
                "datasets": {"peers": {"added": extra_peers, "hash_ok": None},
                             **{s["block"]: {"rows": s["rows"], "rows_sha256": s["rows_sha256"], "query_sha256": s["query_sha256"],
                                             "source": "gbq-fiin"} for s in sources}},
                "extras": extras}
    manifest["cau_truc"] = cau_truc(folder, extra)
    write_json(os.path.join(folder, "manifest.json"), manifest)
    return {"bundle_dir": folder, "extra_history": extra, "company_type": kind, "organ_code": organ,
            "sector_text": profile["industry_level_2"], "sources": sources, "warnings": warnings,
            "quarters": [quarters[0]["period"], quarters[-1]["period"]] if quarters else None,
            "prices": [full[0]["date"], full[-1]["date"]] if full else None, "peers": [p["ticker"] for p in peers],
            "extras": extras}


# ------------------------------------------------------------------------------------------------ T05, B5 (30/11/2026)
# Mọi khối dưới đây là THÊM: tệp và khoá cũ của bundle giữ nguyên. Hợp đồng: hop-dong/bundle.md.

# UPGRADE_PARTS ghi nội dung từng phiên bản. Bản nâng cùng ngày giữ dữ liệu cũ và bổ sung phần còn thiếu.
BUNDLE_VERSION = 13


def cau_truc(folder, extra):
    """Lưu cả cột theo kỳ và các tệp riêng của từng loại doanh nghiệp."""
    result = {}
    for name, root in (("bundle", Path(folder)), ("extra_history", Path(extra))):
        files = {}
        for path in sorted(root.rglob("*")):
            if path.suffix not in (".csv", ".json") or path.name == "manifest.json":
                continue
            cols = []
            if path.suffix == ".csv":
                with path.open(encoding="utf-8-sig") as f:
                    cols = next(csv.reader(f), [])
            files[path.relative_to(root).as_posix()] = cols
        result[name] = files
    return result


def dung_lai_duoc(folder, extra, manifest):
    """Không nâng từng phần khi không chứng minh được gói còn đủ cấu trúc."""
    schema = manifest.get("cau_truc")
    if manifest.get("bundle_version") != BUNDLE_VERSION or not schema:
        return False
    root = Path(folder)
    try:
        actual = cau_truc(root, extra)
        for name, files in actual.items():
            if not schema.get(name) or any(k not in files or not set(cols) <= set(files[k])
                                           for k, cols in schema[name].items()):
                return False
        files = actual["bundle"]
        if not {"date", "shares"} <= set(files.get("shares_history.csv", [])) or "fa_cong_bo.json" not in files:
            return False
        market = json.loads((root / "market_snapshot.json").read_text(encoding="utf-8"))
        if not {"equity_fiin_bn", "equity_fiin_history", "bs_public_dates"} <= market.keys():
            return False
        with (root / "fundamentals_quarterly.csv").open(encoding="utf-8-sig") as f:
            periods = {r["period"] for r in csv.DictReader(f) if r.get("npat") or r.get("npat_parent") or r.get("pbt")}
        income = ["is", "is_bank"] if manifest["company_type"] == "BANK" else ["is"]
        return all({"path", *periods} <= set(files.get(f"statements/{k}.csv", [])) for k in income)
    except (OSError, ValueError, KeyError, csv.Error, TypeError, AttributeError):
        return False
UPGRADE_REASON = "Bundle cùng ngày nâng từ phiên bản {old} lên {new} ({parts})"
UPGRADE_PARTS = {2: "free_float, bloomberg_ticker, field_sources, vnindex_daily.csv, sector_panel/, extras",
                 3: "usd_vnd, usd_vnd_date, usd_vnd_source", 4: "peers_ratios.csv",
                 5: "statements/is_bank.csv, statements/bs_bank.csv (+ .codes.json), ratios_bank.csv (chỉ ngân hàng)",
                 6: "loans_by_industry.csv (ngân hàng), revenue_by_type.csv (phi tài chính)",
                 7: "su_kien.csv (lịch sự kiện doanh nghiệp cho ô Chất xúc tác của F2)",
                 8: "boi_canh_nganh.csv, boi_canh_tin.csv, boi_canh_hang_hoa.csv (thẻ bối cảnh)",
                 9: "extras.nhom_so_sanh; nhóm ICB cấp 4 thiếu mã thì peers.csv, peers_ratios.csv thêm dòng cùng ICB cấp 2 ở cuối tệp",
                 10: "phap_ly.csv, kế hoạch đã duyệt, nhóm so sánh đã khai và NIM quý",
                 11: "tên cổ đông cá nhân và rổ chứng khoán vốn hóa lớn",
                 12: "mẫu số NIM quý, số cổ phiếu của cổ đông cá nhân và cờ giá điều chỉnh",
                 13: "cổ đông cá nhân có tên, không lọc theo ngưỡng 0,9%"}
FX_RETRY_REASON = ("thử lại tỷ giá USD/VND: lần trước không lấy được (extras.market_snapshot.fx_retryable: lỗi mạng) hoặc tỷ giá "
                   "đang tắt mà nay đã bật")

# Hậu tố sàn của mã Bloomberg (quy ước Bloomberg cho cổ phiếu Việt Nam); FIIN không có bảng mã Bloomberg.
BLOOMBERG_SUFFIX = {"HOSE": "VN", "HNX": "VH", "UPCOM": "VM"}
BLOOMBERG_RULE = "suy từ mã và sàn (GENERAL_INFO.exchange): HOSE → VN, HNX → VH, UPCOM → VM; FIIN không có bảng mã Bloomberg"
# Tỷ giá theo ngày lấy từ bảng công khai của Vietcombank, qua bộ nhớ đệm dùng chung.
FX_DEFAULTS = {"enabled": True, "url": "https://www.vietcombank.com.vn/api/exchangerates?date={date}", "rate": "mid",
               "timeout_s": 10, "lookback_days": 7, "user_agent": "Mozilla/5.0 (compatible; rt-bundle/1.0)"}
# Lý do vắng khi tỷ giá tắt (runtime.json fx.enabled = false). Bundle dựng lúc tắt ghi fx_retryable = false; bật lại thì phải thử lại
# (FPT, ACB 27/11: bundle dựng 30/11 trong lúc tắt 14:39–17:02, lượt sau dùng lại bundle mà không bao giờ lấy tỷ giá).
FX_OFF = "tỷ giá USD/VND tắt"
FX_CACHE_NAME = "usd_vnd-{rate}-{day}.json"
FX_RULES = {"mid": "trung bình giá mua chuyển khoản và giá bán USD", "transfer": "giá mua chuyển khoản USD",
            "sell": "giá bán USD", "cash": "giá mua tiền mặt USD"}
NOT_IN_FIIN = {
    "consensus": {"state": "missing", "reason": "FIIN không có bảng dự phóng đồng thuận (CONSENSUS, FORECAST, ESTIMATE: không có "
                                                "cột nào, rà 30/11/2026); cột *_MUC_TIEU* của ANL_FIN_BCCP_FINAL, ANL_V_BCCP_FA2 là "
                                                "giá mục tiêu nội bộ ACBS, không phải đồng thuận; không suy diễn"},
}


def stock_info(snapshot, exchange, fx=None):
    """Thêm vào market_snapshot các khoá của cột thông tin cổ phiếu F2 (khối 5); khoá không có nguồn thì vắng, kèm lý do.
    fx: kết quả usd_vnd_rate."""
    sources, missing = {}, {}
    ratio = snapshot.get("free_float_ratio")
    if ratio is None:
        missing["free_float_pct"] = "RATIO_TTM_DAILY.RTD5 hoặc RTD3 trống tại ratio_date"
    else:
        snapshot["free_float_pct"] = ratio * 100
        snapshot["free_float_date"] = snapshot["ratio_date"]
        sources["free_float_pct"] = {"source": "FIIN.RATIO_TTM_DAILY RTD5 / RTD3 × 100 (RTD5 = ORGANIZATION.FREE_FLOAT)",
                                     "date": snapshot["ratio_date"]}
    suffix = BLOOMBERG_SUFFIX.get(str(exchange or "").strip().upper())
    if suffix:
        snapshot["bloomberg_ticker"] = f"{snapshot['ticker']} {suffix}"
        sources["bloomberg_ticker"] = {"source": "FIIN.GENERAL_INFO.exchange", "rule": BLOOMBERG_RULE}
    else:
        missing["bloomberg_ticker"] = f"sàn {exchange or 'trống'} không thuộc HOSE, HNX, UPCOM; không suy mã Bloomberg"
    retryable = apply_fx(snapshot, fx or {"missing": "chưa gọi bảng tỷ giá", "retryable": True}, sources, missing)
    snapshot["field_sources"] = sources
    return {"present": sorted(sources), "missing": missing, "fx_retryable": retryable}


def apply_fx(snapshot, fx, sources, missing):
    """Ghi usd_vnd, usd_vnd_date, usd_vnd_source vào snapshot (hoặc lý do vắng vào missing); trả fx_retryable."""
    if "missing" in fx:
        missing["usd_vnd"] = missing["usd_vnd_date"] = missing["usd_vnd_source"] = fx["missing"]
        return bool(fx.get("retryable"))
    for k in ("usd_vnd", "usd_vnd_date", "usd_vnd_source"):
        missing.pop(k, None)
    snapshot["usd_vnd"], snapshot["usd_vnd_date"], snapshot["usd_vnd_source"] = fx["value"], fx["date"], fx["source"]
    sources["usd_vnd"] = fx["field_source"]
    return False


def http_get_json(url, timeout):
    """GET công khai một URL JSON, thời gian chờ ngắn, User-Agent chung; không gửi dữ liệu nào."""
    request = urllib.request.Request(url, headers={"User-Agent": FX_DEFAULTS["user_agent"], "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.loads(reply.read().decode("utf-8"))


_http_get_json_real = http_get_json  # bản gốc, kể cả khi kiểm thử thay http_get_json


def fx_cached(cache, as_of, rate):
    """Tỷ giá (cách lấy `rate`) đã lấy được của ngày dữ liệu `as_of` ở thư mục dùng chung (stores/fx của nền tảng, mọi job cùng
    đọc), else None."""
    if not cache:
        return None
    try:
        with open(os.path.join(cache, FX_CACHE_NAME.format(rate=rate, day=as_of.isoformat())), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    ok = isinstance(got, dict) and isinstance(got.get("value"), (int, float)) and got["value"] > 0 and got.get("date") \
        and got.get("source") and isinstance(got.get("field_source"), dict)
    return got if ok else None


def fx_keep(cache, as_of, rate, got):
    """Ghi tỷ giá vừa lấy được vào thư mục dùng chung (ghi tệp tạm rồi đổi tên: job song song không đọc nửa tệp)."""
    if not cache:
        return
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, FX_CACHE_NAME.format(rate=rate, day=as_of.isoformat()))
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def fx_retry_due(manifest):
    """Bundle phải thử lại tỷ giá: lần trước lỗi mạng (fx_retryable), hoặc lần trước tỷ giá đang tắt mà nay đã bật."""
    info = (manifest.get("extras") or {}).get("market_snapshot") or {}
    if info.get("fx_retryable"):
        return True
    why = str((info.get("missing") or {}).get("usd_vnd") or "")
    return why.startswith(FX_OFF) and bool({**FX_DEFAULTS, **(config.SETTINGS.get("fx") or {})}.get("enabled"))


def usd_vnd_rate(as_of, fetch=None, settings=None, cache=None):
    """Tỷ giá USD/VND của ngày dữ liệu từ bảng tỷ giá Vietcombank; thứ Bảy, Chủ nhật hoặc ngày chưa có bảng thì lùi về
    ngày trước đó (tối đa lookback_days lần gọi) và ghi đúng ngày đó. Lỗi mạng, hết giờ, phản hồi hỏng: dừng ngay, trả
    {"missing", "retryable": True}. Phản hồi phải mang đúng ngày đã hỏi (API trả bảng hôm nay khi ngày sai dạng).

    cache: thư mục tỷ giá dùng chung giữa các job (bundle_build: stores/fx, mọi lời gọi của nền tảng đều kéo về). Đã có tỷ giá của
    ngày dữ liệu thì dùng lại đúng kết quả đó, không gọi mạng (100 mã chạy song song cùng một ngày dữ liệu); lấy được thì ghi vào."""
    cfg = {**FX_DEFAULTS, **(config.SETTINGS.get("fx") or {}), **(settings or {})}
    if not cfg.get("enabled"):
        return {"missing": f"{FX_OFF} (references/runtime.json fx.enabled = false)", "retryable": False}
    rate = cfg["rate"] if cfg["rate"] in FX_RULES else "mid"
    kept = fx_cached(cache, as_of, rate)
    if kept is not None:
        return kept
    got = _usd_vnd_fetch(as_of, fetch, cfg)
    if "missing" not in got:
        try:
            fx_keep(cache, as_of, rate, got)
        except OSError:
            pass  # không ghi được bản dùng chung thì vẫn dùng tỷ giá vừa lấy
    return got


def _usd_vnd_fetch(as_of, fetch, cfg):
    """Gọi bảng tỷ giá theo cfg (usd_vnd_rate)."""
    fetch = fetch or http_get_json
    host = urllib.parse.urlparse(cfg["url"]).hostname
    rate = cfg["rate"] if cfg["rate"] in FX_RULES else "mid"
    day, tried = as_of, 0
    while tried < int(cfg["lookback_days"]):
        if day.weekday() >= 5:
            day -= dt.timedelta(days=1)
            continue
        url = cfg["url"].format(date=day.isoformat())
        tried += 1
        try:
            body = fetch(url, float(cfg["timeout_s"]))
        except Exception as error:  # noqa: BLE001 — không có mạng, hết giờ, phản hồi hỏng: vắng khoá, không hỏng bundle
            return {"missing": f"không lấy được bảng tỷ giá {host} ngày {day.isoformat()}: {type(error).__name__}: "
                               f"{str(error)[:160]}", "retryable": True}
        if not isinstance(body, dict) or str(body.get("Date") or "")[:10] != day.isoformat() or not body.get("Data"):
            day -= dt.timedelta(days=1)
            continue
        usd = next((r for r in body["Data"] if isinstance(r, dict) and r.get("currencyCode") == "USD"), None)
        quotes = {k: num((usd or {}).get(k)) for k in ("cash", "transfer", "sell")}
        need = ("transfer", "sell") if rate == "mid" else (rate,)
        if any(not quotes[k] or quotes[k] <= 0 for k in need):
            return {"missing": f"bảng tỷ giá {host} ngày {day.isoformat()} không có giá USD hợp lệ ({rate})",
                    "retryable": False}
        value = (quotes["transfer"] + quotes["sell"]) / 2 if rate == "mid" else quotes[rate]
        return {"value": value, "date": day.isoformat(),
                "source": f"Vietcombank, bảng tỷ giá ngày {day.isoformat()}: {FX_RULES[rate]}",
                "field_source": {"source": url, "date": day.isoformat(), "rule": FX_RULES[rate], "quotes": quotes,
                                 "updated": body.get("UpdatedDate")}}
    return {"missing": f"bảng tỷ giá {host} không có số trong {cfg['lookback_days']} lần gọi tới {as_of.isoformat()}",
            "retryable": True}


def vnindex_daily(folder, prices, index_rows):
    """vnindex_daily.csv: VN-Index (điểm, khối lượng, giá trị) trên đúng lịch phiên của prices_daily.csv của bundle."""
    by_day = {}
    for r in index_rows:
        by_day.setdefault(r["d"], set()).add((num(r["c"]), num(r["q"]), num(r["v"])))
    rows, missing, conflict = [], [], []
    for p in prices:
        values = by_day.get(p["date"]) or set()
        if len(values) > 1:
            conflict.append(p["date"])  # hai dòng khác số cho một phiên: để trống, không chọn
        one = next(iter(values)) if len(values) == 1 else (None, None, None)
        if one[0] is None:
            missing.append(p["date"])
        rows.append({"date": p["date"], "close": p.get("close"), "volume": p.get("volume"), "vnindex_close": one[0],
                     "vnindex_volume_mn": one[1], "vnindex_value_bn": one[2]})
    write_csv(os.path.join(folder, "vnindex_daily.csv"), VNINDEX_HEADER, rows)
    out = {"rows": len(rows), "first": rows[0]["date"] if rows else None, "last": rows[-1]["date"] if rows else None,
           "index_missing": len(missing), "source": "FIIN.MARKET_INDEX CODE = 'VNINDEX' (MARKET_INDEX, TOTAL_QTY, TOTAL_AMT); "
                                                     "close, volume chép từ prices_daily.csv"}
    if missing:
        out["index_missing_dates"] = missing[:20]
    if conflict:
        out["index_conflict_dates"] = conflict[:20]
    return out


VNINDEX_HEADER = ["date", "close", "volume", "vnindex_close", "vnindex_volume_mn", "vnindex_value_bn"]


def quarter_check(quarters, as_of):
    """SPEC-01 quarter_present: quý phải có = quý cuối kết thúc trước data_as_of ít nhất 30 ngày (luật ZT-64, như kiem_bundle)."""
    y, n = as_of.year, (as_of.month - 1) // 3
    while True:
        if n == 0:
            y, n = y - 1, 4
        if quarter_end(y, n) + dt.timedelta(days=30) <= as_of:
            break
        n -= 1
    need = f"{y}Q{n}"
    have = [r["period"] for r in quarters if r.get("npat_parent") is not None]
    last = have[-1] if have else None
    key = lambda p: (int(p[:4]), int(p[-1]))  # noqa: E731
    return {"required": need, "last": last, "present": bool(last) and key(last) >= key(need),
            "rule": "quý cuối của fundamentals_quarterly.csv có npat_parent; quý phải có = quý kết thúc trước data_as_of "
                    "ít nhất 30 ngày (luật ZT-64)"}


# Panel ngành (ZT-73 sector_cycle.panel@1 + company_type), dựng theo cấu hình ZT-90 sector_panel_pull@0.1.0 (mã FIIN, hệ
# số, biểu mẫu theo loại hình) và mục `sectors`, `cycle_groups`, `fields` của cấu hình ZT-73 (thành viên, đơn vị): đọc
# từ gói ztools lúc chạy, không chép.
ZT73_CONFIG = "ztools/tools/zt73_sector_cycle/config/sector_cycle.config@0.1.0.json"
ZT90_CONFIG = "ztools/tools/zt90_sector_panel_pull/config/sector_panel_pull.config@0.1.0.json"
PANEL_HEADER = ["ticker", "icb_code", "period", "field", "value", "unit", "as_of", "source", "company_type"]
MEMBER_HEADER = ["ticker", "organ_code", "icb_code", "company_type", "template", "exchange", "status", "pulled", "reason"]
PANEL_BATCH = 70  # công ty mỗi câu: 36 kỳ × 70 < 3.000 dòng
STATEMENT_VIEWS = {"IS": ("ANL_V_STG_IS", "INCOME_STATEMENT_ID"), "BS": ("ANL_V_STG_BS", "BALANCE_SHEET_ID"),
                   "CF": ("ANL_V_STG_CF", "CASH_FLOW_ID")}


def load_sector_configs(package_root):
    """Cấu hình ZT-73 và ZT-90 trong gói ztools (thư mục chứa ztools/); lỗi thì ném OSError hoặc ValueError."""
    with open(os.path.join(package_root, ZT73_CONFIG), encoding="utf-8") as f:
        zt73 = json.load(f)
    with open(os.path.join(package_root, ZT90_CONFIG), encoding="utf-8") as f:
        zt90 = json.load(f)
    return {"zt73": zt73, "zt90": zt90}


def measured_sector(zt73, cycle_group, sector_key):
    """Mục `sectors` của ZT-73 được đo: cycle_group (bỏ dấu tạm) qua cycle_groups, không có thì sector_key; như ZT-73 _cycle_group."""
    cg = zt73.get("cycle_groups") or {}
    if cycle_group:
        mark = cg.get("mark", "*")
        key = cycle_group[: -len(mark)] if cycle_group.endswith(mark) else cycle_group
        target = (cg.get("groups") or {}).get(key)
        return (target, None) if target in zt73["sectors"] else (None, f"nhóm chu kỳ {cycle_group} không có trong cycle_groups của ZT-73")
    if sector_key in zt73["sectors"]:
        return sector_key, None
    return None, f"không có cycle_group, sector_key {sector_key or 'trống'} không là mục sectors của ZT-73"


def quarter_window(as_of, n):
    """(quý đầu, quý cuối) dạng chỉ số y*4+q-1: n quý tới quý cuối đã kết thúc ở data_as_of."""
    last = as_of.year * 4 + (as_of.month - 1) // 3 - 1
    while quarter_end(last // 4, last % 4 + 1) > as_of:
        last -= 1
    return last - n + 1, last


def quarter_label(idx):
    return f"{idx // 4}Q{idx % 4 + 1}"


def scaled(value, scale):
    """Giá trị của nhà cung cấp × hệ số, chính xác (Decimal), dạng thập phân không mũ; None khi trống."""
    from decimal import Decimal, InvalidOperation
    if value is None or str(value).strip() == "":
        return None
    try:
        d = Decimal(str(value).strip()) * Decimal(scale)
    except InvalidOperation:
        raise ValueError(f"giá trị {str(value)[:20]!r} không phải số thập phân") from None
    if d == 0:
        return "0"
    t = format(d.normalize(), "f")
    return t.rstrip("0").rstrip(".") if "." in t else t


def panel_members_sql(sector_cfg):
    codes = ", ".join(f"'{c}'" for c in sector_cfg.get("icb_codes") or []) or "''"
    tickers = ", ".join(f"'{t}'" for t in sector_cfg.get("tickers") or []) or "''"
    return (f"SELECT TICKER ticker, ORGAN_CODE organ_code, ICB_CODE icb_code, COM_TYPE_CODE com_type_code, COM_GROUP_CODE "
            f"exchange, CAST(STATUS AS STRING) status FROM {T}ORGANIZATION` WHERE STATUS = 1 AND TICKER IS NOT NULL "
            f"AND (ICB_CODE IN ({codes}) OR TICKER IN ({tickers})) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER ORDER BY UPDATE_DATE DESC, ORGAN_CODE DESC) = 1")


def panel_sqls(organs, columns, y_from, y_to, as_of):
    """Truy vấn dạng rộng (một dòng mỗi công ty và kỳ) cho từng bảng có cột cần đọc; như ZT-90 nhưng không UNPIVOT."""
    names = ", ".join(f"'{o}'" for o in organs)
    out = {}
    for key, (view, id_col) in STATEMENT_VIEWS.items():
        if columns.get(key):
            table = "BALANCE_SHEET" if key == "BS" else view
            lengths = "IN (1, 2, 3, 4, 5, 6, 9)" if key == "BS" else "BETWEEN 1 AND 4"
            dates = bs_dates(as_of) if key == "BS" else f"AND DATE(PUBLIC_DATE) <= '{as_of}' "
            out[f"sector_{key.lower()}"] = (
                f"SELECT ORGAN_CODE organ_code, YEAR_REPORT y, LENGTH_REPORT l, FORMAT_DATE('%F', DATE(PUBLIC_DATE)) public_date, "
                f"FORMAT_DATE('%F', DATE(UPDATE_DATE)) update_date, {', '.join(columns[key])} FROM {T}{table}` "
                f"WHERE ORGAN_CODE IN ({names}) AND STATUS = 1 AND LENGTH_REPORT {lengths} "
                f"AND YEAR_REPORT BETWEEN {y_from} AND {y_to} {dates}"
                f"QUALIFY ROW_NUMBER() OVER (PARTITION BY ORGAN_CODE, YEAR_REPORT, LENGTH_REPORT "
                f"ORDER BY UPDATE_DATE DESC, {id_col} DESC) = 1")
    if columns.get("RT"):
        out["sector_ratios"] = (
            f"SELECT ORGAN_CODE organ_code, YEAR_REPORT y, LENGTH_REPORT l, INDEX_BASIS basis, "
            f"FORMAT_DATE('%F', DATE(UPDATE_DATE)) update_date, {', '.join(columns['RT'])} FROM {T}RATIO_TTM` "
            f"WHERE ORGAN_CODE IN ({names}) AND STATUS = 1 AND YEAR_REPORT BETWEEN {y_from} AND {y_to} "
            f"AND ((LENGTH_REPORT BETWEEN 1 AND 4 AND INDEX_BASIS = 'TTM') OR (LENGTH_REPORT = 5 AND INDEX_BASIS = 'MRY')) "
            # Không lọc UPDATE_DATE <= data_as_of như ZT-90: RATIO_TTM có một dòng mỗi kỳ và UPDATE_DATE của kỳ mới nhất
            # được làm mới mỗi phiên, nên lọc thì mất quý mới nhất khi chạy sau ngày dữ liệu. ZT-73 tự xét kỳ dùng được
            # (as_of <= data_as_of hoặc cuối quý + độ trễ công bố của ZT-26).
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY ORGAN_CODE, YEAR_REPORT, LENGTH_REPORT "
            f"ORDER BY UPDATE_DATE DESC, TRADING_DATE DESC, RATIO_TTM_ID DESC) = 1")
    return out


def panel_members(rows, zt90, sector_template):
    """members.csv như ZT-90 convert.members: loại hình, biểu mẫu, có kéo không và vì sao."""
    m = zt90["membership"]
    out = []
    for r in sorted(rows, key=lambda r: r.get("ticker") or ""):
        t = (r.get("ticker") or "").strip().upper()
        ctype = m["company_types"].get((r.get("com_type_code") or "").strip().upper(), m["default_company_type"])
        tmpl = m["type_templates"].get(ctype, sector_template)
        if tmpl not in zt90["templates"]:
            tmpl = "generic"
        ex, st = (r.get("exchange") or "").strip(), str(r.get("status") or "").strip()
        why = []
        if not re.match(m["ticker_pattern"], t):
            why.append(f"mã không khớp {m['ticker_pattern']}")
        if ex not in m["exchanges"]:
            why.append(f"sàn {ex or '-'} (không niêm yết: {', '.join(m['exchanges'])})")
        if st not in m["status"]:
            why.append(f"status {st or '-'}")
        if ctype not in zt90["templates"][tmpl]["company_types"]:
            why.append(f"loại hình {ctype} không hợp biểu mẫu {tmpl}")
        out.append({"ticker": t, "organ_code": (r.get("organ_code") or "").strip(), "icb_code": (r.get("icb_code") or "").strip(),
                    "company_type": ctype, "template": tmpl, "exchange": ex, "status": st, "pulled": "no" if why else "yes",
                    "reason": "; ".join(why)})
    seen = set()  # một tổ chức hai mã: giữ mã đầu theo thứ tự
    for x in out:
        if x["pulled"] == "yes":
            if x["organ_code"] in seen:
                x["pulled"], x["reason"] = "no", f"ORGAN_CODE {x['organ_code']} đã có dưới mã khác"
            seen.add(x["organ_code"])
    return out


def sector_panel(query, folder, as_of, sector, configs, sources):
    """sector_panel/panel.csv và members.csv cho ZT-73; trả bản ghi cho manifest.extras (vắng thì `missing` kèm lý do)."""
    info = {"cycle_group": sector.get("cycle_group"), "sector_key": sector.get("sector_key")}
    if not configs or configs.get("error"):
        return {**info, "missing": f"không đọc được cấu hình ZT-73/ZT-90 trong gói ztools: {(configs or {}).get('error') or 'không có'}"}
    zt73, zt90 = configs["zt73"], configs["zt90"]
    target, why = measured_sector(zt73, sector.get("cycle_group"), sector.get("sector_key"))
    if not target:
        return {**info, "missing": why}
    sector_cfg = zt73["sectors"][target]
    sector_template = (zt90["sectors"].get(target) or {}).get("template") or sector_cfg.get("template") or "generic"
    info.update(sector=target, template=sector_template)
    if not (sector_cfg.get("icb_codes") or sector_cfg.get("tickers")):
        return {**info, "missing": f"mục {target} của ZT-73 chưa có mã ICB hay danh sách mã"}
    sql = panel_members_sql(sector_cfg)
    rows = query(sql)
    sources.append(source_of("sector_members", sql, rows))
    members = panel_members(rows, zt90, sector_template)
    pulled = [x for x in members if x["pulled"] == "yes"]
    info.update(members=len(members), pulled=len(pulled))
    if not pulled:
        return {**info, "missing": f"nhóm {target}: không có công ty niêm yết nào khớp tại {as_of.isoformat()}"}
    # Trường của biểu mẫu từng công ty (ZT-90), chỉ trường ZT-73 biết và cùng đơn vị (ZT-73 bỏ dòng sai đơn vị).
    known, skipped = zt73["fields"], set()
    fields_of = {}
    for tmpl in sorted({x["template"] for x in pulled}):
        names = []
        for name in zt90["templates"][tmpl]["fields"]:
            f = zt90["fields"][name]
            if name not in known or known[name]["unit"] != f["unit"]:
                skipped.add(name)
                continue
            names.append(name)
        fields_of[tmpl] = names
    columns = {}
    for names in fields_of.values():
        for name in names:
            f = zt90["fields"][name]
            columns.setdefault(f["table"], set()).add(f["code"])
    columns = {k: sorted(v, key=lambda c: (len(c), c)) for k, v in columns.items()}
    q_first, q_last = quarter_window(as_of, int(zt90["periods"]["quarters_default"]))
    # Từng nhóm PANEL_BATCH công ty: mỗi câu trả ít hơn 3.000 dòng (trần một trang của execute_sql_readonly).
    organs = [x["organ_code"] for x in pulled]
    batch = min(PANEL_BATCH, 2999 // (7 * (q_last // 4 - q_first // 4 + 1))) if columns.get("BS") else PANEL_BATCH
    batches = [organs[i:i + batch] for i in range(0, len(organs), batch)]
    sqls = {f"{name}#{n}": sql for n, part in enumerate(batches)
            for name, sql in panel_sqls(part, columns, q_first // 4, q_last // 4, as_of.isoformat()).items()}
    got = run_all(query, sqls)
    data = {}
    for key, part in got.items():
        data.setdefault(key.split("#")[0], []).extend(part)
    for name in data:
        joined = "\n".join(sql for key, sql in sqls.items() if key.split("#")[0] == name)
        sources.append(source_of(name, joined, data[name]))
    by_org = {x["organ_code"]: x for x in pulled}
    code_field = {tmpl: {(zt90["fields"][n]["table"], zt90["fields"][n]["code"]): n for n in names}
                  for tmpl, names in fields_of.items()}
    cells, restated = {}, set()
    for key, name in (("IS", "sector_is"), ("BS", "sector_bs"), ("CF", "sector_cf"), ("RT", "sector_ratios")):
        rows = data.get(name) or []
        view = STATEMENT_VIEWS[key][0] if key != "RT" else "RATIO_TTM"
        if key == "BS":
            view = "BALANCE_SHEET"
            rows = bs_with_cumulative([{**r, "t": r["organ_code"], "q": r["l"]} for r in rows], many=True)
        # Quý 4 có số của mã đó (ZT-90 đọc dạng dài, UNPIVOT bỏ ô trống: "có dòng Q4" là có giá trị Q4 của mã).
        have_q4 = {(r["organ_code"], int(r["y"]), c) for r in rows if int(r["l"]) == 4
                   for c in columns.get(key, []) if r.get(c) not in (None, "")}
        for r in rows:
            mem = by_org.get(r["organ_code"])
            if mem is None:
                continue
            y, length = int(r["y"]), int(r.get("q", r["l"]))
            upd = r.get("update_date") or ""
            stamp = (r.get("public_date") or "") if key != "RT" else upd
            for (table, code), field in code_field[mem["template"]].items():
                if table != key:
                    continue
                l, note = length, ""
                if key == "RT" and l == 5:
                    # Năm (MRY) đọc làm Q4 khi quý 4 không có số (ZT-90 periods.ratio_year_row_as_q4).
                    if not zt90["periods"].get("ratio_year_row_as_q4") or (r["organ_code"], y, code) in have_q4:
                        continue
                    l, note = 4, " (year row as Q4)"
                idx = y * 4 + l - 1
                if not 1 <= l <= 4 or idx < q_first or idx > q_last:
                    continue
                value = scaled(r.get(code), zt90["fields"][field]["scale"])
                if value is None:
                    continue
                if upd > as_of.isoformat():
                    restated.add(f"{mem['ticker']} {quarter_label(idx)} {key}")
                src = (f"FIIN.{view}.{code} {(r.get('basis') or '').strip()}{note} updated {upd}" if key == "RT"
                       else f"FIIN.{view}.{code} public {stamp} updated {upd}")
                if r.get("nguon_bcdkt"):
                    src += f" (kỳ {r['nguon_bcdkt']} tháng)"
                cells[(mem["ticker"], idx, field)] = {
                    "ticker": mem["ticker"], "icb_code": mem["icb_code"], "period": quarter_label(idx), "field": field,
                    "value": value, "unit": known[field]["unit"], "as_of": stamp, "source": src[:120],
                    "company_type": mem["company_type"]}
    out = [cells[k] for k in sorted(cells)]
    write_csv(os.path.join(folder, "sector_panel", "panel.csv"), PANEL_HEADER, out)
    write_csv(os.path.join(folder, "sector_panel", "members.csv"), MEMBER_HEADER, members)
    info.update(rows=len(out), quarters=[quarter_label(q_first), quarter_label(q_last)],
                companies_with_rows=len({c["ticker"] for c in out}), fields_skipped=sorted(skipped),
                restated_after_data_as_of=sorted(restated)[:20],
                source="ZT-90 sector_panel_pull@0.1.0 (mã, hệ số, biểu mẫu) + ZT-73 sector_cycle@0.1.0 (thành viên, đơn vị)")
    return info


def source_of(block, sql, rows):
    return {"block": block, "rows": len(rows), "query_sha256": hashlib.sha256(sql.encode()).hexdigest()[:16],
            "rows_sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]}


def _read_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        r = csv.reader(f)
        head = next(r)
        return head, [dict(zip(head, row)) for row in r]


def _gap_quarters(folder):
    """Quý của fundamentals_quarterly.csv mà mọi cột kết quả kinh doanh đều trống (BID 2025Q3 trong bundle 27/11)."""
    path = os.path.join(folder, "fundamentals_quarterly.csv")
    if not os.path.exists(path):
        return []
    _, rows = _read_rows(path)
    return [r["period"] for r in rows if all((r.get(c) or "") == "" for c in IS)]


def _set_column(path, label, values, audit_text):
    """statements/<tệp>.csv: đặt cột `label` (thêm cột theo thứ tự năm, quý nếu chưa có) bằng values {path: số tỷ đồng}."""
    head, rows = _read_rows(path)
    if label not in head:
        labels = sorted([h for h in head[1:]] + [label], key=lambda k: (int(k[:4]), int(k[-1]) if "Q" in k else 5))
        head = ["path", *labels]
    for r in rows:
        r[label] = audit_text if r["path"] == "_audit" else (values.get(r["path"]) if r["path"] in values else r.get(label))
    write_csv(path, head, rows)


def bs_fill_upgrade(query, folder, ticker, as_of, kind, sources, extras):
    """Điền các quý đã có trong lịch sử nhưng thiếu cột bảng cân đối."""
    folder = Path(folder)
    fund = "fundamentals_quarterly.csv"
    stmt = folder / "statements/bs.csv"
    if not stmt.is_file() or not (folder / fund).is_file():
        return []
    header, quarters = _read_rows(folder / fund)
    labels, _ = _read_rows(stmt)
    recorded = extras.get("nguon_bang_can_doi_quy") or {}
    gaps = {r["period"] for r in quarters if r["period"] not in labels or (
            r["period"] not in recorded and (r.get("defect") or "").startswith("Bảng cân đối lấy từ"))}
    if not gaps:
        return []
    as_of_date = dt.date.fromisoformat(as_of)
    sqls = recipes(ticker, as_of, as_of_date.year - 11)
    data = run_all(query, {key: sqls[key] for key in ("bs", "bs_cumulative")})
    for key, rows in data.items():
        sources.append(source_of(key, sqls[key], rows))
    chosen = periods(bs_with_cumulative(data["bs"], data["bs_cumulative"]), as_of_date)
    filled = {p: chosen[p] for p in sorted(gaps & chosen.keys())}
    if not filled:
        return []
    extra = folder.parents[1] / "extra_history" / folder.name / fund
    files = [(folder / fund, header, quarters)]
    if extra.is_file():
        files.append((extra, *_read_rows(extra)))
    for path, head, rows in files:
        for r in rows:
            if balance := filled.get(r["period"]):
                r.update({k: bn(balance.get(code)) for k, code in BS.items()})
                r["defect"] = bs_source(balance)
                if kind == "SECURITIES" and "interest_expense" in r:
                    r["interest_expense"] = lai_vay(r["interest_expense"], r["st_debt"], r["lt_debt"], kind)
        write_csv(path, head, rows, digits=3)
    added = [fund] + ([f"extra_history/{fund}"] if extra.is_file() else [])
    ratio_path = folder / "ratios.csv"
    if kind != "BANK" and ratio_path.is_file():
        affected = set(filled) | {quarter_offset(p, 4) for p in filled}
        years = ratio_rows(folder, "fundamentals_annual.csv")
        old = ratio_rows(folder, "ratios.csv")
        added_ratios = nonbank_ratio_rows([], quarters, years, filled)
        keys = {(p, f) for p in affected for f in ("roe", "roe_bon_quy", "roa", "roa_bon_quy")}
        keys |= {(p, f) for p in filled for f in BS_LEVERAGE}
        rows = [r for r in old if (r["period"], r["field"]) not in keys]
        rows += [r for r in added_ratios if (r["period"], r["field"]) in keys]
        write_ratio_rows(ratio_path, rows, kind)
        added.append("ratios.csv")
    for p, balance in filled.items():
        _set_column(stmt, p, {k: bn(balance.get(code)) for k, code in STATEMENTS["bs"].items()},
                    "Đã kiểm toán" if str(balance.get("audit")) == "1" else "Chưa kiểm toán")
    extras.setdefault("nguon_bang_can_doi_quy", {}).update({p: bs_source(r) for p, r in filled.items() if bs_source(r)})
    return [*added, "statements/bs.csv"]


def fill_upgrade(query, folder):
    """Bundle cùng ngày dựng trước khi có bước dựng quý từ luỹ kế (manifest không có extras.quarters_from_cumulative) mà có quý
    trống mọi cột kết quả kinh doanh: truy vấn lại khối is (và is_bank) cùng kỳ 6, 9 tháng, dựng quý đó như build (fill_quarters)
    và ghi đúng ô của quý đó vào fundamentals_quarterly.csv (bundle và extra_history), statements/is.csv, is_bank.csv,
    npat_quarterly.csv; manifest ghi cuối (extras, warnings, sources). Ô khác giữ nguyên byte. None khi không có gì để làm;
    {"quarters_from_cumulative": [...]} khi đã xét (kể cả không dựng được: khi đó không ghi tệp nào)."""
    path = os.path.join(folder, "manifest.json")
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    extras = manifest.get("extras") or {}
    if "quarters_from_cumulative" in extras:
        return None
    gaps = _gap_quarters(folder)
    if not gaps:
        return None
    ticker, as_of = manifest["ticker"], manifest["today"]
    as_of_date = dt.date.fromisoformat(as_of)
    first_year = as_of_date.year - 11
    org = query(recipes(ticker, as_of, first_year)["organization"])
    if not org:
        return None
    organ = org[0]["ORGAN_CODE"]
    rec = recipes(ticker, as_of, first_year)
    is_codes = sorted(set(IS.values()) | set(STATEMENTS["is"].values()))
    sqls = {"is": rec["is"], "is_cumulative": rec["is_cumulative"].replace("{organ}", organ)}
    bank_file = os.path.join(folder, "statements", "is_bank.csv")
    if os.path.exists(bank_file):
        sqls["bank_is"] = bank_recipes(ticker, as_of)["bank_is"]
    data = run_all(query, sqls)
    sources = [source_of(name, sql, data[name]) for name, sql in sqls.items()]
    rows, notes = fill_quarters(data["is"], data["is_cumulative"], is_codes, as_of_date)
    filled = {f"{r['y']}Q{r['q']}": r for r in rows if r.get("derived")}
    notes = [n for n in notes if n["period"] in gaps]
    todo = [g for g in gaps if g in filled]
    if not todo:
        return {"quarters_from_cumulative": notes, "written": []}
    bank_rows = {}
    if "bank_is" in data:
        brows, _ = fill_quarters(data["bank_is"], data["is_cumulative"], sorted(BANK_STATEMENTS["is"].values()), as_of_date)
        bank_rows = {f"{r['y']}Q{r['q']}": r for r in brows if r.get("derived")}
    written = []
    extra = os.path.join(os.path.dirname(os.path.dirname(folder)), "extra_history", os.path.basename(folder))
    for name, base, header in (("fundamentals_quarterly.csv", folder, FUND_HEADER),
                               ("fundamentals_quarterly.csv", extra, EXTRA_FUND_HEADER)):
        fpath = os.path.join(base, name)
        if not os.path.exists(fpath):
            continue
        head, frows = _read_rows(fpath)
        for r in frows:
            if r["period"] in todo:
                for column, code in IS.items():
                    v = bn(filled[r["period"]].get(code))
                    r[column] = "" if v is None else text(v, 3)
        write_csv(fpath, head, frows, digits=3)
        written.append(name if base == folder else f"extra_history/{name}")
    for label in todo:
        _set_column(os.path.join(folder, "statements", "is.csv"), label,
                    {k: text(bn(filled[label].get(c))) if bn(filled[label].get(c)) is not None else "" for k, c in STATEMENTS["is"].items()},
                    "Chưa kiểm toán")
        if label in bank_rows and os.path.exists(bank_file):
            _set_column(bank_file, label, {k: text(bn(bank_rows[label].get(c))) if bn(bank_rows[label].get(c)) is not None else ""
                                           for k, c in BANK_STATEMENTS["is"].items()}, "Chưa kiểm toán")
    written += ["statements/is.csv"] + (["statements/is_bank.csv"] if bank_rows and os.path.exists(bank_file) else [])
    npath = os.path.join(folder, "npat_quarterly.csv")
    if os.path.exists(npath):
        head, nrows = _read_rows(npath)
        have = {r["quarter"] for r in nrows}
        for label in todo:
            v = bn(filled[label].get("ISA22"))
            if label not in have and v is not None:
                nrows.append({"quarter": label, "npat_bn": text(v)})
        nrows.sort(key=lambda r: (int(r["quarter"][:4]), int(r["quarter"][-1])))
        write_csv(npath, head, nrows)
        written.append("npat_quarterly.csv")
    manifest.setdefault("extras", {})["quarters_from_cumulative"] = notes
    for f in notes:
        if f["state"] == "filled" and f["period"] in todo:
            manifest.setdefault("warnings", []).append(
                f"BCTC quý {f['period']}: FIIN không có dòng STATUS 1 của quý; dựng = {f['rule']} (báo cáo luỹ kế STATUS 1), "
                f"đối chiếu {'; '.join(f['check'])} khớp (bổ sung bundle cùng ngày)")
    manifest.setdefault("sources", []).extend(sources)
    write_json(path, manifest)
    return {"quarters_from_cumulative": notes, "written": written}


def version_of(manifest):
    """bundle_version của manifest; vắng = 1 (bundle dựng trước 30/11/2026)."""
    return int(manifest.get("bundle_version") or 1)


def thieu_dai_chung(manifest):
    # Bổ sung nguồn cho bundle FIIN cùng ngày, không thay hợp đồng dữ liệu bắt buộc của bậc 12.
    return manifest.get("provider") == "gbq-fiin" and not {"dai_chung", "plan_f2"} <= (manifest.get("extras") or {}).keys()


def needs_upgrade(manifest):
    """Bổ sung bundle cũ, thử lại tỷ giá hoặc cập nhật khi bảng kế hoạch đổi."""
    return version_of(manifest) < BUNDLE_VERSION or fx_retry_due(manifest) or plan_changed(manifest) or bs_upgrade_due(manifest) or thieu_dai_chung(manifest) or dong_luc.can_nap(manifest)


def bs_upgrade_due(manifest):
    return "bs" in (manifest.get("datasets") or {}) and "nguon_bang_can_doi_quy" not in (manifest.get("extras") or {})


def plan_changed(manifest):
    if not (manifest.get("today") and manifest.get("ticker")):
        return False
    info = (manifest.get("extras") or {}).get("plan") or {}
    old = info.get("sha256")
    return old != plan_info(plan_data(manifest["ticker"], dt.date.fromisoformat(manifest["today"]))).get("sha256")


def upgrade(query, folder, sector=None, sector_configs=None, fx_fetch=None, fx_cache=None):
    """Bổ sung bundle cùng ngày dựng bằng bundle_version cũ hơn lên BUNDLE_VERSION, từng bậc; None khi không có gì để thêm.

    Bậc 2: index_volume, panel ngành (truy vấn trước, ghi sau), vnindex_daily.csv, khoá thông tin cổ phiếu, extras. Bậc 3:
    tỷ giá USD/VND. Bundle đã ở bậc 3 mà lần trước không lấy được tỷ giá vì lỗi mạng (extras.market_snapshot.fx_retryable)
    thì thử lại tỷ giá. Bậc 10: tin pháp lý, kế hoạch đã duyệt, làm mới tệp ngân hàng và rổ so sánh đã khai.
    Bậc 11: tên cổ đông cá nhân và rổ chứng khoán theo vốn hóa.
    manifest.json ghi cuối để lần sau thử lại nếu quá trình cập nhật gặp lỗi."""
    path = os.path.join(folder, "manifest.json")
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    old = version_of(manifest)
    retry = old >= 3 and fx_retry_due(manifest)
    refresh_plan = plan_changed(manifest)
    refresh_public = old < 10 or thieu_dai_chung(manifest)
    refresh_bs = bs_upgrade_due(manifest)
    refresh_dl = dong_luc.can_nap(manifest)
    if old >= BUNDLE_VERSION and not (retry or refresh_plan or refresh_bs or refresh_public or refresh_dl):
        return None
    ticker, as_of = manifest["ticker"], manifest["today"]
    as_of_date = dt.date.fromisoformat(as_of)
    need_fx = old < 3 or retry
    fx = usd_vnd_rate(as_of_date, fx_fetch, cache=fx_cache) if need_fx else None
    if old >= BUNDLE_VERSION and not (refresh_plan or refresh_bs or refresh_public or refresh_dl) and fx and "missing" in fx:
        return None  # chỉ thử lại tỷ giá mà vẫn không được: không ghi gì
    with open(os.path.join(folder, "market_snapshot.json"), encoding="utf-8") as f:
        snapshot = json.load(f)
    before, sources, added = set(snapshot), [], []
    # Mọi truy vấn trước khi ghi tệp nào (panel ngành tự truy vấn rồi mới ghi).
    if old < 2:
        sql = recipes(ticker, as_of, as_of_date.year - 11)["index_volume"]
        index_rows = query(sql)
        sources.append(source_of("index_volume", sql, index_rows))
    custom = peer_override(ticker) if old < 11 else None
    if old >= 10 and not (custom or {}).get("nguong_von_hoa_ty"):
        custom = None
    nhom = nhom_icb2_upgrade_fetch(query, folder, manifest, as_of_date, sources) if old < 9 and not custom else None
    them_peers = [{k: text(r.get(k)) for k in PEERS_HEADER} for r in (nhom or {}).get("rows") or []]  # như peers.csv sẽ ghi
    if custom:
        if custom.get("nguong_von_hoa_ty"):
            _, candidates = _read_rows(os.path.join(folder, "peers.csv"))
            missing = sorted(set(custom["ma"]) - {r["ticker"] for r in candidates})
            if missing:
                candidates += peer_rows(query, missing, as_of_date)
            custom = peer_override(ticker, candidates)
            custom_peers = [r for r in candidates if r["ticker"] in custom["ma"]]
        else:
            custom_peers = peer_rows(query, custom["ma"], as_of_date)
        peer_ratio_rows, peer_ratio_info = peer_ratios_fetch(query, folder, as_of_date, manifest["company_type"], sources,
                                                             peers=custom_peers)
    elif old < 4:
        with open(os.path.join(folder, "peers.csv"), encoding="utf-8") as f:
            old_peers = list(csv.DictReader(f))
        peer_ratio_rows, peer_ratio_info = peer_ratios_fetch(query, folder, as_of_date, manifest["company_type"], sources,
                                                             peers=old_peers + them_peers)
    elif them_peers:  # bậc 9 trên bundle đã có peers_ratios.csv: chỉ tính dòng của mã thêm, nguồn ghi tên riêng
        extra_sources = []
        them_ratio_rows, them_ratio_info = peer_ratios_fetch(query, folder, as_of_date, manifest["company_type"], extra_sources,
                                                             peers=them_peers)
        sources += [{**s, "block": f"{NHOM_ICB2_WHY}_{s['block']}"} for s in extra_sources]
    kind = manifest.get("company_type")
    bank_data = bank_fetch(query, ticker, as_of, kind, sources) if old < 12 or refresh_bs else None
    if refresh_dl:
        sqls = dong_luc.recipes(as_of, T)
        chuoi = bundle_rows(query, sqls, manifest.setdefault("warnings", []))
        sources.extend(source_of(k, sql, chuoi[k]) for k, sql in sqls.items() if chuoi[k] is not None)
    if refresh_public:
        sqls = dai_chung.recipes(ticker, as_of, T)
        public = bundle_rows(query, sqls, manifest.setdefault("warnings", []))
        sources.extend(source_of(k, sql, public[k]) for k, sql in sqls.items() if public[k] is not None)
    if old < 6:
        notes_data = notes_fetch(query, ticker, as_of, manifest["company_type"], sources)
    if old < 7:
        su_kien_sql = su_kien_recipe(ticker, as_of)
        su_kien_rows = query(su_kien_sql)
        sources.append(source_of("su_kien", su_kien_sql, su_kien_rows))
    if old < 8:
        boi_canh_data = boi_canh_fetch(query, ticker, as_of, (sector or {}).get("sector_key"), sources)
    individuals, holder_warnings = None, []
    if old < 13:
        try:
            org = query(recipes(ticker, as_of, as_of_date.year - 11)["organization"])[0]["ORGAN_CODE"]
            individuals = individual_fetch(query, org, as_of, sources, holder_warnings)
        except Exception as error:  # noqa: BLE001 - gói cũ vẫn có thể đọc dữ liệu cổ đông đã lưu.
            holder_warnings.append(f"Chưa cập nhật được dữ liệu cổ đông cá nhân ({type(error).__name__}).")
    if old < 2:
        panel = sector_panel(query, folder, as_of_date, sector or {}, sector_configs, sources)
        with open(os.path.join(folder, "profile.json"), encoding="utf-8") as f:
            profile = json.load(f)
        extras = {"market_snapshot": stock_info(snapshot, profile.get("exchange_code"), fx)}
        with open(os.path.join(folder, "prices_daily.csv"), encoding="utf-8") as f:
            prices = [r for r in csv.DictReader(f) if r.get("close") not in (None, "")]
        extras["vnindex_daily"] = vnindex_daily(folder, prices, index_rows)
        extras["sector_panel"] = panel
        extras["consensus"] = dict(NOT_IN_FIIN["consensus"])
        with open(os.path.join(folder, "fundamentals_quarterly.csv"), encoding="utf-8") as f:
            quarters = [{"period": r["period"], "npat_parent": num(r.get("npat_parent"))} for r in csv.DictReader(f)
                        if "Q" in r.get("period", "")]
        extras["quarter_check"] = quarter_check(quarters, as_of_date)
        added.append("vnindex_daily.csv")
        if "missing" not in panel:
            added += ["sector_panel/panel.csv", "sector_panel/members.csv"]
        if not extras["quarter_check"]["present"]:
            manifest["warnings"].append(f"quý BCTC gần nhất {extras['quarter_check']['required']} chưa có (quý cuối "
                                        f"{extras['quarter_check']['last'] or 'không có'})")
    else:
        extras = manifest["extras"]
        if need_fx:
            # Bậc 3 trên bundle bậc 2, hoặc thử lại tỷ giá: chỉ khoá tỷ giá và extras.market_snapshot.
            info = extras["market_snapshot"]
            field_sources = snapshot.setdefault("field_sources", {})
            info["fx_retryable"] = apply_fx(snapshot, fx, field_sources, info["missing"])
            info["present"] = sorted(field_sources)
    if old < 4 or custom:
        extras["peers_ratios"] = peer_ratios_write(folder, peer_ratio_rows, peer_ratio_info)
        added.append("peers_ratios.csv")
    if refresh_bs:
        added += bs_fill_upgrade(query, folder, ticker, as_of, kind, sources, extras)
        extras.setdefault("nguon_bang_can_doi_quy", {})
    if old < 5 or bank_data is not None:
        known = set()
        for name in ("fundamentals_quarterly.csv", "fundamentals_annual.csv"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                known |= {r["period"] for r in csv.DictReader(f)}
        extras["bank_statements"], extras["ratios_bank"] = bank_write(folder, bank_data, as_of_date, known)
        added += extras["bank_statements"].get("files", []) + (["ratios_bank.csv"] if extras["ratios_bank"].get("rows") else [])
    if old < 6:
        extras["loans_by_industry"], extras["revenue_by_type"] = notes_write(folder, notes_data, manifest["company_type"])
        added += [extras[k]["file"] for k in ("loans_by_industry", "revenue_by_type") if extras[k].get("file")]
    if old < 7:
        extras["su_kien"] = su_kien_write(folder, su_kien_rows, as_of)
        added.append(SU_KIEN_FILE)
    if old < 8:
        extras["boi_canh"] = boi_canh_write(folder, boi_canh_data)
        added += [k for k, v in extras["boi_canh"].items() if isinstance(v, dict) and "rows" in v]
    if nhom:
        if nhom["them"]:
            append_csv(os.path.join(folder, "peers.csv"), nhom["rows"])
            peers_ds = manifest["datasets"].setdefault("peers", {"added": [], "hash_ok": None})
            peers_ds["added"] = list(peers_ds.get("added") or []) + nhom_icb2_added(nhom["them"])
            added.append(f"peers.csv: thêm {len(nhom['them'])} dòng cùng ICB cấp 2 ở cuối tệp")
            if old >= 4 and "missing" not in (extras.get("peers_ratios") or {"missing": True}):
                append_csv(os.path.join(folder, "peers_ratios.csv"), them_ratio_rows)
                info = extras["peers_ratios"]
                info["rows"] = int(info.get("rows") or 0) + len(them_ratio_rows)
                info["filled"] = {c: int((info.get("filled") or {}).get(c) or 0) + n for c, n in them_ratio_info["filled"].items()}
                added.append(f"peers_ratios.csv: thêm {len(them_ratio_rows)} dòng ở cuối tệp")
        extras["nhom_so_sanh"] = nhom["info"]
    if custom:
        write_csv(os.path.join(folder, "peers.csv"), PEERS_HEADER, custom_peers)
        manifest["datasets"]["peers"] = {"added": [], "hash_ok": None}
        extras["nhom_so_sanh"] = {"tuy_chon": custom}
        added.append("peers.csv")
    if refresh_dl:
        added += dong_luc.ghi(folder, chuoi, as_of, extras)
    if refresh_public:
        added += dai_chung.ghi(folder, public, ticker, as_of_date, extras)
    if old < 10 or refresh_plan:
        extras["plan"] = plan_write(folder, ticker, as_of_date, extras.get("plan"))
        if extras["plan"].get("file"):
            added.append("plan.json")
    if refresh_plan and not refresh_public:
        from lib import ke_hoach_tin
        added.append(ke_hoach_tin.ghi(folder, ticker, as_of_date))
    if individuals is not None:
        individual_write(folder, ticker, individuals, snapshot.get("shares_outstanding"))
        added.append("raw/individual_holders.gbq.json")
    if old < 12:
        # Giữ chuỗi giá của bundle cũ. Chỉ đọc lại chuỗi đang lưu để thêm cờ.
        profile_path = os.path.join(folder, "profile.json")
        if os.path.isfile(profile_path):
            with open(profile_path, encoding="utf-8") as f:
                profile = json.load(f)
            extra = os.path.join(os.path.dirname(os.path.dirname(folder)), "extra_history", os.path.basename(folder))
            price_path = os.path.join(extra, "prices_daily.csv")
            if not os.path.isfile(price_path):
                price_path = os.path.join(folder, "prices_daily.csv")
            index_path = os.path.join(folder, "index_daily.csv")
            market_days = []
            if os.path.isfile(index_path):
                with open(index_path, encoding="utf-8-sig", newline="") as f:
                    market_days = sorted({r["date"] for r in csv.DictReader(f)})
            if os.path.isfile(price_path):
                with open(price_path, encoding="utf-8-sig", newline="") as f:
                    flags = gia_dieu_chinh_nghi_sai(csv.DictReader(f), profile.get("exchange_code"), profile.get("listing_date"),
                                                    market_days)
                if flags:
                    extras["gia_dieu_chinh"] = {"co": CO_GIA_DIEU_CHINH, "phien": flags}
                    notes = CO_GIA_DIEU_CHINH + ": " + ", ".join(r["ngay"] for r in flags)
                    if notes not in manifest.setdefault("warnings", []):
                        manifest["warnings"].append(notes)
    if holder_warnings:
        manifest.setdefault("warnings", []).extend(holder_warnings)
    write_json(os.path.join(folder, "market_snapshot.json"), snapshot)
    added.insert(0, "market_snapshot.json: " + (", ".join(k for k in snapshot if k not in before) or "không có khoá mới"))
    if sources:
        added.append("manifest.json: datasets." + ", datasets.".join(s["block"] for s in sources))
    manifest["datasets"].update({s["block"]: {"rows": s["rows"], "rows_sha256": s["rows_sha256"],
                                              "query_sha256": s["query_sha256"], "source": "gbq-fiin"} for s in sources})
    manifest["bundle_version"] = BUNDLE_VERSION
    manifest["extras"] = extras
    parts = "; ".join(UPGRADE_PARTS[v] for v in range(old + 1, BUNDLE_VERSION + 1))
    if old >= BUNDLE_VERSION:
        reason = "Cập nhật kế hoạch năm từ bảng đã duyệt" if refresh_plan else FX_RETRY_REASON
    else:
        reason = UPGRADE_REASON.format(old=old, new=BUNDLE_VERSION, parts=parts)
    if refresh_public:
        reason = (reason + ". " if old < BUNDLE_VERSION else "") + "Bổ sung dữ liệu đại chúng"
    if refresh_bs:
        reason = (reason + ". " if old < BUNDLE_VERSION or refresh_plan or retry else "") + "Rà bảng cân đối quý cùng ngày chốt"
    if refresh_dl:
        reason = (reason + ". " if old < BUNDLE_VERSION or refresh_plan or refresh_public or refresh_bs or retry else "") + "Bổ sung chuỗi động lực"
    record = {"from_version": old, "to_version": BUNDLE_VERSION, "reason": reason, "added": added}
    manifest.setdefault("upgrades", []).append(record)
    write_json(path, manifest)
    panel_info = extras.get("sector_panel") or {}
    return {**record, "sector_panel": {k: panel_info[k] for k in ("sector", "rows", "missing") if k in panel_info},
            "quarter_check": (extras.get("quarter_check") or {}).get("present"),
            "usd_vnd": snapshot.get("usd_vnd"), "usd_vnd_date": snapshot.get("usd_vnd_date")}


# Dữ liệu tỷ lệ cho nhóm so sánh được ghi trong peers_ratios.csv.
PEER_RATIOS_HEADER = ["ticker", "bank_ratio_quarter", "nim", "npl", "npl_group2", "coverage", "cir", "credit_growth", "loans_bn",
                      "last_quarter", "roa", "net_margin_ttm_pct", "net_debt_to_equity", "roe_rtq12", "roa_hop_nhat"]
# cột -> (mã RATIO_TTM, hệ số): tỷ lệ FIIN lưu dạng phân số; CIR và dự phòng/nợ xấu FIIN lưu số âm.
BANK_RT = {"nim": ("RTQ44", 100), "npl": ("RTQ136", 100), "npl_2_5": ("RTQ138", 100), "coverage": ("RTQ59", -100),
           "cir": ("RTQ48", -100), "loans": ("RTQ135", 1e-9)}
BANK_RT_LABELS = {"RTQ44": "Net Interest Margin (NIM)", "RTQ136": "Nợ xấu (3-5)/Tổng dư nợ", "RTQ138": "Nợ xấu (2-5)/Tổng dư nợ",
                  "RTQ59": "Loan-loss reserves/NPLs", "RTQ48": "Cost-to-Income Ratio", "RTQ135": "Tổng dư nợ"}
PEER_BS = ("BSA2", "BSA165", "BSA53", "BSA56", "BSA71", "BSA78", "BSA210")
RATIO_LAG_DAYS = 45


def peer_ratio_recipes(tickers, as_of, kind):
    names = ", ".join(f"'{t}'" for t in tickers)
    y0 = as_of.year - 2
    columns = ", ".join(PEER_BS)
    out = {"peer_ratio_bs": f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, IS_AUDIT audit, {columns} FROM {T}ANL_V_STG_BS` "
                            f"WHERE TICKER IN ({names}) AND STATUS = 1 AND YEAR_REPORT >= {y0} AND LENGTH_REPORT BETWEEN 1 AND 4 "
                            f"{bs_dates(as_of)}"
                            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC) = 1",
           }
    out["peer_ratio_bs"] += " UNION ALL " + bs_cumulative(names, columns, y0, as_of.isoformat(), many=True)
    if kind == "COMPANY":
        out["peer_ratio_bs"] = with_htm(out["peer_ratio_bs"], names, y0, as_of, many=True)
    if kind == "BANK":
        codes = ", ".join([*(c for c, _ in BANK_RT.values()), "RTQ12"])
        out["peer_ratio_is"] = (
            f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT q, ISA20 FROM {T}ANL_V_STG_IS` "
            f"WHERE TICKER IN ({names}) AND STATUS = 1 AND YEAR_REPORT >= {y0} AND LENGTH_REPORT BETWEEN 1 AND 4 "
            f"AND DATE(PUBLIC_DATE) <= '{as_of}' AND DATE(UPDATE_DATE) <= '{as_of}' "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC) = 1")
        out["peer_ratio_rt"] = (
            f"SELECT TICKER t, YEAR_REPORT y, LENGTH_REPORT l, INDEX_BASIS basis, FORMAT_DATE('%F', DATE(UPDATE_DATE)) update_date, "
            f"{codes} FROM {T}RATIO_TTM` WHERE TICKER IN ({names}) AND STATUS = 1 AND YEAR_REPORT >= {y0} "
            f"AND ((LENGTH_REPORT BETWEEN 1 AND 4 AND INDEX_BASIS = 'TTM') OR (LENGTH_REPORT = 5 AND INDEX_BASIS = 'MRY')) "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY TICKER, YEAR_REPORT, LENGTH_REPORT "
            f"ORDER BY UPDATE_DATE DESC, TRADING_DATE DESC, RATIO_TTM_ID DESC) = 1")
    return out


def _qidx(label):
    return int(label[:4]) * 4 + int(label[-1]) - 1 if label else None


def peer_ratios_fetch(query, folder, as_of, kind, sources, peers=None):
    """Truy vấn (chưa ghi gì) cho peers_ratios.csv; trả (dòng, bản ghi manifest). Đọc mã và kỳ từ peers.csv của bundle, hoặc từ `peers`
    (dòng dạng chữ như peers.csv ghi; bậc 9 của upgrade: dòng cũ cộng dòng sẽ thêm, hay chỉ dòng sẽ thêm)."""
    if peers is None:
        with open(os.path.join(folder, "peers.csv"), encoding="utf-8") as f:
            peers = list(csv.DictReader(f))
    tickers = [p["ticker"] for p in peers if p.get("ticker")]
    if not tickers:
        return [], {"missing": "peers.csv không có mã nào"}
    sqls = peer_ratio_recipes(tickers, as_of, kind)
    missing = {}

    def fetch(sql):
        if sql != sqls.get("peer_ratio_is"):
            return query(sql)
        try:
            return query(sql)
        except Exception as error:  # noqa: BLE001 - thiếu tử số ROA hợp nhất chỉ làm trống cột mới.
            missing["peer_ratio_is"] = type(error).__name__
            return None

    data = run_all(fetch, sqls)
    for name, sql in sqls.items():
        if data[name] is not None:
            sources.append(source_of(name, sql, data[name]))
    bs = {(r["t"], int(r["y"]) * 4 + int(r["q"]) - 1): r
          for r in bs_with_cumulative(data["peer_ratio_bs"], many=True) if int(r["q"]) < 5}
    income = {(r["t"], int(r["y"]) * 4 + int(r["q"]) - 1): num(r.get("ISA20")) for r in data.get("peer_ratio_is") or []}
    rt = {}
    rows_rt = data.get("peer_ratio_rt") or []
    for r in sorted(rows_rt, key=lambda row: -int(row["l"])):
        y, l = int(r["y"]), min(4, int(r["l"]))
        idx = y * 4 + l - 1
        end = quarter_end(idx // 4, idx % 4 + 1)
        known = (r.get("update_date") or "9999") <= as_of.isoformat() or end + dt.timedelta(days=RATIO_LAG_DAYS) <= as_of
        if end <= as_of and known:
            rt.setdefault((r["t"], idx), {}).update({k: v for k, v in r.items() if v not in (None, "")})
    out = []
    for p in peers:
        t = p["ticker"]
        row = {"ticker": t, "last_quarter": p.get("last_quarter") or None}
        if kind == "BANK":
            have = sorted(i for (tt, i) in rt if tt == t and num(rt[(tt, i)].get("RTQ135")))
            if have:
                q = have[-1]
                cur = rt[(t, q)]
                val = {k: (None if num(cur.get(c)) is None else num(cur.get(c)) * m) for k, (c, m) in BANK_RT.items()}
                prev = num((rt.get((t, q - 4)) or {}).get("RTQ135"))
                row.update(bank_ratio_quarter=quarter_label(q), nim=val["nim"], npl=val["npl"], coverage=val["coverage"],
                           cir=val["cir"], loans_bn=val["loans"],
                           npl_group2=None if val["npl_2_5"] is None or val["npl"] is None else val["npl_2_5"] - val["npl"],
                           credit_growth=None if not prev or val["loans"] is None else (val["loans"] / (prev * 1e-9) - 1) * 100)
            lq = _qidx(row["last_quarter"])
            npat = num(p.get("npat_ttm_bn"))
            assets = [num((bs.get((t, i)) or {}).get("BSA53")) for i in ((lq, lq - 4) if lq is not None else ())]
            if npat is not None and len(assets) == 2 and all(assets):
                row["roa"] = npat / (sum(a / 1e9 for a in assets) / 2) * 100
            if lq is not None:
                roe = num(rt.get((t, lq), {}).get("RTQ12"))
                row["roe_rtq12"] = None if roe is None else roe * 100
                conso = _sum_known(income.get((t, i)) for i in range(lq - 3, lq + 1))
                row["roa_hop_nhat"] = _pct(conso, sum(assets) / 2 if all(assets) else None)
        else:
            rev, npat = num(p.get("revenue_ttm_bn")), num(p.get("npat_ttm_bn"))
            if rev and npat is not None:
                row["net_margin_ttm_pct"] = npat / rev * 100
            lq = _qidx(row["last_quarter"])
            b = bs.get((t, lq)) if lq is not None else None
            if b and kind == "COMPANY":
                v = {c: num(b.get(c)) for c in (*PEER_BS, "NOC156")}
                equity = None if v["BSA78"] is None else v["BSA78"] - (v["BSA210"] or 0)
                if equity and equity > 0 and None not in (v["BSA56"], v["BSA71"], v["BSA2"], v["NOC156"], v["BSA165"]):
                    row["net_debt_to_equity"] = (v["BSA56"] + v["BSA71"] - v["BSA2"] - v["NOC156"] - v["BSA165"]) / equity
        out.append(row)
    filled = {c: sum(1 for r in out if r.get(c) is not None) for c in PEER_RATIOS_HEADER[1:]}
    info = {"rows": len(out), "filled": filled, "company_type": kind,
            "nguon_bang_can_doi_quy": {f"{t} {quarter_label(i)}": bs_source(r) for (t, i), r in sorted(bs.items())
                                      if r.get("nguon_bcdkt")},
            **({"loi_nguon": missing} if missing else {}),
            "source": {"bank": {k: f"FIIN.RATIO_TTM.{c} ({BANK_RT_LABELS[c]}) × {m:g}" for k, (c, m) in BANK_RT.items()},
                       "npl_group2": "RTQ138 − RTQ136 (nợ nhóm 2 / tổng dư nợ = nợ nhóm 2–5 trừ nợ xấu), %",
                       "credit_growth": "RTQ135 quý bank_ratio_quarter / RTQ135 cùng quý năm trước − 1, %",
                       "roa": "npat_ttm_bn của peers.csv / bình quân BSA53 (ANL_V_STG_BS) cuối last_quarter và 4 quý trước, %",
                       "roe_rtq12": "FIIN RTQ12 tại last_quarter, %",
                       "roa_hop_nhat": "Tổng ISA20 4 quý / bình quân BSA53 đầu và cuối 4 quý, %",
                       "net_margin_ttm_pct": "npat_ttm_bn / revenue_ttm_bn của peers.csv × 100 (cùng 4 quý tới last_quarter)",
                       "net_debt_to_equity": "(BSA56 + BSA71 − BSA2 − NOC156 − BSA165) / (BSA78 − BSA210) tại last_quarter, lần (×)"},
            "periods": {"bank_ratio_quarter": ["nim", "npl", "npl_group2", "coverage", "cir", "credit_growth", "loans_bn"],
                        "last_quarter": ["roa", "net_margin_ttm_pct", "net_debt_to_equity", "roe_rtq12", "roa_hop_nhat"]}}
    return out, info


def peer_ratios_write(folder, rows, info):
    if "missing" not in info:
        write_csv(os.path.join(folder, "peers_ratios.csv"), PEER_RATIOS_HEADER, rows)
    return info


# Thêm mã cùng ICB cấp 2 ở cuối tệp khi nhóm cấp 4 thiếu mã. Ghi mức nhóm hoặc lỗi trong manifest.
NHOM_TOI_THIEU = 3  # = peer_rules.min_peers của ZT-68 (peer_compare.config@0.1.0): dưới số mã khác này nhóm không có trung vị
NHOM_ICB2_WHY = "nhom_icb2"


def nhom_icb2_recipe(icb4):
    return (f"SELECT DISTINCT o.TICKER t, o.ICB_CODE icb FROM {T}ORGANIZATION` o JOIN {T}GENERAL_INFO` g ON g.ticker = o.TICKER "
            f"WHERE SUBSTR(o.ICB_CODE, 1, 2) = '{icb4[:2]}' AND LENGTH(o.ICB_CODE) = 4 AND o.STATUS = 1 "
            f"AND g.exchange IN ('HOSE', 'HNX', 'UPCOM')")


def nhom_icb2_fetch(query, ticker, icb4, members, sources):
    """(mã cùng ICB cấp 2 cần thêm [{ticker, icb_code}] theo chữ cái, extras.nhom_so_sanh). `members`: nhóm ICB cấp 4 (có thể gồm
    chính mã). Nhóm có từ NHOM_TOI_THIEU mã khác trở lên: ([], mức 4), không truy vấn. Thiếu: một truy vấn ORGANIZATION; lỗi thì
    ([], mức 4, missing) và bundle vẫn dựng."""
    icb4 = str(icb4 or "").strip()
    n4 = len([t for t in members if t != ticker])
    info = {"muc_icb": 4, "icb4": icb4 or None, "icb2": icb4[:2] + "00" if len(icb4) == 4 else None, "so_ma_icb4": n4,
            "nguong": NHOM_TOI_THIEU}
    if n4 >= NHOM_TOI_THIEU:
        return [], info
    if len(icb4) != 4 or not icb4.isdigit():
        return [], {**info, "missing": "mã không có mã ICB cấp 4 trong ORGANIZATION nên không mở rộng được sang ICB cấp 2"}
    sql = nhom_icb2_recipe(icb4)
    try:
        rows = query(sql)
    except Exception as error:  # noqa: BLE001 - khối không bắt buộc: lỗi thì giữ nhóm ICB cấp 4
        return [], {**info, "missing": f"truy vấn nhóm ICB cấp 2 lỗi ({type(error).__name__}: {error})"[:300]}
    sources.append(source_of(NHOM_ICB2_WHY, sql, rows))
    codes = {}
    for r in sorted(rows, key=lambda r: (str(r.get("t") or ""), str(r.get("icb") or ""))):
        t = str(r.get("t") or "").strip().upper()
        if t and t != ticker and t not in members:
            codes.setdefault(t, str(r.get("icb") or "").strip())
    if not codes:
        return [], {**info, "ly_do": "nhóm ICB cấp 2 không có thêm mã niêm yết nào"}
    return [{"ticker": t, "icb_code": codes[t]} for t in sorted(codes)], {**info, "muc_icb": 2, "them": sorted(codes)}


def nhom_icb2_added(them):
    """Mục manifest datasets.peers.added của các dòng cùng ICB cấp 2 (ZT-68 đọc icb2_code ở đây, không cần bảng tham chiếu)."""
    return [{"ticker": x["ticker"], "in_icb_group": False, "why": NHOM_ICB2_WHY, "icb_code": x["icb_code"] or None,
             "icb2_code": x["icb_code"][:2] + "00" if len(x["icb_code"] or "") == 4 else None} for x in them]


def nhom_icb2_upgrade_fetch(query, folder, manifest, as_of_date, sources):
    """Bậc 9 của upgrade, chỉ truy vấn (chưa ghi gì): {them, rows (dòng peers.csv sẽ thêm), info (extras.nhom_so_sanh)}. Nhóm ICB cấp 4
    = các mã của peers.csv trừ mã manifest ghi là thêm ngoài nhóm; như build, dòng thêm là mã cùng ICB cấp 2 chưa có trong peers.csv."""
    with open(os.path.join(folder, "profile.json"), encoding="utf-8") as f:
        profile = json.load(f)
    with open(os.path.join(folder, "peers.csv"), encoding="utf-8") as f:
        tickers = [r["ticker"] for r in csv.DictReader(f) if r.get("ticker")]
    outside = {a.get("ticker") for a in ((manifest.get("datasets") or {}).get("peers") or {}).get("added") or []}
    members = [t for t in tickers if t not in outside]
    them, info = nhom_icb2_fetch(query, manifest["ticker"], profile.get("icb_code"), members, sources)
    them = [x for x in them if x["ticker"] not in tickers]
    rows = peer_rows(query, [x["ticker"] for x in them], as_of_date) if them else []
    return {"them": them, "rows": rows, "info": info}


def append_csv(path, rows, digits=6):
    """Thêm dòng vào cuối tệp CSV đã có: cột theo dòng đầu của tệp, ghi số như write_csv; các byte cũ giữ nguyên (phần đầu tệp)."""
    with open(path, encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for row in rows:
        writer.writerow([text(row.get(k), digits) for k in header])
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(buffer.getvalue())


# Dữ liệu báo cáo và tỷ lệ ngân hàng dùng trong bảng tài chính F2 và ztools.
BANK_STATEMENTS = {
    "is": {"bank.interest_income": "ISB25", "bank.interest_expense": "ISB26", "bank.nii": "ISB27", "bank.fee_income": "ISB28",
           "bank.fee_expense": "ISB29", "bank.net_fee": "ISB30", "bank.fx_gold": "ISB31", "bank.trading_sec": "ISB32",
           "bank.invest_sec": "ISB33", "bank.other_income": "ISB34", "bank.other_expense": "ISB35", "bank.other_net": "ISB36",
           "bank.dividend_income": "ISB37", "bank.toi": "ISB38", "bank.opex": "ISB39", "bank.ppop": "ISB40",
           "bank.provision": "ISB41", "attributable_to_parent_company": "ISA22", "profit_after_tax": "ISA20"},
    "bs": {"bank.loans_gross": "BSB104", "bank.loan_loss_reserve": "BSB105", "bank.deposits": "BSB113",
           "bank.valuable_papers": "BSB116", "bank.central_bank_deposits": "BSB97", "bank.interbank_assets": "BSB98",
           "bank.trading_securities": "BSB99", "bank.purchased_debt": "BSB261", "bank.investment_securities": "BSB106",
           "bank.available_for_sale": "BSB107", "bank.held_to_maturity": "BSB108",
           "bank.gov_funding": "BSB111", "bank.interbank_funding": "BSB112",
           "owner_s_equity": "BSA78", "total_assets": "BSA53", "minority_interest": "BSA210"},
    "note": {"bank.group2_loans": "NOB41", "bank.demand_deposits": "NOB66", "bank.group3_loans": "NOB42",
             "bank.margin_deposits": "NOB69", "bank.special_deposits": "NOB70",
             "bank.group4_loans": "NOB43", "bank.group5_loans": "NOB44"},
}
IEA_CODES = tuple(FORMULA_METRICS["RTQ62"]["source"]["inputs"][0]["column"])
IBL_CODES = tuple(FORMULA_METRICS["RTQ63"]["source"]["inputs"][0]["column"])
# Các chỉ số FIIN dự phòng khi thiếu dòng RATIO_TTM hoặc chưa đủ BCTC để tính.
BANK_METRICS = {code: ("cir" if code == "CIR" else row["field"])
                for code, row in FORMULA_METRICS.items() if row["source"].get("dashboard")}
BANK_RATIO_ORDER = ["nim", "cof", "cir", "npl", "group2", "g2_5", "coverage", "ldr", "credit_growth", "deposit_growth",
                    "nim_quy", "yoea", "yoea_quy", "cof_quy", "cir_quy", "cir_bon_quy", "credit_cost", "credit_cost_quy",
                    "roe", "roa", "casa", "provision_to_ppop", "credit_growth_qoq", "deposit_growth_qoq", "roe_quy", "roa_quy",
                    "roa_bon_quy", "credit_growth_ytd", "roa_nam", "casa_fiin"]


def report_formulas(sector, annual=False):
    """Các định nghĩa dùng trong báo cáo của loại hình và kỳ đã chọn."""
    return {row["field"]: row for row in FORMULA_METRICS.values()
            if "field" in row and row["sector"] in {"ALL", sector} and row["used_in"] != ["định giá"]
            and (("nam" in row["period"] if annual else any(p != "nam" for p in row["period"]))
                 or "cuoi_ky" in row["period"])}


BANK_REPORT = report_formulas("BANK")
NONBANK_REPORT = report_formulas("NONBANK")
BANK_REPORT_RT = {field: row["source"] for field, row in BANK_REPORT.items()
                  if row["source"]["kind"] == "FIIN" and row["source"].get("table") == "RATIO_TTM"}


def bank_recipes(ticker, as_of):
    first_year = int(as_of[:4]) - 11
    bs = sorted(BANK_STATEMENTS["bs"].values(), key=lambda c: (len(c), c))
    rt = ", ".join(source["column"] for source in BANK_REPORT_RT.values())
    notes = ", ".join(BANK_STATEMENTS["note"].values())
    def statement(table, cols, key):
        return (f"SELECT YEAR_REPORT y, LENGTH_REPORT q, IS_AUDIT audit, {', '.join(cols)} FROM {T}{table}` "
                f"WHERE TICKER = '{ticker}' AND STATUS = 1 AND YEAR_REPORT >= {first_year} AND LENGTH_REPORT BETWEEN 1 AND 5 "
                f"{bs_dates(as_of)}AND DATE(UPDATE_DATE) <= '{as_of}' "
                f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY UPDATE_DATE DESC, {key} DESC) = 1")
    income = sorted(BANK_STATEMENTS["is"].values(), key=lambda c: (len(c), c))
    return {"bank_is": statement("ANL_V_STG_IS", income, "INCOME_STATEMENT_ID"),
            "bank_bs": statement("BALANCE_SHEET", bs, "BALANCE_SHEET_ID"),
            "bank_bs_cumulative": bs_cumulative(ticker, ", ".join(bs), first_year, as_of),
            "bank_notes": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, {notes} FROM {T}ANL_V_STG_NOTE_BANK` "
                          f"WHERE TICKER = '{ticker}' AND Status = 1 AND YEAR_REPORT >= {first_year} "
                          f"AND LENGTH_REPORT BETWEEN 1 AND 5 AND DATE(PublicDate) <= '{as_of}' AND DATE(UpdateDate) <= '{as_of}' "
                          f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT "
                          f"ORDER BY UpdateDate DESC, NoteBankId DESC) = 1",
            "bank_rt": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, {rt} FROM {T}RATIO_TTM` "
                       f"WHERE TICKER = '{ticker}' AND STATUS = 1 AND YEAR_REPORT >= {first_year} "
                       f"AND DATE(TRADING_DATE) <= '{as_of}' AND DATE(COALESCE(UPDATE_DATE,CREATE_DATE)) <= '{as_of}' "
                       f"AND ((LENGTH_REPORT BETWEEN 1 AND 4 AND INDEX_BASIS = 'TTM') "
                       f"OR (LENGTH_REPORT = 5 AND INDEX_BASIS = 'MRY')) "
                       f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT "
                       f"ORDER BY UPDATE_DATE DESC, TRADING_DATE DESC, RATIO_TTM_ID DESC) = 1",
            "bank_metrics": f"SELECT YEAR_REPORT y, LENGTH_REPORT q, METRIC_CODE m, VALUE v FROM {T}ANL_FIN_METRIC_PERIOD` "
                            f"WHERE TICKER = '{ticker}' AND YEAR_REPORT >= {first_year} "
                            f"AND LENGTH_REPORT BETWEEN 1 AND 5 AND DATE(END_DATE) <= '{as_of}' "
                            f"AND METRIC_CODE IN ({', '.join(repr(m) for m in BANK_METRICS)})"}


def bank_fetch(query, ticker, as_of, kind, sources):
    """Truy vấn (chưa ghi gì) của khối ngân hàng; None khi mã không phải ngân hàng."""
    if kind != "BANK":
        return None
    sqls = bank_recipes(ticker, as_of)
    optional = {sqls[k]: k for k in ("bank_notes", "bank_rt", "bank_metrics")}
    missing = {}

    def fetch(sql):
        if sql in optional:
            try:
                return query(sql)
            except Exception as error:  # noqa: BLE001 - vẫn dựng được tỷ số từ BCTC khi nguồn bổ sung không trả dữ liệu.
                missing[optional[sql]] = type(error).__name__
                return None
        return query(sql)

    data = run_all(fetch, sqls)
    for name, sql in sqls.items():
        if data[name] is not None:
            sources.append(source_of(name, sql, data[name]))
    return {**data, **({"loi_nguon": missing} if missing else {})}


def _statement_file(folder, name, paths, rows):
    """statements/<name>.csv + .codes.json, cùng cách statements() ghi is.csv: kỳ sắp theo năm rồi quý (năm sau Q4)."""
    labels = sorted(rows, key=lambda k: (int(k[:4]), int(k[-1]) if "Q" in k else 5))
    lines = [{"path": "_audit", **{k: "Đã kiểm toán" if rows[k].get("audit") == "1" else "Chưa kiểm toán" for k in labels}}]
    for path_name, code in paths.items():
        lines.append({"path": path_name, **{k: bn(rows[k].get(code)) for k in labels}})
    write_csv(os.path.join(folder, "statements", f"{name}.csv"), ["path", *labels], lines)
    with open(os.path.join(folder, "statements", f"{name}.codes.json"), "w", encoding="utf-8") as f:
        json.dump(paths, f, ensure_ascii=False, indent=1)
    return labels


def _sum_known(values):
    values = list(values)
    return sum(values) if None not in values else None


def quarter_offset(period, offset):
    if len(period) == 4:
        return str(int(period) + offset // 4)
    if offset == "dau_nam":
        return f"{int(period[:4]) - 1}Q4"
    return quarter_label(_qidx(period) + offset)


def _pct(top, bottom):
    return 100 * top / bottom if top is not None and bottom is not None and bottom > 0 else None


def ratio_number(value):
    value = num(value)
    return value if value is not None and math.isfinite(value) else None


def _formula_point(inputs, period, term):
    # Chỉ số dư có thể lấy dòng năm thay cho Q4. Dòng luồng tiền và KQKD phải đúng kỳ.
    codes = term["codes"]
    balances = all(code.lstrip("-").startswith(("BS", "NOB")) for code in codes)
    periods_to_read = (period,)
    if balances and period.endswith("Q4"):
        uses_bs = any(code.lstrip("-").startswith("BS") for code in codes)
        if not uses_bs or not any(k.startswith("BS") and ratio_number(v) is not None for k, v in inputs.get(period, {}).items()):
            periods_to_read += (period[:4],)
    for key in periods_to_read:
        row = inputs.get(key, {})
        values = []
        for code in codes:
            col = code.lstrip("-")
            value = ratio_number(row.get(col))
            if row.get(col) in (None, "") and (
                    col in term.get("zero_if_absent", ()) or (col in row and col in term.get("zero_if_null", ()))):
                value = 0
            if value is None:
                break
            values.append(-value if code.startswith("-") else abs(value) if term.get("absolute") else value)
        else:
            return math.fsum(values)
    return None


def _formula_term(inputs, period, term):
    points = [_formula_point(inputs, quarter_offset(period, offset), term)
              for offset in term["offsets"]]
    if None in points:
        return None
    # Cùng tổng chính xác khi dựng và kiểm lại bằng các phiên bản Python khác nhau.
    if term.get("average"):
        return math.fsum(points) / len(points) if min(points) > 0 else None
    return math.fsum(points)


def calculate_ratio(metric, inputs, period):
    """Tính theo cấu phần FIIN và các mốc kỳ trong sổ, đơn vị phần trăm."""
    formula = metric["calculation"]
    top = _formula_term(inputs, period, formula["numerator"])
    bottom = _formula_term(inputs, period, formula["denominator"])
    if top is None or bottom is None or bottom <= 0:
        return None
    ratio = top * formula["scale"] / bottom
    return 100 * (ratio - int(formula.get("subtract_one", False)))


def bank_ratio_inputs(income, balance, notes):
    return {p: {**income.get(p, {}), **balance.get(p, {}), **notes.get(p, {})}
            for p in income.keys() | balance.keys() | notes.keys()}


def bank_nim_quarters(income, balance):
    """Tính NIM quý từ số liệu đầu và cuối quý trong BCTC."""
    inputs = bank_ratio_inputs(income, balance, {})
    metric = BANK_REPORT["nim_quy"]
    return {q: v for q in income if "Q" in q and (v := calculate_ratio(metric, inputs, q)) is not None}


def bank_casa_fiin(note, balance):
    """Gồm tiền gửi không kỳ hạn, ký quỹ và chuyên dùng. Giữ riêng chỉ tiêu hẹp của bản cũ."""
    numerator = _sum_known(num(note.get(k)) for k in ("NOB66", "NOB69", "NOB70"))
    deposits = num(balance.get("BSB113"))
    return _pct(numerator, deposits) if deposits and deposits > 0 else None


def bank_calculated_ratios(income, balance, notes, period):
    """Tính các tỷ số của ngân hàng có công thức CALC trong sổ."""
    inputs = bank_ratio_inputs(income, balance, notes)
    return {field: calculate_ratio(metric, inputs, period)
            for field, metric in report_formulas("BANK", annual="Q" not in period).items()
            if "calculation" in metric and not metric.get("check_only")}


def statement_ratio_inputs(rows):
    columns = IS | BS | CF
    return {p: {code: row.get(col) for col, code in columns.items()} for p, row in rows.items()}


def nonbank_report_ratios(rows, period):
    """Tính biên, ROE công ty mẹ và ROA hợp nhất từ cùng số BCTC với bundle."""
    inputs = statement_ratio_inputs(rows)
    return {field: calculate_ratio(metric, inputs, period)
            for field, metric in report_formulas("NONBANK", annual="Q" not in period).items() if "calculation" in metric}


def nonbank_saved_roe(folder, ticker, period, as_of, raw_balance=()):
    """Tính ROE mẹ từ số đã lưu, lấy cân đối lũy kế cùng ngày khi thiếu dòng quý."""
    if not re.fullmatch(r"20\d{2}Q[1-4]", period or ""):
        return None
    inputs = {}
    for statement, codes in (("is", {"npat_parent": "ISA22"}),
                             ("bs", {"owner_s_equity": "BSA78", "capital_and_reserves.minority_interests": "BSA210"})):
        mapping = {**{path: code for path, code in STATEMENTS[statement].items() if code in codes.values()}, **codes}
        for row in ratio_rows(folder, f"statements/{statement}.csv"):
            if code := mapping.get(row["path"]):
                for ky, value in row.items():
                    if re.fullmatch(r"20\d{2}Q[1-4]", ky) and (v := num(value)) is not None:
                        inputs.setdefault(ky, {})[code] = v
    balance = {}
    for row in raw_balance:
        if (row.get("TICKER") != ticker or str(row.get("STATUS")) != "1"
                or not row.get("PUBLIC_DATE") or row["PUBLIC_DATE"][:10] > as_of):
            continue
        y, length = int(row["YEAR_REPORT"]), int(row["LENGTH_REPORT"])
        q = {5: 4, 6: 2, 9: 3}.get(length, length)
        if q not in (1, 2, 3, 4) or row.get("END_DATE", "")[:10] != quarter_end(y, q).isoformat():
            continue
        key = y, length
        if key not in balance or (row["UPDATE_DATE"], int(row["BALANCE_SHEET_ID"])) > (
                balance[key]["UPDATE_DATE"], int(balance[key]["BALANCE_SHEET_ID"])):
            balance[key] = {**row, "y": y, "q": length}
    raw = bs_with_cumulative([r for (_, length), r in balance.items() if length <= 4],
                             [r for (_, length), r in balance.items() if length in (5, 6, 9)])
    for r in raw:
        inputs.setdefault(f"{r['y']}Q{r['q']}", {}).update({code: bn(r.get(code)) for code in ("BSA78", "BSA210")})
    return calculate_ratio(report_formulas("NONBANK")["roe_bon_quy"], inputs, period)


BS_LEVERAGE = {"debt_to_assets": (("st_debt", "lt_debt"), "total_assets"),
               "liab_to_equity": (("total_liabilities",), "equity_total")}


def nonbank_ratio_rows(provider_rows, quarters, years, balance_periods=()):
    """Ghi bản chuẩn và các cột tương thích mà công cụ KQKD cũ đang đọc."""
    aliases = {"gross_margin_quy": "gross_margin", "net_margin_quy": "net_margin",
               "roe_bon_quy": "roe", "roa_bon_quy": "roa", "roa_nam": "roa"}
    balance_periods = set(balance_periods)
    result = [r for r in provider_rows if r["field"] not in aliases.values()
              and (r["period"] not in balance_periods or r["field"] not in BS_LEVERAGE)]
    rows = rows_by([*quarters, *years], "period")
    inputs = statement_ratio_inputs(rows)
    for period in rows:
        if period in balance_periods:
            for field, (top, bottom) in BS_LEVERAGE.items():
                total = _sum_known(ratio_number(rows[period].get(k)) for k in top)
                if (value := _pct(total, ratio_number(rows[period].get(bottom)))) is not None:
                    result.append({"period": period, "field": field, "value": value})
        for field, metric in report_formulas("NONBANK", annual="Q" not in period).items():
            if "calculation" in metric and (value := calculate_ratio(metric, inputs, period)) is not None:
                if "Q" in period or not field.endswith("_quy"):
                    result.append({"period": period, "field": field, "value": value})
                if alias := aliases.get(field):
                    result.append({"period": period, "field": alias, "value": value})
    return result


def write_ratio_rows(path, rows, kind):
    order = list(RATIO_METRICS.values())
    if kind != "BANK":
        order += [field for field in NONBANK_REPORT | report_formulas("NONBANK", annual=True) if field not in order]
    ranks = {field: i for i, field in enumerate(order)}
    rows.sort(key=lambda r: (len(r["period"]) == 4, r["period"], ranks.get(r["field"], len(ranks))))
    write_csv(path, ["period", "field", "value"], rows)


def nang_cap_ty_so_cu(folder):
    """Chuẩn hóa riêng bản sao chưa có sổ công thức. Giữ số cũ để đối chiếu."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("company_type") == "BANK" or manifest.get("formula_version"):
        return
    quarters = ratio_rows(folder, "fundamentals_quarterly.csv")
    saved = ratio_rows(folder, "ratios.csv")
    if not quarters or not saved:
        return
    # Không thay số của bản đã có ROA hợp nhất. Cổng kiểm vẫn phải bắt sai lệch.
    if any(r["field"] == "roa_bon_quy" for r in saved):
        return
    computed = nonbank_ratio_rows([], quarters, ratio_rows(folder, "fundamentals_annual.csv"))
    # Giữ cả độ chính xác của các tỷ số khác đã nhận từ nhà cung cấp.
    seen = {(r["period"], r["field"]) for r in saved}
    computed = [r for r in computed if r["field"] == "roa" or (r["period"], r["field"]) not in seen]
    keys = {(r["period"], r["field"]) for r in computed}
    if not any(k == "roa_bon_quy" for _, k in keys):
        return
    rows = [r for r in saved if (r["period"], r["field"]) not in keys]
    audit = {"formula_version": FORMULA_BOOK["version"], "ly_do": "ROA dùng LNST hợp nhất trên tài sản bình quân",
             "truoc": [r for r in saved if r["field"] == "roa"], "tep_goc": "ratios.truoc_cong_thuc.csv"}
    original = folder / audit["tep_goc"]
    if not original.exists():
        original.write_bytes((folder / "ratios.csv").read_bytes())
    write_ratio_rows(folder / "ratios.csv", rows + computed, manifest["company_type"])
    manifest["formula_version"] = FORMULA_BOOK["version"]
    manifest.setdefault("extras", {})["ty_so_tinh_lai"] = audit
    write_json(folder / "manifest.json", manifest)
    return audit


def roa_hop_nhat(rows, period):
    """LNST hợp nhất bốn quý chia tài sản hợp nhất bình quân đầu và cuối kỳ."""
    return calculate_ratio(FORMULA_METRICS["ROA_TTM"], statement_ratio_inputs(rows_by(rows, "period")), period)


def ratio_rows(folder, name):
    path = Path(folder) / name
    return _read_rows(path)[1] if path.is_file() else []


def cash_ytd(rows, ticker, period, as_of):
    """Báo cáo lưu chuyển lũy kế cùng ngày chốt, ưu tiên bản công bố mới nhất."""
    year, q = period.split("Q")
    end = quarter_end(year, q).isoformat()
    lengths = {"2": "6", "3": "9"}
    if q not in lengths:
        return {}
    candidates = [r for r in rows if r.get("TICKER") == ticker and r.get("STATUS") == "1"
                  and r.get("YEAR_REPORT") == year and r.get("LENGTH_REPORT") == lengths[q]
                  and r.get("END_DATE", "")[:10] == end and (public := r.get("PUBLIC_DATE")) and public[:10] <= as_of]
    if not candidates:
        return {}
    row = max(candidates, key=lambda r: (r.get("UPDATE_DATE", ""), num(r.get("CASH_FLOW_ID")) or 0))
    codes = {"cfo": "CFA18", "capex": "CFA19", "cfi": "CFA26", "cff": "CFA34", "net_cash_flow": "CFA35",
             "cash_open": "CFA36", "fx_effect": "CFA37", "cash_close": "CFA38"}
    return {k: value for k, code in codes.items() if (value := bn(row.get(code))) is not None}


def bank_statement_inputs(folder):
    """Đọc các dòng ngân hàng theo mã FIIN từ BCTC trong bundle."""
    folder = Path(folder)

    def statements(kind):
        codes = BANK_STATEMENTS[kind]
        result = {}
        for row in ratio_rows(folder, f"statements/{kind}_bank.csv"):
            if code := codes.get(row["path"]):
                for q, value in row.items():
                    if q != "path":
                        result.setdefault(q, {})[code] = value
        return result

    income, balance = statements("is"), statements("bs")
    for row in ratio_rows(folder, "fundamentals_quarterly.csv") + ratio_rows(folder, "fundamentals_annual.csv"):
        q = row["period"]
        for code, col in (("ISA20", "npat"), ("ISA22", "npat_parent")):
            if num(income.setdefault(q, {}).get(code)) is None:
                income[q][code] = row.get(col)
        for code, col in (("BSA78", "equity_total"), ("BSA53", "total_assets"), ("BSA210", "minority_bs")):
            if num(balance.setdefault(q, {}).get(code)) is None:
                balance[q][code] = row.get(col)
    return income, balance, statements("note")


def bank_return_ratios(folder, ticker, period, peer_row=None, panel=None):
    """Đọc RTQ12 và ROA đã lưu, hoặc tính lại đúng sổ công thức khi đủ cấu phần."""
    row = peer_row if peer_row is not None else next((r for r in ratio_rows(folder, "peers_ratios.csv")
                                                     if r.get("ticker") == ticker), {})
    row = row if row.get("last_quarter") == period else {}
    roe = FORMULA_METRICS["RTQ12"]
    roa = FORMULA_METRICS["ROA_TTM"]
    inputs = None
    result = {}
    for field, metric, source in (("roe_rtq12", roe, "FIIN RTQ12"), ("roa_hop_nhat", roa, roa["expression"])):
        if (value := ratio_number(row.get(field))) is not None:
            result[field] = (value, source)
        else:
            if inputs is None:
                inputs = bank_ratio_inputs(*bank_statement_inputs(folder)) if panel is None else panel
            if (value := calculate_ratio(metric, inputs, period)) is not None:
                result[field] = (value, "Tính theo " + metric["expression"])
    return result


def bank_panel_return_inputs(folder, tickers, as_of):
    """Các cấu phần BCTC của từng mã trong panel đã chốt ngày."""
    fields = {"npat_parent": "ISA22", "npat": "ISA20", "equity_total": "BSA78", "total_assets": "BSA53"}
    out = {}
    for r in ratio_rows(folder, "sector_panel/panel.csv"):
        ticker, period, field = r.get("ticker"), r.get("period"), r.get("field")
        code = fields.get(field)
        if ticker in tickers and period and code and r.get("as_of", "") <= as_of and (v := num(r.get("value"))) is not None:
            out.setdefault(ticker, {}).setdefault(period, {})[code] = v
    return out


def bank_report_files(folder, ticker, period):
    """Đọc tỷ số của bundle và tính các tỷ số có đủ dòng BCTC trên bản sao cũ."""
    formulas = report_formulas("BANK", annual="Q" not in period)
    values = {k: (v, formulas[k]["expression"]) for k, v in
              bank_calculated_ratios(*bank_statement_inputs(folder), period).items() if v is not None}
    if "cir_quy" in values:
        values["cir"] = values["cir_quy"]
    # Bản sao 08/12 có RTQ44 của chính mã tại cùng kỳ trong bảng nhóm.
    for row in ratio_rows(folder, "peers_ratios.csv"):
        if row.get("ticker") == ticker and row.get("bank_ratio_quarter") == period:
            for k, source in (("nim", "FIIN RTQ44"), ("npl", "FIIN NPL")):
                if k not in values and (v := ratio_number(row.get(k))) is not None:
                    values[k] = (v, source)
            break
    for row in ratio_rows(folder, "ratios_bank.csv"):
        k = row["field"]
        if row["period"] != period or (v := ratio_number(row.get("value"))) is None:
            continue
        if k in {"cof", "yoea"} and v == 0:
            continue
        metric = formulas.get(k)
        if metric and metric["source"]["kind"] == "CALC":
            if k in values:
                continue
            if k not in {"npl", "ldr", "group2", "g2_5", "credit_growth", "deposit_growth"} and not (
                    k == "nim_quy" and row.get("nguon") == NIM_THU_NGUON):
                continue
        if not metric and k != "cir":
            continue
        if k == "cir":
            if k in values or period.endswith("Q4"):
                continue  # Bản sao cũ có thể ghi CIR cả năm trong cột này tại Q4.
            if "Q" in period:
                values["cir_quy"] = (v, "FIIN CIR")
        source = row.get("nguon") or (metric["expression"] if metric else "FIIN CIR")
        values[k] = (v, source)
    if "Q" in period:
        returns = bank_return_ratios(folder, ticker, period)
        for key, field in (("roe", "roe_rtq12"), ("roa_bon_quy", "roa_hop_nhat")):
            if field in returns:
                values[key] = returns[field]
        if "nim" in values:
            values["nim_4_quy"] = values["nim"]
    return values


NIM_THU_NGUON = "Bổ sung cho chạy thử 08/12 từ GBQ FIIN (RTQ62)"


def bank_write(folder, data, as_of, known):
    """Ghi statements/is_bank.csv, bs_bank.csv (+ codes) và ratios_bank.csv; trả (extras.bank_statements, extras.ratios_bank)."""
    if data is None:
        why = {"state": "not_applicable", "reason": "mã không phải ngân hàng (company_type khác BANK)"}
        return dict(why), dict(why)
    files, spans = [], {}
    income = periods(data["bank_is"], as_of)
    balance = periods(bs_with_cumulative(data["bank_bs"], data.get("bank_bs_cumulative") or []), as_of)
    notes = periods(data.get("bank_notes") or [], as_of)
    for kind, rows in (("is", income), ("bs", balance), ("note", notes)):
        if not rows:
            continue
        labels = _statement_file(folder, f"{kind}_bank", BANK_STATEMENTS[kind], rows)
        files += [f"statements/{kind}_bank.csv", f"statements/{kind}_bank.codes.json"]
        spans[kind] = [labels[0], labels[-1]]
    statements_info = {"files": files, "periods": spans, "codes": {k: dict(v) for k, v in BANK_STATEMENTS.items()},
                       "source": "FIIN.ANL_V_STG_IS / BALANCE_SHEET, STATUS 1, dòng UPDATE_DATE mới nhất",
                       "nguon_bang_can_doi_quy": {p: bs_source(r) for p, r in sorted(balance.items()) if r.get("nguon_bcdkt")},
                       "unit": "tỷ đồng"}
    if not files:
        statements_info["missing"] = "FIIN không có dòng ISB/BSB của mã trong các kỳ đã kết thúc"
    values = {}
    for r in data.get("bank_metrics") or []:
        y, q, v = int(r["y"]), int(r["q"]), ratio_number(r["v"])
        period = f"{y}" if q == 5 else f"{y}Q{q}"
        field = BANK_METRICS.get(r["m"])
        if period not in known or v is None or field is None:
            continue
        if field == "nim" and r["m"] != ("NIM" if q == 5 else "NIM_TTM"):
            continue  # quý đọc NIM_TTM, năm đọc NIM
        if field == "cir" and q == 4:
            continue  # ANL ghi CIR cả năm tại Q4. Giữ trống nếu chưa tính được CIR quý.
        if field in {"cof", "yoea"} and v == 0:
            continue
        dashboard = FORMULA_METRICS[r["m"]]["source"]["dashboard"]
        values[(period, field)] = v * dashboard["multiplier"]
        if field == "cir" and "Q" in period:
            values[(period, "cir_quy")] = values[(period, field)]
    rt = periods(data.get("bank_rt") or [], as_of)
    for period in sorted(known):
        formulas = report_formulas("BANK", annual="Q" not in period)
        for field, source in BANK_REPORT_RT.items():
            if "Q" not in period:  # NIM năm và LDR năm lấy RYQ44/RYQ57 qua METRIC_CODE.
                continue
            code = source["column"]
            value = ratio_number(rt.get(period, {}).get(code))
            if source.get("q4_length_report") == 5 and period.endswith("Q4"):
                annual = ratio_number(rt.get(period[:4], {}).get(code))
                value = annual if annual is not None else value
            if value is not None and (value != 0 or field not in {"cof", "yoea"}):
                values[period, field] = value * source["multiplier"]
        for field, value in bank_calculated_ratios(income, balance, notes, period).items():
            prefer_fiin = formulas[field]["source"]["kind"] == "FIIN" and (period, field) in values
            if value is not None and not prefer_fiin:
                if field == "cir_quy":
                    values[period, "cir"] = value  # Cột tương thích với bài KQKD cũ cũng phải đọc đúng số quý.
                if field != "cir_quy" or "Q" in period:
                    values[period, field] = value
        casa = bank_casa_fiin(notes.get(period, {}), balance.get(period, {}))
        if casa is not None:
            values[period, "casa_fiin"] = casa
        if (period, "g2_5") not in values and (period, "npl") in values and (period, "group2") in values:
            values[period, "g2_5"] = values[period, "npl"] + values[period, "group2"]
    out = [{"period": p, "field": f, "value": v} for (p, f), v in values.items()]
    out.sort(key=lambda x: (len(x["period"]) == 4, x["period"], BANK_RATIO_ORDER.index(x["field"])))
    write_csv(os.path.join(folder, "ratios_bank.csv"), ["period", "field", "value"], out)
    ratios_info = {"rows": len(out), "fields": sorted({r["field"] for r in out}, key=BANK_RATIO_ORDER.index),
                   "source": {field: metric["expression"] for field, metric in BANK_REPORT.items()} | {
                       "casa_fiin": "(NOB66 + NOB69 + NOB70) / BSB113",
                       "nim": "RTQ44 tại kỳ quý, NIM (RYQ44) tại kỳ năm", "cir": BANK_REPORT["cir_quy"]["expression"]},
                   "formula_version": FORMULA_BOOK["version"],
                   "ky": {"bon_quy": ["nim", "yoea", "cof", "cir_bon_quy", "credit_cost", "roe", "roa", "roa_bon_quy"],
                          "quy": [k for k in BANK_RATIO_ORDER if k.endswith("_quy") and not k.endswith("_bon_quy")],
                          "nam": ["nim", "ldr"]},
                   "thieu": [k for k in ("bank_notes", "bank_rt", "bank_metrics") if not data.get(k)],
                   **({"loi_nguon": data["loi_nguon"]} if data.get("loi_nguon") else {}),
                   "periods": "các kỳ của fundamentals_quarterly.csv, fundamentals_annual.csv (như ratios.csv)"}
    return statements_info, ratios_info


# Tách dư nợ theo ngành của ngân hàng và doanh thu theo loại của doanh nghiệp phi tài chính.
NOTE_BLOCKS = {
    "BANK": {"view": "ANL_V_STG_NOTE_BANK", "id": "NoteBankId", "manifest": "bank.csv", "table": "STX_FSC_NOTEBANK",
             "total": "NOB11", "items": [f"NOB{i}" for i in range(12, 39)], "file": "loans_by_industry.csv",
             "extra": "loans_by_industry", "value": "loans_bn",
             "what": "dư nợ cho vay khách hàng phân theo ngành (thuyết minh BCTC ngân hàng)"},
    "COMPANY": {"view": "ANL_V_STG_NOTE_COMPANY", "id": "NoteCompanyId", "manifest": "nonfinancial.csv",
                "table": "STX_FSC_NOTECOMPANY", "total": "NOC102", "items": ["NOC103", "NOC104", "NOC105"],
                "file": "revenue_by_type.csv", "extra": "revenue_by_type", "value": "revenue_bn",
                "what": "doanh thu theo LOẠI (bán hàng, cung cấp dịch vụ, hợp đồng xây dựng), không phải theo mảng kinh doanh"},
}
NOTES_HEADER = {"BANK": ["period", "code", "industry", "loans_bn", "share_pct", "total_bn", "source"],
                "COMPANY": ["period", "code", "revenue_type", "revenue_bn", "share_pct", "total_bn", "source"]}


def note_labels(table):
    """{mã: nhãn tiếng Việt} của bảng thuyết minh, từ manifests của vendor/quick_model (nhãn FIIN Z2 đang dùng)."""
    path = os.path.join(config.VENDOR, "quick_model", "quick_model", "config", "manifests", NOTE_BLOCKS[table]["manifest"])
    with open(path, encoding="utf-8-sig") as f:
        return {r["code"]: r["desc_vn"].strip() for r in csv.DictReader(f) if r.get("bq_table") == NOTE_BLOCKS[table]["table"]}


def note_recipe(ticker, as_of, kind):
    b = NOTE_BLOCKS[kind]
    order = f"IF(DATE(UpdateDate) <= '{as_of}', UpdateDate, NULL) DESC NULLS LAST, UpdateDate ASC NULLS LAST, {b['id']} DESC"
    return (f"SELECT YEAR_REPORT y, LENGTH_REPORT q, FORMAT_DATE('%F', DATE(PublicDate)) public_date, "
            f"FORMAT_DATE('%F', DATE(UpdateDate)) update_date, {b['total']}, {', '.join(b['items'])} FROM {T}{b['view']}` "
            f"WHERE TICKER = '{ticker}' AND Status = 1 AND YEAR_REPORT >= {int(as_of[:4]) - 11} AND LENGTH_REPORT BETWEEN 1 AND 5 "
            f"AND (PublicDate IS NULL OR DATE(PublicDate) <= '{as_of}') "
            f"QUALIFY ROW_NUMBER() OVER (PARTITION BY YEAR_REPORT, LENGTH_REPORT ORDER BY {order}) = 1")


def notes_fetch(query, ticker, as_of, kind, sources):
    """Truy vấn (chưa ghi gì) của khối thuyết minh bậc 6; None khi loại hình không áp dụng (bảo hiểm, chứng khoán)."""
    if kind not in NOTE_BLOCKS:
        return None
    sql = note_recipe(ticker, as_of, kind)
    rows = query(sql)
    sources.append(source_of(f"notes_{kind.lower()}", sql, rows))
    return {"kind": kind, "rows": rows, "as_of": as_of}


def notes_write(folder, data, kind):
    """loans_by_industry.csv (ngân hàng) hoặc revenue_by_type.csv (phi tài chính); trả (extras.loans_by_industry,
    extras.revenue_by_type). Tỷ đồng; share_pct = mục / tổng của kỳ (NOB11, NOC102) × 100; ô trống không có dòng."""
    na = {"state": "not_applicable"}
    out = {"BANK": dict(na, reason="chỉ cho ngân hàng (company_type BANK)"),
           "COMPANY": dict(na, reason="chỉ cho phi tài chính (company_type COMPANY)")}
    if data is None:
        return (dict(out["BANK"], reason=f"loại hình {kind} không áp dụng"),
                dict(out["COMPANY"], reason=f"loại hình {kind} không áp dụng"))
    b = NOTE_BLOCKS[kind]
    labels = note_labels(kind)
    as_of = dt.date.fromisoformat(data["as_of"])
    lines, not_reported = [], []
    for r in data["rows"]:
        y, q = int(r["y"]), int(r["q"])
        end = dt.date(y, 12, 31) if q == 5 else quarter_end(y, q)
        if end > as_of:
            continue
        period = f"{y}" if q == 5 else f"{y}Q{q}"
        total = bn(r.get(b["total"]))
        if not total:
            # FIIN ghi 0 cho mọi mục khi kỳ đó doanh nghiệp không công bố (vd VCB chỉ công bố dư nợ theo ngành cuối năm).
            not_reported.append(period)
            continue
        for code in b["items"]:
            value = bn(r.get(code))
            if not value:
                continue  # trống hoặc 0 (mục doanh nghiệp không dùng): không có dòng
            lines.append({"period": period, "code": code, b["value"]: value,
                          "industry" if kind == "BANK" else "revenue_type": labels.get(code) or code,
                          "share_pct": None if not total else value / total * 100, "total_bn": total,
                          "source": f"FIIN.{b['view']}.{code} / {b['total']}"})
    key = lambda x: (int(x["period"][:4]), int(x["period"][-1]) if "Q" in x["period"] else 5, int(x["code"][3:]))  # noqa: E731
    lines.sort(key=key)
    write_csv(os.path.join(folder, b["file"]), NOTES_HEADER[kind], lines)
    info = {"file": b["file"], "rows": len(lines), "periods": sorted({x["period"] for x in lines}, key=lambda p: key(
        {"period": p, "code": "XXX0"})), "what": b["what"], "total": f"{b['total']} ({labels.get(b['total'], '')})",
        "codes": {c: labels.get(c) for c in b["items"]},
        "source": f"FIIN.{b['view']} (= {b['table']}), STATUS 1, PublicDate <= data_as_of, bản mới nhất cập nhật tới "
                  "data_as_of; nhãn: vendor/quick_model/.../manifests/" + b["manifest"],
        "note": ("mã là nhãn của FIIN, có thể có mục nhóm và mục con cùng lúc (vd NOB14 Sản xuất, NOB15 Công nghiệp chế biến): "
                 "không cộng các mục để ra tổng, tổng là " + b["total"]) if kind == "BANK" else
                "theo loại, không phải theo mảng kinh doanh; FIIN không có doanh thu theo bộ phận"}
    info["periods_not_reported"] = sorted(not_reported, key=lambda p: key({"period": p, "code": "XXX0"}))
    if not lines:
        info["missing"] = "FIIN không có số thuyết minh của mã trong các kỳ đã kết thúc"
    return (info, out["COMPANY"]) if kind == "BANK" else (out["BANK"], info)


# Giữ ngày sự kiện đã công bố để F2 có thể hiển thị mốc sắp tới.
SU_KIEN_FILE = "su_kien.csv"
SU_KIEN_DAYS = 365
SU_KIEN_HEADER = ["public_date", "exright_date", "record_date", "issue_date", "meeting_time", "type", "event", "ratio", "value_per_share",
                  "source"]


def su_kien_recipe(ticker, as_of):
    return (f"SELECT FORMAT_DATE('%F', DATE(PUBLICDATE)) public_date, FORMAT_DATE('%F', DATE(EXRIGHTDATE)) exright_date, "
            f"FORMAT_DATE('%F', DATE(RECORDDATE)) record_date, FORMAT_DATE('%F', DATE(ISSUEDATE)) issue_date, "
            f"CAST(MEETINGTIME AS STRING) meeting_time, EVENTLISTCODE type, EVENTTITLE event, RATIO ratio, VALUE value_per_share, "
            f"SOURCEURL source FROM {T}CORPORATEACTION_EVENT` WHERE ORGANCODE IN (SELECT ORGAN_CODE FROM {T}ORGANIZATION` "
            f"WHERE TICKER = '{ticker}' AND STATUS = 1) AND STATUS = 1 AND DATE(PUBLICDATE) <= '{as_of}' "
            f"AND DATE(PUBLICDATE) >= DATE_SUB(DATE '{as_of}', INTERVAL {SU_KIEN_DAYS} DAY)")


def su_kien_write(folder, rows, as_of):
    """su_kien.csv (bundle_version 7) từ dòng của su_kien_recipe; trả extras.su_kien. Dòng trùng hẳn chỉ ghi một lần; sắp theo ngày công bố."""
    out, seen = [], set()
    for r in rows or []:
        row = {k: day(r.get(k)) if k.endswith("date") else r.get(k) for k in SU_KIEN_HEADER}
        row["ratio"], row["value_per_share"] = num(row["ratio"]), num(row["value_per_share"])
        key = json.dumps(row, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(row)
    out.sort(key=lambda r: (r["public_date"] or "", r["type"] or "", r["event"] or "", r["exright_date"] or "", r["issue_date"] or ""))
    write_csv(os.path.join(folder, SU_KIEN_FILE), SU_KIEN_HEADER, out)
    later = sum(1 for r in out if any((r[k] or "") > as_of for k in ("exright_date", "record_date", "issue_date")))
    return {"file": SU_KIEN_FILE, "rows": len(out), "ngay_sau_data_as_of": later,
            "source": f"FIIN.CORPORATEACTION_EVENT, STATUS 1, công bố trong {SU_KIEN_DAYS} ngày tới data_as_of; ngày sau data_as_of là lịch "
                      "đã công bố, giữ nguyên; chỉ F2 đọc (ô Chất xúc tác, lib/su_kien.py)"}


# Thẻ dùng giá và dòng tiền nhóm ICB cấp 4, tin ngành và vĩ mô 90 ngày, cùng giá hàng hóa cuối tháng.
BOI_CANH_FILES = {"nganh": "boi_canh_nganh.csv", "tin": "boi_canh_tin.csv", "hang_hoa": "boi_canh_hang_hoa.csv"}
BOI_CANH_HEADERS = {"nganh": ["ma", "r3", "r6", "r12", "von_hoa_bn", "gtgd3_bn", "kn3_bn", "kn6_bn", "kn12_bn", "ngay_cuoi"],
                    "tin": ["id", "public_date", "nhom", "ticker", "source", "title", "tom_tat"],
                    "hang_hoa": ["ma", "thang", "ngay", "gia", "don_vi", "tien_te"]}
BOI_CANH_TIN_DAYS = 90
BOI_CANH_TIN_MOI_NHOM = 40
BOI_CANH_GTGD_MIN = 1e6  # nghìn đồng: mã cùng ngành có giá trị khớp bình quân 3 tháng từ 1 tỷ đồng mỗi phiên


def boi_canh_tu_khoa(sector_key, ticker=None):
    """(từ khoá tin của ngành theo sector_key, từ khoá vĩ mô) của danh mục biến; ngành chưa có trong danh mục thì từ khoá ngành rỗng.
    Việc 14 (09/12/2026): mã "khung chung" (sector_key chỉ do tham-so-ma.csv ghi đè cho công cụ định giá) lấy từ khoá của ngành bối cảnh
    theo ICB4 (lib/the_gbq.khoa_nganh: FPT, CMG, ELC → công nghệ), không có thì rỗng (VJC không nhận tin bán lẻ)."""
    from lib import boi_canh
    dm = boi_canh.danh_muc()
    if ticker:
        from lib import the_gbq
        if the_gbq.khung_chung(ticker):
            return (the_gbq.khoa_nganh(dm, ticker, sector_key)[1].get("tu_khoa_tin") or ""), dm.get("tu_khoa_tin_vi_mo") or ""
    nganh = next((v for v in (dm.get("nganh") or {}).values() if sector_key and v.get("sector_key") == sector_key), {})
    return nganh.get("tu_khoa_tin") or "", dm.get("tu_khoa_tin_vi_mo") or ""


def boi_canh_recipes(ticker, as_of, sector_key=None):
    tk_nganh, tk_vi_mo = boi_canh_tu_khoa(sector_key, ticker)
    icb = f"(SELECT ICB_CODE FROM {T}ORGANIZATION` WHERE TICKER = '{ticker}' AND STATUS = 1 LIMIT 1)"
    peers = f"SELECT TICKER FROM {T}ORGANIZATION` WHERE ICB_CODE = {icb} AND STATUS = 1 AND LENGTH(TICKER) = 3"
    nganh = (f"WITH p AS (SELECT o.TICKER ma, o.COM_GROUP_CODE g, o.OUT_STANDING_SHARE sh FROM {T}ORGANIZATION` o WHERE o.ICB_CODE = {icb} "
             f"AND o.STATUS = 1 AND LENGTH(o.TICKER) = 3), "
             f"x AS (SELECT p.ma, p.g, p.sh, s.TRADE_DATE d, s.MAT_PRICE c, s.TOTAL_MAT_AMT amt, IFNULL(s.BUY_FOREIGN_AMT, 0) - "
             f"IFNULL(s.SELL_FOREIGN_AMT, 0) nf FROM p JOIN {T}STOCK_PRICE` s ON s.SEC_CD = p.ma WHERE s.TRADE_DATE BETWEEN "
             f"DATE_SUB(DATE '{as_of}', INTERVAL 13 MONTH) AND '{as_of}' AND s.MAT_PRICE > 0), "
             f"r AS (SELECT *, SAFE_DIVIDE(c, LAG(c) OVER (PARTITION BY ma ORDER BY d)) - 1 ret FROM x), "
             f"a AS (SELECT *, IF(ABS(IFNULL(ret, 0)) > (CASE g WHEN 'VNINDEX' THEN 0.075 WHEN 'HNXIndex' THEN 0.105 ELSE 0.155 END), "
             f"0, IFNULL(ret, 0)) adj FROM r) "
             f"SELECT ma, ROUND((EXP(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 3 MONTH), LN(1 + adj), 0))) - 1) * 100, 4) r3, "
             f"ROUND((EXP(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 6 MONTH), LN(1 + adj), 0))) - 1) * 100, 4) r6, "
             f"ROUND((EXP(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 12 MONTH), LN(1 + adj), 0))) - 1) * 100, 4) r12, "
             f"ROUND(ANY_VALUE(sh) * ARRAY_AGG(c ORDER BY d DESC LIMIT 1)[OFFSET(0)] / 1e6, 1) von_hoa_bn, "
             f"ROUND(AVG(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 3 MONTH), amt, NULL)) / 1e6, 3) gtgd3_bn, "
             f"ROUND(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 3 MONTH), nf, 0)) / 1e6, 1) kn3_bn, "
             f"ROUND(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 6 MONTH), nf, 0)) / 1e6, 1) kn6_bn, "
             f"ROUND(SUM(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 12 MONTH), nf, 0)) / 1e6, 1) kn12_bn, "
             f"FORMAT_DATE('%F', MAX(d)) ngay_cuoi FROM a GROUP BY ma "
             f"HAVING MAX(d) >= DATE_SUB(DATE '{as_of}', INTERVAL 7 DAY) AND AVG(IF(d > DATE_SUB(DATE '{as_of}', INTERVAL 3 MONTH), amt, NULL)) "
             f">= {BOI_CANH_GTGD_MIN:.0f}")
    # Tin của mã cùng ngành: bỏ thông báo của sở giao dịch (nhiễu thủ tục); tin theo từ khoá: chỉ bài chung không gắn mã.
    nhom = [f"IF(TICKER IN ({peers}) AND TICKER != '{ticker}' AND NEWS_SOURCE NOT IN ('HOSE', 'HNX', 'UPCOM'), 'nganh', NULL)"]
    if tk_nganh:
        nhom.append(f"IF(TICKER IS NULL AND REGEXP_CONTAINS(LOWER(NEWS_TITLE), r'{tk_nganh}'), 'nganh', NULL)")
    nhom.append(f"IF(TICKER IS NULL AND REGEXP_CONTAINS(LOWER(NEWS_TITLE), r'{tk_vi_mo}'), 'vi_mo', NULL)")
    tin = (f"SELECT id, public_date, nhom, ticker, source, title, tom_tat FROM (SELECT CAST(NEWS_ID AS STRING) id, "
           f"FORMAT_DATE('%F', DATE(PUBLIC_DATE)) public_date, COALESCE({', '.join(nhom)}) nhom, TICKER ticker, NEWS_SOURCE source, "
           f"NEWS_TITLE title, SUBSTR(REGEXP_REPLACE(REGEXP_REPLACE(IFNULL(NEWS_SHORT_CONTENT, ''), r'<[^>]+>', ' '), r'\\s+', ' '), 1, 400) "
           f"tom_tat FROM {T}GET_NEWS` WHERE STATUS = 1 AND DATE(PUBLIC_DATE) <= '{as_of}' AND DATE(PUBLIC_DATE) > "
           f"DATE_SUB(DATE '{as_of}', INTERVAL {BOI_CANH_TIN_DAYS} DAY)) WHERE nhom IS NOT NULL "
           f"QUALIFY ROW_NUMBER() OVER (PARTITION BY nhom ORDER BY public_date DESC, id DESC) <= {BOI_CANH_TIN_MOI_NHOM}")
    hang_hoa = (f"SELECT COMMODITY_CODE ma, FORMAT_DATE('%Y-%m', DATE(TRADING_DATE)) thang, "
                f"ARRAY_AGG(STRUCT(FORMAT_DATE('%F', DATE(TRADING_DATE)) AS ngay, CLOSE_PRICE AS gia) ORDER BY TRADING_DATE DESC LIMIT 1)[OFFSET(0)].*, "
                f"ANY_VALUE(UNIT_CODE) don_vi, ANY_VALUE(CURRENCY_CODE) tien_te FROM {T}WORLD_COMMODITY` WHERE COMMODITY_CODE IN "
                f"('OilBrent', 'OilWTI', 'GoldS') AND DATE(TRADING_DATE) <= '{as_of}' AND DATE(TRADING_DATE) > DATE_SUB(DATE '{as_of}', "
                f"INTERVAL 15 MONTH) GROUP BY ma, thang")
    return {"boi_canh_nganh": nganh, "boi_canh_tin": tin, "boi_canh_hang_hoa": hang_hoa}


def boi_canh_fetch(query, ticker, as_of, sector_key, sources):
    """Ba truy vấn của lớp bối cảnh; lỗi khối nào thì khối đó rỗng kèm lý do (không làm hỏng bundle)."""
    out = {}
    for name, sql in boi_canh_recipes(ticker, as_of, sector_key).items():
        try:
            rows = query(sql)
            sources.append(source_of(name, sql, rows))
            out[name] = rows
        except Exception as error:  # noqa: BLE001
            out[name] = {"error": f"{type(error).__name__}: {error}"[:300]}
    return out


def boi_canh_write(folder, data):
    """boi_canh_*.csv (bundle_version 8); trả extras.boi_canh {tệp: số dòng hoặc lý do vắng}."""
    info = {}
    for key, name in (("nganh", "boi_canh_nganh"), ("tin", "boi_canh_tin"), ("hang_hoa", "boi_canh_hang_hoa")):
        rows = data.get(name)
        if isinstance(rows, dict):
            info[BOI_CANH_FILES[key]] = {"missing": rows.get("error") or "không truy vấn được"}
            continue
        rows = sorted(rows or [], key=lambda r: tuple(str(r.get(k) or "") for k in BOI_CANH_HEADERS[key][:2]))
        write_csv(os.path.join(folder, BOI_CANH_FILES[key]), BOI_CANH_HEADERS[key], rows)
        info[BOI_CANH_FILES[key]] = {"rows": len(rows)}
    info["source"] = ("FIIN.STOCK_PRICE, ORGANIZATION (mã cùng ICB cấp 4, giá trị khớp bình quân 3 tháng từ 1 tỷ đồng/phiên), FIIN.GET_NEWS "
                      f"(90 ngày, tin bản quyền), FIIN.WORLD_COMMODITY; chỉ thẻ bối cảnh đọc (lib/the_gbq.py)")
    return info
