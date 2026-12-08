"""decide.py: §6.3 verdict rules, §6.0 floor, M5 A6 failure floor, and the 50-spec policy test.

The 50-spec test (Decision 81) feeds each spec's EXPECTED findings — built with the pipeline's own
window_for / ambiguity_for / apply_declarations — into decide and checks the spec's expected verdict.
It reads dev and test LABELS to check the policy code against the labelling policy. It is not tuning
and reads no system outputs. All data is synthetic. Not medical advice.
"""

from datetime import date

import pytest

from evident.compare import apply_declarations
from evident.decide import apply_floor, decide, policy_verdict
from evident.knowledge import load_knowledge
from evident.models import Finding, ProposalForm, SourceSpan
from evident.normalise import match_drug, window_for
from evident.specs import DischargeContent, docs_containing, load_all_specs

K = load_knowledge()
COND = {"Q_DIABETES": "diabetes", "Q_HTN": "hypertension", "Q_LIPIDS": "dyslipidemia", "Q_THYROID": "thyroid_disorder",
        "Q_LIVER": "liver_disorder", "Q_MEDS": "regular_medication", "Q_HOSP": "hospitalisation",
        "Q_TOBACCO": "tobacco_use"}


def fd(q="Q_DIABETES", strength="explicit", amb=None, stale=False, dropped=None):
    return Finding(question_id=q, condition=COND[q], strength=strength, evidence=[SourceSpan(doc_id="D", quote="x")],
                   reasoning="t", verified=True, stale=stale, drug_ambiguity=amb, dropped_reason=dropped)


# --- §6.3 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("findings,verdict", [
    ([], "clear"),
    ([fd(strength="explicit")], "likely_non_disclosure"),
    ([fd(strength="implied", amb="low")], "likely_non_disclosure"),
    ([fd(strength="implied", amb="medium")], "refer"),
    ([fd(strength="implied", amb="high")], "refer"),
    ([fd(strength="implied", amb=None)], "refer"),
    ([fd(strength="numeric")], "refer"),
    ([fd(strength="explicit", stale=True)], "refer"),                       # rule 2: all evidence stale
    ([fd(strength="implied", amb="low", stale=True)], "refer"),
    ([fd(strength="explicit", stale=True), fd(strength="explicit")], "likely_non_disclosure"),   # one non-stale span
    ([fd(strength="numeric"), fd(strength="implied", amb="low")], "likely_non_disclosure"),
    ([fd("Q_MEDS")], "refer"),                                              # rule 3: Q_MEDS only
    ([fd("Q_MEDS"), fd(strength="numeric")], "refer"),
    ([fd("Q_MEDS"), fd("Q_HTN", "explicit")], "likely_non_disclosure"),
    ([fd("Q_HOSP")], "likely_non_disclosure"),
    ([fd("Q_TOBACCO", stale=True)], "refer"),
])
def test_policy_verdict(findings, verdict):
    assert policy_verdict(findings)[0] == verdict


@pytest.mark.parametrize("reason", ["declared_yes", "not_declared", "unverified"])
def test_dropped_findings_are_ignored(reason):
    assert policy_verdict([fd(dropped=reason)])[0] == "clear"
    assert policy_verdict([fd(dropped=reason), fd(strength="numeric")])[0] == "refer"


def test_q_meds_is_not_condition_level():
    """Q_MEDS explicit never gives likely on its own (§6.3)."""
    assert policy_verdict([fd("Q_MEDS", "explicit")])[0] == "refer"


# --- §6.0 floor and M5 A6 -----------------------------------------------------------------------------

@pytest.mark.parametrize("before,after", [("clear", "refer"), ("refer", "refer"),
                                          ("likely_non_disclosure", "likely_non_disclosure")])
def test_unreadable_is_a_floor_not_a_ceiling(before, after):
    v, reason = apply_floor(before, "r", ["C1-D2"], [])
    assert v == after and "unreadable document" in reason and "C1-D2" in reason


@pytest.mark.parametrize("before,after", [("clear", "refer"), ("likely_non_disclosure", "likely_non_disclosure")])
def test_failed_extraction_is_a_floor(before, after):
    v, reason = apply_floor(before, "r", [], ["C1-D1"])
    assert v == after and "extraction failed" in reason
    v, reason = apply_floor(before, "r", [], ["C1-D1"], failed_label="model output failed")
    assert "model output failed" in reason


def test_no_floor_without_cause():
    assert apply_floor("clear", "no active finding", [], []) == ("clear", "no active finding")


def test_decide_combines_policy_and_floor():
    assert decide([], ["D2"])[0] == "refer"
    assert decide([fd()], ["D2"])[0] == "likely_non_disclosure"
    assert decide([fd(strength="numeric")])[0] == "refer"


# --- 50-spec policy test (Decision 81) -----------------------------------------------------------------

def evidence_date(doc, question_id) -> date:
    """What the pipeline would use: the admission date for a hospitalisation fact, else the document date."""
    if question_id == "Q_HOSP" and isinstance(doc.content, DischargeContent):
        return doc.content.admission_date
    return doc.date


def expected_findings(spec) -> list[Finding]:
    """One Finding per (expected finding, document containing its anchor), as the pipeline would emit."""
    out = []
    for e in spec.expected.findings:
        for doc in docs_containing(spec, e.anchor_text):
            stale = outside = False
            if e.question_id != "Q_MEDS":
                stale, outside = window_for(e.question_id, e.strength, evidence_date(doc, e.question_id),
                                            spec.proposal_date, K)
            if outside:
                continue
            amb = None
            if e.strength == "implied":
                drug = match_drug(e.anchor_text, K)
                assert drug is not None, f"{spec.case_id}: implied anchor names no mapped drug"
                amb = K.drugs[drug].ambiguity_for(spec.applicant.sex, doc.content.patient.age)
            out.append(Finding(question_id=e.question_id, condition=e.condition, strength=e.strength,
                               evidence=[SourceSpan(doc_id=doc.doc_id, quote=e.anchor_text)], reasoning="label",
                               verified=True, span_verified=[True], stale=stale, drug_ambiguity=amb))
    return out


SPECS = load_all_specs()


def test_all_60_specs_present():
    """50 dev/test specs plus the 10 oot specs (C051-C060), all checked by the policy test below."""
    from collections import Counter
    assert len(SPECS) == 60
    assert Counter(s.split for s in SPECS) == {"dev": 15, "test": 35, "oot": 10}


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.case_id)
def test_expected_findings_give_expected_verdict(spec):
    form = ProposalForm(case_id=spec.case_id, proposal_date=spec.proposal_date, applicant=spec.applicant,
                        declarations=spec.declarations)
    findings = apply_declarations(expected_findings(spec), form)
    assert all(f.dropped_reason is None for f in findings), "labels hold findings only for questions answered no"
    assert decide(findings)[0] == spec.expected.verdict
