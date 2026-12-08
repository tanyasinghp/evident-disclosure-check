# Evident: design

> All data in this project is synthetic. Every lab, clinic, hospital, doctor, patient and brand name is
> invented. Nothing here is medical or underwriting advice.

This document explains how Evident is built and why. For what happened when I tested it, read
`reports/failure_analysis.md` and the two evaluation reports in `reports/`.

## 1. The problem

When someone buys health or life insurance in India, they fill in a proposal form: do you have diabetes,
high blood pressure, a thyroid problem; are you on regular medication; have you been hospitalised; do you
use tobacco. Many proposals come with medical documents attached, such as lab reports, prescriptions and
discharge summaries.

An underwriter has to check whether those documents contradict the form. A "no" to diabetes sits badly
next to a prescription for metformin, or an HbA1c of 8.2. Doing this by hand is slow. Getting it wrong
is costly in both directions: miss a gap and the insurer prices the risk wrongly; accuse someone of
hiding something they didn't hide and you've treated an honest customer as a liar.

Evident reads the documents, compares them with the form, and gives one of three verdicts:

| Verdict | Meaning |
|---|---|
| **clear** | Nothing in the documents contradicts the form |
| **refer** | Something needs a human look, but it isn't clear-cut evidence of a gap |
| **likely_non_disclosure** | The documents clearly show something the form denies |

Every finding comes with the exact text from the document that supports it, so an underwriter can check
it in seconds.

## 2. The main design decision: the LLM reads, the code decides

The pipeline uses an LLM for exactly one job: reading messy documents and pulling out facts. Everything
after that, including interpreting values, applying medical thresholds, checking dates and deciding the
verdict, is plain, testable code.

I did it this way for three reasons:

- **Underwriting rules have to be consistent and auditable.** "An HbA1c of 6.5% or more is in the
  diabetes range" should give the same answer every time, and anyone should be able to read the rule.
  Code does that. A prompt doesn't.
- **LLMs are good at reading and bad at applying policy.** The llm_only baseline reads the documents
  and decides the verdict in one call. In 50 of 175 test runs, its verdict was not the one the policy
  gives on its own verified findings. The verdict didn't follow from what it had found.
- **Every claim has to be checkable.** The LLM must quote the document. Code verifies each quote against
  the document text before the finding can count.

The trade-off is that the code only knows what I've taught it. The failure analysis shows that three of
hybrid's four out-of-template misses were lost outside the LLM: two in the knowledge files, and one in
OCR combined with how the code treats undated evidence.

## 3. The pipeline

```
documents ──▶ ingest ──▶ extract ──▶ normalise ──▶ compare ──▶ verify ──▶ decide ──▶ verdict
              (code)     (LLM)       (code)        (code)      (code)     (code)
```

**Ingest.** PDFs are read as text. Scanned pages go through Tesseract OCR after binarisation. A page with
too little readable text or too low OCR confidence makes the document "unreadable". An unreadable
document isn't sent to the LLM, and the case can't come out better than refer: the system can't call a
case clear when it couldn't read part of it. A case that already has stronger evidence keeps its
verdict.

**Extract (LLM).** A local model (qwen2.5:7b-instruct through Ollama) reads each document and returns
structured JSON: a list of facts (lab results, diagnoses, medications, advice, hospitalisations, habits),
each with a verbatim quote. On diagnoses and advice it also tags the condition and whether the text
asserts it, negates it, suspects it or describes family history. The model copies the date and the
patient's age as printed, and code parses them. If the reply still doesn't fit the schema after one
retry, the document is marked failed, and the same refer floor applies.

**Normalise (code).** This is where most of the domain knowledge lives:

- Lab results are matched to known tests by alias, converted to a canonical unit (mmol/L to mg/dL, for
  example), and compared with thresholds.
- Medications are matched against a drug-to-condition map, with an ambiguity level for each drug.
- The LLM's condition tag on a diagnosis is checked against a lexicon of condition terms. If the quoted
  text names exactly one proposal-form condition and the LLM picked a different one, the lexicon wins.
  If the text names none, or more than one, the LLM's tag stands.
- Medication lines are checked for whether they're regular, current, or a supplement.
- Evidence is checked against each question's look-back window. Old evidence is marked stale.

**Compare (code).** Each normalised fact becomes a finding for every condition it implies. Code sets the
finding's strength from the fact's kind (section 4) and marks stale evidence. Admissions more than 5
years old are left out. Findings for questions the applicant answered "yes", or that aren't on the form,
are set aside: if they declared it, it isn't a gap. Borderline values become risk notes here.

**Verify (code).** Every quote must appear in the document it cites: exactly, after normalising case,
dashes and spacing, or with a fuzzy match score of at least 90. A finding counts only if all of its quotes
pass. This is deliberately strict.

Findings set aside at compare or verify stay in the output with the reason, for audit. The verdict
ignores them.

**Decide (code).** The verdict policy turns the remaining findings into a verdict (section 4).

## 4. The verdict policy

The policy has three ideas.

**Strength comes from the kind of evidence:**

| Strength | Evidence | Example |
|---|---|---|
| explicit | A diagnosis, a hospitalisation, a tobacco habit, a drug whose written indication names the condition, or advice that prescribes a drug for it | "k/c/o T2DM x 2 years" |
| explicit | For the medication question: a drug on a regular schedule that's current at the proposal date (not a routine supplement) | "1 OD x 30 days" |
| implied | A drug in the drug map, with no written indication | "Tab. Metformin 500 mg" |
| numeric | A lab value or vital sign that code rates abnormal: past a fixed cut-off, or outside the lab's printed range for TSH and ALT | "FBS 142 mg/dL" |

Only text that asserts the condition counts. Negated, suspected and family-history mentions give no
finding.

**Strength and certainty decide the verdict.** The medication question is handled separately, so in
order:

- **likely_non_disclosure** when a question answered "no" has explicit evidence, or a drug with low
  ambiguity (levothyroxine means a thyroid condition), and at least some of that evidence isn't stale.
- **refer** when the only evidence is a number, or a drug that could be for several things (metformin
  in a woman aged 15 to 45 may be for PCOS), or when explicit or low-ambiguity evidence is all stale.
  It's also refer when the only finding is undeclared regular medication.
- **clear** when nothing survives.

If a document couldn't be read or its extraction failed, clear becomes refer. A stronger verdict stays
as it is.

A single high reading isn't a diagnosis, so it gets a refer, not an accusation. And the system never
decides clear on a case it couldn't fully read.

**Borderline values become risk notes, not findings.** A prediabetic HbA1c or a high-normal BP that was
never diagnosed or treated isn't a disclosure gap, but an underwriter would want to know. These show up
as notes, only for questions answered "no", and they don't change the verdict.

A few rules I had to make explicit along the way:

- **Advice** counts as explicit evidence only if it prescribes a drug for the condition, or if it's
  about high cholesterol. The cholesterol exception follows the question's wording: it asks whether
  a doctor has *told* you your cholesterol is high, and advice about it means one did. "Monitor
  BP at home, reduce salt" implies nothing.
- **The written indication wins over the drug map.** If it names a different condition ("Metformin — for
  PCOS"), the drug implies nothing for diabetes, though it can still count as regular medication. If it
  names a proposal-form condition ("for HTN"), that's explicit evidence, even for a drug that isn't in
  the map.
- **"No known DM / HTN"** is a negation, **"?DM"** is a suspicion, and **"family h/o diabetes"** is
  family history. None of them counts.

## 5. The knowledge files

All domain knowledge sits in five YAML files, so it can be reviewed without reading code:

| File | Contents |
|---|---|
| `lab_thresholds.yaml` | Tests, aliases, canonical units, normal / borderline / abnormal bands, or the printed-range rule for TSH and ALT |
| `unit_conversions.yaml` | Conversion factors: glucose and cholesterol mmol/L to mg/dL, HbA1c IFCC to NGSP, and TSH µIU/mL to mIU/L (same number) |
| `drug_condition_map.yaml` | 16 drugs, the condition each implies (none for 4 of them), and how ambiguous that is |
| `questions.yaml` | The proposal-form questions, their look-back windows, and the medication rules: dosing frequencies, minimum course, the 90-day currency rule, excluded supplements |
| `conditions.yaml` | Condition terms used to read written drug indications and for the lexicon check, tobacco habit terms, and non-form conditions such as PCOS |

I checked every threshold against published guidance, and each entry records its source: ADA 2025 for
glucose and HbA1c, ESH 2023 for blood pressure, NCEP ATP III for lipids, ATA for the TSH fallback range,
ACG 2017 for liver enzymes, and NGSP for the HbA1c conversion. A few choices worth knowing about:

- **Blood pressure follows ESH 2023 (hypertension from 140/90) rather than ACC/AHA 2017 (from 130/80).**
  I chose ESH because its threshold keeps a single reading in the 130s from counting as evidence of
  hypertension. Readings with a systolic of 130–139 or a diastolic of 85–89 (and neither at 140/90 or
  above) still show up as a high-normal risk note, so the underwriter sees them without the case being
  escalated.
- **For post-meal glucose I apply the ADA's 2-hour OGTT thresholds (140–199 borderline, 200 and above
  abnormal)**, even though a post-meal test is a different test. Indian labs often report a post-meal
  sugar, but there's no diagnostic cut-off made for it, so I used the nearest standard one.
- **ALT and TSH use the lab's own printed range** where there is one, with a fallback range when there
  isn't (TSH 0.4–4.0, ALT upper limit 40). The ALT fallback is more lenient than ACG's sex-specific limits,
  and the borderline band (above the upper limit, up to twice it) is my own rule.
- **The drug map grades ambiguity.** Levothyroxine, the ARBs (telmisartan, losartan), the sulfonylureas,
  the gliptins and insulin are low. Amlodipine and the statins are medium. Metformin is high-ambiguity for
  women aged 15 to 45, because of PCOS, and low for everyone else, because the diabetes question also covers
  "high blood sugar". Clopidogrel, low-dose aspirin (150 mg or less), salbutamol and budesonide imply no
  proposal-form condition and can only count as regular medication.

## 6. Known coverage limits

These are deliberate gaps, not oversights:

- **Drugs not in the map:** ramipril, enalapril, metoprolol, atenolol, cilnidipine, chlorthalidone,
  hydrochlorothiazide, dapagliflozin, empagliflozin, pioglitazone, voglibose, teneligliptin,
  fenofibrate and carbimazole. A prescription for any of these produces no implied finding, unless the
  line also states what it's for. It can still count as regular medication.
- **Brand names.** The map uses generic names. Real Indian prescriptions often print only the brand. A
  production system would need a brand-to-generic table. I couldn't test this properly, because the
  brands in this dataset are invented and no system could know them.
- **Aliases and spellings.** The out-of-template run hit four missing ones: "FBG" for fasting glucose,
  "mm of Hg" for mmHg, once-daily dosing written as "1-0-0" or "0-0-1" with the course as "x 1 mth",
  and "on OHA" for oral diabetes drugs. Real documents will have many more.
- **Undated and uninterpretable values.** Undated evidence is never marked stale, so an old document
  that has lost its date counts as recent. The exception is the medication question, where an undated
  prescription doesn't count as current. A value the code can't interpret (an unknown test name or an
  unknown unit) is kept with status "unknown", which gives neither a finding nor a risk note. Both are
  discussed in the failure analysis as the most important things to change.

## 7. The baselines

To know whether the LLM is earning its place, Evident is compared with two baselines:

- **rules_only** swaps the LLM extractor for a regex extractor. Everything after extraction is the same
  code as hybrid, so the comparison isolates the extractor. It's deterministic, so it runs once.
- **llm_only** sends the LLM the same document text hybrid sees, plus the proposal date, the applicant's
  age and sex, and the declarations, in one call per case. The prompt describes the verdict policy in
  words but gives it no threshold table or drug map. I take its verdict as given. If the reply doesn't
  fit the schema after one retry, the verdict is refer. Its findings go through the same declaration
  filter and quote check as hybrid's, for the finding metrics only.

## 8. How I evaluated it

### The dataset

Every case is written as a YAML spec: the proposal form, the documents' content, and the expected
verdict and findings with their anchor text. Code renders the documents to PDF from HTML templates, and
degrades some into scanned images (skewed, low contrast, handwriting-style). Rendering is deterministic,
and a manifest of file hashes proves it. Labels are generated from the specs and never edited by hand. A
validator checks every spec against the policy before it's used.

- **50 cases** over 6 templates (three lab layouts, two prescription layouts, one discharge summary),
  split 15 dev and 35 test. They cover clean cases, explicit gaps, numeric-only gaps, drug-implied gaps,
  ambiguous cases, unit traps and noisy scans, plus traps like negations and family history.
- **10 out-of-template (oot) cases** on 3 new layouts that no system was built against.

### Keeping myself honest

The easiest way to get a good number is to tune on the data you report. I set up a few guards against
that:

- **I tuned on dev only.** The test split was run once.
- **I froze the systems before the final runs.** A manifest records the hash of every file that can
  change a system's output: the pipeline code, both prompts, the knowledge files, the baselines, the
  input adapter and the config. The evaluation runner refuses to run test or oot unless the freeze tag
  points at the manifest's commit, the working tree is clean, and every hash matches. The freeze is
  tagged in git (`m6-freeze`). A second tag (`m6-freeze-2`) took two data-generation files out of the
  hashed set so the oot specs could be added. A test checks that every remaining hash is unchanged and
  that no system file imports the two removed files. The scoring code isn't hashed, but each run records
  the commit it ran at.
- **I wrote the oot set after the freeze, in a new session** that didn't open the system code, prompts,
  knowledge files or test specs. It used the knowledge files only by running the label validator. That
  way the new documents weren't unconsciously written to suit the systems.
- **Documents weren't bent to fit the labels.** The label validator shares its knowledge files with the
  systems, so in four oot cases it couldn't recognise a correct label: "FBG" as a lab name, once-daily
  dosing written as "1-0-0" or "0-0-1", and "on OHA". Instead of rewriting those documents until the
  validator accepted them, which would have made them easier for the systems too, I added narrow,
  written-down label overrides. They're allowed only in oot specs, each must actually be needed, and
  every override is listed in the oot report. The systems never see them.
- **Test, then oot, then no fixes.** Both results are final as committed (tag `m6-results`).
- **Every number in the reports is computed from saved run files.** Nothing is typed in by hand.

After the results, I edited some code comments and docstrings to remove references to my private
planning notes. Behaviour is unchanged: the code's syntax trees (ignoring docstrings), the parsed
knowledge files and the JSON schemas sent to the model are all identical. The exact code behind the
results is at the m6-results tag.

### Metrics

- **Verdict accuracy**, mean and standard deviation over 5 seeded runs for the LLM systems. rules_only
  is deterministic and runs once.
- **Dangerous misses:** a likely_non_disclosure case called clear. This is the costliest error.
- **False flags:** a clear case called likely_non_disclosure. This is the error that wrongs an honest
  applicant.
- **Refer rate:** the share of case-runs sent to a human.
- **Consistency across seeds:** the share of cases that get the same verdict on all 5 runs.
- **Finding recall and precision.** Each case is labelled with at most one expected finding per
  question, tied to an anchor: the strongest piece of evidence for it. A predicted finding matches if it
  has the same question and condition and its quote fuzzy-matches the anchor with a score of at least
  80. If a question has several findings tied at the highest strength, matching any one of them is
  enough. Precision counts one predicted finding per question.
- **Evidence faithfulness:** the share of cited quotes that pass the same quote check as verify,
  measured before unverified findings are set aside.
- **Latency** (median and 95th percentile per case, including ingest) and **mean tokens** per case.

### Run settings

qwen2.5:7b-instruct through Ollama, temperature 0.2, seeds 42 to 46, an 8192-token context, and up to
4096 output tokens. Each LLM system runs once per seed, to measure how much the verdict moves with the
seed. Along the way I found that a fixed seed is nearly, but not fully, deterministic across Ollama
sessions. All model calls stay on the local machine. In a real deployment these would be people's health
records.

## 9. What I'd do differently

The short version, from the failure analysis:

1. **Fail towards refer when unsure.** A flagged or unreadable value, or undated evidence on a question
   with a time window, should cap at refer, not disappear or count as current.
2. **Let the lexicon remove the LLM's condition tags, not just swap them.** The LLM's most common
   extraction error was tagging a symptom as a condition, and the current check can't undo it. In a
   what-if replay on the saved runs, this change on its own would also have turned four correct likely
   case-runs into clear, because the wrong tag was all they had, so the lexicon has to grow first.
3. **Treat the knowledge files as the product.** Aliases, unit spellings and dosing notations are where
   the system met real variety and lost. They need to grow from real documents, with their own tests.
4. **Build a bigger out-of-template set before tuning anything.** Ten cases showed the problem but
   can't measure a fix.