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


# --- freeze guard (Decision 92) -----------------------------------------------------------------------

def manifest(tmp_path, files, commit="abc123"):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"tag": re_.FREEZE_TAG, "commit": commit, "files": files}))
    return p


class FakeGit:
    def __init__(self, tag_commit="abc123", tag_ok=True):
        self.tag_commit, self.tag_ok = tag_commit, tag_ok

    def __call__(self, cmd, **kw):
        class R:
            pass
        r = R()
        r.returncode, r.stdout = (0, self.tag_commit + "\n") if self.tag_ok else (128, "")
        return r


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(re_, "file_hashes", lambda: {"a.py": "1", "b.md": "2"})
    monkeypatch.setattr(re_, "dirty_paths", lambda: [])
    monkeypatch.setattr(re_.subprocess, "run", FakeGit())


def test_clean_frozen_tree_passes(tmp_path, frozen):
    assert re_.freeze_problems(manifest(tmp_path, {"a.py": "1", "b.md": "2"})) == []


def test_changed_added_or_removed_file_fails(tmp_path, frozen):
    assert "b.md" in re_.freeze_problems(manifest(tmp_path, {"a.py": "1", "b.md": "9"}))[0]
    assert "c.py" in re_.freeze_problems(manifest(tmp_path, {"a.py": "1", "b.md": "2", "c.py": "3"}))[0]


def test_dirty_tree_fails(tmp_path, frozen, monkeypatch):
    monkeypatch.setattr(re_, "dirty_paths", lambda: ["data/specs/C051.yaml"])
    assert any("not clean" in p for p in re_.freeze_problems(manifest(tmp_path, {"a.py": "1", "b.md": "2"})))


def test_missing_or_moved_tag_fails(tmp_path, frozen, monkeypatch):
    m = manifest(tmp_path, {"a.py": "1", "b.md": "2"})
    monkeypatch.setattr(re_.subprocess, "run", FakeGit(tag_ok=False))
    assert any("missing" in p for p in re_.freeze_problems(m))
    monkeypatch.setattr(re_.subprocess, "run", FakeGit(tag_commit="fff000"))
    assert any("does not point" in p for p in re_.freeze_problems(m))


def test_no_manifest_fails(tmp_path):
    assert "no freeze manifest" in re_.freeze_problems(tmp_path / "none.json")[0]


@pytest.mark.parametrize("split", ["test", "oot"])
def test_frozen_splits_refuse_when_the_guard_fails(split, monkeypatch):
    monkeypatch.setattr(re_, "freeze_problems", lambda: ["working tree is not clean: ['x']"])
    monkeypatch.setattr(re_, "split_specs", lambda *a: pytest.fail("specs must not be read for a blocked split"))
    with pytest.raises(SystemExit, match="Decisions 92, 94"):
        re_.main(["--split", split, "--systems", "rules_only"])


def test_frozen_split_proceeds_when_the_guard_passes(monkeypatch):
    monkeypatch.setattr(re_, "freeze_problems", lambda: [])

    def reached(*a):
        raise RuntimeError("guard passed; specs requested")
    monkeypatch.setattr(re_, "split_specs", reached)
    with pytest.raises(RuntimeError, match="guard passed"):
        re_.main(["--split", "test", "--systems", "rules_only"])


def test_split_is_never_taken_from_config(monkeypatch):
    cfg = re_.load_config()
    monkeypatch.setattr(re_, "load_config", lambda: cfg.model_copy(update={"eval": cfg.eval.model_copy(update={"split": "test"})}))
    with pytest.raises(SystemExit, match="must stay 'dev'"):
        re_.main(["--systems", "rules_only"])


def test_dev_needs_no_freeze(monkeypatch):
    monkeypatch.setattr(re_, "freeze_problems", lambda: pytest.fail("dev must not check the freeze"))

    def reached(split, cases):
        assert split == "dev"
        raise RuntimeError("dev proceeds")
    monkeypatch.setattr(re_, "split_specs", reached)
    with pytest.raises(RuntimeError, match="dev proceeds"):
        re_.main(["--systems", "rules_only"])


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
              "## Raw results", "| rules_only | hybrid |", "## Label overrides (oot, Decisions 95-96)",
              "None in this split."):
        assert s in text, s


@pytest.mark.parametrize("path,yes", [("src/evident/decide.py", True), ("src/evident/knowledge/questions.yaml", True),
                                      ("src/evident/prompts/extract.md", True), ("baselines/prompts/llm_only.md", True),
                                      ("baselines/rules_only.py", True), ("config.yaml", True),
                                      ("eval/run_eval.py", False), ("tests/test_decide.py", False),
                                      ("data/specs/C051.yaml", False), ("src/evident/sub/x.py", False),
                                      ("src/evident/specs.py", False), ("src/evident/render.py", False),
                                      ("src/evident/case_input.py", True)])
def test_system_path_rule(path, yes):
    assert re_.is_system_path(path) is yes


def test_hashes_from_git_match_the_working_tree_when_system_files_are_committed():
    from eval.freeze import hashes_at
    dirty = [p for p in re_.dirty_paths() if re_.is_system_path(p)]
    if dirty:
        pytest.skip(f"system files have uncommitted changes: {dirty}")
    assert hashes_at("HEAD") == re_.file_hashes()


# --- Decision 94: specs.py and render.py are data-side -------------------------------------------------------

DATA_MODULES = {"evident.specs", "evident.render"}


def imports(path):
    """(module, names) for every import in a file; `from evident import specs` counts as evident.specs."""
    import ast
    out = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            names = {a.name for a in node.names}
            out.append((node.module, names))
            out += [(f"{node.module}.{n}", set()) for n in names]
        elif isinstance(node, ast.Import):
            out += [(a.name, set()) for a in node.names]
    return out


@pytest.mark.parametrize("path", [p for p in re_.system_files() if p.suffix == ".py"],
                         ids=lambda p: p.relative_to(re_.ROOT).as_posix())
def test_no_hashed_module_imports_data_side_modules(path):
    """No hashed module imports evident.specs or evident.render, nor case_input (which does), so changes to the
    data-side modules cannot reach system output. case_input.py itself is the input adapter: it may import
    exactly CaseSpec from specs and PDF_DIR, SCAN_DIR from render, and nothing else from them."""
    found = imports(path)
    if path.name == "case_input.py":
        used = {m: n for m, n in found if m in DATA_MODULES}
        assert used == {"evident.specs": {"CaseSpec"}, "evident.render": {"PDF_DIR", "SCAN_DIR"}}, used
        return
    assert not {m for m, _ in found} & (DATA_MODULES | {"evident.case_input"})


def test_data_side_modules_are_not_hashed():
    hashed = {p.relative_to(re_.ROOT).as_posix() for p in re_.system_files()}
    assert not hashed & set(re_.DATA_SIDE) and "src/evident/case_input.py" in hashed


def test_freeze_2_changes_no_system_file_and_only_shrinks_the_set():
    """Decision 94: every path in manifest 2 has the same hash as in manifest 1; only specs.py and render.py
    were removed."""
    m1 = json.loads(re_.FREEZE_1_MANIFEST.read_text())
    m2 = json.loads(re_.FREEZE_MANIFEST.read_text())
    assert m1["tag"] == "m6-freeze" and m2["tag"] == "m6-freeze-2"
    assert all(m1["files"].get(p) == h for p, h in m2["files"].items())
    assert set(m1["files"]) - set(m2["files"]) == set(re_.DATA_SIDE)


# --- label overrides section (Decisions 95, 96) --------------------------------------------------------

def test_overrides_section_lists_the_four_oot_overrides():
    from eval.report import overrides_section
    specs = {s.case_id: s for s in load_all_specs()}
    oot = sorted(c for c, s in specs.items() if s.split == "oot")
    text = "\n".join(overrides_section(specs, oot))
    assert "None in this split." not in text and "The systems never see them." in text
    rows = [line for line in text.splitlines() if line.startswith("| C0")]
    assert [r.split(" | ")[:3] for r in rows] == [
        ["| C055", "check_lab_aliases", "`FBG 7.3`"], ["| C056", "check_q_meds", "`0-0-1 x 1 mth`"],
        ["| C058", "check_q_meds", "`on OHA x 3 yrs`"], ["| C059", "check_q_meds", "`1-0-0 x 1 mth`"]]
    assert "| fasting_glucose |" in rows[0] and all("Tanya 2026-12-08" in r for r in rows)


def test_overrides_section_says_none_for_the_test_split():
    from eval.report import overrides_section
    specs = {s.case_id: s for s in load_all_specs()}
    test = sorted(c for c, s in specs.items() if s.split == "test")
    assert overrides_section(specs, test)[-1] == "None in this split."
