"""Case-level metrics (SPEC §8.2). Evaluation side: reads specs (labels) and saved CaseResults.

Rows: one CaseResult per (system, run_idx, case). Findings are collapsed to one per question before
matching (compare.collapse, the same function for every system); decide is never re-run here.
All data is synthetic. Not medical advice.
"""

import math
import statistics
from collections import defaultdict

from rapidfuzz import fuzz

from evident.compare import collapse, strength_rank
from evident.models import CaseResult, Finding
from evident.specs import CaseSpec, ExpectedFinding
from evident.verify import _normalise

MATCH = 80.0   # §8.2 finding match rule
# Decision 86: "tier" (default from M6) — the expected anchor is matched if ANY active finding in the top
# strength tier for its question scores >= 80; precision still counts one predicted finding per question.
# "collapsed" — the M5 rule: only the single finding collapse keeps is compared with the anchor.
MATCH_RULES = ("tier", "collapsed")
VERDICTS = ["clear", "refer", "likely_non_disclosure"]


def match_score(p: Finding, e: ExpectedFinding) -> float:
    """Best partial_ratio between any of the predicted spans and the expected anchor (0 if question differs)."""
    if p.question_id != e.question_id or p.condition != e.condition or not p.evidence:
        return 0.0
    return max(fuzz.partial_ratio(_normalise(s.quote), _normalise(e.anchor_text)) for s in p.evidence)


def match(predicted: list[Finding], expected: list[ExpectedFinding],
          groups: list[list[Finding]] | None = None) -> list[tuple[int, int, float]]:
    """Greedy one-to-one by score; pairs (pred_idx, exp_idx, score) with score >= 80. With `groups`, predicted
    finding i scores as the best of groups[i] (its question's top-tier findings; Decision 86)."""
    groups = groups or [[p] for p in predicted]
    pairs = sorted(((max(match_score(g, e) for g in groups[i]), i, j)
                    for i in range(len(predicted)) for j, e in enumerate(expected)), reverse=True)
    used_p, used_e, out = set(), set(), []
    for s, i, j in pairs:
        if s < MATCH or i in used_p or j in used_e:
            continue
        used_p.add(i)
        used_e.add(j)
        out.append((i, j, s))
    return out


def top_tier(kept: Finding, findings: list[Finding]) -> list[Finding]:
    """Active findings for the kept finding's question in the same strength tier (kept first)."""
    same = [f for f in findings if f.dropped_reason is None and f.question_id == kept.question_id
            and strength_rank(f) == strength_rank(kept) and f is not kept]
    return [kept, *same]


def case_findings(r: CaseResult, spec: CaseSpec, doc_texts: dict[str, str], rule: str = "tier") -> dict:
    if rule not in MATCH_RULES:
        raise ValueError(f"unknown match rule {rule!r}")
    kept, n_collapsed = collapse(r.findings, doc_texts)
    groups = [top_tier(p, r.findings) for p in kept] if rule == "tier" else None
    pairs = match(kept, spec.expected.findings, groups)
    mp, me = {i for i, _, _ in pairs}, {j for _, j, _ in pairs}
    return {"predicted": len(kept), "expected": len(spec.expected.findings), "matched": len(pairs),
            "collapsed_away": n_collapsed,
            "missed": [f"{e.question_id} {e.strength}: {e.anchor_text}" for j, e in enumerate(spec.expected.findings)
                       if j not in me],
            "extra": [f"{p.question_id} {p.strength}{' stale' if p.stale else ''}: {p.evidence[0].quote if p.evidence else ''}"
                      for i, p in enumerate(kept) if i not in mp]}


def span_counts(r: CaseResult) -> tuple[int, int]:
    """(verified spans, all spans) over every finding, dropped or not: measured before verify drops."""
    spans = [ok for f in r.findings for ok in (f.span_verified or [False] * len(f.evidence))]
    return sum(spans), len(spans)


def compute(results: list[CaseResult], specs: dict[str, CaseSpec], doc_texts: dict[str, str],
            rule: str = "tier") -> dict:
    runs = sorted({r.run_idx for r in results})
    cases = sorted({r.case_id for r in results})
    by_case: dict[str, list[CaseResult]] = defaultdict(list)
    for r in sorted(results, key=lambda x: x.run_idx):
        by_case[r.case_id].append(r)
    exp = {c: specs[c].expected.verdict for c in cases}

    acc_per_run = [_frac(sum(r.verdict == exp[r.case_id] for r in results if r.run_idx == k),
                         sum(1 for r in results if r.run_idx == k)) for k in runs]
    confusion = {e: {p: 0 for p in VERDICTS} for e in VERDICTS}
    for r in results:
        confusion[exp[r.case_id]][r.verdict] += 1

    fx = {(r.run_idx, r.case_id): case_findings(r, specs[r.case_id], doc_texts, rule) for r in results}
    spans_ok = sum(span_counts(r)[0] for r in results)
    spans_all = sum(span_counts(r)[1] for r in results)
    all_f = [f for r in results for f in r.findings]
    latencies = sorted(r.latency_ms for r in results)
    toks = [r.prompt_tokens + r.completion_tokens for r in results
            if r.prompt_tokens is not None and r.completion_tokens is not None]

    likely_runs = [r for r in results if exp[r.case_id] == "likely_non_disclosure"]
    clear_runs = [r for r in results if exp[r.case_id] == "clear"]
    return {
        "match_rule": rule, "runs": len(runs), "cases": len(cases), "case_runs": len(results),
        "verdict_accuracy": _ratio(sum(r.verdict == exp[r.case_id] for r in results), len(results)),
        "verdict_accuracy_per_run": acc_per_run,
        "verdict_accuracy_mean": _mean(acc_per_run), "verdict_accuracy_std": _std(acc_per_run),
        "confusion": confusion,
        "dangerous_misses": _ratio(sum(r.verdict == "clear" for r in likely_runs), len(likely_runs)),
        "false_flags": _ratio(sum(r.verdict == "likely_non_disclosure" for r in clear_runs), len(clear_runs)),
        "refer_rate": _ratio(sum(r.verdict == "refer" for r in results), len(results)),
        "consistency_across_seeds": _ratio(sum(len({r.verdict for r in rs}) == 1 for rs in by_case.values()), len(cases)),
        "finding_recall": _ratio(sum(x["matched"] for x in fx.values()), sum(x["expected"] for x in fx.values())),
        "finding_precision": _ratio(sum(x["matched"] for x in fx.values()), sum(x["predicted"] for x in fx.values())),
        "collapsed_away": sum(x["collapsed_away"] for x in fx.values()),
        "evidence_faithfulness": _ratio(spans_ok, spans_all),
        "dropped": dict(sorted(_count(f.dropped_reason for f in all_f if f.dropped_reason).items())),
        "unverified_with_a_passing_span": sum(f.dropped_reason == "unverified" and any(f.span_verified) for f in all_f),
        "case_runs_with_failures": sum(bool(r.failed_documents) for r in results),
        "failed_documents": sum(len(r.failed_documents) for r in results),
        "unreadable_case_runs": sum(bool(r.unreadable_documents) for r in results),
        "latency_ms_p50": _pct(latencies, 50), "latency_ms_p95": _pct(latencies, 95),
        "tokens_mean": round(statistics.mean(toks), 1) if toks else None,
        "per_case": [{"case_id": c, "expected": exp[c], "bucket": specs[c].bucket, "tags": specs[c].tags,
                      "verdicts": [r.verdict for r in by_case[c]],
                      "reasons": [r.verdict_reason for r in by_case[c]],
                      "risk_notes": [r.risk_notes for r in by_case[c]],
                      "expected_risk_notes": [n.test for n in specs[c].expected.risk_notes],
                      "failed_documents": [r.failed_documents for r in by_case[c]],
                      "findings": [fx[(r.run_idx, c)] for r in by_case[c]]} for c in cases],
        "slices": slices(results, specs, exp),
    }


def slices(results: list[CaseResult], specs: dict[str, CaseSpec], exp: dict[str, str]) -> dict:
    """Verdict accuracy per bucket and per tag (§8.3), pooled over runs."""
    out: dict[str, dict] = {"bucket": defaultdict(lambda: [0, 0]), "tag": defaultdict(lambda: [0, 0])}
    for r in results:
        s = specs[r.case_id]
        ok = r.verdict == exp[r.case_id]
        for dim, keys in (("bucket", [s.bucket]), ("tag", s.tags)):
            for key in keys:
                out[dim][key][0] += ok
                out[dim][key][1] += 1
    return {dim: {k: _ratio(n, d) for k, (n, d) in sorted(v.items())} for dim, v in out.items()}


def _ratio(n: int, d: int) -> dict:
    return {"n": n, "d": d, "value": round(n / d, 4) if d else None}


def _frac(n: int, d: int) -> float:
    return round(n / d, 4) if d else 0.0


def _mean(xs: list[float]) -> float | None:
    return round(statistics.mean(xs), 4) if xs else None


def _std(xs: list[float]) -> float | None:
    return round(statistics.pstdev(xs), 4) if len(xs) > 1 else None


def _pct(xs: list[int], p: int) -> int | None:
    if not xs:
        return None
    return xs[max(0, math.ceil(p / 100 * len(xs)) - 1)]   # nearest-rank


def _count(xs) -> dict:
    out: dict = defaultdict(int)
    for x in xs:
        out[x] += 1
    return dict(out)


# Decision 80 (logged before the first M5 dev replay). Hybrid only; baselines have no targets.
TARGETS = {
    "verdict_accuracy_mean": (">=", 0.87),
    "dangerous_misses": ("==", 0),
    "false_flags": ("==", 0),
    "consistency_across_seeds": (">=", round(14 / 15, 4)),
    "finding_recall": (">=", 0.85),
    "evidence_faithfulness": (">=", 0.98),
}


def target_value(metrics: dict, name: str):
    v = metrics[name]
    if isinstance(v, dict):
        return v["n"] if TARGETS[name][0] == "==" else v["value"]
    return v


def target_met(metrics: dict, name: str) -> bool:
    op, t = TARGETS[name]
    v = target_value(metrics, name)
    return v is not None and (v >= t if op == ">=" else v == t)
