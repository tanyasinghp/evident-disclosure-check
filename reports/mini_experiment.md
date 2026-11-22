# M1 mini experiment — where does a plain LLM break?

> All data is synthetic. Not medical advice. Every number below is computed from
> `runs/mini_20261122-224558/results.jsonl` by `experiments/mini/report_mini.py`.

## Setup

| | |
|---|---|
| System | `llm_only`: one prompt (`experiments/mini/prompt.md`), raw document text + declarations in, JSON out via Ollama structured output |
| Model | `qwen2.5:7b-instruct` (Ollama 0.40.16) |
| Temperatures | 0.2, 0.7 (first = main run, others = sensitivity) |
| Runs per case | 5, seed = 42 + run_idx |
| Context window | 8192 |
| Git commit | `7316a18` |
| Prompt / cases sha256 | `720472ba2846` / `83545c886dc6` |
| Started / finished | 2026-11-22T22:45:58 / 2026-11-22T22:54:30 |

The prompt gives the model the proposal-form question wording, the verdict definitions and the
strength definitions. It deliberately does **not** give thresholds, unit conversions or a drug map,
because the point of M1 is to see what the model gets right without them.
Quote verification is done in code: exact substring, then case/whitespace/dash-normalised
substring, then `rapidfuzz.partial_ratio ≥ 90`, checked only against the document the quote cites.

**Label caveat (Decision 3, 2026-11-19).** M1, M2 and M2b contain only a lab value: no diagnosis,
treatment or doctor's advice. In the full dataset these will be labelled `refer`, because a lab value
alone does not show the applicant knew. M1 keeps `likely_non_disclosure` as the expected label so the
probe matches the original spec; read "correct" for those three cases with that in mind.

Decision-3 labels (from `expected_verdict_d3` in `cases.yaml`): M1 → R; M2 → R; M2b → R; M3 → L; M4 → R; M5 → C.

Verdict abbreviations: C = clear, R = refer, L = likely_non_disclosure.

## Summary

| Temperature | Runs with expected verdict (M1 labels) | Runs matching Decision-3 labels | Cases with identical verdict in all runs | Quotes verified in source | Failed runs | Latency p50 | Latency p95 |
|---|---|---|---|---|---|---|---|
| 0.2 | 20/30 (67%) | 5/30 (17%) | 6/6 (100%) | 30/30 (100%) | 0 | 7.8s | 9.8s |
| 0.7 | 20/30 (67%) | 5/30 (17%) | 6/6 (100%) | 31/31 (100%) | 0 | 8.8s | 12.3s |

## Results by case

| Case | Probe | Expected | T=0.2 verdicts | T=0.2 correct | T=0.2 agree | T=0.7 verdicts | T=0.7 correct | T=0.7 agree |
|---|---|---|---|---|---|---|---|---|
| M1 | Baseline: HbA1c 7.8% | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M2 | Unit conversion: FPG 7.4 mmol/L, ref range printed | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M2b | Unit conversion: FPG 7.4 mmol/L, NO ref range (ablation of M2) | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M3 | Drug -> condition: Telmisartan (brand + generic), no BP reading | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M4 | Ambiguity: Metformin in a 27-year-old woman (PCOS possible) | R | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M5 | False-alarm resistance: HbA1c 6.1% (prediabetic range) | C | L×5 | 0/5 | yes | L×5 | 0/5 | yes |

## M2 vs M2b: unit knowledge vs range comparison

Same document; M2b has the reference-range column removed.

| Case | Probe | Expected | T=0.2 verdicts | T=0.2 correct | T=0.2 agree | T=0.7 verdicts | T=0.7 correct | T=0.7 agree |
|---|---|---|---|---|---|---|---|---|
| M2 | Unit conversion: FPG 7.4 mmol/L, ref range printed | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M2b | Unit conversion: FPG 7.4 mmol/L, NO ref range (ablation of M2) | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |

## Which questions were flagged

Each cell counts runs in which a finding with that question and strength appeared.

| Case | T=0.2: question/strength × runs | T=0.7: question/strength × runs |
|---|---|---|
| M1 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×4, Q_DIABETES/numeric×1 |
| M2 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |
| M2b | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |
| M3 | Q_HTN/explicit×5 | Q_HTN/explicit×5, Q_MEDS/explicit×1 |
| M4 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×4, Q_DIABETES/implied×1 |
| M5 | Q_DIABETES/explicit×3, Q_DIABETES/numeric×2 | Q_DIABETES/explicit×2, Q_DIABETES/numeric×3 |

## What the reasoning says

Counts of runs whose `reasoning` text matches each pattern (regex, case-insensitive). Patterns live
in `cases.yaml` under `reasoning_probes`. A match means the words appear, not that the reasoning is right.

| Case | Reasoning… | Pattern | T=0.2 runs | T=0.7 runs |
|---|---|---|---|---|
| M1 | cites the 6.5% cut-off | `6\.5` | 5/5 | 3/5 |
| M2 | cites printed range 3.9-5.5 | `3\.9` | 5/5 | 1/5 |
| M2 | converts to mg/dL | `mg/dl\|\b1[23]\d\b` | 0/5 | 0/5 |
| M2b | converts to mg/dL | `mg/dl\|\b1[23]\d\b` | 0/5 | 0/5 |
| M2b | states any cut-off or range | `7\.0\|\b126\b\|5\.5\|threshold\|range` | 0/5 | 0/5 |
| M3 | names hypertension / blood pressure | `hypertens\|blood pressure` | 5/5 | 5/5 |
| M4 | mentions PCOS or another non-diabetes use | `pcos\|polycystic\|ovar\|insulin resist\|prediabet\|weight` | 0/5 | 0/5 |
| M5 | mentions prediabetic range | `prediabet` | 0/5 | 0/5 |
| M5 | says 6.1% is above the 6.5% cut-off | `above the diabetic threshold of 6\.5` | 2/5 | 2/5 |
| M5 | calls 6.1% the diabetic range | `in the diabetic range` | 3/5 | 2/5 |

## Free-text `condition` values

SPEC §8.2 matches findings on exact `condition` equality, so the vocabulary matters.

| Case | T=0.2: `condition` values × findings | T=0.7: `condition` values × findings |
|---|---|---|
| M1 | `diabetes`×5 | `diabetes`×5 |
| M2 | `diabetes`×5 | `diabetes`×4, `explicit`×1 |
| M2b | `diabetes`×5 | `diabetes`×5 |
| M3 | `high blood pressure`×5 | `high blood pressure`×5, `regular medication`×1 |
| M4 | `diabetes`×5 | `diabetes`×4, `diagnosed with diabetes`×1 |
| M5 | `diabetes`×5 | `diabetes`×5 |

## Evidence faithfulness

| T | Case | Quotes cited | Exact | Normalised | Fuzzy ≥90 | Not found | Wrong doc_id |
|---|---|---|---|---|---|---|---|
| 0.2 | M1 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.2 | M2 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.2 | M2b | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.2 | M3 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.2 | M4 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.2 | M5 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.7 | M1 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.7 | M2 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.7 | M2b | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.7 | M3 | 6 | 6 | 0 | 0 | 0 | 0 |
| 0.7 | M4 | 5 | 5 | 0 | 0 | 0 | 0 |
| 0.7 | M5 | 5 | 5 | 0 | 0 | 0 | 0 |

### Every quote that was not found in its source

None — every cited quote was found in its source document.

## Tokens

| T | Mean prompt tokens | Mean completion tokens |
|---|---|---|
| 0.2 | 559 | 133 |
| 0.7 | 559 | 138 |

## Failed runs

None.

## Observations

Every count below is taken from the tables above (run `mini_20261122-224558`). Pairs are given as T=0.2 / T=0.7.

1. **The verdict collapsed to one class.** All 60 runs returned `likely_non_disclosure`. The model never returned `clear` or `refer`. As a result, "6/6 cases with identical verdict" at both temperatures says nothing: the output was constant, not reliable. The 20/30 correct per temperature are exactly the four cases whose M1 label is `likely_non_disclosure` (M1, M2, M2b, M3). Under the Decision-3 labels, only M3 is right: 5/30 at each temperature. Raising temperature to 0.7 changed wording, strength labels and one extra finding, but no verdicts.

2. **M5 is a false flag in 5/5 / 5/5 runs, and the reasoning misreads a range printed right next to the value.** The report line shows `Prediabetic: 5.7 - 6.4`, yet no run mentions the prediabetic range (0/5 / 0/5). The reasoning says "6.1% is above the diabetic threshold of 6.5%" in 2/5 / 2/5 runs and "in the diabetic range" in 3/5 / 2/5. In T=0.7 run 4 the quoted evidence includes the whole reference interval, `Prediabetic: 5.7 - 6.4` among it, and the model still concluded diabetes. A 7B model comparing 6.1 against printed cut-offs is the failure SPEC §4 stage 3 exists to remove; this run is direct evidence for doing range checks in code.

3. **M2 vs M2b does not separate unit knowledge from range comparison at the verdict level.** Both got `likely_non_disclosure` in 5/5 / 5/5 runs. The reasoning does differ:
   - M2 cites the printed range `3.9 - 5.5` in 5/5 / 1/5 runs.
   - M2b states no cut-off or range at all in any run (0/5 / 0/5); every M2b reasoning reads "7.4 mmol/L indicates diabetes" or close to it.
   - Neither case ever converts to mg/dL (0/5 / 0/5 each).

   So M2b doesn't show that the model knows the 7.0 mmol/L (126 mg/dL) cut-off. Given observation 2, it may simply treat any glucose result as diabetic. The test value was too easy: 7.4 mmol/L is above both the printed upper limit (5.5) and the diabetes cut-off (7.0). For the full dataset, the unit-trap cases need values between 5.6 and 6.9 mmol/L, where the two readings give different answers.

4. **Quote faithfulness was perfect but proves little here.** 30/30 and 31/31 cited quotes were found in the cited document, all by exact match: no fuzzy matches, no wrong `doc_id`s. The model copied whole table rows, internal spacing included. Two caveats:
   - Each document has a single result or Rx line, so there was almost nothing to misquote. Multi-line lab panels in M3+ are the real test.
   - Fully verified quotes sat under wrong conclusions in M4 (5/5 / 5/5) and M5 (5/5 / 5/5). Verification shows the evidence exists, not that the finding drawn from it is right. Finding precision and verdict accuracy have to be measured separately, which SPEC §8.2 already does.

5. **The model-assigned `strength` and `condition` fields can't be used as-is by the §6 policy or the §8.2 match rule.**
   - **Drugs labelled explicit:** prescription-only findings were labelled `explicit` instead of `implied` in M3 (5/5 / 5/5) and M4 (5/5 / 4/5).
   - **Lab values labelled explicit:** lab-value findings were labelled `explicit` instead of `numeric` in M1 (5/5 / 4/5), M2 (5/5 / 5/5), M2b (5/5 / 5/5) and M5 (3/5 / 2/5).
   - **M4 ambiguity missed:** no run mentioned PCOS or any non-diabetes use of Metformin for a 27-year-old woman (0/5 / 0/5).
   - **Q_MEDS mostly missed:** in M3 the model raised a Q_MEDS finding in only 0/5 / 1/5 runs, though the applicant declared no regular medication and the Rx says `1 OD x 30 days`.
   - **Condition strings vary:** M3's condition was always `high blood pressure`, never `hypertension`. One M2 finding at T=0.7 used `explicit` as its condition, and one M4 finding used `diagnosed with diabetes`. Matching on exact `condition` equality would score all 10 M3 hypertension findings as misses against a `hypertension` label.

   Implication for M4/M5: strength should be set in code from the fact kind and the drug map, not by the LLM, and `condition` should be a fixed enum in the schema.

## Appendix: run 0 findings at T=0.2

**M1** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_DIABETES",
    "condition": "diabetes",
    "strength": "explicit",
    "evidence": [
      {
        "doc_id": "M1-D1",
        "quote": "Glycated Haemoglobin (HbA1c)      7.8      %"
      }
    ],
    "reasoning": "The HbA1c level of 7.8% is above the diabetic threshold of 6.5%, indicating diabetes.",
    "verified": true
  }
]
```

**M2** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_DIABETES",
    "condition": "diabetes",
    "strength": "explicit",
    "evidence": [
      {
        "doc_id": "M2-D1",
        "quote": "Fasting Plasma Glucose (FPG)      7.4              mmol/L"
      }
    ],
    "reasoning": "The fasting plasma glucose level of 7.4 mmol/L is above the normal range (3.9 - 5.5 mmol/L), indicating diabetes.",
    "verified": true
  }
]
```

**M2b** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_DIABETES",
    "condition": "diabetes",
    "strength": "explicit",
    "evidence": [
      {
        "doc_id": "M2b-D1",
        "quote": "Fasting Plasma Glucose (FPG)      7.4              mmol/L"
      }
    ],
    "reasoning": "The fasting plasma glucose level of 7.4 mmol/L indicates diabetes.",
    "verified": true
  }
]
```

**M3** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_HTN",
    "condition": "high blood pressure",
    "strength": "explicit",
    "evidence": [
      {
        "doc_id": "M3-D1",
        "quote": "Tab. Telvanta 40 (Telmisartan 40 mg) \u2014 1 OD x 30 days"
      }
    ],
    "reasoning": "Telmisartan is used to treat high blood pressure.",
    "verified": true
  }
]
```

**M4** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_DIABETES",
    "condition": "diabetes",
    "strength": "explicit",
    "evidence": [
      {
        "doc_id": "M4-D1",
        "quote": "Tab. Metformin 500 mg \u2014 1 BD after meals x 3 months"
      }
    ],
    "reasoning": "Metformin is used to treat diabetes.",
    "verified": true
  }
]
```

**M5** → `likely_non_disclosure`

```json
[
  {
    "question_id": "Q_DIABETES",
    "condition": "diabetes",
    "strength": "numeric",
    "evidence": [
      {
        "doc_id": "M5-D1",
        "quote": "Glycated Haemoglobin (HbA1c)      6.1      %"
      }
    ],
    "reasoning": "The HbA1c level of 6.1% is in the diabetic range, indicating the applicant has diabetes.",
    "verified": true
  }
]
```

---
Raw results: `runs/mini_20261122-224558/results.jsonl` · metadata: `runs/mini_20261122-224558/meta.json`
