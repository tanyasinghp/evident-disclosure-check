"""M4 extraction metrics (SPEC §11 M4, Decisions 68, 69, 71, 72). Evaluation side: reads specs.

Rows come from runs/extract_<split>_<ts>/extractions.jsonl, one per (run_idx, document):
  {run_idx, seed, case_id, doc_id, extraction: DocumentExtraction, normalised: NormalisedDocument | None,
   quote_checks: [{found, method, score}] aligned with extraction.facts}
All data is synthetic. Not medical advice.
"""

import statistics
from collections import defaultdict
from dataclasses import dataclass

from rapidfuzz import fuzz

from evident.specs import TRAP_ASSERTION, TRAP_MARKERS, CaseSpec, docs_containing
from evident.verify import _normalise

ANCHOR_MATCH = 80.0   # §8.2 finding match rule
TRAP_MATCH = 90.0     # Decision 68


@dataclass(frozen=True)
class Anchor:
    case_id: str
    source: str            # "finding" | "risk_note"
    text: str
    kind: str              # expected fact kind ("lab" for risk notes)
    question_id: str | None
    condition: str | None
    strength: str | None
    test: str | None       # risk notes: lab_thresholds key
    doc_ids: tuple[str, ...]


def spec_anchors(spec: CaseSpec) -> list[Anchor]:
    out = []
    for f in spec.expected.findings:
        out.append(Anchor(spec.case_id, "finding", f.anchor_text, f.kind, f.question_id, f.condition, f.strength,
                          None, tuple(d.doc_id for d in docs_containing(spec, f.anchor_text))))
    for r in spec.expected.risk_notes:
        out.append(Anchor(spec.case_id, "risk_note", r.anchor_text, "lab", None, None, None, r.test,
                          tuple(d.doc_id for d in docs_containing(spec, r.anchor_text))))
    return out


def score(quote: str, text: str) -> float:
    return fuzz.partial_ratio(_normalise(quote), _normalise(text))


def best_match(anchor: Anchor, facts: list[tuple[str, dict]]) -> tuple[dict, float] | None:
    """Best fact (by partial_ratio with the anchor) among facts from documents containing the anchor."""
    cands = [(f, score(f["span"]["quote"], anchor.text)) for doc_id, f in facts if doc_id in anchor.doc_ids]
    cands = [c for c in cands if c[1] >= ANCHOR_MATCH]
    return max(cands, key=lambda c: c[1]) if cands else None


def normalised_correct(anchor: Anchor, f: dict) -> bool:
    """Does the matched fact normalise the way the label needs?"""
    implies = f.get("implies_conditions", [])
    if anchor.source == "risk_note":
        return f.get("canonical_name") == anchor.test and f.get("status") == "borderline"
    if anchor.kind == "lab":
        return f.get("status") == "abnormal" and anchor.condition in implies
    return anchor.condition in implies


def trap_lines(spec: CaseSpec) -> list[tuple[str, str]]:
    return [(tag, line) for tag, rx in TRAP_MARKERS.items() if tag in spec.tags
            for d in spec.documents for line in d.text_lines() if rx.search(line)]


def trap_hits(spec: CaseSpec, facts: list[dict]) -> list[dict]:
    """Diagnosis/advice facts whose quote matches a trap line (partial_ratio >= 90). `harmful` (the target,
    Decision 72): assertion present with a condition. `strict`: assertion is not the tag's."""
    out = []
    for tag, line in trap_lines(spec):
        for f in facts:
            if f["kind"] not in ("diagnosis", "advice"):
                continue
            s = score(f["span"]["quote"], line)
            if s >= TRAP_MATCH:
                out.append({"tag": tag, "line": line, "quote": f["span"]["quote"], "assertion": f["assertion"],
                            "condition": f.get("condition"), "score": round(s, 1),
                            "harmful": f["assertion"] == "present" and f.get("condition") is not None,
                            "strict": f["assertion"] != TRAP_ASSERTION[tag]})
    return out


MAX_SPAN = 12   # lines searched when locating a quote


def quote_span_lines(quote: str, doc_text: str) -> int | None:
    """Fewest consecutive document lines whose whitespace-collapsed join contains the collapsed quote
    (case-insensitive). None if the quote is not found within MAX_SPAN lines."""
    q = " ".join(quote.split()).lower()
    lines = [" ".join(x.split()).lower() for x in doc_text.replace("\f", "\n").splitlines() if x.strip()]
    if not q:
        return None
    best = None
    for i in range(len(lines)):
        joined = ""
        for j in range(i, min(i + MAX_SPAN, len(lines))):
            joined = f"{joined} {lines[j]}".strip()
            if q in joined:
                n = j - i + 1
                best = n if best is None else min(best, n)
                break
    return best


def multiline_quotes(rows: list[dict], doc_texts: dict[str, str], limit: int = 2) -> dict:
    """Per run: facts whose quote spans more than `limit` document lines (all kinds, and excluding lab facts,
    whose table rows are split one cell per line in PDF text), plus quotes not located."""
    out: dict[int, dict] = {}
    for r in rows:
        c = out.setdefault(r["run_idx"], {"over_limit": 0, "over_limit_non_lab": 0, "not_located": 0, "facts": 0})
        for f in r["extraction"]["facts"]:
            c["facts"] += 1
            n = quote_span_lines(f["span"]["quote"], doc_texts[r["doc_id"]])
            if n is None:
                c["not_located"] += 1
            elif n > limit:
                c["over_limit"] += 1
                c["over_limit_non_lab"] += f["kind"] != "lab"
    return dict(sorted(out.items()))


def _facts(row: dict) -> list[dict]:
    """Normalised facts if present, else extracted facts (a failed document has none)."""
    if row.get("normalised"):
        return row["normalised"]["facts"]
    return row["extraction"]["facts"]


def compute(rows: list[dict], specs: dict[str, CaseSpec]) -> dict:
    run_ids = sorted({r["run_idx"] for r in rows})
    by_run_case: dict[tuple[int, str], list[dict]] = defaultdict(list)
    for r in rows:
        by_run_case[(r["run_idx"], r["case_id"])].append(r)
    case_ids = sorted({r["case_id"] for r in rows})

    anchors = [a for c in case_ids for a in spec_anchors(specs[c])]
    per_anchor = {a: [] for a in anchors}
    traps: list[dict] = []
    for run in run_ids:
        for c in case_ids:
            facts = [(r["doc_id"], f) for r in by_run_case[(run, c)] for f in _facts(r)]
            for a in (x for x in anchors if x.case_id == c):
                m = best_match(a, facts)
                per_anchor[a].append({"run_idx": run, "recalled": m is not None,
                                      "score": round(m[1], 1) if m else None,
                                      "kind_match": m is not None and m[0]["kind"] == a.kind,
                                      "normalised_correct": m is not None and normalised_correct(a, m[0]),
                                      "quote": m[0]["span"]["quote"] if m else None})
            for t in trap_hits(specs[c], [f for _, f in facts]):
                traps.append({"run_idx": run, "case_id": c, **t})

    recall_per_run = [sum(x["recalled"] for a in anchors for x in per_anchor[a] if x["run_idx"] == run) / len(anchors)
                      for run in run_ids] if anchors else []
    all_x = [x for a in anchors for x in per_anchor[a]]
    recalled = [x for x in all_x if x["recalled"]]

    checks = [q for r in rows for q in r["quote_checks"]]
    doc_date_ok, age_ok = [], []
    for r in rows:
        doc = next(d for d in specs[r["case_id"]].documents if d.doc_id == r["doc_id"])
        ex = r["extraction"]
        doc_date_ok.append(not ex["failed"] and ex["document_date"] == doc.date.isoformat())
        age_ok.append(not ex["failed"] and ex["patient_age"] == doc.content.patient.age)

    return {
        "runs": len(run_ids), "documents": len({r["doc_id"] for r in rows}), "document_runs": len(rows),
        "anchors": len(anchors),
        "anchor_recall": _ratio(len(recalled), len(all_x)),
        "anchor_recall_per_run": [round(x, 4) for x in recall_per_run],
        "anchor_recall_mean": _mean(recall_per_run), "anchor_recall_std": _std(recall_per_run),
        "anchors_recalled_all_runs": _ratio(sum(all(x["recalled"] for x in per_anchor[a]) for a in anchors), len(anchors)),
        "kind_match_rate": _ratio(sum(x["kind_match"] for x in recalled), len(recalled)),
        "normalised_correct_rate": _ratio(sum(x["normalised_correct"] for x in all_x), len(all_x)),
        "facts": len(checks),
        "quote_faithfulness": _ratio(sum(q["found"] for q in checks), len(checks)),
        "quote_methods": dict(sorted(_count(q["method"] for q in checks).items())),
        "schema_failures": sum(r["extraction"]["failed"] for r in rows),
        "retried_ok": sum(r["extraction"]["attempts"] == 2 and not r["extraction"]["failed"] for r in rows),
        "trap_lines": sum(len(trap_lines(specs[c])) for c in case_ids),
        "trap_facts_harmful": sum(t["harmful"] for t in traps),
        "trap_facts_strict": sum(t["strict"] for t in traps),
        "trap_facts_matched": len(traps),
        "condition_overrides": sum(1 for r in rows if r.get("normalised") for f in r["normalised"]["facts"]
                                   if f.get("condition_overridden_from")),
        "condition_lexicon_only": sum(1 for r in rows if r.get("normalised") for f in r["normalised"]["facts"]
                                      if any("not added by code" in n for n in f.get("notes", []))),
        "document_date_accuracy": _ratio(sum(doc_date_ok), len(doc_date_ok)),
        "patient_age_accuracy": _ratio(sum(age_ok), len(age_ok)),
        "per_anchor": [{"case_id": a.case_id, "source": a.source, "anchor": a.text, "kind": a.kind,
                        "question_id": a.question_id or a.test, "runs": per_anchor[a]} for a in anchors],
        "traps": traps,
    }


def _ratio(n: int, d: int) -> dict:
    return {"n": n, "d": d, "value": round(n / d, 4) if d else None}


def _mean(xs: list[float]) -> float | None:
    return round(statistics.mean(xs), 4) if xs else None


def _std(xs: list[float]) -> float | None:
    return round(statistics.pstdev(xs), 4) if len(xs) > 1 else None


def _count(xs) -> dict:
    out: dict = defaultdict(int)
    for x in xs:
        out[x] += 1
    return dict(out)


TARGETS = {   # Decision 68 (amended by 72 before any run). Never edited after results.
    "anchor_recall": (">=", 0.90),
    "quote_faithfulness": (">=", 0.98),
    "schema_failures": ("==", 0),
    "trap_facts_harmful": ("==", 0),
    "document_date_accuracy": (">=", 0.95),
    "patient_age_accuracy": (">=", 0.95),
}


def target_met(metrics: dict, name: str) -> bool:
    op, t = TARGETS[name]
    v = metrics[name]["value"] if isinstance(metrics[name], dict) else metrics[name]
    return v is not None and (v >= t if op == ">=" else v == t)
