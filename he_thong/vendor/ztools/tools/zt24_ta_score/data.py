"""ZT-24 data: the price and index series of ONE source, validated.

One data source only (owner decision 10/11; K-ta_score-1): a series named in `extra_history` (a full snapshot of the department's single
source, made by the data step) is read from that file ALONE; a series not named there is read from the bundle ALONE. The two are never
stitched or compared. The bundle's `manifest.json` is always read: it gives the ticker, the data date and what the volume is.
`extra_history` is an object naming the files, or a folder holding them under the bundle's file names (K-ta_score-27).

Rules (document section 14, CLAUDE.md rule 3; PROVISIONAL readings are K-ta_score-1, -2, -4, -22, -23):
- rows at the start of the price file that hold no close, high or low at all (the source has no OHLC that far back) are not sessions of
  the series: they are skipped and counted (warning ROWS_WITHOUT_OHLC_SKIPPED); a row without them after the first usable row is refused;
- at least `data.min_sessions` (205) sessions up to the evaluation date, at most `data.max_sessions` (750) used (the newest); fewer ->
  refused INSUFFICIENT_HISTORY naming the count;
- no row after the evaluation date is read into a series;
- a row of the used window with a missing or invalid close, high or low, a high below the low, or a close outside [low, high] -> refused
  PRICE_ROWS_INVALID naming the rows; nothing is invented. `open` is not used by any rule (it is only reported in the last sessions
  of section 13, null where the file has none). `volume` must be valid for the last max(volume long average, net-volume window, the
  sessions of the section 13 comparison) sessions, older volumes are not read;
- the index is optional: without it the relative-strength vote is 0 with a warning;
- when the file has a `close_raw` column, the adjusted close of the evaluated session is compared with it: a difference means the series
  is adjusted for an event dated after that session (warning ADJUSTED_CLOSE_NOT_RAW; reported, never corrected).
"""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
import math
import pathlib
import re

from .common import Failed, Refused, fx

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PRICE_FIELDS = ("open", "high", "low", "close", "volume", "close_raw")


@dataclasses.dataclass
class Series:
    dates: list
    open: list
    high: list
    low: list
    close: list
    volume: list

    def __len__(self):
        return len(self.dates)


@dataclasses.dataclass
class Loaded:
    ticker: str
    as_of: str
    as_of_requested: str
    series: Series
    sessions_available: int                      # sessions up to the evaluation date, before the 750 cut
    index: dict | None                           # date -> index close (None: invalid), None when there is no index file
    volume_basis: str
    warnings: list                               # [(code, detail)]
    reads: list                                  # [{"name", "sha256"}]
    source: dict                                 # {"prices": "bundle" | "extra_history", "index": "bundle" | "extra_history" | None}
    rows_skipped: int                            # rows before the first one that holds a close, high or low
    price_scale: dict | None                     # adjusted close against the traded close at the evaluated session, when the file has both


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read(path: pathlib.Path, label: str) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise Refused("BUNDLE_INVALID", [(label, "file not found")])
    except IsADirectoryError:
        raise Refused("BUNDLE_INVALID", [(label, "is a folder")])
    except OSError as e:
        raise Failed("IO_TRANSIENT", True, f"{label}: {type(e).__name__}")


def _number(s):
    """float or None (blank, not a number, not finite)."""
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_rows(raw: bytes, label: str, fields: tuple) -> list[dict]:
    """[{"date", "line", field: float | None ...}] in file order. Header must hold `date` and every name of `fields` that is required
    (the caller checks which); rows with a malformed date are refused."""
    text = raw.decode("utf-8-sig", errors="replace")
    rd = csv.DictReader(io.StringIO(text))
    names = rd.fieldnames or []
    if "date" not in names:
        raise Refused("BUNDLE_INVALID", [(label, "no `date` column")])
    out, bad = [], []
    for n, row in enumerate(rd, start=2):
        d = (row.get("date") or "").strip()
        if not DATE.match(d):
            bad.append((f"{label} line {n}", f"date {d!r} is not YYYY-MM-DD"))
            continue
        out.append({"date": d, "line": n, **{f: _number(row.get(f)) for f in fields if f in names}, "_names": names})
    if bad:
        raise Refused("PRICE_ROWS_INVALID", bad[:20])
    dates = [r["date"] for r in out]
    for i in range(1, len(dates)):
        if dates[i] <= dates[i - 1]:
            raise Refused("PRICE_ROWS_INVALID", [(f"{label} line {out[i]['line']}", f"date {dates[i]} is not after {dates[i - 1]} (dates must be strictly increasing)")])
    return out


EXTRA_FILES = {"prices_daily": "prices_daily.csv", "index_daily": "index_daily.csv"}


def extra_series(extra_history) -> dict:
    """extra_history as given -> {series: path} of the series it names (K-ta_score-27, B6). Two forms, one meaning:
    - an object {"prices_daily": path, "index_daily": path} names each file (the form of 1.0.0, still accepted);
    - a folder (a string), as ZT-25 and ZT-26 take it: `prices_daily.csv` of the folder is the price series and must be there
      (refused BUNDLE_INVALID naming it otherwise); `index_daily.csv` is the index series when the folder holds it, else the index is
      the bundle's (as with an object that names no index_daily). Other files of the folder are not read by this tool.
    A folder that does not exist is refused BUNDLE_INVALID (`extra_history`)."""
    if not extra_history:
        return {}
    if isinstance(extra_history, str):
        folder = pathlib.Path(extra_history)
        if not folder.is_dir():
            raise Refused("BUNDLE_INVALID", [("extra_history", "not a folder")])
        price = folder / EXTRA_FILES["prices_daily"]
        if not price.is_file():
            raise Refused("BUNDLE_INVALID", [("extra_history.prices_daily", f"{EXTRA_FILES['prices_daily']} is not in the extra_history folder: "
                                                                          "the price series is read from it alone")])
        out = {"prices_daily": str(price)}
        if (folder / EXTRA_FILES["index_daily"]).is_file():
            out["index_daily"] = str(folder / EXTRA_FILES["index_daily"])
        return out
    return {k: v for k, v in extra_history.items() if k in EXTRA_FILES and v}


def load(bundle_dir, ticker: str, reference_date, as_of, extra_history: dict | str | None, rules: dict) -> Loaded:
    d = rules["data"]
    bdir = pathlib.Path(bundle_dir)
    reads, warnings = [], []
    # --- manifest: identity and data date
    mraw = _read(bdir / "manifest.json", "manifest.json")
    reads.append({"name": "bundle:manifest.json", "sha256": _sha(mraw)})
    try:
        man = json.loads(mraw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused("BUNDLE_INVALID", [("manifest.json", "not JSON")])
    if not isinstance(man, dict):
        raise Refused("BUNDLE_INVALID", [("manifest.json", "not a JSON object")])
    if man.get("ticker") != ticker:
        raise Refused("TICKER_MISMATCH", [("ticker", f"the manifest names {man.get('ticker')!r}")])
    # --- prices: ONE source (the file named in extra_history alone, else the bundle's file alone)
    eh = extra_series(extra_history)
    source = {"prices": "extra_history" if eh.get("prices_daily") else "bundle", "index": None}
    if eh.get("prices_daily"):
        plabel = "extra_history.prices_daily"
        praw = _read(pathlib.Path(eh["prices_daily"]), plabel)
        reads.append({"name": "extra:prices_daily", "sha256": _sha(praw)})
    else:
        plabel = "prices_daily.csv"
        praw = _read(bdir / "prices_daily.csv", plabel)
        reads.append({"name": "bundle:prices_daily.csv", "sha256": _sha(praw)})
    rows = parse_rows(praw, plabel, PRICE_FIELDS)
    names = rows[0]["_names"] if rows else []
    missing_cols = [c for c in ("high", "low", "close", "volume") if c not in names]
    if missing_cols:
        raise Refused("BUNDLE_INVALID", [(plabel, f"no `{c}` column") for c in missing_cols])
    # rows before the first one that holds a close, high or low are not sessions of the series (K-ta_score-22)
    first = next((k for k, r in enumerate(rows) if any(r.get(f) is not None for f in ("close", "high", "low"))), len(rows))
    rows_skipped = first
    rows = rows[first:]
    if rows_skipped and rows:
        warnings.append(("ROWS_WITHOUT_OHLC_SKIPPED", f"{rows_skipped} row(s) of {plabel} before {rows[0]['date']} hold no close, high or low: "
                                                      "they are not sessions of the series and are not counted"))
    # --- evaluation date
    requested = as_of or reference_date or (man.get("today") if isinstance(man.get("today"), str) else None) or (rows[-1]["date"] if rows else None)
    if not requested or not DATE.match(requested):
        raise Refused("BUNDLE_INVALID", [("manifest.json", "no usable `today` and no reference_date / as_of given")])
    upto = [r for r in rows if r["date"] <= requested]
    if not upto:
        raise Refused("NO_SESSION", [("as_of", f"no session on or before {requested}")])
    as_of_eff = upto[-1]["date"]
    if as_of_eff != requested:
        warnings.append(("AS_OF_ADJUSTED", f"{requested} is not a session of the price file; the last session on or before it, {as_of_eff}, is evaluated"))
    available = len(upto)
    if available < d["min_sessions"]:
        raise Refused("INSUFFICIENT_HISTORY", [(plabel, f"{available} session(s) up to {as_of_eff}, at least {d['min_sessions']} are needed")])
    win = upto[-d["max_sessions"]:]
    ls = rules["last_sessions"]
    vol_need = max(rules["volume"]["long_ma"], rules["breakout"]["net_volume"]["window"], ls["sessions"] + ls["previous_sessions"])
    problems = []
    for k, r in enumerate(win):
        where = f"{plabel} line {r['line']} ({r['date']})"
        for f in ("high", "low", "close"):
            v = r.get(f)
            if v is None or v <= 0:
                problems.append((where, f"`{f}` is missing or not a positive number"))
        if r.get("high") is not None and r.get("low") is not None and r["high"] < r["low"]:
            problems.append((where, "high is below low"))
        elif all(r.get(f) is not None for f in ("high", "low", "close")):
            tol = 1e-9 * r["close"]
            if r["close"] > r["high"] + tol or r["close"] < r["low"] - tol:
                problems.append((where, "close is outside [low, high]"))
        if k >= len(win) - vol_need:
            v = r.get("volume")
            if v is None or v < 0:
                problems.append((where, "`volume` is missing or negative (it is read for the last %d sessions)" % vol_need))
        if r.get("open") is not None and r["open"] <= 0:
            problems.append((where, "`open` is not a positive number"))
    if problems:
        raise Refused("PRICE_ROWS_INVALID", problems[:20])
    series = Series(dates=[r["date"] for r in win], open=[r.get("open") for r in win], high=[r["high"] for r in win], low=[r["low"] for r in win],
                    close=[r["close"] for r in win], volume=[r.get("volume") for r in win])
    # --- adjusted close against the traded close at the evaluated session (reported, never corrected; K-ta_score-23)
    price_scale = None
    last = win[-1]
    if last.get("close_raw") is not None and last["close_raw"] > 0:
        ratio = last["close"] / last["close_raw"]
        equal = fx(ratio, d["compare_decimals"]) == 1.0
        price_scale = {"close": last["close"], "close_raw": last["close_raw"], "adjusted_over_raw": ratio, "adjusted_equals_raw": equal}
        if not equal:
            warnings.append(("ADJUSTED_CLOSE_NOT_RAW", f"on {as_of_eff} the adjusted close {last['close']!r} is not the traded close {last['close_raw']!r} "
                                                       f"(factor {ratio:.6f}): the series is adjusted for an event dated after the evaluated session; "
                                                       "zones, stop and targets are on the adjusted scale"))
    # --- index (optional): ONE source, as for the prices
    index = None
    ipath = bdir / "index_daily.csv"
    if eh.get("index_daily"):
        ilabel, iname, ifile = "extra_history.index_daily", "extra:index_daily", pathlib.Path(eh["index_daily"])
        source["index"] = "extra_history"
    elif ipath.is_file():
        ilabel, iname, ifile = "index_daily.csv", "bundle:index_daily.csv", ipath
        source["index"] = "bundle"
    else:
        ifile = None
        warnings.append(("INDEX_MISSING", "no index series (the bundle has no index_daily.csv and extra_history names none): the relative-strength vote is 0"))
    if ifile is not None:
        iraw = _read(ifile, ilabel)
        reads.append({"name": iname, "sha256": _sha(iraw)})
        irows = parse_rows(iraw, ilabel, ("close",))
        index = {}
        for r in irows:
            if r["date"] > as_of_eff:
                continue
            v = r.get("close")
            index[r["date"]] = v if (v is not None and v > 0) else None
    # --- what the bundle's volume is
    texts = [w for w in (man.get("warnings") or []) if isinstance(w, str)]
    if any(d["volume_matched_marker"] in w for w in texts):
        basis = "matched_orders"
    else:
        basis = "unspecified"
        warnings.append(("VOLUME_BASIS_UNSPECIFIED", "the manifest does not say that the volume is matched-order volume; it is used as it is"))
    return Loaded(ticker=ticker, as_of=as_of_eff, as_of_requested=requested, series=series, sessions_available=available, index=index,
                  volume_basis=basis, warnings=warnings, reads=reads, source=source, rows_skipped=rows_skipped, price_scale=price_scale)
