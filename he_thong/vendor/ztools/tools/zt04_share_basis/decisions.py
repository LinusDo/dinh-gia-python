"""ZT-04 share_basis: the owner questions the build rounds left open, each answered with the proposed or the most
conservative option and marked PROVISIONAL until the project owner confirms (README "Provisional decisions").

This module is the one place that holds the answers. The tool reads them here and nowhere else; to change an answer, change
the constant, the README row and the test that pins it (tests/test_share_basis_decisions.py). Ids Q1-Q13 are the thirteen
questions of the C++ round (docs/native/OPEN-DECISIONS.md E2); S1-S3 are the three decisions of the spec README.
"""
from __future__ import annotations

# Q2 -- two outstanding share counts of the bundle (snapshot, ownership.json) may differ by at most this many shares before
# the run is refused SHARE_COUNT_CONFLICT. 0 = strict: any difference refuses (the ORGANIZATION count has no date, so the
# spec's "same date" cannot be shown; a wrong count must not pass silently).
SHARE_COUNT_TOLERANCE = 0

# Q3 -- result of a run with a pending event and no confirmation. "refused" = status refused, code BASIS_UNCONFIRMED, the
# evidence file still written (CONVENTIONS §4: a refusal puts the run in waiting/input, which is the spec's "run waits for the
# analyst"). "ok" = status ok with basis pending_confirmation (the harness would then have to look at the basis).
UNCONFIRMED_RESULT = "refused"

# Q3a -- owner decision 17/11/2026: "Xong thì xác nhận là chạy số tự động vì chỉ có số này thì mình chỉ dùng 1 số này mà
# thôi" (once done, confirm that the numbers run automatically: when there is only this count, we use only this one count).
# True: a pending event, no confirmation, and only one usable share count -> the tool takes basis pre by itself (status ok,
# confirmation {basis pre, by auto:single_count, at as_of}, warning BASIS_AUTO_SINGLE_COUNT). "Only one count" = the set of
# known counts {pre, post when known} has one value AND no pending pro-rata event is ex_passed (price ex-right, count not yet
# updated: the FPT 10 % bonus case stays refused). Every other case keeps Q3 (BASIS_UNCONFIRMED). Decided, not provisional.
AUTO_BASIS_WHEN_SINGLE_COUNT = True
AUTO_CONFIRMED_BY = "auto:single_count"

# Q4 -- whether the post count includes the pending ESOP / placement shares (dilution[]). False: post = reported count + the
# pro-rata events only, so A1 keeps "one event, factor 1.5"; dilution is listed with its total (dilution_shares).
POST_INCLUDES_DILUTION = False

# Q5 / S3 -- issue_status of share_issues.csv. Rows with these codes that are not yet in the reported count are pending
# (the engine 0.6.4 rule: P or blank). Meaning read from the nine fixtures; the data team has not confirmed it.
PENDING_STATUS = ("P", "")
STATUS_MEANING = {
    "P": "planned / pending: no issue volume, no issue date yet",
    "": "blank: treated as P (engine 0.6.4)",
    "D": "done: issued, issue volume and issue date given, already in the reported count",
    "N": "not implemented: plan superseded by a later row, no issue volume, no dates",
}

# Q6 -- valid_until = the earliest effect date after as_of of a pending event, else as_of + validity_days. An event without a
# date cannot bound it; the review list asks the gate for the date. True would make such a run expire at as_of instead.
UNDATED_EVENT_SHORTENS_VALIDITY = False

# S1 -- report validity window after as_of (spec README: proposal 30 days).
DEFAULT_VALIDITY_DAYS = 30

# S2 -- basis the harness applies when the analyst does not answer before the deadline (spec README: proposal pre-event, the
# report expires at the ex-date). Written to share_basis.json `proposal`; the deadline itself belongs to the harness.
DEFAULT_BASIS_IF_NO_ANSWER = "pre"

# Q7 -- the basis enum has no "none": with nothing pending the label is the reported count, "pre".
BASIS_WHEN_NOTHING_PENDING = "pre"

# Q8 -- share_issues.csv absent from the bundle. True: INVALID_INPUT (missing data never means "no event"). False: a
# SHARE_ISSUES_MISSING warning and only the events.csv stock issues are read.
MISSING_SHARE_ISSUES_REFUSES = True

# Q12 -- decimals of post_value(): None = no rounding (page 20 rounds to hundreds for display; the engine's
# post_split_estimate divides by the model's count and stays an estimate). -2 would round to hundreds.
POST_VALUE_DECIMALS = None

# Shared with ZT-03 (decided there, listed in this README too): Q1 TCB A1 (blocked on today's bundle, nothing taken from an
# LLM file), Q10 input_hash on the CLI (meta.input_hash_with_reads), Q11 ASCII "@" in schema file names (CONVENTIONS).
PROVISIONAL = ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8", "Q10", "Q11", "Q12", "S1", "S2", "S3")
