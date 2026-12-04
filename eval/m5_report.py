"""M5 dev report: reports/m5_dev.md from runs/m5_dev_<system>_*/ (latest per system unless given).

  python eval/m5_report.py [RUN_DIR ...]

Every number is computed from results.jsonl of a saved run with the current eval.metrics code (both the
"tier" match rule, Decision 86, and the M5 "collapsed" rule); nothing is written by hand. The metrics.json
saved inside each M5 run was computed at run time under the "collapsed" rule.
All data is synthetic. Not medical advice.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval.extraction_metrics import compute as extraction_compute  # noqa: E402
from eval.metrics import TARGETS, compute, target_met, target_value  # noqa: E402
from evident.decide import policy_verdict  # noqa: E402
from evident.models import CaseResult  # noqa: E402
from evident.specs import load_all_specs  # noqa: E402
from evident.verify import check_quote  # noqa: E402

def latest_runs() -> dict[str, Path]:
    """Latest run for hybrid and rules_only; for llm_only, the latest k>1 run per prompt version (the k=1
    plumbing check is excluded), labelled "llm_only v1", "llm_only v2"."""
    out = {}
    for s in ("hybrid", "rules_only"):
        dirs = [d for d in sorted((ROOT / "runs").glob(f"m5_dev_{s}_*")) if (d / "metrics.json").exists()]
        if dirs:
            out[s] = dirs[-1]
    for d in sorted((ROOT / "runs").glob("m5_dev_llm_only_*")):
        meta = json.loads((d / "meta.json").read_text())
        if (d / "metrics.json").exists() and meta["k"] > 1:
            out[f"llm_only {meta['prompt_version'].removeprefix('llm-only-')}"] = d
    return out


def load(run_dir: Path, specs: dict, texts: dict[str, str]) -> tuple[dict, dict, list[dict], dict]:
    """(meta, metrics under the tier rule, rows, metrics under the old collapsed rule)."""
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = [json.loads(x) for x in (run_dir / "results.jsonl").read_text().splitlines()]
    results = [CaseResult.model_validate(r["result"]) for r in rows]
    used = {c: specs[c] for c in {r.case_id for r in results}}
    return meta, compute(results, used, texts, "tier"), rows, compute(results, used, texts, "collapsed")


def rule_comparison(runs: dict) -> list[str]:
    out = ["| System | Rule | Finding recall | Finding precision |", "|---|---|---|---|"]
    for s in runs:
        for label, m in (("collapsed (M5, old)", runs[s][3]), ("tier (Decision 86, new)", runs[s][1])):
            out.append(f"| {s} | {label} | {fmt(m['finding_recall'])} | {fmt(m['finding_precision'])} |")
    return out


def fmt(r: dict | None) -> str:
    if r is None or r.get("value") is None:
        return "n/a"
    return f"{r['value']:.3f} ({r['n']}/{r['d']})"


def acc(m: dict) -> str:
    std = m["verdict_accuracy_std"]
    return f"{m['verdict_accuracy_mean']:.3f}" + (f" ± {std:.3f}" if std is not None else "")


def headline(runs: dict) -> list[str]:
    rows = [
        ("Runs (seeds)", lambda m, meta: f"{m['runs']} ({', '.join(map(str, meta['seeds']))})"),
        ("Verdict accuracy, mean ± std over runs", lambda m, _: acc(m)),
        ("Case-runs with a failure (failed documents)",
         lambda m, _: f"{m['case_runs_with_failures']} ({m['failed_documents']})"),
        ("Dangerous misses (likely → clear)", lambda m, _: fmt(m["dangerous_misses"])),
        ("False flags (clear → likely)", lambda m, _: fmt(m["false_flags"])),
        ("Refer rate", lambda m, _: fmt(m["refer_rate"])),
        ("Consistency across seeds", lambda m, _: fmt(m["consistency_across_seeds"]) if m["runs"] > 1
         else "n/a (deterministic, 1 run)"),
        ("Finding recall (tier rule)", lambda m, _: fmt(m["finding_recall"])),
        ("Finding precision (tier rule)", lambda m, _: fmt(m["finding_precision"])),
        ("Findings collapsed away", lambda m, _: str(m["collapsed_away"])),
        ("Evidence faithfulness (before drops)", lambda m, _: fmt(m["evidence_faithfulness"])),
        ("Dropped findings by reason", lambda m, _: ", ".join(f"{k} {v}" for k, v in m["dropped"].items()) or "none"),
        ("Unverified but ≥1 span passed (strictness cost)", lambda m, _: str(m["unverified_with_a_passing_span"])),
        ("Latency p50 / p95 ms per case", lambda m, _: f"{m['latency_ms_p50']} / {m['latency_ms_p95']}"),
        ("Mean tokens per case", lambda m, _: str(m["tokens_mean"]) if m["tokens_mean"] is not None else "n/a"),
    ]
    systems = list(runs)
    out = ["| Metric | " + " | ".join(systems) + " |", "|---|" + "---|" * len(systems)]
    for name, fn in rows:
        out.append(f"| {name} | " + " | ".join(fn(runs[s][1], runs[s][0]) for s in systems) + " |")
    return out


def targets(m: dict) -> list[str]:
    out = ["| Target (Decision 80) | Required | Hybrid | Met |", "|---|---|---|---|"]
    for name, (op, t) in TARGETS.items():
        v = target_value(m, name)
        out.append(f"| {name} | {op} {t} | {v} | {'yes' if target_met(m, name) else 'NO'} |")
    return out


def confusion(m: dict) -> list[str]:
    vs = ["clear", "refer", "likely_non_disclosure"]
    out = ["| expected \\ predicted | " + " | ".join(vs) + " |", "|---|---|---|---|"]
    for e in vs:
        out.append(f"| {e} | " + " | ".join(str(m["confusion"][e][p]) for p in vs) + " |")
    return out


def misses(m: dict) -> list[str]:
    out = []
    for c in m["per_case"]:
        wrong = [i for i, v in enumerate(c["verdicts"]) if v != c["expected"]]
        fmiss = [i for i, f in enumerate(c["findings"]) if f["missed"] or f["extra"]]
        if not wrong and not fmiss:
            continue
        out.append(f"- **{c['case_id']}** ({c['bucket']}; {', '.join(c['tags'])}) expected `{c['expected']}`, "
                   f"predicted {c['verdicts']}")
        seen = set()
        for i in sorted(set(wrong) | set(fmiss)):
            f = c["findings"][i]
            key = (c["verdicts"][i], tuple(f["missed"]), tuple(f["extra"]), c["reasons"][i])
            if key in seen:
                continue
            seen.add(key)
            runs_same = [j for j in range(len(c["verdicts"])) if (c["verdicts"][j], tuple(c["findings"][j]["missed"]),
                         tuple(c["findings"][j]["extra"]), c["reasons"][j]) == key]
            out.append(f"  - runs {runs_same}: `{c['verdicts'][i]}` — reason: {c['reasons'][i]}")
            for x in f["missed"]:
                out.append(f"    - missed expected: {' '.join(x.split())}")
            for x in f["extra"]:
                out.append(f"    - extra predicted: {' '.join(x.split())}")
    return out or ["None."]


def risk_notes(m: dict) -> list[str]:
    out = ["| Case | Expected risk-note tests | Notes given (run 0) |", "|---|---|---|"]
    for c in m["per_case"]:
        if c["expected_risk_notes"] or any(c["risk_notes"]):
            out.append(f"| {c['case_id']} | {', '.join(c['expected_risk_notes']) or '—'} | "
                       f"{'; '.join(c['risk_notes'][0]) or '—'} |")
    return out


def rules_anchor_recall(rows: list[dict], specs: dict, texts: dict[str, str]) -> dict:
    ex_rows = []
    for r in rows:
        norm = {n["doc_id"]: n for n in r["normalised"]}
        for e in r["extractions"]:
            ex_rows.append({"run_idx": r["run_idx"], "seed": r["seed"], "case_id": r["case_id"], "doc_id": e["doc_id"],
                            "extraction": e, "normalised": norm.get(e["doc_id"]),
                            "quote_checks": [vars(check_quote(f["span"]["quote"], texts[e["doc_id"]]))
                                             for f in e["facts"]]})
    return extraction_compute(ex_rows, specs)


def llm_self_consistency(rows: list[dict]) -> tuple[int, int, list[str]]:
    """Runs where llm_only's verdict differs from §6.3 applied to its own verified, filtered findings.
    Analysis only: llm_only's verdict is used as given."""
    n, details = 0, []
    for r in rows:
        res = CaseResult.model_validate(r["result"])
        if res.failed_documents:
            continue
        v, _ = policy_verdict(res.findings)
        if v != res.verdict:
            n += 1
            details.append(f"{res.case_id} run {res.run_idx}: model `{res.verdict}`, §6.3 on its findings `{v}`")
    return n, len(rows), details


def write(runs_in: dict[str, Path]) -> Path:
    specs = {s.case_id: s for s in load_all_specs()}
    texts = {k: v["text"] for k, v in json.loads((ROOT / "runs" / "extract_dev_20261201-233900" / "ingest.json")
                                                  .read_text()).items()}
    runs = {s: load(d, specs, texts) for s, d in runs_in.items()}
    L = ["# M5 dev results: hybrid, rules_only, llm_only", "",
         "All data is synthetic. Not medical advice. Dev split only (15 cases); the test split has not been run.", "",
         "## Runs", ""]
    for s, d in runs_in.items():
        meta = runs[s][0]
        extra = {k: meta[k] for k in ("replay_of", "extract_prompt_version", "prompt_version", "rules_version", "model",
                                      "temperature", "git_commit", "latency_note") if k in meta}
        L.append(f"- **{s}**: `{d.relative_to(ROOT)}` — " + "; ".join(f"{k}: {v}" for k, v in extra.items()))
    L += ["", "## Read this first", "",
          "- Dev has 15 templated cases. The rules_only regex was written after reading all dev documents, so its "
          "dev score shows fit to these templates, not generalisation. The test split (M6) is the real check for "
          "rules_only and hybrid.",
          "- Hybrid replays the M4 extraction run (extract-v5, frozen); no LLM call was made in M5 for hybrid.",
          "- Findings are collapsed to one per question before matching (§8.2). Under the M5 rule (collapsed) only "
          "the kept finding was compared with the anchor, so a correct same-strength finding could count as one miss "
          "plus one extra. The tier rule (Decision 86) matches the anchor against every top-tier finding for the "
          "question; both are shown below.",
          "- llm_only v1 and v2 are both shown; v2 (the one allowed revision, Decision 80) is the final baseline "
          "and the prompt is frozen.",
          "- llm_only verdicts are used as given. Its findings are filtered and verified only for finding metrics.",
          "- One llm_only plumbing check (runs/m5_dev_llm_only_20261204-124948: C001, seed 42, k=1, llm-only-v1) is "
          "kept in git, labelled, and not counted here."]
    L += ["", "## Headline (dev; findings matched with the tier rule, Decision 86)", ""] + headline(runs)
    L += ["", "## Finding match rule: old vs new (same saved runs, no reruns)", ""] + rule_comparison(runs)
    if "hybrid" in runs:
        L += ["", "## Hybrid targets (Decision 80, judged under the collapsed rule it was set with)", ""]
        L += targets(runs["hybrid"][3])
    for s in runs:
        m = runs[s][1]
        L += ["", f"## {s}", "", "### Confusion matrix (all case-runs)", ""] + confusion(m)
        L += ["", "### Every miss (verdict, or finding under the tier rule)", ""] + misses(m)
        L += ["", "### Accuracy by bucket", "", "| Bucket | Accuracy |", "|---|---|"]
        L += [f"| {k} | {fmt(v)} |" for k, v in m["slices"]["bucket"].items()]
        L += ["", "### Risk notes", ""] + risk_notes(m)
        if s == "rules_only":
            em = rules_anchor_recall(runs[s][2], specs, texts)
            L += ["", "### Regex extraction quality (M4 extraction metric, for comparison with extract-v5)", "",
                  f"- Anchor recall: {fmt(em['anchor_recall'])}",
                  f"- Normalised correctly: {fmt(em['normalised_correct_rate'])}",
                  f"- Trap facts harmful: {em['trap_facts_harmful']}",
                  f"- Document date accuracy: {fmt(em['document_date_accuracy'])}",
                  f"- Patient age accuracy: {fmt(em['patient_age_accuracy'])}"]
            missed = [f"{a['case_id']} {a['question_id']}: {a['anchor']}" for a in em["per_anchor"]
                      if not any(x["recalled"] for x in a["runs"])]
            L += ["- Anchors not recalled: " + ("; ".join(missed) if missed else "none")]
        if s.startswith("llm_only"):
            n, d, details = llm_self_consistency(runs[s][2])
            L += ["", "### Verdict vs its own findings (analysis only; verdict used as given)", "",
                  f"- Runs where the model's verdict differs from §6.3 on its own verified, filtered findings: {n}/{d}"]
            L += [f"  - {x}" for x in details]
    path = ROOT / "reports" / "m5_dev.md"
    path.write_text("\n".join(L) + "\n")
    return path


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit("usage: python eval/m5_report.py  (uses the latest runs; see latest_runs)")
    print(write(latest_runs()).relative_to(ROOT))
