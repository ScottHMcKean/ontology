"""Retrieval eval over the Ontology MCP endpoint: do the expected sources come back for each question?

  python3 eval/run_mcp.py --url http://localhost:8765/mcp
  python3 eval/run_mcp.py --url https://<app-url>/mcp --token "$(databricks auth token --profile <p> | jq -r .access_token)"

Scores retrieval only (no LLM): a question passes when every must_cite path appears in the top results,
and expect_no_answer questions pass when no result title mentions the absent term.
"""
import argparse
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def call(url, token, name, args):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={"content-type": "application/json"})
    if token:
        req.add_header("authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.loads(r.read())["result"]
    if res.get("isError"):
        raise RuntimeError(res["content"][0]["text"])
    return json.loads(res["content"][0]["text"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8765/mcp")
    ap.add_argument("--token")
    ap.add_argument("--k", type=int, default=10)
    a = ap.parse_args()
    qs = json.loads((ROOT / "eval" / "questions.json").read_text())["questions"]
    passed = 0
    for q in qs:
        r = call(a.url, a.token, "ontology_search", {"user_question": q["question"], "search_query": q["question"],
                                                     "max_results": a.k})
        paths = ["data/" + s["source"]["asset_id"] for s in r["snippets"]]
        titles = [p["display_name"] for p in r["pages"]] + [s["headline"] for s in r["snippets"]]
        if q.get("expect_no_answer"):
            ok = not any(q["absent_term"] in t.lower() for t in titles)  # nothing in the corpus covers it
        else:
            ok = all(c in paths for c in q["must_cite"]) if q["must_cite"] else bool(titles)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} {q['id']} {q['question']}")
        print(f"     top: {titles[:4]}  withheld={r.get('withheld_by_permissions')}")
        if not ok and q["must_cite"]:
            print(f"     missing: {[c for c in q['must_cite'] if c not in paths]}")
    print(f"\n{passed}/{len(qs)} passed")


if __name__ == "__main__":
    main()
