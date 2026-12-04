"""verify.py finding-level checks (§6.2 step 2; strict per M5 A2). All data is synthetic."""

from evident.models import Finding, SourceSpan
from evident.verify import verify_finding, verify_findings

TEXTS = {"D1": "Tab. Telmisartan 40 mg — 1 OD x 30 days\nHbA1c 7.2 %", "D2": "k/c/o T2DM"}


def f(*spans, dropped=None):
    return Finding(question_id="Q_DIABETES", condition="diabetes", strength="explicit", reasoning="t",
                   evidence=[SourceSpan(doc_id=d, quote=q) for d, q in spans], dropped_reason=dropped)


def test_all_spans_found():
    v = verify_finding(f(("D1", "HbA1c 7.2 %"), ("D2", "k/c/o T2DM")), TEXTS)
    assert v.verified and v.span_verified == [True, True]


def test_one_bad_span_fails_the_finding():
    v = verify_finding(f(("D1", "HbA1c 7.2 %"), ("D2", "Type 1 DM since 2010")), TEXTS)
    assert not v.verified and v.span_verified == [True, False]


def test_quote_in_a_different_document_fails():
    assert not verify_finding(f(("D1", "k/c/o T2DM")), TEXTS).verified


def test_unknown_doc_id_and_no_evidence_fail():
    assert verify_finding(f(("D9", "HbA1c 7.2 %")), TEXTS).span_verified == [False]
    assert not verify_finding(f(), TEXTS).verified


def test_normalised_dash_and_spacing_pass():
    assert verify_finding(f(("D1", "Tab. Telmisartan 40 mg - 1 OD  x 30 days")), TEXTS).verified


def test_unverified_dropped_only_if_not_already_dropped():
    out = verify_findings([f(("D1", "made up")), f(("D1", "made up"), dropped="declared_yes"),
                           f(("D1", "HbA1c 7.2 %"))], TEXTS)
    assert [x.dropped_reason for x in out] == ["unverified", "declared_yes", None]
    assert [x.verified for x in out] == [False, False, True]
