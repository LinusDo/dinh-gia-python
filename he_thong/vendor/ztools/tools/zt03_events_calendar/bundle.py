"""Readers for the bundle's corporate-action files (E/providers/contract/DATA-CONTRACT.md): events.csv, dividends.csv,
share_issues.csv, written by E/providers/gbq_fiin.py from GBQ FIIN CORPORATEACTION_EVENT, CASH_DIVIDEND_PAYOUT and
CORPORATEACTION_SHAREISSUE. Values are kept as the files give them: dates as ISO dates, numbers as JSON numbers, every row
with its file, its 1-based data row number and its original text. Shared by ZT-03 events_calendar and ZT-04 share_basis.

Port of the C++ readers (branch claude/native-zt03-zt04-09256c, native/tools/zt03_events_calendar/src/): same results byte
for byte. Text rules are ASCII where the C++ uses the C locale (trim, case folding, letters).
"""
from __future__ import annotations

import calendar
import dataclasses
import datetime as dt
import json
import math
import pathlib
import re

from ...core import sha256_hex

EVENT_FILES = ("events.csv", "dividends.csv", "share_issues.csv")
_WS = " \t\n\v\f\r"                                      # C isspace
_UPPER, _LOWER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"
_TO_LOWER, _TO_UPPER = str.maketrans(_UPPER, _LOWER), str.maketrans(_LOWER, _UPPER)


def trim(s: str) -> str:
    return s.strip(_WS)


def ascii_lower(s: str) -> str:
    return s.translate(_TO_LOWER)


def ascii_upper(s: str) -> str:
    return s.translate(_TO_UPPER)


def is_ascii_alpha(c: str) -> bool:
    return c in _UPPER or c in _LOWER


# ------------------------------------------------------------------------------------------------ CSV
class CsvTable:
    """RFC 4180 as Python's csv module reads a file opened in text mode (E/tools/fullreport/ctx.py `_csv`): universal
    newlines, quoted fields with doubled quotes, newlines inside quotes, characters after a closing quote kept (non-strict
    dialect), blank lines skipped. One difference, on purpose: a quote left open at the end of the file is an error (csv
    returns the truncated field)."""

    def __init__(self, header: list[str], rows: list[list[str]]):
        self.header, self.rows = header, rows

    def cell(self, row: int, name: str) -> str | None:
        """The cell under the first column `name`; None when the column is absent or the row is short (DictReader: None)."""
        for c, h in enumerate(self.header):
            if h == name:
                if row >= len(self.rows) or c >= len(self.rows[row]):
                    return None
                return self.rows[row][c]
        return None

    def has_column(self, name: str) -> bool:
        return name in self.header


def parse_csv(data: bytes) -> CsvTable:
    """Raises ValueError on invalid UTF-8 or a quote left open at the end of the text."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("not valid UTF-8") from None
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    records: list[list[str]] = []
    rec: list[str] = []
    field: list[str] = []
    st = "record_start"

    def end_field():
        rec.append("".join(field))
        field.clear()

    def end_record():
        nonlocal rec, st
        end_field()
        records.append(rec)
        rec = []
        st = "record_start"

    for c in t:
        if st == "record_start":
            if c == "\n":
                continue                                 # blank line: csv yields [], DictReader skips it
            st = "field_start"
        if st == "field_start":
            if c == '"':
                st = "quoted"
            elif c == ",":
                end_field()
            elif c == "\n":
                end_record()
            else:
                field.append(c)
                st = "unquoted"
        elif st == "unquoted":
            if c == ",":
                end_field()
                st = "field_start"
            elif c == "\n":
                end_record()
            else:
                field.append(c)
        elif st == "quoted":
            if c == '"':
                st = "quote_in_quoted"
            else:
                field.append(c)
        else:                                            # quote_in_quoted
            if c == '"':
                field.append('"')
                st = "quoted"
            elif c == ",":
                end_field()
                st = "field_start"
            elif c == "\n":
                end_record()
            else:
                field.append(c)                          # non-strict dialect keeps what follows the closing quote
                st = "unquoted"
    if st == "quoted":
        raise ValueError("quote left open at the end of the file")
    if st != "record_start":
        end_record()
    if not records:
        return CsvTable([], [])
    return CsvTable(records[0], records[1:])


# ------------------------------------------------------------------------------------------------ dates
def parse_iso_date(s: str) -> dt.date | None:
    """Exactly YYYY-MM-DD and a valid calendar date, otherwise None."""
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    if any(c not in "0123456789" for c in s[0:4] + s[5:7] + s[8:10]):
        return None
    y, m, d = int(s[0:4]), int(s[5:7]), int(s[8:10])
    if y < 1:
        return None
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def to_iso(d: dt.date) -> str:
    return d.isoformat()


def add_days(d: dt.date, days: int) -> dt.date:
    return d + dt.timedelta(days=days)


def minus_years(d: dt.date, years: int) -> dt.date:
    """29 February becomes 28 February."""
    y = d.year - years
    return dt.date(y, d.month, min(d.day, calendar.monthrange(y, d.month)[1]))


def is_null_date_sentinel(s: str) -> bool:
    """GBQ FIIN writes 1753-01-01 or 1953-01-01 for "no date" in CORPORATEACTION_EVENT (EXRIGHTDATE, RECORDDATE)."""
    return s in ("1753-01-01", "1953-01-01")


# ------------------------------------------------------------------------------------------------ numbers
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
INVALID = object()                                       # csv_number of a text that is not a number


def csv_number(s: str):
    """A numeric CSV field: an integer literal becomes an int (int64 range), a decimal literal the float Python float()
    gives, an empty field None; INVALID when the text is not a number (no spaces, no '_', no nan/inf)."""
    if s == "":
        return None
    if not _NUMBER.fullmatch(s):
        return INVALID
    if "." not in s and "e" not in s and "E" not in s:
        v = int(s)
        if -2 ** 63 <= v < 2 ** 63:
            return v
    v = float(s)
    return v if math.isfinite(v) else INVALID


def vn_thousands(x: float) -> str:
    """Python f"{x:,.0f}" with '.' as thousands separator ("1.500"), the way the engine prints VND per share."""
    return format(float(x), ",.0f").replace(",", ".")


def vn_percent(x: float) -> str:
    """f"{x:,.2f}%".replace(".", ",").replace(",00%", "%") ("50%", "0,32%")."""
    s = format(float(x), ",.2f").replace(".", ",") + "%"
    return s[:-4] + "%" if s.endswith(",00%") else s


def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ------------------------------------------------------------------------------------------------ corporate-action rows
@dataclasses.dataclass
class Row:
    """One row of one bundle file. Absent columns and empty cells are None; dates that are GBQ "no date" sentinels or not
    ISO dates are None (the original text stays in `raw`)."""
    file: str
    row: int                                             # 1-based data row (header not counted)
    type: str = ""
    type_source: str = ""                                # code | method | file | text
    code: str | None = None
    title: str | None = None
    public_date: dt.date | None = None
    ex_date: dt.date | None = None
    record_date: dt.date | None = None
    pay_date: dt.date | None = None
    issue_date: dt.date | None = None
    ratio: object = None
    ratio_unit: str = ""
    value_per_share: object = None
    shares_planned: object = None
    shares_issued: object = None
    issue_price: object = None
    issue_status: str | None = None
    share_type: str | None = None
    url: str | None = None
    period: object = None
    raw: list = dataclasses.field(default_factory=list)  # [(column, text)] in header order
    duplicate_of: int | None = None
    bad_fields: list = dataclasses.field(default_factory=list)

    def ref(self) -> str:
        return f"{self.file}#{self.row}"


@dataclasses.dataclass
class FileInfo:
    name: str
    present: bool = False
    sha256: str = ""
    rows: int = 0
    header: list = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class Bundle:
    rows: list = dataclasses.field(default_factory=list)
    files: list = dataclasses.field(default_factory=list)
    null_date_sentinels: int = 0
    warnings: list = dataclasses.field(default_factory=list)

    def file(self, name: str) -> FileInfo | None:
        return next((f for f in self.files if f.name == name), None)


_CODES = {"KQQY": "financial_statement", "AGME": "agm", "EGME": "egm", "BALLOT": "shareholder_ballot",
          "DIV": "cash_dividend", "ISS": "stock_issue", "AIS": "additional_listing", "DDINS": "insider_transaction",
          "DDALL": "insider_transaction", "DDRP": "insider_transaction", "TS": "treasury_shares"}


def type_of_code(code: str) -> str | None:
    """events.csv `type` (GBQ CORPORATEACTION_EVENT.EVENTLISTCODE) → normalised type; None when blank."""
    c = ascii_upper(trim(code))
    if not c:
        return None
    return _CODES.get(c, "other")


def _has_word(hay: str, word: str) -> bool:
    p = hay.find(word)
    while p != -1:
        left = p == 0 or not is_ascii_alpha(hay[p - 1])
        e = p + len(word)
        right = e == len(hay) or not is_ascii_alpha(hay[e])
        if left and right:
            return True
        p = hay.find(word, p + 1)
    return False


def type_of_text(title: str) -> str:
    """events.csv without a type code (older bundles): the title's words, using the engine's own patterns where it has
    them (E/tools/fullreport/facts/plan.py INSIDER, CAP_EVENT_RE)."""
    t = ascii_lower(title)
    if "insider" in t or "giao dịch nội bộ" in title or "Giao dịch nội bộ" in title:
        return "insider_transaction"
    if "cash dividend" in t:
        return "cash_dividend"
    for k in ("dividend shares", "bonus shares", "stock dividend", "rights issue", "right issue", "rights offering",
              "right offering", "share split", "stock split"):
        if k in t:
            return "stock_issue"
    if "extra-ordinary" in t or "extraordinary" in t:
        return "egm"
    if _has_word(t, "agm"):
        return "agm"
    if "ballot" in t:
        return "shareholder_ballot"
    if "financial statement" in t:
        return "financial_statement"
    if "lists additional" in t:
        return "additional_listing"
    if "treasury" in t:
        return "treasury_shares"
    return "other"


def type_of_method(method: str) -> str:
    """share_issues.csv `method` (GBQ ISSUE_METHOD_CODE, plus the spellings E/tools/modelkit/contract.py and
    E/tools/fullreport/facts/plan.py CAP_METHODS accept) → normalised type."""
    m = ascii_lower(trim(method))
    if m in ("div", "stockdiv", "stock dividend", "stock_dividend", "cổ tức cổ phiếu", "co tuc co phieu"):
        return "stock_dividend"
    if m in ("bonus", "thưởng"):
        return "bonus_shares"
    if m == "split":
        return "split"
    if m in ("rights", "rights issue", "quyền mua", "quyen mua"):
        return "rights_issue"
    if m == "empl":
        return "esop"
    if m == "pp":
        return "private_placement"
    return "share_issue_other"


def gbq_table(file: str) -> str:
    """GBQ table a bundle file comes from (E/providers/gbq_fiin.py:45-46)."""
    return {"events.csv": "CORPORATEACTION_EVENT", "dividends.csv": "CASH_DIVIDEND_PAYOUT",
            "share_issues.csv": "CORPORATEACTION_SHAREISSUE"}.get(file, "")


def read_bytes(path: pathlib.Path) -> bytes:
    return pathlib.Path(path).read_bytes()


def parse_json_strict(data: bytes):
    """json.loads without NaN / Infinity (RFC 8259, as native/core parse_json); raises ValueError."""
    def reject(token):
        raise ValueError(f"not JSON: {token}")
    return json.loads(data, parse_constant=reject)


class _Reader:
    def __init__(self, t: CsvTable, i: int, r: Row, bundle: Bundle):
        self.t, self.i, self.r, self.b = t, i, r, bundle

    def text(self, col: str) -> str | None:
        v = self.t.cell(self.i, col)
        return None if v == "" else v

    def date(self, col: str) -> dt.date | None:
        v = self.text(col)
        if v is None:
            return None
        if is_null_date_sentinel(v):
            self.b.null_date_sentinels += 1
            return None
        d = parse_iso_date(v)
        if d is None:
            self.r.bad_fields.append(col)
        return d

    def number(self, col: str):
        v = self.text(col)
        if v is None:
            return None
        n = csv_number(v)
        if n is INVALID:
            self.r.bad_fields.append(col)
            return None
        return n


def read_bundle(bundle_dir, files=EVENT_FILES) -> Bundle:
    """Reads `files` of `bundle_dir` (a subset of EVENT_FILES, in EVENT_FILES order; absent files are recorded, not an
    error). Raises ValueError for a name outside EVENT_FILES, or when a present file is not valid UTF-8 CSV."""
    for f in files:
        if f not in EVENT_FILES:
            raise ValueError(f"not an event file: {f}")
    b = Bundle()
    for name in EVENT_FILES:
        if name not in files:
            continue
        info = FileInfo(name)
        p = pathlib.Path(bundle_dir) / name
        if not p.is_file():
            b.files.append(info)
            continue
        data = read_bytes(p)
        info.present, info.sha256 = True, sha256_hex(data)
        try:
            t = parse_csv(data)
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from None
        info.header, info.rows = t.header, len(t.rows)
        b.files.append(info)
        first_seen: dict[tuple, int] = {}
        extra_fields = 0
        for i, record in enumerate(t.rows):
            r = Row(file=name, row=i + 1)
            rd = _Reader(t, i, r, b)
            r.raw = [(h, record[c] if c < len(record) else "") for c, h in enumerate(t.header)]
            if len(record) > len(t.header):
                extra_fields += 1
            key = tuple(record)
            if key in first_seen:
                r.duplicate_of = first_seen[key]
            else:
                first_seen[key] = r.row
            if name == "events.csv":
                r.title = rd.text("event")
                r.public_date = rd.date("date")
                r.ex_date = rd.date("exright_date")
                r.record_date = rd.date("record_date")
                r.ratio = rd.number("exercise_ratio")
                r.ratio_unit = "fraction"
                r.value_per_share = rd.number("value_per_share")
                r.url = rd.text("source")
                if t.has_column("type"):
                    r.code = rd.text("type")
                ty = type_of_code(r.code) if r.code is not None else None
                if ty is not None:
                    r.type, r.type_source = ty, "code"
                else:
                    r.type, r.type_source = type_of_text(r.title or ""), "text"
            elif name == "dividends.csv":
                r.type, r.type_source = "cash_dividend", "file"
                r.public_date = rd.date("public_date")
                r.ex_date = rd.date("ex_right_date")
                r.pay_date = rd.date("payment_date")
                r.ratio = rd.number("exercise_rate")
                r.ratio_unit = "percent"
                r.value_per_share = rd.number("value_per_share")
                r.period = {"source_year": rd.number("source_year"), "duration": rd.text("duration")}
            else:
                r.code = rd.text("method")
                r.type, r.type_source = type_of_method(r.code or ""), "method"
                r.public_date = rd.date("public_date")
                r.ex_date = rd.date("exright_date")
                r.issue_date = rd.date("issue_date")
                r.share_type = rd.text("share_type")
                r.ratio = rd.number("exercise_ratio")
                r.ratio_unit = "fraction"
                r.shares_planned = rd.number("plan_volume")
                r.shares_issued = rd.number("issue_volume")
                r.issue_price = rd.number("issue_price")
                r.issue_status = rd.text("issue_status")
                r.period = {"issue_year": rd.number("issue_year")}
            b.rows.append(r)
        if extra_fields:
            b.warnings.append(f"EXTRA_FIELDS: {name}: {extra_fields} rows have more fields than the header; "
                              "the extra fields are not read")
        if name == "events.csv" and not t.has_column("type") and t.rows:
            b.warnings.append("TYPE_FROM_TEXT: events.csv has no type column (older bundle); event types read from the title")
    bad: dict[str, list[str]] = {}
    dups: dict[str, list[str]] = {}
    for r in b.rows:
        if r.bad_fields:
            bad.setdefault(r.file, []).append(r.ref())
        if r.duplicate_of is not None:
            dups.setdefault(r.file, []).append(r.ref())
    for file in sorted(bad):
        refs = bad[file]
        b.warnings.append(f"BAD_FIELD: {file}: {len(refs)} rows have a date or number that cannot be read (kept as null, "
                          f"text in raw): {refs[0]}" + (" …" if len(refs) > 1 else ""))
    for file in sorted(dups):
        b.warnings.append(f"DUPLICATE_ROWS: {file}: {len(dups[file])} rows identical in every column to an earlier row "
                          "(kept, marked duplicate_of)")
    return b


def _iso(d: dt.date | None):
    return d.isoformat() if d else None


def row_json(r: Row) -> dict:
    """Row JSON shared by both tools."""
    raw: dict[str, str] = {}
    for k, v in r.raw:
        raw[k] = v
    return {"source": "gbq", "gbq_table": gbq_table(r.file), "source_file": r.file, "source_row_ref": r.ref(),
            "type": r.type, "type_source": r.type_source, "code": r.code, "title": r.title,
            "public_date": _iso(r.public_date), "ex_date": _iso(r.ex_date), "record_date": _iso(r.record_date),
            "pay_date": _iso(r.pay_date), "issue_date": _iso(r.issue_date), "ratio": r.ratio,
            "ratio_unit": r.ratio_unit or None, "value_per_share": r.value_per_share, "shares_planned": r.shares_planned,
            "shares_issued": r.shares_issued, "issue_price": r.issue_price, "issue_status": r.issue_status,
            "share_type": r.share_type, "period": r.period, "url": r.url,
            "duplicate_of": f"{r.file}#{r.duplicate_of}" if r.duplicate_of is not None else None, "raw": raw}
