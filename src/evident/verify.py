"""Deterministic evidence verification (SPEC §4 stage 5).

M1 uses `check_quote` only. Finding-level verification lands in M5.
"""

import re
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz

FUZZY_THRESHOLD = 90.0

MatchMethod = Literal["exact", "normalised", "fuzzy", "none"]


@dataclass(frozen=True)
class QuoteCheck:
    found: bool
    method: MatchMethod
    score: float


def _normalise(s: str) -> str:
    """Lowercase, unify dashes, collapse whitespace."""
    s = s.lower().replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", s).strip()


def check_quote(quote: str, source: str, threshold: float = FUZZY_THRESHOLD) -> QuoteCheck:
    """Is `quote` present in `source`? exact → normalised exact → partial_ratio ≥ threshold."""
    if not quote.strip():
        return QuoteCheck(False, "none", 0.0)
    if quote in source:
        return QuoteCheck(True, "exact", 100.0)
    q, s = _normalise(quote), _normalise(source)
    if q in s:
        return QuoteCheck(True, "normalised", 100.0)
    score = fuzz.partial_ratio(q, s)
    return QuoteCheck(score >= threshold, "fuzzy" if score >= threshold else "none", score)
