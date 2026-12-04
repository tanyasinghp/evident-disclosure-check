"""baselines/rules_only.py on toy documents (not dev documents). All data is synthetic. Not medical advice."""

from datetime import date

from baselines.rules_only import RegexExtractor, document_date, extract_facts, patient_age_sex
from evident.knowledge import load_knowledge
from evident.models import DocumentText

K = load_knowledge()


def facts(text, doc_type="prescription"):
    return extract_facts(text, doc_type, K)


def by_kind(fs, kind):
    return [f for f in fs if f.kind == kind]


def test_inline_labs():
    fs = by_kind(facts("BP: 152/96 mmHg\nTSH (02-Sep-2026): 6.8 mIU/L\nHbA1c 7.1 % (4.0-5.6)"), "lab")
    assert [(f.name, f.value_text, f.unit) for f in fs] == [("BP", "152/96", "mmHg"), ("TSH", "6.8", "mIU/L"),
                                                           ("HbA1c", "7.1", "%")]
    assert fs[1].date == "2026-09-02" and fs[2].ref_range == "4.0-5.6"


def test_table_lab_one_cell_per_line():
    text = "Test Name\nResult\nUnit\nFasting Blood Sugar (FBS)\n131\nH\nmg/dL 70 - 100\nSGPT (ALT)\n88 H\nU/L\n< 40\nMethod: HPLC"
    fs = by_kind(facts(text, "lab_report"), "lab")
    assert [(f.name, f.value_text, f.unit, f.ref_range) for f in fs] == [
        ("Fasting Blood Sugar", "131 H", "mg/dL", "70 - 100"), ("SGPT (ALT)", "88 H", "U/L", "< 40")]
    assert fs[0].span.quote == "Fasting Blood Sugar (FBS) 131 H mg/dL 70 - 100"


def test_range_lines_with_condition_words_are_not_diagnoses():
    text = "HbA1c (Glycated Haemoglobin)\n5.5\n%\nNon-diabetic: < 5.7; Prediabetic: 5.7 - 6.4; Diabetic: >= 6.5"
    fs = facts(text, "lab_report")
    assert [f.kind for f in fs] == ["lab"]


def test_medication_lines_with_dosing_line_and_generic_in_brackets():
    fs = by_kind(facts("Rx\nTab. Brandx 20 (Rosuvastatin 20 mg) — 1 HS\n1 HS x 90 days\nInj. Insulin Aspart 6 units — SC TDS"),
                 "medication")
    assert [f.name for f in fs] == ["Rosuvastatin", "Insulin Aspart"]
    assert fs[0].span.quote.endswith("1 HS x 90 days")


def test_diagnosis_assertions():
    text = ("k/c/o HTN x 4 years\nNo k/c/o DM\n?Hypothyroidism\nFamily history: Father k/c/o DM; Mother — HTN\n"
            "Dx: Dyslipidaemia")
    got = [(f.condition, f.assertion) for f in by_kind(facts(text), "diagnosis")]
    assert got == [("hypertension", "present"), ("diabetes", "negated"), ("thyroid_disorder", "suspected"),
                   ("diabetes", "family_history"), ("hypertension", "family_history"), ("dyslipidemia", "present")]


def test_condition_words_without_a_diagnosis_cue_are_ignored():
    assert by_kind(facts("Liver Function Test (LFT)\nGlucometer readings to be maintained"), "diagnosis") == []


def test_advice_lines_are_advice_not_diagnosis():
    fs = facts("Advised low-salt diet for raised BP\nReview after 2 weeks with home BP readings")
    assert [f.kind for f in fs] == ["advice", "advice"] and fs[0].condition == "hypertension"


def test_discharge_sections_and_admission():
    text = ("Discharge Summary\nDate of Admission: 02-Mar-2026\nDate of Discharge: 05-Mar-2026\nDiagnosis\n"
            "Acute gastroenteritis with hypertension\nHistory\nAdmitted on 02-Mar-2026 with vomiting x 2 days.\n"
            "Advice on discharge\nLow-salt diet. Review in medicine OPD for BP.")
    fs = facts(text, "discharge_summary")
    hosp = by_kind(fs, "hospitalisation")
    assert len(hosp) == 1 and hosp[0].date == "2026-03-02" and hosp[0].span.quote.startswith("Admitted on")
    assert [(f.condition, f.assertion) for f in by_kind(fs, "diagnosis")] == [("hypertension", "present")]
    assert [f.kind for f in fs if "Low-salt" in f.span.quote] == ["advice"]


def test_admission_header_used_when_no_admitted_sentence():
    fs = facts("Discharge Summary\nDate of Admission: 02-Mar-2026\nDiagnosis\nDengue fever", "discharge_summary")
    assert [f.date for f in by_kind(fs, "hospitalisation")] == ["2026-03-02"]


def test_habits():
    fs = facts("Smokes 5 bidis/day x 10 years\nNon-smoker\nAdvised to quit smoking")
    assert [(f.kind, f.assertion) for f in fs] == [("habit", "present"), ("habit", "negated"), ("advice", "present")]


def test_header_date_age_sex():
    lab = ["Patient", "X Y", "Age/Sex", "52 Y / F", "Collected", "01-Sep-2026", "Reported", "02-Sep-2026"]
    assert document_date(lab, "lab_report") == "02-Sep-2026" and patient_age_sex(lab) == ("52 Y", "F")
    ds = ["Date of Admission: 02-Mar-2026", "Date of Discharge: 05-Mar-2026"]
    assert document_date(ds, "discharge_summary") == "05-Mar-2026"
    rx = ["Name: A B Age/Sex: 41 Y /M Date: 27-Oct-2026"]
    assert document_date(rx, "prescription") == "27-Oct-2026" and patient_age_sex(rx) == ("41 Y", "M")


def test_extractor_output_and_quotes_are_in_the_text():
    text = "Clinic\nDate: 03-Oct-2026\nName: A   Age/Sex: 45 Y / M\nk/c/o T2DM\nTab. Metformin 500 mg — 1 BD, continue\n"
    ex = RegexExtractor(K)(DocumentText(doc_id="Z-D1", doc_type="prescription", text=text))
    assert ex.document_date == date(2026, 10, 3) and ex.patient_age == 45 and ex.patient_sex == "M"
    assert all(f.span.doc_id == "Z-D1" and f.span.quote in text for f in ex.facts) and not ex.failed
