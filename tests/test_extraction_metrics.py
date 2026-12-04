"""eval/extraction_metrics.py on toy rows built over real dev specs (C033, C040). All data is synthetic."""

import pytest

from eval.extraction_metrics import TARGETS, compute, spec_anchors, target_met, trap_hits, trap_lines
from evident.specs import load_all_specs

SPECS = {s.case_id: s for s in load_all_specs() if s.case_id in ("C033", "C040")}


def f(kind, quote, assertion="present", condition=None, status="unknown", implies=(), name="x"):
    return {"kind": kind, "name": name, "span": {"doc_id": "", "quote": quote}, "assertion": assertion,
            "condition": condition, "status": status, "implies_conditions": list(implies), "canonical_name": name,
            "notes": []}


def row(run, case, facts, date=None, age=None, failed=False, attempts=1):
    doc = SPECS[case].documents[0]
    return {"run_idx": run, "seed": 42 + run, "case_id": case, "doc_id": doc.doc_id,
            "extraction": {"failed": failed, "attempts": attempts, "facts": facts,
                           "document_date": date or doc.date.isoformat(), "patient_age": age or doc.content.patient.age,
                           "latency_ms": 1, "prompt_tokens": 1, "completion_tokens": 1},
            "normalised": None if failed else {"facts": facts},
            "quote_checks": [{"found": True, "method": "exact", "score": 100.0} for _ in facts]}


GOOD_C033 = [f("lab", "BP: 150/94 mmHg", status="abnormal", implies=["hypertension"]),
             f("diagnosis", "?HTN", "suspected", "hypertension")]
GOOD_C040 = [f("diagnosis", "k/c/o T2DM x 2 years, on diet control", condition="diabetes", implies=["diabetes"]),
             f("diagnosis", "No k/c/o HTN", "negated", "hypertension")]


def test_anchor_and_trap_lines_from_specs():
    assert [a.text for a in spec_anchors(SPECS["C033"])] == ["BP: 150/94 mmHg"]
    assert trap_lines(SPECS["C033"]) == [("suspected_trap", "?HTN")]
    assert trap_lines(SPECS["C040"]) == [("negation_trap", "No k/c/o HTN")]


def test_perfect_rows_meet_every_target():
    m = compute([row(0, "C033", GOOD_C033), row(0, "C040", GOOD_C040)], SPECS)
    assert m["anchor_recall"]["value"] == 1.0 and m["normalised_correct_rate"]["value"] == 1.0
    assert m["trap_facts_matched"] == 2 and m["trap_facts_harmful"] == 0 and m["trap_facts_strict"] == 0
    assert all(target_met(m, t) for t in TARGETS)


def test_trap_read_as_present_is_harmful():
    bad = [GOOD_C040[0], f("diagnosis", "k/c/o HTN", "present", "hypertension", implies=["hypertension"])]
    hits = trap_hits(SPECS["C040"], bad)
    assert len(hits) == 1 and hits[0]["harmful"] and hits[0]["strict"]


def test_present_without_condition_is_strict_only():
    """Decision 72: a trap-line fact about the patient with no condition implies nothing; not harmful."""
    hits = trap_hits(SPECS["C033"], [f("diagnosis", "?HTN", "present", None)])
    assert hits[0]["strict"] and not hits[0]["harmful"]


def test_wrong_kind_of_non_present_assertion_is_strict_only():
    hits = trap_hits(SPECS["C040"], [f("diagnosis", "No k/c/o HTN", "suspected", "hypertension")])
    assert hits[0]["strict"] and not hits[0]["harmful"]


def test_failed_document_counts_against_recall_date_and_age():
    m = compute([row(0, "C033", [], failed=True, attempts=2), row(0, "C040", GOOD_C040)], SPECS)
    assert m["schema_failures"] == 1 and m["anchor_recall"] == {"n": 1, "d": 2, "value": 0.5}
    assert m["document_date_accuracy"]["value"] == 0.5 and m["patient_age_accuracy"]["value"] == 0.5
    assert not target_met(m, "schema_failures")


def test_wrong_date_and_age():
    m = compute([row(0, "C033", GOOD_C033, date="2026-10-03", age=74)], SPECS)
    assert m["document_date_accuracy"]["value"] == 0.0 and m["patient_age_accuracy"]["value"] == 0.0


def test_recalled_but_normalised_wrong():
    facts = [f("lab", "BP: 150/94 mmHg", status="normal")]
    m = compute([row(0, "C033", facts)], SPECS)
    assert m["anchor_recall"]["value"] == 1.0 and m["normalised_correct_rate"]["value"] == 0.0


def test_quote_below_80_is_not_recalled():
    m = compute([row(0, "C033", [f("lab", "Pulse: 78/min")])], SPECS)
    assert m["anchor_recall"]["value"] == 0.0


def test_consistency_is_all_runs_not_mean():
    rows = [row(0, "C033", GOOD_C033), row(1, "C033", []), row(0, "C040", GOOD_C040), row(1, "C040", GOOD_C040)]
    m = compute(rows, SPECS)
    assert m["anchor_recall"]["value"] == 0.75 and m["anchors_recalled_all_runs"]["value"] == 0.5
    assert m["anchor_recall_per_run"] == [1.0, 0.5] and m["anchor_recall_std"] == pytest.approx(0.25)


def test_targets_are_the_logged_decision():
    assert TARGETS == {"anchor_recall": (">=", 0.90), "quote_faithfulness": (">=", 0.98),
                       "schema_failures": ("==", 0), "trap_facts_harmful": ("==", 0),
                       "document_date_accuracy": (">=", 0.95), "patient_age_accuracy": (">=", 0.95)}


def test_quote_span_lines():
    from eval.extraction_metrics import quote_span_lines
    text = "SGPT (ALT)\n64 H\nU/L\n< 35\nTab. X 10 mg\n1 OD x 30 days\nReview"
    assert quote_span_lines("SGPT (ALT) 64 H U/L < 35", text) == 4
    assert quote_span_lines("Tab. X 10 mg 1 OD x 30 days", text) == 2
    assert quote_span_lines("Review", text) == 1
    assert quote_span_lines("not in the text", text) is None


def test_multiline_quotes_counts_per_run():
    from eval.extraction_metrics import multiline_quotes
    text = "A\nB\nC\nD"
    rows = [{"run_idx": 0, "doc_id": "D", "extraction": {"facts": [
        {"kind": "diagnosis", "span": {"quote": "A B C"}}, {"kind": "lab", "span": {"quote": "B C D"}},
        {"kind": "advice", "span": {"quote": "A"}}, {"kind": "advice", "span": {"quote": "zzz"}}]}}]
    assert multiline_quotes(rows, {"D": text}) == {0: {"over_limit": 2, "over_limit_non_lab": 1, "not_located": 1, "facts": 4}}
