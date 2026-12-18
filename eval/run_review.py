"""Score the review engine against any Ontology MCP endpoint.

  PYTHONPATH=src uv run --with python-docx --with pypdf python eval/run_review.py --mcp <url> [--token T] [--llm MODEL]

Parse uses eval/contracts_truth.json (DOCX and PDF). Classify and extract use the truth clauses, through the ontology
(each heading is classified by the ontology's clause classes, and each attribute is extracted with the class's
attributes). Reviews use eval/review_expected.json: verdict, position_met, severity, deviation precision and recall,
and must_cite (an entry counts when a citation has the same id or path). Each review gets a fresh OntologyClient, so
the call count is the cost of one review with a cold cache.

"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from legal_review.engine import classify, review  # noqa: E402
from legal_review.extract import document_context, extract_clause  # noqa: E402
from legal_review.llm import from_arg  # noqa: E402
from legal_review.ontology import OntologyClient  # noqa: E402
from legal_review.parse import contract_record, parse  # noqa: E402

TRUTH, EXPECTED = ROOT / "eval" / "contracts_truth.json", ROOT / "eval" / "review_expected.json"
def pct(a, b):
    return f"{100.0 * a / b:5.1f}%" if b else "  n/a"


def read(path):
    import json
    return json.loads(path.read_text(encoding="utf-8"))


def parse_scores(truth):
    rows = {}
    for fmt in ("docx", "pdf"):
        exact = matched = total = 0
        for d in truth["documents"]:
            got = [(c["clause_id"], c["heading"]) for c in parse(d["contract_id"], d["version"], fmt)["clauses"]]
            want = [(c["clause_id"], c["heading"]) for c in d["clauses"]]
            exact += got == want
            matched += len(set(got) & set(want))
            total += len(want)
        rows[fmt] = (exact, len(truth["documents"]), matched, total)
    return rows


def classify_extract_scores(truth, make_onto, llm):
    onto = make_onto()
    c_ok = c_total = a_ok = a_total = 0
    for d in truth["documents"]:
        doc = parse(d["contract_id"], d["version"], "docx")
        ctx = document_context(doc["preamble"])
        by_id = {c["clause_id"]: c for c in d["clauses"]}
        for cl in doc["clauses"]:
            t = by_id.get(cl["clause_id"])
            if t is None:
                continue
            got = classify(cl, onto, llm)
            c_total += 1
            c_ok += got == t["clause_type"]
            if got != t["clause_type"] or got == "other":
                continue
            info = onto.clause_type(got)
            values = extract_clause(cl["text"], info["attributes"], ctx, llm, cl["clause_id"], cl["heading"])
            for key, want in t["attributes"].items():
                a_total += 1
                a_ok += values.get(key) == want
    return (c_ok, c_total), (a_ok, a_total), onto.calls


def review_scores(expected, make_onto, llm):
    out = []
    for rev in expected["reviews"]:
        cid, ver = rev["contract_id"], rev["version"]
        doc = parse(cid, ver, "docx")
        contract = {**contract_record(cid, ver), "context": document_context(doc["preamble"])}
        onto = make_onto()
        findings = review(contract, doc["clauses"], rev["as_of"], onto, llm)
        by_clause = {f["clause_id"]: f for f in findings if f["clause_id"]}
        s = {"name": f"{cid.split('-')[0]} {ver}", "n": 0, "verdict": 0, "position": 0, "severity": 0,
             "tp": 0, "fp": 0, "fn": 0, "cite": 0, "cite_n": 0, "miss": [], "calls": onto.calls}
        for e in rev["findings"]:
            f = by_clause.get(e["clause_id"], {})
            s["n"] += 1
            s["verdict"] += f.get("verdict") == e["verdict"]
            s["position"] += f.get("position_met") == e["position_met"]
            s["severity"] += f.get("severity") == e["severity"]
            want_dev, got_dev = e["verdict"] == "deviation", f.get("verdict") == "deviation"
            s["tp"] += want_dev and got_dev
            s["fp"] += got_dev and not want_dev
            s["fn"] += want_dev and not got_dev
            ids = {c["id"] for c in f.get("citations", [])} | {c["path"] for c in f.get("citations", [])}
            for m in e.get("must_cite", []):
                s["cite_n"] += 1
                s["cite"] += m in ids
            bad = [k for k, ok in (("verdict", f.get("verdict") == e["verdict"]),
                                   ("position", f.get("position_met") == e["position_met"]),
                                   ("severity", f.get("severity") == e["severity"])) if not ok]
            if bad:
                s["miss"].append(f"{e['clause_id']}:{'/'.join(bad)}")
        out.append(s)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mcp", required=True, help="Ontology MCP endpoint URL")
    ap.add_argument("--token", default=None)
    ap.add_argument("--llm", default="none", help="none, or a model name (OPENAI_BASE_URL) ")
    ap.add_argument("--llm-profile", default=None, help="Databricks profile for the serving endpoint client")
    a = ap.parse_args()
    llm = from_arg(a.llm, a.llm_profile)
    truth, expected = read(TRUTH), read(EXPECTED)

    def make_onto():
        return OntologyClient.http(a.mcp, a.token)

    parsed = parse_scores(truth)
    (c_ok, c_n), (a_ok, a_n), c_calls = classify_extract_scores(truth, make_onto, llm)
    reviews = review_scores(expected, make_onto, llm)

    print(f"endpoint {a.mcp}   llm {a.llm if llm else 'none (offline)'}")
    print()
    print(f"{'stage':10}{'metric':34}{'result':>18}")
    for fmt, (exact, ndoc, m, n) in parsed.items():
        print(f"{'parse':10}{fmt.upper() + ' clause ids + headings':34}{f'{exact}/{ndoc} docs, {m}/{n}':>18}")
    print(f"{'classify':10}{'clause_type via ontology classes':34}{f'{c_ok}/{c_n} {pct(c_ok, c_n)}':>18}")
    print(f"{'extract':10}{'attributes via ontology PROPERTY':34}{f'{a_ok}/{a_n} {pct(a_ok, a_n)}':>18}")
    print(f"{'':10}{'ontology tool calls (classify + extract)':34}{c_calls:>18}")
    print()
    print(f"{'review':22}{'verdict':>10}{'position':>10}{'severity':>10}{'dev P':>8}{'dev R':>8}{'must_cite':>12}{'calls':>8}")
    tot = {k: 0 for k in ("n", "verdict", "position", "severity", "tp", "fp", "fn", "cite", "cite_n", "calls")}
    for s in reviews:
        for k in tot:
            tot[k] += s[k]
        print(f"{s['name']:22}{s['verdict']}/{s['n']:<7}{s['position']}/{s['n']:<7}{s['severity']}/{s['n']:<7}"
              f"{s['tp']}/{s['tp'] + s['fp']:<6}{s['tp']}/{s['tp'] + s['fn']:<6}{s['cite']}/{s['cite_n']:<8}{s['calls']:>8}")
    p_ = tot["tp"] / (tot["tp"] + tot["fp"]) if tot["tp"] + tot["fp"] else 0.0
    r_ = tot["tp"] / (tot["tp"] + tot["fn"]) if tot["tp"] + tot["fn"] else 0.0
    print(f"{'total':22}{tot['verdict']}/{tot['n']:<7}{tot['position']}/{tot['n']:<7}{tot['severity']}/{tot['n']:<7}"
          f"{p_:>7.1%}{r_:>7.1%}  {tot['cite']}/{tot['cite_n']:<7}{tot['calls']:>8}")
    for s in reviews:
        if s["miss"]:
            print(f"  {s['name']} mismatches: {', '.join(s['miss'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
