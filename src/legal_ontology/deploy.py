"""Deploy ontology/ (domains.json + pages/*.md) to Unity Ontology through the REST APIs.

  uv run --with databricks-sdk python -m legal_ontology.deploy --profile <p> [--dry-run] [--publish-domains]
  uv run --with databricks-sdk python -m legal_ontology.deploy --profile <p> --destroy

Domains are account-level: they are visible across the whole account, so everything
is keyed under the Firm/ tag prefix. State is tracked in ontology/.deployed.json.
Idempotent: re-running updates existing domains (matched by tag_key) and pages
(matched by domain + display_name).
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ONT = ROOT / "ontology"
STATE = ONT / ".deployed.json"
ACCOUNT_DOMAIN_LIMIT = 300


def load_pages():
    pages = []
    for p in sorted((ONT / "pages").glob("*.md")):
        head, body = p.read_text(encoding="utf-8").split("\n---\n", 1)
        meta = json.loads(head)
        meta["body"] = body.strip()
        pages.append(meta)
    return pages


def paged(w, path, key, **query):
    token = None
    while True:
        q = dict(query)
        if token:
            q["page_token"] = token
        r = w.api_client.do("GET", path, query=q)
        yield from r.get(key, [])
        token = r.get("next_page_token")
        if not token:
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--publish-domains", action="store_true", help="make domains visible to everyone (default: draft)")
    ap.add_argument("--destroy", action="store_true")
    a = ap.parse_args()

    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient(profile=a.profile)
    api = w.api_client.do

    existing = {d["tag_key"]: d for d in paged(w, "/api/2.0/domains", "domains")}
    state = json.loads(STATE.read_text()) if STATE.exists() else {"domains": {}, "pages": {}}

    if a.destroy:
        for key, name in list(state["pages"].items()):
            api("DELETE", f"/api/2.0/knowledge/{name}")
            print("deleted page", key)
        # deepest first
        for tag in sorted(state["domains"], key=lambda t: -t.count("/")):
            did = state["domains"][tag]
            api("DELETE", f"/api/2.0/domains/{did}", query={"force": "true"})
            print("deleted domain", tag)
            try:
                w.tag_policies.delete_tag_policy(tag)
            except Exception as e:  # noqa: BLE001
                print("  tag policy not deleted:", e)
        STATE.unlink(missing_ok=True)
        return

    domains = json.loads((ONT / "domains.json").read_text())["domains"]
    domains.sort(key=lambda d: d["tag"].count("/"))  # parents first
    need = sum(1 for d in domains if d["tag"] not in existing)
    if len(existing) + need > ACCOUNT_DOMAIN_LIMIT and not a.dry_run:
        raise SystemExit(f"Account has {len(existing)} domains, limit {ACCOUNT_DOMAIN_LIMIT}; "
                         f"this deploy needs {need} more. Use an account with headroom or trim ontology/domains.json.")
    ids = {}
    from databricks.sdk.service.tags import TagPolicy
    policies = {t.tag_key for t in w.tag_policies.list_tag_policies()}
    for d in domains:
        tag = d["tag"]
        parent = tag.rsplit("/", 1)[0] if "/" in tag else None
        body = {"tag_key": tag, "subtitle": d["subtitle"][:280], "description": d["description"][:4096],
                "draft": not a.publish_domains}
        if parent:
            body["parent_domain_id"] = ids.get(parent) or existing[parent]["domain_id"]
        if tag not in policies and not a.dry_run:  # a domain is backed by a governed tag
            w.tag_policies.create_tag_policy(TagPolicy(tag_key=tag, description=d["subtitle"][:200]))
            print("created tag policy", tag)
        if tag in existing:
            ids[tag] = existing[tag]["domain_id"]
            if not a.dry_run:
                api("PATCH", f"/api/2.0/domains/{ids[tag]}", query={"update_mask": "subtitle,description"},
                    body={"subtitle": body["subtitle"], "description": body["description"]})
            print("updated domain", tag)
        else:
            if a.dry_run:
                ids[tag] = f"dry-{tag}"
                print("would create domain", tag)
                continue
            r = api("POST", "/api/2.0/domains", body=body)
            ids[tag] = r["domain_id"]
            print("created domain", tag)
        state["domains"][tag] = ids[tag]

    for p in load_pages():
        did = ids[p["domain"]]
        dname = f"domains/{did}"
        key = f"{p['domain']}::{p['display_name']}"
        if a.dry_run:
            print("would upsert page", key)
            continue
        found = None
        if not did.startswith("dry-"):
            for pg in paged(w, "/api/2.0/knowledge/pages", "pages", filter=f'domain = "{dname}"'):
                if pg["display_name"] == p["display_name"]:
                    found = pg["name"]
        fields = {"display_name": p["display_name"], "description": p["description"], "synonyms": p["synonyms"],
                  "body": p["body"], "state": p["state"]}
        if found:
            api("PATCH", f"/api/2.0/knowledge/{found}", query={"update_mask": ",".join(fields)}, body=fields)
            state["pages"][key] = found
            print("updated page", key)
        else:
            r = api("POST", "/api/2.0/knowledge/pages", body={"domain": dname, **fields})
            state["pages"][key] = r["name"]
            print("created page", key)

    if not a.dry_run:
        STATE.write_text(json.dumps(state, indent=2))


if __name__ == "__main__":
    main()
