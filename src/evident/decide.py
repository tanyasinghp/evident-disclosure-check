"""Stage 6: findings → verdict (SPEC §6.0, §6.3). Written from SPEC §6 alone; it does not read case specs.

Input findings are uncollapsed (M5 A3) and carry `dropped_reason` from compare (§6.2 step 1) and verify
(§6.2 step 2); dropped findings are ignored here. All data is synthetic. Not medical advice.
"""

from evident.models import Finding, Verdict

ORDER: dict[str, int] = {"clear": 0, "refer": 1, "likely_non_disclosure": 2}


def active(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.dropped_reason is None]


def condition_level(findings: list[Finding]) -> list[Finding]:
    """§6.3: every question except Q_MEDS."""
    return [f for f in findings if f.question_id != "Q_MEDS"]


def qualifies_for_likely(f: Finding) -> bool:
    """§6.3 rule 1 strength test: explicit, or implied by a low-ambiguity drug (staleness not checked)."""
    return f.strength == "explicit" or (f.strength == "implied" and f.drug_ambiguity == "low")


def supports_likely(f: Finding) -> bool:
    """§6.3 rule 1: qualifies and has non-stale evidence."""
    return qualifies_for_likely(f) and not f.stale


def describe(f: Finding) -> str:
    amb = f" ({f.drug_ambiguity} ambiguity)" if f.strength == "implied" else ""
    return f"{f.strength}{amb}{' stale' if f.stale else ''} {f.question_id}"


def policy_verdict(findings: list[Finding]) -> tuple[Verdict, str]:
    """§6.3 on active findings. Returns (verdict, reason)."""
    live = active(findings)
    level = condition_level(live)
    likely = [f for f in level if supports_likely(f)]
    if likely:
        return "likely_non_disclosure", "; ".join(describe(f) for f in likely)
    if level:
        return "refer", "; ".join(describe(f) for f in level)
    if live:   # Q_MEDS only
        return "refer", "Q_MEDS finding only"
    return "clear", "no active finding"


def apply_floor(verdict: Verdict, reason: str, unreadable: list[str], failed: list[str],
                failed_label: str = "extraction failed") -> tuple[Verdict, str]:
    """§6.0 (and M5 A6 for failures): refer is a floor, not a ceiling. clear -> refer; others unchanged.
    The reason always names the cause when there is one."""
    causes = []
    if unreadable:
        causes.append(f"unreadable document: {', '.join(unreadable)}")
    if failed:
        causes.append(f"{failed_label}: {', '.join(failed)}")
    if not causes:
        return verdict, reason
    floored: Verdict = "refer" if ORDER[verdict] < ORDER["refer"] else verdict
    return floored, f"{'; '.join(causes)}; evidence: {verdict} ({reason})"


def decide(findings: list[Finding], unreadable: list[str] | None = None,
           failed: list[str] | None = None) -> tuple[Verdict, str]:
    verdict, reason = policy_verdict(findings)
    return apply_floor(verdict, reason, list(unreadable or []), list(failed or []))
