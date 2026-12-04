"""normalise.py (SPEC §11 M4): every conversion and threshold, edge values at cut-offs (Decision 64),
lab ranges, BP readings, drug map and ambiguity, written indications (Decision 63), habits, Q_MEDS
on hand-written lines (Decision 65), windows (§6.5) and the patient-age fallback (Decision 62).
All data is synthetic. Not medical advice."""

from datetime import date

import pytest

from evident.knowledge import load_knowledge
from evident.models import (
    Applicant, Declaration, DocumentExtraction, DocumentText, ExtractedFact, ProposalForm, SourceSpan,
)
from evident.normalise import (
    Context, counts_for_q_meds, is_current, is_regular, is_supplement, join_dosing_lines, line_in_document,
    match_drug, match_lab_test, norm_unit, normalise_document, normalise_fact, parse_age, parse_date,
    parse_number, parse_range, parse_reading, to_canonical, window_flags,
)

K = load_knowledge()
PROPOSAL = date(2026, 11, 1)


def ctx(text: str = "", *, sex: str = "M", age: int = 45, doc_date: date | None = date(2026, 10, 1)) -> Context:
    return Context(proposal_date=PROPOSAL, sex=sex, patient_age=age, document_date=doc_date, doc_text=text, k=K)


def lab(name, value, unit, ref_range=None, quote=None) -> ExtractedFact:
    q = quote or " ".join(x for x in (name, value, unit, ref_range) if x)
    return ExtractedFact(kind="lab", name=name, value_text=value, unit=unit, ref_range=ref_range,
                         span=SourceSpan(doc_id="X-D1", quote=q))


def fact(kind, name, quote, **kw) -> ExtractedFact:
    return ExtractedFact(kind=kind, name=name, span=SourceSpan(doc_id="X-D1", quote=quote), **kw)


def status(f: ExtractedFact, **kw) -> str:
    return normalise_fact(f, ctx(**kw)).status


# --- conversions (Appendix A) ---------------------------------------------------------------

@pytest.mark.parametrize("key,value,unit,expected", [
    ("fasting_glucose", 7.0, "mmol/L", 126.0),
    ("postprandial_glucose", 11.1, "mmol/L", 199.8),
    ("hba1c", 48, "mmol/mol", 48 / 10.929 + 2.15),
    ("ldl_cholesterol", 4.14, "mmol/L", 4.14 * 38.67),
    ("total_cholesterol", 6.2, "mmol/L", 6.2 * 38.67),
    ("tsh", 2.6, "µIU/mL", 2.6),
    ("tsh", 2.6, "uIU/ml", 2.6),
    ("hba1c", 6.1, "%", 6.1),
    ("fasting_glucose", 108, "mg/dl", 108),
])
def test_every_conversion(key, value, unit, expected):
    assert to_canonical(key, value, unit, K) == pytest.approx(expected, abs=1e-12)


def test_unknown_unit_is_not_converted():
    assert to_canonical("fasting_glucose", 7.0, "g/L", K) is None
    assert status(lab("FBS", "7.0", "g/L")) == "unknown"


def test_7_mmol_is_exactly_on_the_126_cut_off():
    """Decision 64: 7.0 mmol/L × 18 lands on 126 mg/dL and is abnormal; 6.99 is borderline."""
    f = normalise_fact(lab("Fasting Blood Sugar (FBS)", "7.0", "mmol/L", "3.9 - 5.5"), ctx())
    assert f.canonical_value == pytest.approx(126.0) and f.canonical_unit == "mg/dL" and f.status == "abnormal"
    assert status(lab("FBS", "6.99", "mmol/L")) == "borderline"
    assert status(lab("FBS", "5.6", "mmol/L")) == "borderline"   # 100.8 mg/dL (Decision 12)
    assert status(lab("FBS", "5.5", "mmol/L")) == "normal"       # 99.0


def test_eps_absorbs_float_noise_only():
    """A value a hair below a cut-off from float error counts as on it; a real difference does not."""
    assert status(lab("HbA1c", str(6.5 - 1e-12), "%")) == "abnormal"
    assert status(lab("HbA1c", "6.4999", "%")) == "borderline"


# --- fixed bands, every edge, via the full normalise path --------------------------------------

@pytest.mark.parametrize("name,value,unit,expected", [
    ("HbA1c", "5.69", "%", "normal"), ("HbA1c", "5.7", "%", "borderline"), ("HbA1c", "6.4", "%", "borderline"),
    ("HbA1c", "6.45", "%", "borderline"), ("HbA1c", "6.5", "%", "abnormal"),
    ("HbA1c (IFCC)", "47", "mmol/mol", "borderline"),   # 6.450 %
    ("HbA1c (IFCC)", "48", "mmol/mol", "abnormal"),     # 6.542 %
    ("HbA1c (IFCC)", "39", "mmol/mol", "borderline"),   # 5.718 %
    ("HbA1c (IFCC)", "38", "mmol/mol", "normal"),       # 5.627 %
    ("FBS", "99", "mg/dL", "normal"), ("FBS", "100", "mg/dL", "borderline"), ("FBS", "125", "mg/dL", "borderline"),
    ("FBS", "126", "mg/dL", "abnormal"),
    ("PPBS", "139", "mg/dL", "normal"), ("PPBS", "140", "mg/dL", "borderline"), ("PPBS", "199", "mg/dL", "borderline"),
    ("PPBS", "200", "mg/dL", "abnormal"), ("PPBS", "11.1", "mmol/L", "borderline"), ("PPBS", "11.2", "mmol/L", "abnormal"),
    ("LDL Cholesterol (Direct)", "129", "mg/dL", "normal"), ("LDL", "130", "mg/dL", "borderline"),
    ("LDL", "159", "mg/dL", "borderline"), ("LDL", "160", "mg/dL", "abnormal"),
    ("LDL Cholesterol (Direct)", "4.14", "mmol/L", "abnormal"),   # 160.09
    ("LDL Cholesterol (Direct)", "4.13", "mmol/L", "borderline"), # 159.71
    ("Total Cholesterol", "199", "mg/dL", "normal"), ("Total Cholesterol", "200", "mg/dL", "borderline"),
    ("Total Cholesterol", "239", "mg/dL", "borderline"), ("Total Cholesterol", "240", "mg/dL", "abnormal"),
])
def test_fixed_band_edges_through_normalise(name, value, unit, expected):
    assert status(lab(name, value, unit)) == expected


def test_printed_range_and_flag_are_ignored_for_fixed_tests():
    """FBS 108 printed against 70–100 with H is borderline under fixed bands, not abnormal."""
    assert status(lab("Fasting Blood Sugar (FBS)", "108 H", "mg/dL", "70 - 100")) == "borderline"


# --- BP readings (Decision 33) ----------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("129/84", "normal"), ("130/80", "borderline"), ("120/85", "borderline"), ("139/89", "borderline"),
    ("140/80", "abnormal"), ("120/90", "abnormal"), ("140/90", "abnormal"), ("152/96", "abnormal"),
])
def test_bp_reading_is_worse_of_two(value, expected):
    f = normalise_fact(lab("BP", value, "mmHg", quote=f"BP: {value} mmHg"), ctx())
    assert f.canonical_name == "bp" and f.status == expected and len(f.reading) == 2


def test_bp_unit_from_quote_and_abnormal_implies_hypertension():
    f = normalise_fact(lab("BP", "150/96", None, quote="BP: 150/96 mmHg"), ctx())
    assert f.status == "abnormal" and f.implies_conditions == ["hypertension"]
    assert "unit taken from quote" in f.notes


def test_lab_with_no_unit_anywhere_is_unknown():
    f = normalise_fact(lab("FBS", "108", None, quote="FBS 108"), ctx())
    assert f.status == "unknown" and "no unit printed" in f.notes


# --- lab-range tests: TSH, ALT (Decision 21) ---------------------------------------------------------

@pytest.mark.parametrize("value,rng,expected", [
    ("35", "< 35", "normal"), ("35.5", "< 35", "borderline"), ("64", "< 35", "borderline"), ("70", "< 35", "borderline"),
    ("70.5", "< 35", "abnormal"), ("40", None, "normal"), ("80", None, "borderline"), ("81", None, "abnormal"),
    ("56", "15 - 56", "normal"), ("112", "15 - 56", "borderline"), ("113", "15 - 56", "abnormal"),
])
def test_alt_uses_the_lab_upper_limit(value, rng, expected):
    assert status(lab("SGPT (ALT)", value, "U/L", rng)) == expected


@pytest.mark.parametrize("value,unit,rng,expected", [
    ("5.50", "µIU/mL", "0.35 - 5.50", "normal"), ("5.51", "µIU/mL", "0.35 - 5.50", "abnormal"),
    ("0.35", "µIU/mL", "0.35 - 5.50", "normal"), ("0.34", "µIU/mL", "0.35 - 5.50", "abnormal"),
    ("4.0", "mIU/L", None, "normal"), ("4.1", "mIU/L", None, "abnormal"), ("9.8", "µIU/mL", "0.4 - 4.0", "abnormal"),
])
def test_tsh_range_and_fallback(value, unit, rng, expected):
    assert status(lab("TSH (Ultrasensitive)", value, unit, rng)) == expected


def test_unparsed_range_falls_back_and_is_noted():
    f = normalise_fact(lab("SGPT (ALT)", "64", "U/L", "see note"), ctx())
    assert f.status == "borderline" and any("fallback range used" in n for n in f.notes)


@pytest.mark.parametrize("s,expected", [
    ("< 35", (None, 35.0)), ("<= 35", (None, 35.0)), ("up to 40", (None, 40.0)), ("> 40", (40.0, None)),
    ("0.35 - 5.50", (0.35, 5.5)), ("70–110", (70.0, 110.0)), ("4,000 - 11,000", (4000.0, 11000.0)),
    ("Non-diabetic: < 5.7; Prediabetic: 5.7 - 6.4", None), (None, None),
])
def test_parse_range(s, expected):
    assert parse_range(s) == expected


# --- matching ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,key", [
    ("HbA1c (Glycated Haemoglobin)", "hba1c"), ("Glycated Haemoglobin (HbA1c)", "hba1c"), ("Haemoglobin", None),
    ("LDL Cholesterol (Calculated)", "ldl_cholesterol"), ("VLDL Cholesterol", None), ("HDL Cholesterol", None),
    ("Total Cholesterol", "total_cholesterol"), ("Fasting Plasma Glucose (FPG)", "fasting_glucose"),
    ("Glucose Post Prandial (2 hr)", "postprandial_glucose"), ("SGOT (AST)", None), ("SGPT (ALT)", "alt_sgpt"),
    ("Blood Pressure", "bp"), ("Systolic BP", "bp_systolic"), ("TSH (Ultrasensitive)", "tsh"),
])
def test_match_lab_test(name, key):
    assert match_lab_test(name, K) == key


def test_unit_spelling_only():
    assert norm_unit("µIU/mL") == norm_unit("uIU/ml") == norm_unit("μIU / mL") and norm_unit("U/L") != norm_unit("IU/L")


@pytest.mark.parametrize("s,expected", [("64 H", 64.0), ("7.20", 7.2), ("7,400", 7400.0), ("*H 6.5", 6.5),
                                        ("< 0.5", None), ("Positive", None), (None, None)])
def test_parse_number(s, expected):
    assert parse_number(s) == expected


def test_parse_reading():
    assert parse_reading("150/96 mmHg") == [150.0, 96.0]
    assert parse_reading("150/96, repeat 148/94") is None and parse_reading("1/2") is None


@pytest.mark.parametrize("s,expected", [
    ("08-Dec-2025", date(2025, 12, 8)), ("8 Dec 2025", date(2025, 12, 8)), ("08/12/2025", date(2025, 12, 8)),
    ("2025-12-08", date(2025, 12, 8)), ("Date: 30-Oct-2026", date(2026, 10, 30)), ("2019", None),
    ("Dec 2025", None), ("31/02/2025", None), (None, None),
])
def test_parse_date(s, expected):
    assert parse_date(s) == expected


@pytest.mark.parametrize("s,expected", [("46 Y", 46), ("46 yrs", 46), ("46", 46), ("Adult", None), ("150 Y", None)])
def test_parse_age(s, expected):
    assert parse_age(s) == expected


# --- drugs, ambiguity, indications (§6.1, Decisions 30, 63) --------------------------------------------

def med(quote, name="", indication=None):
    return fact("medication", name or quote, quote, indication=indication)


def test_brand_with_generic_maps_on_generic():
    f = normalise_fact(med("Tab. Zyquorel 40 (Telmisartan 40 mg) — 1 OD x 30 days", "Zyquorel 40"), ctx())
    assert f.canonical_name == "telmisartan" and f.implies_conditions[0] == "hypertension" and f.drug_ambiguity == "low"


@pytest.mark.parametrize("sex,age,amb", [("F", 15, "high"), ("F", 27, "high"), ("F", 45, "high"), ("F", 46, "low"),
                                         ("F", 14, "low"), ("M", 27, "low")])
def test_metformin_ambiguity_by_applicant(sex, age, amb):
    f = normalise_fact(med("Tab. Metformin 500 mg — 1 BD x 3 months"), ctx(sex=sex, age=age))
    assert f.drug_ambiguity == amb and "diabetes" in f.implies_conditions


def test_written_indication_for_other_condition_implies_nothing():
    line = "Tab. Metformin 500 mg — for PCOS, 1 BD x 3 months"
    f = normalise_fact(med(line, "Metformin", indication="PCOS"), ctx(line, sex="F", age=27))
    assert "diabetes" not in f.implies_conditions and f.indication_conditions == ["other"]
    assert "regular_medication" in f.implies_conditions   # still a Q_MEDS fact


def test_indication_found_from_the_line_when_extractor_gave_none():
    line = "Tab. Losartan 50 mg OD for BP, continue"
    f = normalise_fact(med(line, "Losartan"), ctx(line))
    assert f.indication_conditions == ["hypertension"] and "hypertension" in f.implies_conditions


def test_indication_not_in_the_line_is_ignored():
    """An extracted indication the drug line does not contain (hallucinated) never overrides the map."""
    line = "Tab. Metformin 500 mg — 1 BD after meals x 3 months"
    f = normalise_fact(med(line, "Metformin", indication="for PCOS"), ctx(line, sex="M", age=52))
    assert "diabetes" in f.implies_conditions and any("not in the drug line" in n for n in f.notes)


def test_unrecognised_indication_leaves_map_standing():
    line = "Tab. Atorvastatin 10 mg HS for knee pain"
    f = normalise_fact(med(line, "Atorvastatin"), ctx(line))
    assert "dyslipidemia" in f.implies_conditions and f.drug_ambiguity == "medium"
    assert any("unrecognised indication" in n for n in f.notes)


def test_aspirin_above_low_dose_is_not_mapped():
    assert normalise_fact(med("Tab. Aspirin 75 mg OD, continue"), ctx()).canonical_name == "aspirin_low_dose"
    f = normalise_fact(med("Tab. Aspirin 325 mg SOS"), ctx())
    assert f.canonical_name != "aspirin_low_dose" and f.drug_ambiguity is None


def test_unmapped_drug_implies_no_condition():
    f = normalise_fact(med("Tab. Azithromycin 500 mg — 1 OD x 3 days"), ctx())
    assert f.implies_conditions == [] and f.drug_ambiguity is None and f.regular is False


# M5 fix: a written indication naming a form condition is explicit (§6.1), even for a drug not in the map.

def test_unmapped_drug_with_written_indication_implies_the_stated_condition():
    line = "Tab. Foo 10 mg OD for HTN x 30 days"
    f = normalise_fact(med(line, "Foo"), ctx(line))
    assert f.indication_conditions == ["hypertension"] and f.drug_ambiguity is None
    assert f.implies_conditions == ["hypertension", "regular_medication"]


def test_unmapped_drug_with_extracted_indication_in_line():
    line = "Tab. Foo 10 mg — for sugar, 1 BD x 3 months"
    f = normalise_fact(med(line, "Foo", indication="sugar"), ctx(line))
    assert "diabetes" in f.implies_conditions


def test_unmapped_drug_with_other_indication_implies_nothing():
    line = "Tab. Foo 10 mg for PCOS"
    assert normalise_fact(med(line, "Foo"), ctx(line)).implies_conditions == []


@pytest.mark.parametrize("assertion", ["suspected", "negated", "family_history"])
def test_unmapped_drug_indication_needs_present_assertion(assertion):
    line = "Tab. Foo 10 mg for HTN"
    f = normalise_fact(fact("medication", "Foo", line, assertion=assertion), ctx(line))
    assert f.implies_conditions == []


def test_stated_indication_uses_the_explicit_window():
    """Explicit evidence for Q_HTN never goes stale; a mapped drug alone (implied) is stale after 2 years."""
    old = date(2023, 6, 1)
    stated = normalise_fact(med("Tab. Foo 10 mg OD for HTN", "Foo"), ctx("Tab. Foo 10 mg OD for HTN", doc_date=old))
    mapped = normalise_fact(med("Tab. Telmisartan 40 mg OD"), ctx("Tab. Telmisartan 40 mg OD", doc_date=old))
    assert "hypertension" in stated.implies_conditions and stated.stale is False
    assert "hypertension" in mapped.implies_conditions and mapped.stale is True


def test_mapped_drug_with_matching_indication_still_implies_once():
    line = "Tab. Losartan 50 mg OD for BP, continue"
    f = normalise_fact(med(line, "Losartan"), ctx(line))
    assert f.implies_conditions.count("hypertension") == 1 and f.drug_ambiguity == "low"


def test_negated_medication_implies_nothing():
    f = normalise_fact(fact("medication", "Telmisartan", "Not on Tab. Telmisartan 40 mg OD, continue",
                            assertion="negated"), ctx())
    assert f.implies_conditions == []


@pytest.mark.parametrize("text", ["Tab. Lumqarest 10 (Atorvastatin 10 mg)", "atorvastatin"])
def test_match_drug_whole_word(text):
    assert match_drug(text, K) == "atorvastatin"


def test_match_drug_does_not_match_inside_words():
    assert match_drug("Metforminx", K) is None


# --- diagnosis / advice / habit / hospitalisation --------------------------------------------------------

@pytest.mark.parametrize("assertion,implies", [("present", ["hypertension"]), ("suspected", []),
                                               ("negated", []), ("family_history", [])])
def test_diagnosis_assertion(assertion, implies):
    f = normalise_fact(fact("diagnosis", "HTN", "k/c/o HTN", assertion=assertion, condition="hypertension"), ctx())
    assert f.implies_conditions == implies


def test_diagnosis_without_condition_implies_nothing():
    assert normalise_fact(fact("diagnosis", "headache", "c/o headache x 1 week"), ctx()).implies_conditions == []


@pytest.mark.parametrize("quote,assertion,implies", [
    ("Smoker — 10 cigarettes/day x 15 years", "present", ["tobacco_use"]),
    ("Chews gutka daily", "present", ["tobacco_use"]),
    ("Non-smoker", "negated", []),
    ("Occasional alcohol", "present", []),
])
def test_habit_lexicon(quote, assertion, implies):
    assert normalise_fact(fact("habit", quote, quote, assertion=assertion), ctx()).implies_conditions == implies


def test_advice_starting_drug_is_checked_for_q_meds():
    line = "Start Tab. Losartan 50 mg OD for BP, continue"
    f = normalise_fact(fact("advice", "Start Losartan", line, condition="hypertension"), ctx(line))
    assert f.canonical_name == "losartan" and "hypertension" in f.implies_conditions and f.regular is True


# --- Q_MEDS on hand-written lines (Decision 65; independent of the spec snapshot) ---------------------------

@pytest.mark.parametrize("line,age_days,counts", [
    ("Tab. X 10 mg — 1 OD x 30 days", 10, True),
    ("Tab. X 10 mg — 1 OD x 30 days", 31, True),     # course over, but the document is <= 90 days old (Decision 50)
    ("Tab. X 10 mg — 1 OD x 30 days", 91, False),    # course over and the document is > 90 days old
    ("Tab. X 10 mg — 1 OD x 29 days", 10, False),    # course < 30 days: not regular
    ("Tab. X 10 mg — 1 BD x 3 months", 85, True),
    ("Tab. X 10 mg — 1 BD x 3 months", 120, False),
    ("Tab. X 10 mg — 1 OD, continue", 90, True),
    ("Tab. X 10 mg — 1 OD, continue", 91, False),
    ("Tab. X 10 mg — 1 HS, long term", 30, True),
    ("Inj. Y 12 units — SC at bedtime, continue", 30, True),
    ("Tab. X 10 mg — restart 1 OD", 30, True),
    ("Tab. X 650 mg — SOS", 1, False),
    ("Tab. X 650 mg — 1 TDS SOS x 60 days", 1, False),
    ("Tab. X 10 mg x 60 days", 1, False),             # no frequency
    ("Cap. Vitamin D3 60000 IU — 1 weekly x 8 weeks", 1, False),
    ("Tab. Calcium 500 mg — 1 OD, continue", 1, False),
    ("Tab. Multivitamin — 1 OD x 90 days", 1, False),
])
def test_q_meds_hand_written(line, age_days, counts):
    assert counts_for_q_meds(line, age_days, K) is counts


def test_q_meds_parts():
    assert is_supplement("Tab. Iron 100 mg OD", K) and not is_supplement("Tab. Ironex", K)
    assert is_regular("1 QID x 6 weeks", K) and not is_regular("1 QID x 4 weeks", K)
    assert is_current("x 6 months", 179, K) and not is_current("x 3 months", 120, K)


def test_join_dosing_lines():
    lines = ["Rx", "Tab. Metformin 500 mg", "1 BD after meals x 3 months", "Tab. Cefixime 200 mg — 1 BD x 5 days",
             "Review after 3 months"]
    assert join_dosing_lines(lines) == ["Tab. Metformin 500 mg 1 BD after meals x 3 months",
                                        "Tab. Cefixime 200 mg — 1 BD x 5 days"]


def test_line_in_document_prefers_the_single_line():
    """Regression (extract-v2 dev run): a quote on one line must not pick up the drug line above it."""
    text = "Tab. Metformin 500 mg — 1 BD after meals, continue\nTab. Cefixime 200 mg — 1 BD x 5 days\nReview"
    assert line_in_document("Tab. Cefixime 200 mg — 1 BD x 5 days", text) == "Tab. Cefixime 200 mg — 1 BD x 5 days"
    assert line_in_document("Review", text) == "Review"
    assert line_in_document("Tab. Metformin 500 mg", "Tab. Metformin 500 mg\n1 BD x 3 months\nX") == \
        "Tab. Metformin 500 mg 1 BD x 3 months"
    assert line_in_document("Tab. Metformin 500 mg 1 BD", "Tab. Metformin 500 mg\n1 BD x 3 months") == \
        "Tab. Metformin 500 mg 1 BD x 3 months"


def test_cefixime_next_to_metformin_implies_nothing():
    text = "Tab. Metformin 500 mg — 1 BD after meals, continue\nTab. Cefixime 200 mg — 1 BD x 5 days"
    f = normalise_fact(med("Tab. Cefixime 200 mg — 1 BD x 5 days", "Cefixime"), ctx(text))
    assert f.implies_conditions == [] and f.canonical_name != "metformin"


def test_undated_document_has_unknown_currency():
    f = normalise_fact(med("Tab. X 10 mg — 1 OD, continue"), ctx(doc_date=None))
    assert f.current is None and f.regular is True and "regular_medication" not in f.implies_conditions


# --- windows (§6.5) -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("question,kind,days,stale,outside", [
    ("Q_DIABETES", "diagnosis", 4000, False, False),   # explicit, "ever": never stale
    ("Q_DIABETES", "medication", 730, False, False),
    ("Q_DIABETES", "medication", 731, True, False),    # implied: 2 years
    ("Q_DIABETES", "lab", 4000, False, False),          # numeric: no window
    ("Q_THYROID", "diagnosis", 731, True, False),
    ("Q_TOBACCO", "habit", 731, True, False),
    ("Q_HOSP", "hospitalisation", 1825, False, False),
    ("Q_HOSP", "hospitalisation", 1826, False, True),   # outside the question: ignored
])
def test_window_flags(question, kind, days, stale, outside):
    from datetime import timedelta
    assert window_flags(question, kind, PROPOSAL - timedelta(days=days), PROPOSAL, K) == (stale, outside)


def test_hospitalisation_window_uses_admission_date():
    f = normalise_fact(fact("hospitalisation", "admission", "Admitted on 08-Dec-2020 with fever", date="2020-12-08"),
                       ctx(doc_date=date(2026, 1, 1)))
    assert f.evidence_date == date(2020, 12, 8) and f.outside_window is True


def test_old_drug_is_stale_but_old_diagnosis_is_not():
    old = date(2023, 1, 1)
    assert normalise_fact(med("Tab. Telmisartan 40 mg — 1 OD x 30 days"), ctx(doc_date=old)).stale is True
    assert normalise_fact(fact("diagnosis", "HTN", "k/c/o HTN", condition="hypertension"), ctx(doc_date=old)).stale is False


# --- documents and the age fallback (Decision 62) ---------------------------------------------------------------

def form(age=40, sex="F") -> ProposalForm:
    return ProposalForm(case_id="X", proposal_date=PROPOSAL, applicant=Applicant(age=age, sex=sex),
                        declarations=[Declaration(question_id="Q_DIABETES", answer="no")])


def test_printed_age_is_used():
    ex = DocumentExtraction(doc_id="X-D1", document_date=date(2024, 6, 1), patient_age=44,
                            facts=[med("Tab. Metformin 500 mg — 1 BD x 3 months")])
    nd = normalise_document(ex, DocumentText(doc_id="X-D1", doc_type="prescription", text=""), form(age=46))
    assert nd.patient_age == 44 and nd.patient_age_fallback is False and nd.facts[0].drug_ambiguity == "high"


def test_age_fallback_from_document_date_is_flagged():
    """Applicant 46 at proposal 2026-11-01; document 2024-11-02 is 1 full year earlier → 45 → Metformin high."""
    ex = DocumentExtraction(doc_id="X-D1", document_date=date(2024, 11, 2), patient_age=None,
                            facts=[med("Tab. Metformin 500 mg — 1 BD x 3 months")])
    nd = normalise_document(ex, DocumentText(doc_id="X-D1", doc_type="prescription", text=""), form(age=46))
    assert nd.patient_age == 45 and nd.patient_age_fallback is True
    assert nd.facts[0].drug_ambiguity == "high" and any("not printed" in n for n in nd.facts[0].notes)


def test_age_fallback_without_any_date_uses_applicant_age():
    ex = DocumentExtraction(doc_id="X-D1", facts=[])
    nd = normalise_document(ex, DocumentText(doc_id="X-D1", doc_type="prescription", text=""), form(age=46))
    assert nd.patient_age == 46 and nd.patient_age_fallback is True


# --- advice rule (§6.1 / Decision 19; fix logged as Decision 75) ------------------------------------------

@pytest.mark.parametrize("quote,tag", [
    ("Advised low-salt diet and daily walk for raised BP", "hypertension"),       # C010
    ("Advised to recheck BP after 3 months", "hypertension"),                     # C017
    ("Advised to recheck BP after 3 months", None),
    ("Advised foot care and regular sugar monitoring", "diabetes"),               # C040
    ("Diabetic diet. Review in diabetes OPD after 2 weeks with FBS and PPBS.", "diabetes"),   # C043
    ("Advised home BP monitoring x 2 weeks, then review", "hypertension"),        # C033
])
def test_lifestyle_or_monitoring_advice_implies_nothing(quote, tag):
    f = normalise_fact(fact("advice", quote, quote, condition=tag), ctx(quote))
    assert f.implies_conditions == []


def test_advice_starting_a_matching_drug_implies_its_condition():
    line = "Start Tab. Losartan 50 mg OD for BP"
    f = normalise_fact(fact("advice", "Start Losartan", line, condition="hypertension"), ctx(line))
    assert f.implies_conditions == ["hypertension"]


def test_advice_drug_for_another_condition_implies_nothing():
    line = "Start Tab. Losartan 50 mg OD"
    f = normalise_fact(fact("advice", "Start Losartan", line, condition="diabetes"), ctx(line))
    assert f.implies_conditions == []


def test_advice_drug_with_indication_for_other_condition_implies_nothing():
    line = "Start Tab. Metformin 500 mg BD for PCOS"
    f = normalise_fact(fact("advice", "Start Metformin", line, condition="diabetes"), ctx(line, sex="F", age=27))
    assert "diabetes" not in f.implies_conditions


def test_lipid_advice_is_explicit_without_a_drug():
    line = "Advised low-fat diet for high cholesterol"
    f = normalise_fact(fact("advice", line, line, condition="dyslipidemia"), ctx(line))
    assert f.implies_conditions == ["dyslipidemia"]


# --- condition cross-check on diagnosis facts (Decision 74) -------------------------------------------------

def test_lexicon_overrides_a_wrong_condition_tag():
    f = normalise_fact(fact("diagnosis", "Hypothyroidism", "Dx: Hypothyroidism (x 3 years)", condition="hypertension"), ctx())
    assert f.condition == "thyroid_disorder" and f.condition_overridden_from == "hypertension"
    assert f.implies_conditions == ["thyroid_disorder"] and any("overridden" in n for n in f.notes)


def test_family_history_override_still_implies_nothing():
    f = normalise_fact(fact("diagnosis", "hypothyroid", "Mother — hypothyroid", assertion="family_history",
                            condition="hypertension"), ctx())
    assert f.condition == "thyroid_disorder" and f.implies_conditions == []


@pytest.mark.parametrize("quote,tag", [
    ("k/c/o T2DM x 2 years, on diet control", "diabetes"),     # lexicon agrees
    ("c/o burning feet x 2 months", None),                     # lexicon finds nothing
    ("c/o burning feet x 2 months", "diabetes"),               # lexicon finds nothing: LLM tag stands
    ("k/c/o HTN and DM", "hypertension"),                      # two conditions: LLM tag stands
])
def test_llm_tag_stands_when_lexicon_does_not_name_exactly_one_other(quote, tag):
    f = normalise_fact(fact("diagnosis", quote, quote, condition=tag), ctx())
    assert f.condition == tag and f.condition_overridden_from is None


def test_code_does_not_add_a_condition_the_llm_left_empty():
    q = "Urinary tract infection with hyperglycaemia"
    f = normalise_fact(fact("diagnosis", q, q, condition=None), ctx())
    assert f.condition is None and f.implies_conditions == [] and any("not added by code" in n for n in f.notes)


# --- flag token in the unit (Decision 79) ---------------------------------------------------------------------

@pytest.mark.parametrize("unit,expected", [
    ("H U/L", ("U/L", "H")), ("U/L H", ("U/L", "H")), ("*H mg/dL", ("mg/dL", "*H")), ("mg/dL *L", ("mg/dL", "*L")),
    ("U/L", ("U/L", None)), ("H", ("H", None)), (None, (None, None)), ("mmol/L", ("mmol/L", None)),
    ("High U/L", ("High U/L", None)),
])
def test_strip_flag(unit, expected):
    from evident.normalise import strip_flag
    assert strip_flag(unit) == expected


def test_alt_with_flag_in_unit_is_still_borderline():
    """Regression (C047 under extract-v4): value '64', unit 'H U/L', range '< 35'."""
    f = normalise_fact(lab("SGPT (ALT)", "64", "H U/L", "< 35", quote="SGPT (ALT) 64 H U/L < 35"), ctx())
    assert f.status == "borderline" and f.canonical_unit == "U/L" and any("stripped" in n for n in f.notes)


@pytest.mark.parametrize("unit", ["mmHg", "mIU/L", "µIU/mL", "U/L", "lakh/cumm", "IU/L"])
def test_strip_flag_leaves_plain_units_unchanged(unit):
    from evident.normalise import strip_flag
    assert strip_flag(unit) == (unit, None)
