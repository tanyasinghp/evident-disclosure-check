"""oot readability check (M6, before any oot system run): the §6.0 rule as ingest applies it.

For the oot scan: raw and binarised OCR, anchors and content strings recovered, and is_readable on the
binarised pages (Decisions 59-61), measured with ingest_check.scan_row. For every oot document: alphanumeric
characters on its worst clean-PDF page. Writes runs/oot_readability_<ts>/results.json and
reports/oot_readability.md, computed from that JSON. dev/test documents are not measured here.
All data is synthetic. Not medical advice.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ingest_check import scan_row  # noqa: E402

from evident.config import REPO_ROOT, load_config  # noqa: E402
from evident.render import TEXT_DIR  # noqa: E402
from evident.specs import load_all_specs  # noqa: E402


def main() -> None:
    import pytesseract
    cfg = load_config().ingest
    oot = [s for s in load_all_specs() if s.split == "oot"]
    clean = []
    for s in oot:
        for d in s.documents:
            pages = (TEXT_DIR / f"{d.doc_id}.txt").read_text().split("\f")
            clean.append({"doc_id": d.doc_id, "template": d.template, "pages": len(pages),
                          "alnum_min_page": min(len(re.findall(r"[A-Za-z0-9]", p)) for p in pages)})
    scans = [scan_row(s, d) for s in oot for d in s.documents if d.render == "scan"]
    run_dir = REPO_ROOT / "runs" / f"oot_readability_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    results = {"tesseract": str(pytesseract.get_tesseract_version()), "binarisation": "global Otsu",
               "thresholds": cfg.model_dump(), "clean": clean, "scans": scans}
    (run_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    write_report(results, run_dir)
    print(f"results -> {run_dir.relative_to(REPO_ROOT)}/results.json; report -> reports/oot_readability.md")


def write_report(r: dict, run_dir: Path) -> None:
    t = r["thresholds"]
    low = min(r["clean"], key=lambda c: c["alnum_min_page"])
    lines = [
        "# oot readability check",
        "",
        "> All data is synthetic. Not medical advice. Every number below is computed from "
        f"`{run_dir.relative_to(REPO_ROOT)}/results.json` by `scripts/oot_readability.py`.",
        "",
        f"Thresholds (§6.0): {t['min_alnum_per_page']} alphanumeric characters per page, {t['min_ocr_mean_conf']} "
        "mean OCR word confidence, on the binarised image (Decisions 59-61); the worst page decides.",
        "",
        f"Clean PDFs: {len(r['clean'])} oot documents; lowest page {low['alnum_min_page']} characters "
        f"({low['doc_id']}); below threshold: "
        + (", ".join(c["doc_id"] for c in r["clean"] if c["alnum_min_page"] < t["min_alnum_per_page"]) or "none") + ".",
        "",
        f"## Scans (Tesseract {r['tesseract']})",
        "",
        "| Scan | Pages | Image | Chars (min page) | Mean word conf (min page) | Anchors exact | Anchors fuzzy "
        "| Content exact | Content fuzzy |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for s in r["scans"]:
        for v in ("raw", "bin"):
            x = s[v]
            lines.append(f"| {s['doc_id']} | {s['pages']} | {'binarised' if v == 'bin' else 'raw'} | "
                         f"{x['alnum_min_page']} | {x['conf_min_page']} | {x['anchors_exact']} / {s['anchors']} | "
                         f"{x['anchors_fuzzy']} / {s['anchors']} | {x['content_exact']} / {s['content_strings']} | "
                         f"{x['content_fuzzy']} / {s['content_strings']} |")
        lines += ["", f"{s['doc_id']} readable under §6.0 (binarised): **{'yes' if s['readable_bin'] else 'no'}**.", ""]
    (REPO_ROOT / "reports" / "oot_readability.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
