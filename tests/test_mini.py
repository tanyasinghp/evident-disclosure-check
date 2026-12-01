"""Mini-experiment plumbing, tested without an LLM."""

import json
import sys
from pathlib import Path

from evident.config import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "experiments" / "mini"))
# Content pins: documents + declarations. Changing either is deliberate and must update the pin.
# History:
#   2026-11-22 M1 cases pinned at bc524be5896b (runs/mini_20261122-224558).
#   2026-11-23 M6, M7 added and pinned separately at 1d884bc9c98a (runs/mini_m1b_20261123-001611).
#   2026-11-24 Decision 28: invented brands renamed (M3 Telvanta -> Zyquorel, M7 Glucoryl -> Vaxtrimel)
#              because the old names were real or too close to real brands. Both runs re-done.
CONTENT_SHA_M1 = "88f70aae59e4"
CONTENT_SHA_M1B = "4a7bcfaafe15"
import report_mini  # noqa: E402
from m1_schema import CaseResult, Finding, LLMCaseOutput  # noqa: E402
import run_mini  # noqa: E402


def test_cases_load_and_match_spec():
    cases = {c.case_id: c for c in run_mini.load_cases()}
    assert list(cases) == ["M1", "M2", "M2b", "M3", "M4", "M5", "M6", "M7"]
    assert cases["M6"].expected_verdict_d3 == "clear" and cases["M7"].expected_verdict_d3 == "clear"
    assert [(d.question_id, d.answer) for d in cases["M7"].declarations] == [("Q_DIABETES", "yes")]
    assert "Metformin" in cases["M7"].documents[0].text and "5.2" in cases["M6"].documents[0].text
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
    cases = [c for c in run_mini.load_cases() if c.case_id in run_mini.M1_CASE_IDS]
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
        "case_ids": [c.case_id for c in cases],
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


def _content_sha(case_ids):
    import hashlib
    # Only the DocumentText fields that existed in M1: M4 added readability fields with defaults,
    # which change model_dump() but not the case content this hash pins.
    m1_doc_fields = {"doc_id", "doc_type", "text", "ocr"}
    blob = json.dumps([[c.case_id, c.applicant.model_dump(), [d.model_dump() for d in c.declarations],
                        [d.model_dump(include=m1_doc_fields) for d in c.documents]]
                       for c in run_mini.load_cases() if c.case_id in case_ids])
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def test_m1_case_content_unchanged():
    """Probe/label metadata may be added to cases.yaml; documents and declarations must not drift."""
    assert _content_sha(run_mini.M1_CASE_IDS) == CONTENT_SHA_M1


def test_m1b_control_content_unchanged():
    assert _content_sha(["M6", "M7"]) == CONTENT_SHA_M1B


def test_prompt_b_is_prompt_a_plus_three_lines():
    a, b = run_mini.load_system_prompt("A"), run_mini.load_system_prompt("B")
    added, removed = report_mini.prompt_diff(a, b)
    assert removed == []
    assert added == [
        "- Many applications contain no contradiction. Returning `clear` is a normal outcome.",
        "- A lab value outside a reference range is not by itself a diagnosis.",
        "- Use `refer` when the evidence could have more than one explanation.",
    ]


def test_m1b_section_from_fake_runs(tmp_path: Path):
    cases = run_mini.load_cases()
    d3 = {c.case_id: c.expected_verdict_d3 for c in cases}
    main_dir, m1b_dir = tmp_path / "runs" / "mini_main", tmp_path / "runs" / "mini_m1b"
    main_dir.mkdir(parents=True), m1b_dir.mkdir(parents=True)
    main_rows = [_fake_row(0.2, c, i, "likely_non_disclosure", "x") for c in run_mini.M1_CASE_IDS for i in range(5)]
    m1b_rows = []
    for lab in ("A", "B"):
        for c in cases:
            for i in range(5):
                v = "likely_non_disclosure" if lab == "A" else d3[c.case_id]
                m1b_rows.append({**_fake_row(0.2, c.case_id, i, v, c.expected_verdict), "prompt": lab})
    m1b_rows[0]["raw"] = "different"  # A, M1, run 0: same verdict, different raw text
    base_meta = {"model": "fake", "k_runs": 5, "base_seed": 42, "num_ctx": 8192, "git_commit": "abc",
                 "cases_sha256": "c", "started_at": "s"}
    (main_dir / "results.jsonl").write_text("\n".join(json.dumps(r) for r in main_rows))
    (main_dir / "meta.json").write_text(json.dumps({**base_meta, "temperatures": [0.2], "prompt_sha256": "p",
                                                   "case_ids": run_mini.M1_CASE_IDS}))
    texts = {lab: run_mini.load_system_prompt(lab) for lab in ("A", "B")}
    sha = {lab: report_mini.hashlib.sha256(t.encode()).hexdigest()[:12] for lab, t in texts.items()}
    (m1b_dir / "results.jsonl").write_text("\n".join(json.dumps(r) for r in m1b_rows))
    (m1b_dir / "meta.json").write_text(json.dumps({**base_meta, "temperatures": [0.2],
        "prompts": {lab: {"file": run_mini.PROMPTS[lab], "sha256": sha[lab]} for lab in ("A", "B")},
        "case_ids": [c.case_id for c in cases]}))
    out = tmp_path / "reports" / "mini_experiment.md"
    report_mini.write_report(main_dir, cases, out, tmp_path / "missing.md", m1b_run_dir=m1b_dir, prompt_texts=texts)
    md = out.read_text()
    # A: only M3 (5 runs) matches D3 of 40; B: all 40 match
    assert "| Prompt A | 5/40 (12%) | C×0 / R×0 / L×40 |" in md
    assert "| Prompt B | 40/40 (100%) | C×15 / R×20 / L×5 |" in md
    assert "identical verdict in 30/30 (100%) pairs; byte-identical raw JSON output in 29/30 (97%) pairs" in md
    assert "+ - A lab value outside a reference range is not by itself a diagnosis." in md
    assert "One-shot check, not prompt tuning" in md and "Warning" not in md
    # main-run sections ignore M6/M7
    assert "| M6 |" not in md.split("## Controls and prompt sensitivity")[0]


def test_frozen_m1_schema_unchanged():
    """The mini runs sent this exact schema to Ollama; editing m1_schema.py would break reproduction."""
    import hashlib
    def h(m):
        return hashlib.sha256(json.dumps(m.model_json_schema(), sort_keys=True).encode()).hexdigest()[:12]
    assert (h(LLMCaseOutput), h(CaseResult), h(Finding)) == ("dc06f8e0ab62", "7103d9bed335", "9de5c4329bb9")


def test_supersede_keeps_old_run_with_reason():
    reg = {"main": "runs/mini_old", "m1b": "runs/mini_m1b_x"}
    out = run_mini.supersede(reg, "main", "runs/mini_new", "remove a real brand name")
    assert out["main"] == "runs/mini_new" and out["m1b"] == "runs/mini_m1b_x"
    assert out["superseded"] == [{"experiment": "main", "run": "runs/mini_old",
                                  "superseded_by": "runs/mini_new", "reason": "remove a real brand name"}]


def test_compare_runs_reports_verdict_changes():
    old = [_fake_row(0.2, "M3", i, "likely_non_disclosure", "x") for i in range(5)]
    new = [_fake_row(0.2, "M3", i, "likely_non_disclosure" if i else "refer", "x") for i in range(5)]
    new[1]["raw"] = "changed"
    n, same_v, same_raw, diffs = report_mini.compare_runs(old, new)
    assert (n, same_v, same_raw) == (5, 4, 4)
    assert diffs == [["A", "0.2", "M3", "L×5", "L×4, R×1"]]
