"""Rendered-anchor check (clean PDFs) and OCR anchor recovery (scans). Reports, never fails on OCR.

Reads data/generated (run `make data` first). Writes runs/render_check_<ts>/results.json and
reports/render_check.md, computed from that JSON.
All data is synthetic. Not medical advice.
"""

import json
import re
import statistics
from datetime import datetime

import pytesseract
from PIL import Image

from evident.config import REPO_ROOT, load_config
from evident.render import SCAN_DIR, TEXT_DIR, collapse, expected_strings
from evident.specs import load_all_specs
from evident.verify import check_quote


def anchors_in(spec, doc) -> list[tuple[str, str]]:
    lines = [collapse(x) for x in doc.text_lines()]
    out = [("finding", f.anchor_text) for f in spec.expected.findings]
    out += [("risk_note", r.anchor_text) for r in spec.expected.risk_notes]
    return [(k, a) for k, a in out if any(collapse(a) in line for line in lines)]


def alnum(t: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]", t))


def ocr_with_conf(png) -> tuple[str, float, int]:
    d = pytesseract.image_to_data(Image.open(png), config="--psm 4", output_type=pytesseract.Output.DICT)
    words = [(w, float(c)) for w, c in zip(d["text"], d["conf"]) if w.strip() and float(c) >= 0]
    return " ".join(w for w, _ in words), (statistics.mean(c for _, c in words) if words else 0.0), len(words)


def main() -> None:
    cfg = load_config().ingest
    specs = load_all_specs()
    clean, scans, pages = [], [], []
    for s in specs:
        for d in s.documents:
            raw = (TEXT_DIR / f"{d.doc_id}.txt").read_text()
            pages += [{"doc_id": d.doc_id, "page": i + 1, "alnum": alnum(t)} for i, t in enumerate(raw.split("\f"))]
            text = collapse(raw)
            for kind, a in anchors_in(s, d):
                clean.append({"case_id": s.case_id, "doc_id": d.doc_id, "kind": kind, "anchor": a,
                              "found": collapse(a) in text})
            if d.render == "scan":
                per_page = [ocr_with_conf(p) for p in sorted(SCAN_DIR.glob(f"{d.doc_id}-p*.png"))]
                ocr = " ".join(t for t, _, _ in per_page)
                ocr_alnum_per_page = min(alnum(t) for t, _, _ in per_page)
                ocr_conf = min(c for _, c, _ in per_page)
                ocr_c = collapse(ocr)
                strings = expected_strings(d)
                anchors = []
                for kind, a in anchors_in(s, d):
                    qc = check_quote(a, ocr_c)
                    anchors.append({"kind": kind, "anchor": a, "exact": collapse(a) in ocr_c,
                                    "fuzzy_found": qc.found, "score": round(qc.score, 1)})
                scans.append({
                    "case_id": s.case_id, "doc_id": d.doc_id, "profile": next(t for t in s.tags if t in
                        ("skewed_scan", "low_contrast", "handwritten_style")),
                    "anchors": anchors,
                    "content_strings": len(strings),
                    "content_strings_exact": sum(collapse(x) in ocr_c for x in strings),
                    "content_strings_fuzzy": sum(check_quote(x, ocr_c).found for x in strings),
                    "ocr_alnum_min_page": ocr_alnum_per_page,
                    "ocr_mean_conf_min_page": round(ocr_conf, 1),
                    "readable": ocr_alnum_per_page >= cfg.min_alnum_per_page and ocr_conf >= cfg.min_ocr_mean_conf,
                    "ocr_text": ocr,
                })
    run_dir = REPO_ROOT / "runs" / f"render_check_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    results = {"tesseract": str(pytesseract.get_tesseract_version()), "psm": 4,
               "thresholds": cfg.model_dump(), "clean_pages": pages, "clean": clean, "scans": scans}
    (run_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    write_report(results, run_dir)
    print(f"results -> {run_dir.relative_to(REPO_ROOT)}/results.json; report -> reports/render_check.md")


def write_report(r: dict, run_dir) -> None:
    clean = r["clean"]
    missing = [c for c in clean if not c["found"]]
    lines = [
        "# M3 render check",
        "",
        "> All data is synthetic. Not medical advice. Every number below is computed from "
        f"`{run_dir.relative_to(REPO_ROOT)}/results.json` by `scripts/render_check.py`.",
        "",
        "## Rendered-anchor check (clean PDFs)",
        "",
        "Text extracted with PyMuPDF, whitespace-collapsed (Decision 24). An anchor counts as found if it "
        "appears in the text of the document that contains it in the spec.",
        "",
        f"- Anchors checked: {len(clean)} ({sum(c['kind'] == 'finding' for c in clean)} findings, "
        f"{sum(c['kind'] == 'risk_note' for c in clean)} risk notes) across "
        f"{len({c['doc_id'] for c in clean})} documents",
        f"- Found: {len(clean) - len(missing)} / {len(clean)}",
        "",
        "Missing anchors: " + (", ".join(f"{c['doc_id']} `{c['anchor']}`" for c in missing) or "none."),
        "",
        f"## OCR anchor recovery on scans (Tesseract {r['tesseract']}, --psm {r['psm']})",
        "",
        "Reported only, never a test failure. Exact = whitespace-collapsed substring; fuzzy = the quote "
        "check used for evidence (normalised substring, else rapidfuzz partial_ratio ≥ 90).",
        "",
        "| Scan | Profile | Anchors exact | Anchors fuzzy | Content strings exact | Content strings fuzzy "
        "| OCR chars (min page) | Mean word conf | Readable (§6.0) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for s in r["scans"]:
        a = s["anchors"]
        lines.append(f"| {s['doc_id']} | {s['profile']} | {sum(x['exact'] for x in a)} / {len(a)} | "
                     f"{sum(x['fuzzy_found'] for x in a)} / {len(a)} | {s['content_strings_exact']} / "
                     f"{s['content_strings']} | {s['content_strings_fuzzy']} / {s['content_strings']} | "
                     f"{s['ocr_alnum_min_page']} | {s['ocr_mean_conf_min_page']} | {'yes' if s['readable'] else 'no'} |")
    low = min(r["clean_pages"], key=lambda p: p["alnum"])
    t = r["thresholds"]
    below = [p for p in r["clean_pages"] if p["alnum"] < t["min_alnum_per_page"]]
    lines += ["", f"Readability thresholds (§6.0): {t['min_alnum_per_page']} alphanumeric characters per page, "
              f"{t['min_ocr_mean_conf']} mean OCR word confidence. Clean PDF pages: {len(r['clean_pages'])}; "
              f"lowest {low['alnum']} ({low['doc_id']} p{low['page']}); below threshold: "
              + (", ".join(f"{p['doc_id']} p{p['page']}" for p in below) or "none") + "."]
    lines += ["", "### Per anchor", "", "| Scan | Kind | Anchor | Exact | Best score |", "|---|---|---|---|---|"]
    for s in r["scans"]:
        for x in s["anchors"]:
            lines.append(f"| {s['doc_id']} | {x['kind']} | `{x['anchor']}` | {'yes' if x['exact'] else 'no'} | {x['score']} |")
    (REPO_ROOT / "reports" / "render_check.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
