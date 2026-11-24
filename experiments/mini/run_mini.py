"""M1 / M1b mini experiments: llm_only-style probe on hand-written cases.

Usage:
    python experiments/mini/run_mini.py run main --reason "..."   # re-run: reason required if a run exists
    python experiments/mini/run_mini.py run main   # M1: prompt A, 6 cases, all config temperatures
    python experiments/mini/run_mini.py run m1b    # M1b: prompts A and B, all 8 cases, main temperature
    python experiments/mini/run_mini.py report     # rebuild report from the runs listed in runs.yaml

Each `run` writes a new runs/mini_*/ directory, records it in runs.yaml, and rebuilds the report.

Every number in the report is computed from runs/<run_dir>/results.jsonl.
All data is synthetic. Not medical advice.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from evident.config import REPO_ROOT, Config, load_config
from evident.llm import (
    LLMError,
    SchemaValidationError,
    chat_structured,
    is_server_up,
    model_available,
    server_version,
)
from evident.models import Applicant, Declaration, DocumentText
from evident.verify import check_quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from m1_schema import CaseResult, Finding, LLMCaseOutput, Verdict  # noqa: E402  (frozen pre-§5 schema)
from report_mini import write_report  # noqa: E402


class MiniCase(BaseModel):
    case_id: str
    probe: str
    expected_verdict: Verdict
    expected_verdict_d3: Verdict
    reasoning_probes: dict[str, str] = {}
    applicant: Applicant
    declarations: list[Declaration]
    documents: list[DocumentText]


PROMPTS = {"A": "prompt.md", "B": "prompt_b.md"}
M1_CASE_IDS = ["M1", "M2", "M2b", "M3", "M4", "M5"]
RUNS_REGISTRY = HERE / "runs.yaml"


class Experiment(BaseModel):
    prompts: list[str]
    case_ids: list[str] | None      # None = every case in cases.yaml
    temperatures: list[float] | None  # None = cfg.mini.temperatures


EXPERIMENTS = {
    "main": Experiment(prompts=["A"], case_ids=M1_CASE_IDS, temperatures=None),
    "m1b": Experiment(prompts=["A", "B"], case_ids=None, temperatures=[0.2]),
}


def load_cases(path: Path = HERE / "cases.yaml") -> list[MiniCase]:
    with open(path) as f:
        return [MiniCase.model_validate(c) for c in yaml.safe_load(f)["cases"]]


def load_system_prompt(label: str = "A") -> str:
    return (HERE / PROMPTS[label]).read_text()


def render_user_message(case: MiniCase) -> str:
    lines = [
        "PROPOSAL FORM",
        f"Applicant: {case.applicant.age} Y, {case.applicant.sex}",
        "Declarations:",
        *[f"- {d.question_id}: {d.answer}" for d in case.declarations],
        "",
        "DOCUMENTS",
    ]
    for doc in case.documents:
        lines += [
            f"=== doc_id: {doc.doc_id} | doc_type: {doc.doc_type} ===",
            doc.text.rstrip("\n"),
            f"=== end {doc.doc_id} ===",
            "",
        ]
    return "\n".join(lines)


def check_findings(case: MiniCase, out: LLMCaseOutput) -> tuple[list[Finding], list[dict[str, Any]]]:
    """Verify every cited quote against its cited document. Returns findings with
    `verified` set (all spans verified and at least one span) plus per-quote records."""
    docs = {d.doc_id: d.text for d in case.documents}
    findings: list[Finding] = []
    checks: list[dict[str, Any]] = []
    for i, f in enumerate(out.findings):
        span_ok: list[bool] = []
        for span in f.evidence:
            doc_valid = span.doc_id in docs
            qc = check_quote(span.quote, docs[span.doc_id]) if doc_valid else None
            found = bool(qc and qc.found)
            span_ok.append(found)
            checks.append({
                "finding_idx": i,
                "doc_id": span.doc_id,
                "quote": span.quote,
                "doc_id_valid": doc_valid,
                "found": found,
                "method": qc.method if qc else "none",
                "score": qc.score if qc else 0.0,
            })
        verified = bool(span_ok) and all(span_ok)
        findings.append(Finding(**f.model_dump(), verified=verified))
    return findings, checks


def run_one(case: MiniCase, run_idx: int, temperature: float, cfg: Config, system_prompt: str,
            prompt_label: str = "A") -> dict[str, Any]:
    seed = cfg.seed + run_idx
    row: dict[str, Any] = {
        "prompt": prompt_label,
        "temperature": temperature,
        "case_id": case.case_id,
        "run_idx": run_idx,
        "seed": seed,
        "expected_verdict": case.expected_verdict,
        "status": "ok",
        "result": None,
        "quote_checks": [],
        "raw": None,
        "error": None,
        "attempts": None,
    }
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": render_user_message(case)},
    ]
    try:
        resp = chat_structured(messages, LLMCaseOutput, cfg.llm, temperature=temperature, seed=seed)
    except SchemaValidationError as e:
        row.update(status="schema_error", raw=e.raw, error=str(e))
        return row
    except LLMError as e:
        row.update(status="llm_error", error=str(e))
        return row

    findings, checks = check_findings(case, resp.parsed)
    result = CaseResult(
        case_id=case.case_id,
        system="llm_only",
        run_idx=run_idx,
        verdict=resp.parsed.verdict,
        findings=findings,
        latency_ms=resp.latency_ms,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
    )
    row.update(result=result.model_dump(), quote_checks=checks, raw=resp.raw, attempts=resp.attempts)
    return row


def git_commit() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO_ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
        return f"{sha}{'-dirty' if dirty else ''}"
    except subprocess.CalledProcessError:
        return "no-commit"


def sha256_short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def load_registry() -> dict:
    if not RUNS_REGISTRY.exists():
        return {}
    return yaml.safe_load(RUNS_REGISTRY.read_text()) or {}


def save_registry(reg: dict) -> None:
    RUNS_REGISTRY.write_text("# Which run directory feeds each report section. Written by run_mini.py.\n"
                             + yaml.safe_dump(reg, sort_keys=False))


def supersede(reg: dict, name: str, new_dir: str, reason: str) -> dict:
    """Record a replaced run; the old directory is kept on disk and in git."""
    old = reg.get(name)
    if old:
        reg.setdefault("superseded", []).append(
            {"experiment": name, "run": old, "superseded_by": new_dir, "reason": reason})
    reg[name] = new_dir
    return reg


def run_experiment(name: str, cfg: Config, reason: str | None = None) -> Path:
    if load_registry().get(name) and not reason:
        sys.exit(f"A '{name}' run already exists; pass --reason to record why it is being superseded.")
    if not is_server_up(cfg.llm.host):
        sys.exit(f"Ollama server not reachable at {cfg.llm.host}. Start it with `ollama serve`.")
    if not model_available(cfg.llm.host, cfg.llm.model):
        sys.exit(f"Model {cfg.llm.model} not pulled. Run `ollama pull {cfg.llm.model}`.")

    exp = EXPERIMENTS[name]
    all_cases = load_cases()
    cases = [c for c in all_cases if exp.case_ids is None or c.case_id in exp.case_ids]
    temps = exp.temperatures or cfg.mini.temperatures
    prompts = {label: load_system_prompt(label) for label in exp.prompts}
    suffix = "" if name == "main" else f"{name}_"
    run_dir = REPO_ROOT / cfg.paths.runs_dir / f"mini_{suffix}{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    meta = {
        "experiment": name,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "model": cfg.llm.model,
        "ollama_version": server_version(cfg.llm.host),
        "temperatures": temps,
        "k_runs": cfg.mini.k_runs,
        "base_seed": cfg.seed,
        "num_ctx": cfg.llm.num_ctx,
        "git_commit": git_commit(),
        "prompts": {label: {"file": PROMPTS[label], "sha256": sha256_short(text)} for label, text in prompts.items()},
        "cases_sha256": sha256_short((HERE / "cases.yaml").read_text()),
        "case_ids": [c.case_id for c in cases],
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    total = len(prompts) * len(temps) * len(cases) * cfg.mini.k_runs
    n = 0
    with open(run_dir / "results.jsonl", "w") as out:
        for label, system_prompt in prompts.items():
            for temp in temps:
                for case in cases:
                    for run_idx in range(cfg.mini.k_runs):
                        row = run_one(case, run_idx, temp, cfg, system_prompt, label)
                        out.write(json.dumps(row) + "\n")
                        out.flush()
                        n += 1
                        verdict = row["result"]["verdict"] if row["result"] else row["status"]
                        print(f"[{n}/{total}] prompt={label} T={temp} {case.case_id} run={run_idx} -> {verdict}",
                              flush=True)
    meta["finished_at"] = datetime.now().isoformat(timespec="seconds")
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    save_registry(supersede(load_registry(), name, str(run_dir.relative_to(REPO_ROOT)), reason or ""))
    return run_dir


def build_report(cfg: Config) -> Path:
    reg = load_registry()
    if not reg.get("main"):
        sys.exit(f"No main run recorded in {RUNS_REGISTRY}.")
    report_path = REPO_ROOT / cfg.paths.reports_dir / "mini_experiment.md"
    write_report(
        REPO_ROOT / reg["main"], load_cases(), report_path, HERE / "observations.md",
        m1b_run_dir=REPO_ROOT / reg["m1b"] if reg.get("m1b") else None,
        prompt_texts={label: load_system_prompt(label) for label in PROMPTS},
        superseded=[{**e, "run": REPO_ROOT / e["run"], "superseded_by": REPO_ROOT / e["superseded_by"]}
                    for e in reg.get("superseded", [])],
    )
    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("experiment", choices=list(EXPERIMENTS))
    run_p.add_argument("--reason", help="why an existing run of this experiment is being superseded")
    sub.add_parser("report")
    args = parser.parse_args()
    cfg = load_config()
    if args.cmd == "run":
        run_experiment(args.experiment, cfg, args.reason)
    print(f"Report written: {build_report(cfg)}")


if __name__ == "__main__":
    main()
