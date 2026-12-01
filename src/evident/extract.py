"""Stage 2 — extract (SPEC §4). One LLM call per document → DocumentExtraction.

- The prompt receives the document text only: no declarations, applicant age or sex, or proposal
  date (Decision 67). `render_messages` takes a DocumentText and nothing else.
- The LLM copies text as printed. Code fills span.doc_id and parses dates, ages and values
  (Decision 62). Strength, thresholds, drug lookup and windows are not asked of the LLM (normalise.py).
- Schema failure: one retry with the same seed, adding the invalid reply and a short note; if it
  fails again, or on a transport failure, the document is marked failed and kept (Decision 70).

Must not import evident.specs. All data is synthetic. Not medical advice.
"""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from evident.config import LLMConfig
from evident.llm import LLMError, SchemaValidationError, chat_structured
from evident.models import (
    Assertion,
    Condition,
    DocumentExtraction,
    DocumentText,
    ExtractedFact,
    FactKind,
    SourceSpan,
)
from evident.normalise import parse_age, parse_date, parse_number

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "extract.md"
DOC_START = "=== DOCUMENT TEXT START ==="
DOC_END = "=== DOCUMENT TEXT END ==="
FIX_NOTE = ("Your previous reply did not match the JSON schema ({error}). Reply again with only the "
            "corrected JSON for the same document.")


class LLMFact(BaseModel):
    """What the LLM returns per fact. Everything is copied as printed; code parses it. Every field is
    required (null allowed): Ollama's grammar lets the model skip optional fields."""
    kind: FactKind
    quote: str
    name: str
    value: str | None
    unit: str | None
    ref_range: str | None
    date: str | None
    assertion: Assertion
    condition: Condition | None
    indication: str | None


class LLMExtraction(BaseModel):
    # facts first: the header is written after the model has gone through the document (extract-v3).
    facts: list[LLMFact]
    document_date: str | None
    patient_age: str | None
    patient_sex: Literal["F", "M"] | None


@lru_cache(maxsize=1)
def prompt_text() -> str:
    """Read once per process, so editing extract.md can never change the prompt part-way through a run
    (the run's meta.json hash then describes every call)."""
    return PROMPT_PATH.read_text()


def prompt_version(text: str | None = None) -> str:
    m = re.search(r"prompt_version:\s*([\w.-]+)", text or prompt_text())
    if not m:
        raise ValueError("extract.md has no prompt_version line")
    return m.group(1)


def prompt_sha256(text: str | None = None) -> str:
    return hashlib.sha256((text or prompt_text()).encode()).hexdigest()


def schema_text() -> str:
    """The output JSON schema, appended to the system message so the model sees field names and allowed
    values (Ollama's `format=` only constrains decoding). It carries no thresholds, drug map or lexicon."""
    return json.dumps(_strip_descriptions(LLMExtraction.model_json_schema()), ensure_ascii=False)


def _strip_descriptions(node):
    """Drop `description` keys (model docstrings) so only field names, types and allowed values reach the model."""
    if isinstance(node, dict):
        return {k: _strip_descriptions(v) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [_strip_descriptions(v) for v in node]
    return node


def system_message() -> str:
    return f"{prompt_text().rstrip()}\n\n## JSON schema\n\n{schema_text()}\n"


def render_messages(doc: DocumentText) -> list[dict[str, str]]:
    """System message = extract.md + the output schema; user message = the document text between fixed
    markers. Nothing about the applicant or the proposal form (Decision 67)."""
    return [{"role": "system", "content": system_message()},
            {"role": "user", "content": f"{DOC_START}\n{doc.text}\n{DOC_END}"}]


def to_fact(f: LLMFact, doc_id: str) -> ExtractedFact:
    d = parse_date(f.date)
    return ExtractedFact(kind=f.kind, name=f.name, value=parse_number(f.value), value_text=f.value,
                         unit=f.unit, ref_range=f.ref_range, date=d.isoformat() if d else None,
                         assertion=f.assertion, condition=f.condition, indication=f.indication,
                         span=SourceSpan(doc_id=doc_id, quote=f.quote))


def to_extraction(out: LLMExtraction, doc_id: str) -> DocumentExtraction:
    return DocumentExtraction(
        doc_id=doc_id,
        document_date_text=out.document_date, document_date=parse_date(out.document_date),
        patient_age_text=out.patient_age, patient_age=parse_age(out.patient_age),
        patient_sex=out.patient_sex,
        facts=[to_fact(f, doc_id) for f in out.facts],
    )


def _short(err: Exception, limit: int = 300) -> str:
    return " ".join(str(err).split())[:limit]


def extract_document(doc: DocumentText, cfg: LLMConfig, *, seed: int,
                     temperature: float | None = None) -> DocumentExtraction:
    messages = render_messages(doc)
    raws: list[str] = []
    latency = 0
    for attempt in (1, 2):
        try:
            resp = chat_structured(messages, LLMExtraction, cfg, temperature=temperature, seed=seed)
        except SchemaValidationError as e:
            raws.append(e.raw)
            latency += e.latency_ms
            if attempt == 1:
                messages = messages + [{"role": "assistant", "content": e.raw},
                                       {"role": "user", "content": FIX_NOTE.format(error=_short(e, 200))}]
                continue
            return DocumentExtraction(doc_id=doc.doc_id, failed=True, error=f"schema: {_short(e)}",
                                      attempts=attempt, raw=raws, latency_ms=latency)
        except LLMError as e:
            return DocumentExtraction(doc_id=doc.doc_id, failed=True, error=f"transport: {_short(e)}",
                                      attempts=attempt, raw=raws, latency_ms=latency)
        raws.append(resp.raw)
        latency += resp.latency_ms
        ex = to_extraction(resp.parsed, doc.doc_id)
        return ex.model_copy(update={"attempts": attempt, "raw": raws, "latency_ms": latency,
                                     "prompt_tokens": resp.prompt_tokens,
                                     "completion_tokens": resp.completion_tokens})
    raise AssertionError("unreachable")
