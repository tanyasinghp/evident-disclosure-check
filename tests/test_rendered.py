"""Rendered documents (M3): anchors and content survive rendering, footer and boilerplate are
present, no "(invented)" marker is printed, and output is deterministic.

Anchors are checked on the clean PDFs only (whitespace-collapsed, Decision 24). OCR recovery on
scans is reported by scripts/render_check.py and never fails a test.
"""

import re
import warnings

import pytest

warnings.filterwarnings("ignore", category=FutureWarning)

from evident.knowledge import load_knowledge  # noqa: E402
from evident.render import (  # noqa: E402
    boilerplate,
    collapse,
    expected_strings,
    extract_text,
    rasterise,
    write_pdf,
    write_scans,
)
from evident.specs import docs_containing, drug_in, lab_test_in, load_all_specs  # noqa: E402

pytestmark = pytest.mark.render
SPECS = load_all_specs()
DOCS = [(s, d) for s in SPECS for d in s.documents]
K = load_knowledge()


@pytest.fixture(scope="session")
def rendered(tmp_path_factory):
    out = tmp_path_factory.mktemp("pdf")
    pages = {}
    for s, d in DOCS:
        pdf = write_pdf(s, d, out / f"{d.doc_id}.pdf")
        pages[d.doc_id] = extract_text(pdf)
    return out, pages


def _text(rendered, doc_id):
    return collapse(" ".join(rendered[1][doc_id]))


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.case_id)
def test_every_anchor_in_rendered_text(rendered, spec):
    anchors = [f.anchor_text for f in spec.expected.findings] + [r.anchor_text for r in spec.expected.risk_notes]
    for a in anchors:
        docs = docs_containing(spec, a)
        assert any(collapse(a) in _text(rendered, d.doc_id) for d in docs), f"{spec.case_id}: {a!r} not rendered"


@pytest.mark.parametrize("spec,doc", DOCS, ids=[d.doc_id for _, d in DOCS])
def test_content_footer_boilerplate(rendered, spec, doc):
    pages = rendered[1][doc.doc_id]
    text = _text(rendered, doc.doc_id)
    for x in expected_strings(doc):
        assert collapse(x) in text, f"{doc.doc_id}: missing {x!r}"
        if len(x) >= 12:
            assert text.count(collapse(x)) == 1, f"{doc.doc_id}: {x!r} printed {text.count(collapse(x))} times"
    bp = boilerplate()
    assert all(collapse(bp["footer"]) in collapse(p) for p in pages), f"{doc.doc_id}: footer missing on a page"
    assert all(collapse(b) in text for b in bp[doc.doc_type]), f"{doc.doc_id}: boilerplate missing"
    assert "(invented)" not in text
    assert len(pages) <= 2, f"{doc.doc_id}: {len(pages)} pages"


@pytest.mark.parametrize("spec,doc", DOCS, ids=[d.doc_id for _, d in DOCS])
def test_template_text_has_no_alias(rendered, spec, doc):
    """Whatever the template adds (labels, headers, boilerplate) must not name a lab test, drug
    or supplement: only spec content may."""
    residual = _text(rendered, doc.doc_id)
    for x in sorted(expected_strings(doc), key=len, reverse=True):
        residual = residual.replace(collapse(x), " ")
    assert lab_test_in(residual, K) is None, f"{doc.doc_id}: lab alias in template text: {residual!r}"
    assert drug_in(residual, K) is None, f"{doc.doc_id}: drug alias in template text"
    sup = K.questions["Q_MEDS"].excluded_supplements
    assert not any(re.search(rf"\b{re.escape(w)}\b", residual, re.IGNORECASE) for w in sup), doc.doc_id


def test_pdf_render_is_deterministic(tmp_path):
    s, d = next((s, d) for s, d in DOCS if d.doc_type == "discharge_summary")
    a = write_pdf(s, d, tmp_path / "a.pdf").read_bytes()
    b = write_pdf(s, d, tmp_path / "b.pdf").read_bytes()
    assert a == b


def test_scan_degradation_is_deterministic(tmp_path, monkeypatch):
    import evident.render as r
    s, d = next((s, d) for s, d in DOCS if d.render == "scan")
    pdf = write_pdf(s, d, tmp_path / "clean.pdf")
    monkeypatch.setattr(r, "SCAN_DIR", tmp_path / "s1")
    a = [p.read_bytes() for p in write_scans(s, d, pdf, 42)]
    monkeypatch.setattr(r, "SCAN_DIR", tmp_path / "s2")
    b = [p.read_bytes() for p in write_scans(s, d, pdf, 42)]
    assert a == b and len(a) == len(rasterise(pdf))


def test_every_scan_has_exactly_one_profile():
    from evident.render import scan_profile
    scans = [(s, d) for s, d in DOCS if d.render == "scan"]
    assert len(scans) == 3
    assert sorted(scan_profile(s, d) for s, d in scans) == ["handwritten_style", "low_contrast", "skewed_scan"]
