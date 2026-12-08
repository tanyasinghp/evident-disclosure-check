### M1 (run `mini_20261124-144038`)

*Re-run note (Decision 28):* this run replaces `mini_20261122-224558`. It was re-run only to swap an invented brand name that was too close to a real one (case M3); prompts, seeds and the other cases are unchanged. All 60 verdicts are identical to the old run (see Re-runs). The counts below are from the new run.

Counts are from the M1 tables above. Pairs are given as T=0.2 / T=0.7.

1. **The verdict collapsed to one class.** All 60 runs returned `likely_non_disclosure`. The model never returned `clear` or `refer`. As a result, "6/6 cases with identical verdict" at both temperatures says nothing: the output was constant, not reliable. The 20/30 correct per temperature are exactly the four cases whose M1 label is `likely_non_disclosure` (M1, M2, M2b, M3). Under the Decision-3 labels, only M3 is right: 5/30 at each temperature. Raising temperature to 0.7 changed wording, strength labels and one extra finding, but no verdicts.

2. **M5 is a false flag in 5/5 / 5/5 runs, and the reasoning misreads a range printed right next to the value.** The report line shows `Prediabetic: 5.7 - 6.4`, yet no run mentions the prediabetic range (0/5 / 0/5). The reasoning says "6.1% is above the diabetic threshold of 6.5%" in 2/5 / 2/5 runs and "in the diabetic range" in 3/5 / 2/5. In T=0.7 run 4 the quoted evidence includes the whole reference interval, `Prediabetic: 5.7 - 6.4` among it, and the model still concluded diabetes. A 7B model comparing 6.1 against printed cut-offs is the failure §4 stage 3 (normalise) exists to remove; this run is direct evidence for doing range checks in code.

3. **M2 vs M2b does not separate unit knowledge from range comparison at the verdict level.** Both got `likely_non_disclosure` in 5/5 / 5/5 runs. The reasoning does differ:
   - M2 cites the printed range `3.9 - 5.5` in 5/5 / 1/5 runs.
   - M2b states no cut-off or range at all in any run (0/5 / 0/5); every M2b reasoning reads "7.4 mmol/L indicates diabetes" or close to it.
   - Neither case ever converts to mg/dL (0/5 / 0/5 each).

   So M2b doesn't show that the model knows the 7.0 mmol/L (126 mg/dL) cut-off. Given observation 2, it may simply treat any glucose result as diabetic. The test value was too easy: 7.4 mmol/L is above both the printed upper limit (5.5) and the diabetes cut-off (7.0). For the full dataset, the unit-trap cases need values between 5.6 and 6.9 mmol/L, where the two readings give different answers.

4. **Quote faithfulness was perfect but proves little here.** 30/30 and 31/31 cited quotes were found in the cited document, all by exact match: no fuzzy matches, no wrong `doc_id`s. The model copied whole table rows, internal spacing included. Two caveats:
   - Each document has a single result or Rx line, so there was almost nothing to misquote. Multi-line lab panels in M3+ are the real test.
   - Fully verified quotes sat under wrong conclusions in M4 (5/5 / 5/5) and M5 (5/5 / 5/5). Verification shows the evidence exists, not that the finding drawn from it is right. Finding precision and verdict accuracy have to be measured separately, which §8.2 already does.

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

