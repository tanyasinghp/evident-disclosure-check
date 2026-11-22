"""Mini-experiment plumbing, tested without an LLM."""

import json
import sys
from pathlib import Path

from evident.config import REPO_ROOT
from evident.models import LLMCaseOutput

sys.path.insert(0, str(REPO_ROOT / "experiments" / "mini"))
CONTENT_SHA = "bc524be5896b"  # documents + declarations as used by runs/mini_20261122-224558
import report_mini  # noqa: E402
import run_mini  # noqa: E402


def test_cases_load_and_match_spec():
    cases = {c.case_id: c for c in run_mini.load_cases()}
    assert list(cases) == ["M1", "M2", "M2b", "M3", "M4", "M5"]
    assert cases["M4"].applicant.age == 27 and cases["M4"].applicant.sex == "F"
    assert [d.question_id for d in cases["M4"].declarations] == ["Q_DIABETES"]
    assert {d.question_id for d in cases["M3"].declarations} == {"Q_HTN", "Q_MEDS"}
    assert cases["M5"].expected_verdict == "clear"
    assert cases["M4"].expected_verdict == "refer"


def test_m2b_is_m2_without_reference_range():
    cases = {c.case_id: c for c in run_mini.load_cases()}
    m2, m2b = cases["M2"].documents[0].text, cases["M2b"].documents[0].text
    assert "3.9 - 5.5" in m2 and "3.9 - 5.5" not in m2b
    assert "7.4" in m2b and "mmol/L" in m2b


def test_no_real_lab_names_marker():
    for c in run_mini.load_cases():
        for d in c.documents:
            assert "(invented)" in d.text


def test_user_message_contains_docs_and_declarations():
    case = run_mini.load_cases()[3]  # M3
    msg = run_mini.render_user_message(case)
    assert "Q_HTN: no" in msg and "Q_MEDS: no" in msg
    assert "=== doc_id: M3-D1 | doc_type: prescription ===" in msg
    assert "Telmisartan 40 mg" in msg


def test_check_findings_marks_verified_and_bad_doc_id():
    case = run_mini.load_cases()[3]  # M3
    out = LLMCaseOutput.model_validate({
        "verdict": "likely_non_disclosure",
        "findings": [
            {"question_id": "Q_HTN", "condition": "hypertension", "strength": "implied",
             "evidence": [{"doc_id": "M3-D1", "quote": "Telmisartan 40 mg"}], "reasoning": "r"},
            {"question_id": "Q_MEDS", "condition": "regular medication", "strength": "explicit",
             "evidence": [{"doc_id": "D1", "quote": "1 OD x 30 days"}], "reasoning": "r"},
            {"question_id": "Q_HTN", "condition": "hypertension", "strength": "numeric",
             "evidence": [{"doc_id": "M3-D1", "quote": "BP 150/96 mmHg"}], "reasoning": "r"},
        ],
    })
    findings, checks = run_mini.check_findings(case, out)
    assert [f.verified for f in findings] == [True, False, False]
    assert [c["doc_id_valid"] for c in checks] == [True, False, True]


def _fake_row(temp, case_id, run_idx, verdict, expected, quote_found=True):
    return {
        "temperature": temp, "case_id": case_id, "run_idx": run_idx, "seed": 42 + run_idx,
        "expected_verdict": expected, "status": "ok", "raw": "{}", "error": None, "attempts": 1,
        "result": {"case_id": case_id, "system": "llm_only", "run_idx": run_idx, "verdict": verdict,
                   "findings": [], "latency_ms": 1000 + run_idx, "prompt_tokens": 500,
                   "completion_tokens": 100},
        "quote_checks": [{"finding_idx": 0, "doc_id": "D", "quote": "q", "doc_id_valid": True,
                          "found": quote_found, "method": "exact" if quote_found else "none",
                          "score": 100.0 if quote_found else 40.0}],
    }


def test_report_from_fake_run(tmp_path: Path):
    cases = run_mini.load_cases()
    run_dir = tmp_path / "runs" / "mini_fake"
    run_dir.mkdir(parents=True)
    rows = []
    for t in (0.2, 0.7):
        for c in cases:
            for i in range(5):
                v = c.expected_verdict if not (c.case_id == "M4" and i == 0) else "clear"
                rows.append(_fake_row(t, c.case_id, i, v, c.expected_verdict, quote_found=(i != 1)))
    (run_dir / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    (run_dir / "meta.json").write_text(json.dumps({
        "model": "fake", "temperatures": [0.2, 0.7], "k_runs": 5, "base_seed": 42, "num_ctx": 8192,
        "git_commit": "abc", "prompt_sha256": "p", "cases_sha256": "c", "started_at": "s",
    }))
    out = tmp_path / "reports" / "mini_experiment.md"
    report_mini.write_report(run_dir, cases, out, tmp_path / "missing.md")
    md = out.read_text()

    t02 = report_mini.by(rows, 0.2)
    assert report_mini.n_correct(t02) == 29
    assert report_mini.quote_stats(t02)["verified"] == 24
    assert "29/30 (97%)" in md and "5/6 (83%)" in md and "24/30 (80%)" in md
    assert "All data is synthetic" in md and "Not medical advice" in md


def test_probe_and_decision3_helpers():
    rows = [_fake_row(0.2, "M5", 0, "likely_non_disclosure", "clear")]
    rows[0]["result"]["findings"] = [{"question_id": "Q_DIABETES", "condition": "diabetes",
                                      "strength": "numeric", "evidence": [], "verified": True,
                                      "reasoning": "HbA1c 6.1% is above the diabetic threshold of 6.5%"}]
    assert report_mini.n_probe_hits(rows, r"above the diabetic threshold of 6\.5") == 1
    assert report_mini.n_probe_hits(rows, r"prediabet") == 0
    assert report_mini.n_match(rows, {"M5": "likely_non_disclosure"}) == 1
    assert report_mini.condition_strings(rows) == "`diabetes`×1"


def test_case_documents_unchanged_since_run_definition():
    """Probe/label metadata may be added to cases.yaml; documents and declarations must not drift."""
    import hashlib
    blob = json.dumps([[c.case_id, c.applicant.model_dump(), [d.model_dump() for d in c.declarations],
                        [d.model_dump() for d in c.documents]] for c in run_mini.load_cases()])
    assert hashlib.sha256(blob.encode()).hexdigest()[:12] == CONTENT_SHA
