"""Score the Databricks contract accelerator against the eval truth files.

  uv run --with databricks-sdk python eval/run_review_sql.py --profile shm-shed --warehouse 6f355b96726d2689

Reads the tables written by pipeline/sql/51, 53 and 55 and compares them with:
  eval/contracts_truth.json   parse (clause ids, text, heading), classification and extraction
  eval/review_expected.json   review verdict, position_met, severity, deviations and must_cite
Prints one compact table per block. Exits 0 always; numbers are the result, not a pass/fail gate.
"""
import argparse
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

ROOT = Path(__file__).resolve().parents[1]


def query(w, wh, stmt):
    r = w.statement_execution.execute_statement(statement=stmt, warehouse_id=wh, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(2)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise SystemExit(f"query failed: {r.status.error.message if r.status.error else r.status.state}\n{stmt[:300]}")
    cols = [c.name for c in r.manifest.schema.columns]
    rows = r.result.data_array or []
    return [dict(zip(cols, row)) for row in rows]


def norm_text(s):
    return re.sub(r"\s+", " ", s or "").strip()


def same_value(truth, got):
    """Truth null matches a null or missing extraction. Numbers compare with a small tolerance, strings ignore case."""
    if truth is None:
        return got is None or got == "null"
    if got is None or got == "null":
        return False
    if isinstance(truth, bool):
        return str(got).lower() == str(truth).lower()
    if isinstance(truth, (int, float)):
        try:
            return abs(float(got) - float(truth)) < 1e-6
        except (TypeError, ValueError):
            return False
    return norm_text(str(got)).lower() == norm_text(str(truth)).lower()


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="shm-shed")
    ap.add_argument("--warehouse", default="6f355b96726d2689")
    ap.add_argument("--schema", default="shm_shed.legal_ontology")
    a = ap.parse_args()
    w = WorkspaceClient(profile=a.profile)
    s = a.schema

    truth = json.loads((ROOT / "eval/contracts_truth.json").read_text())["documents"]
    expected = json.loads((ROOT / "eval/review_expected.json").read_text())["reviews"]

    # ---- parse: clause ids, heading and text, both formats
    clauses = query(w, a.warehouse, f"SELECT contract_id, version, format, clause_id, heading, text FROM {s}.clauses")
    by_doc = defaultdict(dict)
    for c in clauses:
        by_doc[(c["contract_id"], c["version"], c["format"])][c["clause_id"]] = c

    parse_rows = []
    for fmt in ("pdf", "docx"):
        tp = fp = fn = exact = head_ok = n = 0
        for d in truth:
            got = by_doc.get((d["contract_id"], d["version"], fmt), {})
            t_ids = {c["clause_id"] for c in d["clauses"]}
            g_ids = set(got)
            tp += len(t_ids & g_ids)
            fp += len(g_ids - t_ids)
            fn += len(t_ids - g_ids)
            for c in d["clauses"]:
                if c["clause_id"] in got:
                    n += 1
                    exact += norm_text(got[c["clause_id"]]["text"]) == norm_text(c["text"])
                    head_ok += norm_text(got[c["clause_id"]]["heading"]).lower() == norm_text(c["heading"]).lower()
        p, r = prf(tp, fp, fn)
        parse_rows.append((fmt, len(truth), tp + fn, p, r, exact, head_ok, n))

    # ---- classify and extract: canonical (pdf) clause_extractions
    ext = query(w, a.warehouse, f"SELECT contract_id, version, clause_id, clause_type, classified_by, extracted FROM {s}.clause_extractions")
    ext_by = {(e["contract_id"], e["version"], e["clause_id"]): e for e in ext}
    cls_ok = cls_n = 0
    cls_by = defaultdict(lambda: [0, 0])
    attr_ok = attr_n = 0
    attr_by_type = defaultdict(lambda: [0, 0])
    cls_miss = []
    attr_miss = []
    for d in truth:
        for c in d["clauses"]:
            e = ext_by.get((d["contract_id"], d["version"], c["clause_id"]))
            if e is None:
                cls_n += 1
                cls_miss.append((d["version"], c["clause_id"], "not in clause_extractions"))
                continue
            cls_n += 1
            ok = e["clause_type"] == c["clause_type"]
            cls_ok += ok
            cls_by[e["classified_by"]][0] += ok
            cls_by[e["classified_by"]][1] += 1
            if not ok:
                cls_miss.append((d["version"], c["clause_id"], f"{c['clause_type']} -> {e['clause_type']} ({e['classified_by']})"))
            extracted = json.loads(e["extracted"]) if e["extracted"] else {}
            for attr, tv in c["attributes"].items():
                attr_n += 1
                good = same_value(tv, extracted.get(attr))
                attr_ok += good
                attr_by_type[c["clause_type"]][0] += good
                attr_by_type[c["clause_type"]][1] += 1
                if not good:
                    attr_miss.append((d["version"], c["clause_id"], attr, tv, extracted.get(attr)))

    # ---- review: findings vs review_expected
    findings = query(w, a.warehouse,
                     f"SELECT review_id, contract_id, version, clause_id, clause_type, position_met, verdict, severity, citations "
                     f"FROM {s}.review_findings")
    req = {r["contract_id"]: r for r in query(w, a.warehouse, f"SELECT review_id, contract_id FROM {s}.review_requests")}
    fidx = {(f["review_id"], f["clause_id"]): f for f in findings}

    rev_rows = []
    mc_hit = mc_n = 0
    dev_tp = dev_fp = dev_fn = 0
    v_ok = p_ok = s_ok = t_ok = n_f = 0
    sev_miss = []
    for rv in expected:
        rid = req[rv["contract_id"]]["review_id"]
        rtp = rfp = rfn = rv_ok = rp_ok = rs_ok = rmc_hit = rmc_n = 0
        for fe in rv["findings"]:
            g = fidx.get((rid, fe["clause_id"]))
            n_f += 1
            if g is None:
                rfn += fe["verdict"] == "deviation"
                continue
            vg = g["verdict"] == fe["verdict"]
            pg = g["position_met"] == fe["position_met"]
            sg = g["severity"] == fe["severity"]
            tg = g["clause_type"] == fe["clause_type"]
            v_ok += vg; p_ok += pg; s_ok += sg; t_ok += tg
            rv_ok += vg; rp_ok += pg; rs_ok += sg
            if not sg:
                sev_miss.append((rv["version"], fe["clause_id"], fe["severity"], g["severity"]))
            e_dev = fe["verdict"] == "deviation"
            g_dev = g["verdict"] == "deviation"
            dev_tp += e_dev and g_dev; rtp += e_dev and g_dev
            dev_fp += g_dev and not e_dev; rfp += g_dev and not e_dev
            dev_fn += e_dev and not g_dev; rfn += e_dev and not g_dev
            cites = json.loads(g["citations"]) if isinstance(g["citations"], str) else (g["citations"] or [])
            ids = {c.get("id") for c in cites} | {c.get("path") for c in cites}
            for m in fe["must_cite"]:
                mc_n += 1; rmc_n += 1
                hit = m in ids
                mc_hit += hit; rmc_hit += hit
        rows_n = len(rv["findings"])
        pdev, rdev = prf(rtp, rfp, rfn)
        rev_rows.append((rv["contract_id"], rv["version"], rv["as_of"], rows_n, rv_ok, rp_ok, rs_ok, pdev, rdev, rmc_hit, rmc_n))

    # ---- print
    def pct(a_, b_):
        return f"{100 * a_ / b_:5.1f}% ({a_}/{b_})" if b_ else "n/a"

    print("PARSE (ai_parse_document -> clauses)")
    print(f"  {'format':6s} {'docs':>4s} {'truth ids':>9s} {'id precision':>13s} {'id recall':>10s} {'text exact':>18s} {'heading exact':>18s}")
    for fmt, nd, nt, p, r, ex, hd, n in parse_rows:
        print(f"  {fmt:6s} {nd:>4d} {nt:>9d} {p:>13.3f} {r:>10.3f} {pct(ex, n):>18s} {pct(hd, n):>18s}")

    print("\nCLASSIFY (rules first, then ai_query) and EXTRACT (ai_extract), canonical PDF clauses")
    print(f"  clause_type exact        {pct(cls_ok, cls_n)}")
    for k, (ok, n) in sorted(cls_by.items()):
        print(f"    classified_by={k:5s}      {pct(ok, n)}")
    print(f"  attribute exact          {pct(attr_ok, attr_n)}")
    for t, (a_, b) in sorted(attr_by_type.items()):
        if a_ < b:
            print(f"    {t:30s} {pct(a_, b)}")
    for m in cls_miss[:10]:
        print("    cls miss:", m)
    for m in attr_miss[:12]:
        print("    attr miss:", m)

    print("\nREVIEW (review_findings vs eval/review_expected.json)")
    print(f"  {'contract':36s} {'ver':12s} {'as_of':10s} {'n':>3s} {'verdict':>10s} {'position':>10s} {'severity':>10s} {'dev P/R':>12s} {'must_cite':>11s}")
    for cid, ver, asof, n, vo, po, so, pd, rd, mh, mn in rev_rows:
        print(f"  {cid:36s} {ver:12s} {asof:10s} {n:>3d} {vo:>4d}/{n:<4d}  {po:>4d}/{n:<4d}  {so:>4d}/{n:<4d}  {pd:>5.2f}/{rd:<5.2f} {mh:>4d}/{mn:<4d}")
    print(f"  total: verdict {v_ok}/{n_f}, position {p_ok}/{n_f}, severity {s_ok}/{n_f}, clause_type {t_ok}/{n_f}")
    p, r = prf(dev_tp, dev_fp, dev_fn)
    print(f"  deviations: precision {p:.3f}, recall {r:.3f} (tp {dev_tp}, fp {dev_fp}, fn {dev_fn})")
    print(f"  must_cite recall: {pct(mc_hit, mc_n)}")
    for m in sev_miss:
        print("    severity miss:", m)


if __name__ == "__main__":
    sys.exit(main())
