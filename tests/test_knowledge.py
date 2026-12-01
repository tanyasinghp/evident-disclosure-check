"""Knowledge files load, are internally consistent, and every entry awaits human verification."""

import pytest

from evident.knowledge import load_knowledge

K = load_knowledge()


def test_every_entry_marked_verify_true_with_note():
    entries = K.all_entries()
    assert len(entries) == (len(K.lab_tests) + len(K.conversions) + len(K.drugs) + len(K.questions)
                            + len(K.conditions.indications) + len(K.conditions.habits))
    assert [name for name, e in entries if e.verify is not True or not e.verify_note.strip()] == []


def test_all_eight_questions_present():
    assert len(K.questions) == 8


@pytest.mark.parametrize("test,value,status", [
    ("hba1c", 5.69, "normal"), ("hba1c", 5.7, "borderline"), ("hba1c", 6.4, "borderline"),
    ("hba1c", 6.49, "borderline"), ("hba1c", 6.5, "abnormal"),
    ("fasting_glucose", 99.9, "normal"), ("fasting_glucose", 100, "borderline"),
    ("fasting_glucose", 125.9, "borderline"), ("fasting_glucose", 126, "abnormal"),
    ("postprandial_glucose", 139.9, "normal"), ("postprandial_glucose", 140, "borderline"),
    ("postprandial_glucose", 200, "abnormal"),
    ("bp_systolic", 129, "normal"), ("bp_systolic", 130, "borderline"), ("bp_systolic", 139, "borderline"),
    ("bp_systolic", 140, "abnormal"),
    ("bp_diastolic", 84, "normal"), ("bp_diastolic", 85, "borderline"), ("bp_diastolic", 89, "borderline"),
    ("bp_diastolic", 90, "abnormal"),
    ("ldl_cholesterol", 129, "normal"), ("ldl_cholesterol", 130, "borderline"),
    ("ldl_cholesterol", 159, "borderline"), ("ldl_cholesterol", 160, "abnormal"),
    ("total_cholesterol", 199, "normal"), ("total_cholesterol", 200, "borderline"),
    ("total_cholesterol", 239, "borderline"), ("total_cholesterol", 240, "abnormal"),
])
def test_fixed_band_edges(test, value, status):
    assert K.lab_tests[test].status_for(value) == status


@pytest.mark.parametrize("value,uln,status", [
    (40, 40, "normal"), (40.5, 40, "borderline"), (80, 40, "borderline"), (80.5, 40, "abnormal"),
    (100, 56, "borderline"), (113, 56, "abnormal"),
])
def test_alt_up_to_2x_uln_is_borderline(value, uln, status):
    """Decision 21: > ULN and <= 2 × ULN -> borderline; > 2 × ULN -> abnormal."""
    assert K.lab_tests["alt_sgpt"].range_status(value, None, uln) == status


def test_tsh_has_no_borderline_band():
    tsh = K.lab_tests["tsh"]
    assert tsh.range_status(4.1, 0.4, 4.0) == "abnormal" and tsh.range_status(0.3, 0.4, 4.0) == "abnormal"
    assert tsh.range_status(2.5, 0.4, 4.0) == "normal"


def test_lab_range_tests_have_fallbacks():
    assert K.lab_tests["tsh"].fallback_range.model_dump() == {"low": 0.4, "high": 4.0}
    assert K.lab_tests["alt_sgpt"].fallback_range.high == 40


def _conv(analyte, from_unit):
    return next(c for c in K.conversions if analyte in c.analytes and c.from_unit == from_unit)


def test_conversions_match_appendix_a():
    assert _conv("fasting_glucose", "mmol/L").apply(7.4) == pytest.approx(133.2)
    assert _conv("hba1c", "mmol/mol").apply(48) == pytest.approx(48 / 10.929 + 2.15)
    assert _conv("ldl_cholesterol", "mmol/L").apply(4.0) == pytest.approx(154.68)


@pytest.mark.parametrize("mmol", [5.6, 6.0, 6.4, 6.9])
def test_decision_12_unit_trap_range_is_borderline(mmol):
    """5.6–6.9 mmol/L sits above a typical printed range (3.9–5.5) but is borderline by fixed cut-off."""
    mg = _conv("fasting_glucose", "mmol/L").apply(mmol)
    assert K.lab_tests["fasting_glucose"].status_for(mg) == "borderline"


def test_drug_map_matches_appendix_b():
    d = {k: (v.condition, v.ambiguity) for k, v in K.drugs.items()}
    assert d["metformin"] == ("diabetes", "low")   # default; high for women 15-45 (Decision 30)
    assert d["telmisartan"] == ("hypertension", "low")
    assert d["amlodipine"] == ("hypertension", "medium")
    assert d["atorvastatin"] == ("dyslipidemia", "medium")
    assert d["levothyroxine"] == ("thyroid_disorder", "low")
    assert d["clopidogrel"] == (None, "high")          # Q_MEDS only
    assert d["salbutamol"] == (None, "medium")         # Q_MEDS only


@pytest.mark.parametrize("sex,age,amb", [
    ("F", 14, "low"), ("F", 15, "high"), ("F", 27, "high"), ("F", 45, "high"), ("F", 46, "low"),
    ("M", 24, "low"), ("M", 52, "low"),
])
def test_metformin_ambiguity_depends_on_applicant(sex, age, amb):
    assert K.drugs["metformin"].ambiguity_for(sex, age) == amb


def test_other_drugs_have_fixed_ambiguity():
    assert all(not d.ambiguity_by_applicant for n, d in K.drugs.items() if n != "metformin")


@pytest.mark.parametrize("s,d,status", [
    (128, 82, "normal"), (132, 84, "borderline"), (124, 86, "borderline"), (139, 89, "borderline"),
    (140, 80, "abnormal"), (120, 90, "abnormal"), (150, 96, "abnormal"),
])
def test_bp_reading_is_worse_of_components(s, d, status):
    """Decision 33: one `bp` key per reading; band values unchanged in bp_systolic / bp_diastolic."""
    assert K.reading_status("bp", [s, d]) == status


def test_bp_alias_resolves_to_combined_key():
    from evident.specs import lab_test_in
    assert lab_test_in("BP: 134/82 mmHg", K) == "bp"
    assert lab_test_in("Blood Pressure 148/92", K) == "bp"


def test_aliases_unique_across_drugs():
    seen: dict[str, str] = {}
    for name, drug in K.drugs.items():
        for a in drug.aliases:
            assert a.lower() not in seen, f"{a} in both {seen.get(a.lower())} and {name}"
            seen[a.lower()] = name


def test_lookback_windows_match_decision_16():
    q = K.questions
    for qid in ("Q_DIABETES", "Q_HTN", "Q_LIPIDS", "Q_LIVER"):
        lb = q[qid].lookback
        assert lb.explicit.window_days is None and lb.numeric.window_days is None
        assert (lb.implied.window_days, lb.implied.outside) == (730, "stale")
    for qid in ("Q_THYROID", "Q_TOBACCO"):
        for w in (q[qid].lookback.explicit, q[qid].lookback.implied, q[qid].lookback.numeric):
            assert (w.window_days, w.outside) == (730, "stale")
    assert (q["Q_HOSP"].lookback.explicit.window_days, q["Q_HOSP"].lookback.explicit.outside) == (1825, "ignore")
    assert q["Q_MEDS"].current.rx_max_age_days == 90 and q["Q_MEDS"].lookback is None
