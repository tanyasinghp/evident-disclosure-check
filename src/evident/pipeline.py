"""The 6-stage pipeline (SPEC §4): ingest → extract → normalise → compare → verify → decide.

The extract stage is pluggable:
  - LLMExtractor: one Ollama call per document (hybrid, end to end; M6).
  - StoredExtractor: replays a saved extract run (runs/extract_*/extractions.jsonl) with no LLM call (M5).
  - baselines.rules_only.RegexExtractor: regex over the ingested text, no LLM (rules_only).
Everything after extract is shared. This module sees only the proposal form and the documents; it never
reads case specs (a test checks the imports). All data is synthetic. Not medical advice.
"""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, Sequence

from evident.compare import compare
from evident.config import Config, LLMConfig
from evident.decide import decide
from evident.extract import extract_document
from evident.ingest import InputDocument, ingest_document
from evident.knowledge import Knowledge, load_knowledge
from evident.models import CaseResult, DocumentExtraction, DocumentText, NormalisedDocument, ProposalForm
from evident.normalise import normalise_document
from evident.verify import verify_findings


class Extractor(Protocol):
    def __call__(self, doc: DocumentText, *, run_idx: int, seed: int) -> DocumentExtraction: ...


@dataclass
class LLMExtractor:
    cfg: LLMConfig

    def __call__(self, doc: DocumentText, *, run_idx: int, seed: int) -> DocumentExtraction:
        return extract_document(doc, self.cfg, seed=seed)


@dataclass
class StoredExtractor:
    """Replays a saved extract run. A missing (run_idx, doc_id) is an error, never a silent empty doc."""
    run_dir: Path
    rows: dict[tuple[int, str], DocumentExtraction] = field(init=False)
    texts: dict[str, DocumentText] = field(init=False)
    seeds: dict[int, int] = field(init=False)

    def __post_init__(self) -> None:
        self.rows, self.seeds = {}, {}
        for line in (self.run_dir / "extractions.jsonl").read_text().splitlines():
            r = json.loads(line)
            self.rows[(r["run_idx"], r["doc_id"])] = DocumentExtraction.model_validate(r["extraction"])
            self.seeds[r["run_idx"]] = r["seed"]
        ingest = json.loads((self.run_dir / "ingest.json").read_text())
        self.texts = {k: DocumentText.model_validate(v) for k, v in ingest.items()}

    def __call__(self, doc: DocumentText, *, run_idx: int, seed: int) -> DocumentExtraction:
        if self.seeds.get(run_idx) != seed:
            raise ValueError(f"stored run_idx {run_idx} used seed {self.seeds.get(run_idx)}, not {seed}")
        return self.rows[(run_idx, doc.doc_id)]


@dataclass
class CaseRun:
    result: CaseResult
    extractions: list[DocumentExtraction]
    normalised: list[NormalisedDocument]
    doc_texts: dict[str, str]


def run_documents(form: ProposalForm, docs: Sequence[DocumentText], extractor: Extractor, *,
                  system: str, run_idx: int, seed: int, k: Knowledge | None = None,
                  extra_ms: int = 0) -> CaseRun:
    """Stages 2-6 on ingested documents. Unreadable documents are not extracted (§6.0: they give no
    findings); a failed extraction gives no findings and a refer floor (M5 A6)."""
    k = k or load_knowledge()
    unreadable = [d.doc_id for d in docs if not d.readable]
    extractions: list[DocumentExtraction] = []
    normalised: list[NormalisedDocument] = []
    code_ms = 0.0
    for d in docs:
        if not d.readable:
            continue
        ex = extractor(d, run_idx=run_idx, seed=seed)
        extractions.append(ex)
        if not ex.failed:
            t = time.perf_counter()
            normalised.append(normalise_document(ex, d, form, k))
            code_ms += (time.perf_counter() - t) * 1000
    failed = [ex.doc_id for ex in extractions if ex.failed]
    t = time.perf_counter()
    texts = {d.doc_id: d.text for d in docs}
    findings, notes = compare(normalised, form, k)
    findings = verify_findings(findings, texts)
    verdict, reason = decide(findings, unreadable, failed)
    code_ms += (time.perf_counter() - t) * 1000
    tokens = [(ex.prompt_tokens, ex.completion_tokens) for ex in extractions]
    result = CaseResult(
        case_id=form.case_id, system=system, run_idx=run_idx, verdict=verdict, findings=findings,
        risk_notes=notes, unreadable_documents=unreadable, verdict_reason=reason, failed_documents=failed,
        latency_ms=int(sum(ex.latency_ms for ex in extractions) + code_ms + extra_ms),
        prompt_tokens=_sum_or_none([p for p, _ in tokens]), completion_tokens=_sum_or_none([c for _, c in tokens]))
    return CaseRun(result, extractions, normalised, texts)


def ingest_all(documents: Sequence[InputDocument], cfg: Config) -> tuple[list[DocumentText], int]:
    t = time.perf_counter()
    docs = [ingest_document(d, cfg.ingest) for d in documents]
    return docs, int((time.perf_counter() - t) * 1000)


def run_case(form: ProposalForm, documents: Sequence[InputDocument], cfg: Config, extractor: Extractor, *,
             system: str, run_idx: int, seed: int, k: Knowledge | None = None) -> CaseRun:
    """End to end from document files (M6). Ingest time is included in latency."""
    docs, ingest_ms = ingest_all(documents, cfg)
    return run_documents(form, docs, extractor, system=system, run_idx=run_idx, seed=seed, k=k, extra_ms=ingest_ms)


def _sum_or_none(xs: list[int | None]) -> int | None:
    vals = [x for x in xs if x is not None]
    return sum(vals) if vals else None
