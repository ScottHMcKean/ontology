"""Stage 1: contract document (DOCX or PDF) -> clauses.

Output: {"contract_id", "version", "format", "preamble", "clauses": [{"clause_id", "heading", "text", "page"?}]}.

A clause is a numbered heading ("12.2 Vendor indemnity cap") followed by its body. A numbered heading with no
body of its own ("3. Service levels", which only groups 3.1 and 3.2) is a container and is dropped.
Headings must start with a number and a capital letter and must not end with a full stop, so that wrapped body
lines in PDFs ("12 months before the event ...") are not mistaken for headings.
"""
import re

from .common import contract_record, ROOT

HEADING = re.compile(r"^(\d+(?:\.\d+)?)\.?\s+([A-Z][^\n]{0,99})$")


def _docx_lines(path):
    import docx  # python-docx
    return [(p.text.strip(), None) for p in docx.Document(str(path)).paragraphs if p.text.strip()]


def _pdf_lines(path):
    import pypdf
    lines = []
    for number, page in enumerate(pypdf.PdfReader(str(path)).pages, 1):
        lines += [(ln.strip(), number) for ln in (page.extract_text() or "").splitlines() if ln.strip()]
    return lines


def split_clauses(lines):
    """Return (preamble, clauses) from (text, page) lines."""
    preamble, blocks = [], []
    for text, page in lines:
        m = HEADING.match(text)
        if m and not text.endswith("."):
            blocks.append({"clause_id": m.group(1), "heading": m.group(2).strip(), "body": [], "page": page})
        elif blocks:
            blocks[-1]["body"].append(text)
        else:
            preamble.append(text)
    clauses = []
    for b in blocks:
        if not b["body"]:
            continue  # container heading
        clause = {"clause_id": b["clause_id"], "heading": b["heading"], "text": " ".join(b["body"])}
        if b["page"] is not None:
            clause["page"] = b["page"]
        clauses.append(clause)
    return " ".join(preamble), clauses


def parse(contract_id, version, fmt="docx"):
    c = contract_record(contract_id, version)
    path = ROOT / c[fmt]
    lines = _docx_lines(path) if fmt == "docx" else _pdf_lines(path)
    preamble, clauses = split_clauses(lines)
    return {"contract_id": contract_id, "version": version, "format": fmt,
            "preamble": preamble, "clauses": clauses}
