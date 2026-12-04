"""eval/run_eval.py and eval/report.py with a fake runner (no Ollama, no document files).
Uses real dev specs C033 (refer) and C040 (likely) for scoring. All data is synthetic."""

import json

import pytest

import eval.run_eval as re_
from eval.report import write_report
from evident.models import CaseResult, Finding, SourceSpan
from evident.specs import load_all_specs

SPECS = {s.case_id: s for s in load_all_specs() if s.case_id in ("C033", "C040")}
CASES = ["C033", "C040"]
SEEDS = [42, 43]
TEXTS = {"C033-D1": "BP: 150/94 mmHg\n?HTN", "C040-D1": "k/c/o T2DM x 2 years, on diet control"}
VERDICT = {"C033": "refer", "C040": "likely_non_disclosure"}
FINDING = {"C033": ("Q_HTN", "hypertension", "numeric", "BP: 150/94 mmHg"),
           "C040": ("Q_DIABETES", "diabetes", "explicit", "k/c/o T2DM x 2 years, on diet control")}


def fake_runner(calls):
    def runner(system, case_id, run_idx, seed):
        calls.append((system, case_id, run_idx, seed))
        q, c, s, quote = FINDING[case_id]
        f = Finding(question_id=q, condition=c, strength=s, reasoning="t", verified=True, span_verified=[True],
                    evidence=[SourceSpan(doc_id=f"{case_id}-D1", quote=quote)])
        r = CaseResult(case_id=case_id, system=system, run_idx=run_idx, verdict=VERDICT[case_id], findings=[f],
                       latency_ms=10)
        return r, {"extractions": [], "normalised": []}
    return runner


def test_plan_runs_rules_only_once_and_llm_systems_k_times():
    items = re_.plan(["rules_only", "hybrid", "llm_only"], SEEDS, CASES)
    assert [i for i in items if i[0] == "rules_only"] == [("rules_only", 0, 42, "C033"), ("rules_only", 0, 42, "C040")]
    assert sum(i[0] == "hybrid" for i in items) == 4 and sum(i[0] == "llm_only" for i in items) == 4
    assert ("llm_only", 1, 43, "C040") in items


def test_execute_writes_one_file_per_system_run_and_resumes(tmp_path):
    items = re_.plan(["rules_only", "hybrid"], SEEDS, CASES)
    calls = []
    assert re_.execute(tmp_path, items[:3], fake_runner(calls), log=lambda _: None) == 3
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.glob("*/*.jsonl")) == [
        "hybrid/run_0.jsonl", "rules_only/run_0.jsonl"]
    calls.clear()
    assert re_.execute(tmp_path, items, fake_runner(calls), log=lambda _: None) == len(items) - 3
    assert {(c[0], c[2], c[1]) for c in calls} == {(s, i, c) for s, i, _, c in items[3:]}
    assert re_.execute(tmp_path, items, fake_runner([]), log=lambda _: None) == 0


def test_torn_last_line_is_dropped_and_rerun(tmp_path):
    items = re_.plan(["hybrid"], SEEDS[:1], CASES)
    re_.execute(tmp_path, items, fake_runner([]), log=lambda _: None)
    path = re_.run_file(tmp_path, "hybrid", 0)
    lines = path.read_text().splitlines()
    path.write_text(lines[0] + "\n" + lines[1][:25])          # interrupted mid-write
    calls = []
    assert re_.execute(tmp_path, items, fake_runner(calls), log=lambda _: None) == 1
    assert calls[0][1] == "C040" and len(re_.read_rows(path)) == 2


def test_corrupt_middle_line_refuses(tmp_path):
    path = re_.run_file(tmp_path, "hybrid", 0)
    path.parent.mkdir(parents=True)
    path.write_text('{"x": 1\n{"system": "hybrid"}\n')
    with pytest.raises(ValueError):
        re_.read_rows(path)


def test_resume_refuses_changed_system_files_or_settings():
    old = {k: None for k in re_.FINGERPRINT_KEYS} | {"system_hashes": {"a.py": "1", "b.md": "2"}, "k": 5}
    re_.check_resume(old, dict(old))
    with pytest.raises(SystemExit, match="b.md"):
        re_.check_resume(old, old | {"system_hashes": {"a.py": "1", "b.md": "3"}})
    with pytest.raises(SystemExit, match="k"):
        re_.check_resume(old, old | {"k": 1})


def test_system_hashes_cover_prompts_rules_knowledge_and_pipeline():
    files = set(re_.file_hashes())
    for f in ("baselines/rules_only.py", "baselines/prompts/llm_only.md", "src/evident/prompts/extract.md",
              "src/evident/normalise.py", "src/evident/decide.py", "src/evident/knowledge/drug_condition_map.yaml",
              "config.yaml"):
        assert f in files


@pytest.mark.parametrize("split", ["test", "oot"])
def test_only_dev_until_the_freeze(split, monkeypatch):
    monkeypatch.setattr(re_, "split_specs", lambda *a: pytest.fail("specs must not be read for a blocked split"))
    with pytest.raises(SystemExit, match="Decision 88"):
        re_.main(["--split", split, "--systems", "rules_only"])


def test_metrics_and_report_from_a_saved_run(tmp_path, monkeypatch):
    items = re_.plan(["rules_only", "hybrid"], SEEDS, CASES)
    re_.execute(tmp_path, items, fake_runner([]), log=lambda _: None)
    (tmp_path / "ingest.json").write_text(json.dumps({"documents": {
        k: {"doc_id": k, "doc_type": "prescription", "text": v} for k, v in TEXTS.items()}, "case_ms": {}}))
    meta = {"split": "dev", "cases": CASES, "k": 2, "seeds": SEEDS, "model": "m", "git_commit": "abc",
            "started": "2026-12-04T13:00:00"}
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    m = re_.write_metrics(tmp_path, SPECS)
    assert m["hybrid"]["verdict_accuracy"]["value"] == 1.0 and m["hybrid"]["runs"] == 2 and m["rules_only"]["runs"] == 1
    monkeypatch.setattr("eval.report.ROOT", tmp_path)
    monkeypatch.setattr("eval.report.rules_anchor_recall",
                        lambda rows, specs, texts: {"anchor_recall": None, "normalised_correct_rate": None,
                                                    "trap_facts_harmful": 0})
    path = write_report(tmp_path, out_dir=tmp_path)
    text = path.read_text()
    assert path.name == "eval_dev_20261204-1300.md"
    for s in ("All data is synthetic. Not medical advice.", "## Headline", "## Confusion matrices",
              "## Slices: verdict accuracy by bucket", "## Slices: verdict accuracy by tag", "## Every failure",
              "## Raw results", "| rules_only | hybrid |"):
        assert s in text, s
