# oot readability check

> All data is synthetic. Not medical advice. Every number below is computed from `runs/oot_readability_20261208-111041/results.json` by `scripts/oot_readability.py`.

Thresholds (§6.0): 100 alphanumeric characters per page, 60.0 mean OCR word confidence, on the binarised image (Decisions 59-61); the worst page decides.

Clean PDFs: 12 oot documents; lowest page 295 characters (C054-D1); below threshold: none.

## Scans (Tesseract 5.5.4)

| Scan | Pages | Image | Chars (min page) | Mean word conf (min page) | Anchors exact | Anchors fuzzy | Content exact | Content fuzzy |
|---|---|---|---|---|---|---|---|---|
| C057-D1 | 1 | raw | 303 | 93.8 | 1 / 1 | 1 / 1 | 9 / 10 | 10 / 10 |
| C057-D1 | 1 | binarised | 303 | 92.0 | 1 / 1 | 1 / 1 | 9 / 10 | 10 / 10 |

C057-D1 readable under §6.0 (binarised): **yes**.

