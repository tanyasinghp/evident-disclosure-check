# M4 ingest check: readability and scan binarisation

> All data is synthetic. Not medical advice. Every number below is computed from `runs/ingest_check_20261124-221446/results.json` by `scripts/ingest_check.py`.

Tesseract 5.5.4, `--psm 4`, 200 dpi. Binarisation: global Otsu (Decision 60). Readability (§6.0) is decided on the binarised OCR only (Decision 59): ≥ 100 alphanumeric characters and ≥ 60.0 mean word confidence on the worst page (Decision 61). Raw-image numbers are shown for comparison only.

## Fixtures

| Fixture | Raw chars | Raw conf | Binarised chars | Binarised conf | Readable |
|---|---|---|---|---|---|
| blank_a4 | 0 | None | 0 | None | no |
| C010-D1_clean | 295 | 92.4 | 295 | 90.5 | yes |
| C010-D1_blur6 | 46 | 24.4 | 88 | 34.1 | no |

## Dev scans

| Scan | Image | Chars (min page) | Mean conf (min page) | Anchors exact | Anchors fuzzy | Content strings exact | Content strings fuzzy |
|---|---|---|---|---|---|---|---|
| C010-D1 | raw | 295 | 93.0 | 1 / 1 | 1 / 1 | 7 / 8 | 8 / 8 |
| C010-D1 | binarised | 295 | 89.9 | 1 / 1 | 1 / 1 | 6 / 8 | 7 / 8 |

Readable on binarised OCR: C010-D1 yes.

## Test scans (reported once, after the method was fixed on dev)

| Scan | Image | Chars (min page) | Mean conf (min page) | Anchors exact | Anchors fuzzy | Content strings exact | Content strings fuzzy |
|---|---|---|---|---|---|---|---|
| C016-D1 | raw | 454 | 88.5 | 1 / 1 | 1 / 1 | 10 / 15 | 10 / 15 |
| C016-D1 | binarised | 455 | 86.7 | 0 / 1 | 1 / 1 | 8 / 15 | 10 / 15 |
| C050-D1 | raw | 586 | 94.6 | 2 / 2 | 2 / 2 | 14 / 15 | 14 / 15 |
| C050-D1 | binarised | 586 | 92.4 | 2 / 2 | 2 / 2 | 14 / 15 | 14 / 15 |

Readable on binarised OCR: C016-D1 yes, C050-D1 yes.
