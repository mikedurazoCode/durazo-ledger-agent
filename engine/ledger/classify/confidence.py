"""Evidence-based confidence (ARCHITECTURE §7.3). Never the model's own estimate.

Order of operations: base score by source -> research cap 0.92 -> multi-purpose cap 0.60
(unless a client ruling covers the vendor) -> adjustments -> band.

Adjustments (non-structural sources only; structural moves such as transfers are not
purchases):
- money out above the capitalization threshold ($2,500): -0.15, flag `over_cap_threshold`
  (possible fixed asset, §9.3). Applied to money out only: the threshold is about purchases.
- amount more than 3 standard deviations from the vendor's other amounts: -0.15, flag
  `amount_outlier` (one -0.15 even when both apply, since the spec lists them as one item).
- first appearance of the vendor for this client: -0.05, flag `first_time_vendor`.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = ["BASE", "Score", "band_for", "score"]

D = Decimal
BASE = {
    "structural": D("0.99"),
    "client_exact": D("0.98"),
    "client_fuzzy": D("0.93"),
    "industry": D("0.95"),
    "firm": D("0.95"),
    "learned": D("0.92"),
}
RESEARCH_CAP = D("0.92")
MULTI_PURPOSE_CAP = D("0.60")
CAP_THRESHOLD = D("2500")
AMOUNT_PENALTY = D("0.15")
FIRST_TIME_PENALTY = D("0.05")
POST, FLAG = D("0.90"), D("0.70")


@dataclass(frozen=True)
class Score:
    value: Decimal
    band: str                     # post | flag | question
    flags: tuple[str, ...]


def band_for(v: Decimal) -> str:
    if v >= POST:
        return "post"
    if v >= FLAG:
        return "flag"
    return "question"


def score(source: str, *, amount: Decimal, identity: Decimal | None = None,
          purpose: Decimal | None = None, multi_purpose: bool = False,
          outlier: bool = False, first_time: bool = False) -> Score:
    """source: structural | client_exact | client_fuzzy | industry | firm | learned | research."""
    if isinstance(amount, float):
        raise TypeError("amount must be Decimal")
    flags: list[str] = []
    if source == "research":
        if identity is None or purpose is None:
            raise ValueError("research needs identity and purpose confidence")
        v = min(identity * purpose, RESEARCH_CAP)
    else:
        v = BASE[source]
    if source == "structural":
        return Score(v, band_for(v), ())
    if multi_purpose and source not in ("client_exact", "client_fuzzy"):
        if v > MULTI_PURPOSE_CAP:
            v = MULTI_PURPOSE_CAP
        flags.append("multi_purpose")
    if (amount < 0 and -amount > CAP_THRESHOLD) or outlier:
        v -= AMOUNT_PENALTY
        if amount < 0 and -amount > CAP_THRESHOLD:
            flags.append("over_cap_threshold")
        if outlier:
            flags.append("amount_outlier")
    if first_time:
        v -= FIRST_TIME_PENALTY
        flags.append("first_time_vendor")
    v = max(v, D(0)).quantize(D("0.0001"))
    return Score(v, band_for(v), tuple(flags))
