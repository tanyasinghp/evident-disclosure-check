"""Build reports/mini_experiment.md from saved mini runs (M1 main + optional M1b). Pure functions over JSONL rows.

Observations are hand-written in experiments/mini/observations.md (grounded in
this run's outputs) and spliced in verbatim; every table is computed here.
"""

import difflib
import hashlib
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


def prompt_of(row: Row) -> str:
    """Rows from the original M1 run predate the `prompt` field; they all used prompt A."""
    return row.get("prompt", "A")


def sel(rows: list[Row], *, temp: float | None = None, case_id: str | None = None,
        prompt: str | None = None) -> list[Row]:
    return [r for r in rows
            if (temp is None or r["temperature"] == temp)
            and (case_id is None or r["case_id"] == case_id)
            and (prompt is None or prompt_of(r) == prompt)]


def by(rows: list[Row], temp: float, case_id: str | None = None) -> list[Row]:
    return sel(rows, temp=temp, case_id=case_id)


Group = tuple[str, list[Row]]  # (column label, rows already filtered to that group)


def verdict_mix(rows: list[Row]) -> str:
    c = Counter(verdicts(rows))
    return " / ".join(f"{VERDICT_ABBR[v]}×{c.get(v, 0)}" for v in VERDICT_ABBR)


def prompt_diff(a: str, b: str) -> tuple[list[str], list[str]]:
    """(lines added in b, lines removed from a), ignoring blank lines."""
    d = list(difflib.ndiff(a.splitlines(), b.splitlines()))
    added = [x[2:] for x in d if x.startswith("+ ") and x[2:].strip()]
    removed = [x[2:] for x in d if x.startswith("- ") and x[2:].strip()]
    return added, removed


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
                items.append([prompt_of(r), f"{r['temperature']}", r["case_id"], str(r["run_idx"]), q["doc_id"],
                              f"`{q['quote']}`", f"{q['score']:.0f}"])
    if not items:
        return "None — every cited quote was found in its source document."
    return md_table(["Prompt", "T", "Case", "Run", "Cited doc_id", "Quote", "Best partial_ratio"], items)


def temp_groups(rows: list[Row], temps: list[float]) -> list[Group]:
    return [(f"T={t}", by(rows, t)) for t in temps]


def findings_section(groups: list[Group], cases: list[Any]) -> str:
    body = [[c.case_id] + [flagged_questions(sel(g, case_id=c.case_id)) for _, g in groups] for c in cases]
    return md_table(["Case"] + [f"{lab}: question/strength × runs" for lab, _ in groups], body)


def probes_section(groups: list[Group], cases: list[Any]) -> str:
    body = []
    for c in cases:
        for label, pattern in c.reasoning_probes.items():
            cells = []
            for _, g in groups:
                cr = sel(g, case_id=c.case_id)
                cells.append(f"{n_probe_hits(cr, pattern)}/{len(cr)}")
            body.append([c.case_id, label, f"`{pattern}`"] + cells)
    return md_table(["Case", "Reasoning…", "Pattern"] + [f"{lab} runs" for lab, _ in groups], body)


def conditions_section(groups: list[Group], cases: list[Any]) -> str:
    body = [[c.case_id] + [condition_strings(sel(g, case_id=c.case_id)) for _, g in groups] for c in cases]
    return md_table(["Case"] + [f"{lab}: `condition` values × findings" for lab, _ in groups], body)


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


def m1b_summary(groups: list[Group], cases: list[Any]) -> str:
    d3 = {c.case_id: c.expected_verdict_d3 for c in cases}
    body = []
    for lab, g in groups:
        qs = quote_stats(g)
        body.append([lab, pct(n_match(g, d3), len(g)), verdict_mix(g),
                     pct(sum(all_agree(sel(g, case_id=c.case_id)) for c in cases), len(cases)),
                     pct(qs["verified"], qs["cited"]), str(sum(r["status"] != "ok" for r in g)),
                     p50(latencies(g))])
    return md_table(["Prompt", "Runs matching Decision-3 labels", "Verdict mix (C / R / L)",
                     "Cases with identical verdict in all runs", "Quotes verified in source",
                     "Failed runs", "Latency p50"], body)


def m1b_per_case(groups: list[Group], cases: list[Any]) -> str:
    header = ["Case", "Probe", "Expected (D3)"]
    for lab, _ in groups:
        header += [f"{lab} verdicts", f"{lab} correct", f"{lab} agree"]
    d3 = {c.case_id: c.expected_verdict_d3 for c in cases}
    body = []
    for c in cases:
        row = [c.case_id, c.probe, VERDICT_ABBR[c.expected_verdict_d3]]
        for _, g in groups:
            cr = sel(g, case_id=c.case_id)
            row += [verdict_counts(cr), f"{n_match(cr, d3)}/{len(cr)}", "yes" if all_agree(cr) else "no"]
        body.append(row)
    return md_table(header, body)


def reproducibility_check(main_rows: list[Row], m1b_rows: list[Row], temp: float) -> str:
    """Prompt A in M1b vs the M1 main run: same prompt, cases, temperature and seeds."""
    old = {(r["case_id"], r["run_idx"]): r for r in sel(main_rows, temp=temp, prompt="A")}
    pairs = [(old[k], r) for r in sel(m1b_rows, temp=temp, prompt="A")
             if (k := (r["case_id"], r["run_idx"])) in old]
    same_verdict = sum(verdicts([a])[0] == verdicts([b])[0] for a, b in pairs)
    same_raw = sum(a["raw"] == b["raw"] for a, b in pairs)
    return (f"Prompt A at T={temp} in M1b vs the M1 run, matched on (case, run_idx, seed): "
            f"identical verdict in {pct(same_verdict, len(pairs))} pairs; byte-identical raw JSON output "
            f"in {pct(same_raw, len(pairs))} pairs.")


def m1b_section(main_rows: list[Row], m1b_dir: Path, cases: list[Any], prompt_texts: dict[str, str],
                rel: str) -> str:
    meta = json.loads((m1b_dir / "meta.json").read_text())
    rows = load_rows(m1b_dir)
    cases = [c for c in cases if c.case_id in meta["case_ids"]]
    labels = list(meta["prompts"])
    groups = [(f"Prompt {lab}", sel(rows, prompt=lab)) for lab in labels]
    temp = meta["temperatures"][0]
    added, removed = prompt_diff(prompt_texts["A"], prompt_texts["B"])
    drift = [lab for lab in labels
             if hashlib.sha256(prompt_texts[lab].encode()).hexdigest()[:12] != meta["prompts"][lab]["sha256"]]
    drift_note = (f"\n\n**Warning:** prompt file(s) {', '.join(drift)} changed since this run; the diff "
                  "below reflects the current files, not the run." if drift else "")
    prompt_rows = " · ".join(f"{lab}: `{v['file']}` sha256 `{v['sha256']}`" for lab, v in meta["prompts"].items())
    return f"""## Controls and prompt sensitivity (M1b)

> **One-shot check, not prompt tuning.** Prompt B and the two control cases were written before
> this run. Each prompt was run once (5 runs per case at T={temp}, seed = {meta['base_seed']} + run_idx,
> the same seeds for A and B), and neither prompt was edited after seeing results. All 8 cases are
> scored against the Decision-3 labels.

Question: does the model misread ranges and drugs, or does it say "yes" because of how the prompt is framed?
Controls: **M6** has a clearly normal HbA1c (5.2%) and **M7** declares diabetes and shows Metformin. Both should be `clear`.

| | |
|---|---|
| Run | `{rel}` |
| Model | `{meta['model']}` (Ollama {meta.get('ollama_version') or 'unknown'}) |
| Prompts | {prompt_rows} |
| Git commit | `{meta['git_commit']}` |
| Started / finished | {meta['started_at']} / {meta.get('finished_at', 'unfinished')} |

Prompt B = prompt A plus these lines (computed from the files):

{chr(10).join(f"    + {x}" for x in added) or "    (none)"}

Lines removed from A: {len(removed)}.{drift_note}

### Summary by prompt

{m1b_summary(groups, cases)}

### Results by case

{m1b_per_case(groups, cases)}

### What the reasoning says, by prompt

{probes_section(groups, cases)}

### Which questions were flagged, by prompt

{findings_section(groups, cases)}

### Free-text `condition` values, by prompt

{conditions_section(groups, cases)}

### Quotes not found in their source

{unverified_quotes_section(rows)}

### Failed runs

{failed_runs_section(rows)}

### Reproducibility

{reproducibility_check(main_rows, rows, temp)}

"""


def compare_runs(old_rows: list[Row], new_rows: list[Row]) -> tuple[int, int, int, list[list[str]]]:
    """Pair runs on (prompt, temperature, case, run_idx). Returns (pairs, same verdict, same raw, diff rows)."""
    key = lambda r: (prompt_of(r), r["temperature"], r["case_id"], r["run_idx"])  # noqa: E731
    old = {key(r): r for r in old_rows}
    pairs = [(old[key(r)], r) for r in new_rows if key(r) in old]
    same_v = sum(verdicts([a])[0] == verdicts([b])[0] for a, b in pairs)
    same_raw = sum(a["raw"] == b["raw"] for a, b in pairs)
    groups = sorted({(prompt_of(r), r["temperature"], r["case_id"]) for _, r in pairs})
    diffs = []
    for p, t, c in groups:
        o = [a for a, b in pairs if (prompt_of(b), b["temperature"], b["case_id"]) == (p, t, c)]
        n = [b for a, b in pairs if (prompt_of(b), b["temperature"], b["case_id"]) == (p, t, c)]
        if verdicts(o) != verdicts(n):
            diffs.append([p, f"{t}", c, verdict_counts(o), verdict_counts(n)])
    return len(pairs), same_v, same_raw, diffs


def reruns_section(superseded: list[dict]) -> str:
    if not superseded:
        return ""
    parts = ["## Re-runs\n\nThe runs above replace earlier runs, which are kept unchanged on disk and in git. "
             "Pairs are matched on (prompt, temperature, case, run_idx, seed).\n"]
    for e in superseded:
        n, sv, sr, diffs = compare_runs(load_rows(e["run"]), load_rows(e["superseded_by"]))
        parts.append(f"**{e['experiment']}**: `{e['run'].name}` → `{e['superseded_by'].name}`. "
                     f"Reason: {e['reason']}\n\n"
                     f"Identical verdict in {pct(sv, n)} pairs; byte-identical raw output in {pct(sr, n)} pairs.\n")
        parts.append(md_table(["Prompt", "T", "Case", "Old verdicts", "New verdicts"], diffs) if diffs
                     else "No case changed its verdicts.")
        parts.append("")
    return "\n".join(parts) + "\n"


def write_report(run_dir: Path, cases: list[Any], out_path: Path, observations_path: Path,
                 m1b_run_dir: Path | None = None, prompt_texts: dict[str, str] | None = None,
                 superseded: list[dict] | None = None) -> None:
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = load_rows(run_dir)
    all_cases = cases
    cases = [c for c in cases if c.case_id in meta["case_ids"]]
    temps: list[float] = meta["temperatures"]
    groups = temp_groups(rows, temps)
    prompt_sha = meta.get("prompt_sha256") or meta["prompts"]["A"]["sha256"]
    d3_line = "; ".join(f"{c.case_id} → {VERDICT_ABBR[c.expected_verdict_d3]}" for c in cases)
    main_t = temps[0]
    observations = (observations_path.read_text().strip() if observations_path.exists()
                    else "_Not written yet._")
    try:
        rel_run_dir = run_dir.resolve().relative_to(out_path.resolve().parents[1])
    except ValueError:
        rel_run_dir = run_dir

    def rel(p: Path) -> str:
        try:
            return str(p.resolve().relative_to(out_path.resolve().parents[1]))
        except ValueError:
            return str(p)

    m1b = (m1b_section(rows, m1b_run_dir, all_cases, prompt_texts or {}, rel(m1b_run_dir))
           if m1b_run_dir else "")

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
| Prompt / cases sha256 | `{prompt_sha}` / `{meta['cases_sha256']}` |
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

Decision-3 labels (from `expected_verdict_d3` in `cases.yaml`): {d3_line}.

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

{findings_section(groups, cases)}

## What the reasoning says

Counts of runs whose `reasoning` text matches each pattern (regex, case-insensitive). Patterns live
in `cases.yaml` under `reasoning_probes`. A match means the words appear, not that the reasoning is right.

{probes_section(groups, cases)}

## Free-text `condition` values

SPEC §8.2 matches findings on exact `condition` equality, so the vocabulary matters.

{conditions_section(groups, cases)}

## Evidence faithfulness

{quotes_section(rows, temps, cases)}

### Every quote that was not found in its source

{unverified_quotes_section(rows)}

## Tokens

{tokens_section(rows, temps)}

## Failed runs

{failed_runs_section(rows)}

{m1b}{reruns_section(superseded or [])}## Observations

{observations}

## Appendix: run 0 findings at T={main_t}

{sample_outputs_section(rows, main_t, cases)}

---
Raw results: `{rel_run_dir}/results.jsonl` · metadata: `{rel_run_dir}/meta.json`{f" · M1b: `{rel(m1b_run_dir)}/results.jsonl`" if m1b_run_dir else ""}
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md)
