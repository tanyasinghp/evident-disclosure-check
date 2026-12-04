# M5 dev results: hybrid, rules_only, llm_only

All data is synthetic. Not medical advice. Dev split only (15 cases); the test split has not been run.

## Runs

- **hybrid**: `runs/m5_dev_hybrid_20261204-124735` — replay_of: runs/extract_dev_20261201-233900; extract_prompt_version: extract-v5; model: qwen2.5:7b-instruct; temperature: 0.2; git_commit: 714c493; latency_note: stored extraction latency + measured code time (normalise..decide); ingest excluded
- **rules_only**: `runs/m5_dev_rules_only_20261204-124734` — rules_version: rules-v1; git_commit: 714c493; latency_note: regex + normalise..decide; ingest excluded

## Headline (dev)

| Metric | hybrid | rules_only |
|---|---|---|
| Runs (seeds) | 5 (42, 43, 44, 45, 46) | 1 (42) |
| Verdict accuracy, mean ± std over runs | 1.000 ± 0.000 | 1.000 |
| Case-runs with a failure (failed documents) | 0 (0) | 0 (0) |
| Dangerous misses (likely → clear) | 0.000 (0/25) | 0.000 (0/5) |
| False flags (clear → likely) | 0.000 (0/25) | 0.000 (0/5) |
| Refer rate | 0.333 (25/75) | 0.333 (5/15) |
| Consistency across seeds | 1.000 (15/15) | n/a (deterministic, 1 run) |
| Finding recall (collapsed) | 0.887 (71/80) | 0.875 (14/16) |
| Finding precision (collapsed) | 0.934 (71/76) | 0.875 (14/16) |
| Findings collapsed away | 20 | 5 |
| Evidence faithfulness (before drops) | 1.000 (96/96) | 1.000 (21/21) |
| Dropped findings by reason | none | none |
| Unverified but ≥1 span passed (strictness cost) | 0 | 0 |
| Latency p50 / p95 ms per case | 20576 / 87186 | 0 / 12 |
| Mean tokens per case | 2420.0 | n/a |

## Hybrid targets

| Target (Decision 80) | Required | Hybrid | Met |
|---|---|---|---|
| verdict_accuracy_mean | >= 0.87 | 1.0 | yes |
| dangerous_misses | == 0 | 0 | yes |
| false_flags | == 0 | 0 | yes |
| consistency_across_seeds | >= 0.9333 | 1.0 | yes |
| finding_recall | >= 0.85 | 0.8875 | yes |
| evidence_faithfulness | >= 0.98 | 1.0 | yes |

## hybrid

### Confusion matrix (all case-runs)

| expected \ predicted | clear | refer | likely_non_disclosure |
|---|---|---|---|
| clear | 25 | 0 | 0 |
| refer | 0 | 25 | 0 |
| likely_non_disclosure | 0 | 0 | 25 |

### Every miss (verdict or finding)

- **C005** (numeric_gap; unrelated_panels, numeric_only, multi_analyte, lipid_profile, self_referred, decision_3) expected `refer`, predicted ['refer', 'refer', 'refer', 'refer', 'refer']
  - runs [0, 1, 2, 3, 4]: `refer` — reason: numeric Q_DIABETES; numeric Q_DIABETES; numeric Q_LIPIDS; numeric Q_LIPIDS
    - missed expected: Q_LIPIDS numeric: LDL Cholesterol (Calculated) 178
    - extra predicted: Q_LIPIDS numeric: Total Cholesterol 252 mg/dL < 200 *H
- **C043** (explicit_gap; explicit, impression_wording, new_diagnosis_during_admission, discharge_summary, hospitalisation, two_gaps) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 4]: `likely_non_disclosure` — reason: explicit Q_DIABETES; implied (low ambiguity) Q_DIABETES
    - missed expected: Q_HOSP explicit: Admitted on 08-Dec-2025

### Accuracy by bucket

| Bucket | Accuracy |
|---|---|
| ambiguous | 1.000 (5/5) |
| clean | 1.000 (15/15) |
| drug_implied | 1.000 (10/10) |
| explicit_gap | 1.000 (20/20) |
| noisy | 1.000 (5/5) |
| numeric_gap | 1.000 (10/10) |
| unit_trap | 1.000 (10/10) |

### Risk notes

| Case | Expected risk-note tests | Notes given (run 0) |
|---|---|---|
| C001 | fasting_glucose | Fasting Blood Sugar 108 H mg/dL — impaired fasting glucose range (100–125 mg/dL) |
| C013 | hba1c | HbA1c 44 mmol/mol — prediabetic range (5.7–6.4%) |
| C017 | bp | BP 134/82 mmHg — high-normal (systolic 130–139 mmHg) |
| C047 | alt_sgpt | SGPT (ALT) 64 H U/L — above the lab's upper limit (35.0), up to 2× (range 35.0) |

## rules_only

### Confusion matrix (all case-runs)

| expected \ predicted | clear | refer | likely_non_disclosure |
|---|---|---|---|
| clear | 5 | 0 | 0 |
| refer | 0 | 5 | 0 |
| likely_non_disclosure | 0 | 0 | 5 |

### Every miss (verdict or finding)

- **C005** (numeric_gap; unrelated_panels, numeric_only, multi_analyte, lipid_profile, self_referred, decision_3) expected `refer`, predicted ['refer']
  - runs [0]: `refer` — reason: numeric Q_DIABETES; numeric Q_DIABETES; numeric Q_LIPIDS; numeric Q_LIPIDS
    - missed expected: Q_LIPIDS numeric: LDL Cholesterol (Calculated) 178
    - extra predicted: Q_LIPIDS numeric: Total Cholesterol 252 mg/dL < 200 *H
- **C043** (explicit_gap; explicit, impression_wording, new_diagnosis_during_admission, discharge_summary, hospitalisation, two_gaps) expected `likely_non_disclosure`, predicted ['likely_non_disclosure']
  - runs [0]: `likely_non_disclosure` — reason: implied (low ambiguity) Q_DIABETES; explicit Q_HOSP; explicit Q_DIABETES; explicit Q_DIABETES
    - missed expected: Q_DIABETES explicit: Impression: Newly detected Type 2 Diabetes Mellitus
    - extra predicted: Q_DIABETES explicit: Urinary tract infection with hyperglycaemia

### Accuracy by bucket

| Bucket | Accuracy |
|---|---|
| ambiguous | 1.000 (1/1) |
| clean | 1.000 (3/3) |
| drug_implied | 1.000 (2/2) |
| explicit_gap | 1.000 (4/4) |
| noisy | 1.000 (1/1) |
| numeric_gap | 1.000 (2/2) |
| unit_trap | 1.000 (2/2) |

### Risk notes

| Case | Expected risk-note tests | Notes given (run 0) |
|---|---|---|
| C001 | fasting_glucose | Fasting Blood Sugar 108 H mg/dL — impaired fasting glucose range (100–125 mg/dL) |
| C013 | hba1c | HbA1c 44 *H mmol/mol — prediabetic range (5.7–6.4%) |
| C017 | bp | BP 134/82 mmHg — high-normal (systolic 130–139 mmHg) |
| C047 | alt_sgpt | SGPT (ALT) 64 H U/L — above the lab's upper limit (35.0), up to 2× (range 35.0) |

### Regex extraction quality (M4 extraction metric, for comparison with extract-v5)

- Anchor recall: 1.000 (20/20)
- Normalised correctly: 1.000 (20/20)
- Trap facts harmful: 0
- Document date accuracy: 1.000 (16/16)
- Patient age accuracy: 1.000 (16/16)
- Anchors not recalled: none
