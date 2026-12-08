# Evident

**Checking insurance proposal forms against the medical documents that come with them.**

> All data in this project is synthetic. Every lab, clinic, hospital, doctor, patient and brand name is
> invented. Nothing here is medical or underwriting advice.

When someone in India applies for health or life insurance, they answer questions like "Have you ever
been diagnosed with diabetes?" and often attach lab reports, prescriptions or discharge summaries. An
underwriter then has to check whether those documents contradict the answers. Evident does that check
and gives one of three verdicts:

- **clear:** nothing in the documents contradicts the form
- **refer:** something needs a human look
- **likely_non_disclosure:** the documents clearly show something the form denies

Every finding quotes the exact line it came from, so an underwriter can check it in seconds.

## How it works

A local LLM reads each document and pulls out facts. Everything after that is plain code: matching lab
tests and units, applying medical thresholds, mapping drugs to conditions, checking dates, verifying
every quote against the document, and applying the verdict policy.

```
documents → ingest → extract (LLM) → normalise → compare → verify → decide → verdict
```

I built it this way because underwriting rules have to be consistent and auditable, and in my tests an
LLM deciding the verdict on its own didn't follow the policy reliably. [DESIGN.md](DESIGN.md) explains
the design in detail.

## Results

I compared three systems on synthetic cases:

- **hybrid:** Evident as described above
- **rules_only:** the same pipeline with a regex extractor instead of the LLM
- **llm_only:** one LLM call per case that reads everything and decides the verdict

The test split has 35 cases built on the same six document templates as the development cases. The
out-of-template (oot) split has 10 cases on three new layouts, written after the systems were frozen.
LLM systems ran 5 times with different seeds.

| | rules_only | hybrid | llm_only |
|---|---|---|---|
| Verdict accuracy, test | 0.943 | 0.869 ± 0.023 | 0.417 ± 0.043 |
| Verdict accuracy, oot | 0.600 | 0.620 ± 0.040 | 0.280 ± 0.075 |
| Dangerous misses (likely → clear), test | 0/12 | 7/60 | 5/60 |
| Dangerous misses, oot | 1/3 | 0/15 | 5/15 |
| False flags (clear → likely), test | 0/10 | 0/50 | 11/50 |
| Evidence faithfulness, test | 1.000 | 1.000 | 0.905 |
| Latency per case, median (test) | 2 ms | 23 s | 8 s |

Full reports: [test](reports/eval_test_20261208-1122.md) · [oot](reports/eval_oot_20261208-1319.md)

### What I learned

- **The regex baseline looked best, until the layouts changed.** On the familiar templates it scored
  0.943. On new layouts it fell to 0.600, and its anchor recall dropped from 0.976 to 0.538.
- **The LLM didn't win either.** Hybrid also fell, to 0.620, which ties with rules_only on 10 cases.
  But when I traced the failures, the LLM had mostly read the new documents correctly. Three of hybrid's
  four oot misses were lost outside the LLM: in the knowledge files (an alias it didn't know, a unit
  spelled differently) and in how the code treats a document whose date OCR missed.
- **The LLM alone is the weakest option.** On 50 of 175 test runs, llm_only's verdict didn't follow
  the policy applied to its own verified findings.
- **The quotes held up.** When rules_only or hybrid cited evidence, the quote was real every time.
- **The most important fix is about uncertainty.** When the code can't interpret a value it quietly
  drops it, and when it can't find a date it treats evidence as current. Both choices fail in the wrong
  direction for an underwriter.

The full story, case by case: [reports/failure_analysis.md](reports/failure_analysis.md).

## How I kept the evaluation honest

- I tuned on the development split only, and ran the test split once.
- I froze the systems before the final runs. A hash manifest covers every file that can change a
  system's output, and the evaluation runner refuses to run on test or oot data if anything differs.
- I wrote the oot cases after the freeze, without opening the system code, prompts or knowledge files.
- No fixes after the results. Every number in the reports is computed from saved run files.

The exact code behind the results is at the git tag `m6-results`.

## Running it

I built and ran it on macOS with Homebrew. You'll need:

- Python 3.11 or newer (I used 3.12; `make setup` calls `python3.12` unless you pass
  `PYTHON=python3.11`)
- [Ollama](https://ollama.com) with the model: `ollama pull qwen2.5:7b-instruct` (the reported runs
  used Ollama 0.40.16)
- Tesseract OCR, used for the scanned documents, with its English language data
- Pango, which WeasyPrint needs to render the documents to PDF

The fonts the documents use are bundled in `data/templates/fonts/`.

```bash
# system packages
brew install tesseract pango

# create .venv and install the package with its test dependencies (pip install -e ".[dev]")
make setup

# generate the synthetic documents, scans and labels (deterministic)
make data

# run the tests (tests that need Ollama skip themselves if it isn't running)
make test

# evaluate all three systems on the dev split (needs Ollama)
make eval
```

To reproduce the reported test and oot runs, check out the `m6-results` tag first:

```bash
git checkout m6-results
make data
make eval ARGS="--split test"
make eval ARGS="--split oot"
```

The runner refuses test and oot runs unless the working tree is clean and every system file matches
the freeze manifest. At `m6-results` they do. On the current main branch they don't, because I edited
code comments after the results, so the guard stops the run there.

The reported test run took 1 hour 41 minutes on my machine, and the oot run 32 minutes. A fixed seed is
nearly, but not fully, deterministic across Ollama sessions, so a rerun may differ slightly from the
committed results.

## Repository layout

| Path | What's there |
|---|---|
| `src/evident/` | The pipeline: ingest, extract, normalise, compare, verify, decide |
| `src/evident/knowledge/` | Lab thresholds, unit conversions, drug map, questions, condition terms |
| `src/evident/prompts/` | The extraction prompt |
| `baselines/` | rules_only and llm_only, and the llm_only prompt |
| `config.yaml` | Model, run settings and readability limits |
| `data/specs/` | One YAML file per case: the form, the documents and the expected verdict |
| `data/templates/` | HTML templates and bundled fonts the documents are rendered from |
| `data/labels.json`, `data/splits.json` | Labels generated from the specs, and the dev / test / oot split |
| `data/generated/` | Rendered PDFs, scans and their text (created by `make data`, not committed) |
| `eval/` | Evaluation runner, metrics, report and the freeze manifests |
| `experiments/mini/` | The early mini experiment that shaped the design |
| `scripts/` | Data generation, checks, and the what-if replays |
| `reports/` | Evaluation reports, the failure analysis, and earlier dev-stage checks |
| `runs/` | Saved run outputs behind every reported number |
| `tests/` | Tests |
| `CHANGELOG-prompts.md` | Every prompt version and the dev run that motivated it |

## Limits

This is a proof of concept. The cases are synthetic and written by one person, the oot set is small,
brand names are invented (so a brand-only prescription can't really be tested), and everything ran on
one 7B model. [DESIGN.md](DESIGN.md) lists the known coverage gaps.

---

Built by Tanya Singh.