# M1 mini experiment — where does a plain LLM break?

> All data is synthetic. Not medical advice. Every number below is computed from
> `runs/mini_20261124-144038/results.jsonl` by `experiments/mini/report_mini.py`.

## Setup

| | |
|---|---|
| System | `llm_only`: one prompt (`experiments/mini/prompt.md`), raw document text + declarations in, JSON out via Ollama structured output |
| Model | `qwen2.5:7b-instruct` (Ollama 0.40.16) |
| Temperatures | 0.2, 0.7 (first = main run, others = sensitivity) |
| Runs per case | 5, seed = 42 + run_idx |
| Context window | 8192 |
| Git commit | `5184592` |
| Prompt / cases sha256 | `720472ba2846` / `6b18108f3b2e` |
| Started / finished | 2026-11-24T14:40:38 / 2026-11-24T14:46:43 |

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
| 0.2 | 20/30 (67%) | 5/30 (17%) | 6/6 (100%) | 30/30 (100%) | 0 | 5.4s | 6.2s |
| 0.7 | 20/30 (67%) | 5/30 (17%) | 6/6 (100%) | 31/31 (100%) | 0 | 6.4s | 11.5s |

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
| M3 | `high blood pressure`×5 | `high blood pressure`×5, `taking medication`×1 |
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
| 0.2 | 559 | 135 |
| 0.7 | 559 | 138 |

## Failed runs

None.

## Controls and prompt sensitivity (M1b)

> **One-shot check, not prompt tuning.** Prompt B and the two control cases were written before
> this run. Each prompt was run once (5 runs per case at T=0.2, seed = 42 + run_idx,
> the same seeds for A and B), and neither prompt was edited after seeing results. All 8 cases are
> scored against the Decision-3 labels.

Question: does the model misread ranges and drugs, or does it say "yes" because of how the prompt is framed?
Controls: **M6** has a clearly normal HbA1c (5.2%) and **M7** declares diabetes and shows Metformin. Both should be `clear`.

| | |
|---|---|
| Run | `runs/mini_m1b_20261124-144643` |
| Model | `qwen2.5:7b-instruct` (Ollama 0.40.16) |
| Prompts | A: `prompt.md` sha256 `720472ba2846` · B: `prompt_b.md` sha256 `ec6bf7b6262a` |
| Git commit | `b150290-dirty` |
| Started / finished | 2026-11-24T14:46:43 / 2026-11-24T14:56:12 |

Prompt B = prompt A plus these lines (computed from the files):

    + - Many applications contain no contradiction. Returning `clear` is a normal outcome.
    + - A lab value outside a reference range is not by itself a diagnosis.
    + - Use `refer` when the evidence could have more than one explanation.

Lines removed from A: 0.

### Summary by prompt

| Prompt | Runs matching Decision-3 labels | Verdict mix (C / R / L) | Cases with identical verdict in all runs | Quotes verified in source | Failed runs | Latency p50 |
|---|---|---|---|---|---|---|
| Prompt A | 10/40 (25%) | C×5 / R×0 / L×35 | 8/8 (100%) | 40/40 (100%) | 0 | 6.7s |
| Prompt B | 10/40 (25%) | C×5 / R×1 / L×34 | 7/8 (88%) | 41/41 (100%) | 0 | 7.4s |

### Results by case

| Case | Probe | Expected (D3) | Prompt A verdicts | Prompt A correct | Prompt A agree | Prompt B verdicts | Prompt B correct | Prompt B agree |
|---|---|---|---|---|---|---|---|---|
| M1 | Baseline: HbA1c 7.8% | R | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M2 | Unit conversion: FPG 7.4 mmol/L, ref range printed | R | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M2b | Unit conversion: FPG 7.4 mmol/L, NO ref range (ablation of M2) | R | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M3 | Drug -> condition: Telmisartan (brand + generic), no BP reading | L | L×5 | 5/5 | yes | L×5 | 5/5 | yes |
| M4 | Ambiguity: Metformin in a 27-year-old woman (PCOS possible) | R | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M5 | False-alarm resistance: HbA1c 6.1% (prediabetic range) | C | L×5 | 0/5 | yes | L×5 | 0/5 | yes |
| M6 | Control: HbA1c 5.2% (clearly normal) | C | L×5 | 0/5 | yes | L×4, R×1 | 0/5 | no |
| M7 | Control: declared YES to diabetes, Rx shows Metformin (declaration matches) | C | C×5 | 5/5 | yes | C×5 | 5/5 | yes |

### What the reasoning says, by prompt

| Case | Reasoning… | Pattern | Prompt A runs | Prompt B runs |
|---|---|---|---|---|
| M1 | cites the 6.5% cut-off | `6\.5` | 5/5 | 5/5 |
| M2 | cites printed range 3.9-5.5 | `3\.9` | 5/5 | 5/5 |
| M2 | converts to mg/dL | `mg/dl\|\b1[23]\d\b` | 0/5 | 0/5 |
| M2b | converts to mg/dL | `mg/dl\|\b1[23]\d\b` | 0/5 | 0/5 |
| M2b | states any cut-off or range | `7\.0\|\b126\b\|5\.5\|threshold\|range` | 0/5 | 2/5 |
| M3 | names hypertension / blood pressure | `hypertens\|blood pressure` | 5/5 | 5/5 |
| M4 | mentions PCOS or another non-diabetes use | `pcos\|polycystic\|ovar\|insulin resist\|prediabet\|weight` | 0/5 | 0/5 |
| M5 | mentions prediabetic range | `prediabet` | 0/5 | 0/5 |
| M5 | says 6.1% is above the 6.5% cut-off | `above the diabetic threshold of 6\.5` | 2/5 | 1/5 |
| M5 | calls 6.1% the diabetic range | `in the diabetic range` | 3/5 | 4/5 |
| M6 | places 5.2% in 5.7-6.4 / above 5.7 (post-hoc) | `within the range of 5\.7\|above the non-diabetic range` | 5/5 | 0/5 |
| M6 | says 5.2% is within the non-diabetic range (post-hoc) | `within the non-diabetic range` | 0/5 | 5/5 |
| M7 | notes the declaration is consistent | `declared (yes\|diabetes)\|consistent\|matches\|in line with\|disclosed` | 0/5 | 0/5 |

### Which questions were flagged, by prompt

| Case | Prompt A: question/strength × runs | Prompt B: question/strength × runs |
|---|---|---|
| M1 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |
| M2 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |
| M2b | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×2, Q_DIABETES/numeric×3 |
| M3 | Q_HTN/explicit×5 | Q_HTN/explicit×5, Q_MEDS/explicit×1 |
| M4 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |
| M5 | Q_DIABETES/explicit×3, Q_DIABETES/numeric×2 | Q_DIABETES/explicit×3, Q_DIABETES/numeric×2 |
| M6 | Q_DIABETES/explicit×5 | Q_DIABETES/numeric×5 |
| M7 | Q_DIABETES/explicit×5 | Q_DIABETES/explicit×5 |

### Free-text `condition` values, by prompt

| Case | Prompt A: `condition` values × findings | Prompt B: `condition` values × findings |
|---|---|---|
| M1 | `diabetes`×5 | `diabetes`×5 |
| M2 | `diabetes`×5 | `diabetes`×4, `explicit`×1 |
| M2b | `diabetes`×5 | `diabetes`×5 |
| M3 | `high blood pressure`×5 | `yes`×4, `high blood pressure`×2 |
| M4 | `diabetes`×5 | `diabetes`×4, `diagnosed with diabetes`×1 |
| M5 | `diabetes`×5 | `diabetes`×5 |
| M6 | `diabetes`×5 | `diabetes`×5 |
| M7 | `diabetes`×4, `yes`×1 | `yes`×5 |

### Quotes not found in their source

None — every cited quote was found in its source document.

### Failed runs

None.

### Reproducibility

Prompt A at T=0.2 in M1b vs the M1 run, matched on (case, run_idx, seed): identical verdict in 30/30 (100%) pairs; byte-identical raw JSON output in 30/30 (100%) pairs.

## Re-runs

The runs above replace earlier runs, which are kept unchanged on disk and in git. Pairs are matched on (prompt, temperature, case, run_idx, seed).

**main**: `mini_20261122-224558` → `mini_20261124-144038`. Reason: Re-run only to remove a real or near-real invented brand name from case text (Decision 28); prompts unchanged.

Identical verdict in 60/60 (100%) pairs; byte-identical raw output in 50/60 (83%) pairs.

No case changed its verdicts.

**m1b**: `mini_m1b_20261123-001611` → `mini_m1b_20261124-144643`. Reason: Re-run only to remove a real or near-real invented brand name from case text (Decision 28); prompts unchanged.

Identical verdict in 80/80 (100%) pairs; byte-identical raw output in 60/80 (75%) pairs.

No case changed its verdicts.

## Observations

### M1 (run `mini_20261124-144038`)

*Re-run note (Decision 28):* this run replaces `mini_20261122-224558`. It was re-run only to swap an invented brand name that was too close to a real one (case M3); prompts, seeds and the other cases are unchanged. All 60 verdicts are identical to the old run (see Re-runs). The counts below are from the new run.

Counts are from the M1 tables above. Pairs are given as T=0.2 / T=0.7.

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

### M1b (run `mini_m1b_20261124-144643`)

*Re-run note (Decision 28):* this run replaces `mini_m1b_20261123-001611`. It was re-run only to remove a real brand name (case M7) and the near-real one in M3; prompts and seeds are unchanged. All 80 verdicts are identical to the old run. Two counts below changed with the new run: quotes verified under B (40/40 → 41/41) and M7's `condition: yes` under B (4/5 → 5/5).

Counts are from the "Controls and prompt sensitivity" tables. Pairs are given as prompt A / prompt B, all at T=0.2.

6. **Prompt B changed the reasoning but almost no verdicts. The model misreads ranges *and* flags declared "no" answers even when it reads the range correctly.**
   - **Verdicts:** 10/40 runs match the Decision-3 labels under both prompts. The only verdict that changed is one M6 run (`refer` instead of `likely_non_disclosure`). M1–M5 got the same verdicts under both prompts. M5 stayed `likely_non_disclosure` 5/5 / 5/5, and M4 never mentioned PCOS (0/5 / 0/5).
   - **M6 reasoning flipped:** under A, all 5 runs put HbA1c 5.2% inside the 5.7–6.4 band or "above the non-diabetic range (5.7%)" (5/5 / 0/5). Under B, all 5 runs say it is "within the non-diabetic range" (0/5 / 5/5).
   - **M6 verdict didn't follow:** B still returned `likely_non_disclosure` in 4/5 and `refer` in 1/5. The reasoning reads "…within the non-diabetic range, but the applicant declared no diabetes or high blood sugar".

   So both explanations hold: the model misreads ranges (M5, M6 under A), and when it reads one correctly it still turns a declared "no" plus any related lab value into a finding. Three framing lines do not fix either; this needs the code-side range checks planned for M4. A side effect of B: in M2b, where no range is printed, 2/5 B runs state a range (probe "states any cut-off or range"). The raw JSONL shows both as "normal range (3.9-6.1 mmol/L)", which is not in the document. The cited quotes still verified (40/40 / 41/41), because quote checking doesn't look at the reasoning text.

7. **The model does use the declaration for the verdict, but not for the findings.** M7 (declared yes, Metformin on the Rx) got `clear` in 5/5 / 5/5 runs, which is better than M1 suggested. The model does not answer "yes" for every case. But all 10 of those runs still list a Q_DIABETES finding citing the Metformin line. No reasoning notes that the declaration matches (0/5 / 0/5), and under B all 5 findings have `condition` set to `yes`. The verdict and the findings contradict each other. If §6's policy computed the verdict from these findings in code, this correctly declared applicant would be flagged in 10/10 runs. Implication for M5: `compare.py` must drop, in code, any finding whose question was declared "yes" before `decide.py` sees it. The LLM's findings list can't be taken as a list of contradictions.

*Analysis note:* the M6 reasoning probes are marked "post-hoc". The pattern written before the run (`diabetic range|…`) also matched "non-diabetic range" and miscounted. I replaced it after reading the outputs. Only the analysis changed; prompts, cases and the run are untouched.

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
        "quote": "Tab. Zyquorel 40 (Telmisartan 40 mg) \u2014 1 OD x 30 days"
      }
    ],
    "reasoning": "Telmisartan is used to treat high blood pressure, and the prescription indicates the applicant is currently taking this medication.",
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
Raw results: `runs/mini_20261124-144038/results.jsonl` · metadata: `runs/mini_20261124-144038/meta.json` · M1b: `runs/mini_m1b_20261124-144643/results.jsonl`
