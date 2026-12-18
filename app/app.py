"""Legal ontology shim: the Unity Ontology contract on Databricks, served from a Databricks App.

- POST /mcp     MCP (Streamable HTTP, JSON responses). Tool names and arguments follow the managed Unity Ontology
                MCP tools, so an assistant switches to the managed endpoint later. review_contract runs the review
                engine in-process against these same tools, as the caller.
- GET  /        Search (governed; walls and draft privacy enforced by Unity Catalog)
- GET  /k/{id}  an item with its body, evidence and grounded concepts
- GET  /contracts  contract findings, run a review, accept / edit / reject each finding
- GET  /review  steward queue: DRAFT pages (dreaming, agents) and SKILL.md candidates
- GET  /ontology  domain tree, clause classes (critical, synonyms) and playbook positions
"""
import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import markdown as md
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

import memory
import store
from store import arr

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
    ctx.setdefault("me", store.whoami(uw(request)))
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
    evidence = [{"path": p, "id": store.by_source(w, p)} for p in arr(k.get("evidence"))]
    return page(request, "item.html", k=k, evidence=evidence, concepts=arr(k.get("concepts")))


@app.get("/contracts", response_class=HTMLResponse)
def contracts(request: Request, contract_id: str = "", version: str = "", msg: str = ""):
    w = uw(request)
    rows = store.review_findings(w, contract_id or None, version or None)
    reviews = {}
    for r in rows:
        reviews.setdefault((r["contract_id"], r["version"]), {"contract_id": r["contract_id"], "version": r["version"], "findings": []})
        reviews[(r["contract_id"], r["version"])]["findings"].append(r)
    versions = store.sql(w, f"SELECT DISTINCT contract_id, version FROM {store.SCHEMA}.clauses_governed ORDER BY 1, 2")
    return page(request, "contracts.html", reviews=list(reviews.values()), versions=versions, contract_id=contract_id,
                version=version, msg=msg, today=dt.date.today().isoformat())


@app.post("/contracts/run")
def contracts_run(request: Request, contract_id: str = Form(...), version: str = Form(...), as_of: str = Form("")):
    try:
        out = review_contract(uw(request), {"contract_id": contract_id, "version": version, "as_of": as_of or None})
        msg = (f"Reviewed {contract_id} {version}: {out['findings']} findings in {out['seconds']}s" if out["status"] == "done"
               else "Review is still running. Refresh in a minute.")
    except (RuntimeError, PermissionError, ValueError) as e:
        msg = str(e)
    return RedirectResponse("/contracts?" + urlencode({"contract_id": contract_id, "version": version, "msg": msg}), status_code=303)


@app.post("/contracts/decide")
def contracts_decide(request: Request, review_id: str = Form(...), contract_id: str = Form(...),
                     version: str = Form(...), clause_id: str = Form(...), decision: str = Form(...),
                     comment: str = Form("")):
    try:
        store.review_decide(uw(request), review_id, contract_id, version, clause_id, decision, comment)
        msg = f"Recorded {decision} on {clause_id} ({contract_id} {version})"
    except (RuntimeError, PermissionError, ValueError) as e:
        msg = str(e)
    return RedirectResponse("/contracts?" + urlencode({"contract_id": contract_id, "version": version, "msg": msg}), status_code=303)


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
    return RedirectResponse(f"/review?{urlencode({'msg': msg})}", status_code=303)


@app.get("/ontology", response_class=HTMLResponse)
def ontology(request: Request):
    w = uw(request)
    classes, positions = store.ontology(w)
    return page(request, "ontology.html", domains=store.domains_tree(w), classes=classes, positions=positions)


# ---------------------------------------------------------------- MCP

def _s(t, **kw):
    return {"type": t, **kw}


TOOLS = [
    {"name": "ontology_search",
     "description": ("Returns the pages and snippets most relevant to a question: business terms, legal concepts, "
                     "decisions, playbooks, clause classes, approved skills and source excerpts, permission-checked for "
                     "the caller. Returns context only; it does not answer. Prefer published pages when sources disagree, "
                     "cite what you use, and call ontology_submit_feedback once."),
     "inputSchema": _s("object", required=["user_question", "search_query"], properties={
         "user_question": _s("string", description="The user's question, for context and audit."),
         "search_query": _s("string", description="What to search for. Natural language works (hybrid search); whole hyphenated keys such as clause-type-indemnity-cap also match."),
         "max_results": _s("integer", minimum=1, maximum=20, default=10)})},
    {"name": "ontology_get_asset_info",
     "description": "Returns a page's full body, synonyms, applies_to and datatype (PROPERTY), asset_links, or a snippet's full source text.",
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
    {"name": "review_contract",
     "description": ("Shim extension: review one contract version against the firm playbook, client instructions and "
                     "executed precedents as of a date, using the ontology through these same tools. Stores the findings "
                     "under the contract's matter and returns them. Clauses already extracted in Delta are not re-read."),
     "inputSchema": _s("object", required=["contract_id", "version"], properties={
         "contract_id": _s("string", description="e.g. kestrel-orbis-msa"),
         "version": _s("string", description="e.g. v2, amendment-1, executed"),
         "as_of": _s("string", description="YYYY-MM-DD. Defaults to today. Decides which instructions and precedents apply.")})},
    {"name": "review_findings",
     "description": ("Shim extension: contract review findings for a contract, from review_findings_governed, with "
                     "your latest decision per finding."),
     "inputSchema": _s("object", required=["contract_id"], properties={
         "contract_id": _s("string", description="e.g. kestrel-orbis-msa"),
         "version": _s("string", description="e.g. v2, amendment-1, executed")})},
    {"name": "review_decide",
     "description": ("Shim extension: record a lawyer's accept, reject or edit on one review finding. Stored as the "
                     "caller and audited."),
     "inputSchema": _s("object", required=["review_id", "contract_id", "version", "clause_id", "decision"], properties={
         "review_id": _s("string"), "contract_id": _s("string"), "version": _s("string"),
         "clause_id": _s("string", description="e.g. 12.2. For a missing clause, missing-<clause_type>."),
         "decision": _s("string", enum=["accept", "reject", "edit"]),
         "comment": _s("string", maxLength=4000)})},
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
    {"name": "memory_facts",
     "description": ("Shim extension (not in managed Unity Ontology): bi-temporal facts for a matter, from the clause "
                     "facts. valid_on returns what was true on a date (the contract term); known_on returns what the firm "
                     "knew by a date (ingestion). Use both to explain how a term changed over time."),
     "inputSchema": _s("object", required=["matter_id"], properties={
         "matter_id": _s("string", description="e.g. M-2026-001"),
         "valid_on": _s("string", description="YYYY-MM-DD"), "known_on": _s("string", description="YYYY-MM-DD")})},
]


def _json_block(body):
    m = re.findall(r"```json\n(.*?)\n```", body or "", re.S)
    try:
        return json.loads(m[-1]) if m else {}
    except ValueError:
        return {}


def _asset(k):
    """The detail shape the review engine and other assistants read (docs/oss-path.md, 'What the shim must expose')."""
    is_page = k["kind"] != "snippet" and k["kind"] != "clause"
    data = _json_block(k.get("body")) if is_page else {}
    links = list(data.get("asset_links", []))
    if is_page and (k.get("source_path") or "").startswith("data/"):
        links.append({"category": "SOURCE", "asset_id": k["source_path"]})
    return {"name": f"{'pages' if is_page else 'snippets'}/{k['id']}", "display_name": k["title"],
            "description": k["description"], "body": k["body"], "state": k["state"], "kind": k["kind"],
            "page_type": k.get("page_type"), "synonyms": arr(k.get("synonyms")),
            "applies_to": data.get("applies_to"), "datatype": data.get("datatype"), "asset_links": links,
            "matter_id": k["matter_id"], "valid_from": k["valid_from"], "valid_to": k["valid_to"],
            "learned_at": k["learned_at"], "source_path": k["source_path"],
            "evidence": arr(k.get("evidence")), "concepts": arr(k.get("concepts"))}


def _strip(x):
    return x.split("/", 1)[1] if x and "/" in x else x


_jobs = {}  # (user, contract_id, version, as_of) -> {"done", "result", "error"}; one engine run per key
_jobs_lock = threading.Lock()
KEY_TOKEN = re.compile(r"\b(clause-type|key|position|client|precedent)[-:]\S+")
WAIT_S = 45  # a review takes minutes (one ontology call per lookup); the call waits this long, then reports running


def _run_review(w, cid, ver, as_of, job):
    t0 = time.time()
    try:
        job["result"] = _review(w, cid, ver, as_of)
        job["result"]["seconds"] = round(time.time() - t0)
    except Exception as e:  # noqa: BLE001
        job["error"] = str(e)
    job["done"] = True


def review_contract(w, args):
    """Run the review engine in-process. The ontology is read through this app's own tools, as the caller.

    Waits up to WAIT_S seconds for the result. If the review is still running, returns status running; call again
    (same arguments) to collect it, or read review_findings once it finishes."""
    cid, ver = args["contract_id"], args["version"]
    as_of = args.get("as_of") or dt.date.today().isoformat()
    key = (w.current_user.me().user_name, cid, ver, as_of)
    with _jobs_lock:
        job = _jobs.get(key)
        if job is None:
            job = {"done": False, "result": None, "error": None}
            _jobs[key] = job
            threading.Thread(target=_run_review, args=(w, cid, ver, as_of, job), daemon=True).start()
    deadline = time.time() + WAIT_S
    while not job["done"] and time.time() < deadline:
        time.sleep(1)
    if not job["done"]:
        return {"status": "running", "contract_id": cid, "version": ver, "as_of": as_of,
                "message": "Still reviewing. Call review_contract again with the same arguments to collect the result."}
    with _jobs_lock:
        _jobs.pop(key, None)
    if job["error"]:
        raise RuntimeError(job["error"])
    return {"status": "done", **job["result"]}


def _review(w, cid, ver, as_of):
    rows = store.clauses(w, cid, ver)
    if not rows:
        raise ValueError(f"no clauses for {cid} {ver} that you can see")
    head = rows[0]
    contract = {"contract_id": cid, "version": ver, "client": head["client"], "matter_id": head["matter_id"],
                "docx": head["source_path"], "context": {}}
    clauses = [{"clause_id": r["clause_id"], "heading": r["heading"], "text": r["text"], "page": r["page"],
                "clause_type": r["clause_type"], "extracted": json.loads(r["extracted"]) if r["extracted"] else None}
               for r in rows]
    try:
        from legal_review.engine import review
        from legal_review.ontology import OntologyClient
    except ImportError as e:  # the engine is vendored at deploy time (app/deploy.sh)
        raise RuntimeError("the review engine is not in this app: run app/deploy.sh") from e
    onto = OntologyClient(lambda name, a: tool_call(w, name, a, internal=True))
    findings = review(contract, clauses, as_of, onto)
    rid = f"{cid}@{ver}"  # stable per contract version, so a lawyer's decisions survive a re-run
    out = []
    for f in findings:
        clause_id = f.get("clause_id") or f"missing-{f['clause_type']}"
        out.append({"review_id": rid, "contract_id": cid, "version": ver, "matter_id": contract["matter_id"],
                    "clause_id": clause_id, "clause_type": f["clause_type"],
                    "extracted": json.dumps(f.get("extracted") or {}), "position_met": f["position_met"],
                    "verdict": f["verdict"], "severity": f["severity"], "rationale": f.get("rationale") or "",
                    "suggested_redline": f.get("suggested_redline") or "",
                    "citations": [{"kind": c.get("kind"), "id": c.get("id"), "path": c.get("path")} for c in f.get("citations", [])]})
    store.save_findings(w, cid, ver, out)
    store.audit(w, "review", "contract", rid, f"{len(out)} findings as of {as_of}, {len(onto.trace)} ontology calls")
    return {"review_id": rid, "contract_id": cid, "version": ver, "matter_id": contract["matter_id"],
            "as_of": as_of, "findings": len(out), "deviations": sum(f["verdict"] == "deviation" for f in out),
            "ontology_calls": len(onto.trace), "items": out}


def tool_call(w, name, args, internal=False):
    """One MCP tool as the caller. internal=True is the review engine's own reads: same governance, no audit row per lookup."""
    if name == "ontology_search":
        hits, hidden = store.search(w, args["search_query"], n=int(args.get("max_results", 10)))
        # Schema pages (clause classes, their attributes, the clause-type index) answer lookups by key, as the
        # review engine asks for them. Plain questions get the documents, not the schema.
        if not KEY_TOKEN.search(args["search_query"]):
            hits = [h for h in hits if h["page_type"] not in ("CLASS", "PROPERTY") and "clause-type-index" not in arr(h["synonyms"])]
        if not internal:
            store.audit(w, "search", "mcp", args["search_query"][:200], f"q={args.get('user_question', '')[:300]}")
        pages = [{"name": f"pages/{h['id']}", "display_name": h["title"], "description": h["description"],
                  "kind": h["kind"], "page_type": h["page_type"], "synonyms": arr(h["synonyms"]), "state": h["state"],
                  "matter_id": h["matter_id"], "valid_from": h["valid_from"], "valid_to": h["valid_to"], "rank": h["rank"]}
                 for h in hits if h["kind"] not in ("snippet", "clause")]
        snippets = [{"id": f"snippets/{h['id']}", "headline": h["title"], "text": h["description"], "type": "text",
                     "body": h.get("body") or "",
                     "source": {"asset_type": "external_document", "asset_id": h["source_path"]},
                     "matter_id": h["matter_id"], "source_date": h["valid_from"], "learned_at": h["learned_at"],
                     "rank": h["rank"]} for h in hits if h["kind"] in ("snippet", "clause")]
        return {"pages": pages, "snippets": snippets, "withheld_by_permissions": hidden}
    if name == "ontology_get_asset_info":
        k = store.get(w, _strip(args["asset_id"]))
        if not k:
            return {"error": "not found or not visible to you"}
        return {"asset_type": args["asset_type"].upper(), "detail": _asset(k)}
    if name == "ontology_create_page":
        ev = [a.get("asset_id") for a in args.get("linked_assets", []) if a.get("asset_id")]
        return store.create_draft(w, args["title"], args["content"], _strip(args["domain"]),
                                  args.get("description", ""), args.get("synonyms"), ev, origin="agent")
    if name == "ontology_submit_feedback":
        store.feedback(w, args)
        store.audit(w, "feedback", "mcp", args.get("search_query", "")[:200], args.get("outcome", ""))
        return {"accepted": True}
    if name == "review_contract":
        return review_contract(w, args)
    if name == "review_findings":
        rows = store.review_findings(w, args["contract_id"], args.get("version"))
        return {"contract_id": args["contract_id"], "version": args.get("version"), "findings": rows}
    if name == "review_decide":
        return store.review_decide(w, args["review_id"], args["contract_id"], args["version"], args["clause_id"],
                                   args["decision"], args.get("comment", ""))
    if name == "memory_log_session":
        return memory.log_session(w, args["assistant"], args["matter_id"], args["events"],
                                  session_id=args.get("session_id"), started_at=args.get("started_at"))
    if name == "memory_recall":
        rows = memory.recall(w, args.get("scope", "user"), args.get("query"), args.get("max_results", 10))
        return {"scope": args.get("scope", "user"), "memories": rows}
    if name == "memory_facts":
        return {"facts": store.facts(w, args["matter_id"], args.get("valid_on"), args.get("known_on"))}
    raise ValueError(f"unknown tool {name}")


@app.post("/mcp")
async def mcp(request: Request):
    msg = await request.json()
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:  # notification
        return Response(status_code=202)
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "legal-ontology-shim", "version": "0.2.0"}}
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
