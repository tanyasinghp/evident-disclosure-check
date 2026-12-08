# Failure analysis: test and oot runs

> All data is synthetic. Not medical advice. Every number here comes from
> `reports/eval_test_20261208-1122.md`, `reports/eval_oot_20261208-1319.md`, or a read-only trace
> diagnosis of the committed runs (`runs/eval_test_20261208-112206`, `runs/eval_oot_20261208-131943`,
> tag `m6-results`). Nothing was changed or rescored after the runs.

## 1. The short version

I expected the out-of-template (oot) set to show the LLM pulling ahead of the regex baseline. It didn't.
Both systems dropped on documents they hadn't seen before, and they ended up level: rules_only 0.600,
hybrid 0.620 ± 0.040.

When I traced the failures, though, the picture was different from what the headline suggests. On the
new layouts, the LLM mostly read the documents correctly. The cases were lost afterwards, in the
deterministic code that turns what was read into a decision. An alias it didn't know, a unit spelled
differently, a date that OCR dropped. And in each of those places, the code quietly fell to one side
when it wasn't sure.

If I had to put the whole project's lesson in one line: **how a system behaves when it doesn't
understand something matters more than any single parsing rule.**

## 2. What the numbers say

| | rules_only | hybrid | llm_only |
|---|---|---|---|
| Verdict accuracy, test (35 cases) | 0.943 | 0.869 ± 0.023 | 0.417 ± 0.043 |
| Verdict accuracy, oot (10 cases) | 0.600 | 0.620 ± 0.040 | 0.280 ± 0.075 |
| Dangerous misses (likely → clear), test | 0/12 | 7/60 | 5/60 |
| Dangerous misses, oot | 1/3 | 0/15 | 5/15 |
| False flags (clear → likely), test | 0/10 | 0/50 | 11/50 |
| Evidence faithfulness, test / oot | 1.000 / 1.000 | 1.000 / 1.000 | 0.905 / 1.000 |

Four things stand out:

- **rules_only's test score was flattering.** The test cases use the same six templates its regexes
  were written against. On oot, its anchor recall fell from 0.976 to 0.538, and the share of facts it
  normalised correctly fell from 0.929 to 0.308. That's the overfit I built the oot set to catch.
- **Hybrid almost never said "unsure" on oot.** Its refer rate was 0.020 (1/50), against 0.349 on test.
  It got every clear and every likely case right on every run, and got the four refer cases right on
  only 1 of their 20 runs.
- **llm_only is the weakest on both splits**, and not only because it misreads documents. On 50 of 175
  test runs and 13 of 50 oot runs, its own verdict contradicted the verdict policy applied to its own
  verified findings. Its verdict didn't follow from what it had found.
- **When rules_only or hybrid cited evidence, the quote was real.** Evidence faithfulness was 1.000 for
  both on both splits.

## 3. Where things broke, stage by stage

### 3.1 Ingest (OCR)

Two scans lost information that mattered.

- **C016 (test).** The lab printed `TSH (Ultrasensitive) 9.8 H µIU/mL`. OCR read it as
  `98H plU/mL`: the decimal point was gone, the flag was stuck to the number, and "µI" became "pl". Both
  systems extracted the row, and both then failed to convert the unit, so the value went nowhere and the
  case ended clear on every run. Funnily enough, the number didn't matter (98 is also above the range);
  the garbled unit did.
- **C057 (oot).** The 2023 prescription prints `Dt. 17-Aug-2023` on the same row as the patient's name.
  OCR dropped it. With no date, the code had no way to know the evidence was about 3 years 3 months old.
  More on why that mattered in 3.4.

My oot readability check didn't catch the missing date, because it compared the body lines of each
document and not the header. That's a gap in my own test harness.

### 3.2 Extraction (the LLM)

**Symptoms tagged as conditions.** This was the most common extraction error. The LLM took a symptom
or an unrelated diagnosis and gave it a proposal-form condition:

| Case | Line | Tagged as | Runs |
|---|---|---|---|
| C054 (oot) | c/o giddiness, heaviness of head | lipids | 1 of 5 |
| C056 (oot) | c/o occasional chest tightness on exertion | hypertension (3 runs), lipids (1 run) | 4 of 5 |
| C058 (oot) | c/o tingling in both feet | diabetes | 4 of 5 |
| C060 (oot) | Dengue fever with thrombocytopenia | lipids | 5 of 5 |
| C003 (test) | admission for loose motions and vomiting | diabetes | 1 of 5 |
| C007 (test) | c/o fatigue, weight gain x 3 months | thyroid | 1 of 5 |
| C025 (test) | Acute febrile illness (viral), resolved | diabetes | 4 of 5 |
| C050 (test) | admission for cough and breathlessness | diabetes | 1 of 5 |
| C008 (test) | Imp: PCOS | lipids | 5 of 5 |

In C058, C003, C007 and C025 the verdict was already likely for other reasons, so the damage was to the
evidence, not the outcome. C058 is a good example: the verdict was right, but the diabetes finding came
from the tingling line rather than "on OHA x 3 yrs". In C060 (3 of 5 runs) and C050 (1 run), the wrong
tag was the only thing that made the verdict likely: the right answer for the wrong reason. Where it did
change the verdict, it pushed towards accusing the applicant: C056 became likely on 4 of 5 runs, C008 on
all 5 and C054 on one, when all three should have been refer.

**Where hybrid's dangerous misses on test came from.** All 7 of the 60 likely case-runs it called clear
were lost at extraction, on text that ingest had read correctly:

- **C022, runs 1–4.** "Advised low-fat diet and regular exercise for high cholesterol" was tagged
  hypertension on all 5 runs, so my cholesterol-advice rule never applied. On run 0 the LDL 168 row
  still gave a numeric finding (refer). On runs 1–4 the LLM named that fact "Lipid profile", which
  isn't a lab alias, so nothing was left.
- **C050, runs 1 and 3.** `k/c/o HTN x 5 years on Tab. Zyquorel 40 (Telmisartan 40 mg) OD.` was
  extracted only as the drug, marked suspected, so it implied nothing, and the admission wasn't
  extracted. The scan wasn't the problem: OCR read that line correctly.
- **C003, run 1.** `Known case of Type 2 DM x 4 years, on OHA.` came back with no condition tag, and
  the admission wasn't extracted.

In C022 and C003 my lexicon names the right condition in the quoted text. But the cross-check only
looks at diagnoses, not advice, and it never fills in a missing tag, so neither was caught. On test
the dangerous misses came from the LLM's reading; on oot, most losses happened outside the LLM.

**"h/o" read as family history.** In C057, `h/o hypothyroidism x 2 yrs` was extracted with
assertion `family_history` on all 5 runs, so the explicit evidence vanished. "h/o" means the patient's
own history. Test case C004 (`H/o HTN, irregular with medication`) was also missed on all 5 runs, but
not for the same reason: the line was tagged as negated on 3 runs and given no condition on the other 2.

**The range ended up in the unit field.** On the new lab_d layout, where each row prints as three lines
(name, value, `[range] unit`), the LLM sometimes put the whole `[4.0 - 5.6] %` into the unit. In C052
that happened to all 30 lab facts across 5 runs, and in C057's lab report to all 10. On C055, the same
template, it happened to none of 20. So it isn't the template alone. When it happens, every value on the
page becomes unreadable to the code. C052 still ended clear, which was correct, but only because nothing
on that page was abnormal. Its HbA1c risk note was lost.

**Inconsistent reads.** "on OHA x 3 yrs" (C058) was extracted as a medication with no condition on all
5 runs, so it never implied diabetes. "Deranged LFTs" (C060) was extracted on only 2 of 5 runs, with no
value, and never produced a liver finding.

### 3.3 Normalise and the knowledge files (the code)

This is the part that surprised me most. In each of these, hybrid extracted the fact correctly on every
run, and the code couldn't use it:

- **C055: an alias it didn't know.** `FBG 7.3 (H) [3.9 - 5.5] mmol/L` was extracted perfectly, unit
  included. But the fasting glucose aliases are FBS, FPG, Fasting Blood Sugar, Fasting Plasma Glucose and
  Glucose Fasting. "FBG" isn't there, so the code had no threshold and the value was never rated. 7.3 mmol/L
  is above the diabetes cut-off. The case ended clear on all 5 runs instead of refer.
- **C054: a unit spelled differently.** `BP 156/98 mm of Hg` was extracted every time. The unit check
  only fixes case and spacing, so "mm of Hg" never matches "mmHg". A hypertensive reading ended up clear
  on 4 of 5 runs; the fifth was likely only because of the giddiness line.
- **C059: dosing notation.** "1-0-0 x 1 mth" wasn't recognised as a regular dose: "1-0-0" isn't one of
  the known frequencies, and the course parser reads "month" but not "mth". So there was no medication
  finding. I expected this one, which is why I needed a label override for it.

**The cross-check that only works in one direction.** The lexicon cross-check lets the lexicon override the LLM's
condition tag. But it only acts when the quoted text names exactly one form condition and the LLM picked a
different one. It never removes a tag. A symptom line names no form condition, so the LLM's guess always
stands. C008 is the sharpest case: "PCOS" *is* in my lexicon, in the `other` group, which exists to say
"this is a condition, but not one on the form". The cross-check ignores that group, so the LLM's "lipids"
tag got through.

### 3.4 The silent defaults

Two behaviours were never decided in my verdict policy. Each one is a code default, and each one picks a side:

1. **If the code can't interpret a value, it effectively disappears.** It's kept with status "unknown",
   which gives no finding and no risk note, and a case with no findings is clear. C055 printed an "(H)"
   flag next to its value, and C016's OCR text still had an "H" after the number, yet both ended clear. A
   human underwriter who couldn't read a flagged result would ask about it, not wave it through.
2. **If the code can't find a date, the evidence is never treated as old.** Undated evidence is never
   marked stale. That's how C057's three-year-old prescription became a likely non-disclosure instead of
   a refer. My label was right. Both rules_only and hybrid got it wrong for the same reason, because they
   share the code.

I think these two defaults are the most important finding in the project. Fixing a parser fixes one
case. Deciding which way to fail when the system is unsure fixes a whole class of cases.

### 3.5 Scoring

**C059** is a case where hybrid did better than the metric shows. It linked the invented brand
"Zyquorel" to "Composition: Telmisartan 40 mg" on the next line, and found the hypertension evidence on
all 5 runs. rules_only missed it, and that was its one dangerous miss on oot. But hybrid quoted the brand
line, while my label anchors on the generic name, so the finding counts as a miss plus an extra. I've
left the metric as recorded. Finding recall and precision for hybrid on oot are understated by this
case.

## 4. What I'd change (not implemented)

None of this was done. The test and oot sets have now been looked at closely, so any fix measured on
them would be measured on data I've already seen. A v2 needs a new held-out set.

Some figures in this table are what-ifs: scripts/whatif_proposals.py replays the frozen verdict policy on
the saved traces. They are not evaluation results.

| Change | Cases it should fix | What it could break |
|---|---|---|
| A flagged or unconvertible value for a known test becomes an "unresolved" finding that caps at refer, instead of disappearing | C016 (5 runs) and C054 (4 runs) (what-if); C055 too, once FBG is known | More refers. On these runs C052 (5 runs, its unit problem) and C051 (4 runs, a normal BP written in "mm of Hg") would have become refer, which is wrong (what-if) |
| Undated evidence on a question with a look-back window is treated as stale (cap at refer), instead of never going stale | C057, all 5 runs (what-if) | A recent document whose date OCR misses would drop from likely to refer, the safer direction |
| Let the cross-check remove a condition tag when the line names no form condition, or only an `other` term | Verdict: C008 (5 runs), C056 (4 runs). Evidence only: C003, C007, C025, C058, C060 (runs 0 and 2) (what-if) | On these runs it would also turn C060 (3 of 5 runs) and C050 (1 run) from likely into clear, because the wrong tag was all they had, and C054 run 1 would go from likely to clear, still wrong (what-if). Real diagnoses written in words my lexicon doesn't have would be lost too. The lexicon becomes load-bearing |
| Add the missing knowledge: "FBG", "mm of Hg", "1-0-0 / 0-0-1" dosing with "x 1 mth" courses, "on OHA" | C055, C054, C059, C056, C058 | Nothing much, but each is a patch for a case I've already seen, which is exactly how rules_only overfit |
| When the unit field holds a `[range] unit`, split it, or fall back to the unit in the quote | C052, C057's lab report | Low risk |
| Add "h/o = patient's own history" to the extraction prompt, with an example | C057 | Needs a re-check on dev that family-history traps still work |
| Include header dates in the readability check | Would have flagged C057 before the run | None |

If I could only do two, I'd do the first two. They're about failing safely, and they'd help on documents
I haven't seen yet.

## 5. Limits of this evaluation

- **Small numbers.** The oot set has 10 cases, so one case moves accuracy by 10 points. The test set has
  35. Rules vs hybrid on oot is a tie, not a result.
- **Synthetic data, one author.** I wrote the templates, the documents and the labels. The oot set was
  drafted in a new session after the systems were frozen, and I didn't open the system code, prompts or
  knowledge files in it. But it's still my idea of what a new layout looks like.
- **Invented brands.** No system can know an invented brand name, so a brand-only prescription can't be
  tested here. C059 links brand and generic across two lines instead.
- **Label overrides.** Four oot labels (C055, C056, C058, C059) needed an override, because my validator
  shares its knowledge files with the systems. The overrides only change what the label checker accepts.
  The systems never see them, and the oot report lists all four.
- **One local model.** Everything ran on qwen2.5:7b-instruct in Ollama. A larger model might extract
  better, but most of the oot losses happened after extraction, so I wouldn't expect it to fix them.