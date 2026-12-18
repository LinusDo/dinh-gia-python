"""ZT-04 share_basis (tool-specs/ZT-04-share-basis/SPEC.md): finds the share-count events pending between the bundle's
reported share count and as_of + validity_days, and states the share basis every per-share value must use.
With a pending event and no `confirmation` the basis is pending_confirmation and the result is refused BASIS_UNCONFIRMED;
{RUN}/share_basis.json is still written with the evidence, the candidates and what the analyst gate must confirm. One
exception (decisions.AUTO_BASIS_WHEN_SINGLE_COUNT, owner 17/11/2026): when only one share count is possible (pre = post, no
pending stock event past its ex-date) the tool uses it, basis pre, confirmation by auto:single_count, status ok, warning
BASIS_AUTO_SINGLE_COUNT. Deterministic, reads only the bundle, no model.
Port of the C++ tool (same bytes; the C++ tool does not have the single-count rule yet).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
import pathlib

from ...core import ArtifactRef, ToolResult, canonical_bytes, input_hash, sha256_file, sha256_hex
from . import decisions as D
from ..zt03_events_calendar.bundle import (INVALID, Row, add_days, ascii_upper, csv_number, is_number, parse_iso_date,
                                           parse_json_strict, read_bundle, to_iso, trim, vn_thousands)

TOOL_NAME, TOOL_VERSION = "share_basis", "1.0.0"
OUTPUT_SCHEMA, OUTPUT_NAME, OUTPUT_PATH = "share_basis.output@1", "share_basis_file", "share_basis.json"
_PRO_RATA = ("stock_dividend", "bonus_shares", "split", "rights_issue", "stock_issue")


@dataclasses.dataclass
class Confirmation:
    basis: str                                           # pre | post
    by: str                                              # who confirmed (identifier given by the gate)
    at: str                                              # when (ISO date or date-time)


@dataclasses.dataclass
class Options:
    bundle_dir: pathlib.Path
    as_of: dt.date
    validity_days: int = D.DEFAULT_VALIDITY_DAYS
    confirmation: Confirmation | None = None


def _invalid(missing):
    return ToolResult.refused("INVALID_INPUT", missing)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _iso(d):
    return to_iso(d) if d else None


def as_count(v, from_text: bool = False):
    """A positive whole share count from a JSON number or numeric text; None otherwise. A JSON integer above 9e18 is
    refused (native/core keeps non-negative JSON integers unsigned); one read from text is not (int64 there)."""
    if _is_int(v):
        if not from_text and v > 9_000_000_000_000_000_000:
            return None
        return v if v > 0 else None
    if isinstance(v, float):
        if math.isfinite(v) and 0 < v < 9e18 and math.floor(v) == v:
            return int(v)
        return None
    if isinstance(v, str):
        n = csv_number(v)
        if n is not None and n is not INVALID:
            return as_count(n, from_text=True)
    return None


def _as_double(v):
    return float(v) if is_number(v) else None


def _pro_rata(t: str) -> bool:
    return t in _PRO_RATA


def _zero_price(t: str) -> bool:
    return t != "rights_issue" and _pro_rata(t)


def _with_sep(n: int) -> str:
    return vn_thousands(float(n))


@dataclasses.dataclass
class _Pending:
    """A pending share-count event, built from a share_issues.csv row or an unmatched events.csv stock-issue row."""
    row: Row
    refs: list
    ex_date: dt.date | None
    record_date: dt.date | None
    ex_date_source: str
    flags: list

    def effect(self):
        return self.ex_date if self.ex_date else self.row.issue_date


def parse_input(inp):
    """Options, or the refusal (INVALID_INPUT) when the input does not conform to schemas/share_basis.input@1.json."""
    if not isinstance(inp, dict):
        return _invalid([("input", "must be a JSON object")])
    bad = [(k, "unknown field") for k in sorted(inp) if k not in ("bundle_dir", "as_of", "validity_days", "confirmation")]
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
    validity = D.DEFAULT_VALIDITY_DAYS
    if "validity_days" in inp:
        v = inp["validity_days"]
        if not _is_int(v) or v < 1 or v > 3650:
            bad.append(("validity_days", "integer from 1 to 3650"))
        else:
            validity = v
    conf = None
    if inp.get("confirmation") is not None:
        c = inp["confirmation"]
        if not isinstance(c, dict):
            bad.append(("confirmation", "object {basis: pre|post, by, at}"))
        else:
            bad += [(f"confirmation.{k}", "unknown field") for k in sorted(c) if k not in ("basis", "by", "at")]

            def text(k):
                return c[k] if isinstance(c.get(k), str) else ""
            conf = Confirmation(text("basis"), text("by"), text("at"))
            if conf.basis not in ("pre", "post"):
                bad.append(("confirmation.basis", "pre or post"))
            if not conf.by:
                bad.append(("confirmation.by", "required: who confirmed"))
            if len(conf.at) < 10 or parse_iso_date(conf.at[:10]) is None or (len(conf.at) > 10 and conf.at[10] not in "T "):
                bad.append(("confirmation.at", "required: ISO date or date-time"))
    if bad:
        return _invalid(bad)
    return Options(bundle_dir, as_of, validity, conf)


def post_value(pre: float, events: list):
    """A value per share on the pre-event basis restated on the post-event basis through the `events` of share_basis.json
    in order: v <- (v x shares_before + issue_price x new_shares) / shares_after (v / factor for a stock dividend, bonus or
    split; the engine's TERP form for a rights issue). None when an event lacks a count or a price. No rounding."""
    v = float(pre)
    for e in events:
        before, added, after = _as_double(e.get("shares_before")), _as_double(e.get("new_shares")), _as_double(e.get("shares_after"))
        price = _as_double(e.get("issue_price"))
        if price is None and _zero_price(e.get("type", "")):
            price = 0.0
        if before is None or added is None or after is None or price is None or after <= 0:
            return None
        v = (v * before + price * added) / after
    return v if D.POST_VALUE_DECIMALS is None else round(v, D.POST_VALUE_DECIMALS)


def run(inp, ctx) -> ToolResult:
    opt = parse_input(inp)
    if isinstance(opt, ToolResult):
        return opt
    if ctx.workdir is None:
        return ToolResult.failed("WORKDIR_MISSING", False, "the context has no staging folder")
    warnings: list[str] = []

    # ---------------------------------------------------------------- reported share count and its sources
    snap_path = opt.bundle_dir / "market_snapshot.json"
    if not snap_path.is_file():
        return _invalid([("bundle_dir/market_snapshot.json", "missing: the bundle gives no reported share count")])
    try:
        snap = parse_json_strict(snap_path.read_bytes())
    except ValueError as e:
        return _invalid([("bundle_dir/market_snapshot.json", str(e))])
    n0 = as_count(snap.get("shares_outstanding")) if isinstance(snap, dict) else None
    if n0 is None:
        return _invalid([("market_snapshot.json:shares_outstanding", "missing or not a positive whole number")])

    def date_of(k):
        return parse_iso_date(snap[k]) if isinstance(snap.get(k), str) else None
    price_date = date_of("price_date")
    if price_date is None:
        price_date = opt.as_of
        warnings.append("PRICE_DATE_MISSING: market_snapshot.json has no price_date; as_of used (engine rule)")
    count_date = date_of("ratio_date")
    count_dated = count_date is not None
    if count_date is None:
        count_date = price_date
        warnings.append("COUNT_DATE_MISSING: market_snapshot.json has no ratio_date; the share count is taken as of the "
                        "price date")
    sources = [("market_snapshot.json shares_outstanding", "outstanding", n0, to_iso(count_date))]
    v = as_count(snap.get("listed_shares"))
    if v is not None:
        sources.append(("market_snapshot.json listed_shares", "listed", v, to_iso(count_date)))
    own_path = opt.bundle_dir / "ownership.json"
    if own_path.is_file():
        try:
            own = parse_json_strict(own_path.read_bytes())
            if isinstance(own, dict) and isinstance(own.get("share_basis"), list) and own["share_basis"]:
                sb = own["share_basis"][0]
                if not isinstance(sb, dict):
                    raise ValueError("share_basis[0] is not an object")
                for key, name, measure in (("outstanding_shares", "ownership.json share_basis[0].outstanding_shares", "outstanding"),
                                           ("listed_shares", "ownership.json share_basis[0].listed_shares", "listed")):
                    x = as_count(sb.get(key))
                    if x is not None:
                        sources.append((name, measure, x, None))
            if isinstance(own, dict) and isinstance(own.get("gbq"), dict) and isinstance(own["gbq"].get("organization"), dict):
                org = own["gbq"]["organization"]
                for key, name, measure in (("outstanding_shares", "ownership.json gbq.organization.outstanding_shares", "outstanding"),
                                           ("issue_shares", "ownership.json gbq.organization.issue_shares", "listed")):
                    x = as_count(org.get(key))
                    if x is not None:
                        sources.append((name, measure, x, None))
        except (OSError, ValueError):
            warnings.append("OWNERSHIP_UNREADABLE: ownership.json cannot be parsed; its share counts are not cross-checked")
    conflicts, listed0, listed_mismatch = [], None, False
    for name, measure, value, _ in sources:
        if measure == "outstanding" and math.fabs(value - n0) > D.SHARE_COUNT_TOLERANCE:
            conflicts.append(("shares_outstanding", f"{sources[0][0]} {_with_sep(n0)} vs {name} {_with_sep(value)}"))
        if measure == "listed":
            if listed0 is not None and listed0 != value:
                listed_mismatch = True
            if listed0 is None:
                listed0 = value
    if conflicts:
        return ToolResult.refused("SHARE_COUNT_CONFLICT", conflicts)
    if listed_mismatch:
        warnings.append("LISTED_COUNT_MISMATCH: the bundle's listed-share counts differ (not used for shares_used)")

    # ---------------------------------------------------------------- share-count events
    try:
        b = read_bundle(opt.bundle_dir, ("events.csv", "share_issues.csv"))
    except ValueError as e:
        return _invalid([("bundle_dir", str(e))])
    if not b.file("share_issues.csv").present:
        if D.MISSING_SHARE_ISSUES_REFUSES:
            return _invalid([("bundle_dir/share_issues.csv", "missing: pending share-count events cannot be ruled out")])
        warnings.append("SHARE_ISSUES_MISSING: share_issues.csv absent; pending share-count events cannot be ruled out, "
                        "only events.csv stock issues are read")
    if not b.file("events.csv").present:
        warnings.append("EVENTS_CSV_MISSING: events.csv absent; stock issues known only from share_issues.csv")
    warnings += [w for w in b.warnings if "share_issues.csv" in w or "events.csv" in w]
    window_end = add_days(opt.as_of, opt.validity_days)
    pending: list[_Pending] = []
    excluded: list[tuple[Row, str]] = []
    status_unconfirmed: list[Row] = []
    for r in b.rows:
        if r.file != "share_issues.csv":
            continue
        if r.duplicate_of is not None:
            excluded.append((r, f"duplicate of share_issues.csv#{r.duplicate_of} (identical row)"))
            continue
        if r.issue_date and r.issue_date <= count_date:
            excluded.append((r, f"issued {to_iso(r.issue_date)}, on or before the share count date {to_iso(count_date)}: "
                                "in the reported count"))
            continue
        st = ascii_upper(trim(r.issue_status or ""))
        if st not in D.PENDING_STATUS:
            excluded.append((r, f"issue_status {st}: not counted as pending (the engine counts P or blank); "
                                "meaning of the code unconfirmed"))
            status_unconfirmed.append(r)
            continue
        p = _Pending(r, [r.ref()], r.ex_date, None, r.ref() if r.ex_date else "", [])
        eff = p.effect()
        if eff and eff > window_end:
            excluded.append((r, f"effective {to_iso(eff)}, after as_of + validity_days ({to_iso(window_end)})"))
            continue
        pending.append(p)
    # events.csv stock-issue rows: the ex-/record date of a share_issues.csv row that lacks it, or an issue of their own
    used_share_rows: set[int] = set()
    for e in b.rows:
        if e.file != "events.csv" or e.type != "stock_issue" or e.duplicate_of is not None or not e.ex_date:
            continue
        er = _as_double(e.ratio)
        match, best = None, 15
        for s in b.rows:
            if s.file != "share_issues.csv" or s.duplicate_of is not None or not _pro_rata(s.type) or s.row in used_share_rows:
                continue
            sr = _as_double(s.ratio)
            if er is None or sr is None or math.fabs(er - sr) > 1e-9:
                continue
            if s.ex_date:
                if s.ex_date == e.ex_date:
                    match = s
                    break
            elif s.public_date and e.public_date:
                d = math.fabs((e.public_date - s.public_date).days)
                if d < best:
                    best, match = d, s
        if match is not None:
            used_share_rows.add(match.row)
            for p in pending:
                if p.row is not match:
                    continue
                p.refs.append(e.ref())
                if not p.ex_date:
                    p.ex_date, p.ex_date_source = e.ex_date, e.ref()
                elif p.ex_date != e.ex_date:
                    warnings.append(f"EX_DATE_CONFLICT: {match.ref()} and {e.ref()} give different ex-dates")
                if not p.record_date:
                    p.record_date = e.record_date
            continue
        if count_date < e.ex_date <= window_end:
            pending.append(_Pending(e, [e.ref()], e.ex_date, e.record_date, e.ref(), ["volume_unknown"]))
        else:
            excluded.append((e, f"events.csv stock issue with ex-date {to_iso(e.ex_date)}"
                                + (", on or before the share count date" if e.ex_date <= count_date else ", after the window")
                                + "; no share_issues.csv row"))

    # ---------------------------------------------------------------- pro-rata events in order, counts and factors
    basis_events = [p for p in pending if _pro_rata(p.row.type)]
    dilution = [p for p in pending if not _pro_rata(p.row.type)]

    def order(p: _Pending):
        return (p.ex_date is None, p.ex_date or dt.date.min, p.row.public_date or dt.date.min, p.row.file, p.row.row)
    basis_events.sort(key=order)
    dilution.sort(key=order)
    events, before, post_known, mismatch = [], n0, True, []
    for p in basis_events:
        r = p.row
        added = as_count(r.shares_planned, True) if r.file == "share_issues.csv" else None
        ratio = _as_double(r.ratio)
        after, factor, fbasis = None, None, None
        if before is not None and added is not None:
            after = before + added
            factor = float(after) / float(before)
            fbasis = "counts"
            if ratio is not None and r.type != "split" and math.fabs(factor - (1 + ratio)) > 0.01 * (1 + ratio):
                p.flags.append("factor_mismatch")
                mismatch.append(r.ref())
        else:
            if added is None and "volume_unknown" not in p.flags:
                p.flags.append("volume_unknown")
            if ratio is not None and r.type not in ("split", "rights_issue"):
                factor, fbasis = 1 + ratio, "ratio"
            post_known = False
        if not p.ex_date:
            p.flags.append("ex_date_unknown")
        elif p.ex_date <= price_date:
            p.flags.append("ex_passed")
        events.append({"type": r.type, "method": r.code, "issue_status": r.issue_status, "public_date": _iso(r.public_date),
                       "ex_date": _iso(p.ex_date), "ex_date_source": p.ex_date_source or None,
                       "record_date": _iso(p.record_date), "issue_date": _iso(r.issue_date), "ratio": r.ratio,
                       "new_shares": added,
                       "issue_price": 0 if (r.issue_price is None and _zero_price(r.type)) else r.issue_price,
                       "shares_before": before, "shares_after": after, "factor": factor, "factor_basis": fbasis,
                       "source_row_ref": r.ref(), "source_row_refs": list(p.refs), "flags": list(p.flags)})
        before = after
    dil, dil_shares = [], 0
    for p in dilution:
        r = p.row
        added = as_count(r.shares_planned, True)
        if added is not None:
            dil_shares += added
        dil.append({"type": r.type, "method": r.code, "issue_status": r.issue_status, "public_date": _iso(r.public_date),
                    "ex_date": _iso(r.ex_date), "issue_date": _iso(r.issue_date), "effect_date": _iso(p.effect()),
                    "ratio": r.ratio, "new_shares": added, "issue_price": r.issue_price, "in_shares_used": False,
                    "source_row_ref": r.ref()})
    excl = [{"source_row_ref": r.ref(), "type": r.type, "method": r.code, "issue_status": r.issue_status, "reason": why}
            for r, why in excluded]
    if status_unconfirmed:
        warnings.append(f"STATUS_UNCONFIRMED: {len(status_unconfirmed)} share_issues.csv rows not in the reported count are "
                        f"not counted because of issue_status ({', '.join(r.ref() for r in status_unconfirmed)}); the "
                        "meaning of the codes is an open owner decision")
    if mismatch:
        warnings.append(f"FACTOR_MISMATCH: count factor and 1 + ratio differ by more than 1 % ({mismatch[0]})")
    if dilution:
        warnings.append(f"DILUTION_PENDING: {len(dilution)} pending ESOP / placement issues are in neither the pre nor the "
                        "post count")

    # ---------------------------------------------------------------- basis, validity, what the gate confirms
    is_pending = bool(basis_events or dilution)
    post_shares = n0                                     # no pro-rata event: the post count is the reported count
    if basis_events:
        post_shares = before if post_known else None
    if D.POST_INCLUDES_DILUTION and post_shares is not None and dilution:
        counts = [as_count(p.row.shares_planned, True) for p in dilution]
        post_shares = post_shares + sum(counts) if all(c is not None for c in counts) else None
    valid_until, valid_basis = window_end, "as_of + validity_days"
    for p in pending:
        eff = p.ex_date if _pro_rata(p.row.type) else p.effect()
        if eff and eff > opt.as_of and (eff < valid_until or (eff == valid_until and valid_basis == "as_of + validity_days")):
            valid_until = eff
            valid_basis = ("ex_date" if _pro_rata(p.row.type) else "effect date") + " of " + p.row.ref()
    if any((not p.ex_date) if _pro_rata(p.row.type) else (not p.effect()) for p in pending):
        valid_basis += "; pending events without a date in the bundle cannot bound it"
        if D.UNDATED_EVENT_SHORTENS_VALIDITY and any(_pro_rata(p.row.type) and not p.ex_date for p in pending):
            valid_until, valid_basis = opt.as_of, "as_of: a pending stock event has no ex-date in the bundle"

    review = []
    if is_pending:
        review.append({"id": "basis", "kind": "choose_basis",
                       "question": "Share basis of every per-share value (price, value, EPS, BVPS, dividend): pre = "
                                   f"{_with_sep(n0)} shares reported, post = "
                                   f"{_with_sep(post_shares) if post_shares is not None else 'unknown'} shares after the "
                                   "events listed",
                       "refs": []})
        for p in basis_events:
            ref = p.row.ref()
            for f in p.flags:
                q = {"ex_date_unknown": f"The bundle gives no ex-date for {ref} ({p.row.type}): valid_until cannot use it",
                     "ex_passed": f"Ex-date of {ref} is on or before the price date, the new shares are not in the reported "
                                  "count: price is ex-right, count is not",
                     "volume_unknown": f"No share_issues.csv volume for {ref}: the post count is unknown",
                     "factor_mismatch": f"Count factor and 1 + ratio of {ref} differ by more than 1 %"}.get(f)
                if q:
                    review.append({"id": f"{f}:{ref}", "kind": f, "question": q, "refs": list(p.refs)})
        for p in dilution:
            added = as_count(p.row.shares_planned, True)
            review.append({"id": f"dilution_pending:{p.row.ref()}", "kind": "dilution_pending",
                           "question": f"Pending {p.row.type} of {_with_sep(added) if added is not None else '?'} new shares "
                                       f"({p.row.ref()}, issue_status "
                                       f"{p.row.issue_status if p.row.issue_status is not None else 'blank'}) is in neither "
                                       "the pre nor the post count",
                           "refs": [p.row.ref()]})
        for r in status_unconfirmed:
            review.append({"id": f"status_unconfirmed:{r.ref()}", "kind": "status_unconfirmed",
                           "question": f"{r.ref()} ({r.type}, issue_status {r.issue_status or ''}) is not in the reported "
                                       "count and not counted as pending: confirm it is not pending",
                           "refs": [r.ref()]})
    basis, reason, shares_used, confirmation = D.BASIS_WHEN_NOTHING_PENDING, "no pending share-count event in the window: the reported count", n0, None
    known = {n0} | ({post_shares} if post_shares is not None else set())
    single_count = len(known) == 1 and not any("ex_passed" in p.flags for p in basis_events)
    if is_pending:
        if opt.confirmation is None and D.AUTO_BASIS_WHEN_SINGLE_COUNT and single_count:
            # Q3a (owner 17/11/2026): only one usable share count, so the tool uses it without waiting for the gate
            basis, shares_used = "pre", n0
            reason = ("only one share count is possible (pre = post, no pending stock event past its ex-date): the reported "
                      "count is used automatically (owner decision 17/11/2026), no confirmation needed")
            confirmation = {"basis": "pre", "by": D.AUTO_CONFIRMED_BY, "at": to_iso(opt.as_of)}
            what = ", ".join(f"{p.row.ref()} {p.row.type}" for p in basis_events + dilution)
            warnings.append(f"BASIS_AUTO_SINGLE_COUNT: tự dùng số cổ phiếu {_with_sep(n0)} (cơ sở pre) vì chỉ có một số "
                            f"khả dĩ; các sự kiện đang chờ ({what}) không đổi số này")
        elif opt.confirmation is None:
            basis, reason, shares_used = "pending_confirmation", "pending share-count event: the analyst gate confirms the basis", None
        else:
            c = opt.confirmation
            if c.basis == "post" and post_shares is None:
                return _invalid([("confirmation.basis", "post needs the post-event share count, which the bundle does not give")])
            basis, reason = c.basis, "confirmed by the analyst gate"
            shares_used = n0 if c.basis == "pre" else post_shares
            confirmation = {"basis": c.basis, "by": c.by, "at": c.at}
    elif opt.confirmation is not None:
        warnings.append("CONFIRMATION_UNUSED: a confirmation was given but no share-count event is pending")
    digest_src = {"events": events, "dilution": dil, "shares_reported": n0}
    files = []
    for name in ("market_snapshot.json", "ownership.json", "events.csv", "share_issues.csv"):
        p = opt.bundle_dir / name
        present = p.is_file()
        files.append({"file": name, "present": present, "sha256": sha256_file(p) if present else None})
    doc = {
        "schema": OUTPUT_SCHEMA, "tool": {"name": TOOL_NAME, "version": TOOL_VERSION}, "as_of": to_iso(opt.as_of),
        "validity_days": opt.validity_days,
        "dates": {"price_date": to_iso(price_date), "count_date": to_iso(count_date), "count_date_given": count_dated,
                  "window_end": to_iso(window_end)},
        "shares_reported": {"value": n0, "source": "market_snapshot.json shares_outstanding (GBQ RATIO_TTM_DAILY RTD3)",
                            "date": to_iso(count_date)},
        "share_count_sources": [{"source": s, "measure": m, "value": x, "date": d} for s, m, x, d in sources],
        "events": events, "dilution": dil, "excluded": excl, "basis": basis, "basis_reason": reason,
        "shares_used": shares_used, "valid_until": to_iso(valid_until), "valid_until_basis": valid_basis,
        "candidates": {"pre": {"shares": n0, "meaning": "reported count, before every event listed"},
                       "post": {"shares": post_shares,
                                "meaning": "after the events listed (factors applied in order); dilution "
                                           + ("included" if D.POST_INCLUDES_DILUTION else "not included")}},
        "proposal": {"basis": D.DEFAULT_BASIS_IF_NO_ANSWER, "status": "proposal: owner decision pending (ZT-04 README, default basis when the analyst "
                                               "does not answer before the deadline)",
                     "valid_until": to_iso(valid_until)} if is_pending else None,
        "review": review, "confirmation": confirmation, "dilution_shares": dil_shares,
        "conversion": {"rule": "value_post = (value_pre x shares_before + issue_price x new_shares) / shares_after, event by "
                               "event in order; stock dividend, bonus, split: value_pre / factor; rights: TERP form "
                               "(E/tools/modelkit/contract.py terp)",
                       "estimate": "the engine's post_split_estimate (E/tools/modelkit/contract.py) stays an estimate with "
                                   "its formula; it divides by the model's share count, not by shares_used"},
        "events_digest": sha256_hex(canonical_bytes(digest_src)), "inputs_read": files, "warnings": list(warnings)}
    data = canonical_bytes(doc)
    try:
        out = ctx.write_output(OUTPUT_NAME, OUTPUT_PATH, data, OUTPUT_SCHEMA)
    except OSError as e:
        return ToolResult.failed("OUTPUT_UNWRITABLE", False, str(e))
    if basis == "pending_confirmation" and D.UNCONFIRMED_RESULT == "refused":
        what = "; ".join(f"{p.row.ref()} {p.row.type}" for p in basis_events + dilution)
        r = ToolResult.refused("BASIS_UNCONFIRMED", [("confirmation", f"pending share-count events ({what}): confirm basis "
                                                                      "pre or post (share_basis.json: candidates, review)")])
    else:
        r = ToolResult()
    r.outputs = [out]
    r.warnings = warnings
    read = input_artifacts(inp)
    r.meta = {"basis": basis, "events": len(events), "dilution": len(dil), "excluded": len(excl), "review": len(review),
              "read_artifacts": [{"name": a.name, "sha256": a.sha256} for a in read],     # Q10: the local CLI's input_hash
              "input_hash_with_reads": input_hash(inp, read)}                              # covers the input JSON only
    return r


def input_artifacts(inp) -> list[ArtifactRef]:
    """The files the tool reads for a valid `inp` (name "bundle_dir/<file>", path, sha256), present ones only."""
    opt = parse_input(inp)
    if isinstance(opt, ToolResult):
        return []
    out = []
    for name in ("events.csv", "market_snapshot.json", "ownership.json", "share_issues.csv"):
        p = opt.bundle_dir / name
        if p.is_file():
            out.append(ArtifactRef(f"bundle_dir/{name}", p, sha256_file(p)))
    return out
