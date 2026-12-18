"""ZT-03 events_calendar: the owner questions the build rounds left open, each answered with the proposed or the most
conservative option and marked PROVISIONAL until the project owner confirms (README "Provisional decisions").

This module is the one place that holds the answers. The tool reads them here and nowhere else; to change an answer, change
the constant, the README row and the test that pins it (tests/test_events_calendar_decisions.py). Ids Q1-Q13 are the thirteen
questions of the C++ round (docs/native/OPEN-DECISIONS.md E2); the other ten concern ZT-04 (its README and decisions.py).
"""
from __future__ import annotations

# Q9 -- the bundle has none of events.csv, dividends.csv, share_issues.csv. "warning": status ok, EVENTS_MISSING warning, the
# file written with empty lists (spec: "warning to page; not a failure of the run"; page 17 keeps its pending row).
# "refused": refused EVENTS_MISSING, nothing written.
EVENTS_MISSING_RESULT = "warning"

# Q13 -- the kinds of upcoming milestone put in items[] (the schema page 17 reads today). The page itself prints dividends.csv
# ex-dates and the events.csv ex-/record dates from the bundle, so items[] only adds what it does not print: dividend payment
# dates, share-issue ex-dates with no events.csv stock-issue row on the same date, share-issue issue dates. Each event is
# printed once. events[] (the typed list) always holds every row; items[] retires when the page reads events[].
UPCOMING_ITEM_KINDS = ("pay_date", "ex_date", "issue_date")

# Shared with ZT-04 (decided there, listed in this README too): Q1 TCB A1 (blocked on today's bundle, nothing taken from an
# LLM file), Q10 input_hash on the CLI (meta.input_hash_with_reads, written), Q11 ASCII "@" in schema file names.
PROVISIONAL = ("Q1", "Q9", "Q10", "Q11", "Q13")
