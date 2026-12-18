"""One review end to end: parse -> classify -> extract -> findings -> memory. Each stage is also a CLI command."""
from pathlib import Path

from .classify import classify
from .common import contract_record, write_json
from .extract import extract
from .memory import write_review
from .parse import parse
from .review import review_document


def run(contract_id, version, as_of, backend, llm=None, fmt="docx", out_dir=None, accept=()):
    contract = contract_record(contract_id, version)
    parsed = parse(contract_id, version, fmt)
    classified = classify(parsed, llm)
    extracted = extract(classified, llm)
    findings = review_document(extracted, contract, backend, as_of, llm)
    if out_dir:
        out = Path(out_dir)
        write_json(out / "clauses.json", parsed)
        write_json(out / "classified.json", classified)
        write_json(out / "extracted.json", extracted)
        write_review(out, contract, as_of, findings, backend, getattr(llm, "model", "none"), accept)
    return {"parsed": parsed, "classified": classified, "extracted": extracted, "findings": findings}
