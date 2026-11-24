import pytest
from pydantic import ValidationError

from evident.config import load_config
from evident.models import CaseResult, Finding, LLMCaseOutput, SourceSpan


def test_config_loads():
    cfg = load_config()
    assert cfg.llm.model
    assert cfg.mini.temperatures[0] == cfg.llm.temperature
    assert cfg.mini.k_runs >= 1


def test_case_result_roundtrip():
    r = CaseResult(
        case_id="X", system="llm_only", run_idx=0, verdict="clear", findings=[], latency_ms=1,
    )
    assert CaseResult.model_validate_json(r.model_dump_json()) == r


def test_rejects_unknown_question_id():
    with pytest.raises(ValidationError):
        Finding(question_id="Q_CANCER", condition="x", strength="explicit",
                evidence=[SourceSpan(doc_id="D", quote="q")], reasoning="r")


def test_llm_schema_has_no_code_owned_fields():
    props = LLMCaseOutput.model_json_schema()["$defs"]["LLMFinding"]["properties"]
    assert "verified" not in props
    assert list(LLMCaseOutput.model_json_schema()["properties"]) == ["findings", "verdict"]


def test_condition_must_match_question():
    span = [SourceSpan(doc_id="D", quote="q")]
    Finding(question_id="Q_HTN", condition="hypertension", strength="implied", evidence=span, reasoning="r")
    with pytest.raises(ValidationError, match="does not match Q_HTN"):
        Finding(question_id="Q_HTN", condition="diabetes", strength="implied", evidence=span, reasoning="r")
    with pytest.raises(ValidationError):
        Finding(question_id="Q_HTN", condition="high blood pressure", strength="implied",
                evidence=span, reasoning="r")


def test_condition_map_covers_every_question():
    from typing import get_args
    from evident.models import CONDITION_FOR_QUESTION, Condition, QuestionId
    assert set(CONDITION_FOR_QUESTION) == set(get_args(QuestionId))
    assert sorted(CONDITION_FOR_QUESTION.values()) == sorted(get_args(Condition))


def test_case_result_has_risk_notes_default():
    r = CaseResult(case_id="X", system="hybrid", run_idx=0, verdict="clear", findings=[], latency_ms=1)
    assert r.risk_notes == []
