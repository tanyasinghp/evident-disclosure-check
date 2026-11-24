"""Frozen copy of the data model the M1/M1b mini runs used (before the SPEC §5 rewrite, Decision 15).

M1 asked the LLM for a free-text `condition`. src/evident/models.py now uses the
Condition enum, so the mini experiment keeps its own schema here to stay
reproducible. Class names match the originals: they appear in the JSON schema sent
to Ollama as `format=`, so renaming them would change the request.
Do not edit; tests pin the schema hashes.
"""

from typing import Literal

from pydantic import BaseModel

from evident.models import QuestionId, SourceSpan

Verdict = Literal["clear", "refer", "likely_non_disclosure"]
Strength = Literal["explicit", "numeric", "implied"]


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


class LLMFinding(BaseModel):
    question_id: QuestionId
    condition: str
    strength: Strength
    evidence: list[SourceSpan]
    reasoning: str


class LLMCaseOutput(BaseModel):
    findings: list[LLMFinding]
    verdict: Verdict
