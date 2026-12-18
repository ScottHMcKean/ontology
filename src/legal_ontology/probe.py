"""Exercise every Ontology MCP tool against the local server and print what an agent would see.

  python3 -m legal_ontology.probe [--token T]
"""
import argparse
import json
import os

from legal_ontology.local import UC


def call(uc, tool, args):
    r = uc.mcp("tools/call", {"name": tool, "arguments": args})
    res = r.get("result", r)
    if res.get("isError"):
        return {"ERROR": res["content"][0]["text"]}
    return json.loads(res["content"][0]["text"])


def hits(d):
    return [(h.get("rank"), h.get("kind"), h.get("title"), h.get("domains")) for h in d.get("results", [])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uri", default=os.environ.get("UC_URI", "http://localhost:8080"))
    ap.add_argument("--token", default=os.environ.get("UC_TOKEN"))
    a = ap.parse_args()
    uc = UC(a.uri, a.token)

    s = call(uc, "ontology_search", {"search_query": "Kestrel indemnity decision", "max_results": 3})
    print("search:", hits(s))
    page = next(h for h in s["results"] if h["kind"] == "page")
    print("search page hit keys:", sorted(page))

    d = call(uc, "ontology_get_asset_info", {"asset_type": "knowledge_page", "asset_id": page["id"]})
    print("get_asset_info keys:", sorted(d), "| state:", d.get("state"), "| body[:80]:", (d.get("body") or "")[:80])

    dl = call(uc, "ontology_list_domains", {"page_size": 3})
    print("list_domains:", [x["name"] for x in dl.get("domains", [])], "next:", bool(dl.get("next_page_token")))

    cp = call(uc, "ontology_create_page", {
        "title": "Kestrel confidentiality carve-out",
        "content": "Confidentiality breaches are uncapped under Amendment 1 (2026-06-02).",
        "domain": "domains/m-2026-001",
        "description": "Carve-out from the 15% indemnity cap.",
        "synonyms": ["uncapped confidentiality"],
        "linked_assets": [{"asset_type": "url", "category": "SOURCE",
                           "asset_id": "https://files.examplelaw.example/data/documents/M-2026-001/04-amendment-1.md"}],
    })
    print("create_page:", cp)
    print("draft in search:", hits(call(uc, "ontology_search", {"search_query": "confidentiality carve-out"})))

    fb = call(uc, "ontology_submit_feedback", {
        "user_question": "Why is the indemnity cap 15% for Kestrel?", "search_query": "Kestrel indemnity decision",
        "citations": [{"id": page["id"], "kind": "page", "rank": 1, "usefulness_score": 1}],
        "feedback": [{"id": page["id"], "kind": "page", "rating": "positive", "reason": "cited decision"}],
        "outcome": "answered"})
    print("feedback:", fb)


if __name__ == "__main__":
    main()
