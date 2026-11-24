"""Build reports/render_review.pdf: a cover page plus 10 rendered documents for human spot-checking.

Covers every template, all three scans, a three-document case, a lab report with unrelated
panels and a discharge summary. Scans are embedded as JPEG (quality 70) to keep the file small.
Run `make data` first. All data is synthetic. Not medical advice.
"""

import io
from html import escape

import pymupdf
from PIL import Image

from evident.config import REPO_ROOT
from evident.render import PDF_DIR, SCAN_DIR, TEMPLATES_DIR, scan_profile
from evident.specs import load_all_specs

OUT = REPO_ROOT / "reports" / "render_review.pdf"
PICKS = [
    ("C025-D1", "Three-document case, 1 of 3 (rx_clinic_a): a 3.5-year-old Telmisartan Rx. Stale drug evidence on its own would only give refer."),
    ("C025-D2", "Three-document case, 2 of 3 (discharge_a): the decisive \"k/c/o Hypertension\" line, plus an admission inside 5 years (Q_HOSP)."),
    ("C025-D3", "Three-document case, 3 of 3 (lab_a): a normal post-discharge panel; changes nothing."),
    ("C005-D1", "lab_c (dot-matrix style) with unrelated CBC and kidney rows; HbA1c 6.5 exactly on the diabetes cut-off."),
    ("C029-D1", "lab_b: cholesterol in mmol/L (unit trap), lab flags H on two borderline values."),
    ("C008-D1", "rx_clinic_b: \"Tab. Metformin 500 mg — for PCOS\" with the dosing on the next line."),
    ("C040-D1", "rx_clinic_a: \"k/c/o T2DM\" next to the negated \"No k/c/o HTN\" (extraction trap)."),
    ("C010-D1", "Scan, handwritten_style profile (Kalam body on a ruled pad): BP 150/96 plus lifestyle advice only."),
    ("C016-D1", "Scan, low_contrast profile: thyroid profile with TSH 9.8 µIU/mL. Tesseract recovers no text from it as saved."),
    ("C050-D1", "Scan, skewed_scan profile: discharge summary with \"k/c/o HTN x 5 years on Tab. Zyquorel 40\"."),
]


def cover_html(rows: list[tuple[int, str, str, str, str, str]]) -> str:
    trs = "".join(f"<tr><td>{n}</td><td>{escape(d)}</td><td>{escape(t)}</td><td>{escape(r)}</td>"
                  f"<td>{escape(v)}</td><td>{escape(w)}</td></tr>" for n, d, t, r, v, w in rows)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face {{ font-family: "Lato"; src: url("fonts/lato/Lato-Regular.ttf"); font-weight: 400; }}
@font-face {{ font-family: "Lato"; src: url("fonts/lato/Lato-Bold.ttf"); font-weight: 700; }}
@page {{ size: A4 landscape; margin: 14mm; }}
body {{ font-family: "Lato"; font-size: 9.5pt; }} h1 {{ font-size: 16pt; margin: 0 0 4px; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 10px; }}
td, th {{ border: 0.5px solid #999; padding: 4px 6px; vertical-align: top; text-align: left; }}
th {{ background: #eee; }} .note {{ color: #444; }}
</style></head><body>
<h1>Evident — M3 render review</h1>
<p class="note">All data is synthetic. Not medical advice. Ten rendered documents for spot-checking: every template,
all three scans, a three-document case (C025), a lab report with unrelated panels and discharge summaries.
Pages follow in the order below. Scans are shown as degraded (JPEG-compressed here; the dataset keeps PNG).</p>
<table><tr><th>#</th><th>Document</th><th>Template</th><th>Render</th><th>Case verdict</th><th>What it should show</th></tr>{trs}</table>
</body></html>"""


def scan_page(out: pymupdf.Document, png) -> None:
    img = Image.open(png).convert("L")
    img = img.resize((img.width * 3 // 4, img.height * 3 // 4))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    page = out.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue(), keep_proportion=True)


def main() -> None:
    from weasyprint import HTML

    specs = {d.doc_id: (s, d) for s in load_all_specs() for d in s.documents}
    rows = []
    for n, (doc_id, what) in enumerate(PICKS, start=1):
        s, d = specs[doc_id]
        render = f"scan ({scan_profile(s, d)})" if d.render == "scan" else "pdf"
        rows.append((n, doc_id, d.template, render, s.expected.verdict, what))
    cover = HTML(string=cover_html(rows), base_url=str(TEMPLATES_DIR)).write_pdf()
    out = pymupdf.open("pdf", cover)
    for doc_id, _ in PICKS:
        s, d = specs[doc_id]
        if d.render == "scan":
            for png in sorted(SCAN_DIR.glob(f"{doc_id}-p*.png")):
                scan_page(out, png)
        else:
            with pymupdf.open(PDF_DIR / f"{doc_id}.pdf") as src:
                out.insert_pdf(src)
    out.save(OUT, garbage=3, deflate=True)
    print(f"{OUT.relative_to(REPO_ROOT)}: {out.page_count} pages, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
