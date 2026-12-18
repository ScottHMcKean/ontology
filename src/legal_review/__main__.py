"""CLI. Every stage reads JSON and writes JSON, so each one can run alone.

  python -m legal_review parse    --contract kestrel-orbis-msa --version v1 [--format docx|pdf] [--out clauses.json]
  python -m legal_review classify --in clauses.json [--llm MODEL] [--out classified.json]
  python -m legal_review extract  --in classified.json [--llm MODEL] [--out extracted.json]
  python -m legal_review findings --in extracted.json --as-of 2026-03-24 [--backend uc-oss] [--llm MODEL]
  python -m legal_review memory   --findings findings.json --contract kestrel-orbis-msa --version v1 \
                                  --as-of 2026-03-24 --out-dir DIR [--accept 12.2] [--backend uc-oss]
  python -m legal_review review   --contract kestrel-orbis-msa --version v1 --as-of 2026-03-24 \
                                  [--backend uc-oss|file|mcp] [--llm none|MODEL] [--out-dir build/review/x] [--accept IDS]

--llm none (the default) runs fully offline. Any other value is a model name on an OpenAI-compatible endpoint
(OPENAI_BASE_URL, OPENAI_API_KEY). Backends: uc-oss (local Unity Catalog OSS, MCP), mcp (--url, ONTOLOGY_MCP_URL,
ONTOLOGY_MCP_TOKEN), file (JSON files).
"""
import argparse
import json
import os
import sys

from . import classify as classify_stage
from . import extract as extract_stage
from .common import ROOT, contract_record, read_json, write_json
from .knowledge import make_backend
from .llm import from_arg
from .memory import write_review
from .parse import parse
from .pipeline import run
from .review import review_document


def _emit(obj, out):
    if out:
        write_json(out, obj)
        print(f"wrote {out}", file=sys.stderr)
    else:
        json.dump(obj, sys.stdout, indent=2, ensure_ascii=False)
        print()


def _add_llm(p):
    p.add_argument("--llm", default="none", help="none (offline) or an OpenAI-compatible model name")


def _add_backend(p):
    p.add_argument("--backend", default="uc-oss", choices=["uc-oss", "mcp", "file"])
    p.add_argument("--url", default=os.environ.get("ONTOLOGY_MCP_URL"))
    p.add_argument("--token", default=os.environ.get("ONTOLOGY_MCP_TOKEN"))


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m legal_review", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="stage", required=True)

    p = sub.add_parser("parse", help="document -> clauses")
    p.add_argument("--contract", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--format", default="docx", choices=["docx", "pdf"])
    p.add_argument("--out")

    p = sub.add_parser("classify", help="clauses -> clause_type")
    p.add_argument("--in", dest="inp", required=True)
    _add_llm(p)
    p.add_argument("--out")

    p = sub.add_parser("extract", help="clauses -> typed attributes")
    p.add_argument("--in", dest="inp", required=True)
    _add_llm(p)
    p.add_argument("--out")

    p = sub.add_parser("findings", help="extracted clauses -> findings")
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--as-of", required=True)
    _add_backend(p)
    _add_llm(p)
    p.add_argument("--out")

    p = sub.add_parser("memory", help="findings -> session log, optional draft decisions")
    p.add_argument("--findings", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--as-of", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--accept", default="")
    _add_backend(p)

    p = sub.add_parser("review", help="the whole pipeline for one contract version")
    p.add_argument("--contract", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--as-of", required=True)
    p.add_argument("--format", default="docx", choices=["docx", "pdf"])
    p.add_argument("--out-dir")
    p.add_argument("--accept", default="", help="comma-separated clause ids of high-severity deviations to draft")
    _add_backend(p)
    _add_llm(p)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    llm = from_arg(getattr(a, "llm", "none"))
    if a.stage == "parse":
        _emit(parse(a.contract, a.version, a.format), a.out)
    elif a.stage == "classify":
        _emit(classify_stage.classify(read_json(a.inp), llm), a.out)
    elif a.stage == "extract":
        _emit(extract_stage.extract(read_json(a.inp), llm), a.out)
    elif a.stage == "findings":
        doc = read_json(a.inp)
        contract = contract_record(doc["contract_id"], doc["version"])
        backend = make_backend(a.backend, a.url, a.token)
        _emit(review_document(doc, contract, backend, a.as_of, llm), a.out)
    elif a.stage == "memory":
        contract = contract_record(a.contract, a.version)
        backend = make_backend(a.backend, a.url, a.token)
        accept = [x for x in a.accept.split(",") if x]
        path = write_review(a.out_dir, contract, a.as_of, read_json(a.findings), backend, "n/a", accept)
        print(f"wrote {path}", file=sys.stderr)
    elif a.stage == "review":
        backend = make_backend(a.backend, a.url, a.token)
        accept = [x for x in a.accept.split(",") if x]
        out_dir = a.out_dir or str(ROOT / "build" / "review" / f"{a.contract}-{a.version}")
        res = run(a.contract, a.version, a.as_of, backend, llm, a.format, out_dir, accept)
        _print_summary(res["findings"], backend, out_dir)
    return 0


def _print_summary(findings, backend, out_dir):
    dev = [f for f in findings if f["verdict"] != "compliant"]
    print(f"{len(findings)} findings, {len(dev)} deviations, backend {backend.name}, out {out_dir}", file=sys.stderr)
    for f in dev:
        print(f"  {str(f['clause_id'] or '-'):6} {f['clause_type']:28} {f['position_met']:16} "
              f"{f['verdict']:10} {f['severity']}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
