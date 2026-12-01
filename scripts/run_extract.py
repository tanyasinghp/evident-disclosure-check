"""M4 extraction run on the dev split: ingest → extract → normalise, k seeds (Decision 66).

  python scripts/run_extract.py --k 1            # iterate on the prompt
  python scripts/run_extract.py --k 5            # final dev run (seeds 42-46)
  python scripts/run_extract.py --cases C033 C040 --k 1

Writes runs/extract_dev_<ts>/{meta.json, ingest.json, extractions.jsonl} and then
reports/extraction_dev.md (via eval/extraction_report.py). Only the dev split is allowed here:
the prompt is tuned on dev only (SPEC §2.6).
The pipeline side (ingest/extract/normalise) sees only CaseInput; specs are read here to build that
input and, in the report, to score. All data is synthetic. Not medical advice.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime

import pytesseract

from evident.case_input import case_input
from evident.config import REPO_ROOT, load_config
from evident.extract import extract_document, prompt_sha256, prompt_text, prompt_version
from evident.ingest import ingest_document
from evident.llm import model_available, server_version
from evident.normalise import normalise_document
from evident.specs import load_all_specs
from evident.verify import check_quote

sys.path.insert(0, str(REPO_ROOT))
from eval.extraction_report import write_report  # noqa: E402


def git_commit() -> str:
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO_ROOT,
                           capture_output=True, text=True).stdout.strip()
    return f"{sha}{'-dirty' if dirty else ''}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=1)
    ap.add_argument("--cases", nargs="*", help="subset of dev case ids (iteration only)")
    args = ap.parse_args()
    cfg = load_config()
    if not model_available(cfg.llm.host, cfg.llm.model):
        sys.exit(f"Ollama model {cfg.llm.model} not available at {cfg.llm.host}")
    splits = json.loads((REPO_ROOT / "data" / "splits.json").read_text())
    specs = [s for s in load_all_specs() if s.case_id in splits["dev"] and (not args.cases or s.case_id in args.cases)]
    if args.cases and len(specs) != len(args.cases):
        sys.exit(f"--cases must be dev case ids; got {args.cases}")

    run_dir = REPO_ROOT / "runs" / f"extract_dev_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    seeds = [cfg.seed + i for i in range(args.k)]
    text = prompt_text()
    meta = {
        "split": "dev", "cases": [s.case_id for s in specs], "k": args.k, "seeds": seeds,
        "model": cfg.llm.model, "temperature": cfg.llm.temperature, "num_ctx": cfg.llm.num_ctx, "num_predict": cfg.llm.num_predict, "timeout_s": cfg.llm.timeout_s,
        "ollama_version": server_version(cfg.llm.host), "tesseract": str(pytesseract.get_tesseract_version()),
        "prompt_file": "src/evident/prompts/extract.md", "prompt_version": prompt_version(text),
        "prompt_sha256": prompt_sha256(text), "git_commit": git_commit(),
        "ingest_thresholds": cfg.ingest.model_dump(), "started": datetime.now().isoformat(timespec="seconds"),
    }
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))

    inputs = {s.case_id: case_input(s) for s in specs}
    docs = {d.doc_id: ingest_document(d, cfg.ingest) for ci in inputs.values() for d in ci.documents}
    (run_dir / "ingest.json").write_text(json.dumps({k: v.model_dump() for k, v in docs.items()}, indent=2,
                                                    ensure_ascii=False))
    t0 = time.perf_counter()
    with open(run_dir / "extractions.jsonl", "w") as out:
        for run_idx, seed in enumerate(seeds):
            for case_id, ci in inputs.items():
                for d in ci.documents:
                    doc = docs[d.doc_id]
                    ex = extract_document(doc, cfg.llm, seed=seed)
                    norm = None if ex.failed else normalise_document(ex, doc, ci.form)
                    checks = [check_quote(f.span.quote, doc.text) for f in ex.facts]
                    row = {"run_idx": run_idx, "seed": seed, "case_id": case_id, "doc_id": d.doc_id,
                           "extraction": ex.model_dump(mode="json"),
                           "normalised": norm.model_dump(mode="json") if norm else None,
                           "quote_checks": [{"found": c.found, "method": c.method, "score": round(c.score, 1)}
                                            for c in checks]}
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    out.flush()
                    status = "FAILED" if ex.failed else f"{len(ex.facts)} facts"
                    print(f"run {run_idx} seed {seed} {d.doc_id}: {status} ({ex.latency_ms} ms)", flush=True)
    meta["finished"] = datetime.now().isoformat(timespec="seconds")
    meta["wall_s"] = round(time.perf_counter() - t0, 1)
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    path = write_report(run_dir)
    print(f"run -> {run_dir.relative_to(REPO_ROOT)}; report -> {path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
