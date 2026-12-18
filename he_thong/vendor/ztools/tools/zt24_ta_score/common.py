"""ZT-24 shared pieces: the refusal / failure exceptions, the 9-decimal rounding used before a derived ratio meets a threshold, the
exact decimal sum of points."""
from __future__ import annotations

from decimal import Decimal


class Refused(Exception):
    """A refusal: nothing is computed (CLAUDE.md rule 3). `missing` is [(field, why)]."""

    def __init__(self, code: str, missing: list[tuple[str, str]]):
        super().__init__(code)
        self.code, self.missing = code, missing


class Failed(Exception):
    def __init__(self, code: str, retryable: bool, detail: str):
        super().__init__(code)
        self.code, self.retryable, self.detail = code, retryable, detail


def fx(x: float, decimals: int) -> float:
    """A derived value rounded to `decimals` before it is compared with a threshold of the document (K-ta_score-6): floating-point
    noise such as 1.4999999999999998 then reads 1.5, so a value exactly on a boundary is on the boundary."""
    return round(x, decimals)


def dec(x) -> Decimal:
    """A ruleset number as an exact decimal (points are added as decimals, never as floats)."""
    return Decimal(str(x))


def num(d: Decimal) -> float:
    """A decimal point total as the JSON number (two decimals at most in the ruleset; more are kept as they are)."""
    return float(d)
