"""reports/extraction_dev.md from one extraction run (Decisions 68-72). Every number is computed here
from runs/extract_dev_<ts>/; nothing is written by hand. All data is synthetic. Not medical advice.

  python eval/extraction_report.py [runs/extract_dev_<ts>]   # default: latest run
"""

import json
import statistics
import sys
from pathlib import Path

from evident.config import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))
from eval.extraction_metrics import (  # noqa: E402
    TARGETS, best_match, compute, score, spec_anchors, target_met,
)
from evident.specs import load_all_specs  # noqa: E402

REPORT = REPO_ROOT / "reports" / "extraction_dev.md"


def load_rows(run_dir: Path) -> list[dict]:
    return [json.loads(x) for x in (run_dir / "extractions.jsonl").read_text().splitlines() if x.strip()]


def _fmt(m) -> str:
    if isinstance(m, dict):
        return f"{m['value']:.3f} ({m['n']}/{m['d']})" if m["value"] is not None else "n/a"
    return str(m)


def _pct(xs: list[int], p: float) -> int:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else 0


def _esc(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def closest(anchor, rows_for_run) -> dict | None:
    facts = [(r["doc_id"], f) for r in rows_for_run
             for f in (r["normalised"]["facts"] if r.get("normalised") else r["extraction"]["facts"])
             if r["doc_id"] in anchor.doc_ids]
    if not facts:
        return None
    doc_id, f = max(facts, key=lambda x: score(x[1]["span"]["quote"], anchor.text))
    return {**f, "_score": round(score(f["span"]["quote"], anchor.text), 1)}


def write_report(run_dir: Path) -> Path:
    run_dir = Path(run_dir).resolve()
    meta = json.loads((run_dir / "meta.json").read_text())
    ingest = json.loads((run_dir / "ingest.json").read_text())
    rows = load_rows(run_dir)
    specs = {s.case_id: s for s in load_all_specs()}
    m = compute(rows, specs)
    rel = run_dir.relative_to(REPO_ROOT)
    L = [
        "# M4 extraction on the dev split",
        "",
        f"> All data is synthetic. Not medical advice. Every number below is computed from `{rel}/` by "
        "`eval/extraction_report.py`; nothing is written by hand.",
        "",
        "## Run",
        "",
        f"- Model `{meta['model']}` (Ollama {meta['ollama_version']}), temperature {meta['temperature']}, "
        f"num_ctx {meta['num_ctx']}, seeds {meta['seeds']} (k = {meta['k']})",
        f"- Prompt `{meta['prompt_file']}` version `{meta['prompt_version']}`, SHA-256 `{meta['prompt_sha256'][:16]}…`",
        f"- Git commit `{meta['git_commit']}`; Tesseract {meta['tesseract']}",
        f"- Split `dev`: {len(meta['cases'])} cases, {m['documents']} documents, {m['document_runs']} document-runs, "
        f"{m['anchors']} anchors ({sum(a['source'] == 'finding' for a in m['per_anchor'])} findings, "
        f"{sum(a['source'] == 'risk_note' for a in m['per_anchor'])} risk notes)",
        "",
        "## Targets (Decision 68, amended by 72 before any run)",
        "",
        "| Metric | Target | Measured | Met |",
        "|---|---|---|---|",
    ]
    for name, (op, t) in TARGETS.items():
        L.append(f"| {name.replace('_', ' ')} | {op} {t} | {_fmt(m[name])} | {'yes' if target_met(m, name) else '**no**'} |")
    lat = [r["extraction"]["latency_ms"] for r in rows]
    pt = [r["extraction"]["prompt_tokens"] for r in rows if r["extraction"]["prompt_tokens"] is not None]
    ct = [r["extraction"]["completion_tokens"] for r in rows if r["extraction"]["completion_tokens"] is not None]
    L += [
        "",
        "## Other measures (no target)",
        "",
        f"- Anchor recall per run: {m['anchor_recall_per_run']}; mean {m['anchor_recall_mean']}"
        + (f" ± {m['anchor_recall_std']} (population std)" if m["anchor_recall_std"] is not None else ""),
        f"- Anchors recalled in all {m['runs']} run(s) (Decision 71): {_fmt(m['anchors_recalled_all_runs'])}",
        f"- Kind matches the label, among recalled anchor-runs: {_fmt(m['kind_match_rate'])}",
        f"- Normalised correctly (matched fact gives the label's status / condition), over all anchor-runs: "
        f"{_fmt(m['normalised_correct_rate'])}",
        f"- Facts extracted: {m['facts']}; quote check methods: {m['quote_methods']}",
        f"- Documents that needed the retry and then passed: {m['retried_ok']}",
        f"- Diagnosis condition tags overridden by the lexicon (Decision 74): {m['condition_overrides']}; "
        f"lexicon named a condition the extractor left empty (not added): {m['condition_lexicon_only']}",
        f"- Trap lines in dev: {m['trap_lines']}; facts matching a trap line: {m['trap_facts_matched']}; "
        f"with an assertion other than the tag's (strict): {m['trap_facts_strict']}",
        f"- Latency per document: p50 {_pct(lat, 0.5)} ms, p95 {_pct(lat, 0.95)} ms; mean tokens "
        f"{round(statistics.mean(pt)) if pt else 'n/a'} prompt + {round(statistics.mean(ct)) if ct else 'n/a'} completion",
        "",
        "Anchor match: `partial_ratio(quote, anchor) ≥ 80` after lowercasing and whitespace/dash normalisation "
        "(as `verify.check_quote`), against facts from a document that contains the anchor. A failed document "
        "counts as recalling nothing and getting date and age wrong.",
    ]

    # --- failures first ---------------------------------------------------------------------
    by_run_case: dict = {}
    for r in rows:
        by_run_case.setdefault((r["run_idx"], r["case_id"]), []).append(r)
    anchors = {(a.case_id, a.text): a for s in specs.values() if s.case_id in meta["cases"] for a in spec_anchors(s)}
    L += ["", "## Anchor misses and wrong normalisations", "",
          "Each row is one anchor in one run where the anchor was not recalled, or was recalled by a fact that "
          "does not normalise to what the label needs. `Closest fact` is the best-scoring fact from the anchor's "
          "document in that run.", "",
          "| Case | Anchor | Run | Recalled | Closest fact (score) | Kind | Status | Implies | Notes |",
          "|---|---|---|---|---|---|---|---|---|"]
    n_bad = 0
    for pa in m["per_anchor"]:
        a = anchors[(pa["case_id"], pa["anchor"])]
        for x in pa["runs"]:
            if x["recalled"] and x["normalised_correct"]:
                continue
            n_bad += 1
            rr = by_run_case.get((x["run_idx"], a.case_id), [])
            mm = best_match(a, [(r["doc_id"], f) for r in rr for f in
                                (r["normalised"]["facts"] if r.get("normalised") else r["extraction"]["facts"])])
            c = mm[0] | {"_score": round(mm[1], 1)} if mm else closest(a, rr)
            if c is None:
                L.append(f"| {a.case_id} | `{_esc(a.text)}` | {x['run_idx']} | no | (no facts) | | | | |")
                continue
            L.append(f"| {a.case_id} | `{_esc(a.text)}` | {x['run_idx']} | {'yes' if x['recalled'] else 'no'} | "
                     f"`{_esc(c['span']['quote'])}` ({c['_score']}) | {c['kind']} | {c.get('status', '')} | "
                     f"{', '.join(c.get('implies_conditions', []))} | {_esc('; '.join(c.get('notes', [])))} |")
    if not n_bad:
        L.append("| — | none | | | | | | | |")

    L += ["", "## Trap facts", "",
          "Diagnosis/advice facts whose quote matches a trap line (partial_ratio ≥ 90). Harmful = assertion "
          "`present` with a condition (the target). Strict = assertion is not the tag's.", "",
          "| Run | Case | Trap line | Quote | Assertion | Condition | Harmful | Strict |",
          "|---|---|---|---|---|---|---|---|"]
    for t in m["traps"]:
        L.append(f"| {t['run_idx']} | {t['case_id']} | `{_esc(t['line'])}` | `{_esc(t['quote'])}` | {t['assertion']} | "
                 f"{t['condition']} | {'**yes**' if t['harmful'] else 'no'} | {'yes' if t['strict'] else 'no'} |")
    if not m["traps"]:
        L.append("| — | | no fact matched a trap line | | | | | |")

    L += ["", "## Condition overrides (Decision 74)", "", "| Run | Doc | Quote | LLM tag | Used |", "|---|---|---|---|---|"]
    ov = [(r, f) for r in rows if r.get("normalised") for f in r["normalised"]["facts"] if f.get("condition_overridden_from")]
    L += [f"| {r['run_idx']} | {r['doc_id']} | `{_esc(f['span']['quote'])}` | {f['condition_overridden_from']} | {f['condition']} |"
          for r, f in ov] or ["| — | | none | | |"]

    L += ["", "## Unverified quotes", "", "| Run | Doc | Kind | Quote | Best score |", "|---|---|---|---|---|"]
    n_unv = 0
    for r in rows:
        for f, q in zip(r["extraction"]["facts"], r["quote_checks"]):
            if not q["found"]:
                n_unv += 1
                L.append(f"| {r['run_idx']} | {r['doc_id']} | {f['kind']} | `{_esc(f['span']['quote'])}` | {q['score']} |")
    if not n_unv:
        L.append("| — | | | none | |")

    L += ["", "## Document date and patient age mismatches (Decision 69)", "",
          "| Run | Doc | Spec date | Printed (as copied) | Parsed | Spec age | Age as copied | Parsed |",
          "|---|---|---|---|---|---|---|---|"]
    n_mis = 0
    for r in rows:
        ex = r["extraction"]
        d = next(x for x in specs[r["case_id"]].documents if x.doc_id == r["doc_id"])
        if ex["failed"] or ex["document_date"] != d.date.isoformat() or ex["patient_age"] != d.content.patient.age:
            n_mis += 1
            L.append(f"| {r['run_idx']} | {r['doc_id']} | {d.date} | {_esc(ex['document_date_text'])} | {ex['document_date']} | "
                     f"{d.content.patient.age} | {_esc(ex['patient_age_text'])} | {ex['patient_age']} |")
    if not n_mis:
        L.append("| — | | | none | | | | |")

    L += ["", "## Schema failures (Decision 70)", ""]
    fails = [r for r in rows if r["extraction"]["failed"]]
    L += [f"- run {r['run_idx']} {r['doc_id']}: {_esc(r['extraction']['error'])}" for r in fails] or ["None."]

    L += ["", "## Per anchor", "", f"Counts are over {m['runs']} run(s).", "",
          "| Case | Source | Question / test | Kind | Anchor | Recalled | Kind match | Normalised correct | Min score |",
          "|---|---|---|---|---|---|---|---|---|"]
    for pa in m["per_anchor"]:
        xs = pa["runs"]
        scores = [x["score"] for x in xs if x["score"] is not None]
        L.append(f"| {pa['case_id']} | {pa['source']} | {pa['question_id']} | {pa['kind']} | `{_esc(pa['anchor'])}` | "
                 f"{sum(x['recalled'] for x in xs)}/{len(xs)} | {sum(x['kind_match'] for x in xs)}/{len(xs)} | "
                 f"{sum(x['normalised_correct'] for x in xs)}/{len(xs)} | {min(scores) if scores else '—'} |")

    L += ["", "## Ingest readability (§6.0)", "",
          "| Doc | Type | OCR | Pages | Chars (min page) | Mean conf, binarised (min page) | Mean conf, raw (report only) | Readable |",
          "|---|---|---|---|---|---|---|---|"]
    for doc_id, d in sorted(ingest.items()):
        L.append(f"| {doc_id} | {d['doc_type']} | {'yes' if d['ocr'] else 'no'} | {d['pages']} | {d['alnum_min_page']} | "
                 f"{'' if d['ocr_mean_conf'] is None else round(d['ocr_mean_conf'], 1)} | "
                 f"{'' if d['ocr_mean_conf_raw'] is None else round(d['ocr_mean_conf_raw'], 1)} | "
                 f"{'yes' if d['readable'] else '**no**'} |")
    REPORT.write_text("\n".join(L) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps({k: v for k, v in m.items()}, indent=2, ensure_ascii=False))
    return REPORT


def latest_run() -> Path:
    runs = sorted((REPO_ROOT / "runs").glob("extract_dev_*"))
    if not runs:
        sys.exit("no runs/extract_dev_* found")
    return runs[-1]


if __name__ == "__main__":
    print(write_report(Path(sys.argv[1]) if len(sys.argv) > 1 else latest_run()))
