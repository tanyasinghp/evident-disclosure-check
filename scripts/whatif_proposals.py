"""What-if replays for the proposed changes in reports/failure_analysis.md (section 4).

Read-only. For each hybrid case-run in the saved evaluation runs, apply one proposed rule to the saved
trace and findings, recompute the verdict with the frozen policy (`evident.decide.policy_verdict`), and
print every case-run whose verdict would change, with the expected label, and every case-run whose
active findings change while the verdict stays the same ("evidence only"). Nothing is written to disk and
no system file is changed. These are what-ifs, not evaluation results: a real fix would change the
pipeline upstream of the saved findings, and would need a new held-out set to be measured.

Proposals replayed:
  1. unresolved  A known lab test whose value is flagged (H/L) or whose unit can't be converted, on a
                 question answered "no", becomes a numeric finding (so it caps at refer).
  2. undated     Findings whose evidence comes from an undated document, on a question and strength that
                 has a stale window, are marked stale.
  3. untag       A diagnosis finding whose quote names no proposal-form condition in the lexicon (or only
                 an `other` term) is removed.

Usage: python scripts/whatif_proposals.py [RUN_DIR ...]   (default: the committed test and oot runs)
All data is synthetic. Not medical advice.
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

from evident.config import REPO_ROOT
from evident.decide import policy_verdict
from evident.knowledge import Knowledge, load_knowledge
from evident.models import CONDITION_FOR_QUESTION, Finding, SourceSpan
from evident.normalise import lexicon_conditions

DEFAULT_RUNS = ["runs/eval_test_20261208-112206", "runs/eval_oot_20261208-131943"]
UNIT_PROBLEM = ("not convertible", "is not ")      # normalise notes for a unit it could not use
FLAG = re.compile(r"(?<![A-Za-z])\*?[HL](?![A-Za-z])|\d[HL]\b")


def load_case(case_id: str) -> dict:
    return yaml.safe_load((REPO_ROOT / "data" / "specs" / f"{case_id}.yaml").read_text())


def answered_no(spec: dict) -> set[str]:
    return {d["question_id"] for d in spec["declarations"] if d["answer"] == "no"}


def unresolved_findings(rec: dict, spec: dict, k: Knowledge) -> list[Finding]:
    """Proposal 1: flagged or unconvertible values for known tests, as numeric findings."""
    out = []
    for doc in rec["trace"]["normalised"]:
        for f in doc["facts"]:
            if f["kind"] != "lab" or f["status"] != "unknown" or f["canonical_name"] not in k.lab_tests:
                continue
            notes = " ".join(f["notes"])
            flagged = bool(FLAG.search(f.get("value_text") or ""))
            if not (flagged or any(p in notes for p in UNIT_PROBLEM)):
                continue
            q = k.lab_tests[f["canonical_name"]].question
            if q not in answered_no(spec):
                continue
            out.append(Finding(question_id=q, condition=CONDITION_FOR_QUESTION[q], strength="numeric",
                               evidence=[SourceSpan(**f["span"])], reasoning="what-if: unresolved value",
                               verified=True))
    return out


def proposal_unresolved(rec: dict, spec: dict, findings: list[Finding], k: Knowledge) -> list[Finding]:
    return findings + unresolved_findings(rec, spec, k)


def proposal_undated(rec: dict, spec: dict, findings: list[Finding], k: Knowledge) -> list[Finding]:
    """Proposal 2: evidence from an undated document is stale where the question has a stale window."""
    undated = {d["doc_id"] for d in rec["trace"]["normalised"] if d["document_date"] is None}
    out = []
    for f in findings:
        if f.question_id != "Q_MEDS" and any(e.doc_id in undated for e in f.evidence):
            w = getattr(k.questions[f.question_id].lookback, f.strength)
            if w.window_days is not None and w.outside == "stale":
                f = f.model_copy(update={"stale": True})
        out.append(f)
    return out


def proposal_untag(rec: dict, spec: dict, findings: list[Finding], k: Knowledge) -> list[Finding]:
    """Proposal 3: drop diagnosis findings whose quote names no form condition in the lexicon."""
    untagged = {(f["span"]["doc_id"], f["span"]["quote"], f["condition"])
                for d in rec["trace"]["normalised"] for f in d["facts"]
                if f["kind"] == "diagnosis" and not lexicon_conditions(f["span"]["quote"], k)}
    return [f for f in findings
            if not (f.dropped_reason is None and f.strength == "explicit" and f.question_id != "Q_MEDS"
                    and any((e.doc_id, e.quote, f.condition) in untagged for e in f.evidence))]


PROPOSALS = {"1 unresolved": proposal_unresolved, "2 undated": proposal_undated, "3 untag": proposal_untag}


def active_keys(findings: list[Finding]) -> list[tuple]:
    return sorted((f.question_id, f.strength, f.stale, tuple(e.quote for e in f.evidence))
                  for f in findings if f.dropped_reason is None)


def replay(run_dir: Path, k: Knowledge) -> dict[str, dict[str, list[str]]]:
    """{proposal: {case_id: [one line per changed case-run]}}: a verdict change, or evidence only."""
    changes: dict[str, dict[str, list[str]]] = {p: defaultdict(list) for p in PROPOSALS}
    for path in sorted((run_dir / "hybrid").glob("run_*.jsonl")):
        for line in path.read_text().splitlines():
            rec = json.loads(line)
            spec = load_case(rec["case_id"])
            expected = spec["expected"]["verdict"]
            findings = [Finding(**f) for f in rec["result"]["findings"]]
            old = rec["result"]["verdict"]
            for name, apply in PROPOSALS.items():
                after = apply(rec, spec, findings, k)
                new, _ = policy_verdict(after)
                if new != old:
                    mark = "OK" if new == expected else f"WRONG, expected {expected}"
                    changes[name][rec["case_id"]].append(f"run {rec['run_idx']}: {old} -> {new} ({mark})")
                elif active_keys(after) != active_keys(findings):
                    changes[name][rec["case_id"]].append(f"run {rec['run_idx']}: evidence only, verdict {old}")
    return changes


def main() -> None:
    k = load_knowledge()
    for run in sys.argv[1:] or DEFAULT_RUNS:
        print(f"== {run} (hybrid; verdicts that would change)")
        for name, cases in replay(REPO_ROOT / run, k).items():
            n = sum(len(v) for v in cases.values())
            print(f"  proposal {name}: {n} case-runs change (verdict or evidence)")
            for case_id, lines in sorted(cases.items()):
                for ln in lines:
                    print(f"    {case_id} {ln}")


if __name__ == "__main__":
    main()
