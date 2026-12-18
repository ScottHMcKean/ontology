"""Load the synthetic firm into a local Unity Catalog OSS server (ontology branch).

  python3 -m legal_ontology.local load    [--uri http://localhost:8080] [--token T]
  python3 -m legal_ontology.local search  "indemnity Kestrel"
  python3 -m legal_ontology.local mcp     tools/list | ontology_search '{"search_query":"indemnity"}'

Mapping onto the OSS primitives (domains are flat here, unlike managed Unity Ontology):
  - domains: firm (firm-wide), one per practice group, one per client, one per matter
  - pages:   ontology/pages/*.md (playbooks, glossary, matter summaries, the Kestrel decision)
  - snippets: every raw matter file (documents, emails, chats) through one knowledge source,
              the "learned" layer that a promotion step turns into pages
  - review records: client postures and executed precedent clauses, through a second source
              ("Legal review records") that legal_review.knowledge reads back (docs/oss-path.md)
Each page also gets the synonym page-<file stem> (e.g. page-position-indemnity-cap), the stable id
that legal_review looks positions up by. Stdlib only, except the review records, which need
python-docx and pypdf (legal_review parses the executed contracts to build precedents).
Idempotent: domains and pages are matched by id / (domain, display_name); each snippet source is
replaced on each sync.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = "/api/2.1/unity-catalog"


class UC:
    def __init__(self, uri, token=None):
        self.base = uri.rstrip("/") + API
        self.uri = uri.rstrip("/")
        self.token = token

    def req(self, method, path, body=None, query=None, raw_url=None):
        url = raw_url or self.base + path
        if query:
            url += "?" + "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in query.items())
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(url, data=data, method=method)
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

    def mcp(self, method, params=None):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.req("POST", "", body=body, raw_url=self.base + "/mcp/ontology")


def domain_id(tag):
    """Managed tags look like Firm/Corporate/Kestrel-Logistics/M-2026-001; OSS domains are flat."""
    leaf = tag.split("/")[-1]
    return "firm" if tag == "Firm" else re.sub(r"[^a-z0-9-]+", "-", leaf.lower())


def load_pages():
    for p in sorted((ROOT / "ontology" / "pages").glob("*.md")):
        head, body = p.read_text(encoding="utf-8").split("\n---\n", 1)
        meta = json.loads(head)
        meta["body"] = body.strip()
        meta["synonyms"] = sorted(set(meta["synonyms"]) | {f"page-{p.stem}"})
        yield meta


def snippet_items():
    """One snippet per raw matter file. external_id is the repo path, so reruns replace in place."""
    index = list(csv_rows(ROOT / "data" / "documents_index.csv"))
    for d in index:
        text = (ROOT / d["path"]).read_text(encoding="utf-8")
        if d["path"].endswith(".json"):
            chat = json.loads(text)
            text = "\n".join(f"- {m['ts']} {m['from']}: {m['text']}" for m in chat["messages"])
        yield {
            "external_id": d["path"],
            "source_update_time": f"{d['date']}T00:00:00Z",
            "snippet": {
                "display_name": f"{d['matter_id']} {d['title']}"[:200],
                "body": f"Matter {d['matter_id']} ({d['client']}), {d['type']} by {d['author']} on {d['date']}.\n\n{text}"[:32000],
                "synonyms": [d["matter_id"], d["client"].replace("-", " ")],
                "asset_links": [{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL",
                                 "asset_id": f"https://files.examplelaw.example/{d['path']}"}],
            },
        }


RECORD = "LEGAL-REVIEW-RECORD "


def review_record_items():
    """Client postures and executed precedents as snippets. external_id is stable, so reruns replace in place.

    The body starts with a JSON record (the review reads it back), then the human text.
    source_update_time is the date the fact takes effect: valid_from for a posture, effective_date for a precedent.
    """
    from legal_review.knowledge import review_records  # needs python-docx and pypdf
    for rec in review_records():
        if rec["kind"] == "client_posture":
            slug = rec["clause_type"].replace("_", "-")
            ext, date = f"posture:{rec['client']}:{rec['clause_type']}", rec["valid_from"]
            name = f"Client posture: {rec['client']}, {rec['clause_type'].replace('_', ' ')}"
            synonyms, human, link = [f"posture-{slug}", rec["client"].replace("-", " ")], rec["reason"], rec["source_path"]
        else:
            slug = rec["clause_type"].replace("_", "-")
            ext, date = f"precedent:{rec['citation']['id']}", rec["effective_date"]
            name = f"Precedent: {rec['contract_id']} {rec['version']} clause {rec['clause_id']}"
            synonyms, human, link = [f"precedent-{slug}", rec["client"].replace("-", " ")], rec["text"], rec["citation"]["path"]
            rec = {k: v for k, v in rec.items() if k != "text"}
        body = RECORD + json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n\n" + human
        yield {"external_id": ext, "source_update_time": f"{date}T00:00:00Z",
               "snippet": {"display_name": name[:200], "body": body[:32000], "synonyms": synonyms,
                           "asset_links": [{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL",
                                            "asset_id": f"https://files.examplelaw.example/{link}"}]}}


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


def csv_rows(path):
    import csv
    with open(path, encoding="utf-8") as f:
        yield from csv.DictReader(f)


def cmd_load(uc, args):
    domains = json.loads((ROOT / "ontology" / "domains.json").read_text())["domains"]
    have = {d["domain_id"]: d for d in uc.paged("/domains", "domains")}
    for d in domains:
        did = domain_id(d["tag"])
        if did in have:
            continue
        have[did] = d  # a client under two practice groups is one flat domain
        uc.req("POST", "/domains", query={"domain_id": did},
               body={"tag_key": f"firm_{did}".replace("-", "_"), "subtitle": d["subtitle"][:280],
                     "description": d["description"][:4096]})
    print(f"domains: {len(have)}")

    n_new = n_upd = 0
    for p in load_pages():
        did = domain_id(p["domain"])
        existing = [x for x in uc.paged("/knowledge/pages", "pages", filter=f'domain = "domains/{did}"')
                    if x["display_name"] == p["display_name"]]
        fields = {"display_name": p["display_name"], "description": p["description"],
                  "synonyms": p["synonyms"], "body": p["body"], "state": p["state"]}
        if existing:
            name = existing[0]["name"]
            uc.req("PATCH", f"/knowledge/{name}", query={"update_mask": ",".join(fields)}, body=fields)
            n_upd += 1
        else:
            uc.req("POST", "/knowledge/pages", query={"request_id": str(uuid.uuid4())},
                   body={"domain": f"domains/{did}", **fields})
            n_new += 1
    print(f"pages: {n_new} created, {n_upd} updated")

    sync_source(uc, "Matter files", "Documents, emails and chat threads per matter.", list(snippet_items()), args.force)
    sync_source(uc, "Legal review records", "Client postures and executed precedent clauses (legal_review).",
                list(review_record_items()), args.force)


def cmd_search(uc, args):
    r = uc.mcp("tools/call", {"name": "ontology_search", "arguments": {"search_query": args.query, "max_results": 10}})
    print(json.dumps(r.get("result", r), indent=2)[:6000])


def cmd_mcp(uc, args):
    if args.method == "tools/list":
        r = uc.mcp("tools/list")
    else:
        r = uc.mcp("tools/call", {"name": args.method, "arguments": json.loads(args.arguments or "{}")})
    print(json.dumps(r, indent=2))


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
