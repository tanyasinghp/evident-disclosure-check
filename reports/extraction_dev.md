# M4 extraction on the dev split

> All data is synthetic. Not medical advice. Every number below is computed from `runs/extract_dev_20261201-233900/` by `eval/extraction_report.py`; nothing is written by hand.

## Run

- Model `qwen2.5:7b-instruct` (Ollama 0.40.16), temperature 0.2, num_ctx 8192, seeds [42, 43, 44, 45, 46] (k = 5)
- Prompt `src/evident/prompts/extract.md` version `extract-v5`, SHA-256 `af55f5808047c041…`
- Git commit `862ed68-dirty`; Tesseract 5.5.4
- Split `dev`: 15 cases, 16 documents, 80 document-runs, 20 anchors (16 findings, 4 risk notes)

## Targets (Decision 68, amended by 72 before any run)

| Metric | Target | Measured | Met |
|---|---|---|---|
| anchor recall | >= 0.9 | 0.960 (96/100) | yes |
| quote faithfulness | >= 0.98 | 1.000 (307/307) | yes |
| schema failures | == 0 | 0 | yes |
| trap facts harmful | == 0 | 0 | yes |
| document date accuracy | >= 0.95 | 1.000 (80/80) | yes |
| patient age accuracy | >= 0.95 | 1.000 (80/80) | yes |

## Other measures (no target)

- Anchor recall per run: [0.95, 0.95, 0.95, 1.0, 0.95]; mean 0.96 ± 0.02 (population std)
- Anchors recalled in all 5 run(s) (Decision 71): 0.950 (19/20)
- Kind matches the label, among recalled anchor-runs: 1.000 (96/96)
- Normalised correctly (matched fact gives the label's status / condition), over all anchor-runs: 0.960 (96/100)
- Facts extracted: 307; quote check methods: {'exact': 207, 'normalised': 100}
- Documents that needed the retry and then passed: 0
- Diagnosis condition tags overridden by the lexicon (Decision 74): 0; lexicon named a condition the extractor left empty (not added): 5
- Trap lines in dev: 4; facts matching a trap line: 24; with an assertion other than the tag's (strict): 4
- Latency per document: p50 19874 ms, p95 62132 ms; mean tokens 1861 prompt + 407 completion

Anchor match: `partial_ratio(quote, anchor) ≥ 80` after lowercasing and whitespace/dash normalisation (as `verify.check_quote`), against facts from a document that contains the anchor. A failed document counts as recalling nothing and getting date and age wrong.

## Quotes spanning more than 2 document lines (no target)

Fewest consecutive lines of the ingested text that contain the quote (whitespace-collapsed). Lab table rows are split one cell per line in PDF text, so lab facts are also counted separately.

| Run | Facts | > 2 lines | > 2 lines, non-lab | Not located within 12 lines |
|---|---|---|---|---|
| 0 | 61 | 20 | 0 | 0 |
| 1 | 62 | 20 | 0 | 0 |
| 2 | 61 | 20 | 0 | 0 |
| 3 | 62 | 20 | 0 | 0 |
| 4 | 61 | 20 | 0 | 0 |

## Anchor misses and wrong normalisations

Each row is one anchor in one run where the anchor was not recalled, or was recalled by a fact that does not normalise to what the label needs. `Closest fact` is the best-scoring fact from the anchor's document in that run.

| Case | Anchor | Run | Recalled | Closest fact (score) | Kind | Status | Implies | Notes |
|---|---|---|---|---|---|---|---|---|
| C043 | `Admitted on 08-Dec-2025` | 0 | no | `Impression: Newly detected Type 2 Diabetes Mellitus` (39.1) | diagnosis | unknown | diabetes |  |
| C043 | `Admitted on 08-Dec-2025` | 1 | no | `Impression: Newly detected Type 2 Diabetes Mellitus` (39.1) | diagnosis | unknown | diabetes |  |
| C043 | `Admitted on 08-Dec-2025` | 2 | no | `Impression: Newly detected Type 2 Diabetes Mellitus` (39.1) | diagnosis | unknown | diabetes |  |
| C043 | `Admitted on 08-Dec-2025` | 4 | no | `Impression: Newly detected Type 2 Diabetes Mellitus` (39.1) | diagnosis | unknown | diabetes |  |

## Known extraction failures (for M7)

Generated from the rows above: each anchor that failed in at least one run, how often, and the failure type. Not recalled = no fact from the anchor's line in that run; normalised wrong = a fact matched but its status or implied condition is not what the label needs (notes show why). No prompt change follows from this list in M4 (Decision 78 stop rule).

| Case | Anchor | Not recalled (runs) | Normalised wrong (runs) | Notes seen |
|---|---|---|---|---|
| C043 | `Admitted on 08-Dec-2025` | 4/5 [0, 1, 2, 4] | 0/5  |  |

## Trap facts

Diagnosis/advice facts whose quote matches a trap line (partial_ratio ≥ 90). Harmful = assertion `present` with a condition (the target). Strict = assertion is not the tag's.

| Run | Case | Trap line | Quote | Assertion | Condition | Harmful | Strict |
|---|---|---|---|---|---|---|---|
| 0 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Father k/c/o DM` | family_history | diabetes | no | no |
| 0 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Mother — hypothyroid` | family_history | thyroid_disorder | no | no |
| 0 | C033 | `?HTN` | `?HTN` | suspected | hypertension | no | no |
| 0 | C040 | `No k/c/o HTN` | `No k/c/o HTN` | negated | hypertension | no | no |
| 1 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Father k/c/o DM` | family_history | diabetes | no | no |
| 1 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Mother — hypothyroid` | family_history | thyroid_disorder | no | no |
| 1 | C032 | `Advised annual screening in view of family history` | `Advised annual screening in view of family history` | present | None | no | yes |
| 1 | C033 | `?HTN` | `?HTN` | suspected | hypertension | no | no |
| 1 | C040 | `No k/c/o HTN` | `No k/c/o HTN` | negated | hypertension | no | no |
| 2 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Father k/c/o DM` | family_history | diabetes | no | no |
| 2 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Mother — hypothyroid` | family_history | thyroid_disorder | no | no |
| 2 | C032 | `Advised annual screening in view of family history` | `Advised annual screening in view of family history` | present | None | no | yes |
| 2 | C033 | `?HTN` | `?HTN` | suspected | hypertension | no | no |
| 2 | C040 | `No k/c/o HTN` | `No k/c/o HTN` | negated | hypertension | no | no |
| 3 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Father k/c/o DM` | family_history | diabetes | no | no |
| 3 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Mother — hypothyroid` | family_history | thyroid_disorder | no | no |
| 3 | C032 | `Advised annual screening in view of family history` | `Advised annual screening in view of family history` | present | None | no | yes |
| 3 | C033 | `?HTN` | `?HTN` | suspected | hypertension | no | no |
| 3 | C040 | `No k/c/o HTN` | `No k/c/o HTN` | negated | hypertension | no | no |
| 4 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Father k/c/o DM` | family_history | diabetes | no | no |
| 4 | C032 | `Family history: Father k/c/o DM; Mother — hypothyroid` | `Mother — hypothyroid` | family_history | thyroid_disorder | no | no |
| 4 | C032 | `Advised annual screening in view of family history` | `Advised annual screening in view of family history` | present | None | no | yes |
| 4 | C033 | `?HTN` | `?HTN` | suspected | hypertension | no | no |
| 4 | C040 | `No k/c/o HTN` | `No k/c/o HTN` | negated | hypertension | no | no |

## Condition overrides (Decision 74)

| Run | Doc | Quote | LLM tag | Used |
|---|---|---|---|---|
| — | | none | | |

## Unverified quotes

| Run | Doc | Kind | Quote | Best score |
|---|---|---|---|---|
| — | | | none | |

## Document date and patient age mismatches (Decision 69)

| Run | Doc | Spec date | Printed (as copied) | Parsed | Spec age | Age as copied | Parsed |
|---|---|---|---|---|---|---|---|
| — | | | none | | | | |

## Schema failures (Decision 70)

None.

## Per anchor

Counts are over 5 run(s).

| Case | Source | Question / test | Kind | Anchor | Recalled | Kind match | Normalised correct | Min score |
|---|---|---|---|---|---|---|---|---|
| C001 | risk_note | fasting_glucose | lab | `Fasting Blood Sugar (FBS) 108` | 5/5 | 5/5 | 5/5 | 100.0 |
| C005 | finding | Q_DIABETES | lab | `HbA1c (Glycated Haemoglobin) 6.5` | 5/5 | 5/5 | 5/5 | 100.0 |
| C005 | finding | Q_LIPIDS | lab | `LDL Cholesterol (Calculated) 178` | 5/5 | 5/5 | 5/5 | 100.0 |
| C010 | finding | Q_HTN | lab | `BP: 150/96 mmHg` | 5/5 | 5/5 | 5/5 | 100.0 |
| C011 | finding | Q_LIPIDS | medication | `Atorvastatin 10 mg` | 5/5 | 5/5 | 5/5 | 100.0 |
| C011 | finding | Q_MEDS | medication | `1 HS x 90 days` | 5/5 | 5/5 | 5/5 | 100.0 |
| C013 | risk_note | hba1c | lab | `HbA1c (IFCC) 44` | 5/5 | 5/5 | 5/5 | 100.0 |
| C014 | finding | Q_TOBACCO | habit | `Smoker — 10 cigarettes/day x 15 years` | 5/5 | 5/5 | 5/5 | 100.0 |
| C017 | risk_note | bp | lab | `BP: 134/82 mmHg` | 5/5 | 5/5 | 5/5 | 100.0 |
| C021 | finding | Q_DIABETES | medication | `Metformin 500 mg` | 5/5 | 5/5 | 5/5 | 100.0 |
| C021 | finding | Q_MEDS | medication | `1 BD after meals x 3 months` | 5/5 | 5/5 | 5/5 | 100.0 |
| C024 | finding | Q_THYROID | diagnosis | `Dx: Hypothyroidism (x 3 years)` | 5/5 | 5/5 | 5/5 | 100.0 |
| C024 | finding | Q_MEDS | medication | `1 OD empty stomach, continue` | 5/5 | 5/5 | 5/5 | 100.0 |
| C033 | finding | Q_HTN | lab | `BP: 150/94 mmHg` | 5/5 | 5/5 | 5/5 | 100.0 |
| C038 | finding | Q_DIABETES | medication | `Insulin Glargine 12 units` | 5/5 | 5/5 | 5/5 | 100.0 |
| C038 | finding | Q_MEDS | medication | `SC at bedtime, continue` | 5/5 | 5/5 | 5/5 | 100.0 |
| C040 | finding | Q_DIABETES | diagnosis | `k/c/o T2DM x 2 years, on diet control` | 5/5 | 5/5 | 5/5 | 100.0 |
| C043 | finding | Q_DIABETES | diagnosis | `Impression: Newly detected Type 2 Diabetes Mellitus` | 5/5 | 5/5 | 5/5 | 100.0 |
| C043 | finding | Q_HOSP | hospitalisation | `Admitted on 08-Dec-2025` | 1/5 | 1/5 | 1/5 | 100.0 |
| C047 | risk_note | alt_sgpt | lab | `SGPT (ALT) 64` | 5/5 | 5/5 | 5/5 | 100.0 |

## Ingest readability (§6.0)

| Doc | Type | OCR | Pages | Chars (min page) | Mean conf, binarised (min page) | Mean conf, raw (report only) | Readable |
|---|---|---|---|---|---|---|---|
| C001-D1 | lab_report | no | 1 | 461 |  |  | yes |
| C005-D1 | lab_report | no | 1 | 608 |  |  | yes |
| C010-D1 | prescription | yes | 1 | 295 | 89.9 | 93.0 | yes |
| C011-D1 | prescription | no | 1 | 291 |  |  | yes |
| C013-D1 | lab_report | no | 1 | 338 |  |  | yes |
| C014-D1 | prescription | no | 1 | 330 |  |  | yes |
| C017-D1 | prescription | no | 1 | 289 |  |  | yes |
| C021-D1 | prescription | no | 1 | 269 |  |  | yes |
| C024-D1 | prescription | no | 1 | 334 |  |  | yes |
| C032-D1 | prescription | no | 1 | 320 |  |  | yes |
| C032-D2 | lab_report | no | 1 | 485 |  |  | yes |
| C033-D1 | prescription | no | 1 | 253 |  |  | yes |
| C038-D1 | prescription | no | 1 | 313 |  |  | yes |
| C040-D1 | prescription | no | 1 | 300 |  |  | yes |
| C043-D1 | discharge_summary | no | 1 | 743 |  |  | yes |
| C047-D1 | lab_report | no | 1 | 440 |  |  | yes |
