"""Stage 3 — normalise (SPEC §4, §6.1, §6.5). CODE ONLY: no LLM, no prompts.

ExtractedFact → NormalisedFact: lab-test matching, unit conversion, banding (fixed bands, lab
ranges, BP readings), drug → condition with applicant-specific ambiguity, written-indication
override (conditions.yaml), habit lexicon, Q_MEDS regular / current / supplement, and look-back
windows relative to proposal_date.

Choices recorded in the Decisions log: no clinical rounding, 1e-9 tolerance at cut-offs (64);
patient-age fallback (62); written indications matched in code only (63); the Q_MEDS rule moved
here from specs.py and is pinned by a snapshot test (65).

Must not import evident.specs (the pipeline never reads specs; tested).
For synthetic test-case design only. Not medical advice.
"""

import re
from dataclasses import dataclass
from datetime import date

from evident.knowledge import Knowledge, LabTest, load_knowledge
from evident.models import (
    CONDITION_FOR_QUESTION,
    DocumentExtraction,
    DocumentText,
    ExtractedFact,
    NormalisedDocument,
    NormalisedFact,
    ProposalForm,
)

QUESTION_FOR_CONDITION = {c: q for q, c in CONDITION_FOR_QUESTION.items()}
# §6.1: strength follows from the fact kind; used here only to pick the look-back window (§6.5).
STRENGTH_BY_KIND = {"diagnosis": "explicit", "advice": "explicit", "hospitalisation": "explicit",
                    "habit": "explicit", "medication": "implied", "lab": "numeric"}


# --- text helpers ------------------------------------------------------------------------

def collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def has_word(text: str, words: list[str]) -> bool:
    """Whole word or phrase, case-insensitive (letters only count as word characters)."""
    return any(re.search(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", text, re.IGNORECASE) for w in words)


def matching_terms(text: str, words: list[str]) -> list[str]:
    return [w for w in words if has_word(text, [w])]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


NUMBER = r"\d+(?:,\d+)*(?:\.\d+)?"


def parse_number(s: str | None) -> float | None:
    """First number in a printed value ("64 H" → 64, "7,400" → 7400). A value qualified with < or >
    ("< 0.5") has no single number and gives None."""
    if not s or re.search(r"[<>≤≥]", s):
        return None
    m = re.search(NUMBER, s)
    return float(m.group().replace(",", "")) if m else None


def parse_reading(s: str | None) -> list[float] | None:
    """A combined reading "S/D" (BP). Exactly one in the text, else None."""
    if not s:
        return None
    found = re.findall(rf"(?<![\d.])(\d{{2,3}})\s*/\s*(\d{{2,3}})(?![\d.])", s)
    return [float(found[0][0]), float(found[0][1])] if len(found) == 1 else None


def parse_range(s: str | None) -> tuple[float | None, float | None] | None:
    """Printed reference range → (low, high). "< 35", "<= 35", "up to 40" → (None, 35); "> 40" → (40, None);
    "0.35 - 5.50", "70 to 110" → (0.35, 5.5). Anything else → None."""
    if not s:
        return None
    t = s.strip().replace("–", "-").replace("—", "-")
    m = re.fullmatch(rf"(?:<=?|≤|up to)\s*({NUMBER})", t, re.IGNORECASE)
    if m:
        return None, float(m.group(1).replace(",", ""))
    m = re.fullmatch(rf"(?:>=?|≥)\s*({NUMBER})", t)
    if m:
        return float(m.group(1).replace(",", "")), None
    m = re.fullmatch(rf"({NUMBER})\s*(?:-|to)\s*({NUMBER})", t, re.IGNORECASE)
    if m:
        return float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))
    return None


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def parse_date(s: str | None) -> date | None:
    """A printed full date. Accepts 08-Dec-2025, 8 Dec 2025, 08/12/2025 and 08-12-2025 (day first, Indian
    convention), and 2025-12-08. Partial dates ("2019", "Dec 2025") give None."""
    if not s:
        return None
    t = s.strip()
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})[\s\-/.]+([A-Za-z]{3,9})[\s\-/.,]+(\d{4})\b", t)
    if m and m.group(2)[:3].lower() in MONTHS:
        return _safe_date(int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b", t)
    if m:
        return _safe_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def _safe_date(y: int, mo: int, d: int) -> date | None:
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_age(s: str | None) -> int | None:
    """Printed age ("46 Y", "46 yrs", "46") → 46. Values outside 0–120 give None."""
    if not s:
        return None
    m = re.search(r"\d{1,3}", s)
    return int(m.group()) if m and 0 <= int(m.group()) <= 120 else None


def full_years(start: date, end: date) -> int:
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


# --- labs ----------------------------------------------------------------------------------

def norm_unit(u: str | None) -> str | None:
    """Typographic normalisation only: case, spaces, micro sign. No unit equivalences beyond spelling."""
    if not u:
        return None
    return re.sub(r"\s+", "", u).replace("µ", "u").replace("μ", "u").lower()


FLAG_TOKEN = re.compile(r"^\*?[HL]$")


def strip_flag(unit: str | None) -> tuple[str | None, str | None]:
    """(unit, flag). Removes a standalone H/L flag token (optionally starred) from the start or end of a unit
    the extractor copied together with the flag ("H U/L" → "U/L"). Nothing else is changed (Decision 79)."""
    if not unit:
        return unit, None
    parts = unit.split()
    for i in (0, -1):
        if len(parts) > 1 and FLAG_TOKEN.match(parts[i]):
            flag = parts.pop(i)
            return " ".join(parts), flag
    return unit, None


def match_lab_test(name: str, k: Knowledge) -> str | None:
    """Lab test whose alias appears as a whole word in the name; the longest alias wins
    ("Systolic BP" → bp_systolic, not bp). "VLDL" never matches LDL; "Haemoglobin" never matches HbA1c."""
    best: tuple[int, str] | None = None
    for key, test in k.lab_tests.items():
        for a in test.aliases:
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])", name, re.IGNORECASE):
                if best is None or len(a) > best[0]:
                    best = (len(a), key)
    return best[1] if best else None


def allowed_units(key: str, k: Knowledge) -> list[str]:
    test = k.lab_tests[key]
    return [test.canonical_unit] + [c.from_unit for c in k.conversions if key in c.analytes]


def unit_from_quote(key: str, quote: str, k: Knowledge) -> str | None:
    """The fact's unit is missing but the verbatim quote prints exactly one unit known for this test."""
    found = {u for u in allowed_units(key, k)
             if re.search(rf"(?<![A-Za-z]){re.escape(u)}(?![A-Za-z])", quote, re.IGNORECASE)}
    return found.pop() if len(found) == 1 else None


def to_canonical(key: str, value: float, unit: str, k: Knowledge) -> float | None:
    """Value in the test's canonical unit, or None if the unit is not convertible."""
    test = k.lab_tests[key]
    if norm_unit(unit) == norm_unit(test.canonical_unit):
        return value
    for c in k.conversions:
        if key in c.analytes and norm_unit(c.from_unit) == norm_unit(unit):
            return c.apply(value)
    return None


@dataclass
class LabResult:
    canonical_name: str
    canonical_value: float | None = None
    canonical_unit: str | None = None
    status: str = "unknown"
    reading: tuple[float, ...] = ()
    band_label: str | None = None
    notes: tuple[str, ...] = ()


def band_label(test: LabTest, value: float) -> str | None:
    return next((b.label for b in test.bands if b.contains(value)), None)


def normalise_lab(f: ExtractedFact, k: Knowledge) -> LabResult:
    key = match_lab_test(f.name, k)
    if key is None:
        return LabResult(canonical_name=slug(f.name), notes=("no threshold for this test",))
    test = k.lab_tests[key]
    unit, flag = strip_flag(f.unit)
    notes = [f"flag {flag!r} stripped from unit {f.unit!r}"] if flag else []
    if not unit:
        unit = unit_from_quote(key, f.span.quote, k)
        notes.append("unit taken from quote" if unit else "no unit printed")
    if unit is None:
        return LabResult(canonical_name=key, notes=tuple(notes))
    if test.source == "components":
        return _normalise_reading(key, f, unit, notes, k)
    value = parse_number(f.value_text)
    if value is None:
        return LabResult(canonical_name=key, notes=(*notes, f"value not a single number: {f.value_text!r}"))
    cv = to_canonical(key, value, unit, k)
    if cv is None:
        return LabResult(canonical_name=key, notes=(*notes, f"unit {unit!r} not convertible to {test.canonical_unit}"))
    if test.source == "fixed":
        status, label = test.status_for(cv), band_label(test, cv)
    else:  # lab_range: the lab's printed range, converted with the same factor; else the fallback
        rng = parse_range(f.ref_range)
        if rng is None:
            low, high = test.fallback_range.low, test.fallback_range.high
            notes.append(f"printed range {f.ref_range!r} not parsed; fallback range used" if f.ref_range
                         else "no printed range; fallback range used")
        else:
            low, high = (None if x is None else to_canonical(key, x, unit, k) for x in rng)
        status = test.range_status(cv, low, high)
        label = _range_label(test, status, low, high)
    return LabResult(canonical_name=key, canonical_value=cv, canonical_unit=test.canonical_unit,
                     status=status, band_label=label, notes=tuple(notes))


def _range_label(test: LabTest, status: str, low: float | None, high: float | None) -> str | None:
    if status == "normal":
        return None
    rng = f"{'' if low is None else low}–{'' if high is None else high}".strip("–")
    if status == "borderline":
        return f"above the lab's upper limit ({high}), up to {test.borderline_up_to_x_uln:g}× (range {rng})"
    return f"outside the lab's range ({rng})"


def _normalise_reading(key: str, f: ExtractedFact, unit: str, notes: list[str], k: Knowledge) -> LabResult:
    test = k.lab_tests[key]
    if norm_unit(unit) != norm_unit(test.canonical_unit):
        return LabResult(canonical_name=key, notes=(*notes, f"unit {unit!r} is not {test.canonical_unit}"))
    reading = parse_reading(f.value_text) or parse_reading(f.span.quote)
    if reading is None:
        return LabResult(canonical_name=key, notes=(*notes, f"no single S/D reading in {f.value_text!r}"))
    status = k.reading_status(key, reading)
    labels = [band_label(k.lab_tests[c], v) for c, v in zip(test.components, reading)
              if k.lab_tests[c].status_for(v) == status]
    return LabResult(canonical_name=key, canonical_unit=test.canonical_unit, status=status, reading=tuple(reading),
                     band_label="; ".join(x for x in labels if x) or None, notes=tuple(notes))


# --- drugs and indications ------------------------------------------------------------------

def match_drug(text: str, k: Knowledge) -> str | None:
    """Drug in the map named in the text (generic aliases, whole word); the longest alias wins."""
    best: tuple[int, str] | None = None
    for key, drug in k.drugs.items():
        for a in drug.aliases:
            if re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", text, re.IGNORECASE):
                if best is None or len(a) > best[0]:
                    best = (len(a), key)
    return best[1] if best else None


def dose_mg(text: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*mg\b", text, re.IGNORECASE)
    return float(m.group(1)) if m else None


def indication_keys(text: str, k: Knowledge) -> list[str]:
    """conditions.yaml indication keys whose terms appear in the text."""
    return [key for key, g in k.conditions.indications.items() if matching_terms(text, g.terms)]


def written_indication(f: ExtractedFact, line: str) -> tuple[str | None, str | None]:
    """(indication, note). The extractor's field counts only if its text appears in the drug's own line
    (an indication the line does not contain is ignored and noted); else a "for ..." clause in the line."""
    note = None
    ind = (f.indication or "").strip().lstrip("—–-: ").strip()
    if re.match(r"for\s", ind, re.IGNORECASE):
        ind = ind[4:].strip()
    if ind:
        if collapse(ind).lower() in collapse(line).lower():
            return ind, None
        note = f"extracted indication {f.indication!r} is not in the drug line; ignored"
    m = re.search(r"(?<![A-Za-z])for\s+(.+)$", line, re.IGNORECASE)
    return (m.group(1).strip() if m else None), note


def lexicon_conditions(text: str, k: Knowledge) -> list[str]:
    """Proposal-form conditions whose conditions.yaml terms appear in the text (indication and habit groups;
    the `other` group is not a condition)."""
    groups = {**{c: g for c, g in k.conditions.indications.items() if c != "other"}, **k.conditions.habits}
    return [c for c, g in groups.items() if matching_terms(text, g.terms)]


def checked_condition(f: ExtractedFact, k: Knowledge) -> tuple[str | None, str | None, str | None]:
    """Code check on the LLM's condition tag for a diagnosis fact (Decision 74): (condition, overridden_from, note).
    If the quote names exactly one condition in conditions.yaml and the LLM tagged a different one, the
    lexicon wins. If the LLM gave no tag, the tag is not created by code (noted only). If the lexicon finds
    nothing, or more than one condition, the LLM tag stands."""
    found = lexicon_conditions(f.span.quote, k)
    if len(found) != 1 or found[0] == f.condition:
        return f.condition, None, None
    if f.condition is None:
        return None, None, f"lexicon names {found[0]} but the extractor gave no condition; not added by code"
    return found[0], f.condition, f"condition tag {f.condition} overridden by lexicon: {found[0]}"


def advice_implies(f: ExtractedFact, line: str, drug_key: str | None, k: Knowledge) -> tuple[str | None, str | None]:
    """§6.1 / Decision 19 (Decision 75): advice implies a condition only if it names a mapped drug whose
    condition matches the extractor's tag (and no written indication names a different condition), or the
    tag is dyslipidemia (Q_LIPIDS asks whether the applicant was "told"). Lifestyle or monitoring advice
    implies nothing. Returns (condition, note)."""
    if f.condition is None:
        return None, None
    if f.condition == "dyslipidemia":
        return f.condition, None
    if drug_key and k.drugs[drug_key].condition == f.condition:
        ind, _ = written_indication(f, line)
        keys = indication_keys(ind, k) if ind else []
        if keys and f.condition not in keys:
            return None, f"advice drug has a written indication {ind!r} for a different condition"
        return f.condition, None
    return None, f"advice tagged {f.condition} names no drug for it; lifestyle/monitoring advice implies nothing"


def habit_keys(text: str, k: Knowledge) -> list[str]:
    return [key for key, g in k.conditions.habits.items() if matching_terms(text, g.terms)]


# --- Q_MEDS: regular, current, not a supplement (§6.1, §6.5; Decisions 44, 49, 50) ---------------
# Moved from specs.py (Decision 65); tests/test_q_meds_snapshot.py pins the output per spec.

MED_LINE = re.compile(r"\b(Tab|Cap|Inj|Syp)\.\s", re.IGNORECASE)
DURATION = re.compile(r"\bx\s*(\d+)\s*(day|week|month)s?\b", re.IGNORECASE)
DAYS_PER = {"day": 1, "week": 7, "month": 30}
DOSING_ONLY = re.compile(r"^\s*\d+\s*(OD|BD|TDS|QID|HS)\b", re.IGNORECASE)


def join_dosing_lines(lines: list[str]) -> list[str]:
    """Drug lines, with a following dosing-only line ("1 BD after meals x 3 months") joined on."""
    out: list[str] = []
    for i, line in enumerate(lines):
        if MED_LINE.search(line):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            out.append(f"{line} {nxt}" if DOSING_ONLY.search(nxt) else line)
    return out


def course_days(line: str) -> int | None:
    m = DURATION.search(line)
    return int(m.group(1)) * DAYS_PER[m.group(2).lower()] if m else None


def is_supplement(line: str, k: Knowledge) -> bool:
    return has_word(line, k.questions["Q_MEDS"].excluded_supplements)


def is_regular(line: str, k: Knowledge) -> bool:
    """A frequency plus (a course >= min_course_days or an open-ended word). SOS is never regular."""
    sched = k.questions["Q_MEDS"].regular_schedule
    if has_word(line, ["SOS"]):
        return False
    course = course_days(line)
    return has_word(line, sched.frequencies) and (
        (course is not None and course >= sched.min_course_days) or has_word(line, sched.open_ended_words))


def is_current(line: str, age_days: int, k: Knowledge) -> bool:
    """The course covers proposal_date, or the document is <= rx_max_age_days old."""
    course = course_days(line)
    return (course is not None and age_days <= course) or age_days <= k.questions["Q_MEDS"].current.rx_max_age_days


def counts_for_q_meds(line: str, age_days: int, k: Knowledge) -> bool:
    return not is_supplement(line, k) and is_regular(line, k) and is_current(line, age_days, k)


def line_in_document(quote: str, doc_text: str) -> str:
    """The full document line holding the quote, with a following dosing-only line joined on
    (Decision 50). Falls back to the quote if it is not found inside one line or a pair of lines."""
    q = collapse(quote).lower()
    lines = [x for x in doc_text.replace("\f", "\n").splitlines() if x.strip()]
    if not q:
        return quote
    for i, line in enumerate(lines):          # one line first, so a neighbouring drug line is never joined on
        if q in collapse(line).lower():
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            return f"{line} {nxt}" if DOSING_ONLY.search(nxt) else line
    for line, nxt in zip(lines, lines[1:]):   # then a quote that spans a line break
        if q in collapse(f"{line} {nxt}").lower():
            return f"{line} {nxt}"
    return quote


# --- windows (§6.5) ------------------------------------------------------------------------------

def window_flags(question: str, kind: str, evidence_date: date | None, proposal_date: date,
                 k: Knowledge) -> tuple[bool, bool]:
    """(stale, outside_window) for evidence of this kind on this question. Undated evidence is neither."""
    return window_for(question, STRENGTH_BY_KIND[kind], evidence_date, proposal_date, k)


def window_for(question: str, strength: str, evidence_date: date | None, proposal_date: date,
               k: Knowledge) -> tuple[bool, bool]:
    """(stale, outside_window) for evidence of this strength on this question (§6.5)."""
    q = k.questions[question]
    if q.lookback is None or evidence_date is None:
        return False, False
    w = getattr(q.lookback, strength)
    if w.window_days is None or (proposal_date - evidence_date).days <= w.window_days:
        return False, False
    return w.outside == "stale", w.outside == "ignore"


# --- facts and documents -------------------------------------------------------------------------

@dataclass(frozen=True)
class Context:
    proposal_date: date
    sex: str
    patient_age: int
    document_date: date | None
    doc_text: str
    k: Knowledge


def normalise_fact(f: ExtractedFact, ctx: Context) -> NormalisedFact:
    k = ctx.k
    fields: dict = {"canonical_name": slug(f.name)}
    notes: list[str] = []
    implies: list[str] = []
    present = f.assertion == "present"
    question: str | None = None
    strength = STRENGTH_BY_KIND[f.kind]   # picks the look-back window; explicit for a stated indication

    if f.kind == "lab":
        r = normalise_lab(f, k)
        fields.update(canonical_name=r.canonical_name, canonical_value=r.canonical_value,
                      canonical_unit=r.canonical_unit, status=r.status, reading=list(r.reading),
                      band_label=r.band_label)
        notes += r.notes
        if r.canonical_name in k.lab_tests:
            question = k.lab_tests[r.canonical_name].question
            if r.status == "abnormal" and present:
                implies.append(CONDITION_FOR_QUESTION[question])

    elif f.kind in ("medication", "advice"):
        line = line_in_document(f.span.quote, ctx.doc_text)
        drug_key = match_drug(f"{f.name} {line}", k)
        if drug_key == "aspirin_low_dose":
            dose = dose_mg(line)
            if dose is not None and dose > k.drugs[drug_key].max_dose_mg:
                notes.append(f"aspirin {dose:g} mg is above the low-dose cut-off; not mapped")
                drug_key = None
        if drug_key:
            drug = k.drugs[drug_key]
            fields.update(canonical_name=drug_key,
                          drug_ambiguity=drug.ambiguity_for(ctx.sex, ctx.patient_age))
        if f.kind == "medication":
            ind, ind_note = written_indication(f, line)
            if ind_note:
                notes.append(ind_note)
            keys = indication_keys(ind, k) if ind else []
            fields["indication_conditions"] = keys
            # §6.1: a written indication naming a form condition is explicit evidence for it, whether or
            # not the drug is in the map ("Tab. Foo 10 mg for HTN"). M5 fix: unmapped drugs implied nothing.
            stated = [c for c in keys if c != "other"]
            if stated and present:
                implies += stated
                question = QUESTION_FOR_CONDITION[stated[0]]
                strength = "explicit"
            if drug_key and k.drugs[drug_key].condition and present:
                mapped = k.drugs[drug_key].condition
                if keys and mapped not in keys:
                    notes.append(f"written indication {ind!r} names a different condition; {mapped} not implied")
                else:
                    if ind and not keys:
                        notes.append(f"unrecognised indication {ind!r}; drug map stands")
                    implies.append(mapped)
                    question = question or QUESTION_FOR_CONDITION[mapped]
        else:  # advice: §6.1 / Decision 19 (see advice_implies)
            cond, why = advice_implies(f, line, drug_key, k)
            if why:
                notes.append(why)
            if cond and present:
                implies.append(cond)
                question = QUESTION_FOR_CONDITION[cond]
        if f.kind == "medication" or MED_LINE.search(line):
            fields["supplement"] = is_supplement(line, k)
            fields["regular"] = is_regular(line, k)
            if ctx.document_date is not None:
                fields["current"] = is_current(line, (ctx.proposal_date - ctx.document_date).days, k)
            else:
                notes.append("undated document: Q_MEDS currency unknown")
            if present and fields["regular"] and fields.get("current") and not fields["supplement"]:
                implies.append("regular_medication")

    elif f.kind == "diagnosis":
        cond, overridden_from, why = checked_condition(f, k)
        if why:
            notes.append(why)
        fields["condition"] = cond
        fields["condition_overridden_from"] = overridden_from
        if cond and present:
            implies.append(cond)
            question = QUESTION_FOR_CONDITION[cond]

    elif f.kind == "hospitalisation":
        if present:
            implies.append("hospitalisation")
            question = "Q_HOSP"

    elif f.kind == "habit":
        keys = habit_keys(f"{f.name} {f.span.quote}", k)
        if keys and present:
            implies += keys
            question = QUESTION_FOR_CONDITION[keys[0]]

    evidence_date = ctx.document_date
    if f.kind == "hospitalisation" and parse_date(f.date):
        evidence_date = parse_date(f.date)
    stale = outside = False
    if question and question != "Q_MEDS":
        stale, outside = window_for(question, strength, evidence_date, ctx.proposal_date, k)

    return NormalisedFact(**(f.model_dump() | fields), implies_conditions=list(dict.fromkeys(implies)),
                          stale=stale, outside_window=outside, evidence_date=evidence_date, notes=notes)


def document_patient_age(ex: DocumentExtraction, form: ProposalForm) -> tuple[int, bool, str | None]:
    """Printed age, else (Decision 62) applicant age minus full years from document date to proposal_date."""
    if ex.patient_age is not None:
        return ex.patient_age, False, None
    if ex.document_date is not None:
        return form.applicant.age - full_years(ex.document_date, form.proposal_date), True, \
            "patient age not printed; applicant age minus full years since the document date"
    return form.applicant.age, True, "patient age and document date not found; applicant age used"


def normalise_document(ex: DocumentExtraction, doc: DocumentText, form: ProposalForm,
                       k: Knowledge | None = None) -> NormalisedDocument:
    k = k or load_knowledge()
    age, fallback, note = document_patient_age(ex, form)
    ctx = Context(proposal_date=form.proposal_date, sex=form.applicant.sex, patient_age=age,
                  document_date=ex.document_date, doc_text=doc.text, k=k)
    facts = [normalise_fact(f, ctx) for f in ex.facts]
    if note:
        for f in facts:
            if f.drug_ambiguity is not None:
                f.notes.append(note)
    return NormalisedDocument(doc_id=ex.doc_id, document_date=ex.document_date, patient_age=age,
                              patient_age_fallback=fallback, facts=facts)

