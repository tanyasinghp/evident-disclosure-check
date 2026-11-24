"""Data model (SPEC §5). Pydantic v2.

The M1/M1b mini experiment uses a frozen pre-§5 copy in experiments/mini/m1_schema.py.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, model_validator

QuestionId = Literal[
    "Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_THYROID",
    "Q_LIVER", "Q_MEDS", "Q_HOSP", "Q_TOBACCO",
]
Verdict = Literal["clear", "refer", "likely_non_disclosure"]
Strength = Literal["explicit", "numeric", "implied"]
Ambiguity = Literal["low", "medium", "high"]

# Fixed vocabulary, one condition per question (Decision 15).
Condition = Literal[
    "diabetes",            # Q_DIABETES  (includes "high blood sugar")
    "hypertension",        # Q_HTN
    "dyslipidemia",        # Q_LIPIDS
    "thyroid_disorder",    # Q_THYROID   (hypo- or hyper-)
    "liver_disorder",      # Q_LIVER     (incl. abnormal LFTs)
    "regular_medication",  # Q_MEDS
    "hospitalisation",     # Q_HOSP
    "tobacco_use",         # Q_TOBACCO
]
CONDITION_FOR_QUESTION: dict[str, str] = {
    "Q_DIABETES": "diabetes",
    "Q_HTN": "hypertension",
    "Q_LIPIDS": "dyslipidemia",
    "Q_THYROID": "thyroid_disorder",
    "Q_LIVER": "liver_disorder",
    "Q_MEDS": "regular_medication",
    "Q_HOSP": "hospitalisation",
    "Q_TOBACCO": "tobacco_use",
}


def check_condition_matches_question(question_id: str, condition: str) -> None:
    expected = CONDITION_FOR_QUESTION[question_id]
    if condition != expected:
        raise ValueError(f"condition {condition!r} does not match {question_id} (expected {expected!r})")


class Declaration(BaseModel):
    question_id: QuestionId
    answer: Literal["yes", "no"]
    details: str | None = None


class Applicant(BaseModel):
    age: int
    sex: Literal["F", "M"]


class ProposalForm(BaseModel):
    case_id: str
    proposal_date: date       # reference date for look-back windows (§6.5)
    applicant: Applicant
    declarations: list[Declaration]


class DocumentText(BaseModel):
    doc_id: str
    doc_type: Literal["lab_report", "prescription", "discharge_summary"]
    text: str
    ocr: bool = False


class SourceSpan(BaseModel):
    doc_id: str
    quote: str


class ExtractedFact(BaseModel):
    kind: Literal["lab", "medication", "diagnosis", "advice", "hospitalisation", "habit"]
    name: str                 # "HbA1c", "Telmisartan", "Type 2 DM"
    value: float | None = None
    unit: str | None = None
    ref_range: str | None = None
    date: str | None = None   # ISO date if present
    span: SourceSpan


class NormalisedFact(ExtractedFact):
    canonical_name: str       # e.g. "hba1c", "fasting_glucose", "telmisartan"
    canonical_value: float | None = None
    canonical_unit: str | None = None
    status: Literal["normal", "borderline", "abnormal", "unknown"] = "unknown"
    implies_conditions: list[Condition] = []
    drug_ambiguity: Ambiguity | None = None   # from drug_condition_map.yaml
    stale: bool = False       # outside the question's look-back window (§6.5)


class Finding(BaseModel):
    question_id: QuestionId
    condition: Condition
    strength: Strength        # set in code (§6.1) for rules_only/hybrid
    evidence: list[SourceSpan]
    reasoning: str
    verified: bool = False
    stale: bool = False
    drug_ambiguity: Ambiguity | None = None   # implied findings only
    dropped_reason: Literal["declared_yes", "not_declared", "unverified"] | None = None

    @model_validator(mode="after")
    def _condition_matches_question(self) -> "Finding":
        check_condition_matches_question(self.question_id, self.condition)
        return self


class CaseResult(BaseModel):
    case_id: str
    system: Literal["rules_only", "llm_only", "hybrid"]
    run_idx: int
    verdict: Verdict
    findings: list[Finding]   # includes dropped findings (dropped_reason set); decide ignores them
    risk_notes: list[str] = []  # e.g. borderline values (§6.4); never change the verdict
    unreadable_documents: list[str] = []   # doc_ids that failed the §6.0 readability check
    # Includes "unreadable document" whenever unreadable_documents is non-empty. §6.0 sets a floor of
    # refer, not a ceiling: clear -> refer; refer and likely_non_disclosure are unchanged.
    verdict_reason: str | None = None
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


# --- llm_only output schema (SPEC §5 note) -----------------------------------
# What the LLM returns. Code-owned fields (verified, stale, dropped_reason,
# run_idx, latency, tokens, system) are absent. Findings come before the verdict.
# The condition must still match the question; a mismatch is a schema failure.

class LLMFinding(BaseModel):
    question_id: QuestionId
    condition: Condition
    strength: Strength
    evidence: list[SourceSpan]
    reasoning: str

    @model_validator(mode="after")
    def _condition_matches_question(self) -> "LLMFinding":
        check_condition_matches_question(self.question_id, self.condition)
        return self


class LLMCaseOutput(BaseModel):
    findings: list[LLMFinding]
    verdict: Verdict
