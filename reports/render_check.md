# M3 render check

> All data is synthetic. Not medical advice. Every number below is computed from `runs/render_check_20261208-111040/results.json` by `scripts/render_check.py`.

## Rendered-anchor check (clean PDFs)

Text extracted with PyMuPDF, whitespace-collapsed (Decision 24). An anchor counts as found if it appears in the text of the document that contains it in the spec.

- Anchors checked: 75 (63 findings, 12 risk notes) across 51 documents
- Found: 75 / 75

Missing anchors: none.

## OCR anchor recovery on scans (Tesseract 5.5.4, --psm 4)

Reported only, never a test failure. Exact = whitespace-collapsed substring; fuzzy = the quote check used for evidence (normalised substring, else rapidfuzz partial_ratio ≥ 90).

| Scan | Profile | Anchors exact | Anchors fuzzy | Content strings exact | Content strings fuzzy | OCR chars (min page) | Mean word conf | Readable (§6.0) |
|---|---|---|---|---|---|---|---|---|
| C010-D1 | handwritten_style | 1 / 1 | 1 / 1 | 7 / 8 | 8 / 8 | 295 | 93.0 | yes |
| C016-D1 | low_contrast | 1 / 1 | 1 / 1 | 10 / 15 | 10 / 15 | 454 | 88.5 | yes |
| C050-D1 | skewed_scan | 2 / 2 | 2 / 2 | 14 / 15 | 14 / 15 | 586 | 94.6 | yes |
| C057-D1 | skewed_scan | 1 / 1 | 1 / 1 | 9 / 10 | 10 / 10 | 303 | 93.8 | yes |

Readability thresholds (§6.0): 100 alphanumeric characters per page, 60.0 mean OCR word confidence. Clean PDF pages: 72; lowest 253 (C033-D1 p1); below threshold: none.

### Per anchor

| Scan | Kind | Anchor | Exact | Best score |
|---|---|---|---|---|
| C010-D1 | finding | `BP: 150/96 mmHg` | yes | 100.0 |
| C016-D1 | finding | `TSH (Ultrasensitive) 9.8` | yes | 100.0 |
| C050-D1 | finding | `k/c/o HTN x 5 years on Tab. Zyquorel 40 (Telmisartan 40 mg) OD.` | yes | 100.0 |
| C050-D1 | finding | `Admitted on 16-Jun-2026` | yes | 100.0 |
| C057-D1 | finding | `h/o hypothyroidism x 2 yrs` | yes | 100.0 |
