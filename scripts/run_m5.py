"""M5 dev runs for the three systems (SPEC §8.1, §11 M5). Dev split only; test is untouched until M6.

  python scripts/run_m5.py --system hybrid        # replays runs/extract_dev_20261201-233900 (5 seeds, no LLM)
  python scripts/run_m5.py --system rules_only    # regex, no LLM; deterministic, one run
  python scripts/run_m5.py --system llm_only --k 5

All systems read the same ingested text: the ingest.json saved with the M4 extract run (ingest is
deterministic; this keeps the input identical across systems). Writes
runs/m5_dev_<system>_<ts>/{meta.json, results.jsonl, metrics.json}. Specs are read here only to build the
proposal form and doc list (via case_input) and, afterwards, to score. All data is synthetic. Not medical advice.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from evident.case_input import case_input
from evident.config import REPO_ROOT, load_config
from evident.knowledge import load_knowledge
from evident.models import DocumentText
from evident.pipeline import StoredExtractor, run_documents
from evident.specs import load_all_specs

sys.path.insert(0, str(REPO_ROOT))
from eval.metrics import compute  # noqa: E402

M4_RUN = REPO_ROOT / "runs" / "extract_dev_20261201-233900"


def git_commit() -> str:
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO_ROOT,
                           capture_output=True, text=True).stdout.strip()
    return f"{sha}{'-dirty' if dirty else ''}"


def dev_specs(cases: list[str] | None):
    dev = set(json.loads((REPO_ROOT / "data" / "splits.json").read_text())["dev"])
    specs = [s for s in load_all_specs() if s.case_id in dev and s.split == "dev"]
    if cases:
        if not set(cases) <= {s.case_id for s in specs}:
            sys.exit(f"--cases must be dev case ids; got {cases}")
        specs = [s for s in specs if s.case_id in cases]
    return specs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--system", required=True, choices=["hybrid", "rules_only", "llm_only"])
    ap.add_argument("--replay", type=Path, default=M4_RUN, help="hybrid: stored extract run to replay")
    ap.add_argument("--k", type=int, default=None, help="llm_only: seeds 42..42+k-1 (default eval.k_runs)")
    ap.add_argument("--cases", nargs="*")
    args = ap.parse_args()
    cfg = load_config()
    k = load_knowledge()
    specs = dev_specs(args.cases)
    stored = StoredExtractor(args.replay if args.system == "hybrid" else M4_RUN)
    texts: dict[str, DocumentText] = stored.texts

    if args.system == "hybrid":
        seeds = [stored.seeds[i] for i in sorted(stored.seeds)]
    elif args.system == "rules_only":
        seeds = [cfg.seed]
    else:
        seeds = [cfg.seed + i for i in range(args.k or cfg.eval.k_runs)]

    run_dir = REPO_ROOT / "runs" / f"m5_dev_{args.system}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    meta = {"split": "dev", "system": args.system, "cases": [s.case_id for s in specs], "k": len(seeds),
            "seeds": seeds, "git_commit": git_commit(), "ingest_from": str(M4_RUN.relative_to(REPO_ROOT)),
            "started": datetime.now().isoformat(timespec="seconds")}
    if args.system == "hybrid":
        src = json.loads((args.replay / "meta.json").read_text())
        meta |= {"replay_of": str(args.replay.resolve().relative_to(REPO_ROOT)),
                 "extract_prompt_version": src["prompt_version"], "model": src["model"],
                 "temperature": src["temperature"],
                 "latency_note": "stored extraction latency + measured code time (normalise..decide); ingest excluded"}
    elif args.system == "llm_only":
        from baselines.llm_only import prompt_sha256, prompt_version
        from evident.llm import server_version
        meta |= {"model": cfg.llm.model, "temperature": cfg.llm.temperature, "num_ctx": cfg.llm.num_ctx,
                 "num_predict": cfg.llm.num_predict, "timeout_s": cfg.llm.timeout_s,
                 "ollama_version": server_version(cfg.llm.host), "prompt_version": prompt_version(),
                 "prompt_sha256": prompt_sha256(), "latency_note": "LLM call(s) + verify; ingest excluded"}
    else:
        from baselines.rules_only import RULES_VERSION
        meta |= {"rules_version": RULES_VERSION, "latency_note": "regex + normalise..decide; ingest excluded"}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    results = []
    t0 = time.perf_counter()
    with open(run_dir / "results.jsonl", "w") as out:
        for run_idx, seed in enumerate(seeds):
            for spec in specs:
                ci = case_input(spec)
                docs = [texts[d.doc_id] for d in ci.documents]
                row = {"run_idx": run_idx, "seed": seed, "case_id": spec.case_id}
                if args.system == "llm_only":
                    from baselines.llm_only import run_llm_only
                    r, raw = run_llm_only(ci.form, docs, cfg.llm, run_idx=run_idx, seed=seed)
                    row |= {"result": r.model_dump(mode="json"), "raw": raw}
                else:
                    if args.system == "rules_only":
                        from baselines.rules_only import RegexExtractor
                        extractor = RegexExtractor(k)
                    else:
                        extractor = stored
                    run = run_documents(ci.form, docs, extractor, system=args.system, run_idx=run_idx, seed=seed, k=k)
                    r = run.result
                    row |= {"result": r.model_dump(mode="json"),
                            "normalised": [n.model_dump(mode="json") for n in run.normalised]}
                    if args.system == "rules_only":
                        row["extractions"] = [e.model_dump(mode="json") for e in run.extractions]
                results.append(r)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                print(f"run {run_idx} seed {seed} {spec.case_id}: {r.verdict} (expected {spec.expected.verdict})"
                      f"{' FAILED ' + str(r.failed_documents) if r.failed_documents else ''}", flush=True)
    meta["finished"] = datetime.now().isoformat(timespec="seconds")
    meta["wall_s"] = round(time.perf_counter() - t0, 1)
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    m = compute(results, {s.case_id: s for s in specs}, {k_: v.text for k_, v in texts.items()})
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, ensure_ascii=False))
    print(f"run -> {run_dir.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
