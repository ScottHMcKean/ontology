"""Legal ontology shim: the Unity Ontology contract on Databricks, today.

- POST /mcp       Ontology MCP (Streamable HTTP, JSON responses). Tool names and arguments follow the
                  managed Unity Ontology MCP tools, so an assistant can switch to the managed endpoint later.
- GET  /          search as yourself; walls and draft privacy enforced by Unity Catalog
- GET  /k/{id}    an item with its evidence, concepts and bi-temporal facts
- GET  /review    steward queue: draft pages (dreaming, agents) and SKILL.md candidates
- GET  /model     the domain tree and the ontology model
- GET  /audit     every write and agent call
- GET  /memory    tier 1 (yours and matter memory) beside tier 2 (firm-approved)
- GET  /contracts contract reviews from review_findings_governed, with accept / reject per finding
"""
import json
import os
from pathlib import Path
from urllib.parse import urlencode

import markdown as md
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

import memory
import store

app = FastAPI(title="Legal ontology shim")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["md"] = lambda s: md.markdown(s or "", extensions=["tables", "fenced_code"])


def user_token(request: Request):
    tok = request.headers.get("x-forwarded-access-token")
    if not tok:
        auth = request.headers.get("authorization", "")
        tok = auth[7:] if auth.lower().startswith("bearer ") and os.environ.get("ALLOW_BEARER") else None
    return tok


def uw(request: Request):
    return store.user_client(user_token(request))


def page(request, name, **ctx):
    w = uw(request)
    ctx.setdefault("me", store.whoami(w))
    return templates.TemplateResponse(request, name, ctx)


# ---------------------------------------------------------------- UI

@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = "", as_of: str = "", kind: str = ""):
    w = uw(request)
    hits, hidden = ([], 0)
    if q:
        hits, hidden = store.search(w, q, n=15, as_of=as_of or None, kinds=[kind] if kind else None)
        store.audit(w, "search", "query", q[:200], f"{len(hits)} hits, {hidden} not visible to caller")
    return page(request, "home.html", q=q, as_of=as_of, kind=kind, hits=hits, hidden=hidden)


@app.get("/k/{oid}", response_class=HTMLResponse)
def item(request: Request, oid: str):
    w = uw(request)
    k = store.get(w, oid)
    if not k:
        return page(request, "missing.html", oid=oid)
    evidence = []
    for p in json.loads(k["evidence"]) if k.get("evidence") else []:
        evidence.append({"path": p, "id": store.by_source(w, p)})
    facts = store.facts(w, k["matter_id"]) if k.get("matter_id") else []
    return page(request, "item.html", k=k, evidence=evidence, facts=facts,
                concepts=json.loads(k["concepts"]) if k.get("concepts") else [])


@app.get("/facts/{matter_id}", response_class=HTMLResponse)
def facts_view(request: Request, matter_id: str, valid_on: str = "", known_on: str = ""):
    w = uw(request)
    rows = store.facts(w, matter_id, valid_on or None, known_on or None)
    return page(request, "facts.html", matter_id=matter_id, rows=rows, valid_on=valid_on, known_on=known_on)


@app.get("/review", response_class=HTMLResponse)
def review(request: Request, msg: str = ""):
    w = uw(request)
    pages, skills = store.drafts(w)
    return page(request, "review.html", pages=pages, skills=skills, steward=store.is_steward(w), msg=msg)


@app.post("/review/{kind}/{oid}")
def do_review(request: Request, kind: str, oid: str, decision: str = Form(...)):
    w = uw(request)
    approve = decision == "approve"
    if kind == "page":
        store.review_page(w, oid, approve)
        msg = f"{'Published' if approve else 'Rejected'} {oid}"
    else:
        path = store.review_skill(w, oid, approve)
        msg = f"Approved {oid}: {path}" if approve else f"Rejected {oid}"
    return RedirectResponse(f"/review?msg={msg}", status_code=303)


@app.get("/model", response_class=HTMLResponse)
def model(request: Request):
    w = uw(request)
    return page(request, "model.html", domains=store.domains_tree(w), model=store.model(w))


@app.get("/audit", response_class=HTMLResponse)
def audit(request: Request):
    return page(request, "audit.html", rows=store.audit_rows(uw(request)))


@app.get("/memory", response_class=HTMLResponse)
def memory_page(request: Request, q: str = ""):
    w = uw(request)
    mine = memory.recall(w, "user", q or None, n=20)
    matter = memory.recall(w, "matter", q or None, n=20)
    firm = store.firm_approved(w, q or None, n=20)
    return page(request, "memory.html", q=q, mine=mine, matter=matter, firm=firm)


@app.get("/contracts", response_class=HTMLResponse)
def contracts(request: Request, contract_id: str = "", version: str = "", msg: str = ""):
    w = uw(request)
    rows, err = store.review_findings(w, contract_id or None, version or None)
    reviews = {}
    for r in rows:
        key = (r["contract_id"], r["version"])
        reviews.setdefault(key, {"contract_id": r["contract_id"], "version": r["version"], "findings": []})
        reviews[key]["findings"].append(r)
    return page(request, "contracts.html", reviews=list(reviews.values()), err=err, contract_id=contract_id,
                version=version, msg=msg)


@app.post("/contracts/decide")
def contracts_decide(request: Request, review_id: str = Form(...), contract_id: str = Form(...),
                     version: str = Form(...), clause_id: str = Form(...), decision: str = Form(...),
                     comment: str = Form("")):
    w = uw(request)
    try:
        store.review_decide(w, review_id, contract_id, version, clause_id, decision, comment)
        msg = f"Recorded {decision} on {clause_id} ({contract_id} {version})"
    except (RuntimeError, PermissionError, ValueError) as e:
        msg = str(e)
    return RedirectResponse("/contracts?" + urlencode({"contract_id": contract_id, "version": version, "msg": msg}), status_code=303)


# ---------------------------------------------------------------- MCP

def _s(t, **kw):
    return {"type": t, **kw}


TOOLS = [
    {"name": "ontology_search",
     "description": ("Returns the pages and snippets most relevant to a question: business terms, legal concepts, "
                     "decisions, playbooks, approved skills and source excerpts, permission-checked for the caller. "
                     "Returns context only; it does not answer. Prefer published pages when sources disagree, "
                     "cite what you use, and call ontology_submit_feedback once."),
     "inputSchema": _s("object", required=["user_question", "search_query"], properties={
         "user_question": _s("string", description="The user's question, for context and audit."),
         "search_query": _s("string", description="What to search for. Natural language works (hybrid search)."),
         "max_results": _s("integer", minimum=1, maximum=20, default=10)})},
    {"name": "ontology_get_asset_info",
     "description": "Returns a page's full body, evidence and links, or a snippet's full source text.",
     "inputSchema": _s("object", required=["asset_type", "asset_id"], properties={
         "asset_type": _s("string", enum=["knowledge_page", "snippet"]),
         "asset_id": _s("string", description="pages/{id}, snippets/{id}, or the bare id from search.")})},
    {"name": "ontology_create_page",
     "description": ("Saves something the agent learned, such as a decision with its reason or a corrected rule, as a "
                     "DRAFT page for a steward to review. Never publishes. Cite sources in linked_assets."),
     "inputSchema": _s("object", required=["title", "content", "description", "domain"], properties={
         "title": _s("string", minLength=1, maxLength=200),
         "content": _s("string", maxLength=50000, description="Markdown body: what, why, effective date, evidence."),
         "description": _s("string", maxLength=2000),
         "domain": _s("string", description="domains/{id}, e.g. domains/firm-corporate-kestrel-logistics-m-2026-001"),
         "synonyms": _s("array", items=_s("string"), maxItems=50),
         "linked_assets": _s("array", maxItems=10, items=_s("object", properties={
             "asset_type": _s("string"), "asset_id": _s("string")})),
         "request_id": _s("string")})},
    {"name": "ontology_submit_feedback",
     "description": "Records which results helped. Call once after using search results.",
     "inputSchema": _s("object", required=["user_question"], properties={
         "user_question": _s("string"), "search_query": _s("string"),
         "citations": _s("array", items=_s("object")), "feedback": _s("array", items=_s("object")),
         "outcome": _s("string")})},
    {"name": "memory_log_session",
     "description": ("Shim extension (not in managed Unity Ontology): log a session from any assistant, or append events "
                     "to one already logged. Stored as the caller and audited. Dreaming distills it into tier 1 memory."),
     "inputSchema": _s("object", required=["assistant", "matter_id", "events"], properties={
         "assistant": _s("string", description="Which assistant, e.g. Drafting assistant"),
         "matter_id": _s("string", description="e.g. M-2026-001. Must be a matter you can see."),
         "session_id": _s("string", description="Optional. Reuse one you logged to append events."),
         "started_at": _s("string", description="Optional ISO timestamp"),
         "events": _s("array", minItems=1, maxItems=200, items=_s("object", required=["type"], properties={
             "ts": _s("string"), "type": _s("string", enum=list(memory.EVENT_TYPES)), "text": _s("string"),
             "tool": _s("string"), "ref": _s("string"), "note": _s("string"), "args": _s("object")}))})},
    {"name": "memory_recall",
     "description": ("Shim extension: tier 1 memory for the caller, the same whichever assistant asks. scope user: the "
                     "caller's own memories and sessions. scope matter: memories for matters the caller can see. "
                     "Optional query filters by keyword."),
     "inputSchema": _s("object", properties={
         "scope": _s("string", enum=["user", "matter"], default="user"),
         "query": _s("string", description="Optional keywords, e.g. 'indemnity cap renewal'"),
         "max_results": _s("integer", minimum=1, maximum=50, default=10)})},
    {"name": "review_findings",
     "description": ("Shim extension: contract review findings for a contract, from review_findings_governed, with "
                     "your latest decision per finding. Returns a message if the review view is not built yet."),
     "inputSchema": _s("object", required=["contract_id"], properties={
         "contract_id": _s("string", description="e.g. kestrel-orbis-msa"),
         "version": _s("string", description="e.g. v1, v2, amendment-1, executed")})},
    {"name": "review_decide",
     "description": ("Shim extension: record a lawyer's accept, reject or edit on one review finding. Stored as the "
                     "caller and audited."),
     "inputSchema": _s("object", required=["review_id", "contract_id", "version", "clause_id", "decision"], properties={
         "review_id": _s("string"), "contract_id": _s("string"), "version": _s("string"),
         "clause_id": _s("string", description="e.g. 12.2"),
         "decision": _s("string", enum=["accept", "reject", "edit"]),
         "comment": _s("string", maxLength=4000)})},
    {"name": "memory_facts",
     "description": ("Shim extension (not in managed Unity Ontology): bi-temporal facts for a matter. valid_on returns "
                     "what was true on a date; known_on returns what the firm knew by a date. Use both to explain "
                     "how a term changed over time."),
     "inputSchema": _s("object", required=["matter_id"], properties={
         "matter_id": _s("string", description="e.g. M-2026-001"),
         "valid_on": _s("string", description="YYYY-MM-DD"), "known_on": _s("string", description="YYYY-MM-DD")})},
]


def _strip(x):
    return x.split("/", 1)[1] if x and "/" in x else x


def tool_call(w, name, args):
    if name == "ontology_search":
        hits, hidden = store.search(w, args["search_query"], n=int(args.get("max_results", 10)))
        store.audit(w, "search", "mcp", args["search_query"][:200], f"q={args.get('user_question', '')[:300]}")
        pages = [{"name": f"pages/{h['id']}", "display_name": h["title"], "description": h["description"],
                  "kind": h["kind"], "state": h["state"], "matter_id": h["matter_id"], "valid_from": h["valid_from"],
                  "valid_to": h["valid_to"], "rank": h["rank"]} for h in hits if h["kind"] != "snippet"]
        snippets = [{"id": f"snippets/{h['id']}", "headline": h["title"], "text": h["description"], "type": "text",
                     "source": {"asset_type": "external_document", "asset_id": h["source_path"]},
                     "matter_id": h["matter_id"], "source_date": h["valid_from"], "learned_at": h["learned_at"],
                     "rank": h["rank"]} for h in hits if h["kind"] == "snippet"]
        return {"pages": pages, "snippets": snippets, "withheld_by_permissions": hidden}
    if name == "ontology_get_asset_info":
        k = store.get(w, _strip(args["asset_id"]))
        if not k:
            return {"error": "not found or not visible to you"}
        return {"asset_type": args["asset_type"].upper(), "detail": {
            "name": f"{'pages' if k['kind'] != 'snippet' else 'snippets'}/{k['id']}", "display_name": k["title"],
            "description": k["description"], "body": k["body"], "state": k["state"], "kind": k["kind"],
            "matter_id": k["matter_id"], "valid_from": k["valid_from"], "valid_to": k["valid_to"],
            "learned_at": k["learned_at"], "source_path": k["source_path"],
            "evidence": json.loads(k["evidence"]) if k.get("evidence") else [],
            "concepts": json.loads(k["concepts"]) if k.get("concepts") else []}}
    if name == "ontology_create_page":
        ev = [a.get("asset_id") for a in args.get("linked_assets", []) if a.get("asset_id")]
        return store.create_draft(w, args["title"], args["content"], _strip(args["domain"]),
                                  args.get("description", ""), args.get("synonyms"), ev, origin="agent")
    if name == "ontology_submit_feedback":
        store.feedback(w, args)
        store.audit(w, "feedback", "mcp", args.get("search_query", "")[:200], args.get("outcome", ""))
        return {"accepted": True}
    if name == "memory_facts":
        return {"facts": store.facts(w, args["matter_id"], args.get("valid_on"), args.get("known_on"))}
    if name == "memory_log_session":
        return memory.log_session(w, args["assistant"], args["matter_id"], args["events"],
                                  session_id=args.get("session_id"), started_at=args.get("started_at"))
    if name == "memory_recall":
        rows = memory.recall(w, args.get("scope", "user"), args.get("query"), args.get("max_results", 10))
        return {"scope": args.get("scope", "user"), "memories": rows}
    if name == "review_findings":
        rows, err = store.review_findings(w, args["contract_id"], args.get("version"))
        out = {"contract_id": args["contract_id"], "version": args.get("version"), "findings": rows}
        if err:
            out["message"] = err
        return out
    if name == "review_decide":
        return store.review_decide(w, args["review_id"], args["contract_id"], args["version"], args["clause_id"],
                                   args["decision"], args.get("comment", ""))
    raise ValueError(f"unknown tool {name}")


@app.post("/mcp")
async def mcp(request: Request):
    msg = await request.json()
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:  # notification
        return Response(status_code=202)
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "legal-ontology-shim", "version": "0.1.0"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            out = tool_call(uw(request), params["name"], params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(out, default=str)}], "isError": False}
        except Exception as e:  # noqa: BLE001
            result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
    elif method == "ping":
        result = {}
    else:
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})
    return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": result})


@app.get("/mcp")
def mcp_get():
    return Response(status_code=405)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("DATABRICKS_APP_PORT", 8000)))
