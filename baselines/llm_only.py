"""llm_only baseline (SPEC §8.1, Decision 84): one structured Ollama call per case.

Input: the same ingested document text hybrid sees, the proposal date, applicant age and sex, and the
declarations. The prompt states §6 in words (strengths, windows, verdict rules) but has no thresholds
table and no drug map. Output: LLMCaseOutput (findings, then verdict).

The verdict is used exactly as returned. Findings go through the same §6.2 filter (compare.apply_declarations)
and verify, only to set dropped_reason for finding metrics. One retry on a schema failure (as extract);
a second failure gives verdict refer with reason "model output failed" and every doc_id in
failed_documents (Decision 82c). All data is synthetic. Not medical advice.
"""

import hashlib
import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Sequence

from evident.compare import apply_declarations
from evident.config import LLMConfig
from evident.decide import apply_floor
from evident.llm import LLMError, SchemaValidationError, chat_structured
from evident.models import CaseResult, DocumentText, Finding, LLMCaseOutput, ProposalForm
from evident.verify import verify_findings

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "llm_only.md"
FIX_NOTE = ("Your previous reply did not match the JSON schema ({error}). Reply again with only the JSON object, "
            "matching the schema exactly.")


@lru_cache(maxsize=1)
def prompt_text() -> str:
    return PROMPT_PATH.read_text()


def prompt_version(text: str | None = None) -> str:
    m = re.search(r"prompt_version:\s*([\w.-]+)", text or prompt_text())
    if not m:
        raise ValueError("llm_only.md has no prompt_version line")
    return m.group(1)


def prompt_sha256(text: str | None = None) -> str:
    return hashlib.sha256((text or prompt_text()).encode()).hexdigest()


def _strip_descriptions(node):
    if isinstance(node, dict):
        return {k: _strip_descriptions(v) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [_strip_descriptions(v) for v in node]
    return node


def system_message() -> str:
    schema = json.dumps(_strip_descriptions(LLMCaseOutput.model_json_schema()), ensure_ascii=False)
    return f"{prompt_text().rstrip()}\n\n## JSON schema\n\n{schema}\n"


def user_message(form: ProposalForm, docs: Sequence[DocumentText]) -> str:
    decl = "\n".join(f"- {d.question_id}: {d.answer}" + (f" ({d.details})" if d.details else "")
                     for d in form.declarations)
    parts = [f"Proposal date: {form.proposal_date.isoformat()}",
             f"Applicant: {form.applicant.age} years, {form.applicant.sex}",
             f"Declarations:\n{decl}", ""]
    for d in docs:
        parts += [f"=== DOCUMENT {d.doc_id} ({d.doc_type}) START ===", d.text, f"=== DOCUMENT {d.doc_id} END ===", ""]
    return "\n".join(parts)


def render_messages(form: ProposalForm, docs: Sequence[DocumentText]) -> list[dict[str, str]]:
    return [{"role": "system", "content": system_message()}, {"role": "user", "content": user_message(form, docs)}]


def _short(err: Exception, limit: int = 300) -> str:
    return " ".join(str(err).split())[:limit]


def call(form: ProposalForm, docs: Sequence[DocumentText], cfg: LLMConfig, seed: int) -> dict:
    """{"output": LLMCaseOutput | None, "raw": [...], "error", "latency_ms", "prompt_tokens", "completion_tokens"}."""
    messages = render_messages(form, docs)
    out: dict = {"output": None, "raw": [], "error": None, "latency_ms": 0, "prompt_tokens": None,
                 "completion_tokens": None, "attempts": 0}
    for attempt in (1, 2):
        out["attempts"] = attempt
        try:
            resp = chat_structured(messages, LLMCaseOutput, cfg, seed=seed)
        except SchemaValidationError as e:
            out["raw"].append(e.raw)
            out["latency_ms"] += e.latency_ms
            out["error"] = f"schema: {_short(e)}"
            messages = messages + [{"role": "assistant", "content": e.raw},
                                   {"role": "user", "content": FIX_NOTE.format(error=_short(e, 200))}]
            continue
        except LLMError as e:
            out["error"] = f"transport: {_short(e)}"
            return out
        out["raw"].append(resp.raw)
        out["latency_ms"] += resp.latency_ms
        out.update(output=resp.parsed, error=None, prompt_tokens=resp.prompt_tokens,
                   completion_tokens=resp.completion_tokens)
        return out
    return out


def to_findings(output: LLMCaseOutput) -> list[Finding]:
    """Strength as the model gave it; ambiguity and staleness are unknown for llm_only."""
    return [Finding(question_id=f.question_id, condition=f.condition, strength=f.strength, evidence=f.evidence,
                    reasoning=f.reasoning) for f in output.findings]


def run_llm_only(form: ProposalForm, docs: Sequence[DocumentText], cfg: LLMConfig, *, run_idx: int,
                 seed: int) -> tuple[CaseResult, dict]:
    c = call(form, docs, cfg, seed)
    t = time.perf_counter()
    unreadable = [d.doc_id for d in docs if not d.readable]
    common = dict(case_id=form.case_id, system="llm_only", run_idx=run_idx, unreadable_documents=unreadable,
                  prompt_tokens=c["prompt_tokens"], completion_tokens=c["completion_tokens"])
    if c["output"] is None:
        verdict, reason = apply_floor("clear", "no output", [], [d.doc_id for d in docs],
                                      failed_label="model output failed")
        result = CaseResult(verdict=verdict, findings=[], verdict_reason=f"{reason}; {c['error']}",
                            failed_documents=[d.doc_id for d in docs], latency_ms=c["latency_ms"], **common)
    else:
        texts = {d.doc_id: d.text for d in docs}
        findings = verify_findings(apply_declarations(to_findings(c["output"]), form), texts)
        code_ms = (time.perf_counter() - t) * 1000
        result = CaseResult(verdict=c["output"].verdict, findings=findings, verdict_reason="model verdict, used as given",
                            latency_ms=int(c["latency_ms"] + code_ms), **common)
    trace = {"raw": c["raw"], "attempts": c["attempts"], "error": c["error"]}
    return result, trace
