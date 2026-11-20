"""Data model (SPEC §5). Pydantic v2."""

from typing import Literal

from pydantic import BaseModel

QuestionId = Literal[
    "Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_THYROID",
    "Q_LIVER", "Q_MEDS", "Q_HOSP", "Q_TOBACCO",
]
Verdict = Literal["clear", "refer", "likely_non_disclosure"]
Strength = Literal["explicit", "numeric", "implied"]


class Declaration(BaseModel):
    question_id: QuestionId
    answer: Literal["yes", "no"]
    details: str | None = None


class Applicant(BaseModel):
    age: int
    sex: Literal["F", "M"]


class ProposalForm(BaseModel):
    case_id: str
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
    kind: Literal["lab", "medication", "diagnosis", "hospitalisation", "habit"]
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
    implies_conditions: list[str] = []
    stale: bool = False       # older than the look-back window


class Finding(BaseModel):
    question_id: QuestionId
    condition: str
    strength: Strength
    evidence: list[SourceSpan]
    reasoning: str
    verified: bool = False


class CaseResult(BaseModel):
    case_id: str
    system: Literal["rules_only", "llm_only", "hybrid"]
    run_idx: int
    verdict: Verdict
    findings: list[Finding]
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


# --- LLM output schemas -----------------------------------------------------
# What the LLM is asked to return. Code-owned fields (verified, run_idx,
# latency, tokens, system) are deliberately absent: the model never sets them.
# Findings come before the verdict so the model commits to evidence first.

class LLMFinding(BaseModel):
    question_id: QuestionId
    condition: str
    strength: Strength
    evidence: list[SourceSpan]
    reasoning: str


class LLMCaseOutput(BaseModel):
    findings: list[LLMFinding]
    verdict: Verdict
