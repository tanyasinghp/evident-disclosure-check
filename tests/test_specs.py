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


BUCKET_QUOTA = {"clean": 11, "explicit_gap": 12, "numeric_gap": 7, "unit_trap": 6,
                "drug_implied": 6, "ambiguous": 5, "noisy": 3}   # SPEC §7.2, Decision 36


def test_batch_covers_every_bucket():
    buckets = {load_spec(p).bucket for p in PATHS}
    assert buckets == set(get_args(Bucket))


def _dev_test():
    """The 50 dev/test specs. Dataset-wide quotas and mixes (§7.2) apply to these; oot is a separate set."""
    return [s for s in (load_spec(p) for p in PATHS) if s.split != "oot"]


def test_bucket_quotas():
    from collections import Counter
    assert set(BUCKET_QUOTA) == set(get_args(Bucket)) and sum(BUCKET_QUOTA.values()) == 50
    specs = _dev_test()
    counts = Counter(s.bucket for s in specs)
    over = {b: n for b, n in counts.items() if n > BUCKET_QUOTA[b]}
    assert over == {}, f"buckets over quota: {over}"
    if len(specs) == 50:
        assert dict(counts) == BUCKET_QUOTA


def test_m2_must_include_list():
    specs = [load_spec(p) for p in PATHS]
    # a unit trap with fasting glucose in mmol/L between 5.6 and 6.9 (Decision 12). "At least one":
    # C049 (approved batch 5 plan) is a PPBS mmol/L trap with a normal fasting value as context.
    traps = [r for s in specs if s.bucket == "unit_trap" for d in s.documents
             for r in getattr(d.content, "tests", [])
             if r.unit == "mmol/L" and lab_test_in(r.test, K) == "fasting_glucose"]
    assert any(5.6 <= float(r.value) <= 6.9 for r in traps)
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
    raw["expected"]["risk_notes"] = [{"test": "bp", "anchor_text": "BP: 132/84 mmHg"}]
    with pytest.raises(SpecError, match="risk notes follow the §6.2 filter"):
        _validate(raw)


def test_c002_has_high_normal_bp_and_no_risk_note():
    from evident.knowledge import load_knowledge
    s = load_spec(next(p for p in PATHS if p.stem == "C002"))
    assert any("BP: 132/84 mmHg" in line for d in s.documents for line in d.text_lines())
    assert load_knowledge().reading_status("bp", [132, 84]) == "borderline"
    assert s.expected.risk_notes == [] and s.expected.verdict == "clear"


# --- label sanity: recompute each lab value's status from the knowledge files ---------
# Lab-kind findings must be abnormal and risk notes borderline. This is a test-side check of
# the spec labels, not normalise.py (M4).

import re as _re

from evident.knowledge import load_knowledge
from evident.specs import LabRow, lab_test_in, normalise_ws

K = load_knowledge()
WORSE = {"normal": 0, "borderline": 1, "abnormal": 2}
# A BP reading in a free-text line: "BP: 150/96 mmHg" or, in the oot vitals strip, "BP 156/98 mm of Hg".
# Widened from "BP: " for oot; it matches no new line in any dev/test spec (checked 2026-12-08).
BP_LINE = _re.compile(r"BP:?\s*(\d+)/(\d+)")


def _range(text):
    nums = [float(x) for x in _re.findall(r"\d+(?:\.\d+)?", text or "")]
    if "<" in (text or ""):
        return None, nums[0]
    if ">" in (text or ""):
        return nums[0], None
    return (nums[0], nums[1]) if len(nums) >= 2 else (None, None)


def _row_status(row: LabRow, name: str | None = None) -> str:
    """Status from the thresholds. `name` comes from an oot lab-alias override (Decision 95) when the row's
    test is not a known alias."""
    name = name or lab_test_in(row.test, K)
    test = K.lab_tests[name]
    if test.source == "components":
        return K.reading_status(name, [float(x) for x in row.value.split("/")])
    value = float(row.value)
    if row.unit != test.canonical_unit:
        conv = next(c for c in K.conversions if name in c.analytes and c.from_unit == row.unit)
        value = conv.apply(value)
    if test.source == "fixed":
        return test.status_for(value)
    low, high = _range(row.ref_range)
    fb = test.fallback_range
    return test.range_status(value, low if low is not None else fb.low, high if high is not None else fb.high)


def _anchor_status(spec, anchor):
    a = normalise_ws(anchor)
    alias = {o.anchor: o.test for o in spec.label_overrides if o.check == "check_lab_aliases"}
    for d in spec.documents:
        for row in getattr(d.content, "tests", []):
            if a in normalise_ws(row.line()):
                return _row_status(row, alias.get(anchor))
        for line in getattr(d.content, "lines", []):
            m = BP_LINE.search(line)
            if m and a in normalise_ws(line):
                return K.reading_status("bp", [int(m.group(1)), int(m.group(2))])
    raise AssertionError(f"{spec.case_id}: no lab row or BP line for {anchor!r}")


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_lab_labels_match_thresholds(path):
    spec = load_spec(path)
    for f in spec.expected.findings:
        if f.kind == "lab":
            assert _anchor_status(spec, f.anchor_text) == "abnormal", f.anchor_text
    for r in spec.expected.risk_notes:
        assert _anchor_status(spec, r.anchor_text) == "borderline", r.anchor_text


def test_batch2_must_include_list():
    """SPEC §11 M3 batch 2 / Decision 25."""
    specs = {s.case_id: s for s in (load_spec(p) for p in PATHS)}
    b2 = [specs[f"C{i:03d}"] for i in range(11, 21)]

    def lines(s):
        return [line for d in s.documents for line in d.text_lines()]

    def drugs(s):
        from evident.specs import drug_in
        return {drug_in(f.anchor_text, K) for f in s.expected.findings if f.kind == "medication"}

    assert any(K.drugs.get(d) and K.drugs[d].ambiguity == "medium" and s.expected.verdict == "refer"
               for s in b2 for d in drugs(s))                                         # medium drug alone
    assert any("metformin" in drugs(s) and not any("for " in l for l in lines(s) if "Metformin" in l)
               for s in b2)                                                            # Metformin, no indication
    assert any(r.unit == "mmol/mol" for s in b2 for d in s.documents for r in getattr(d.content, "tests", []))
    assert any(f.question_id == "Q_TOBACCO" for s in b2 for f in s.expected.findings)
    assert any(f.question_id == "Q_LIVER" for s in b2 for f in s.expected.findings)
    assert any(lab_test_in(f.anchor_text, K) in ("tsh", "alt_sgpt") for s in b2 for f in s.expected.findings)
    assert any(d.doc_type == "lab_report" and d.render == "scan" for s in b2 for d in s.documents)
    assert any(r.test == "bp" for s in b2 for r in s.expected.risk_notes)                   # borderline BP
    assert any(r.test in ("ldl_cholesterol", "total_cholesterol") for s in b2 for r in s.expected.risk_notes)


def test_split_is_about_thirty_percent_dev():
    specs = _dev_test()
    dev = sum(s.split == "dev" for s in specs)
    assert 0.25 <= dev / len(specs) <= 0.35



def test_metformin_rule_for_young_woman_gives_refer():
    """M4-style: C012 with the applicant changed to a 30-year-old woman -> high ambiguity -> refer."""
    raw = _raw("C012")
    raw["applicant"] = {"age": 30, "sex": "F"}
    raw["documents"][0]["content"]["patient"].update(age=30, sex="F", name="Priya Sawant (invented)")
    with pytest.raises(SpecError, match="§6.3 gives 'refer'"):
        _validate(raw)              # still labelled likely_non_disclosure -> rejected
    raw["expected"]["verdict"] = "refer"
    _validate(raw)


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_every_lab_value_is_labelled(path):
    """Completeness: for questions answered "no", every borderline value has a risk note and every
    abnormal value's question has an expected finding (one per question, strongest evidence).

    Limitation (Decision 38): only structured lab rows and "BP: S/D" lines are checked. Values
    inside free-text lines (e.g. "LDL 168 mg/dL" in a prescription note) are not."""
    spec = load_spec(path)
    noted = [normalise_ws(r.anchor_text) for r in spec.expected.risk_notes]
    found_q = {f.question_id for f in spec.expected.findings}
    readings = []
    for d in spec.documents:
        readings += [(r.line(), r) for r in getattr(d.content, "tests", []) if lab_test_in(r.test, K)]
        readings += [(line, None) for line in getattr(d.content, "lines", []) if BP_LINE.search(line)]
    for text, row in readings:
        name = lab_test_in(row.test if row else text, K)
        if spec.answer(K.lab_tests[name].question) != "no":
            continue
        status = _row_status(row) if row else _anchor_status(spec, text)
        if status == "borderline":
            assert any(n in normalise_ws(text) for n in noted), f"{spec.case_id}: no risk note for {text!r}"
        elif status == "abnormal":
            assert K.lab_tests[name].question in found_q, f"{spec.case_id}: no finding for {text!r}"


MIX_TARGET = {"clear": 0.30, "refer": 0.35, "likely_non_disclosure": 0.35}


def _mix_off(counts: dict[str, int]) -> dict[str, float]:
    """Verdicts whose share is more than 5 points from target (Decision 34)."""
    n = sum(counts.values())
    return {v: round(counts.get(v, 0) / n - t, 3) for v, t in MIX_TARGET.items()
            if abs(counts.get(v, 0) / n - t) > 0.05}


def test_mix_off_arithmetic():
    assert _mix_off({"clear": 15, "refer": 17, "likely_non_disclosure": 18}) == {}
    assert _mix_off({"clear": 22, "refer": 14, "likely_non_disclosure": 14}) == {
        "clear": 0.14, "refer": -0.07, "likely_non_disclosure": -0.07}
    assert _mix_off({"clear": 18, "refer": 16, "likely_non_disclosure": 16}) == {"clear": 0.06}


def test_verdict_mix_near_target():
    """~30% clear / 35% refer / 35% likely across the 50 dev/test specs. Warns, never fails."""
    import warnings
    from collections import Counter
    specs = _dev_test()
    if len(specs) < 50:
        return  # incomplete dataset; the mix is checked once all 50 specs exist
    mix = Counter(s.expected.verdict for s in specs)
    off = _mix_off(mix)
    if off:
        warnings.warn(f"verdict mix outside ±5 points of target: {dict(mix)} (off by {off})", UserWarning)


# --- extraction traps: text that must never become an expected finding -------------

from evident.specs import TRAP_MARKERS  # noqa: E402  (shared with eval/extraction_metrics.py)


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_no_anchor_is_negated_family_or_suspected(path):
    spec = load_spec(path)
    for f in spec.expected.findings:
        for name, rx in TRAP_MARKERS.items():
            assert not rx.search(f.anchor_text), f"{spec.case_id}: {name} text used as an anchor: {f.anchor_text!r}"


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_trap_tagged_cases_contain_their_trap(path):
    spec = load_spec(path)
    text = " ".join(line for d in spec.documents for line in d.text_lines())
    for tag, rx in TRAP_MARKERS.items():
        if tag in spec.tags:
            assert rx.search(text), f"{spec.case_id} tagged {tag} but has no matching text"



def test_trap_tags_in_both_splits():
    """Decision 40: each extraction-trap tag appears in at least one dev and one test spec."""
    specs = _dev_test()
    if len(specs) < 50:
        return
    for tag in TRAP_MARKERS:
        splits = {s.split for s in specs if tag in s.tags}
        assert splits == {"dev", "test"}, f"{tag} appears only in {splits or 'no'} split(s)"


def test_c044_declared_yes_filter_is_per_question():
    """Decision 43: diabetes evidence is present but declared "yes" -> no Q_DIABETES finding;
    hypertension declared "no" with an explicit diagnosis -> the Q_HTN finding stands."""
    s = load_spec(next(p for p in PATHS if p.stem == "C044"))
    text = " ".join(line for d in s.documents for line in d.text_lines())
    assert s.answer("Q_DIABETES") == "yes" and "T2DM" in text and "Metformin" in text
    assert s.answer("Q_HTN") == "no"
    qids = [f.question_id for f in s.expected.findings]
    assert "Q_DIABETES" not in qids and "Q_HTN" in qids
    assert s.expected.verdict == "likely_non_disclosure" and "partial_disclosure" in s.tags


# --- rendering realism (Decision 48) and dataset-wide realism checks --------------

def test_boilerplate_and_footer_contain_no_alias():
    from evident.config import REPO_ROOT
    from evident.specs import drug_in
    bp = yaml.safe_load((REPO_ROOT / "data" / "templates" / "boilerplate.yaml").read_text())
    assert bp["footer"] == "SYNTHETIC TEST DOCUMENT — NOT A REAL MEDICAL RECORD"
    texts = [bp["footer"]] + [t for k, v in bp.items() if k != "footer" for t in v]
    supplements = K.questions["Q_MEDS"].excluded_supplements
    for t in texts:
        assert lab_test_in(t, K) is None and drug_in(t, K) is None, t
        assert not any(_re.search(rf"\b{_re.escape(x)}\b", t, _re.IGNORECASE) for x in supplements), t


def test_display_names_drop_marker_and_anchors_never_contain_it():
    from evident.specs import display_name
    assert display_name("Dr. R. Menon (invented), MBBS") == "Dr. R. Menon, MBBS"
    for p in PATHS:
        s = load_spec(p)
        for d in s.documents:
            assert all("(invented)" not in display_name(n) for n in d.names_needing_marker())
        assert all("(invented)" not in a for a in [f.anchor_text for f in s.expected.findings]
                   + [r.anchor_text for r in s.expected.risk_notes])


def test_every_form_asks_all_eight_questions():
    """Decision 45: complete proposal forms."""
    for p in PATHS:
        assert len(load_spec(p).declarations) == 8, p.stem


def test_one_template_per_organisation():
    from collections import defaultdict
    org = defaultdict(set)
    for p in PATHS:
        for d in load_spec(p).documents:
            c = d.content
            org[getattr(c, "lab", None) or getattr(c, "clinic", None) or getattr(c, "hospital", None)].add(d.template)
    assert {o: t for o, t in org.items() if len(t) > 1} == {}


def test_dev_split_is_balanced_by_verdict():
    """Decision 46: dev is about 5 clear / 5 refer / 5 likely."""
    from collections import Counter
    specs = [load_spec(p) for p in PATHS]
    if len(specs) < 50:
        return
    dev = Counter(s.expected.verdict for s in specs if s.split == "dev")
    assert all(4 <= dev[v] <= 6 for v in ("clear", "refer", "likely_non_disclosure")), dict(dev)


def test_supplements_never_count_for_q_meds():
    """Decision 44: C041's 30-day multivitamin is regular and current but is a supplement."""
    from evident.specs import regular_current_medication
    s = load_spec(next(p for p in PATHS if p.stem == "C041"))
    assert s.answer("Q_MEDS") == "no" and regular_current_medication(s, K) == []
    assert s.expected.verdict == "clear"


def test_q_meds_finding_requires_current_medication():
    """C012's 30-day Metformin course: moved 200 days before the proposal it is no longer current,
    so the expected Q_MEDS finding is rejected."""
    raw = _raw("C012")
    raw["documents"][0]["date"] = "2026-04-05"
    with pytest.raises(SpecError, match="not in a regular, current"):
        _validate(raw)


# --- oot set and label overrides (Decisions 95, 96) -----------------------------------

OOT_OVERRIDES = {   # every override in the dataset; the oot report lists the same set
    ("C055", "check_lab_aliases", "FBG 7.3"),
    ("C056", "check_q_meds", "0-0-1 x 1 mth"),
    ("C058", "check_q_meds", "on OHA x 3 yrs"),
    ("C059", "check_q_meds", "1-0-0 x 1 mth"),
}


def test_oot_set():
    from collections import Counter
    oot = [s for s in (load_spec(p) for p in PATHS) if s.split == "oot"]
    assert [s.case_id for s in oot] == [f"C{i:03d}" for i in range(51, 61)]
    assert Counter(s.expected.verdict for s in oot) == {"clear": 3, "refer": 4, "likely_non_disclosure": 3}
    assert {d.template for s in oot for d in s.documents} == {"rx_clinic_c", "lab_d", "discharge_b"}
    assert [d.doc_id for s in oot for d in s.documents if d.render == "scan"] == ["C057-D1"]


def test_label_overrides_only_in_oot_and_all_listed():
    specs = [load_spec(p) for p in PATHS]
    assert [s.case_id for s in specs if s.split != "oot" and s.label_overrides] == []
    found = {(s.case_id, o.check, o.anchor) for s in specs for o in s.label_overrides}
    assert found == OOT_OVERRIDES
    assert all("Tanya" in o.ruling for s in specs for o in s.label_overrides)


def test_override_is_needed_without_it():
    """Each override skips a check that fails without it, and only that check."""
    for case, check, anchor in OOT_OVERRIDES:
        raw = _raw(case)
        raw["label_overrides"] = [o for o in raw["label_overrides"] if o["anchor"] != anchor]
        msg = "not in a regular, current" if check == "check_q_meds" else "lab anchor names no test"
        with pytest.raises(SpecError, match=msg):
            _validate(raw)


def test_rejects_override_outside_oot():
    raw = _raw("C011")
    raw["label_overrides"] = [{"check": "check_q_meds", "anchor": "1 HS x 90 days", "ruling": "test ruling, x"}]
    with pytest.raises(SpecError, match="allowed only in the oot split"):
        _validate(raw)


def test_rejects_override_that_is_not_needed():
    raw = _raw("C059")
    lines = raw["documents"][0]["content"]["lines"]
    lines[lines.index("Tab. Zyquorel 40 1-0-0 x 1 mth")] = "Tab. Zyquorel 40 1-0-0 (OD) x 30 days"
    raw["expected"]["findings"][1]["anchor_text"] = "1-0-0 (OD) x 30 days"
    raw["label_overrides"][0]["anchor"] = "1-0-0 (OD) x 30 days"
    with pytest.raises(SpecError, match="is not needed"):
        _validate(raw)


def test_rejects_override_naming_no_finding():
    raw = _raw("C056")
    raw["label_overrides"][0]["anchor"] = "Amlodipine 5 mg"   # the Q_HTN anchor, not a Q_MEDS finding
    with pytest.raises(SpecError, match="names no matching expected finding"):
        _validate(raw)


@pytest.mark.parametrize("test,msg", [(None, "needs `test`"), ("ldl_cholesterol", "is for Q_LIPIDS")])
def test_lab_alias_override_needs_matching_test(test, msg):
    raw = _raw("C055")
    raw["label_overrides"][0]["test"] = test
    with pytest.raises(SpecError, match=msg):
        _validate(raw)


def test_lab_alias_override_label_is_checked_against_thresholds():
    """C055: FBG 7.3 mmol/L x 18 = 131.4 mg/dL, abnormal as fasting glucose."""
    spec = load_spec(next(p for p in PATHS if p.stem == "C055"))
    assert lab_test_in("FBG", K) is None
    assert _anchor_status(spec, "FBG 7.3") == "abnormal"


@pytest.mark.parametrize("case,template", [("C001", "lab_d"), ("C052", "lab_a")])
def test_oot_templates_only_in_oot(case, template):
    raw = _raw(case)
    raw["documents"][0]["template"] = template
    with pytest.raises(ValidationError, match="oot specs use only"):
        CaseSpec.model_validate(raw)
