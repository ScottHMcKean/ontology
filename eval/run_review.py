"""Score the open-source review pipeline.

  PYTHONPATH=src uv run --with python-docx --with pypdf python eval/run_review.py [--backend uc-oss|file] [--llm none|MODEL]

Stage scores use eval/contracts_truth.json: parse (clause ids and headings, DOCX and PDF), classify (clause_type),
extract (each attribute the truth labels). Review scores use eval/review_expected.json: verdict, position_met,
severity, deviation precision and recall, and must_cite recall (an entry counts when a citation has the same id or path).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from legal_review.classify import classify  # noqa: E402
from legal_review.common import EXPECTED, TRUTH, contract_record, read_json  # noqa: E402
from legal_review.extract import extract  # noqa: E402
from legal_review.knowledge import make_backend  # noqa: E402
from legal_review.llm import from_arg  # noqa: E402
from legal_review.parse import parse  # noqa: E402
from legal_review.review import review_document  # noqa: E402


def pct(a, b):
    return f"{100.0 * a / b:5.1f}%" if b else "  n/a"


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


def stage_docs(truth, llm):
    """classify and extract every truth document once. The reviews reuse these results."""
    return {(d["contract_id"], d["version"]): extract(classify(parse(d["contract_id"], d["version"], "docx"), llm), llm)
            for d in truth["documents"]}


def classify_extract_scores(truth, docs):
    c_ok = c_total = a_ok = a_total = 0
    methods = {}
    for d in truth["documents"]:
        doc = docs[(d["contract_id"], d["version"])]
        by_id = {c["clause_id"]: c for c in d["clauses"]}
        for c in doc["clauses"]:
            t = by_id.get(c["clause_id"])
            if not t:
                continue
            c_total += 1
            c_ok += c["clause_type"] == t["clause_type"]
            methods[c["classified_by"]] = methods.get(c["classified_by"], 0) + 1
            for attr, want in t["attributes"].items():
                a_total += 1
                a_ok += c["extracted"].get(attr) == want if c["clause_type"] == t["clause_type"] else False
    return (c_ok, c_total), (a_ok, a_total), methods


def review_scores(expected, docs, backend, llm):
    out = []
    for rev in expected["reviews"]:
        cid, ver = rev["contract_id"], rev["version"]
        contract = contract_record(cid, ver)
        findings = review_document(docs[(cid, ver)], contract, backend, rev["as_of"], llm)
        by_clause = {f["clause_id"]: f for f in findings if f["clause_id"]}
        s = {"name": f"{cid.split('-')[0]} {ver}", "n": 0, "verdict": 0, "position": 0, "severity": 0,
             "tp": 0, "fp": 0, "fn": 0, "cite": 0, "cite_n": 0, "miss": []}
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
    ap.add_argument("--backend", default="uc-oss", choices=["uc-oss", "file", "mcp"])
    ap.add_argument("--url")
    ap.add_argument("--llm", default="none")
    a = ap.parse_args()
    llm = from_arg(a.llm)
    truth, expected = read_json(TRUTH), read_json(EXPECTED)
    backend = make_backend(a.backend, a.url)

    parsed = parse_scores(truth)
    docs = stage_docs(truth, llm)
    (c_ok, c_n), (a_ok, a_n), methods = classify_extract_scores(truth, docs)
    reviews = review_scores(expected, docs, backend, llm)

    print(f"backend {a.backend}   llm {a.llm if llm else 'none (offline)'}")
    print()
    print(f"{'stage':10}{'metric':34}{'result':>16}")
    for fmt, (exact, ndoc, m, n) in parsed.items():
        print(f"{'parse':10}{fmt.upper() + ' clause ids + headings':34}{f'{exact}/{ndoc} docs, {m}/{n}':>16}")
    print(f"{'classify':10}{'clause_type (truth clauses)':34}{f'{c_ok}/{c_n} {pct(c_ok, c_n)}':>16}")
    print(f"{'extract':10}{'attributes (truth values)':34}{f'{a_ok}/{a_n} {pct(a_ok, a_n)}':>16}")
    print(f"{'':10}{'classified by ' + ', '.join(f'{k} {v}' for k, v in sorted(methods.items())):34}")
    print()
    print(f"{'review':22}{'verdict':>10}{'position':>10}{'severity':>10}{'dev P':>8}{'dev R':>8}{'must_cite':>12}")
    tot = {k: 0 for k in ("n", "verdict", "position", "severity", "tp", "fp", "fn", "cite", "cite_n")}
    for s in reviews:
        for k in tot:
            tot[k] += s[k]
        print(f"{s['name']:22}{s['verdict']}/{s['n']:<7}{s['position']}/{s['n']:<7}{s['severity']}/{s['n']:<7}"
              f"{s['tp']}/{s['tp'] + s['fp']:<6}{s['tp']}/{s['tp'] + s['fn']:<6}{s['cite']}/{s['cite_n']}")
    p_ = tot["tp"] / (tot["tp"] + tot["fp"]) if tot["tp"] + tot["fp"] else 0.0
    r_ = tot["tp"] / (tot["tp"] + tot["fn"]) if tot["tp"] + tot["fn"] else 0.0
    print(f"{'total':22}{tot['verdict']}/{tot['n']:<7}{tot['position']}/{tot['n']:<7}{tot['severity']}/{tot['n']:<7}"
          f"{p_:>7.1%}{r_:>7.1%}  {tot['cite']}/{tot['cite_n']}")
    for s in reviews:
        if s["miss"]:
            print(f"  {s['name']} mismatches: {', '.join(s['miss'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
