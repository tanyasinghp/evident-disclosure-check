"""baselines/llm_only.py with a fake model (no Ollama). All data is synthetic. Not medical advice."""

import re
from datetime import date

import pytest

import baselines.llm_only as lo
from evident.config import load_config
from evident.knowledge import load_knowledge
from evident.llm import LLMError, LLMResponse, SchemaValidationError
from evident.models import Applicant, Declaration, DocumentText, LLMCaseOutput, ProposalForm

CFG = load_config().llm
K = load_knowledge()
FORM = ProposalForm(case_id="X", proposal_date=date(2026, 11, 1), applicant=Applicant(age=45, sex="M"),
                    declarations=[Declaration(question_id="Q_DIABETES", answer="no"),
                                  Declaration(question_id="Q_HTN", answer="yes")])
DOCS = [DocumentText(doc_id="X-D1", doc_type="prescription", text="Date: 03-Oct-2026\nk/c/o T2DM\nk/c/o HTN\nBP: 150/96 mmHg")]


def reply(findings, verdict):
    return LLMCaseOutput.model_validate({"findings": findings, "verdict": verdict})


def finding(q, cond, quote, strength="explicit"):
    return {"question_id": q, "condition": cond, "strength": strength, "reasoning": "r",
            "evidence": [{"doc_id": "X-D1", "quote": quote}]}


def fake(outputs):
    calls = []

    def f(messages, schema, cfg, *, temperature=None, seed=None):
        calls.append((messages, seed))
        o = outputs[len(calls) - 1]
        if isinstance(o, Exception):
            raise o
        return LLMResponse(parsed=o, raw=o.model_dump_json(), latency_ms=50, prompt_tokens=800, completion_tokens=90,
                           attempts=1)
    return f, calls


def test_verdict_used_as_given_and_findings_filtered(monkeypatch):
    out = reply([finding("Q_DIABETES", "diabetes", "k/c/o T2DM"), finding("Q_HTN", "hypertension", "k/c/o HTN"),
                 finding("Q_DIABETES", "diabetes", "Type 1 DM since 2010")], "refer")
    f, calls = fake([out])
    monkeypatch.setattr(lo, "chat_structured", f)
    r, trace = lo.run_llm_only(FORM, DOCS, CFG, run_idx=2, seed=44)
    assert r.verdict == "refer" and r.verdict_reason == "model verdict, used as given"   # not recomputed to likely
    assert [x.dropped_reason for x in r.findings] == [None, "declared_yes", "unverified"]
    assert r.run_idx == 2 and calls[0][1] == 44 and r.prompt_tokens == 800 and trace["attempts"] == 1


def test_schema_failure_twice_gives_refer_floor(monkeypatch):
    err = SchemaValidationError("bad", raw="{}", latency_ms=10)
    f, calls = fake([err, err])
    monkeypatch.setattr(lo, "chat_structured", f)
    r, trace = lo.run_llm_only(FORM, DOCS, CFG, run_idx=0, seed=42)
    assert r.verdict == "refer" and r.failed_documents == ["X-D1"] and "model output failed" in r.verdict_reason
    assert len(calls) == 2 and trace["error"].startswith("schema") and r.findings == []


def test_retry_succeeds(monkeypatch):
    f, calls = fake([SchemaValidationError("bad", raw="{", latency_ms=10), reply([], "clear")])
    monkeypatch.setattr(lo, "chat_structured", f)
    r, trace = lo.run_llm_only(FORM, DOCS, CFG, run_idx=0, seed=42)
    assert r.verdict == "clear" and trace["attempts"] == 2 and "did not match" in calls[1][0][-1]["content"]


def test_transport_failure(monkeypatch):
    f, _ = fake([LLMError("down")])
    monkeypatch.setattr(lo, "chat_structured", f)
    r, trace = lo.run_llm_only(FORM, DOCS, CFG, run_idx=0, seed=42)
    assert r.verdict == "refer" and r.failed_documents == ["X-D1"] and trace["error"].startswith("transport")


def test_user_message_has_form_and_documents():
    u = lo.user_message(FORM, DOCS)
    assert "Proposal date: 2026-11-01" in u and "- Q_HTN: yes" in u and "45 years, M" in u
    assert "=== DOCUMENT X-D1 (prescription) START ===" in u and "k/c/o T2DM" in u


def test_prompt_has_no_drug_map_and_no_thresholds():
    """Decision 84: §6 in words, but no thresholds table and no drug map."""
    s = lo.system_message()
    assert not [a for d in K.drugs.values() for a in d.aliases
                if re.search(rf"(?<![A-Za-z]){re.escape(a)}(?![A-Za-z])", s, re.IGNORECASE)]
    bounds = {b for t in K.lab_tests.values() for band in t.bands for b in (band.from_, band.below) if b is not None}
    numbers = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)}
    assert not numbers & bounds, numbers & bounds


def test_prompt_version():
    assert lo.prompt_version() == "llm-only-v2" and len(lo.prompt_sha256()) == 64


@pytest.mark.parametrize("q", ["Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_THYROID", "Q_LIVER", "Q_MEDS", "Q_HOSP", "Q_TOBACCO"])
def test_prompt_lists_every_question(q):
    assert f"- {q}:" in lo.prompt_text()


def test_prompt_names_no_case():
    assert not re.search(r"\bC\d{3}\b", lo.system_message())
