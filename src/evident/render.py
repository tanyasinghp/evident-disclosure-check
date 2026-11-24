"""Render case-spec documents to PDF (WeasyPrint) and degrade scans (Pillow), deterministically.

- Names print without the "(invented)" marker (Decision 48); every page carries the
  synthetic-document footer; boilerplate comes from data/templates/boilerplate.yaml.
- Fonts are bundled in data/templates/fonts (SIL OFL 1.1), so output does not depend on
  system fonts.
- Determinism: dates are formatted without the locale, PDF metadata dates are fixed to the
  document date, the PDF identifier is derived from the doc_id, and scan noise comes from a
  seeded random.Random. `make data` run twice gives byte-identical files.

All data is synthetic. Not medical advice.
"""

import hashlib
import random
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import pymupdf
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image, ImageEnhance, ImageFilter

from evident.config import REPO_ROOT
from evident.specs import (
    CaseSpec,
    DischargeContent,
    LabReportContent,
    PrescriptionContent,
    SpecDocument,
    display_name,
)

TEMPLATES_DIR = REPO_ROOT / "data" / "templates"
GENERATED_DIR = REPO_ROOT / "data" / "generated"
PDF_DIR = GENERATED_DIR / "pdf"
SCAN_DIR = GENERATED_DIR / "scan"
TEXT_DIR = GENERATED_DIR / "text"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SCAN_PROFILES = ("skewed_scan", "low_contrast", "handwritten_style")
SCAN_DPI = 200


def fmt_date(d: date) -> str:
    """DD-Mon-YYYY without the locale (strftime %b is locale-dependent)."""
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"


def stable_int(*parts: str, digits: int = 6) -> int:
    h = hashlib.sha256(":".join(parts).encode()).hexdigest()
    return int(h, 16) % (10 ** digits)


@lru_cache(maxsize=1)
def boilerplate() -> dict:
    return yaml.safe_load((TEMPLATES_DIR / "boilerplate.yaml").read_text())


@lru_cache(maxsize=1)
def jinja_env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=True,
                      undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    env.filters["date"] = fmt_date
    env.filters["name"] = display_name
    return env


def scan_profile(spec: CaseSpec, doc: SpecDocument) -> str | None:
    """The degradation profile for a scanned document, from the case tags (exactly one)."""
    if doc.render != "scan":
        return None
    found = [t for t in SCAN_PROFILES if t in spec.tags]
    if len(found) != 1:
        raise ValueError(f"{doc.doc_id}: render: scan needs exactly one of {SCAN_PROFILES} in tags, got {found}")
    return found[0]


def handwritten(spec: CaseSpec, doc: SpecDocument) -> bool:
    return scan_profile(spec, doc) == "handwritten_style"


def render_html(spec: CaseSpec, doc: SpecDocument) -> str:
    c = doc.content
    ctx = {
        "spec": spec, "doc": doc, "c": c, "bp": boilerplate(),
        "handwritten": handwritten(spec, doc),
        "ref_no": stable_int(doc.doc_id, "ref"),
        "reg_no": stable_int(getattr(c, "doctor", "") or "", "reg", digits=5),
    }
    return jinja_env().get_template(f"{doc.template}.html.j2").render(**ctx)


def write_pdf(spec: CaseSpec, doc: SpecDocument, out: Path) -> Path:
    from weasyprint import HTML  # imported lazily: heavy, and needs pango

    html = render_html(spec, doc)
    out.parent.mkdir(parents=True, exist_ok=True)
    ident = hashlib.sha256(doc.doc_id.encode()).hexdigest()[:32].encode()
    HTML(string=html, base_url=str(TEMPLATES_DIR)).write_pdf(out, pdf_identifier=ident, uncompressed_pdf=False)
    return out


def extract_text(pdf: Path) -> list[str]:
    """Text per page, in content-stream order."""
    with pymupdf.open(pdf) as d:
        return [page.get_text("text", sort=False) for page in d]


def collapse(s: str) -> str:
    """Whitespace-collapsed text: ignores line breaks and table spacing (Decision 24)."""
    return re.sub(r"\s+", " ", s).strip()


def expected_strings(doc: SpecDocument) -> list[str]:
    """Every content string the rendered document must show, as printed (display names)."""
    c = doc.content
    out = [display_name(c.patient.name), f"{c.patient.age} Y / {c.patient.sex}"]
    if isinstance(c, LabReportContent):
        out += [display_name(c.lab), f"Ref. by: {display_name(c.referred_by)}", *([c.address] if c.address else [])]
        for r in c.tests:
            out += [f"{r.test} {r.value}", *[x for x in (r.unit, r.ref_range) if x]]
        out += c.notes
    elif isinstance(c, PrescriptionContent):
        out += [display_name(c.clinic), display_name(c.doctor), *c.lines]
    elif isinstance(c, DischargeContent):
        out += [display_name(c.hospital), display_name(c.doctor), fmt_date(c.admission_date),
                fmt_date(c.discharge_date), *(x for s in c.sections for x in (s.heading, *s.lines))]
    return out


# --- scans ------------------------------------------------------------------------

@dataclass(frozen=True)
class Degrade:
    angle: tuple[float, float]      # degrees, sign chosen by the RNG
    blur: float
    noise: float                    # blend weight of uniform noise
    contrast: float
    brightness: float


PROFILES = {
    "skewed_scan": Degrade(angle=(1.0, 3.0), blur=0.6, noise=0.06, contrast=0.9, brightness=1.0),
    # Softened 2026-11-24 (Decision 54) on realism grounds: contrast 0.45 / brightness 1.15 left the
    # darkest text at 154/255, fainter than a real faded copy. Chosen once from pixel arithmetic
    # (black text -> mean_grey * (1 - contrast) * brightness ~ 245 * 0.35 * 1.05 ~ 90), not from OCR.
    "low_contrast": Degrade(angle=(0.2, 0.8), blur=0.8, noise=0.08, contrast=0.65, brightness=1.05),
    "handwritten_style": Degrade(angle=(0.5, 1.5), blur=0.7, noise=0.07, contrast=0.85, brightness=0.98),
}


def seed_for(doc_id: str, base_seed: int) -> int:
    return int.from_bytes(hashlib.sha256(f"{base_seed}:{doc_id}".encode()).digest()[:8], "big")


def rasterise(pdf: Path, dpi: int = SCAN_DPI) -> list[Image.Image]:
    with pymupdf.open(pdf) as d:
        pages = []
        for page in d:
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
            pages.append(Image.frombytes("L", (pix.width, pix.height), pix.samples))
        return pages


def degrade(img: Image.Image, profile: str, rng: random.Random) -> Image.Image:
    p = PROFILES[profile]
    angle = rng.uniform(*p.angle) * rng.choice((-1, 1))
    out = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    out = ImageEnhance.Contrast(out).enhance(p.contrast)
    out = ImageEnhance.Brightness(out).enhance(p.brightness)
    out = out.filter(ImageFilter.GaussianBlur(p.blur))
    noise = Image.frombytes("L", out.size, rng.randbytes(out.size[0] * out.size[1]))
    return Image.blend(out, noise, p.noise)


def write_scans(spec: CaseSpec, doc: SpecDocument, pdf: Path, base_seed: int) -> list[Path]:
    profile = scan_profile(spec, doc)
    rng = random.Random(seed_for(doc.doc_id, base_seed))
    SCAN_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, page in enumerate(rasterise(pdf), start=1):
        out = SCAN_DIR / f"{doc.doc_id}-p{i}.png"
        degrade(page, profile, rng).save(out, format="PNG", optimize=False)
        paths.append(out)
    return paths


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()
