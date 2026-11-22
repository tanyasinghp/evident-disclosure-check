"""Build reports/mini_experiment.md from a saved mini run. Pure functions over JSONL rows.

Observations are hand-written in experiments/mini/observations.md (grounded in
this run's outputs) and spliced in verbatim; every table is computed here.
"""

import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

Row = dict[str, Any]
VERDICT_ABBR = {"clear": "C", "refer": "R", "likely_non_disclosure": "L"}


def load_rows(run_dir: Path) -> list[Row]:
    with open(run_dir / "results.jsonl") as f:
        return [json.loads(line) for line in f if line.strip()]


def verdicts(rows: list[Row]) -> list[str]:
    """Verdict per run; failed runs appear as their status (e.g. 'schema_error')."""
    return [r["result"]["verdict"] if r["result"] else r["status"] for r in rows]


def verdict_counts(rows: list[Row]) -> str:
    c = Counter(verdicts(rows))
    return ", ".join(f"{VERDICT_ABBR.get(v, v)}×{n}" for v, n in c.most_common())


def n_correct(rows: list[Row]) -> int:
    return sum(v == r["expected_verdict"] for v, r in zip(verdicts(rows), rows))


def n_match(rows: list[Row], expected: dict[str, str]) -> int:
    """Runs whose verdict equals `expected[case_id]` (e.g. Decision-3 labels from cases.yaml)."""
    return sum(v == expected[r["case_id"]] for v, r in zip(verdicts(rows), rows))


def reasoning_text(row: Row) -> str:
    return " ".join(f["reasoning"] for f in row["result"]["findings"]) if row["result"] else ""


def n_probe_hits(rows: list[Row], pattern: str) -> int:
    """Runs in which any finding's reasoning matches `pattern` (case-insensitive)."""
    return sum(bool(re.search(pattern, reasoning_text(r), re.IGNORECASE)) for r in rows)


def condition_strings(rows: list[Row]) -> str:
    c: Counter[str] = Counter(f["condition"] for r in rows if r["result"] for f in r["result"]["findings"])
    return ", ".join(f"`{k}`×{n}" for k, n in c.most_common()) or "none"


def all_agree(rows: list[Row]) -> bool:
    return len(set(verdicts(rows))) == 1


def quote_stats(rows: list[Row]) -> dict[str, int]:
    checks = [q for r in rows for q in r["quote_checks"]]
    return {
        "cited": len(checks),
        "verified": sum(q["found"] for q in checks),
        "exact": sum(q["method"] == "exact" for q in checks),
        "normalised": sum(q["method"] == "normalised" for q in checks),
        "fuzzy": sum(q["method"] == "fuzzy" for q in checks),
        "not_found": sum(not q["found"] for q in checks),
        "bad_doc_id": sum(not q["doc_id_valid"] for q in checks),
    }


def pct(num: int, den: int) -> str:
    return f"{num}/{den} ({100 * num / den:.0f}%)" if den else "—"


def latencies(rows: list[Row]) -> list[int]:
    return [r["result"]["latency_ms"] for r in rows if r["result"]]


def p50(xs: list[int]) -> str:
    return f"{statistics.median(xs) / 1000:.1f}s" if xs else "—"


def p95(xs: list[int]) -> str:
    if not xs:
        return "—"
    s = sorted(xs)
    return f"{s[min(len(s) - 1, round(0.95 * (len(s) - 1)))] / 1000:.1f}s"


def flagged_questions(rows: list[Row]) -> str:
    """How often each (question_id, strength) pair appears across runs (deduped within a run)."""
    c: Counter[str] = Counter()
    for r in rows:
        if r["result"]:
            c.update({f"{f['question_id']}/{f['strength']}" for f in r["result"]["findings"]})
    return ", ".join(f"{k}×{n}" for k, n in sorted(c.items())) or "none"


def by(rows: list[Row], temp: float, case_id: str | None = None) -> list[Row]:
    return [r for r in rows if r["temperature"] == temp and (case_id is None or r["case_id"] == case_id)]


def md_table(header: list[str], body: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in body]
    return "\n".join(out)


def summary_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    case_ids = [c.case_id for c in cases]
    d3 = {c.case_id: c.expected_verdict_d3 for c in cases}
    body = []
    for t in temps:
        tr = by(rows, t)
        qs = quote_stats(tr)
        body.append([
            f"{t}",
            pct(n_correct(tr), len(tr)),
            pct(n_match(tr, d3), len(tr)),
            pct(sum(all_agree(by(rows, t, c)) for c in case_ids), len(case_ids)),
            pct(qs["verified"], qs["cited"]),
            str(sum(r["status"] != "ok" for r in tr)),
            p50(latencies(tr)),
            p95(latencies(tr)),
        ])
    return md_table(
        ["Temperature", "Runs with expected verdict (M1 labels)", "Runs matching Decision-3 labels", "Cases with identical verdict in all runs",
         "Quotes verified in source", "Failed runs", "Latency p50", "Latency p95"],
        body,
    )


def per_case_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    header = ["Case", "Probe", "Expected"]
    for t in temps:
        header += [f"T={t} verdicts", f"T={t} correct", f"T={t} agree"]
    body = []
    for c in cases:
        row = [c.case_id, c.probe, VERDICT_ABBR[c.expected_verdict]]
        for t in temps:
            cr = by(rows, t, c.case_id)
            row += [verdict_counts(cr), f"{n_correct(cr)}/{len(cr)}", "yes" if all_agree(cr) else "no"]
        body.append(row)
    return md_table(header, body)


def quotes_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    body = []
    for t in temps:
        for c in cases:
            qs = quote_stats(by(rows, t, c.case_id))
            body.append([f"{t}", c.case_id, qs["cited"], qs["exact"], qs["normalised"],
                         qs["fuzzy"], qs["not_found"], qs["bad_doc_id"]])
    return md_table(["T", "Case", "Quotes cited", "Exact", "Normalised", "Fuzzy ≥90",
                     "Not found", "Wrong doc_id"], body)


def unverified_quotes_section(rows: list[Row]) -> str:
    items = []
    for r in rows:
        for q in r["quote_checks"]:
            if not q["found"]:
                items.append([f"{r['temperature']}", r["case_id"], str(r["run_idx"]), q["doc_id"],
                              f"`{q['quote']}`", f"{q['score']:.0f}"])
    if not items:
        return "None — every cited quote was found in its source document."
    return md_table(["T", "Case", "Run", "Cited doc_id", "Quote", "Best partial_ratio"], items)


def findings_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    body = [[c.case_id] + [flagged_questions(by(rows, t, c.case_id)) for t in temps] for c in cases]
    return md_table(["Case"] + [f"T={t}: question/strength × runs" for t in temps], body)


def probes_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    body = []
    for c in cases:
        for label, pattern in c.reasoning_probes.items():
            body.append([c.case_id, label, f"`{pattern}`"] +
                        [f"{n_probe_hits(by(rows, t, c.case_id), pattern)}/{len(by(rows, t, c.case_id))}"
                         for t in temps])
    return md_table(["Case", "Reasoning…", "Pattern"] + [f"T={t} runs" for t in temps], body)


def conditions_section(rows: list[Row], temps: list[float], cases: list[Any]) -> str:
    body = [[c.case_id] + [condition_strings(by(rows, t, c.case_id)) for t in temps] for c in cases]
    return md_table(["Case"] + [f"T={t}: `condition` values × findings" for t in temps], body)


def tokens_section(rows: list[Row], temps: list[float]) -> str:
    body = []
    for t in temps:
        ok = [r["result"] for r in by(rows, t) if r["result"]]
        pt = [x["prompt_tokens"] for x in ok if x["prompt_tokens"] is not None]
        ct = [x["completion_tokens"] for x in ok if x["completion_tokens"] is not None]
        body.append([f"{t}", f"{statistics.mean(pt):.0f}" if pt else "—",
                     f"{statistics.mean(ct):.0f}" if ct else "—"])
    return md_table(["T", "Mean prompt tokens", "Mean completion tokens"], body)


def failed_runs_section(rows: list[Row]) -> str:
    failed = [r for r in rows if r["status"] != "ok"]
    if not failed:
        return "None."
    return md_table(["T", "Case", "Run", "Status", "Error (truncated)"],
                    [[f"{r['temperature']}", r["case_id"], str(r["run_idx"]), r["status"],
                      (r["error"] or "")[:160].replace("\n", " ")] for r in failed])


def sample_outputs_section(rows: list[Row], temp: float, cases: list[Any]) -> str:
    parts = []
    for c in cases:
        r = next((x for x in by(rows, temp, c.case_id) if x["run_idx"] == 0), None)
        if r is None:
            continue
        body = json.dumps(r["result"]["findings"], indent=2) if r["result"] else r["raw"] or r["error"]
        verdict = r["result"]["verdict"] if r["result"] else r["status"]
        parts.append(f"**{c.case_id}** → `{verdict}`\n\n```json\n{body}\n```")
    return "\n\n".join(parts)


def write_report(run_dir: Path, cases: list[Any], out_path: Path, observations_path: Path) -> None:
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = load_rows(run_dir)
    temps: list[float] = meta["temperatures"]
    main_t = temps[0]
    observations = (observations_path.read_text().strip() if observations_path.exists()
                    else "_Not written yet._")
    try:
        rel_run_dir = run_dir.resolve().relative_to(out_path.resolve().parents[1])
    except ValueError:
        rel_run_dir = run_dir

    md = f"""# M1 mini experiment — where does a plain LLM break?

> All data is synthetic. Not medical advice. Every number below is computed from
> `{rel_run_dir}/results.jsonl` by `experiments/mini/report_mini.py`.

## Setup

| | |
|---|---|
| System | `llm_only`: one prompt (`experiments/mini/prompt.md`), raw document text + declarations in, JSON out via Ollama structured output |
| Model | `{meta['model']}` (Ollama {meta.get('ollama_version') or 'unknown'}) |
| Temperatures | {', '.join(str(t) for t in temps)} (first = main run, others = sensitivity) |
| Runs per case | {meta['k_runs']}, seed = {meta['base_seed']} + run_idx |
| Context window | {meta['num_ctx']} |
| Git commit | `{meta['git_commit']}` |
| Prompt / cases sha256 | `{meta['prompt_sha256']}` / `{meta['cases_sha256']}` |
| Started / finished | {meta['started_at']} / {meta.get('finished_at', 'unfinished')} |

The prompt gives the model the proposal-form question wording, the verdict definitions and the
strength definitions. It deliberately does **not** give thresholds, unit conversions or a drug map,
because the point of M1 is to see what the model gets right without them.
Quote verification is done in code: exact substring, then case/whitespace/dash-normalised
substring, then `rapidfuzz.partial_ratio ≥ 90`, checked only against the document the quote cites.

**Label caveat (Decision 3, 2026-11-19).** M1, M2 and M2b contain only a lab value: no diagnosis,
treatment or doctor's advice. In the full dataset these will be labelled `refer`, because a lab value
alone does not show the applicant knew. M1 keeps `likely_non_disclosure` as the expected label so the
probe matches the original spec; read "correct" for those three cases with that in mind.

Decision-3 labels (from `expected_verdict_d3` in `cases.yaml`): M1, M2, M2b → R; M3 → L; M4 → R; M5 → C.

Verdict abbreviations: C = clear, R = refer, L = likely_non_disclosure.

## Summary

{summary_section(rows, temps, cases)}

## Results by case

{per_case_section(rows, temps, cases)}

## M2 vs M2b: unit knowledge vs range comparison

Same document; M2b has the reference-range column removed.

{per_case_section(rows, temps, [c for c in cases if c.case_id in ('M2', 'M2b')])}

## Which questions were flagged

Each cell counts runs in which a finding with that question and strength appeared.

{findings_section(rows, temps, cases)}

## What the reasoning says

Counts of runs whose `reasoning` text matches each pattern (regex, case-insensitive). Patterns live
in `cases.yaml` under `reasoning_probes`. A match means the words appear, not that the reasoning is right.

{probes_section(rows, temps, cases)}

## Free-text `condition` values

SPEC §8.2 matches findings on exact `condition` equality, so the vocabulary matters.

{conditions_section(rows, temps, cases)}

## Evidence faithfulness

{quotes_section(rows, temps, cases)}

### Every quote that was not found in its source

{unverified_quotes_section(rows)}

## Tokens

{tokens_section(rows, temps)}

## Failed runs

{failed_runs_section(rows)}

## Observations

{observations}

## Appendix: run 0 findings at T={main_t}

{sample_outputs_section(rows, main_t, cases)}

---
Raw results: `{rel_run_dir}/results.jsonl` · metadata: `{rel_run_dir}/meta.json`
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md)
