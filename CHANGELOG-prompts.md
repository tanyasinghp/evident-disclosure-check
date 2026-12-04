# Prompt changelog

Prompts are tuned on the dev split only (SPEC §2.6). Each entry names the run that motivated it.
All data is synthetic. Not medical advice.

## extract.md

- **extract-v1** (2026-11-24): first version.
- **extract-v2** (2026-11-24), from dev run `runs/extract_dev_20261124-222317` (k=1):
  - hospitalisation: quote the "Admitted on ..." sentence and copy the admission date. C043's admission
    produced no hospitalisation fact.
  - The output JSON schema is now appended to the system message at render time (`extract.system_message`),
    so the model sees the allowed `condition` values. Under v1 "Dx: Hypothyroidism" (C024) and
    "Mother — hypothyroid" (C032) were tagged `hypertension`. The schema is generated from the Pydantic
    model and is not part of extract.md, so the prompt-leak test still covers extract.md alone.
  - Code changes in the same step (not prompt): every LLM field is required (nullable), because Ollama's
    grammar let the model omit optional fields (C033 lost its document date and age); and
    `normalise.line_in_document` checks single lines before line pairs (it had joined a neighbouring drug
    line, mapping Cefixime to diabetes in C043).
- **extract-v3** (2026-11-24), from dev run `runs/extract_dev_20261124-222912` (k=1):
  - Document date accuracy fell from 15/16 (v1) to 10/16: with header fields required and first, the model
    wrote `document_date: null` before reading the document (C010, C013, C017, C021, C024, C032-D1; all
    print "Date: ..."). The schema now lists `facts` first and the header after, and the prompt says to fill
    the header after the facts and where dates are usually labelled.
  - `indication`: the required field was filled with dosing text and once with invented text
    ("— for c/o weight gain x 6 months", C021, whose line has no "for"). The prompt now says dose, timing and
    duration are not an indication. Code change in the same step: an extracted indication counts only if
    its text appears in the drug's own line (`normalise.written_indication`); otherwise it is ignored and noted.
- **extract-v4** (2026-12-01), no new run motivated it; test-driven wording change:
  - "The proposal-form condition the fact is about" → "The condition the fact is about". The extractor
    does not need to know a proposal form exists (Decision 67; `test_rendered_prompt_has_no_form_data`).
  - Schema: model docstrings (`description`) are stripped before the schema is appended to the system
    message. The example age "52 Y" became "<age> Y": it matched C012's applicant age in the
    rendered-prompt test (a coincidence, but the prompt should carry no ages). Leak tests now scan the full system message (extract.md + schema) with only the `condition`
    enum list removed.
  - v3 dev run for reference: `runs/extract_dev_20261125-002813` (k=1).
- **extract-v5** (2026-12-01), from dev run `runs/extract_dev_20261201-232144` (v4, k=1):
  - New rule: keep facts separate. Each quote covers one fact (one line, one table row, or a drug line with
    its dosing line); never a heading or several lines that state different facts. Under v4, C043's discharge
    summary came back as a single diagnosis fact whose quote spanned three lines; its admission ("Admitted
    on 08-Dec-2025 ..."), drug lines and advice were lost. Under v3 the same seed gave all six facts.
  - Code change in the same step (not prompt): normalise strips a standalone H/L flag token from the unit
    (C047 under v4: value "64", unit "H U/L", so ALT could not be converted; Decision 79).
  - Frozen for M5 (Decision 80): hybrid M5 runs replay `runs/extract_dev_20261201-233900` (v5, k=5).

## llm_only.md (baselines/prompts/llm_only.md)

- **llm-only-v1** (2026-12-04): the M1 prompt (experiments/mini/prompt.md) rewritten with SPEC §6 in words:
  only questions answered "no" count; strength definitions (explicit, implied, numeric, Q_MEDS); what is not
  evidence (negated, suspected, family history, lifestyle/monitoring advice alone, a written purpose naming
  another condition); look-back windows; verdict rules. No thresholds table and no drug map (Decision 84; a
  test checks that no drug alias and no lab band boundary appears in the system message). Output schema
  `LLMCaseOutput` (findings before verdict), appended to the system message with descriptions stripped.
  At most one revision in M5 (Decision 80).
- **llm-only-v2** (2026-12-04), from dev run `runs/m5_dev_llm_only_20261204-125002` (v1, k=5). The one allowed
  revision (approved at the M5 checkpoint); the prompt is frozen after this, no v3.
  - numeric: a normal or borderline value is not a finding, and a lab's printed flag ("H", "L", "*") is not a
    finding by itself. Under v1, normal and borderline values flagged by the lab were cited as numeric
    findings in clear cases (19/25 clear case-runs flagged likely).
  - New "How to decide" section: go through each question answered "no" one at a time; then decide the
    verdict from the findings; before answering, check the verdict against its own findings. Under v1 the
    verdict disagreed with §6.3 applied to its own verified findings in 27/75 runs.
  - No dev case, drug name or threshold is named (tests check drug aliases, lab band boundaries and case ids).
