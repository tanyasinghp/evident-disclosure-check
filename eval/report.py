"""M6 report (SPEC §8.4): reports/eval_<YYYYMMDD-HHMM>.md from a runs/eval_<split>_<ts>/ directory.

  python eval/report.py [RUN_DIR]        # default: the latest runs/eval_*

Sections: run metadata; label overrides (oot); headline table (3 systems, failure counts next to verdict accuracy); confusion
matrices; per-tag and per-bucket slices; every failure (case, expected vs predicted, finding diff);
raw results path. Every number is computed by eval.metrics from the saved JSONL; nothing is hand-written.
All data is synthetic. Not medical advice.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.m5_report import confusion, fmt, headline, llm_self_consistency, misses, risk_notes, rules_anchor_recall  # noqa: E402
from eval.run_eval import SYSTEMS, load_results  # noqa: E402
from evident.specs import load_all_specs  # noqa: E402

META_KEYS = ("split", "k", "seeds", "model", "temperature", "num_ctx", "num_predict", "git_commit",
             "extract_prompt_version", "llm_only_prompt_version", "rules_version", "ollama_version", "match_rule",
             "latency_note", "started", "finished", "resumed")


def slice_table(metrics: dict, dim: str) -> list[str]:
    systems = list(metrics)
    keys = sorted({k for m in metrics.values() for k in m["slices"][dim]})
    out = [f"| {dim} | " + " | ".join(systems) + " |", "|---|" + "---|" * len(systems)]
    for k in keys:
        out.append(f"| {k} | " + " | ".join(fmt(metrics[s]["slices"][dim].get(k)) for s in systems) + " |")
    return out


def overrides_section(specs: dict, cases: list[str]) -> list[str]:
    """Every label override on a case in this run (oot only, Decisions 95-96), from the loaded specs."""
    L = ["## Label overrides (oot, Decisions 95-96)", "",
         "Overrides cover labels only: they let the spec validator accept a correct label its shared knowledge "
         "cannot reach. The systems never see them.", ""]
    rows = [(c, o) for c in cases for o in specs[c].label_overrides]
    if not rows:
        return L + ["None in this split."]
    L += ["| Case | Check | Anchor | Test | Ruling |", "|---|---|---|---|---|"]
    L += [f"| {c} | {o.check} | `{o.anchor}` | {o.test or ''} | {o.ruling} |" for c, o in rows]
    return L


def anchor_rows(rows: list[dict]) -> list[dict]:
    """run_eval rows → the shape eval.m5_report.rules_anchor_recall reads."""
    return [{"run_idx": r["run_idx"], "seed": r["seed"], "case_id": r["case_id"],
             "extractions": r["trace"]["extractions"], "normalised": r["trace"]["normalised"]} for r in rows]


def write_report(run_dir: Path, out_dir: Path | None = None) -> Path:
    run_dir = run_dir.resolve()
    meta = json.loads((run_dir / "meta.json").read_text())
    metrics = json.loads((run_dir / "metrics.json").read_text())
    rows = load_results(run_dir)
    specs = {s.case_id: s for s in load_all_specs()}
    texts = {k: v["text"] for k, v in json.loads((run_dir / "ingest.json").read_text())["documents"].items()}
    systems = [s for s in SYSTEMS if s in metrics]
    runs = {s: ({"seeds": sorted({r["seed"] for r in rows[s]})}, metrics[s]) for s in systems}

    L = [f"# Evaluation: {meta['split']} split", "",
         "All data is synthetic. Not medical advice.", "", "## Run metadata", ""]
    L += [f"- {k}: {meta[k]}" for k in META_KEYS if k in meta]
    L += [f"- cases ({len(meta['cases'])}): {', '.join(meta['cases'])}",
          "- rules_only is deterministic and runs once (run 0); LLM systems run k times, run i with seed base + i.",
          "- Findings are collapsed to one per question; an anchor matches any top-tier finding (Decision 86).",
          "- llm_only verdicts are used as given; its findings are filtered and verified for finding metrics only."]
    L += [""] + overrides_section(specs, meta["cases"])
    L += ["", "## Headline", ""] + headline(runs)
    L += ["", "## Confusion matrices (all case-runs)", ""]
    for s in systems:
        L += [f"### {s}", ""] + confusion(metrics[s]) + [""]
    L += ["## Slices: verdict accuracy by bucket", ""] + slice_table({s: metrics[s] for s in systems}, "bucket")
    L += ["", "## Slices: verdict accuracy by tag", ""] + slice_table({s: metrics[s] for s in systems}, "tag")
    L += ["", "## Every failure (verdict, or finding diff)", ""]
    for s in systems:
        L += [f"### {s}", ""] + misses(metrics[s]) + [""]
    L += ["## Risk notes", ""]
    for s in systems:
        L += [f"### {s}", ""] + risk_notes(metrics[s]) + [""]
    if "rules_only" in rows:
        em = rules_anchor_recall(anchor_rows(rows["rules_only"]), specs, texts)
        L += ["## rules_only extraction quality (M4 extraction metric)", "",
              f"- Anchor recall: {fmt(em['anchor_recall'])}",
              f"- Normalised correctly: {fmt(em['normalised_correct_rate'])}",
              f"- Trap facts harmful: {em['trap_facts_harmful']}", ""]
    if "llm_only" in rows:
        n, d, details = llm_self_consistency(rows["llm_only"])
        L += ["## llm_only verdict vs its own findings (analysis only)", "",
              f"- Runs where the model's verdict differs from §6.3 on its own verified, filtered findings: {n}/{d}"]
        L += [f"  - {x}" for x in details] + [""]
    L += ["## Raw results", "", f"- `{run_dir.relative_to(ROOT)}/<system>/run_<i>.jsonl`",
          f"- `{run_dir.relative_to(ROOT)}/metrics.json`", ""]

    out_dir = out_dir or ROOT / "reports"
    stamp = datetime.strptime(meta["started"], "%Y-%m-%dT%H:%M:%S").strftime("%Y%m%d-%H%M")
    path = out_dir / f"eval_{meta['split']}_{stamp}.md"
    path.write_text("\n".join(L) + "\n")
    return path


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
    else:
        dirs = sorted((ROOT / "runs").glob("eval_*"))
        if not dirs:
            sys.exit("no runs/eval_* directory")
        target = dirs[-1]
    print(write_report(target).relative_to(ROOT))
