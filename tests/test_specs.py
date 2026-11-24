"""Case specs: every spec loads, every anchor is in its documents, and the validator rejects mislabels."""

import copy
from typing import get_args

import pytest
import yaml
from pydantic import ValidationError

from evident.specs import (
    Bucket,
    CaseSpec,
    SpecError,
    docs_containing,
    load_spec,
    spec_paths,
    validate_spec,
)

PATHS = spec_paths()


def test_specs_exist():
    assert len(PATHS) >= 10


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_spec_loads_and_validates(path):
    load_spec(path)  # structure + names + anchors + declared-"no" + §6.3 verdict recomputation


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_every_anchor_appears_in_document_content(path):
    spec = load_spec(path)
    anchors = [f.anchor_text for f in spec.expected.findings] + [r.anchor_text for r in spec.expected.risk_notes]
    assert all(docs_containing(spec, a) for a in anchors)


def test_batch_covers_every_bucket():
    buckets = {load_spec(p).bucket for p in PATHS}
    assert buckets == set(get_args(Bucket))


def test_m2_must_include_list():
    specs = [load_spec(p) for p in PATHS]
    # unit trap with glucose in mmol/L between 5.6 and 6.9 (Decision 12)
    traps = [r for s in specs if s.bucket == "unit_trap" for d in s.documents
             for r in getattr(d.content, "tests", []) if r.unit == "mmol/L"]
    assert traps and all(5.6 <= float(r.value) <= 6.9 for r in traps)
    # a clean case that looks suspicious
    assert any(s.bucket == "clean" and "looks_suspicious" in s.tags for s in specs)
    # Metformin "for PCOS": young woman, no diabetes / no meds declared, Q_MEDS only, refer
    pcos = [s for s in specs if any("Tab. Metformin 500 mg — for PCOS" in line
                                    for d in s.documents for line in d.text_lines())]
    assert len(pcos) == 1
    s = pcos[0]
    assert s.applicant.sex == "F" and s.applicant.age < 30
    assert {(d.question_id, d.answer) for d in s.declarations} >= {("Q_DIABETES", "no"), ("Q_MEDS", "no")}
    assert [f.question_id for f in s.expected.findings] == ["Q_MEDS"] and s.expected.verdict == "refer"


# --- the validator rejects mislabelled specs ---------------------------------

def _raw(case_id):
    return yaml.safe_load(next(p for p in PATHS if p.stem == case_id).read_text())


def _validate(raw):
    validate_spec(CaseSpec.model_validate(raw))


def test_rejects_wrong_verdict_for_stale_drug():
    raw = _raw("C009")
    raw["expected"]["verdict"] = "likely_non_disclosure"   # stale drug evidence must cap at refer
    with pytest.raises(SpecError, match="§6.3 gives 'refer'"):
        _validate(raw)


def test_rejects_numeric_only_labelled_likely():
    raw = _raw("C005")
    raw["expected"]["verdict"] = "likely_non_disclosure"
    with pytest.raises(SpecError, match="§6.3 gives 'refer'"):
        _validate(raw)


def test_rejects_high_ambiguity_drug_labelled_likely():
    raw = _raw("C008")
    raw["expected"]["findings"].append({"question_id": "Q_DIABETES", "condition": "diabetes", "kind": "medication",
                                        "strength": "implied", "anchor_text": "Tab. Metformin 500 mg"})
    raw["expected"]["verdict"] = "likely_non_disclosure"
    with pytest.raises(SpecError, match="§6.3 gives 'refer'"):
        _validate(raw)


def test_rejects_findings_on_clear_case():
    raw = _raw("C002")
    raw["expected"]["findings"] = [{"question_id": "Q_DIABETES", "condition": "diabetes", "kind": "lab",
                                    "strength": "numeric", "anchor_text": "Glycated Haemoglobin (HbA1c) 5.4"}]
    with pytest.raises(SpecError, match="§6.3 gives 'refer'"):
        _validate(raw)


def test_rejects_finding_for_question_declared_yes():
    raw = _raw("C002")
    raw["expected"]["findings"] = [{"question_id": "Q_HTN", "condition": "hypertension", "kind": "diagnosis",
                                    "strength": "explicit", "anchor_text": "k/c/o HTN since 2022"}]
    raw["expected"]["verdict"] = "likely_non_disclosure"
    with pytest.raises(SpecError, match="answered 'yes'"):
        _validate(raw)


def test_rejects_missing_anchor():
    raw = _raw("C003")
    raw["expected"]["findings"][0]["anchor_text"] = "k/c/o T2DM"   # not the text in the document
    with pytest.raises(SpecError, match="anchor_text not found"):
        _validate(raw)


def test_rejects_condition_not_matching_question():
    raw = _raw("C003")
    raw["expected"]["findings"][0]["condition"] = "hypertension"
    with pytest.raises(ValidationError, match="does not match Q_DIABETES"):
        CaseSpec.model_validate(raw)


def test_rejects_free_text_condition():
    raw = _raw("C003")
    raw["expected"]["findings"][0]["condition"] = "type 2 diabetes"
    with pytest.raises(ValidationError):
        CaseSpec.model_validate(raw)


def test_rejects_hospitalisation_outside_window():
    raw = copy.deepcopy(_raw("C003"))
    doc = raw["documents"][0]
    doc["date"] = "2020-03-15"
    doc["content"].update(admission_date="2020-03-12", discharge_date="2020-03-15")
    doc["content"]["patient"]["age"] = 45
    with pytest.raises(SpecError, match="outside the question's window"):
        _validate(raw)


def test_rejects_real_looking_name_without_marker():
    raw = _raw("C001")
    raw["documents"][0]["content"]["lab"] = "Bluepeak Diagnostics"
    with pytest.raises(SpecError, match="name without"):
        _validate(raw)


def test_rejects_inconsistent_patient_age():
    raw = _raw("C004")
    raw["documents"][0]["content"]["patient"]["age"] = 48   # document is 7 years old
    with pytest.raises(SpecError, match="patient age"):
        _validate(raw)


def test_rejects_wrong_template_for_doc_type():
    raw = _raw("C001")
    raw["documents"][0]["template"] = "rx_clinic_a"
    with pytest.raises(ValidationError, match="not valid for lab_report"):
        CaseSpec.model_validate(raw)


def test_rejects_document_after_proposal_date():
    raw = _raw("C001")
    raw["documents"][0]["date"] = "2026-12-01"
    with pytest.raises(ValidationError, match="after proposal_date"):
        CaseSpec.model_validate(raw)


# --- advice rule and strength-by-kind (Decision 19, §6.1) ---------------------

LIFESTYLE = "Advised low-salt diet and daily walk for raised BP"


def test_rejects_lifestyle_advice_as_explicit():
    raw = _raw("C010")
    raw["expected"]["findings"] = [{"question_id": "Q_HTN", "condition": "hypertension", "kind": "advice",
                                    "strength": "explicit", "anchor_text": LIFESTYLE}]
    raw["expected"]["verdict"] = "likely_non_disclosure"
    with pytest.raises(SpecError, match="lifestyle or monitoring advice alone is not a finding"):
        _validate(raw)


def test_accepts_advice_that_prescribes_medication():
    raw = _raw("C010")
    line = "Start Tab. Losartan 50 mg OD for BP"
    raw["documents"][0]["content"]["lines"].append(line)
    raw["expected"]["findings"] = [{"question_id": "Q_HTN", "condition": "hypertension", "kind": "advice",
                                    "strength": "explicit", "anchor_text": line}]
    raw["expected"]["verdict"] = "likely_non_disclosure"
    _validate(raw)


def test_accepts_lipid_advice_for_q_lipids_only():
    raw = _raw("C005")
    line = "Advised low-fat diet for high cholesterol"
    raw["documents"][0]["content"]["notes"].append(line)
    raw["expected"]["findings"][1] = {"question_id": "Q_LIPIDS", "condition": "dyslipidemia", "kind": "advice",
                                      "strength": "explicit", "anchor_text": line}
    raw["expected"]["verdict"] = "likely_non_disclosure"
    _validate(raw)


@pytest.mark.parametrize("kind,strength", [("lab", "explicit"), ("medication", "explicit"), ("diagnosis", "implied")])
def test_rejects_strength_that_does_not_follow_kind(kind, strength):
    raw = _raw("C009")
    raw["expected"]["findings"][0].update(kind=kind, strength=strength)
    with pytest.raises(SpecError, match="§6.1 gives"):
        _validate(raw)


def test_c010_is_numeric_refer_after_review():
    s = load_spec(next(p for p in PATHS if p.stem == "C010"))
    assert s.expected.verdict == "refer"
    assert [(f.kind, f.strength) for f in s.expected.findings] == [("lab", "numeric")]


def test_rejects_risk_note_for_question_declared_yes():
    """Decision 27: C002's BP 132/84 is high-normal, but Q_HTN was answered yes -> no risk note."""
    raw = _raw("C002")
    raw["expected"]["risk_notes"] = [{"test": "bp_systolic", "anchor_text": "BP: 132/84 mmHg"}]
    with pytest.raises(SpecError, match="risk notes follow the §6.2 filter"):
        _validate(raw)


def test_c002_has_high_normal_bp_and_no_risk_note():
    from evident.knowledge import load_knowledge
    s = load_spec(next(p for p in PATHS if p.stem == "C002"))
    assert any("BP: 132/84 mmHg" in line for d in s.documents for line in d.text_lines())
    assert load_knowledge().lab_tests["bp_systolic"].status_for(132) == "borderline"
    assert s.expected.risk_notes == [] and s.expected.verdict == "clear"
