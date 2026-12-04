"""Stage 4: normalised facts + proposal form → findings and risk notes (SPEC §6.1, §6.2 step 1, §6.4, §6.5).

All of it is code. Strength comes from the fact kind (§6.1), never from the LLM. One finding per
(fact, implied condition); `collapse` reduces them to one per question for matching only (§8.2) —
decide runs on the uncollapsed findings (M5 A3). All data is synthetic. Not medical advice.
"""

from datetime import date

from evident.knowledge import Knowledge, load_knowledge
from evident.models import CONDITION_FOR_QUESTION, Finding, NormalisedDocument, NormalisedFact, ProposalForm, SourceSpan
from evident.normalise import window_for
from evident.verify import _normalise

QUESTION_FOR_CONDITION = {c: q for q, c in CONDITION_FOR_QUESTION.items()}
EXPLICIT_KINDS = ("diagnosis", "advice", "hospitalisation", "habit")


def strength_for(f: NormalisedFact, condition: str) -> str:
    """§6.1: strength of the evidence this fact gives for this condition."""
    if condition == "regular_medication" or f.kind in EXPLICIT_KINDS:
        return "explicit"
    if f.kind == "lab":
        return "numeric"
    return "explicit" if condition in f.indication_conditions else "implied"   # medication


def reasoning_for(f: NormalisedFact, condition: str, strength: str) -> str:
    if condition == "regular_medication":
        return f"{f.canonical_name}: regular schedule, current at proposal date, not a supplement"
    if f.kind == "lab":
        return f"{f.canonical_name} {f.canonical_value if f.canonical_value is not None else f.reading} " \
               f"{f.canonical_unit or ''}: abnormal".replace("  ", " ")
    if f.kind == "medication":
        if strength == "explicit":
            return f"{f.canonical_name}: written indication names {condition}"
        return f"{f.canonical_name}: drug map, {f.drug_ambiguity} ambiguity for this applicant"
    return f"{f.kind} states {condition}"


def fact_findings(f: NormalisedFact, doc_id: str, proposal_date: date, k: Knowledge) -> list[Finding]:
    """One finding per condition the fact implies. Q_HOSP evidence outside 5 years is ignored (§6.5)."""
    out = []
    for cond in f.implies_conditions:
        q = QUESTION_FOR_CONDITION[cond]
        strength = strength_for(f, cond)
        stale = outside = False
        if q != "Q_MEDS":   # Q_MEDS currency is already in implies_conditions (normalise)
            stale, outside = window_for(q, strength, f.evidence_date, proposal_date, k)
        if outside:
            continue
        out.append(Finding(question_id=q, condition=cond, strength=strength,
                           evidence=[SourceSpan(doc_id=doc_id, quote=f.span.quote)],
                           reasoning=reasoning_for(f, cond, strength), stale=stale,
                           drug_ambiguity=f.drug_ambiguity if strength == "implied" else None))
    return out


def declared_drop(question_id: str, form: ProposalForm) -> str | None:
    """§6.2 step 1: only questions answered "no" can hold a non-disclosure."""
    answers = {d.question_id: d.answer for d in form.declarations}
    if question_id not in answers:
        return "not_declared"
    return "declared_yes" if answers[question_id] == "yes" else None


def apply_declarations(findings: list[Finding], form: ProposalForm) -> list[Finding]:
    return [f if f.dropped_reason else f.model_copy(update={"dropped_reason": declared_drop(f.question_id, form)})
            for f in findings]


def risk_note_text(f: NormalisedFact) -> str:
    unit = f.unit if f.unit and not (f.value_text or "").rstrip().endswith(f.unit) else None
    value = " ".join(x for x in (f.value_text, unit) if x)
    return f"{f.name} {value} — {f.band_label}" if f.band_label else f"{f.name} {value} — borderline"


def risk_notes(docs: list[NormalisedDocument], form: ProposalForm, k: Knowledge) -> list[str]:
    """§6.4: borderline values on questions answered "no" (Decision 27). Never change the verdict."""
    notes: list[str] = []
    for d in docs:
        for f in d.facts:
            if f.kind != "lab" or f.status != "borderline" or f.assertion != "present":
                continue
            test = k.lab_tests.get(f.canonical_name)
            if test is None or declared_drop(test.question, form) is not None:
                continue
            notes.append(risk_note_text(f))
    return list(dict.fromkeys(notes))


def compare(docs: list[NormalisedDocument], form: ProposalForm,
            k: Knowledge | None = None) -> tuple[list[Finding], list[str]]:
    k = k or load_knowledge()
    findings = [x for d in docs for f in d.facts for x in fact_findings(f, d.doc_id, form.proposal_date, k)]
    return apply_declarations(findings, form), risk_notes(docs, form, k)


# --- collapse (§8.2; matching only) ---------------------------------------------------------

def strength_rank(f: Finding) -> int:
    """explicit > implied (low ambiguity) > numeric > implied (medium/high or unknown ambiguity)."""
    if f.strength == "explicit":
        return 0
    if f.strength == "implied" and f.drug_ambiguity == "low":
        return 1
    return 2 if f.strength == "numeric" else 3


def quote_position(f: Finding, doc_texts: dict[str, str]) -> tuple[str, int]:
    span = f.evidence[0] if f.evidence else SourceSpan(doc_id="", quote="")
    pos = _normalise(doc_texts.get(span.doc_id, "")).find(_normalise(span.quote))
    return span.doc_id, pos if pos >= 0 else 10**9


def collapse_key(f: Finding, doc_texts: dict[str, str]) -> tuple:
    """Strength rank, then non-stale, then verified, then a fixed tie-break: doc_id, quote position (M5 A5)."""
    return (strength_rank(f), f.stale, not f.verified, *quote_position(f, doc_texts))


def collapse(findings: list[Finding], doc_texts: dict[str, str]) -> tuple[list[Finding], int]:
    """Active findings (dropped_reason None) reduced to one per question. Returns (kept, n_collapsed_away)."""
    active = [f for f in findings if f.dropped_reason is None]
    best: dict[str, Finding] = {}
    for f in sorted(active, key=lambda x: collapse_key(x, doc_texts)):
        best.setdefault(f.question_id, f)
    return list(best.values()), len(active) - len(best)
