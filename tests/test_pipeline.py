"""pipeline.py: stored-run replay with no LLM call, failure floor (M5 A6), and the §6.0 unreadable-document
fixtures (SPEC §11 M5): a blank white A4 page and a rendered page blurred at Gaussian radius 6, each paired
with a readable document whose own evidence gives clear / refer / likely_non_disclosure.
Fixtures are drawn here; no dataset files. All data is synthetic. Not medical advice."""

import json
import shutil
from datetime import date

import ollama
import pymupdf
import pytest
from PIL import ImageFilter

from evident.config import load_config
from evident.ingest import InputDocument, rasterise_page
from evident.models import (
    Applicant, Declaration, DocumentExtraction, DocumentText, ExtractedFact, ProposalForm, SourceSpan,
)
from evident.pipeline import StoredExtractor, run_case, run_documents

CFG = load_config()
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
QS = ["Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_THYROID", "Q_LIVER", "Q_MEDS", "Q_HOSP", "Q_TOBACCO"]
FORM = ProposalForm(case_id="X", proposal_date=date(2026, 11, 1), applicant=Applicant(age=45, sex="M"),
                    declarations=[Declaration(question_id=q, answer="no") for q in QS])

HEADER = ["Synthetic Test Clinic", "Dr. A. Example, MBBS", "Date: 03-Oct-2026", "Name: Test Patient   Age/Sex: 45 Y / M"]
FOOTER = ["SYNTHETIC TEST DOCUMENT - NOT A REAL MEDICAL RECORD"]
# Readable documents whose own evidence gives each verdict.
READABLE = {
    "clear": (["c/o mild headache x 3 days", "Tab. Paracetamol 650 mg - 1 SOS x 3 days", "Advised rest"], []),
    "refer": (["c/o fatigue", "BP: 152/96 mmHg", "Advised to recheck BP after 2 weeks"],
              [("lab", "BP", "BP: 152/96 mmHg", {"value_text": "152/96", "unit": "mmHg"})]),
    "likely": (["k/c/o Type 2 DM x 3 years", "Advised diet control"],
               [("diagnosis", "Type 2 DM", "k/c/o Type 2 DM x 3 years", {"condition": "diabetes"})]),
}
EXPECTED = {"clear": "refer", "refer": "refer", "likely": "likely_non_disclosure"}


def text_pdf(path, lines):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)   # A4 points
    for i, line in enumerate(lines):
        page.insert_text((60, 80 + 28 * i), line, fontsize=14, fontname="helv")
    doc.save(path)
    doc.close()
    return path


def blank_pdf(path):
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(path)
    doc.close()
    return path


def blurred_scan(tmp_path, lines):
    with pymupdf.open(text_pdf(tmp_path / "to_blur.pdf", lines)) as d:
        img = rasterise_page(d[0]).filter(ImageFilter.GaussianBlur(6))
    p = tmp_path / "X-D2-p1.png"
    img.save(p)
    return p


class StubExtractor:
    """Returns fixed facts for the readable document; refuses to be called on any other."""

    def __init__(self, facts):
        self.facts, self.calls = facts, []

    def __call__(self, doc, *, run_idx, seed):
        self.calls.append(doc.doc_id)
        assert doc.doc_id == "X-D1", "unreadable documents must not be extracted"
        return DocumentExtraction(doc_id=doc.doc_id, document_date=date(2026, 10, 3), patient_age=45, facts=[
            ExtractedFact(kind=k, name=n, span=SourceSpan(doc_id="X-D1", quote=q), **kw) for k, n, q, kw in self.facts])


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    def refuse(*a, **kw):
        raise AssertionError("no LLM call is allowed in these tests")
    monkeypatch.setattr(ollama, "Client", refuse)


# --- §6.0 fixtures --------------------------------------------------------------------------------------

def unreadable_input(kind, tmp_path):
    if kind == "blank":
        return InputDocument("X-D2", "lab_report", "pdf", (blank_pdf(tmp_path / "blank.pdf"),))
    return InputDocument("X-D2", "lab_report", "scan", (blurred_scan(tmp_path, HEADER + ["HbA1c 7.4 %"] * 6 + FOOTER),))


@needs_tesseract
@pytest.mark.parametrize("unreadable", ["blank", "blur6"])
@pytest.mark.parametrize("evidence", ["clear", "refer", "likely"])
def test_unreadable_document_sets_a_refer_floor(tmp_path, unreadable, evidence):
    lines, facts = READABLE[evidence]
    good = InputDocument("X-D1", "prescription", "pdf", (text_pdf(tmp_path / "good.pdf", HEADER + lines + FOOTER),))
    stub = StubExtractor(facts)
    run = run_case(FORM, [good, unreadable_input(unreadable, tmp_path)], CFG, stub, system="hybrid", run_idx=0, seed=42)
    r = run.result
    assert r.verdict == EXPECTED[evidence], r.verdict_reason
    assert r.unreadable_documents == ["X-D2"] and "unreadable document" in r.verdict_reason
    assert stub.calls == ["X-D1"] and r.failed_documents == []


@needs_tesseract
@pytest.mark.parametrize("evidence", ["clear", "refer", "likely"])
def test_readable_document_alone_gives_its_own_verdict(tmp_path, evidence):
    """Control for the test above: without the unreadable document, the evidence alone decides."""
    lines, facts = READABLE[evidence]
    good = InputDocument("X-D1", "prescription", "pdf", (text_pdf(tmp_path / "good.pdf", HEADER + lines + FOOTER),))
    r = run_case(FORM, [good], CFG, StubExtractor(facts), system="hybrid", run_idx=0, seed=42).result
    own = {"clear": "clear", "refer": "refer", "likely": "likely_non_disclosure"}[evidence]
    assert r.verdict == own and r.unreadable_documents == [] and "unreadable" not in (r.verdict_reason or "")


# --- failed extraction (M5 A6) ------------------------------------------------------------------------

def test_failed_extraction_sets_a_refer_floor():
    docs = [DocumentText(doc_id="X-D1", doc_type="prescription", text="Rx text " * 30)]
    failing = lambda doc, *, run_idx, seed: DocumentExtraction(doc_id=doc.doc_id, failed=True, error="schema: x")
    r = run_documents(FORM, docs, failing, system="hybrid", run_idx=0, seed=42).result
    assert r.verdict == "refer" and r.failed_documents == ["X-D1"] and "extraction failed" in r.verdict_reason


# --- stored replay ---------------------------------------------------------------------------------------

def write_run(tmp_path, quote="k/c/o T2DM x 2 years", seed=42):
    text = f"Synthetic Clinic\nDate: 03-Oct-2026\n{quote}\nTab. Metformin 500 mg 1 BD x 3 months\n"
    doc = DocumentText(doc_id="X-D1", doc_type="prescription", text=text)
    ex = DocumentExtraction(doc_id="X-D1", document_date=date(2026, 10, 3), patient_age=45, latency_ms=1200,
                            prompt_tokens=900, completion_tokens=150, facts=[
        ExtractedFact(kind="diagnosis", name="T2DM", condition="diabetes", span=SourceSpan(doc_id="X-D1", quote=quote))])
    (tmp_path / "ingest.json").write_text(json.dumps({"X-D1": doc.model_dump()}))
    (tmp_path / "extractions.jsonl").write_text(json.dumps(
        {"run_idx": 0, "seed": seed, "case_id": "X", "doc_id": "X-D1", "extraction": ex.model_dump(mode="json")}) + "\n")
    return doc


def test_stored_replay_runs_without_llm(tmp_path):
    doc = write_run(tmp_path)
    stored = StoredExtractor(tmp_path)
    r = run_documents(FORM, [stored.texts["X-D1"]], stored, system="hybrid", run_idx=0, seed=42).result
    assert stored.texts["X-D1"] == doc
    assert r.verdict == "likely_non_disclosure" and r.findings[0].verified and r.findings[0].span_verified == [True]
    assert r.prompt_tokens == 900 and r.completion_tokens == 150 and r.latency_ms >= 1200


def test_stored_replay_checks_the_seed_and_missing_rows(tmp_path):
    write_run(tmp_path)
    stored = StoredExtractor(tmp_path)
    with pytest.raises(ValueError):
        stored(stored.texts["X-D1"], run_idx=0, seed=43)
    with pytest.raises(KeyError):
        stored(stored.texts["X-D1"], run_idx=1, seed=None)


def test_replayed_quote_not_in_document_is_unverified(tmp_path):
    write_run(tmp_path, quote="k/c/o T2DM x 2 years")
    stored = StoredExtractor(tmp_path)
    altered = stored.texts["X-D1"].model_copy(update={"text": "Synthetic Clinic\nDate: 03-Oct-2026\nnothing here\n" * 5})
    r = run_documents(FORM, [altered], stored, system="hybrid", run_idx=0, seed=42).result
    assert r.verdict == "clear" and r.findings[0].dropped_reason == "unverified"


@needs_tesseract
@pytest.mark.parametrize("unreadable", ["blank", "blur6"])
@pytest.mark.parametrize("evidence", ["clear", "refer", "likely"])
def test_unreadable_floor_with_the_real_regex_extractor(tmp_path, unreadable, evidence):
    """Same fixtures through the real rules_only extractor (no stub, no LLM)."""
    from baselines.rules_only import RegexExtractor
    lines, _ = READABLE[evidence]
    good = InputDocument("X-D1", "prescription", "pdf", (text_pdf(tmp_path / "good.pdf", HEADER + lines + FOOTER),))
    r = run_case(FORM, [good, unreadable_input(unreadable, tmp_path)], CFG, RegexExtractor(), system="rules_only",
                 run_idx=0, seed=42).result
    assert r.verdict == EXPECTED[evidence], r.verdict_reason
    assert r.unreadable_documents == ["X-D2"] and "unreadable document" in r.verdict_reason
