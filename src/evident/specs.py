"""Case-spec validator (SPEC §7.1). Specs are the single source of truth for labels.

Two layers:
1. Pydantic models check structure (types, enums, required fields, per-doc-type content).
2. `load_spec` adds cross-checks that need the whole case or the knowledge files:
   anchors present in document text, findings only for questions answered "no",
   invented-name markers, patient consistency, and the expected verdict recomputed
   from the expected findings under SPEC §6.3.

The §6.3 recomputation here labels *expected* findings only. It is not decide.py (M5),
which works on predicted findings; M5 tests can compare the two.
"""

import re
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evident.knowledge import Knowledge, load_knowledge
from evident.models import (
    Applicant,
    Condition,
    Declaration,
    QuestionId,
    Strength,
    Verdict,
    check_condition_matches_question,
)
from evident.config import REPO_ROOT

SPECS_DIR = REPO_ROOT / "data" / "specs"
INVENTED = "(invented)"
TEMPLATES = {
    "lab_report": {"lab_a", "lab_b", "lab_c"},
    "prescription": {"rx_clinic_a", "rx_clinic_b"},
    "discharge_summary": {"discharge_a"},
}
Bucket = Literal["clean", "explicit_gap", "numeric_gap", "unit_trap", "drug_implied", "ambiguous", "noisy"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- document content ---------------------------------------------------------

class Patient(Strict):
    name: str
    age: int
    sex: Literal["F", "M"]


class LabRow(Strict):
    test: str
    value: str                # string so rendering keeps "7.20" or "152/96" exactly
    unit: str | None = None
    ref_range: str | None = None
    flag: Literal["H", "L"] | None = None

    def line(self) -> str:
        return " ".join(p for p in (self.test, self.value, self.unit, self.ref_range, self.flag) if p)


class LabReportContent(Strict):
    lab: str
    address: str | None = None
    patient: Patient
    referred_by: str
    tests: list[LabRow] = Field(min_length=1)
    notes: list[str] = []


class PrescriptionContent(Strict):
    clinic: str
    doctor: str
    patient: Patient
    lines: list[str] = Field(min_length=1)


class Section(Strict):
    heading: str
    lines: list[str] = Field(min_length=1)


class DischargeContent(Strict):
    hospital: str
    doctor: str
    patient: Patient
    admission_date: date
    discharge_date: date
    sections: list[Section] = Field(min_length=1)


CONTENT_FOR_TYPE = {
    "lab_report": LabReportContent,
    "prescription": PrescriptionContent,
    "discharge_summary": DischargeContent,
}


class SpecDocument(Strict):
    doc_id: str
    doc_type: Literal["lab_report", "prescription", "discharge_summary"]
    template: str
    render: Literal["pdf", "scan"]
    date: date
    content: LabReportContent | PrescriptionContent | DischargeContent

    @model_validator(mode="before")
    @classmethod
    def _typed_content(cls, data: dict) -> dict:
        """Parse `content` with the model for its doc_type, so errors name the right fields."""
        model = CONTENT_FOR_TYPE.get(data.get("doc_type"))
        if model is not None and isinstance(data.get("content"), dict):
            data = {**data, "content": model.model_validate(data["content"])}
        return data

    @model_validator(mode="after")
    def _template_and_dates(self) -> "SpecDocument":
        if self.template not in TEMPLATES[self.doc_type]:
            raise ValueError(f"{self.doc_id}: template {self.template!r} not valid for {self.doc_type}")
        c = self.content
        if isinstance(c, DischargeContent) and not (c.admission_date <= c.discharge_date <= self.date):
            raise ValueError(f"{self.doc_id}: need admission_date <= discharge_date <= document date")
        return self

    def text_lines(self) -> list[str]:
        """Every line of text the document will show. Rendering (M3) must not add or drop content."""
        c = self.content
        p = f"{c.patient.name} {c.patient.age} Y / {c.patient.sex}"
        if isinstance(c, LabReportContent):
            return [c.lab, *([c.address] if c.address else []), p, f"Ref. by: {c.referred_by}",
                    *(r.line() for r in c.tests), *c.notes]
        if isinstance(c, PrescriptionContent):
            return [c.clinic, c.doctor, p, *c.lines]
        return [c.hospital, c.doctor, p, *(x for s in c.sections for x in (s.heading, *s.lines))]

    def names_needing_marker(self) -> list[str]:
        c = self.content
        names = [c.patient.name]
        if isinstance(c, LabReportContent):
            names.append(c.lab)
            if c.referred_by.upper() != "SELF":
                names.append(c.referred_by)
        elif isinstance(c, PrescriptionContent):
            names += [c.clinic, c.doctor]
        else:
            names += [c.hospital, c.doctor]
        return names


# --- expected labels ----------------------------------------------------------

EvidenceKind = Literal["lab", "medication", "diagnosis", "advice", "hospitalisation", "habit"]


class ExpectedFinding(Strict):
    question_id: QuestionId
    condition: Condition
    kind: EvidenceKind        # what the anchor is; strength must follow from it (§6.1)
    strength: Strength
    anchor_text: str

    @model_validator(mode="after")
    def _condition_matches(self) -> "ExpectedFinding":
        check_condition_matches_question(self.question_id, self.condition)
        return self


class ExpectedRiskNote(Strict):
    test: str                 # key in lab_thresholds.yaml
    anchor_text: str


class Expected(Strict):
    verdict: Verdict
    findings: list[ExpectedFinding] = []
    risk_notes: list[ExpectedRiskNote] = []


class CaseSpec(Strict):
    case_id: str = Field(pattern=r"^C\d{3}$")
    split: Literal["dev", "test"]
    bucket: Bucket
    proposal_date: date
    applicant: Applicant
    declarations: list[Declaration] = Field(min_length=1)
    documents: list[SpecDocument] = Field(min_length=1, max_length=3)
    expected: Expected
    tags: list[str] = Field(min_length=1)
    difficulty: Literal["easy", "medium", "hard"]
    notes: str

    @model_validator(mode="after")
    def _structure(self) -> "CaseSpec":
        qids = [d.question_id for d in self.declarations]
        if len(qids) != len(set(qids)):
            raise ValueError("duplicate question_id in declarations")
        want_ids = [f"{self.case_id}-D{i}" for i in range(1, len(self.documents) + 1)]
        if [d.doc_id for d in self.documents] != want_ids:
            raise ValueError(f"doc_ids must be {want_ids}")
        for d in self.documents:
            if d.date > self.proposal_date:
                raise ValueError(f"{d.doc_id}: document dated after proposal_date")
        return self

    def answer(self, question_id: str) -> str | None:
        return next((d.answer for d in self.declarations if d.question_id == question_id), None)


# --- cross-checks ---------------------------------------------------------------

def display_name(name: str) -> str:
    """Name as printed on a rendered document: the "(invented)" marker stays in specs only (Decision 48)."""
    return re.sub(r"\s*\(invented\)", "", name)


def normalise_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def docs_containing(spec: CaseSpec, anchor: str) -> list[SpecDocument]:
    a = normalise_ws(anchor)
    return [d for d in spec.documents if any(a in normalise_ws(line) for line in d.text_lines())]


def full_years(start: date, end: date) -> int:
    return end.year - start.year - ((end.month, end.day) < (start.month, start.day))


def check_names_and_patients(spec: CaseSpec) -> list[str]:
    errors = []
    for d in spec.documents:
        errors += [f"{d.doc_id}: name without {INVENTED!r}: {n!r}" for n in d.names_needing_marker()
                   if INVENTED not in n]
        p, y = d.content.patient, full_years(d.date, spec.proposal_date)
        if p.sex != spec.applicant.sex:
            errors.append(f"{d.doc_id}: patient sex {p.sex} != applicant {spec.applicant.sex}")
        if p.age not in (spec.applicant.age - y, spec.applicant.age - y - 1):
            errors.append(f"{d.doc_id}: patient age {p.age} inconsistent with applicant age "
                          f"{spec.applicant.age} and a document {y} full year(s) old")
    return errors


def check_anchors(spec: CaseSpec) -> list[str]:
    anchors = [f.anchor_text for f in spec.expected.findings] + [r.anchor_text for r in spec.expected.risk_notes]
    return [f"anchor_text not found in any document: {a!r}" for a in anchors if not docs_containing(spec, a)]


def check_declared_no(spec: CaseSpec) -> list[str]:
    """§6.2: findings exist only for questions answered "no"."""
    return [f"expected finding for {f.question_id}, which was answered {spec.answer(f.question_id)!r}"
            for f in spec.expected.findings if spec.answer(f.question_id) != "no"]


def check_risk_notes(spec: CaseSpec, k: Knowledge) -> list[str]:
    """Risk notes name a known test, and follow the §6.2 filter: only for questions answered "no"."""
    errors = []
    for r in spec.expected.risk_notes:
        if r.test not in k.lab_tests:
            errors.append(f"risk note test {r.test!r} not in lab_thresholds.yaml")
            continue
        qid = k.lab_tests[r.test].question
        if spec.answer(qid) != "no":
            errors.append(f"risk note for {r.test} ({qid}), which was answered {spec.answer(qid)!r}; "
                          "risk notes follow the §6.2 filter")
    return errors


def lab_test_in(anchor: str, k: Knowledge) -> str | None:
    for name, test in k.lab_tests.items():
        if any(re.search(rf"\b{re.escape(a)}\b", anchor, re.IGNORECASE) for a in test.aliases):
            return name
    return None


def check_strength_by_kind(spec: CaseSpec, k: Knowledge) -> list[str]:
    """§6.1: strength follows from the evidence kind, including the advice rule (Decision 19)."""
    errors = []
    for f in spec.expected.findings:
        where = f"{f.question_id} ({f.kind}, {f.anchor_text!r})"
        if f.kind == "advice":
            drug = drug_in(f.anchor_text, k)
            prescribes = drug is not None and k.drugs[drug].condition == f.condition
            if not (prescribes or f.question_id == "Q_LIPIDS"):
                errors.append(f"{where}: advice is explicit only if it starts or prescribes medication for "
                              "the condition, or for Q_LIPIDS; lifestyle or monitoring advice alone is not a "
                              "finding (use the abnormal value as a numeric finding)")
            elif f.strength != "explicit":
                errors.append(f"{where}: qualifying advice must be explicit")
            continue
        if f.kind == "medication":
            want = "explicit" if f.question_id == "Q_MEDS" else "implied"
        elif f.kind == "lab":
            want = "numeric"
            if lab_test_in(f.anchor_text, k) is None:
                errors.append(f"{where}: lab anchor names no test in lab_thresholds.yaml")
        else:  # diagnosis, hospitalisation, habit
            want = "explicit"
        if f.strength != want:
            errors.append(f"{where}: strength {f.strength!r}, but §6.1 gives {want!r} for kind {f.kind!r}")
    return errors


MED_LINE = re.compile(r"\b(Tab|Cap|Inj|Syp)\.\s", re.IGNORECASE)
DURATION = re.compile(r"\bx\s*(\d+)\s*(day|week|month)s?\b", re.IGNORECASE)
DAYS_PER = {"day": 1, "week": 7, "month": 30}


DOSING_ONLY = re.compile(r"^\s*\d+\s*(OD|BD|TDS|QID|HS)\b", re.IGNORECASE)


def medication_lines(doc: SpecDocument) -> list[str]:
    """Drug lines, with a following dosing-only line ("1 BD after meals x 3 months") joined on."""
    c = doc.content
    lines = c.lines if isinstance(c, PrescriptionContent) else (
        [x for sec in c.sections for x in sec.lines] if isinstance(c, DischargeContent) else [])
    out: list[str] = []
    for i, line in enumerate(lines):
        if MED_LINE.search(line):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            out.append(f"{line} {nxt}" if DOSING_ONLY.search(nxt) else line)
    return out


def _has_word(line: str, words: list[str]) -> bool:
    return any(re.search(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", line, re.IGNORECASE) for w in words)


def regular_current_medication(spec: CaseSpec, k: Knowledge) -> list[str]:
    """Medication lines that count for Q_MEDS (§6.1, §6.5): a regular schedule (frequency plus a
    course >= min_course_days or an open-ended word), current at proposal_date (course covers it,
    or the document is <= rx_max_age_days old), and not a routine supplement (Decision 44)."""
    q = k.questions["Q_MEDS"]
    sched, cur = q.regular_schedule, q.current
    out = []
    for doc in spec.documents:
        age_days = (spec.proposal_date - doc.date).days
        for line in medication_lines(doc):
            if _has_word(line, q.excluded_supplements) or _has_word(line, ["SOS"]):
                continue
            m = DURATION.search(line)
            course = int(m.group(1)) * DAYS_PER[m.group(2).lower()] if m else None
            regular = _has_word(line, sched.frequencies) and (
                (course is not None and course >= sched.min_course_days) or _has_word(line, sched.open_ended_words))
            current = (course is not None and age_days <= course) or age_days <= cur.rx_max_age_days
            if regular and current:
                out.append(line)
    return out


def check_q_meds(spec: CaseSpec, k: Knowledge) -> list[str]:
    """With Q_MEDS answered "no": a Q_MEDS finding is expected iff some medication line counts, and
    its anchor must sit in such a line."""
    if spec.answer("Q_MEDS") != "no":
        return []
    meds = [normalise_ws(x) for x in regular_current_medication(spec, k)]
    found = [f for f in spec.expected.findings if f.question_id == "Q_MEDS"]
    errors = []
    if meds and not found:
        errors.append(f"Q_MEDS answered 'no' but regular current medication present: {meds[0]!r}")
    for f in found:
        if not any(normalise_ws(f.anchor_text) in m for m in meds):
            errors.append(f"Q_MEDS finding anchor is not in a regular, current, non-supplement medication line: "
                          f"{f.anchor_text!r}")
    return errors


def check_q_hosp(spec: CaseSpec, k: Knowledge) -> list[str]:
    """With Q_HOSP answered "no": an admission inside the window needs a Q_HOSP finding."""
    if spec.answer("Q_HOSP") != "no":
        return []
    window = k.questions["Q_HOSP"].lookback.explicit.window_days
    recent = [d for d in spec.documents if isinstance(d.content, DischargeContent)
              and (spec.proposal_date - d.content.admission_date).days <= window]
    has = any(f.question_id == "Q_HOSP" for f in spec.expected.findings)
    if recent and not has:
        return [f"Q_HOSP answered 'no' but {recent[0].doc_id} records an admission within the window"]
    return []


def drug_in(anchor: str, k: Knowledge) -> str | None:
    """Generic drug named in an anchor, matched on whole-word aliases."""
    for name, drug in k.drugs.items():
        if any(re.search(rf"\b{re.escape(a)}\b", anchor, re.IGNORECASE) for a in drug.aliases):
            return name
    return None


def is_stale(spec: CaseSpec, f: ExpectedFinding, k: Knowledge) -> bool:
    """Stale per questions.yaml, using the oldest document that contains the anchor."""
    q = k.questions[f.question_id]
    if q.lookback is None:
        return False
    window = getattr(q.lookback, f.strength)
    if window.window_days is None:
        return False
    oldest = min(evidence_date(d, f.question_id) for d in docs_containing(spec, f.anchor_text))
    return (spec.proposal_date - oldest).days > window.window_days


def evidence_date(doc: SpecDocument, question_id: str) -> date:
    """Q_HOSP is measured from the admission date (questions.yaml); everything else from the document date."""
    if question_id == "Q_HOSP" and isinstance(doc.content, DischargeContent):
        return doc.content.admission_date
    return doc.date


def implied_ambiguity(spec: CaseSpec, f: ExpectedFinding, drug: str, k: Knowledge) -> str:
    """Drug ambiguity for this applicant (Decision 30), using the patient's age on the document."""
    doc = min(docs_containing(spec, f.anchor_text), key=lambda d: d.date)
    return k.drugs[drug].ambiguity_for(spec.applicant.sex, doc.content.patient.age)


def check_policy(spec: CaseSpec, k: Knowledge) -> list[str]:
    """Recompute the expected verdict from the expected findings under SPEC §6.3."""
    errors: list[str] = []
    level = [f for f in spec.expected.findings if f.question_id != "Q_MEDS"]
    meds = [f for f in spec.expected.findings if f.question_id == "Q_MEDS"]
    for f in spec.expected.findings:
        q = k.questions[f.question_id]
        if q.lookback and is_stale(spec, f, k) and getattr(q.lookback, f.strength).outside == "ignore":
            errors.append(f"{f.question_id} finding is outside the question's window; it should not be expected")
    supports_ldn = []
    for f in level:
        if is_stale(spec, f, k):
            continue
        if f.strength == "explicit":
            supports_ldn.append(f)
        elif f.strength == "implied":
            drug = drug_in(f.anchor_text, k)
            if drug is None:
                errors.append(f"implied finding anchor names no drug in the map: {f.anchor_text!r}")
            elif implied_ambiguity(spec, f, drug, k) == "low":
                supports_ldn.append(f)
    if supports_ldn:
        policy: Verdict = "likely_non_disclosure"
    elif level or meds:
        policy = "refer"
    else:
        policy = "clear"
    if spec.expected.verdict != policy:
        errors.append(f"expected verdict {spec.expected.verdict!r} but §6.3 gives {policy!r} "
                      "for the expected findings")
    return errors


class SpecError(ValueError):
    pass


def validate_spec(spec: CaseSpec, k: Knowledge | None = None) -> None:
    k = k or load_knowledge()
    errors = (check_names_and_patients(spec) + check_anchors(spec) + check_declared_no(spec)
              + check_risk_notes(spec, k) + check_strength_by_kind(spec, k)
              + check_q_meds(spec, k) + check_q_hosp(spec, k))
    if not errors:  # the policy check needs anchors that resolve
        errors += check_policy(spec, k)
    if errors:
        raise SpecError(f"{spec.case_id}: " + "; ".join(errors))


def load_spec(path: Path) -> CaseSpec:
    with open(path) as f:
        spec = CaseSpec.model_validate(yaml.safe_load(f))
    if path.stem != spec.case_id:
        raise SpecError(f"{path.name}: case_id {spec.case_id} does not match the file name")
    validate_spec(spec)
    return spec


def spec_paths(specs_dir: Path = SPECS_DIR) -> list[Path]:
    return sorted(specs_dir.glob("C*.yaml"))


def load_all_specs(specs_dir: Path = SPECS_DIR) -> list[CaseSpec]:
    return [load_spec(p) for p in spec_paths(specs_dir)]
