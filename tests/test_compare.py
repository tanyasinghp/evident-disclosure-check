"""compare.py: §6.1 strength by kind, §6.2 step 1 declaration filter, §6.4 risk notes, §6.5 windows,
and the §8.2 collapse (matching only; M5 A3, A5). All data is synthetic. Not medical advice."""

from datetime import date

import pytest

from evident.compare import collapse, compare, fact_findings, risk_notes, strength_for
from evident.decide import decide
from evident.knowledge import load_knowledge
from evident.models import (
    Applicant, Declaration, DocumentExtraction, DocumentText, ExtractedFact, Finding, NormalisedDocument,
    NormalisedFact, ProposalForm, SourceSpan,
)
from evident.normalise import normalise_document

K = load_knowledge()
PROPOSAL = date(2026, 11, 1)
ALL_Q = ["Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_THYROID", "Q_LIVER", "Q_MEDS", "Q_HOSP", "Q_TOBACCO"]


def form(yes=(), missing=(), sex="M", age=45) -> ProposalForm:
    return ProposalForm(case_id="X", proposal_date=PROPOSAL, applicant=Applicant(age=age, sex=sex),
                        declarations=[Declaration(question_id=q, answer="yes" if q in yes else "no")
                                      for q in ALL_Q if q not in missing])


def nf(kind, quote, implies=(), ev=date(2026, 10, 1), **kw) -> NormalisedFact:
    return NormalisedFact(kind=kind, name=kw.pop("name", quote), span=SourceSpan(doc_id="X-D1", quote=quote),
                          canonical_name=kw.pop("canonical_name", "x"), implies_conditions=list(implies),
                          evidence_date=ev, **kw)


def ndoc(*facts) -> NormalisedDocument:
    return NormalisedDocument(doc_id="X-D1", document_date=date(2026, 10, 1), patient_age=45, facts=list(facts))


# --- §6.1 strength from kind ------------------------------------------------------------------------

@pytest.mark.parametrize("f,cond,strength", [
    (nf("diagnosis", "k/c/o T2DM", ["diabetes"]), "diabetes", "explicit"),
    (nf("advice", "Start Tab. Losartan 50 mg OD for BP", ["hypertension"]), "hypertension", "explicit"),
    (nf("hospitalisation", "Admitted on 02-Feb-2025", ["hospitalisation"]), "hospitalisation", "explicit"),
    (nf("habit", "Smoker, 10/day", ["tobacco_use"]), "tobacco_use", "explicit"),
    (nf("lab", "HbA1c 7.2 %", ["diabetes"], status="abnormal"), "diabetes", "numeric"),
    (nf("medication", "Tab. Telmisartan 40 mg OD", ["hypertension"], drug_ambiguity="low"), "hypertension", "implied"),
    (nf("medication", "Tab. Losartan 50 mg OD for BP", ["hypertension"], indication_conditions=["hypertension"]),
     "hypertension", "explicit"),
    (nf("medication", "Tab. Telmisartan 40 mg OD x 3 months", ["regular_medication"]), "regular_medication", "explicit"),
])
def test_strength_by_kind(f, cond, strength):
    assert strength_for(f, cond) == strength


def test_implied_finding_carries_ambiguity_and_explicit_does_not():
    med = nf("medication", "Tab. Metformin 500 mg BD x 3 months", ["diabetes", "regular_medication"],
             drug_ambiguity="high")
    by_q = {f.question_id: f for f in fact_findings(med, "X-D1", PROPOSAL, K)}
    assert by_q["Q_DIABETES"].strength == "implied" and by_q["Q_DIABETES"].drug_ambiguity == "high"
    assert by_q["Q_MEDS"].strength == "explicit" and by_q["Q_MEDS"].drug_ambiguity is None


def test_unmapped_drug_with_written_indication_end_to_end():
    """M5 gap: "Tab. Foo 10 mg for HTN" (drug not in the map) is explicit for Q_HTN (§6.1) → likely."""
    text = "Synthetic Clinic\nTab. Foo 10 mg OD for HTN x 30 days\n"
    doc = DocumentText(doc_id="X-D1", doc_type="prescription", text=text)
    ex = DocumentExtraction(doc_id="X-D1", document_date=date(2026, 10, 1), patient_age=45, facts=[
        ExtractedFact(kind="medication", name="Foo", span=SourceSpan(doc_id="X-D1", quote="Tab. Foo 10 mg OD for HTN x 30 days"))])
    findings, _ = compare([normalise_document(ex, doc, form(), K)], form(), K)
    htn = [f for f in findings if f.question_id == "Q_HTN"]
    assert len(htn) == 1 and htn[0].strength == "explicit" and htn[0].drug_ambiguity is None and not htn[0].stale
    assert {f.question_id for f in findings} == {"Q_HTN", "Q_MEDS"}
    assert decide(findings)[0] == "likely_non_disclosure"


# --- §6.5 windows ---------------------------------------------------------------------------------------

def test_hospitalisation_outside_five_years_is_ignored():
    old = nf("hospitalisation", "Admitted on 02-Feb-2020", ["hospitalisation"], ev=date(2020, 2, 2))
    recent = nf("hospitalisation", "Admitted on 02-Feb-2025", ["hospitalisation"], ev=date(2025, 2, 2))
    assert fact_findings(old, "X-D1", PROPOSAL, K) == []
    assert fact_findings(recent, "X-D1", PROPOSAL, K)[0].stale is False


def test_old_mapped_drug_is_stale_but_old_diagnosis_is_not():
    old = date(2023, 6, 1)
    med = fact_findings(nf("medication", "Tab. Telmisartan 40 mg OD", ["hypertension"], ev=old, drug_ambiguity="low"),
                        "X-D1", PROPOSAL, K)
    dx = fact_findings(nf("diagnosis", "k/c/o HTN", ["hypertension"], ev=old), "X-D1", PROPOSAL, K)
    assert med[0].stale is True and dx[0].stale is False


def test_old_thyroid_diagnosis_is_stale():
    f = fact_findings(nf("diagnosis", "Hypothyroidism", ["thyroid_disorder"], ev=date(2023, 6, 1)), "X-D1", PROPOSAL, K)
    assert f[0].stale is True


def test_undated_evidence_is_not_stale():
    f = fact_findings(nf("medication", "Tab. Telmisartan 40 mg", ["hypertension"], ev=None, drug_ambiguity="low"),
                      "X-D1", PROPOSAL, K)
    assert f[0].stale is False


# --- §6.2 step 1 ------------------------------------------------------------------------------------------

def test_declared_yes_and_not_on_form_are_dropped_but_kept():
    d = ndoc(nf("diagnosis", "k/c/o T2DM", ["diabetes"]), nf("diagnosis", "k/c/o HTN", ["hypertension"]),
             nf("diagnosis", "Hypothyroidism", ["thyroid_disorder"]))
    findings, _ = compare([d], form(yes=["Q_DIABETES"], missing=["Q_THYROID"]), K)
    reasons = {f.question_id: f.dropped_reason for f in findings}
    assert reasons == {"Q_DIABETES": "declared_yes", "Q_HTN": None, "Q_THYROID": "not_declared"}


def test_facts_implying_nothing_give_no_finding():
    d = ndoc(nf("diagnosis", "No k/c/o HTN", [], assertion="negated"), nf("lab", "HbA1c 5.2 %", [], status="normal"))
    assert compare([d], form(), K)[0] == []


# --- §6.4 risk notes -------------------------------------------------------------------------------------

def borderline_hba1c(**kw):
    return nf("lab", "HbA1c 6.1 %", [], name="HbA1c", canonical_name="hba1c", value_text="6.1", unit="%",
              status="borderline", band_label="prediabetic range (5.7–6.4%)", **kw)


def test_risk_note_for_question_answered_no():
    assert risk_notes([ndoc(borderline_hba1c())], form(), K) == ["HbA1c 6.1 % — prediabetic range (5.7–6.4%)"]


@pytest.mark.parametrize("kw", [{"yes": ["Q_DIABETES"]}, {"missing": ["Q_DIABETES"]}])
def test_no_risk_note_when_declared_yes_or_not_asked(kw):
    assert risk_notes([ndoc(borderline_hba1c())], form(**kw), K) == []


def test_risk_note_needs_borderline_present_lab():
    assert risk_notes([ndoc(borderline_hba1c(assertion="family_history"))], form(), K) == []
    abnormal = nf("lab", "HbA1c 7.2 %", ["diabetes"], canonical_name="hba1c", status="abnormal", band_label="diabetic")
    assert risk_notes([ndoc(abnormal)], form(), K) == []


def test_risk_notes_are_deduplicated():
    assert len(risk_notes([ndoc(borderline_hba1c(), borderline_hba1c())], form(), K)) == 1


# --- §8.2 collapse (matching only) ---------------------------------------------------------------------------

TEXT = {"D1": "line a\nTab. Metformin 500 mg\nHbA1c 7.2 %\nk/c/o T2DM\n", "D2": "k/c/o T2DM again\n"}


def cf(strength, quote, doc="D1", amb=None, stale=False, q="Q_DIABETES", dropped=None, verified=True):
    cond = {"Q_DIABETES": "diabetes", "Q_MEDS": "regular_medication"}[q]
    return Finding(question_id=q, condition=cond, strength=strength, evidence=[SourceSpan(doc_id=doc, quote=quote)],
                   reasoning="t", verified=verified, stale=stale, drug_ambiguity=amb, dropped_reason=dropped)


@pytest.mark.parametrize("findings,winner", [
    ([cf("numeric", "HbA1c 7.2 %"), cf("explicit", "k/c/o T2DM")], "explicit"),
    ([cf("numeric", "HbA1c 7.2 %"), cf("implied", "Tab. Metformin 500 mg", amb="low")], "implied"),
    ([cf("implied", "Tab. Metformin 500 mg", amb="high"), cf("numeric", "HbA1c 7.2 %")], "numeric"),
])
def test_collapse_rank(findings, winner):
    kept, n = collapse(findings, TEXT)
    assert len(kept) == 1 and kept[0].strength == winner and n == 1


def test_collapse_prefers_non_stale_within_a_tier_then_fixed_order():
    a = cf("explicit", "k/c/o T2DM", stale=True)
    b = cf("explicit", "k/c/o T2DM again", doc="D2")
    assert collapse([a, b], TEXT)[0][0] is b
    c = cf("explicit", "k/c/o T2DM", doc="D1")
    assert collapse([b, c], TEXT)[0][0] is c and collapse([c, b], TEXT)[0][0] is c   # doc_id, then position


def test_collapse_uses_quote_position_within_a_document():
    early = cf("numeric", "HbA1c 7.2 %")
    late = cf("numeric", "k/c/o T2DM")
    assert collapse([late, early], TEXT)[0][0] is early


def test_collapse_skips_dropped_and_keeps_one_per_question():
    fs = [cf("explicit", "k/c/o T2DM", dropped="declared_yes"), cf("numeric", "HbA1c 7.2 %"),
          cf("explicit", "Tab. Metformin 500 mg", q="Q_MEDS")]
    kept, n = collapse(fs, TEXT)
    assert sorted(f.question_id for f in kept) == ["Q_DIABETES", "Q_MEDS"] and n == 0


def test_risk_note_does_not_repeat_a_unit_already_in_the_value():
    bp = nf("lab", "BP: 134/82 mmHg", [], name="BP", canonical_name="bp", value_text="134/82 mmHg", unit="mmHg",
            status="borderline", band_label="high-normal (systolic 130–139 mmHg)")
    assert risk_notes([ndoc(bp)], form(), K) == ["BP 134/82 mmHg — high-normal (systolic 130–139 mmHg)"]
