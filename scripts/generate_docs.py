"""Render every case-spec document to a clean PDF, plus its extracted text (SPEC §7.4 step 1).

Outputs (gitignored): data/generated/pdf/<doc_id>.pdf and data/generated/text/<doc_id>.txt.
Scanned documents also get a clean PDF here; degrade_scans.py rasterises and degrades it.
All data is synthetic. Not medical advice.
"""

import shutil

from evident.render import PDF_DIR, TEXT_DIR, extract_text, write_pdf
from evident.specs import load_all_specs


def main() -> None:
    for d in (PDF_DIR, TEXT_DIR):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    n = 0
    for spec in load_all_specs():
        for doc in spec.documents:
            pdf = write_pdf(spec, doc, PDF_DIR / f"{doc.doc_id}.pdf")
            pages = extract_text(pdf)
            (TEXT_DIR / f"{doc.doc_id}.txt").write_text("\f".join(pages))
            n += 1
    print(f"rendered {n} documents -> {PDF_DIR}")


if __name__ == "__main__":
    main()
