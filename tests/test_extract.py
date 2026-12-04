"""extract.py and prompts/extract.md: prompt leak (Decision 63), document-text-only prompt (Decision 67),
schema-failure retry (Decision 70), parsing in code (Decision 62), and the pipeline boundary.
All data is synthetic. Not medical advice."""

import ast
import inspect
import json
import re
from typing import get_args
from pathlib import Path

import pytest

import evident.extract as ex
from evident.config import load_config
from evident.knowledge import load_knowledge
from evident.llm import LLMError, LLMResponse, SchemaValidationError
from evident.models import Condition, DocumentText
from evident.render import TEXT_DIR, fmt_date
from evident.specs import load_all_specs

K = load_knowledge()
CFG = load_config().llm
# The output vocabulary for `condition` (the Condition enum) must reach the model, and some enum values
# are lexicon terms ("diabetes", "hypertension"). Leak tests scan the full system message (extract.md +
# schema) with exactly that one enum list removed; test_only_the_condition_enum_names_lexicon_terms checks
# nothing else in the schema does.
CONDITION_ENUM = json.dumps(list(get_args(Condition)))
SYSTEM = ex.system_message()
PROMPT = SYSTEM.replace(CONDITION_ENUM, "")


def _has(text: str, term: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


# --- prompt leak (Decision 63) ---------------------------------------------------------------------

def test_prompt_names_no_drug_alias():
    hits = [a for d in K.drugs.values() for a in d.aliases if _has(PROMPT, a)]
    assert hits == []


def test_prompt_names_no_lexicon_term():
    assert [t for t in K.conditions.all_terms() if _has(PROMPT, t)] == []


def test_prompt_names_no_supplement():
    assert [t for t in K.questions["Q_MEDS"].excluded_supplements if _has(PROMPT, t)] == []


def _knowledge_numbers() -> set[float]:
    nums: set[float] = set()
    for t in K.lab_tests.values():
        for b in t.bands:
            nums |= {x for x in (b.from_, b.below) if x is not None}
        if t.fallback_range:
            nums |= {x for x in (t.fallback_range.low, t.fallback_range.high) if x is not None}
        if t.borderline_up_to_x_uln:
            nums.add(t.borderline_up_to_x_uln)
    for c in K.conversions:
        nums |= {c.multiply, c.divide, c.add} - {0.0, 1.0}
    for q in K.questions.values():
        if q.lookback:
            nums |= {w.window_days for w in (q.lookback.explicit, q.lookback.implied, q.lookback.numeric) if w.window_days}
        if q.current:
            nums.add(q.current.rx_max_age_days)
        if q.regular_schedule:
            nums.add(q.regular_schedule.min_course_days)
    for d in K.drugs.values():
        if d.max_dose_mg:
            nums.add(d.max_dose_mg)
    return nums


def test_prompt_has_no_cut_off_conversion_or_window_number():
    in_prompt = {float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", PROMPT)}
    assert in_prompt & _knowledge_numbers() == set()


def test_condition_enum_appears_once_and_schema_has_no_descriptions():
    assert SYSTEM.count(CONDITION_ENUM) == 1
    assert '"description"' not in ex.schema_text()


def test_only_the_condition_enum_names_lexicon_terms():
    schema = ex.schema_text().replace(CONDITION_ENUM, "")
    assert [t for t in K.conditions.all_terms() if _has(schema, t)] == []
    assert ex.prompt_text().rstrip() in SYSTEM


def test_prompt_version_and_hash():
    assert re.fullmatch(r"extract-v\d+", ex.prompt_version())
    assert len(ex.prompt_sha256()) == 64


# --- document text only (Decision 67) ---------------------------------------------------------------

def test_render_messages_takes_only_a_document():
    assert list(inspect.signature(ex.render_messages).parameters) == ["doc"]


def test_system_message_is_the_same_for_every_document():
    a = ex.render_messages(DocumentText(doc_id="A", doc_type="lab_report", text="one"))[0]
    b = ex.render_messages(DocumentText(doc_id="B", doc_type="prescription", text="two"))[0]
    assert a == b


SPECS = load_all_specs()


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.case_id)
def test_rendered_prompt_has_no_form_data(spec):
    """Outside the document text itself, the rendered prompt carries no declaration, applicant age or sex,
    or proposal date. The user message is exactly the document text between the markers."""
    for d in spec.documents:
        path = TEXT_DIR / f"{d.doc_id}.txt"
        text = path.read_text() if path.exists() else "\n".join(d.text_lines())
        system, user = ex.render_messages(DocumentText(doc_id=d.doc_id, doc_type=d.doc_type, text=text))
        assert user["content"] == f"{ex.DOC_START}\n{text}\n{ex.DOC_END}"
        sys_text = system["content"]
        assert not re.search(r"\bQ_[A-Z]+\b", sys_text)
        assert not any(_has(sys_text, w) for w in ("proposal", "declared", "declaration", "applicant"))
        assert not any(q.text in sys_text for q in K.questions.values())
        for when in (spec.proposal_date.isoformat(), fmt_date(spec.proposal_date)):
            assert when not in sys_text
        assert not re.search(rf"\b{spec.applicant.age}\s*(Y|yrs?|years)\b", sys_text)
        assert d.doc_id not in sys_text and d.doc_id not in user["content"].replace(text, "")


# --- parsing in code (Decision 62) -------------------------------------------------------------------

def _llm(facts=None, date="08-Dec-2025", age="46 Y", sex="M") -> ex.LLMExtraction:
    return ex.LLMExtraction(facts=facts or [], document_date=date, patient_age=age, patient_sex=sex)


def _fact(**kw) -> ex.LLMFact:
    base = dict(kind="lab", quote="BP: 150/96 mmHg", name="BP", value="150/96", unit="mmHg", ref_range=None,
                date=None, assertion="present", condition=None, indication=None)
    return ex.LLMFact(**(base | kw))


def test_to_extraction_parses_in_code():
    out = ex.to_extraction(_llm([_fact(), _fact(kind="hospitalisation", quote="Admitted on 08-Dec-2025",
                                               name="admission", value=None, unit=None, date="08-Dec-2025")]), "C1-D1")
    assert str(out.document_date) == "2025-12-08" and out.patient_age == 46 and out.document_date_text == "08-Dec-2025"
    bp, hosp = out.facts
    assert bp.value == 150.0 and bp.value_text == "150/96" and bp.span.doc_id == "C1-D1"
    assert hosp.date == "2025-12-08"


def test_missing_header_is_none():
    out = ex.to_extraction(_llm(date=None, age=None, sex=None), "C1-D1")
    assert out.document_date is None and out.patient_age is None


def test_llm_schema_requires_every_field():
    """Ollama's grammar may skip optional fields; every field is required (null allowed)."""
    schema = ex.LLMExtraction.model_json_schema()
    assert set(schema["required"]) == set(schema["properties"])
    fact = schema["$defs"]["LLMFact"]
    assert set(fact["required"]) == set(fact["properties"])
    assert list(schema["properties"])[0] == "facts"


# --- retry policy (Decision 70) -----------------------------------------------------------------------

DOC = DocumentText(doc_id="C1-D1", doc_type="prescription", text="BP: 150/96 mmHg")


def _ok(parsed):
    return LLMResponse(parsed=parsed, raw=parsed.model_dump_json(), latency_ms=5, prompt_tokens=10,
                       completion_tokens=20, attempts=1)


def test_schema_failure_then_success(monkeypatch):
    calls = []

    def fake(messages, schema, cfg, *, temperature=None, seed=None):
        calls.append((list(messages), seed))
        if len(calls) == 1:
            raise SchemaValidationError("bad", raw='{"facts": [', latency_ms=3)
        return _ok(_llm([_fact()]))

    monkeypatch.setattr(ex, "chat_structured", fake)
    out = ex.extract_document(DOC, CFG, seed=42)
    assert not out.failed and out.attempts == 2 and len(out.facts) == 1 and out.raw[0] == '{"facts": ['
    second, seed2 = calls[1]
    assert seed2 == 42 and calls[0][1] == 42
    assert second[-2] == {"role": "assistant", "content": '{"facts": ['}
    assert second[-1]["role"] == "user" and "JSON schema" in second[-1]["content"]
    assert out.latency_ms == 8


def test_two_schema_failures_mark_the_document_failed(monkeypatch):
    def fake(messages, schema, cfg, *, temperature=None, seed=None):
        raise SchemaValidationError("still bad", raw="nope", latency_ms=1)

    monkeypatch.setattr(ex, "chat_structured", fake)
    out = ex.extract_document(DOC, CFG, seed=42)
    assert out.failed and out.attempts == 2 and out.facts == [] and out.raw == ["nope", "nope"]
    assert out.error.startswith("schema:")


def test_transport_failure_marks_the_document_failed(monkeypatch):
    def fake(messages, schema, cfg, *, temperature=None, seed=None):
        raise LLMError("connection refused")

    monkeypatch.setattr(ex, "chat_structured", fake)
    out = ex.extract_document(DOC, CFG, seed=42)
    assert out.failed and out.error.startswith("transport:") and out.doc_id == "C1-D1"


# --- pipeline boundary -------------------------------------------------------------------------------------

SRC = Path(ex.__file__).parent
PIPELINE_FILES = [SRC / f"{m}.py" for m in ("ingest", "extract", "normalise", "compare", "verify", "decide",
                                            "pipeline")] + [SRC.parents[1] / "baselines" / f"{m}.py"
                                                           for m in ("rules_only", "llm_only")]


@pytest.mark.parametrize("path", PIPELINE_FILES, ids=lambda p: p.stem)
def test_pipeline_stage_never_imports_specs(path):
    """Systems see only the proposal form and documents: no specs, labels, renderer or eval code (M4, M5)."""
    imported = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
    banned = {"evident.specs", "evident.case_input", "evident.render"}
    assert not imported & banned and not any(m == "eval" or m.startswith("eval.") for m in imported), imported
