"""eval/metrics.py on toy CaseResults over real dev specs (C001 clear, C033 refer, C040 likely).
All data is synthetic."""

from eval.metrics import TARGETS, compute, match, target_met
from evident.models import CaseResult, Finding, SourceSpan
from evident.specs import load_all_specs

SPECS = {s.case_id: s for s in load_all_specs() if s.case_id in ("C001", "C033", "C040")}
TEXTS = {"C033-D1": "BP: 150/94 mmHg\n?HTN", "C040-D1": "k/c/o T2DM x 2 years, on diet control", "C001-D1": "x"}


def fnd(q, cond, strength, quote, doc, verified=True, spans=None, dropped=None, amb=None):
    return Finding(question_id=q, condition=cond, strength=strength, reasoning="t", verified=verified,
                   evidence=[SourceSpan(doc_id=doc, quote=quote)], span_verified=spans if spans is not None else [verified],
                   drug_ambiguity=amb, dropped_reason=dropped)


def res(case, verdict, findings=(), run=0, failed=(), latency=100, tokens=(None, None)):
    return CaseResult(case_id=case, system="hybrid", run_idx=run, verdict=verdict, findings=list(findings),
                      failed_documents=list(failed), latency_ms=latency, prompt_tokens=tokens[0],
                      completion_tokens=tokens[1])


HTN = fnd("Q_HTN", "hypertension", "numeric", "BP: 150/94 mmHg", "C033-D1")
DM = fnd("Q_DIABETES", "diabetes", "explicit", "k/c/o T2DM x 2 years, on diet control", "C040-D1")


def perfect(run=0):
    return [res("C001", "clear", run=run), res("C033", "refer", [HTN], run=run),
            res("C040", "likely_non_disclosure", [DM], run=run)]


def test_perfect_results():
    m = compute(perfect(0) + perfect(1), SPECS, TEXTS)
    assert m["verdict_accuracy"]["value"] == 1.0 and m["verdict_accuracy_per_run"] == [1.0, 1.0]
    assert m["finding_recall"]["value"] == 1.0 and m["finding_precision"]["value"] == 1.0
    assert m["dangerous_misses"]["n"] == 0 and m["consistency_across_seeds"]["value"] == 1.0
    assert all(target_met(m, t) for t in TARGETS)


def test_dangerous_miss_and_false_flag():
    rows = [res("C001", "likely_non_disclosure", [DM]), res("C033", "refer", [HTN]), res("C040", "clear")]
    m = compute(rows, SPECS, TEXTS)
    assert m["dangerous_misses"] == {"n": 1, "d": 1, "value": 1.0}
    assert m["false_flags"] == {"n": 1, "d": 1, "value": 1.0}
    assert m["confusion"]["likely_non_disclosure"]["clear"] == 1
    assert not target_met(m, "dangerous_misses")


def test_refer_is_not_a_dangerous_miss():
    m = compute([res("C040", "refer", [])], SPECS, TEXTS)
    assert m["dangerous_misses"]["n"] == 0 and m["verdict_accuracy"]["value"] == 0.0


def test_consistency_is_across_all_runs():
    rows = perfect(0) + [res("C001", "refer", run=1), res("C033", "refer", [HTN], run=1),
                         res("C040", "likely_non_disclosure", [DM], run=1)]
    m = compute(rows, SPECS, TEXTS)
    assert m["consistency_across_seeds"] == {"n": 2, "d": 3, "value": 0.6667}
    assert m["verdict_accuracy_per_run"] == [1.0, 0.6667]


def test_collapse_before_matching_counts_collapsed():
    extra = fnd("Q_DIABETES", "diabetes", "implied", "k/c/o T2DM", "C040-D1", amb="high")
    m = compute([res("C040", "likely_non_disclosure", [DM, extra])], SPECS, TEXTS)
    assert m["collapsed_away"] == 1 and m["finding_precision"]["value"] == 1.0


def test_wrong_question_or_low_score_does_not_match():
    wrong_q = fnd("Q_HTN", "hypertension", "explicit", "k/c/o T2DM x 2 years, on diet control", "C040-D1")
    far = fnd("Q_DIABETES", "diabetes", "explicit", "something else entirely", "C040-D1")
    assert match([wrong_q], SPECS["C040"].expected.findings) == []
    assert match([far], SPECS["C040"].expected.findings) == []


def test_dropped_findings_are_not_predicted_but_count_for_faithfulness():
    bad = fnd("Q_DIABETES", "diabetes", "explicit", "invented", "C040-D1", verified=False, dropped="unverified")
    partial = Finding(question_id="Q_HTN", condition="hypertension", strength="explicit", reasoning="t",
                      evidence=[SourceSpan(doc_id="C040-D1", quote="a"), SourceSpan(doc_id="C040-D1", quote="b")],
                      span_verified=[True, False], dropped_reason="unverified")
    m = compute([res("C040", "likely_non_disclosure", [DM, bad, partial])], SPECS, TEXTS)
    assert m["finding_precision"]["value"] == 1.0
    assert m["evidence_faithfulness"] == {"n": 2, "d": 4, "value": 0.5}
    assert m["unverified_with_a_passing_span"] == 1 and m["dropped"] == {"unverified": 2}


def test_failures_latency_tokens():
    rows = [res("C001", "refer", failed=["C001-D1"], latency=10, tokens=(100, 20)),
            res("C033", "refer", [HTN], latency=30, tokens=(200, 40))]
    m = compute(rows, SPECS, TEXTS)
    assert m["case_runs_with_failures"] == 1 and m["failed_documents"] == 1
    assert m["latency_ms_p50"] == 10 and m["latency_ms_p95"] == 30 and m["tokens_mean"] == 180.0


def test_targets_are_decision_80():
    assert TARGETS == {"verdict_accuracy_mean": (">=", 0.87), "dangerous_misses": ("==", 0),
                       "false_flags": ("==", 0), "consistency_across_seeds": (">=", 0.9333),
                       "finding_recall": (">=", 0.85), "evidence_faithfulness": (">=", 0.98)}


# --- Decision 86: top-tier matching ----------------------------------------------------------------------

TEXTS2 = {"C040-D1": "Other explicit line\nk/c/o T2DM x 2 years, on diet control\nTab. Metformin 500 mg"}
EARLY = fnd("Q_DIABETES", "diabetes", "explicit", "Other explicit line", "C040-D1")   # collapse keeps this (position)


def test_tier_rule_matches_any_top_tier_finding():
    rows = [res("C040", "likely_non_disclosure", [DM, EARLY])]
    new = compute(rows, SPECS, TEXTS2)
    old = compute(rows, SPECS, TEXTS2, rule="collapsed")
    assert new["match_rule"] == "tier" and new["finding_recall"]["value"] == 1.0
    assert new["finding_precision"] == {"n": 1, "d": 1, "value": 1.0}     # still one predicted per question
    assert old["finding_recall"]["value"] == 0.0 and old["finding_precision"]["value"] == 0.0


def test_tier_rule_ignores_lower_tiers_and_dropped():
    implied = fnd("Q_DIABETES", "diabetes", "implied", "k/c/o T2DM x 2 years, on diet control", "C040-D1", amb="high")
    dropped = fnd("Q_DIABETES", "diabetes", "explicit", "k/c/o T2DM x 2 years, on diet control", "C040-D1",
                  dropped="unverified")
    m = compute([res("C040", "likely_non_disclosure", [EARLY, implied, dropped])], SPECS, TEXTS2)
    assert m["finding_recall"]["value"] == 0.0


def test_unknown_rule_is_an_error():
    import pytest
    with pytest.raises(ValueError):
        compute([res("C040", "clear")], SPECS, TEXTS2, rule="loose")
