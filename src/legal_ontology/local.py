"""Load the synthetic firm into a local Unity Catalog OSS server (ontology branch). Run bundle.py first.

  cd src && uv run --with rdflib python -m legal_ontology.bundle            # ontology/legal.ttl -> data/ontology/*.jsonl
  PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_ontology.local load [--uri URI] [--token T]
  PYTHONPATH=src python -m legal_ontology.local search "indemnity-cap"
  PYTHONPATH=src python -m legal_ontology.local mcp tools/list | ontology_search '{"search_query":"indemnity-cap"}'

What load does, in order (idempotent: domains and pages are matched by id and name, snippet sources are replaced):
  1. domains: one flat OSS domain per leaf of domains.json (Firm, corporate, kestrel-logistics, m-2026-001 ...), and
     'ontology' for the typed pages.
  2. typed pages: uc-knowledge-import-rdf imports ontology/legal.ttl (CLASS and PROPERTY pages, SKOS concepts) into
     the 'ontology' domain. It drops custom predicates (lo:clauseType, lo:key, lo:critical, lo:requires...), so the
     loader writes the lookup keys the engine needs as synonyms: clause-type-<slug> on CLASS and PROPERTY pages,
     key:<attribute> on PROPERTY pages.
  3. pages.jsonl: curated pages, playbook positions and client instructions (instructions also get a SOURCE link
     to their email, and client-<slug> and clause-type-<slug> synonyms).
  4. clause-type-index: one generated page listing every clause type, for the missing-clause check.
  5. snippets: the matter files ('Matter files') and executed clauses as precedents ('Legal review records'), each
     classified and extracted through the engine, so precedents carry the same extracted values the review uses.
Stdlib only, except step 5 (python-docx, pypdf) and the importer, which is the uc-ontology checkout's CLI
(set UC_IMPORT_RDF to its path).
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from legal_review.ontology import OntologyClient, slug
from legal_review.parse import FILES_BASE

ROOT = Path(__file__).resolve().parents[2]
API = "/api/2.1/unity-catalog"
ONTOLOGY_DOMAIN = "ontology"
IMPORTER = os.environ.get("UC_IMPORT_RDF", str(Path.home() / "Repos/personal/uc-ontology/ai/knowledge/.venv/bin/uc-knowledge-import-rdf"))
RECORD = "LEGAL-REVIEW-RECORD "
FILES = FILES_BASE


class UC:
    def __init__(self, uri, token=None):
        self.uri = uri.rstrip("/")
        self.base = self.uri + API
        self.token = token

    def req(self, method, path, body=None, query=None):
        url = self.base + path
        if query:
            url += "?" + "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in query.items())
        r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method)
        r.add_header("Content-Type", "application/json")
        r.add_header("Accept", "application/json")
        if self.token:
            r.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                txt = resp.read().decode()
                return json.loads(txt) if txt else {}
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode()[:500]}") from None

    def paged(self, path, key, **query):
        token = None
        while True:
            q = {"page_size": 100, **query}
            if token:
                q["page_token"] = token
            r = self.req("GET", path, query=q)
            yield from r.get(key, [])
            token = r.get("next_page_token")
            if not token:
                return


def jsonl(name):
    return [json.loads(line) for line in (ROOT / "data" / "ontology" / name).read_text(encoding="utf-8").splitlines() if line]


def leaf_id(tag):
    """Managed tags look like Firm/Corporate/Kestrel-Logistics/M-2026-001; OSS domains are flat, so the leaf names it."""
    return "firm" if tag == "Firm" else slug(tag.split("/")[-1])


def domain_map():
    """bundle domain_id -> flat OSS domain id."""
    return {d["domain_id"]: leaf_id(d["tag"]) for d in jsonl("domains.jsonl")}


def ensure_domains(uc):
    have = {d["domain_id"] for d in uc.paged("/domains", "domains")}
    tags = [(leaf_id(d["tag"]), d) for d in jsonl("domains.jsonl")]
    made = 0
    for did, d in tags + [(ONTOLOGY_DOMAIN, {"tag": "Ontology", "label": "Legal ontology",
                                             "description": "Typed pages imported from ontology/legal.ttl."})]:
        if did in have:
            continue
        have.add(did)
        made += 1
        uc.req("POST", "/domains", query={"domain_id": did},
               body={"tag_key": f"firm_{did}".replace("-", "_"), "subtitle": (d.get("label") or "")[:280],
                     "description": (d.get("description") or "")[:4096]})
    print(f"domains: {len(have)} ({made} created)")


def run_importer(uri, token):
    cmd = [IMPORTER, "--file", str(ROOT / "ontology" / "legal.ttl"), "--domain", ONTOLOGY_DOMAIN, "--publish",
           "--uri", uri]
    env = {**os.environ, **({"UC_TOKEN": token} if token else {})}
    out = subprocess.run(cmd, capture_output=True, text=True, env=env)
    print("importer:", [ln for ln in out.stdout.splitlines() if ln.startswith(("created", "updated", "unchanged", "dropped"))])
    if out.returncode:
        raise SystemExit(f"{IMPORTER} failed:\n{out.stderr[-800:]}")


def domain_pages(uc, did):
    return list(uc.paged("/knowledge/pages", "pages", filter=f'domain = "domains/{did}"'))


def tag_typed_pages(uc):
    """Add the lookup synonyms to the imported CLASS and PROPERTY pages (see module docstring, step 2)."""
    clauses = {c["class"]: c for c in jsonl("clauses.jsonl")}
    pages = domain_pages(uc, ONTOLOGY_DOMAIN)
    classes = {p["display_name"]: p for p in pages if p["page_type"] == "CLASS"}
    tagged = 0
    for c in clauses.values():
        cls = classes.get(c["label"])
        if cls is None:
            raise SystemExit(f"no CLASS page named {c['label']!r}; re-run the importer")
        tokens = [f"clause-type-{slug(c['clause_type'])}"]
        uc.req("PATCH", f"/knowledge/{cls['name']}", query={"update_mask": "synonyms"},
               body={"synonyms": sorted(set(cls["synonyms"]) | set(tokens))})
        tagged += 1
        for p in pages:
            if p["page_type"] != "PROPERTY" or p["display_name"].replace(" ", "_") not in c["attributes"]:
                continue
            detail = uc.req("GET", f"/knowledge/{p['name']}")
            if detail.get("applies_to") != cls["name"]:
                continue
            key = p["display_name"].replace(" ", "_")
            uc.req("PATCH", f"/knowledge/{p['name']}", query={"update_mask": "synonyms"},
                   body={"synonyms": sorted(set(p["synonyms"]) | {f"key:{key}", *tokens})})
            tagged += 1
    print(f"typed pages tagged: {tagged}")


def page_items():
    """Curated pages, playbook positions and client instructions from pages.jsonl, with their OSS domain."""
    dmap = domain_map()
    for row in jsonl("pages.jsonl"):
        syn = list(row["synonyms"])
        if row["page_id"].startswith("page-instruction-"):
            data = json.loads(row["body"].split("```json\n", 1)[1].split("\n```", 1)[0])
            syn += [f"client-{slug(data['client'])}", f"clause-type-{slug(data['clause_type'])}"]
        yield {"domain": dmap[row["domain_id"]], "display_name": row["title"], "description": row["description"],
               "synonyms": sorted(set(syn)), "body": row["body"], "state": row["state"],
               "source": row["source_path"] if row["page_id"].startswith("page-instruction-") else None}


def metastore_id(uc):
    return uc.req("GET", "/metastore_summary")["metastore_id"]


def load_pages(uc):
    made = updated = linked = 0
    for p in page_items():
        existing = [x for x in domain_pages(uc, p["domain"]) if x["display_name"] == p["display_name"]]
        fields = {"display_name": p["display_name"], "description": p["description"], "synonyms": p["synonyms"],
                  "body": p["body"], "state": p["state"]}
        if existing:
            name = existing[0]["name"]
            uc.req("PATCH", f"/knowledge/{name}", query={"update_mask": ",".join(fields)}, body=fields)
            updated += 1
        else:
            name = uc.req("POST", "/knowledge/pages", query={"request_id": str(uuid.uuid4())},
                          body={"domain": f"domains/{p['domain']}", **fields})["name"]
            made += 1
        if p["source"]:
            uc.req("POST", f"/knowledge/{name}/asset-link-categories/SOURCE/asset-links",
                   body={"asset_type": "ASSET_TYPE_EXTERNAL_URL", "asset_scope_id": metastore_id(uc),
                         "asset_id": FILES + p["source"]})
            linked += 1
    print(f"pages: {made} created, {updated} updated, {linked} source links")


def clause_index(uc):
    """One generated page: every clause type, its label, criticality and whether a playbook position covers it."""
    position_of = {p["clause_type"]: p["position_id"] for p in jsonl("positions.jsonl")}
    rows = [{"clause_type": c["clause_type"], "label": c["label"], "critical": c["critical"],
             "position_id": position_of.get(c["clause_type"])} for c in jsonl("clauses.jsonl")]
    body = "Every clause type in the firm taxonomy. position_id is null when no playbook position covers the type.\n\n```json\n" \
        + json.dumps({"clause_types": rows}, indent=1) + "\n```"
    fields = {"display_name": "Clause types index", "description": "Every clause type, its label, criticality and playbook position.",
              "synonyms": ["clause-type-index"], "body": body, "state": "PUBLISHED"}
    existing = [x for x in domain_pages(uc, ONTOLOGY_DOMAIN) if x["display_name"] == fields["display_name"]]
    if existing:
        uc.req("PATCH", f"/knowledge/{existing[0]['name']}", query={"update_mask": ",".join(fields)}, body=fields)
    else:
        uc.req("POST", "/knowledge/pages", query={"request_id": str(uuid.uuid4())},
               body={"domain": f"domains/{ONTOLOGY_DOMAIN}", **fields})
    print(f"clause index: {len(position_of)} positions, {len(rows)} clause types")


def sync_source(uc, src_name, description, items, force=False):
    """Replace one knowledge source's snippets with items (one run, merged in batches)."""
    src = next((s for s in uc.paged("/knowledge/sources", "sources") if s["display_name"] == src_name), None)
    if not src:
        src = uc.req("POST", "/knowledge/sources", query={"request_id": str(uuid.uuid4())},
                     body={"display_name": src_name, "description": description})
    sid = src["name"].split("/")[-1]
    run = uc.req("POST", f"/knowledge/sources/{sid}/runs")
    batch = src.get("max_merge_items") or 100
    failed = []
    for i in range(0, len(items), batch):
        r = uc.req("POST", f"/knowledge/sources/{sid}/merge", body={"run_id": run["run_id"], "items": items[i:i + batch]})
        failed += [x for x in r.get("results", []) if x.get("outcome") == "FAILED"]
    fin = uc.req("POST", f"/knowledge/sources/{sid}/runs/{run['run_id']}/finish", body={"force": force} if force else {})
    print(f"{src_name}:", {k: fin.get(k) for k in ("state", "created_count", "replaced_count", "unchanged_count", "failed_count", "dropped_count")})
    if failed:
        print("merge errors (first 3):", failed[:3])


def matter_snippets():
    """One snippet per raw matter file. external_id is the repo path, so reruns replace in place."""
    with open(ROOT / "data" / "documents_index.csv", encoding="utf-8") as f:
        index = list(csv.DictReader(f))
    for d in index:
        text = (ROOT / d["path"]).read_text(encoding="utf-8")
        if d["path"].endswith(".json"):
            text = "\n".join(f"- {m['ts']} {m['from']}: {m['text']}" for m in json.loads(text)["messages"])
        yield {"external_id": d["path"], "source_update_time": f"{d['date']}T00:00:00Z",
               "snippet": {"display_name": f"{d['matter_id']} {d['title']}"[:200],
                           "body": f"Matter {d['matter_id']} ({d['client']}), {d['type']} by {d['author']} on {d['date']}.\n\n{text}"[:32000],
                           "synonyms": [d["matter_id"], d["client"].replace("-", " ")],
                           "asset_links": [{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL",
                                            "asset_id": FILES + d["path"]}]}}


def precedent_items(onto):
    """Executed clauses (not amendments) classified and extracted through the engine: the same values a review uses."""
    from legal_review.engine import classify
    from legal_review.extract import document_context, extract_clause
    from legal_review.parse import CONTRACTS, parse
    for c in json.loads(CONTRACTS.read_text(encoding="utf-8"))["contracts"]:
        if c["status"] != "executed" or c["version"].startswith("amendment"):
            continue
        doc = parse(c["contract_id"], c["version"], "docx")
        ctx = document_context(doc["preamble"])
        for cl in doc["clauses"]:
            ct = classify(cl, onto)
            if ct == "other":
                continue
            info = onto.clause_type(ct)
            rec = {"kind": "precedent", "contract_id": c["contract_id"], "version": c["version"], "matter_id": c["matter_id"],
                   "client": c["client"], "clause_id": cl["clause_id"], "clause_type": ct, "heading": cl["heading"],
                   "extracted": extract_clause(cl["text"], info["attributes"], ctx), "context": ctx,
                   "effective_date": c["effective_date"],
                   "citation": {"kind": "precedent", "id": f"{c['contract_id']}@{c['version']}#{cl['clause_id']}", "path": c["docx"]}}
            body = RECORD + json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n\n" + cl["text"]
            yield {"external_id": f"precedent:{rec['citation']['id']}", "source_update_time": f"{c['effective_date']}T00:00:00Z",
                   "snippet": {"display_name": f"Precedent: {c['contract_id']} {c['version']} clause {cl['clause_id']}"[:200],
                               "body": body[:32000], "synonyms": [f"precedent-{slug(ct)}", c["client"].replace("-", " ")],
                               "asset_links": [{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL",
                                                "asset_id": FILES + c["docx"]}]}}


def cmd_load(uc, args):
    ensure_domains(uc)
    run_importer(uc.uri, uc.token)
    tag_typed_pages(uc)
    load_pages(uc)
    clause_index(uc)
    sync_source(uc, "Matter files", "Documents, emails and chat threads per matter.", list(matter_snippets()), args.force)
    onto = OntologyClient.http(uc.uri + API + "/mcp/ontology", uc.token)
    sync_source(uc, "Legal review records", "Executed precedent clauses (legal_review).",
                list(precedent_items(onto)), args.force)


def cmd_search(uc, args):
    r = uc.req("POST", "/mcp/ontology", body={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                              "params": {"name": "ontology_search", "arguments": {"search_query": args.query, "max_results": 10}}})
    print(json.dumps(r.get("result", r), indent=2)[:6000])


def cmd_mcp(uc, args):
    if args.method == "tools/list":
        params = {}
    else:
        params = {"name": args.method, "arguments": json.loads(args.arguments or "{}")}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list" if args.method == "tools/list" else "tools/call", "params": params}
    print(json.dumps(uc.req("POST", "/mcp/ontology", body=body), indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uri", default=os.environ.get("UC_URI", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("UC_TOKEN"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("load")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("search")
    p.add_argument("query")
    p = sub.add_parser("mcp")
    p.add_argument("method")
    p.add_argument("arguments", nargs="?")
    a = ap.parse_args()
    uc = UC(a.uri, a.token)
    {"load": cmd_load, "search": cmd_search, "mcp": cmd_mcp}[a.cmd](uc, a)


if __name__ == "__main__":
    sys.exit(main())
