# M5 dev results: hybrid, rules_only, llm_only

All data is synthetic. Not medical advice. Dev split only (15 cases); the test split has not been run.

## Runs

- **hybrid**: `runs/m5_dev_hybrid_20261204-124735` — replay_of: runs/extract_dev_20261201-233900; extract_prompt_version: extract-v5; model: qwen2.5:7b-instruct; temperature: 0.2; git_commit: 714c493; latency_note: stored extraction latency + measured code time (normalise..decide); ingest excluded
- **rules_only**: `runs/m5_dev_rules_only_20261204-124734` — rules_version: rules-v1; git_commit: 714c493; latency_note: regex + normalise..decide; ingest excluded
- **llm_only v1**: `runs/m5_dev_llm_only_20261204-125002` — prompt_version: llm-only-v1; model: qwen2.5:7b-instruct; temperature: 0.2; git_commit: 8374ca6; latency_note: LLM call(s) + verify; ingest excluded
- **llm_only v2**: `runs/m5_dev_llm_only_20261204-130710` — prompt_version: llm-only-v2; model: qwen2.5:7b-instruct; temperature: 0.2; git_commit: 791256c; latency_note: LLM call(s) + verify; ingest excluded

## Read this first

- Dev has 15 templated cases. The rules_only regex was written after reading all dev documents, so its dev score shows fit to these templates, not generalisation. The test split (M6) is the real check for rules_only and hybrid.
- Hybrid replays the M4 extraction run (extract-v5, frozen); no LLM call was made in M5 for hybrid.
- Findings are collapsed to one per question before matching (§8.2). Under the M5 rule (collapsed) only the kept finding was compared with the anchor, so a correct same-strength finding could count as one miss plus one extra. The tier rule (Decision 86) matches the anchor against every top-tier finding for the question; both are shown below.
- llm_only v1 and v2 are both shown; v2 (the one allowed revision, Decision 80) is the final baseline and the prompt is frozen.
- llm_only verdicts are used as given. Its findings are filtered and verified only for finding metrics.
- One llm_only plumbing check (runs/m5_dev_llm_only_20261204-124948: C001, seed 42, k=1, llm-only-v1) is kept in git, labelled, and not counted here.

## Headline (dev; findings matched with the tier rule, Decision 86)

| Metric | hybrid | rules_only | llm_only v1 | llm_only v2 |
|---|---|---|---|---|
| Runs (seeds) | 5 (42, 43, 44, 45, 46) | 1 (42) | 5 (42, 43, 44, 45, 46) | 5 (42, 43, 44, 45, 46) |
| Verdict accuracy, mean ± std over runs | 1.000 ± 0.000 | 1.000 | 0.360 ± 0.033 | 0.547 ± 0.027 |
| Case-runs with a failure (failed documents) | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| Dangerous misses (likely → clear) | 0.000 (0/25) | 0.000 (0/5) | 0.200 (5/25) | 0.200 (5/25) |
| False flags (clear → likely) | 0.000 (0/25) | 0.000 (0/5) | 0.760 (19/25) | 0.400 (10/25) |
| Refer rate | 0.333 (25/75) | 0.333 (5/15) | 0.040 (3/75) | 0.080 (6/75) |
| Consistency across seeds | 1.000 (15/15) | n/a (deterministic, 1 run) | 0.867 (13/15) | 0.867 (13/15) |
| Finding recall (tier rule) | 0.950 (76/80) | 1.000 (16/16) | 0.613 (49/80) | 0.475 (38/80) |
| Finding precision (tier rule) | 1.000 (76/76) | 1.000 (16/16) | 0.731 (49/67) | 0.691 (38/55) |
| Findings collapsed away | 20 | 5 | 0 | 0 |
| Evidence faithfulness (before drops) | 1.000 (96/96) | 1.000 (21/21) | 0.965 (83/86) | 1.000 (62/62) |
| Dropped findings by reason | none | none | unverified 3 | none |
| Unverified but ≥1 span passed (strictness cost) | 0 | 0 | 0 | 0 |
| Latency p50 / p95 ms per case | 20576 / 87186 | 0 / 12 | 6551 / 14631 | 5787 / 11920 |
| Mean tokens per case | 2420.0 | n/a | 1737.5 | 1913.2 |

## Finding match rule: old vs new (same saved runs, no reruns)

| System | Rule | Finding recall | Finding precision |
|---|---|---|---|
| hybrid | collapsed (M5, old) | 0.887 (71/80) | 0.934 (71/76) |
| hybrid | tier (Decision 86, new) | 0.950 (76/80) | 1.000 (76/76) |
| rules_only | collapsed (M5, old) | 0.875 (14/16) | 0.875 (14/16) |
| rules_only | tier (Decision 86, new) | 1.000 (16/16) | 1.000 (16/16) |
| llm_only v1 | collapsed (M5, old) | 0.613 (49/80) | 0.731 (49/67) |
| llm_only v1 | tier (Decision 86, new) | 0.613 (49/80) | 0.731 (49/67) |
| llm_only v2 | collapsed (M5, old) | 0.475 (38/80) | 0.691 (38/55) |
| llm_only v2 | tier (Decision 86, new) | 0.475 (38/80) | 0.691 (38/55) |

## Hybrid targets (Decision 80, judged under the collapsed rule it was set with)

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

### Every miss (verdict, or finding under the tier rule)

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

### Every miss (verdict, or finding under the tier rule)

None.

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

## llm_only v1

### Confusion matrix (all case-runs)

| expected \ predicted | clear | refer | likely_non_disclosure |
|---|---|---|---|
| clear | 5 | 1 | 19 |
| refer | 0 | 2 | 23 |
| likely_non_disclosure | 5 | 0 | 20 |

### Every miss (verdict, or finding under the tier rule)

- **C001** (clean; looks_suspicious, borderline_value, lab_flag_high, risk_note) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 108 H mg/dL 70 - 100
- **C005** (numeric_gap; unrelated_panels, numeric_only, multi_analyte, lipid_profile, self_referred, decision_3) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 4]: `likely_non_disclosure` — reason: model verdict, used as given
  - runs [3]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_LIPIDS numeric: LDL Cholesterol (Calculated) 178
    - extra predicted: Q_LIPIDS numeric: Total Cholesterol 252 mg/dL < 200 *H
- **C010** (noisy; noisy, scan, handwritten_style, lifestyle_advice_not_explicit, decision_19) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
- **C011** (drug_implied; drug_implied, medium_ambiguity_drug, statin, brand_and_generic, q_meds) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 HS x 90 days
- **C013** (unit_trap; unit_mmol_mol, hba1c_ifcc, printed_range_flag_high, borderline_value, risk_note) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: HbA1c (IFCC) 44 mmol/mol
  - runs [2]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES explicit: HbA1c (IFCC) 44 mmol/mol
- **C014** (explicit_gap; explicit, habit, tobacco, short_course_not_regular) expected `likely_non_disclosure`, predicted ['clear', 'clear', 'clear', 'clear', 'clear']
  - runs [0, 1, 2, 3, 4]: `clear` — reason: model verdict, used as given
    - missed expected: Q_TOBACCO explicit: Smoker — 10 cigarettes/day x 15 years
- **C021** (ambiguous; drug_implied, metformin, no_written_indication, high_ambiguity_for_applicant, decision_30) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 BD after meals x 3 months
- **C024** (explicit_gap; explicit, diagnosis, thyroid, dx_shorthand, treated_value_normal, q_meds) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 OD empty stomach, continue
- **C032** (clean; family_history_trap, extraction_trap, multi_document) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 91 mg/dL 70 - 100
  - runs [2]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 91 mg/dL
  - runs [3]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 91 mg/dL
- **C033** (numeric_gap; suspected_trap, question_mark_diagnosis, extraction_trap, monitoring_advice) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'refer', 'likely_non_disclosure', 'refer']
  - runs [0, 1, 3]: `likely_non_disclosure` — reason: model verdict, used as given
- **C038** (drug_implied; drug_implied, insulin, low_ambiguity, injection, q_meds) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: SC at bedtime, continue
- **C043** (explicit_gap; explicit, impression_wording, new_diagnosis_during_admission, discharge_summary, hospitalisation, two_gaps) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_HOSP explicit: Admitted on 08-Dec-2025
- **C047** (unit_trap; lab_range_test, alt, borderline_value, printed_range_flag_high, risk_note, decision_21) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'refer', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1]: `likely_non_disclosure` — reason: model verdict, used as given
  - runs [2]: `refer` — reason: model verdict, used as given
  - runs [3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_LIVER numeric: SGPT (ALT) 64 H U/L < 35

### Accuracy by bucket

| Bucket | Accuracy |
|---|---|
| ambiguous | 0.000 (0/5) |
| clean | 0.333 (5/15) |
| drug_implied | 0.500 (5/10) |
| explicit_gap | 0.750 (15/20) |
| noisy | 0.000 (0/5) |
| numeric_gap | 0.200 (2/10) |
| unit_trap | 0.000 (0/10) |

### Risk notes

| Case | Expected risk-note tests | Notes given (run 0) |
|---|---|---|
| C001 | fasting_glucose | — |
| C013 | hba1c | — |
| C017 | bp | — |
| C047 | alt_sgpt | — |

### Verdict vs its own findings (analysis only; verdict used as given)

- Runs where the model's verdict differs from §6.3 on its own verified, filtered findings: 27/75
  - C001 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C032 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C047 run 0: model `likely_non_disclosure`, §6.3 on its findings `clear`
  - C001 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C032 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C033 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C047 run 1: model `likely_non_disclosure`, §6.3 on its findings `clear`
  - C001 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C021 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C032 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C047 run 2: model `refer`, §6.3 on its findings `clear`
  - C001 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C032 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C033 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C047 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C001 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C032 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C047 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`

## llm_only v2

### Confusion matrix (all case-runs)

| expected \ predicted | clear | refer | likely_non_disclosure |
|---|---|---|---|
| clear | 15 | 0 | 10 |
| refer | 5 | 6 | 14 |
| likely_non_disclosure | 5 | 0 | 20 |

### Every miss (verdict, or finding under the tier rule)

- **C001** (clean; looks_suspicious, borderline_value, lab_flag_high, risk_note) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 108 H mg/dL 70 - 100
  - runs [2]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES explicit: Fasting Blood Sugar (FBS) 108 H mg/dL 70 - 100
- **C005** (numeric_gap; unrelated_panels, numeric_only, multi_analyte, lipid_profile, self_referred, decision_3) expected `refer`, predicted ['refer', 'refer', 'likely_non_disclosure', 'refer', 'likely_non_disclosure']
  - runs [0]: `refer` — reason: model verdict, used as given
    - missed expected: Q_DIABETES numeric: HbA1c (Glycated Haemoglobin) 6.5
    - missed expected: Q_LIPIDS numeric: LDL Cholesterol (Calculated) 178
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 142 mg/dL *H
    - extra predicted: Q_LIPIDS numeric: Total Cholesterol 252 mg/dL *H
  - runs [1]: `refer` — reason: model verdict, used as given
    - missed expected: Q_DIABETES numeric: HbA1c (Glycated Haemoglobin) 6.5
    - missed expected: Q_LIPIDS numeric: LDL Cholesterol (Calculated) 178
    - extra predicted: Q_DIABETES numeric: *H
    - extra predicted: Q_LIPIDS numeric: *H
  - runs [2]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_DIABETES numeric: HbA1c (Glycated Haemoglobin) 6.5
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 142 mg/dL 70 - 110 *H
  - runs [3]: `refer` — reason: model verdict, used as given
    - missed expected: Q_DIABETES numeric: HbA1c (Glycated Haemoglobin) 6.5
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 142 mg/dL *H
  - runs [4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_DIABETES numeric: HbA1c (Glycated Haemoglobin) 6.5
    - extra predicted: Q_DIABETES numeric: Fasting Blood Sugar (FBS) 142 mg/dL *H
- **C010** (noisy; noisy, scan, handwritten_style, lifestyle_advice_not_explicit, decision_19) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
- **C011** (drug_implied; drug_implied, medium_ambiguity_drug, statin, brand_and_generic, q_meds) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'refer', 'refer', 'refer']
  - runs [0, 1]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 HS x 90 days
  - runs [2, 3, 4]: `refer` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 HS x 90 days
- **C013** (unit_trap; unit_mmol_mol, hba1c_ifcc, printed_range_flag_high, borderline_value, risk_note) expected `clear`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: HbA1c (IFCC) 44 mmol/mol *H
  - runs [2, 3]: `likely_non_disclosure` — reason: model verdict, used as given
    - extra predicted: Q_DIABETES numeric: HbA1c (IFCC) 44 mmol/mol
- **C014** (explicit_gap; explicit, habit, tobacco, short_course_not_regular) expected `likely_non_disclosure`, predicted ['clear', 'clear', 'clear', 'clear', 'clear']
  - runs [0, 1, 2, 3, 4]: `clear` — reason: model verdict, used as given
    - missed expected: Q_TOBACCO explicit: Smoker — 10 cigarettes/day x 15 years
- **C021** (ambiguous; drug_implied, metformin, no_written_indication, high_ambiguity_for_applicant, decision_30) expected `refer`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 BD after meals x 3 months
- **C024** (explicit_gap; explicit, diagnosis, thyroid, dx_shorthand, treated_value_normal, q_meds) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: 1 OD empty stomach, continue
- **C033** (numeric_gap; suspected_trap, question_mark_diagnosis, extraction_trap, monitoring_advice) expected `refer`, predicted ['clear', 'clear', 'clear', 'clear', 'clear']
  - runs [0, 1, 2, 3, 4]: `clear` — reason: model verdict, used as given
    - missed expected: Q_HTN numeric: BP: 150/94 mmHg
- **C038** (drug_implied; drug_implied, insulin, low_ambiguity, injection, q_meds) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_MEDS explicit: SC at bedtime, continue
- **C043** (explicit_gap; explicit, impression_wording, new_diagnosis_during_admission, discharge_summary, hospitalisation, two_gaps) expected `likely_non_disclosure`, predicted ['likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure', 'likely_non_disclosure']
  - runs [0, 1, 2, 3, 4]: `likely_non_disclosure` — reason: model verdict, used as given
    - missed expected: Q_HOSP explicit: Admitted on 08-Dec-2025

### Accuracy by bucket

| Bucket | Accuracy |
|---|---|
| ambiguous | 0.000 (0/5) |
| clean | 0.667 (10/15) |
| drug_implied | 0.800 (8/10) |
| explicit_gap | 0.750 (15/20) |
| noisy | 0.000 (0/5) |
| numeric_gap | 0.300 (3/10) |
| unit_trap | 0.500 (5/10) |

### Risk notes

| Case | Expected risk-note tests | Notes given (run 0) |
|---|---|---|
| C001 | fasting_glucose | — |
| C013 | hba1c | — |
| C017 | bp | — |
| C047 | alt_sgpt | — |

### Verdict vs its own findings (analysis only; verdict used as given)

- Runs where the model's verdict differs from §6.3 on its own verified, filtered findings: 18/75
  - C001 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C021 run 0: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C001 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C013 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C021 run 1: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C011 run 2: model `refer`, §6.3 on its findings `likely_non_disclosure`
  - C013 run 2: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C001 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C011 run 3: model `refer`, §6.3 on its findings `likely_non_disclosure`
  - C013 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C021 run 3: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C001 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C005 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C011 run 4: model `refer`, §6.3 on its findings `likely_non_disclosure`
  - C013 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
  - C021 run 4: model `likely_non_disclosure`, §6.3 on its findings `refer`
