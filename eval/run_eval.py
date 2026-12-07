"""M6 evaluation runner (SPEC §8, §11 M6): all three systems on one split, k runs, resumable.

  python eval/run_eval.py                       # split and k from config.yaml (eval.split, eval.k_runs)
  python eval/run_eval.py --cases C001 C033 --k 1 --systems rules_only hybrid    # smoke
  python eval/run_eval.py --resume runs/eval_dev_<ts>                            # finish an interrupted run

Layout: runs/eval_<split>_<ts>/
  meta.json                      settings, seeds, git commit, system-file hashes (the resume fingerprint)
  ingest.json                    ingested text per document + ingest time per case (ingest is deterministic,
                                 done once per case and shared by all systems and runs)
  <system>/run_<i>.jsonl         one line per case: {system, run_idx, seed, case_id, result, trace}
  metrics.json                   per system, eval.metrics.compute (tier match rule, Decision 86)
and reports/eval_<YYYYMMDD-HHMM>.md (eval/report.py).

Hybrid runs end to end from the document files (live Ollama extraction). rules_only is deterministic and
runs once (run 0). Run i of an LLM system uses seed `seed + i`. Latency for every system includes the
case's ingest time. The split is chosen with --split only (default dev); config.yaml eval.split must stay
"dev". test and oot runs (and resumes) are refused unless the working tree is clean and every system-file
hash equals eval/m6_freeze_manifest.json, written at the `m6-freeze` tag (Decisions 88, 92).
Specs are read here to build the proposal form and document list (case_input) and to score.
All data is synthetic. Not medical advice.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evident.config import Config, load_config  # noqa: E402
from evident.models import CaseResult, DocumentText  # noqa: E402

SYSTEMS = ("rules_only", "hybrid", "llm_only")
LLM_SYSTEMS = ("hybrid", "llm_only")
FROZEN_SPLITS = ("test", "oot")   # guarded by the freeze manifest (Decision 92)
# Freeze history: m6-freeze (manifest 1, Decision 92) is kept; the guard uses freeze 2 (Decision 94), which
# drops the data-side specs.py and render.py from the set with every other hash unchanged.
FREEZE_1_TAG, FREEZE_1_MANIFEST = "m6-freeze", ROOT / "eval" / "m6_freeze_manifest.json"
FREEZE_TAG = "m6-freeze-2"
FREEZE_MANIFEST = ROOT / "eval" / "m6_freeze_manifest_2.json"
# System files: everything that decides a system's output (hashed for resume and for the freeze).
SYSTEM_DIRS = (("src/evident", ".py"), ("src/evident/knowledge", ".yaml"), ("src/evident/prompts", ".md"),
               ("baselines", ".py"), ("baselines/prompts", ".md"))
SYSTEM_SINGLE = ("config.yaml",)
# Data-side modules (labels and document generation), not system files (Decision 94). No hashed module except
# the input adapter case_input.py imports them (tests/test_run_eval.py checks).
DATA_SIDE = ("src/evident/specs.py", "src/evident/render.py")


def is_system_path(rel: str) -> bool:
    """Repo-relative POSIX path → is it a system file? (Direct children of SYSTEM_DIRS only.)"""
    parent, _, name = rel.rpartition("/")
    if rel in DATA_SIDE:
        return False
    return rel in SYSTEM_SINGLE or any(parent == d and name.endswith(ext) for d, ext in SYSTEM_DIRS)


def system_files() -> list[Path]:
    found = [p for d, ext in SYSTEM_DIRS for p in (ROOT / d).glob(f"*{ext}")] + [ROOT / f for f in SYSTEM_SINGLE]
    return sorted(p for p in found if p.is_file() and is_system_path(p.relative_to(ROOT).as_posix()))


SYSTEM_FILES = system_files()
FINGERPRINT_KEYS = ("split", "cases", "systems", "k", "seeds", "model", "temperature", "num_ctx", "num_predict",
                    "system_hashes")


# --- bookkeeping ------------------------------------------------------------------------------------

def file_hashes(paths: list[Path] | None = None) -> dict[str, str]:
    """sha256 of every system file in the working tree (re-globbed, so an added file shows up)."""
    paths = system_files() if paths is None else paths
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def dirty_paths() -> list[str]:
    """Paths git reports as modified, staged or untracked."""
    out = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line[3:] for line in out.splitlines() if line.strip()]


def freeze_problems(manifest_path: Path = FREEZE_MANIFEST) -> list[str]:
    """Why a test/oot run may not start: no manifest, the tag missing or moved, a dirty working tree, or any
    system file added, removed or changed since the freeze. Empty list = frozen and clean."""
    if not manifest_path.exists():
        return [f"no freeze manifest ({manifest_path.name}); run eval/freeze.py at the {FREEZE_TAG} tag"]
    manifest = json.loads(manifest_path.read_text())
    problems = []
    tag = subprocess.run(["git", "rev-list", "-n", "1", FREEZE_TAG], cwd=ROOT, capture_output=True, text=True)
    if tag.returncode != 0 or tag.stdout.strip() != manifest["commit"]:
        problems.append(f"tag {FREEZE_TAG} is missing or does not point at the manifest commit {manifest['commit'][:7]}")
    dirty = dirty_paths()
    if dirty:
        problems.append(f"working tree is not clean: {dirty}")
    now, frozen = file_hashes(), manifest["files"]
    changed = sorted(f for f in set(now) | set(frozen) if now.get(f) != frozen.get(f))
    if changed:
        problems.append(f"system files differ from the freeze: {changed}")
    return problems


def git_commit() -> str:
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                           capture_output=True, text=True).stdout.strip()
    return f"{sha}{'-dirty' if dirty else ''}"


def plan(systems: list[str], seeds: list[int], cases: list[str]) -> list[tuple[str, int, int, str]]:
    """(system, run_idx, seed, case_id) in execution order: rules_only once, then each LLM run index."""
    items = [("rules_only", 0, seeds[0], c) for c in cases] if "rules_only" in systems else []
    for i, seed in enumerate(seeds):
        for s in ("hybrid", "llm_only"):
            if s in systems:
                items += [(s, i, seed, c) for c in cases]
    return items


def run_file(run_dir: Path, system: str, run_idx: int) -> Path:
    return run_dir / system / f"run_{run_idx}.jsonl"


def read_rows(path: Path, repair: bool = False) -> list[dict]:
    """Complete JSON lines of a run file. A torn last line (interrupted write) is dropped, and with
    `repair` the file is rewritten without it."""
    if not path.exists():
        return []
    rows, bad = [], False
    lines = path.read_text().splitlines()
    for n, line in enumerate(lines):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            if n != len(lines) - 1:
                raise ValueError(f"{path}: corrupt line {n + 1} (not the last line); refusing to continue")
            bad = True
    if bad and repair:
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return rows


def done(run_dir: Path, repair: bool = False) -> set[tuple[str, int, str]]:
    out = set()
    for path in run_dir.glob("*/run_*.jsonl"):
        for r in read_rows(path, repair):
            out.add((r["system"], r["run_idx"], r["case_id"]))
    return out


def check_resume(old: dict, new: dict) -> None:
    diff = [k for k in FINGERPRINT_KEYS if old.get(k) != new.get(k)]
    if diff:
        changed = diff
        if "system_hashes" in diff:
            files = sorted(set(old["system_hashes"]) | set(new["system_hashes"]))
            changed = [k for k in diff if k != "system_hashes"] + [f for f in files
                                                                     if old["system_hashes"].get(f) != new["system_hashes"].get(f)]
        raise SystemExit(f"cannot resume: settings or system files changed since the run started: {changed}")


# --- execution ---------------------------------------------------------------------------------------

Runner = Callable[[str, str, int, int], tuple[CaseResult, dict]]


def execute(run_dir: Path, items: list[tuple[str, int, int, str]], runner: Runner,
            log: Callable[[str], None] = print) -> int:
    """Run every item not already saved; append each result as soon as it exists. Returns the number run."""
    finished = done(run_dir, repair=True)
    n = 0
    for system, run_idx, seed, case_id in items:
        if (system, run_idx, case_id) in finished:
            continue
        result, trace = runner(system, case_id, run_idx, seed)
        path = run_file(run_dir, system, run_idx)
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {"system": system, "run_idx": run_idx, "seed": seed, "case_id": case_id,
               "result": result.model_dump(mode="json"), "trace": trace}
        with open(path, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        n += 1
        log(f"{system} run {run_idx} seed {seed} {case_id}: {result.verdict}"
            f"{' FAILED ' + str(result.failed_documents) if result.failed_documents else ''}")
    return n


class Inputs:
    """Proposal forms and ingested documents per case; ingest results are cached in ingest.json."""

    def __init__(self, run_dir: Path, specs: dict, cfg: Config):
        from evident.case_input import case_input
        self.path, self.cfg = run_dir / "ingest.json", cfg
        self.inputs = {c: case_input(s) for c, s in specs.items()}
        cache = json.loads(self.path.read_text()) if self.path.exists() else {"documents": {}, "case_ms": {}}
        self.docs = {k: DocumentText.model_validate(v) for k, v in cache["documents"].items()}
        self.case_ms: dict[str, int] = cache["case_ms"]

    def get(self, case_id: str) -> tuple[object, list[DocumentText], int]:
        from evident.ingest import ingest_document
        ci = self.inputs[case_id]
        if case_id not in self.case_ms:
            t = time.perf_counter()
            for d in ci.documents:
                self.docs[d.doc_id] = ingest_document(d, self.cfg.ingest)
            self.case_ms[case_id] = int((time.perf_counter() - t) * 1000)
            self.path.write_text(json.dumps({"documents": {k: v.model_dump() for k, v in self.docs.items()},
                                             "case_ms": self.case_ms}, ensure_ascii=False, indent=1))
        return ci.form, [self.docs[d.doc_id] for d in ci.documents], self.case_ms[case_id]


def make_runner(inputs: Inputs, cfg: Config) -> Runner:
    from baselines.llm_only import run_llm_only
    from baselines.rules_only import RegexExtractor
    from evident.knowledge import load_knowledge
    from evident.pipeline import LLMExtractor, run_documents
    k = load_knowledge()
    extractors = {"hybrid": LLMExtractor(cfg.llm), "rules_only": RegexExtractor(k)}

    def runner(system: str, case_id: str, run_idx: int, seed: int) -> tuple[CaseResult, dict]:
        form, docs, ingest_ms = inputs.get(case_id)
        if system == "llm_only":
            r, trace = run_llm_only(form, docs, cfg.llm, run_idx=run_idx, seed=seed)
            r = r.model_copy(update={"latency_ms": r.latency_ms + ingest_ms})
            return r, trace
        run = run_documents(form, docs, extractors[system], system=system, run_idx=run_idx, seed=seed, k=k,
                            extra_ms=ingest_ms)
        return run.result, {"extractions": [e.model_dump(mode="json") for e in run.extractions],
                            "normalised": [n.model_dump(mode="json") for n in run.normalised]}
    return runner


# --- results ------------------------------------------------------------------------------------------

def load_results(run_dir: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for path in sorted(run_dir.glob("*/run_*.jsonl")):
        out.setdefault(path.parent.name, []).extend(read_rows(path))
    return {s: out[s] for s in SYSTEMS if s in out}


def write_metrics(run_dir: Path, specs: dict) -> dict:
    from eval.metrics import compute
    texts = {k: v["text"] for k, v in json.loads((run_dir / "ingest.json").read_text())["documents"].items()}
    metrics = {}
    for system, rows in load_results(run_dir).items():
        results = [CaseResult.model_validate(r["result"]) for r in rows]
        used = {c: specs[c] for c in {r.case_id for r in results}}
        metrics[system] = compute(results, used, texts, "tier")
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False))
    return metrics


def split_specs(split: str, cases: list[str] | None) -> dict:
    from evident.specs import load_all_specs
    splits = json.loads((ROOT / "data" / "splits.json").read_text())
    if split not in splits:
        raise SystemExit(f"split {split!r} is not in data/splits.json")
    ids = set(splits[split])
    specs = {s.case_id: s for s in load_all_specs() if s.case_id in ids and s.split == split}
    if cases:
        if not set(cases) <= set(specs):
            raise SystemExit(f"--cases must be {split} case ids; got {sorted(set(cases) - set(specs))}")
        specs = {c: specs[c] for c in sorted(cases)}
    return dict(sorted(specs.items()))


def new_meta(cfg: Config, split: str, specs: dict, systems: list[str], seeds: list[int]) -> dict:
    meta = {"split": split, "cases": list(specs), "systems": systems, "k": len(seeds), "seeds": seeds,
            "model": cfg.llm.model, "temperature": cfg.llm.temperature, "num_ctx": cfg.llm.num_ctx,
            "num_predict": cfg.llm.num_predict, "timeout_s": cfg.llm.timeout_s, "system_hashes": file_hashes(),
            "git_commit": git_commit(), "match_rule": "tier",
            "latency_note": "per case, including that case's ingest time (ingest done once per case)"}
    from baselines.llm_only import prompt_version as llm_only_version
    from baselines.rules_only import RULES_VERSION
    from evident.extract import prompt_version as extract_version
    meta |= {"extract_prompt_version": extract_version(), "llm_only_prompt_version": llm_only_version(),
             "rules_version": RULES_VERSION}
    if any(s in LLM_SYSTEMS for s in systems):
        from evident.llm import server_version
        meta["ollama_version"] = server_version(cfg.llm.host)
    return meta


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split")
    ap.add_argument("--k", type=int)
    ap.add_argument("--systems", nargs="*", choices=SYSTEMS)
    ap.add_argument("--cases", nargs="*")
    ap.add_argument("--resume", type=Path)
    ap.add_argument("--no-report", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config()

    if cfg.eval.split != "dev":
        raise SystemExit("config.yaml eval.split must stay 'dev'; choose the split with --split (Decision 92)")
    if args.resume:
        run_dir = args.resume.resolve()
        old = json.loads((run_dir / "meta.json").read_text())
        split = old["split"]
    else:
        split = args.split or "dev"
    if split not in ("dev", *FROZEN_SPLITS):
        raise SystemExit(f"unknown split {split!r}")
    if split in FROZEN_SPLITS:
        problems = freeze_problems()
        if problems:
            raise SystemExit(f"{split} runs need the {FREEZE_TAG} freeze (Decisions 92, 94):\n- " + "\n- ".join(problems))
    if args.resume:
        systems, seeds = old["systems"], old["seeds"]
        specs = split_specs(split, old["cases"])
    else:
        systems = list(args.systems or SYSTEMS)
        seeds = [cfg.seed + i for i in range(args.k or cfg.eval.k_runs)]
        specs = split_specs(split, args.cases)
    if any(s in LLM_SYSTEMS for s in systems):
        from evident.llm import model_available
        if not model_available(cfg.llm.host, cfg.llm.model):
            raise SystemExit(f"Ollama model {cfg.llm.model} not available at {cfg.llm.host}")

    meta = new_meta(cfg, split, specs, systems, seeds)
    if split in FROZEN_SPLITS:
        manifest = json.loads(FREEZE_MANIFEST.read_text())
        meta["freeze"] = {"tag": FREEZE_TAG, "commit": manifest["commit"], "files": len(manifest["files"])}
    if args.resume:
        check_resume(old, meta)
        meta = old | {"resumed": old.get("resumed", []) + [datetime.now().isoformat(timespec="seconds")]}
    else:
        run_dir = ROOT / "runs" / f"eval_{split}_{datetime.now():%Y%m%d-%H%M%S}"
        run_dir.mkdir(parents=True)
        meta["started"] = datetime.now().isoformat(timespec="seconds")
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    inputs = Inputs(run_dir, specs, cfg)
    t0 = time.perf_counter()
    n = execute(run_dir, plan(systems, seeds, list(specs)), make_runner(inputs, cfg))
    meta["finished"] = datetime.now().isoformat(timespec="seconds")
    meta["wall_s_last_session"] = round(time.perf_counter() - t0, 1)
    meta["items_run_last_session"] = n
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    write_metrics(run_dir, specs)
    print(f"run -> {run_dir.relative_to(ROOT)}")
    if not args.no_report:
        from eval.report import write_report
        print(f"report -> {write_report(run_dir).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
