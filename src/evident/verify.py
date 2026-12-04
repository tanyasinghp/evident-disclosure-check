"""Deterministic evidence verification (SPEC §4 stage 5, §6.2 step 2).

`check_quote` (M1) checks one quote against one text. `verify_findings` (M5) checks every evidence
span of every finding against the document it cites. Strict (M5 A2): a finding is verified only if all
its spans are found; `span_verified` keeps the per-span results for faithfulness and audit.
"""

import re
from dataclasses import dataclass
from typing import Literal

from rapidfuzz import fuzz

from evident.models import Finding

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


def verify_finding(f: Finding, doc_texts: dict[str, str]) -> Finding:
    """Each span must be found in the document it cites; an unknown doc_id fails."""
    checks = [s.doc_id in doc_texts and check_quote(s.quote, doc_texts[s.doc_id]).found for s in f.evidence]
    return f.model_copy(update={"span_verified": checks, "verified": bool(checks) and all(checks)})


def verify_findings(findings: list[Finding], doc_texts: dict[str, str]) -> list[Finding]:
    """Verify every finding (dropped or not, so faithfulness covers all cited spans), then mark unverified
    findings not already dropped with dropped_reason="unverified"."""
    out = []
    for f in findings:
        v = verify_finding(f, doc_texts)
        if not v.verified and v.dropped_reason is None:
            v = v.model_copy(update={"dropped_reason": "unverified"})
        out.append(v)
    return out
