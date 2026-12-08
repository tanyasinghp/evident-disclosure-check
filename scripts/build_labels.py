"""Specs -> data/labels.json and data/splits.json, plus a manifest of every generated file's
SHA-256 (SPEC §7.4 step 3). labels.json is generated from specs and never hand-edited.
"""

import json

from evident.config import REPO_ROOT
from evident.render import GENERATED_DIR, PDF_DIR, SCAN_DIR, sha256_file
from evident.specs import load_all_specs

LABELS = REPO_ROOT / "data" / "labels.json"
SPLITS = REPO_ROOT / "data" / "splits.json"
MANIFEST = GENERATED_DIR / "manifest.json"


def rel(p) -> str:
    return str(p.relative_to(REPO_ROOT))


def doc_files(doc) -> dict:
    files = {"pdf": rel(PDF_DIR / f"{doc.doc_id}.pdf")}
    if doc.render == "scan":
        files["scans"] = [rel(p) for p in sorted(SCAN_DIR.glob(f"{doc.doc_id}-p*.png"))]
    return files


def main() -> None:
    specs = load_all_specs()
    labels = {}
    for s in specs:
        labels[s.case_id] = {
            "split": s.split, "bucket": s.bucket, "tags": s.tags, "difficulty": s.difficulty,
            "proposal_date": s.proposal_date.isoformat(),
            "applicant": s.applicant.model_dump(),
            "declarations": [d.model_dump() for d in s.declarations],
            "documents": [{"doc_id": d.doc_id, "doc_type": d.doc_type, "template": d.template, "render": d.render,
                           "date": d.date.isoformat(), **doc_files(d)} for d in s.documents],
            "expected": s.expected.model_dump(),
            # oot only (Decision 95): labels the shared rules cannot reach, with the ruling
            **({"label_overrides": [o.model_dump(exclude_none=True) for o in s.label_overrides]}
               if s.label_overrides else {}),
        }
    LABELS.write_text(json.dumps(labels, indent=2, ensure_ascii=False) + "\n")
    splits = {sp: [s.case_id for s in specs if s.split == sp] for sp in ("dev", "test", "oot")}
    SPLITS.write_text(json.dumps(splits, indent=2) + "\n")
    outputs = sorted(p for p in GENERATED_DIR.rglob("*") if p.is_file() and p != MANIFEST) + [LABELS, SPLITS]
    MANIFEST.write_text(json.dumps({rel(p): sha256_file(p) for p in outputs}, indent=2) + "\n")
    print(f"labels for {len(labels)} cases; dev {len(splits['dev'])} / test {len(splits['test'])} / oot {len(splits['oot'])}; "
          f"manifest of {len(outputs)} files -> {rel(MANIFEST)}")


if __name__ == "__main__":
    main()
