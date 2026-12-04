# Prompt changelog

What changed in each prompt, and why. All tuning on the dev split only. All data is synthetic. Not medical advice.

## extract.md (hybrid, stage 2)

| Version | Change | Reason |
|---|---|---|
| extract-v1 | First version: copy facts as printed; no judgement, no units, no drug knowledge. | M4 start. |
| extract-v2 | Output JSON schema appended to the system message. | Condition-enum mistakes (hypothyroidism tagged as hypertension). |
| extract-v3 | Facts listed before header fields. | Header-first ordering left dates null. |
| extract-v4 | Removed "proposal-form" wording and the age example from the prompt. | Prompt-leak review (Decision 77). |
| extract-v5 | Added "keep facts separate" (one quote per fact). | C043's discharge summary collapsed into one three-line fact under v4 (Decision 78). Last change in M4; frozen for M5 (Decision 80). |

## llm_only.md (llm_only baseline)

| Version | Change | Reason |
|---|---|---|
| llm-only-v1 | The M1 prompt rewritten with §6 in words: which questions count (answered "no" only), strength definitions, what is not evidence, look-back windows, and verdict rules. No thresholds table, no drug map (Decision 84). Output schema `LLMCaseOutput` (findings before verdict). | M5 baseline. At most one revision is allowed (Decision 80). |
