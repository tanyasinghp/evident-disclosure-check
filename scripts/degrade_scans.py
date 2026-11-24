"""Rasterise and degrade documents with `render: scan` (SPEC §7.4 step 2).

Profile from the case tags: skewed_scan, low_contrast or handwritten_style. Seeded per doc_id
from config.yaml's seed, so output is byte-identical across runs.
Outputs (gitignored): data/generated/scan/<doc_id>-p<N>.png
"""

import shutil

from evident.config import load_config
from evident.render import PDF_DIR, SCAN_DIR, write_scans
from evident.specs import load_all_specs


def main() -> None:
    shutil.rmtree(SCAN_DIR, ignore_errors=True)
    SCAN_DIR.mkdir(parents=True)
    seed = load_config().seed
    pages = 0
    for spec in load_all_specs():
        for doc in spec.documents:
            if doc.render == "scan":
                pages += len(write_scans(spec, doc, PDF_DIR / f"{doc.doc_id}.pdf", seed))
    print(f"wrote {pages} scan page(s) -> {SCAN_DIR}")


if __name__ == "__main__":
    main()
