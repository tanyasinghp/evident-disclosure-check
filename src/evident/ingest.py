"""Stage 1 — ingest (SPEC §4, §6.0). Document file(s) → DocumentText with readability.

- PDFs: PyMuPDF text per page. A page with fewer than `min_alnum_per_page` alphanumeric characters
  is rasterised and OCR'd (fallback for image-only PDFs).
- Scans (PNG pages): binarised with global Otsu, then OCR'd with Tesseract (Decision 60).
- Readability (Decisions 59, 61): computed on the binarised OCR output; the worst page decides.
  Raw-image OCR confidence is recorded for the report only and never decides anything.

The degraded scans in data/generated are never modified. All data is synthetic. Not medical advice.
"""

import re
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf
import pytesseract
from PIL import Image

from evident.config import IngestConfig
from evident.models import DocType, DocumentText

TESSERACT_CONFIG = "--psm 4"   # same as scripts/render_check.py (M3)
RASTER_DPI = 200               # same as the dataset's scans (SPEC §7.4)


@dataclass(frozen=True)
class InputDocument:
    """What the pipeline is given for one document: an id, a type, and its file(s). No spec content."""
    doc_id: str
    doc_type: DocType
    render: Literal["pdf", "scan"]
    paths: tuple[Path, ...]


@dataclass(frozen=True)
class PageText:
    text: str
    alnum: int
    ocr: bool
    conf: float | None = None       # mean word confidence, binarised image
    conf_raw: float | None = None   # mean word confidence, raw image (report only)


def alnum_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]", text))


# --- binarisation ------------------------------------------------------------------

def otsu_threshold(img: Image.Image) -> int:
    """Global Otsu threshold on the greyscale histogram. A uniform image gives 0: a white page stays white and a
    black page stays black after binarise (both OCR to nothing, so both are unreadable)."""
    hist = img.convert("L").histogram()
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    w_b = sum_b = 0
    best_t, best_var = 0, -1.0
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > best_var:
            best_t, best_var = t, var
    return best_t


def binarise(img: Image.Image) -> Image.Image:
    """Pixels above the Otsu threshold → white (255), the rest → black (0). Mode stays "L"."""
    t = otsu_threshold(img)
    return img.convert("L").point([255 if v > t else 0 for v in range(256)])


# --- OCR -----------------------------------------------------------------------------

def ocr_image(img: Image.Image) -> tuple[str, float | None]:
    """OCR one image. Returns text with Tesseract's line breaks kept, and the mean word confidence
    (None if no words)."""
    d = pytesseract.image_to_data(img, config=TESSERACT_CONFIG, output_type=pytesseract.Output.DICT)
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(d["text"]):
        conf = float(d["conf"][i])
        if not word.strip() or conf < 0:
            continue
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(word)
        confs.append(conf)
    text = "\n".join(" ".join(ws) for ws in lines.values())
    return text, (statistics.mean(confs) if confs else None)


def ocr_page(img: Image.Image) -> PageText:
    """OCR the binarised page for text and readability; OCR the raw page for the report's confidence."""
    text, conf = ocr_image(binarise(img))
    _, conf_raw = ocr_image(img.convert("L"))
    return PageText(text=text, alnum=alnum_count(text), ocr=True, conf=conf, conf_raw=conf_raw)


def rasterise_page(page: pymupdf.Page, dpi: int = RASTER_DPI) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def pdf_pages(path: Path, cfg: IngestConfig) -> list[PageText]:
    out = []
    with pymupdf.open(path) as d:
        for page in d:
            text = page.get_text("text", sort=False)
            if alnum_count(text) >= cfg.min_alnum_per_page:
                out.append(PageText(text=text, alnum=alnum_count(text), ocr=False))
            else:
                out.append(ocr_page(rasterise_page(page)))
    return out


def scan_pages(paths: tuple[Path, ...]) -> list[PageText]:
    return [ocr_page(Image.open(p)) for p in paths]


# --- readability (§6.0) ----------------------------------------------------------------

def _min_or_none(xs: list[float | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return min(vals) if vals else None


def is_readable(pages: list[PageText], cfg: IngestConfig) -> bool:
    """Every page has enough alphanumeric characters; every OCR'd page has enough mean confidence.
    An OCR'd page with no words at all has no confidence and is unreadable."""
    if not pages:
        return False
    for p in pages:
        if p.alnum < cfg.min_alnum_per_page:
            return False
        if p.ocr and (p.conf is None or p.conf < cfg.min_ocr_mean_conf):
            return False
    return True


def document_text(doc_id: str, doc_type: DocType, pages: list[PageText], cfg: IngestConfig) -> DocumentText:
    ocr_pages = [p for p in pages if p.ocr]
    return DocumentText(
        doc_id=doc_id,
        doc_type=doc_type,
        text="\f".join(p.text for p in pages),
        ocr=bool(ocr_pages),
        pages=len(pages),
        alnum_min_page=min((p.alnum for p in pages), default=0),
        ocr_mean_conf=_min_or_none([p.conf for p in ocr_pages]) if ocr_pages else None,
        ocr_mean_conf_raw=_min_or_none([p.conf_raw for p in ocr_pages]) if ocr_pages else None,
        readable=is_readable(pages, cfg),
    )


def ingest_document(doc: InputDocument, cfg: IngestConfig) -> DocumentText:
    if doc.render == "pdf":
        if len(doc.paths) != 1:
            raise ValueError(f"{doc.doc_id}: a PDF document needs exactly one path")
        pages = pdf_pages(doc.paths[0], cfg)
    else:
        if not doc.paths:
            raise ValueError(f"{doc.doc_id}: a scanned document needs at least one page image")
        pages = scan_pages(doc.paths)
    return document_text(doc.doc_id, doc.doc_type, pages, cfg)
