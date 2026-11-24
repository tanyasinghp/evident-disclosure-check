# M3 render check

> All data is synthetic. Not medical advice. Every number below is computed from `runs/render_check_20261124-160209/results.json` by `scripts/render_check.py`.

## Rendered-anchor check (clean PDFs)

Text extracted with PyMuPDF, whitespace-collapsed (Decision 24). An anchor counts as found if it appears in the text of the document that contains it in the spec.

- Anchors checked: 62 (51 findings, 11 risk notes) across 43 documents
- Found: 62 / 62

Missing anchors: none.

## OCR anchor recovery on scans (Tesseract 5.5.4, --psm 4)

Reported only, never a test failure. Exact = whitespace-collapsed substring; fuzzy = the quote check used for evidence (normalised substring, else rapidfuzz partial_ratio ≥ 90).

| Scan | Profile | Anchors exact | Anchors fuzzy | Content strings exact | Content strings fuzzy |
|---|---|---|---|---|---|
| C010-D1 | handwritten_style | 1 / 1 | 1 / 1 | 7 / 8 | 8 / 8 |
| C016-D1 | low_contrast | 0 / 1 | 0 / 1 | 0 / 15 | 0 / 15 |
| C050-D1 | skewed_scan | 2 / 2 | 2 / 2 | 14 / 15 | 14 / 15 |

### Per anchor

| Scan | Kind | Anchor | Exact | Best score |
|---|---|---|---|---|
| C010-D1 | finding | `BP: 150/96 mmHg` | yes | 100.0 |
| C016-D1 | finding | `TSH (Ultrasensitive) 9.8` | no | 0.0 |
| C050-D1 | finding | `k/c/o HTN x 5 years on Tab. Zyquorel 40 (Telmisartan 40 mg) OD.` | yes | 100.0 |
| C050-D1 | finding | `Admitted on 16-Jun-2026` | yes | 100.0 |
