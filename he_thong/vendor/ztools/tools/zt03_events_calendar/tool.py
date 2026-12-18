"""ZT-03 events_calendar (tool-specs/ZT-03-events-calendar/SPEC.md): one dated list of the ticker's corporate events, past
3 years and the next `horizon_days`, from the bundle's GBQ corporate-action files, written as {RUN}/llm/events.json:
  items[], reviewed_by   the schema page 17 reads today (E/knowledge/fullreport/inputs/events.schema.json), page unchanged
  events[]               the typed list: one record per GBQ row with its row reference, sorted by date, split at as_of
Deterministic, reads only the bundle, no network, no model. Port of the C++ tool (same bytes).
"""
from __future__ import annotations

import datetime as dt
import pathlib

from ...core import ArtifactRef, ToolResult, canonical_bytes, input_hash, sha256_file
from . import decisions as D
from .bundle import (EVENT_FILES, INVALID, Bundle, Row, csv_number, gbq_table, is_number, minus_years, add_days,
                     parse_iso_date, parse_json_strict, read_bundle, row_json, to_iso, trim, ascii_lower, vn_percent,
                     vn_thousands)

TOOL_NAME, TOOL_VERSION = "events_calendar", "1.0.0"
OUTPUT_SCHEMA, OUTPUT_NAME, OUTPUT_PATH = "events_calendar.output@1", "events_file", "llm/events.json"


class Options:
    def __init__(self, bundle_dir: pathlib.Path, as_of: dt.date, horizon_days: int = 365):
        self.bundle_dir, self.as_of, self.horizon_days = bundle_dir, as_of, horizon_days


def _invalid(missing):
    return ToolResult.refused("INVALID_INPUT", missing)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_input(inp):
    """Options, or the refusal (INVALID_INPUT) when the input does not conform to schemas/events_calendar.input@1.json."""
    if not isinstance(inp, dict):
        return _invalid([("input", "must be a JSON object")])
    bad = [(k, "unknown field") for k in sorted(inp) if k not in ("bundle_dir", "as_of", "horizon_days")]
    bundle_dir = None
    b = inp.get("bundle_dir")
    if not isinstance(b, str) or not b:
        bad.append(("bundle_dir", "required: path of the run's bundle folder"))
    else:
        bundle_dir = pathlib.Path(b)
        if not bundle_dir.is_dir():
            bad.append(("bundle_dir", "not a folder"))
    a = inp.get("as_of")
    as_of = parse_iso_date(a) if isinstance(a, str) else None
    if as_of is None:
        bad.append(("as_of", "required: data date as YYYY-MM-DD"))
    horizon = 365
    if "horizon_days" in inp:
        h = inp["horizon_days"]
        if not _is_int(h) or h < 1 or h > 36500:
            bad.append(("horizon_days", "integer from 1 to 36500"))
        else:
            horizon = h
    if bad:
        return _invalid(bad)
    return Options(bundle_dir, as_of, horizon)


def _date_label(d: dt.date) -> str:  # dd/mm/yyyy, the page's label
    s = to_iso(d)
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"


def _raw_str(r: Row, col: str) -> str:
    """The cell text as csv.DictReader gives it to str(): absent column ⇒ "None"."""
    for k, v in r.raw:
        if k == col:
            return v
    return "None"


def _py_float(text: str):
    n = csv_number(trim(text))
    return None if n is None or n is INVALID else float(n)


def _strip_ticker(ev: str, ticker: str) -> str:
    """re.sub(rf"^\\s*{ticker}\\s*-\\s*", "", ev, flags=re.I) or ev (ASCII whitespace and case)."""
    if not ticker:
        return ev
    i = 0
    ws = " \t\n\v\f\r"
    while i < len(ev) and ev[i] in ws:
        i += 1
    if len(ev) - i < len(ticker) or ascii_lower(ev[i:i + len(ticker)]) != ascii_lower(ticker):
        return ev
    i += len(ticker)
    while i < len(ev) and ev[i] in ws:
        i += 1
    if i >= len(ev) or ev[i] != "-":
        return ev
    i += 1
    while i < len(ev) and ev[i] in ws:
        i += 1
    return ev[i:] if i < len(ev) else ev


def _insider_text(ev: str) -> bool:
    return ("insider" in ascii_lower(ev) or "giao dịch nội bộ" in ev or "Giao dịch nội bộ" in ev
            or "GIAO DỊCH NỘI BỘ" in ev)


def _key_date(r: Row):
    """The date an event is filed under: ex-date first, then the record, issue or payment date, then the publication
    date; share issues without ex- or issue date are undated (not scheduled)."""
    if r.ex_date:
        return r.ex_date, "ex_date"
    if r.file == "events.csv":
        if r.record_date:
            return r.record_date, "record_date"
        if r.public_date:
            return r.public_date, "public_date"
    elif r.file == "dividends.csv":
        if r.pay_date:
            return r.pay_date, "pay_date"
        if r.public_date:
            return r.public_date, "public_date"
    elif r.issue_date:
        return r.issue_date, "issue_date"
    return None


def _file_index(f: str) -> int:
    return EVENT_FILES.index(f) if f in EVENT_FILES else 3


def _issue_label(r: Row) -> str:
    return {"stock_dividend": "cổ tức bằng cổ phiếu", "bonus_shares": "cổ phiếu thưởng", "split": "chia tách cổ phiếu",
            "rights_issue": "quyền mua cổ phiếu", "esop": "cổ phiếu ESOP", "private_placement": "phát hành riêng lẻ"}.get(
        r.type, f"phát hành cổ phiếu ({r.code if r.code is not None else '?'})")


def _issue_detail(r: Row) -> str:
    s = ""
    if is_number(r.ratio) and float(r.ratio) > 0:
        x = float(r.ratio)
        s += " tỷ lệ " + vn_percent(x * 100 if x <= 1 else x)
    if is_number(r.shares_planned) and float(r.shares_planned) > 0:
        s += " (" + vn_thousands(float(r.shares_planned)) + " CP)"
    return s


def _source_note(r: Row, as_of: dt.date) -> list:
    s = [f"GBQ FIIN {gbq_table(r.file)}, bundle {r.ref()}, chốt {_date_label(as_of)}"]
    if r.url and r.url.startswith("http"):
        s.append(r.url)
    return s


def _item(d, label, event, status, variable, sources, refs, kind) -> dict:
    return {"date": to_iso(d), "date_label": label, "event": event, "status": status, "variable": variable,
            "thesis": None, "sources": sources, "source": "gbq", "source_row_refs": refs, "kind": kind}


def _past_items(b: Bundle, as_of: dt.date, ticker: str, warnings: list) -> list:
    """Past events of the as_of year for page 17 card 2, exactly as E/tools/fullreport/facts/plan.py happened_code lists
    events.csv (absolute duplicates dropped, "<TICKER> - " removed, insider transactions counted on one line)."""
    ev = sorted((r for r in b.rows if r.file == "events.csv"), key=lambda r: _raw_str(r, "date"))
    today = to_iso(as_of)
    year = today[:4]
    seen, rows, insider_dates, insider_refs, undated = set(), [], [], [], 0
    for e in ev:
        d = _raw_str(e, "date")[:10]
        if not (d[:4] == year and d <= today):
            continue
        text = trim(e.title or "")
        k = (d, text, _raw_str(e, "exercise_ratio"), _raw_str(e, "value_per_share"))
        shown = _strip_ticker(text, ticker)
        if k in seen:
            continue
        seen.add(k)
        day = parse_iso_date(d)
        if day is None:
            undated += 1
            continue
        if _insider_text(shown):
            insider_dates.append(d)
            insider_refs.append(e.ref())
            continue
        r, v = _py_float(_raw_str(e, "exercise_ratio")), _py_float(_raw_str(e, "value_per_share"))
        extra = ""
        if v is not None and v != 0:
            extra = vn_thousands(v) + " đ/cp"
        elif r is not None and 0 < r < 1000:
            extra = "tỷ lệ " + vn_percent(r * 100 if r <= 1 else r)
        rows.append(_item(day, _date_label(day), shown + (f" ({extra})" if extra else ""), "đã xảy ra", None,
                          _source_note(e, as_of), [e.ref()], "past"))
    if insider_dates:
        a, z = insider_dates[0], insider_dates[-1]
        label = f"{a[8:10]}/{a[5:7]}–{z[8:10]}/{z[5:7]}"
        src = [f"GBQ FIIN CORPORATEACTION_EVENT, bundle events.csv ({len(insider_dates)} dòng), chốt {_date_label(as_of)}"]
        rows.append(_item(parse_iso_date(z), label, f"Giao dịch nội bộ: {len(insider_dates)} thông báo", "đã xảy ra", None,
                          src, insider_refs, "past_insider_group"))
        rows.sort(key=lambda x: x["date"])
    if undated:
        warnings.append(f"PAST_DATE_UNREADABLE: {undated} events.csv rows of the year have a publication date that is not "
                        "an ISO date; not listed as past")
    return rows


def _upcoming_items(b: Bundle, as_of: dt.date, end: dt.date) -> list:
    """Upcoming dated milestones the page does not already print from the bundle itself (plan.milestones prints
    dividends.csv ex_right_date and the first events.csv exright_date / record_date in the window): dividend payment
    dates, share-issue ex-dates without an events.csv stock-issue row on the same ex-date, share-issue issue dates."""
    iss_ex = {to_iso(r.ex_date) for r in b.rows
              if r.file == "events.csv" and r.type == "stock_issue" and r.ex_date and r.duplicate_of is None}

    def in_window(d):
        return d is not None and as_of < d <= end
    out = []
    for r in b.rows:
        if r.duplicate_of is not None:
            continue
        refs = [r.ref()]
        if r.file == "dividends.csv" and in_window(r.pay_date):
            ev = "Thanh toán cổ tức tiền"
            if is_number(r.value_per_share) and float(r.value_per_share) != 0:
                ev += " " + vn_thousands(float(r.value_per_share)) + " đ/cp"
            out.append(((r.pay_date, 1, r.row, 0), _item(r.pay_date, _date_label(r.pay_date), ev, "đã xác nhận",
                                                          "Cổ tức tiền", _source_note(r, as_of), refs, "pay_date")))
        if r.file != "share_issues.csv":
            continue
        if in_window(r.ex_date) and to_iso(r.ex_date) not in iss_ex:
            out.append(((r.ex_date, 2, r.row, 1), _item(r.ex_date, _date_label(r.ex_date),
                                                         "GDKHQ: " + _issue_label(r) + _issue_detail(r), "đã xác nhận",
                                                         "Số cổ phiếu lưu hành", _source_note(r, as_of), refs, "ex_date")))
        if in_window(r.issue_date):
            out.append(((r.issue_date, 2, r.row, 2), _item(r.issue_date, _date_label(r.issue_date),
                                                            "Phát hành: " + _issue_label(r) + _issue_detail(r),
                                                            "đã xác nhận", "Số cổ phiếu lưu hành", _source_note(r, as_of),
                                                            refs, "issue_date")))
    out.sort(key=lambda x: x[0])
    return [j for _, j in out if j["kind"] in D.UPCOMING_ITEM_KINDS]


def build_document(opt: Options, bundle: Bundle, ticker: str, warnings: list) -> dict:
    """The events file (schemas/events_calendar.output@1.json)."""
    start, end = minus_years(opt.as_of, 3), add_days(opt.as_of, opt.horizon_days)
    kept, outside = [], 0
    for r in bundle.rows:
        k = _key_date(r)
        inside = (start <= k[0] <= end) if k else (r.public_date is None or r.public_date >= start)
        if inside:
            kept.append((r, k))
        else:
            outside += 1
    kept.sort(key=lambda x: (x[1] is None, x[1][0] if x[1] else dt.date.min, _file_index(x[0].file), x[0].row))
    events, past, upcoming, undated, undated_status = [], 0, 0, 0, {}
    for r, k in kept:
        e = row_json(r)
        if not k:
            timing = "undated"
            undated += 1
            s = r.issue_status if r.issue_status is not None else "(blank)"
            undated_status[s] = undated_status.get(s, 0) + 1
        elif k[0] <= opt.as_of:
            timing = "past"
            past += 1
        else:
            timing = "upcoming"
            upcoming += 1
        e["date"] = to_iso(k[0]) if k else None
        e["date_basis"] = k[1] if k else None
        e["timing"] = timing
        e["cash_per_share"] = r.value_per_share if r.type == "cash_dividend" else None
        events.append(e)
    if undated:
        codes = ", ".join(f"{c} ×{n}" for c, n in sorted(undated_status.items()))
        warnings.append(f"UNDATED_SHARE_ISSUES: {undated} share_issues.csv rows have neither ex-date nor issue date "
                        f"(issue_status {codes}); listed as undated, not placed on the calendar; the share basis is ZT-04's")
    items = _past_items(bundle, opt.as_of, ticker, warnings) + _upcoming_items(bundle, opt.as_of, end)
    files = [{"file": f.name, "present": f.present, "sha256": f.sha256 if f.present else None, "rows": f.rows}
             for f in bundle.files]
    return {"schema": OUTPUT_SCHEMA, "tool": {"name": TOOL_NAME, "version": TOOL_VERSION}, "as_of": to_iso(opt.as_of),
            "horizon_days": opt.horizon_days, "window": {"start": to_iso(start), "end": to_iso(end)},
            "ticker": ticker or None, "items": items, "reviewed_by": None, "events": events,
            "counts": {"events": len(events), "past": past, "upcoming": upcoming, "undated": undated, "items": len(items),
                       "outside_window": outside, "null_date_sentinels": bundle.null_date_sentinels},
            "inputs_read": files, "warnings": list(warnings)}


def _read_ticker(bundle_dir: pathlib.Path, warnings: list) -> str:
    p = bundle_dir / "manifest.json"
    if p.is_file():
        try:
            m = parse_json_strict(p.read_bytes())
            if isinstance(m, dict) and isinstance(m.get("ticker"), str):
                return m["ticker"]
        except (OSError, ValueError):
            pass
    warnings.append('TICKER_UNKNOWN: manifest.json has no ticker; GBQ titles keep their "<TICKER> - " prefix')
    return ""


def run(inp, ctx) -> ToolResult:
    opt = parse_input(inp)
    if isinstance(opt, ToolResult):
        return opt
    if ctx.workdir is None:
        return ToolResult.failed("WORKDIR_MISSING", False, "the context has no staging folder")
    try:
        b = read_bundle(opt.bundle_dir)
    except ValueError as e:
        return _invalid([("bundle_dir", str(e))])
    warnings: list[str] = []
    if not any(f.present for f in b.files):
        if D.EVENTS_MISSING_RESULT == "refused":
            return ToolResult.refused("EVENTS_MISSING", [("bundle_dir", "the bundle has none of events.csv, dividends.csv, "
                                                                       "share_issues.csv")])
        warnings.append("EVENTS_MISSING: the bundle has none of events.csv, dividends.csv, share_issues.csv; "
                        "page 17 keeps its pending row")
    else:
        warnings += [f"FILE_MISSING: {f.name} is not in the bundle" for f in b.files if not f.present]
    warnings += b.warnings
    ticker = _read_ticker(opt.bundle_dir, warnings)
    doc = build_document(opt, b, ticker, warnings)
    data = canonical_bytes(doc)
    try:
        (pathlib.Path(ctx.workdir) / OUTPUT_PATH).parent.mkdir(parents=True, exist_ok=True)
        out = ctx.write_output(OUTPUT_NAME, OUTPUT_PATH, data, OUTPUT_SCHEMA)
    except OSError as e:
        return ToolResult.failed("OUTPUT_UNWRITABLE", False, str(e))
    n = doc["counts"]
    read = input_artifacts(inp)
    meta = {k: n[k] for k in ("events", "items", "past", "upcoming", "undated")}
    meta["read_artifacts"] = [{"name": a.name, "sha256": a.sha256} for a in read]   # Q10: the local CLI's input_hash covers
    meta["input_hash_with_reads"] = input_hash(inp, read)                           # the input JSON only
    return ToolResult(outputs=[out], warnings=warnings, meta=meta)


def input_artifacts(inp) -> list[ArtifactRef]:
    """The files the tool reads for a valid `inp` (name "bundle_dir/<file>", path, sha256), present ones only: what the
    harness adapter puts in ToolContext.inputs so input_hash covers the bundle bytes (CONVENTIONS §4)."""
    opt = parse_input(inp)
    if isinstance(opt, ToolResult):
        return []
    out = []
    for name in ("events.csv", "dividends.csv", "share_issues.csv", "manifest.json"):
        p = opt.bundle_dir / name
        if p.is_file():
            out.append(ArtifactRef(f"bundle_dir/{name}", p, sha256_file(p)))
    return out
