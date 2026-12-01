"""The pipeline's input boundary: a case spec → what a submission would contain.

Only the proposal form and, per document, its id, type and file(s) cross this boundary. Document
content, expected labels, tags and notes never do. Scanned documents point at their degraded page
images only, never at the clean PDF or its text. Pipeline stages (ingest, extract, normalise) must
not import evident.specs; a test checks that.
"""

from dataclasses import dataclass

from evident.ingest import InputDocument
from evident.models import ProposalForm
from evident.render import PDF_DIR, SCAN_DIR
from evident.specs import CaseSpec


@dataclass(frozen=True)
class CaseInput:
    form: ProposalForm
    documents: tuple[InputDocument, ...]


def case_input(spec: CaseSpec) -> CaseInput:
    form = ProposalForm(case_id=spec.case_id, proposal_date=spec.proposal_date,
                        applicant=spec.applicant, declarations=spec.declarations)
    docs = []
    for d in spec.documents:
        if d.render == "pdf":
            paths = (PDF_DIR / f"{d.doc_id}.pdf",)
        else:
            paths = tuple(sorted(SCAN_DIR.glob(f"{d.doc_id}-p*.png"), key=lambda p: int(p.stem.rsplit("-p", 1)[1])))
        missing = [p for p in paths if not p.exists()]
        if missing or not paths:
            raise FileNotFoundError(f"{d.doc_id}: missing generated file(s) {missing or 'scan pages'}; run `make data`")
        docs.append(InputDocument(doc_id=d.doc_id, doc_type=d.doc_type, render=d.render, paths=paths))
    return CaseInput(form=form, documents=tuple(docs))
