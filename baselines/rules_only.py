"""rules_only baseline (SPEC §8.1, Decision 84): regex extraction over the ingested text, no LLM.

Only the extract stage differs from hybrid. Facts found here go through the same normalise → compare →
verify → decide and the same knowledge files (lab aliases, drug map, conditions.yaml), so the comparison
isolates regex vs LLM extraction. Rules are written from common Indian prescription, lab-report and
discharge-summary conventions and were developed on dev documents only. Deterministic: one run.

Assertion cues (negation / family history / suspected) are this module's own list (NegEx-style, scoped
to a clause); they are not taken from the evaluation's trap markers.
All data is synthetic. Not medical advice.
"""

import re
import time
from dataclasses import dataclass

from evident.knowledge import Knowledge, load_knowledge
from evident.models import DocumentExtraction, DocumentText, ExtractedFact, SourceSpan
from evident.normalise import (
    MED_LINE, allowed_units, collapse, has_word, iso, join_dosing_lines, matching_terms, parse_age, parse_date,
)

RULES_VERSION = "rules-v1"

DATE = r"\d{1,2}[\s\-/.]+(?:[A-Za-z]{3,9}|\d{1,2})[\s\-/.,]+\d{4}"
VALUE = r"[<>]?\s*\d[\d,]*(?:\.\d+)?(?:\s*/\s*\d{2,3})?"
FLAG = r"\*?[HL]"

DATE_LABELS = {
    "discharge_summary": ["Date of Discharge", "Discharge Date", "Date"],
    "lab_report": ["Reported", "Report Date", "Reported on", "Collected", "Date"],
    "prescription": ["Date"],
}
HEADINGS = {
    "diagnosis": "diagnosis", "final diagnosis": "diagnosis", "provisional diagnosis": "diagnosis",
    "impression": "diagnosis", "history": "history", "past history": "history", "course in hospital": "course",
    "medication on discharge": "medication", "medications on discharge": "medication", "rx": "medication",
    "advice on discharge": "advice", "advice": "advice", "investigations": "investigations",
}
ADVICE_START = re.compile(r"^\s*(advised|advice|adv\b|review|recheck|re-check|start|continue|stop|follow[\s-]?up|"
                          r"repeat|monitor|check|avoid|quit|reduce|diet|exercise|walk)", re.IGNORECASE)
DX_CUE = re.compile(r"(\bdx\b|diagnos|impression|k/c/o|\bkco\b|known case|\bc/o\b|\bh/o\b|history of|treated for|"
                    r"detected|suspected|\br/o\b|\?|provisional|family history|\bon treatment\b)", re.IGNORECASE)
NEGATION = re.compile(r"(\bno\b|\bnot\b|\bdenies\b|\bdenied\b|negative for|\bnil\b|\bwithout\b|\bnon[-\s]|\bex[-\s]|"
                      r"\bquit\b|\bformer\b|\bstopped\b)", re.IGNORECASE)
FAMILY = re.compile(r"(\bfather\b|\bmother\b|\bbrother\b|\bsister\b|\bparents?\b|family history|\bf/h\b|\bfh\b|"
                    r"\bsibling)", re.IGNORECASE)
SUSPECTED = re.compile(r"(\?\s*[A-Za-z]|\br/o\b|rule out|suspected|provisional|probable|\bquery\b)", re.IGNORECASE)
ADMITTED = re.compile(r"\b(admitted|hospitali[sz]ed)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Lines:
    lines: list[str]

    @classmethod
    def of(cls, text: str) -> "Lines":
        return cls([x.strip() for x in text.replace("\f", "\n").splitlines() if x.strip()])


# --- header --------------------------------------------------------------------------------------

def document_date(lines: list[str], doc_type: str) -> str | None:
    """Date printed after the preferred label for this document type, on the same or the next line."""
    for label in DATE_LABELS[doc_type]:
        rx = re.compile(rf"(?<![A-Za-z]){re.escape(label)}\s*:?\s*({DATE})", re.IGNORECASE)
        for i, line in enumerate(lines):
            m = rx.search(line)
            if m:
                return m.group(1)
            if re.fullmatch(rf"{re.escape(label)}\s*:?", line, re.IGNORECASE) and i + 1 < len(lines):
                m = re.match(DATE, lines[i + 1])
                if m:
                    return m.group()
    return None


def patient_age_sex(lines: list[str]) -> tuple[str | None, str | None]:
    for i, line in enumerate(lines):
        if re.search(r"\bage\b", line, re.IGNORECASE):
            for cand in (line, lines[i + 1] if i + 1 < len(lines) else ""):
                m = re.search(r"(\d{1,3})\s*(?:Y|Yrs|Years)\b\.?\s*(?:/\s*([MF])\b)?", cand, re.IGNORECASE)
                if m:
                    return f"{m.group(1)} Y", (m.group(2) or "").upper() or None
    return None, None


# --- labs ------------------------------------------------------------------------------------------

def lab_at_start(line: str, k: Knowledge) -> tuple[str, str] | None:
    """(test key, alias as printed) if the line starts with a lab alias; the longest alias wins."""
    best = None
    for key, test in k.lab_tests.items():
        for a in test.aliases:
            m = re.match(rf"\s*({re.escape(a)})(?![A-Za-z0-9])", line, re.IGNORECASE)
            if m and (best is None or len(a) > len(best[1])):
                best = (key, m.group(1))
    return best


def is_unit(token: str, key: str, k: Knowledge) -> bool:
    return token.lower() in {u.lower() for u in allowed_units(key, k)} or bool(re.search(r"[/%]|mmhg", token, re.I))


def inline_lab(line: str, key: str, alias: str, k: Knowledge) -> ExtractedFact | None:
    """"BP: 150/96 mmHg", "TSH (01-Oct-2026): 3.1 mIU/L", "HbA1c 7.2 % (4.0-5.6)"."""
    rest = line[line.lower().index(alias.lower()) + len(alias):]
    m = re.match(rf"\s*(?:\(([^)]*)\))?\s*[:\-]?\s*({VALUE})\s*({FLAG}(?![A-Za-z]))?\s*(\S+)?\s*(?:\(([^)]*\d[^)]*)\))?", rest)
    if not m:
        return None
    paren, value, flag, unit, rng = m.groups()
    if unit and not is_unit(unit, key, k):
        unit = None
    return ExtractedFact(kind="lab", name=alias, value_text=" ".join(x for x in (value, flag) if x), unit=unit,
                         ref_range=rng, date=iso(parse_date(paren)) if paren else None,
                         span=SourceSpan(doc_id="", quote=line))


def table_lab(lines: list[str], i: int, key: str, alias: str, k: Knowledge) -> tuple[ExtractedFact, int] | None:
    """Name on line i; value, flag, unit and range on the next few lines (PDF tables split one cell per
    line). Returns the fact and the index after the last consumed line."""
    value = flag = unit = rng = None
    j = i + 1
    while j < len(lines) and j <= i + 5:
        line = lines[j]
        if lab_at_start(line, k) or ADVICE_START.match(line):
            break
        if value is None:
            m = re.fullmatch(rf"({VALUE})\s*({FLAG})?\s*(.*)", line)
            if not m:
                break
            value, flag, tail = m.group(1), m.group(2), m.group(3)
            if tail:
                tok, _, after = tail.partition(" ")
                if is_unit(tok, key, k):
                    unit, rng = tok, after or None
        elif flag is None and re.fullmatch(FLAG, line):
            flag = line
        elif unit is None and is_unit(line.split()[0], key, k):
            unit, _, after = line.partition(" ")
            rng = after.strip() or rng
        elif rng is None and re.search(r"\d", line) and re.search(r"[<>≤≥\-:]|\bto\b", line):
            rng = line
        else:
            break
        j += 1
    if value is None:
        return None
    quote = " ".join(lines[i:j])
    return ExtractedFact(kind="lab", name=alias, value_text=" ".join(x for x in (value, flag) if x), unit=unit,
                         ref_range=rng, span=SourceSpan(doc_id="", quote=quote)), j


# --- assertion and conditions ---------------------------------------------------------------------------

def assertion(clause: str, line: str) -> str:
    if FAMILY.search(clause) or (FAMILY.search(line.split(":")[0]) and ":" in line):
        return "family_history"
    if SUSPECTED.search(clause):
        return "suspected"
    if NEGATION.search(clause):
        return "negated"
    return "present"


def form_conditions(text: str, k: Knowledge) -> list[tuple[str, str]]:
    """(condition, first matching term) for proposal-form conditions named in the text."""
    out = []
    for c, g in k.conditions.indications.items():
        if c != "other":
            terms = matching_terms(text, g.terms)
            if terms:
                out.append((c, max(terms, key=len)))
    return out


def clauses(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"[;,]", line) if c.strip()]


# --- the extractor ------------------------------------------------------------------------------------

def extract_facts(text: str, doc_type: str, k: Knowledge) -> list[ExtractedFact]:
    lines = Lines.of(text).lines
    facts: list[ExtractedFact] = []
    used: set[int] = set()
    section = None

    i = 0
    while i < len(lines):                        # labs first, so their table lines are never re-read
        hit = lab_at_start(lines[i], k)
        if hit:
            f = inline_lab(lines[i], *hit, k)
            if f:
                facts.append(f)
                used.add(i)
                i += 1
                continue
            t = table_lab(lines, i, *hit, k)
            if t:
                facts.append(t[0])
                used.update(range(i, t[1]))
                i = t[1]
                continue
        i += 1

    med_lines = join_dosing_lines(lines)
    for line in med_lines:
        idx = next(n for n, x in enumerate(lines) if line.startswith(x))
        used.add(idx)
        if line != lines[idx]:
            used.add(idx + 1)
        m = re.search(r"\(([A-Za-z][A-Za-z\s\-]+?)\s+\d", line) or \
            re.search(r"(?:Tab|Cap|Inj|Syp)\.\s*([A-Za-z][A-Za-z\s\-]*?)(?=\s*\d|\s*—|\s*-|$)", line, re.IGNORECASE)
        facts.append(ExtractedFact(kind="medication", name=(m.group(1) if m else line).strip(),
                                   assertion="negated" if re.search(r"\b(stopped|discontinued)\b", line, re.I) else "present",
                                   span=SourceSpan(doc_id="", quote=line)))

    admitted = [n for n, x in enumerate(lines) if ADMITTED.search(x) and n not in used]
    if not admitted and doc_type == "discharge_summary":
        admitted = [n for n, x in enumerate(lines) if re.search(r"date of admission", x, re.I)][:1]
    for n in admitted:
        used.add(n)
        d = re.search(DATE, lines[n])
        facts.append(ExtractedFact(kind="hospitalisation", name="admission", date=iso(parse_date(d.group())) if d else None,
                                   assertion="negated" if NEGATION.search(lines[n]) else "present",
                                   span=SourceSpan(doc_id="", quote=lines[n])))

    for n, line in enumerate(lines):
        key = line.lower().rstrip(":").strip()
        if key in HEADINGS:
            section = HEADINGS[key]
            continue
        if n in used:
            continue
        if ADVICE_START.match(line) or section == "advice":
            conds = form_conditions(line, k)
            facts.append(ExtractedFact(kind="advice", name=collapse(line)[:60], condition=conds[0][0] if conds else None,
                                       span=SourceSpan(doc_id="", quote=line)))
            continue
        tobacco = matching_terms(line, k.conditions.habits["tobacco_use"].terms)
        if tobacco:
            facts.append(ExtractedFact(kind="habit", name=max(tobacco, key=len), assertion=assertion(line, line),
                                       span=SourceSpan(doc_id="", quote=line)))
            continue
        if not (DX_CUE.search(line) or section in ("diagnosis", "history")):
            continue
        for cl in clauses(line):
            for cond, term in form_conditions(cl, k):
                facts.append(ExtractedFact(kind="diagnosis", name=term, condition=cond, assertion=assertion(cl, line),
                                           span=SourceSpan(doc_id="", quote=cl)))
    return facts


@dataclass
class RegexExtractor:
    k: Knowledge | None = None

    def __call__(self, doc: DocumentText, *, run_idx: int = 0, seed: int = 0) -> DocumentExtraction:
        k = self.k or load_knowledge()
        t = time.perf_counter()
        lines = Lines.of(doc.text).lines
        facts = [f.model_copy(update={"span": SourceSpan(doc_id=doc.doc_id, quote=f.span.quote)})
                 for f in extract_facts(doc.text, doc.doc_type, k)]
        date_text = document_date(lines, doc.doc_type)
        age_text, sex = patient_age_sex(lines)
        return DocumentExtraction(doc_id=doc.doc_id, document_date_text=date_text, document_date=parse_date(date_text),
                                  patient_age_text=age_text, patient_age=parse_age(age_text), patient_sex=sex,
                                  facts=facts, attempts=0, latency_ms=int((time.perf_counter() - t) * 1000))


def has_tobacco(text: str, k: Knowledge) -> bool:   # used by tests
    return has_word(text, k.conditions.habits["tobacco_use"].terms)
