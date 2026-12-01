"""ingest.py: Otsu binarisation, OCR, and §6.0 readability (Decisions 59-61).

Fixtures are drawn with PyMuPDF in the test (no dataset files): a text page, a blank page, and the
text page blurred at Gaussian radius 6 (SPEC §11 M5). The verdict-level unreadable-document test is M5.
All data is synthetic. Not medical advice."""

import shutil

import pymupdf
import pytest
from PIL import Image, ImageFilter

from evident.config import load_config
from evident.ingest import (
    InputDocument, PageText, binarise, document_text, ingest_document, is_readable, ocr_page, otsu_threshold,
    rasterise_page,
)

CFG = load_config().ingest
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")

LINES = [
    "Synthetic Test Clinic", "Dr. A. Example, MBBS", "Date: 03-Oct-2026",
    "Name: Test Patient   Age/Sex: 38 Y / F", "c/o mild headache x 3 days", "BP: 134/82 mmHg",
    "Tab. Example 650 mg - 1 OD x 5 days", "Advised to recheck after 3 months",
    "SYNTHETIC TEST DOCUMENT - NOT A REAL MEDICAL RECORD",
]


def text_pdf(path, lines=LINES):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)   # A4 points
    for i, line in enumerate(lines):
        page.insert_text((60, 80 + 28 * i), line, fontsize=14, fontname="helv")
    doc.save(path)
    doc.close()
    return path


def blank_pdf(path):
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(path)
    doc.close()
    return path


def page_image(pdf) -> Image.Image:
    with pymupdf.open(pdf) as d:
        return rasterise_page(d[0])


# --- Otsu ------------------------------------------------------------------------------------

def test_otsu_splits_two_levels():
    img = Image.new("L", (100, 100), 220)
    img.paste(40, (0, 0, 50, 100))
    t = otsu_threshold(img)
    assert 40 <= t < 220
    out = binarise(img)
    assert set(out.getdata()) == {0, 255} and out.getpixel((10, 10)) == 0 and out.getpixel((90, 10)) == 255


def test_uniform_image_keeps_its_level():
    assert set(binarise(Image.new("L", (50, 50), 255)).getdata()) == {255}
    assert set(binarise(Image.new("L", (50, 50), 0)).getdata()) == {0}


def test_binarise_is_deterministic():
    img = Image.effect_noise((64, 64), 40)
    assert binarise(img).tobytes() == binarise(img).tobytes()


# --- readability rule (no OCR needed) -----------------------------------------------------------

def test_worst_page_decides():
    good = PageText(text="x", alnum=300, ocr=True, conf=90.0)
    assert is_readable([good, good], CFG)
    assert not is_readable([good, PageText(text="", alnum=99, ocr=True, conf=90.0)], CFG)
    assert not is_readable([good, PageText(text="x", alnum=300, ocr=True, conf=59.9)], CFG)
    assert not is_readable([good, PageText(text="", alnum=0, ocr=True, conf=None)], CFG)
    assert is_readable([PageText(text="x", alnum=100, ocr=True, conf=60.0)], CFG)   # at the thresholds


def test_pdf_text_pages_need_no_confidence():
    assert is_readable([PageText(text="x", alnum=253, ocr=False)], CFG)
    assert not is_readable([], CFG)


def test_document_text_records_worst_page():
    pages = [PageText(text="a", alnum=300, ocr=True, conf=91.0, conf_raw=93.0),
             PageText(text="b", alnum=150, ocr=True, conf=70.0, conf_raw=95.0)]
    d = document_text("X-D1", "lab_report", pages, CFG)
    assert (d.pages, d.alnum_min_page, d.ocr_mean_conf, d.ocr_mean_conf_raw) == (2, 150, 70.0, 93.0)
    assert d.text == "a\fb" and d.ocr and d.readable


def test_raw_confidence_never_decides():
    """Decision 59: a page that is unreadable after binarisation stays unreadable whatever the raw OCR says."""
    pages = [PageText(text="", alnum=300, ocr=True, conf=40.0, conf_raw=95.0)]
    assert not document_text("X-D1", "lab_report", pages, CFG).readable


# --- fixtures through real OCR ----------------------------------------------------------------------

@needs_tesseract
def test_clean_page_is_readable(tmp_path):
    p = ocr_page(page_image(text_pdf(tmp_path / "t.pdf")))
    assert p.alnum >= CFG.min_alnum_per_page and p.conf >= CFG.min_ocr_mean_conf
    assert "headache" in p.text and "BP: 134/82 mmHg" in p.text


@needs_tesseract
def test_blank_page_is_unreadable(tmp_path):
    p = ocr_page(Image.new("L", (1654, 2339), 255))
    assert p.alnum == 0 and not is_readable([p], CFG)


@needs_tesseract
def test_blur6_page_is_unreadable_after_binarisation(tmp_path):
    img = page_image(text_pdf(tmp_path / "t.pdf")).filter(ImageFilter.GaussianBlur(6))
    p = ocr_page(img)
    assert not is_readable([p], CFG), (p.alnum, p.conf)


@needs_tesseract
def test_ingest_pdf_with_text_layer(tmp_path):
    d = ingest_document(InputDocument("X-D1", "prescription", "pdf", (text_pdf(tmp_path / "t.pdf"),)), CFG)
    assert not d.ocr and d.readable and d.ocr_mean_conf is None and "Tab. Example 650 mg" in d.text


@needs_tesseract
def test_ingest_blank_pdf_falls_back_to_ocr_and_is_unreadable(tmp_path):
    d = ingest_document(InputDocument("X-D1", "prescription", "pdf", (blank_pdf(tmp_path / "b.pdf"),)), CFG)
    assert d.ocr and not d.readable and d.alnum_min_page == 0


@needs_tesseract
def test_ingest_scan_two_pages_worst_decides(tmp_path):
    good = tmp_path / "s-p1.png"
    page_image(text_pdf(tmp_path / "t.pdf")).save(good)
    blank = tmp_path / "s-p2.png"
    Image.new("L", (1654, 2339), 255).save(blank)
    d = ingest_document(InputDocument("X-D1", "lab_report", "scan", (good, blank)), CFG)
    assert d.pages == 2 and d.ocr and not d.readable and "\f" in d.text


def test_input_document_path_rules(tmp_path):
    with pytest.raises(ValueError):
        ingest_document(InputDocument("X-D1", "lab_report", "pdf", ()), CFG)
    with pytest.raises(ValueError):
        ingest_document(InputDocument("X-D1", "lab_report", "scan", ()), CFG)
