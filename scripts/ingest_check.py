"""Ingest check (M4): readability fixtures and scan OCR, raw vs binarised (Decisions 59-61).

Decision 60: the binarisation method is decided on the dev scan (C010) and the fixtures only. The
test scans are added once, afterwards, with --test-scans; the method is not changed because of them.

Writes runs/ingest_check_<ts>/results.json and reports/ingest_check.md (computed from that JSON).
All data is synthetic. Not medical advice.
"""

import argparse
import json
from datetime import datetime

from PIL import Image, ImageFilter

from evident.config import REPO_ROOT, load_config
from evident.ingest import binarise, is_readable, ocr_image, ocr_page, alnum_count, PageText
from evident.render import PDF_DIR, SCAN_DIR, collapse, expected_strings, rasterise
from evident.specs import load_all_specs
from evident.verify import check_quote

A4_200DPI = (1654, 2339)
FIXTURE_SOURCE = "C010-D1"   # dev document; its clean PDF page is the source of the blur fixture
BLUR_RADIUS = 6              # SPEC §11 M5


def measure(img: Image.Image) -> dict:
    raw_text, raw_conf = ocr_image(img.convert("L"))
    page = ocr_page(img)
    return {"raw_alnum": alnum_count(raw_text), "raw_conf": _r(raw_conf),
            "bin_alnum": page.alnum, "bin_conf": _r(page.conf), "text": page.text, "raw_text": raw_text}


def _r(x):
    return None if x is None else round(x, 1)


def fixtures() -> dict[str, Image.Image]:
    clean = rasterise(PDF_DIR / f"{FIXTURE_SOURCE}.pdf")[0]
    return {"blank_a4": Image.new("L", A4_200DPI, 255),
            f"{FIXTURE_SOURCE}_clean": clean,
            f"{FIXTURE_SOURCE}_blur{BLUR_RADIUS}": clean.filter(ImageFilter.GaussianBlur(BLUR_RADIUS))}


def anchors_in(spec, doc) -> list[str]:
    lines = [collapse(x) for x in doc.text_lines()]
    out = [f.anchor_text for f in spec.expected.findings] + [r.anchor_text for r in spec.expected.risk_notes]
    return [a for a in out if any(collapse(a) in line for line in lines)]


def scan_row(spec, doc) -> dict:
    pages = sorted(SCAN_DIR.glob(f"{doc.doc_id}-p*.png"))
    per = [measure(Image.open(p)) for p in pages]
    row = {"case_id": spec.case_id, "doc_id": doc.doc_id, "split": spec.split, "pages": len(pages)}
    strings = expected_strings(doc)
    for v in ("raw", "bin"):
        text = collapse(" ".join(m["text" if v == "bin" else "raw_text"] for m in per))
        row[v] = {
            "alnum_min_page": min(m[f"{v}_alnum"] for m in per),
            "conf_min_page": min(m[f"{v}_conf"] for m in per),
            "anchors_exact": sum(collapse(a) in text for a in anchors_in(spec, doc)),
            "anchors_fuzzy": sum(check_quote(a, text).found for a in anchors_in(spec, doc)),
            "content_exact": sum(collapse(s) in text for s in strings),
            "content_fuzzy": sum(check_quote(s, text).found for s in strings),
        }
    row["anchors"] = len(anchors_in(spec, doc))
    row["content_strings"] = len(strings)
    row["readable_bin"] = is_readable(
        [PageText(text="", alnum=m["bin_alnum"], ocr=True, conf=m["bin_conf"]) for m in per], load_config().ingest)
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-scans", action="store_true", help="also measure test-split scans (once, after the decision)")
    args = ap.parse_args()
    cfg = load_config().ingest
    fx = []
    for name, img in fixtures().items():
        m = measure(img)
        page = PageText(text=m["text"], alnum=m["bin_alnum"], ocr=True, conf=m["bin_conf"])
        fx.append({"fixture": name, **{k: v for k, v in m.items() if k not in ("text", "raw_text")},
                   "readable_bin": is_readable([page], cfg)})
    scans = [scan_row(s, d) for s in load_all_specs() for d in s.documents
             if d.render == "scan" and (s.split == "dev" or args.test_scans)]
    run_dir = REPO_ROOT / "runs" / f"ingest_check_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    import pytesseract
    results = {"tesseract": str(pytesseract.get_tesseract_version()), "binarisation": "global Otsu",
               "test_scans_included": args.test_scans, "thresholds": cfg.model_dump(),
               "fixtures": fx, "scans": scans}
    (run_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    write_report(results, run_dir)
    print(json.dumps({"fixtures": fx, "scans": scans}, indent=1))


def write_report(r: dict, run_dir) -> None:
    t = r["thresholds"]
    lines = [
        "# M4 ingest check: readability and scan binarisation",
        "",
        "> All data is synthetic. Not medical advice. Every number below is computed from "
        f"`{run_dir.relative_to(REPO_ROOT)}/results.json` by `scripts/ingest_check.py`.",
        "",
        f"Tesseract {r['tesseract']}, `--psm 4`, 200 dpi. Binarisation: {r['binarisation']} (Decision 60). "
        f"Readability (§6.0) is decided on the binarised OCR only (Decision 59): ≥ {t['min_alnum_per_page']} "
        f"alphanumeric characters and ≥ {t['min_ocr_mean_conf']} mean word confidence on the worst page "
        "(Decision 61). Raw-image numbers are shown for comparison only.",
        "",
        "## Fixtures",
        "",
        "| Fixture | Raw chars | Raw conf | Binarised chars | Binarised conf | Readable |",
        "|---|---|---|---|---|---|",
    ]
    for f in r["fixtures"]:
        lines.append(f"| {f['fixture']} | {f['raw_alnum']} | {f['raw_conf']} | {f['bin_alnum']} | "
                     f"{f['bin_conf']} | {'yes' if f['readable_bin'] else 'no'} |")
    for split in ("dev", "test"):
        rows = [s for s in r["scans"] if s["split"] == split]
        if not rows:
            continue
        lines += ["", f"## {split.capitalize()} scans" + (" (reported once, after the method was fixed on dev)"
                                                       if split == "test" else ""), "",
                  "| Scan | Image | Chars (min page) | Mean conf (min page) | Anchors exact | Anchors fuzzy "
                  "| Content strings exact | Content strings fuzzy |", "|---|---|---|---|---|---|---|---|"]
        for s in rows:
            for v, label in (("raw", "raw"), ("bin", "binarised")):
                x = s[v]
                lines.append(f"| {s['doc_id']} | {label} | {x['alnum_min_page']} | {x['conf_min_page']} | "
                             f"{x['anchors_exact']} / {s['anchors']} | {x['anchors_fuzzy']} / {s['anchors']} | "
                             f"{x['content_exact']} / {s['content_strings']} | {x['content_fuzzy']} / {s['content_strings']} |")
        lines.append("")
        lines.append("Readable on binarised OCR: " + ", ".join(
            f"{s['doc_id']} {'yes' if s['readable_bin'] else 'no'}" for s in rows) + ".")
    (REPO_ROOT / "reports" / "ingest_check.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
