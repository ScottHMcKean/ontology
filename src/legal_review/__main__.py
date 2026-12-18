"""CLI: python -m legal_review review --contract C --version V --as-of D --mcp URL [--accept IDS] [--trace].

--accept creates DRAFT decision pages (never published) for accepted high-severity deviations. Writes DIR/findings.json
and DIR/trace.json (default build/review/<contract>-<version>/). See docs/oss-path.md.
"""
import argparse
import json
import sys
from pathlib import Path

from .engine import review
from .extract import document_context
from .llm import from_arg
from .ontology import OntologyClient
from .parse import FILES_BASE, ROOT, contract_record, parse


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _decision(finding, contract, as_of):
    refs = ", ".join(c["id"] for c in finding["citations"])
    return "\n".join([
        "Status: DRAFT, accepted by the reviewing lawyer. Needs a steward to publish.",
        f"Contract: {contract['contract_id']} {contract['version']}, as of {as_of}.",
        f"Clause {finding['clause_id']} ({finding['clause_type']}): {finding['position_met']} position, "
        f"severity {finding['severity']}.",
        f"Finding: {finding['rationale']}",
        f"Redline offered: {finding['suggested_redline'] or 'none'}",
        f"Sources: {refs}",
    ]) + "\n"


def cmd_review(a):
    contract = contract_record(a.contract, a.version)
    doc = parse(a.contract, a.version, a.format)
    contract = {**contract, "context": document_context(doc["preamble"])}
    onto = OntologyClient.http(a.mcp, a.token)
    llm = from_arg(a.llm, a.llm_profile)
    findings = review(contract, doc["clauses"], a.as_of, onto, llm)
    out = Path(a.out) if a.out else ROOT / "build" / "review" / f"{a.contract}-{a.version}"
    _write(out / "findings.json", findings)
    _write(out / "trace.json", onto.trace)
    deviations = [f for f in findings if f["verdict"] != "compliant"]
    print(f"{len(findings)} findings, {len(deviations)} deviations, {onto.calls} ontology calls, out {out}")
    for f in deviations:
        print(f"  {str(f['clause_id'] or '-'):6} {f['clause_type']:28} {f['position_met']:18} {f['severity']}")
    if a.trace:
        for t in onto.trace:
            query = t["args"].get("search_query") or t["args"].get("asset_id") or t["args"].get("title", "")
            hits = "; ".join(f"{h['title'][:40]} ({h['type']})" for h in t["hits"][:3]) or "-"
            print(f"  {'cache' if t['cached'] else 'call '} {t['tool'][9:]:12} {str(query)[:44]:44} -> {hits}")
    for cid in [x for x in a.accept.split(",") if x]:
        f = next((x for x in findings if x["clause_id"] == cid), None)
        if not f or f["verdict"] != "deviation" or f["severity"] != "high":
            print(f"accept {cid} ignored: not a high-severity deviation")
            continue
        title = f"Decision: {f['clause_type'].replace('_', ' ')} at {a.contract} {a.version} clause {cid}"
        res = onto.create_decision(title, _decision(f, contract, a.as_of), contract["matter_id"],
                                   FILES_BASE + contract["docx"])
        print(f"draft decision {res.get('name', res)}: {title}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m legal_review")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("review", help="review one contract version against the ontology")
    p.add_argument("--contract", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--as-of", required=True)
    p.add_argument("--mcp", required=True, help="Ontology MCP endpoint URL")
    p.add_argument("--token", default=None)
    p.add_argument("--llm", default="none", help="none, or a model on OPENAI_BASE_URL")
    p.add_argument("--llm-profile", default=None, help="Databricks profile; uses its serving endpoints")
    p.add_argument("--accept", default="", help="comma-separated clause ids to draft as decisions")
    p.add_argument("--trace", action="store_true", help="print every ontology MCP call")
    p.add_argument("--format", default="docx", choices=["docx", "pdf"])
    p.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    return cmd_review(a)


if __name__ == "__main__":
    sys.exit(main())
