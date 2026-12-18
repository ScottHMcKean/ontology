"""Ontology access for the review: playbook positions, client postures and executed precedents.

Backends answer the same four questions. Every answer carries a citation {kind, id, path}.
  FileBackend  reads ontology/playbook/*.json and the executed contracts directly (tests, offline).
  McpBackend   any Ontology MCP endpoint with the tools ontology_search, ontology_get_asset_info and
               ontology_create_page. "uc-oss" is this class pointed at the local Unity Catalog OSS server.

On the OSS server the same facts are loaded by legal_ontology.local: position pages (ontology/pages/position-*.md,
synonym page-position-<slug>), and client postures and precedents as snippets (synonyms posture-<slug> and
precedent-<slug>, body starting with LEGAL-REVIEW-RECORD and a JSON record). Search matches hyphenated words, not
underscores, which is why the slugs use hyphens.
"""
import json
import re
import urllib.request

from .common import CONTRACTS, POSITIONS, POSTURES, read_json
from .classify import classify
from .extract import extract
from .parse import parse

TIERS = ("preferred", "fallback", "walk_away")
RECORD = "LEGAL-REVIEW-RECORD "


def slug(clause_type):
    return clause_type.replace("_", "-")


def position_page_id(clause_type):
    return f"page-position-{slug(clause_type)}"


def position_path(clause_type):
    return f"ontology/pages/position-{slug(clause_type)}.md"


def build_precedents():
    """Executed, non-amendment contracts parsed and extracted with the rules. Used by FileBackend and the loader."""
    out = []
    for c in read_json(CONTRACTS)["contracts"]:
        if c["status"] != "executed" or c["version"].startswith("amendment"):
            continue
        doc = extract(classify(parse(c["contract_id"], c["version"], "docx")))
        for cl in doc["clauses"]:
            if cl["clause_type"] == "other":
                continue
            out.append({"kind": "precedent", "contract_id": c["contract_id"], "version": c["version"],
                        "matter_id": c["matter_id"], "client": c["client"], "clause_id": cl["clause_id"],
                        "clause_type": cl["clause_type"], "heading": cl["heading"], "text": cl["text"],
                        "extracted": cl["extracted"], "context": doc["context"],
                        "effective_date": c["effective_date"],
                        "citation": {"kind": "precedent", "id": f"{c['contract_id']}@{c['version']}#{cl['clause_id']}",
                                     "path": c["docx"]}})
    return out


def review_records():
    """Everything the loader publishes as legal review snippets: client postures, then precedents."""
    for p in read_json(POSTURES)["postures"]:
        yield {"kind": "client_posture", **p}
    yield from build_precedents()


def parse_params(s):
    """'cap_pct_tcv_min: 20' or 'customer_right: true, fee: "none"' -> dict. Values are JSON."""
    out = {}
    for pair in re.split(r",\s*(?=[a-z_]+:\s)", s.strip()):
        key, value = pair.split(":", 1)
        out[key.strip()] = json.loads(value.strip())
    return out


TEXT_LINE = re.compile(r"^- \*\*(Preferred|Fallback|Walk-away):\*\*\s*(.+)$", re.M)
PARAM_LINE = re.compile(r"^- (preferred|fallback|walk-away): `(.+)`$", re.M)
TEXT_TIER = {"Preferred": "preferred", "Fallback": "fallback", "Walk-away": "walk_away"}
PARAM_TIER = {"preferred": "preferred", "fallback": "fallback", "walk-away": "walk_away"}


def parse_position_body(body):
    """Read tiers from a position page's '## Position' and '## Parameters' sections."""
    texts = {TEXT_TIER[k]: v for k, v in TEXT_LINE.findall(body)}
    params = {PARAM_TIER[k]: parse_params(v) for k, v in PARAM_LINE.findall(body)}
    return {t: {"text": texts.get(t, ""), "params": params.get(t, {})} for t in TIERS}


class OntologyBackend:
    name = "base"

    def __init__(self):
        self.calls = []  # audit trail, copied into the session log

    def _log(self, tool, args, note):
        self.calls.append({"tool": tool, "args": args, "note": note})

    def position(self, clause_type):
        raise NotImplementedError

    def client_posture(self, client, clause_type, as_of):
        raise NotImplementedError

    def precedents(self, clause_type, as_of, exclude_contract):
        raise NotImplementedError

    def create_decision_draft(self, title, content, matter_id, source_url):
        raise NotImplementedError


class FileBackend(OntologyBackend):
    name = "file"

    def __init__(self):
        super().__init__()
        self._positions = {p["clause_type"]: p for p in read_json(POSITIONS)["positions"]}
        self._postures = read_json(POSTURES)["postures"]
        self._precedents = None

    def position(self, clause_type):
        p = self._positions.get(clause_type)
        self._log("read playbook/positions.json", {"clause_type": clause_type}, "hit" if p else "none")
        if not p:
            return None
        return {"clause_type": clause_type, "label": p["label"],
                "tiers": {t: p[t] for t in TIERS}, "rationale": p["rationale"],
                "citation": {"kind": "position", "id": p["page_id"], "path": position_path(clause_type)}}

    def client_posture(self, client, clause_type, as_of):
        for p in self._postures:
            if p["client"] == client and p["clause_type"] == clause_type and p["valid_from"] <= as_of:
                self._log("read playbook/client_posture.json", {"client": client, "clause_type": clause_type}, "hit")
                return {"params": p["params"], "reason": p["reason"], "valid_from": p["valid_from"],
                        "citation": {"kind": "client_posture", "id": f"client-posture:{client}:{clause_type}",
                                     "path": p["source_path"]}}
        return None

    def precedents(self, clause_type, as_of, exclude_contract):
        if self._precedents is None:
            self._precedents = build_precedents()
        hits = [p for p in self._precedents if p["clause_type"] == clause_type
                and p["effective_date"] <= as_of and p["contract_id"] != exclude_contract]
        self._log("executed contracts (parsed)", {"clause_type": clause_type, "as_of": as_of}, f"{len(hits)} hits")
        return hits


class McpBackend(OntologyBackend):
    """Ontology MCP over Streamable HTTP (JSON responses). Same tool names as managed Unity Ontology and the shim."""

    def __init__(self, url, token=None, name="mcp"):
        super().__init__()
        self.url, self.token, self.name = url, token, name

    def _tool(self, name, args):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": args}}).encode()
        req = urllib.request.Request(self.url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read())["result"]
        if result.get("isError"):
            raise RuntimeError(f"{name}: {result['content'][0]['text'][:300]}")
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    def _search(self, query, n=10):
        res = self._tool("ontology_search", {"search_query": query, "max_results": n})
        return res.get("results", [])

    def position(self, clause_type):
        key = position_page_id(clause_type)
        hits = [h for h in self._search(key, 5) if h["kind"] == "page" and key in h.get("synonyms", [])]
        self._log("ontology_search", {"search_query": key}, f"{len(hits)} page hit(s)")
        if not hits:
            return None
        page = self._tool("ontology_get_asset_info", {"asset_type": "knowledge_page", "asset_id": hits[0]["id"]})
        self._log("ontology_get_asset_info", {"asset_id": hits[0]["id"]}, page.get("title", ""))
        tiers = parse_position_body(page.get("body", ""))
        return {"clause_type": clause_type, "label": page.get("title", ""), "tiers": tiers,
                "rationale": "", "citation": {"kind": "position", "id": key, "path": position_path(clause_type)}}

    def _records(self, query, kind):
        for h in self._search(query):
            body = h.get("body") or ""
            if h["kind"] == "snippet" and body.startswith(RECORD):
                rec = json.loads(body[len(RECORD):body.index("\n")])
                if rec.get("kind") == kind:
                    yield rec

    def client_posture(self, client, clause_type, as_of):
        query = f"posture-{slug(clause_type)} {client}"
        recs = [r for r in self._records(query, "client_posture")
                if r["client"] == client and r["clause_type"] == clause_type and r["valid_from"] <= as_of]
        self._log("ontology_search", {"search_query": query}, f"{len(recs)} posture(s) in force")
        if not recs:
            return None
        r = max(recs, key=lambda x: x["valid_from"])
        return {"params": r["params"], "reason": r["reason"], "valid_from": r["valid_from"],
                "citation": {"kind": "client_posture", "id": f"client-posture:{client}:{clause_type}",
                             "path": r["source_path"]}}

    def precedents(self, clause_type, as_of, exclude_contract):
        query = f"precedent-{slug(clause_type)}"
        hits = [r for r in self._records(query, "precedent")
                if r["clause_type"] == clause_type and r["effective_date"] <= as_of
                and r["contract_id"] != exclude_contract]
        self._log("ontology_search", {"search_query": query, "as_of": as_of}, f"{len(hits)} citable precedent(s)")
        return hits

    def create_decision_draft(self, title, content, matter_id, source_url):
        args = {"title": title, "content": content, "domain": f"domains/{matter_id.lower()}",
                "description": "Lawyer-accepted deviation from the playbook. Draft for review.",
                "synonyms": ["contract review decision"],
                "linked_assets": [{"asset_type": "url", "category": "SOURCE", "asset_id": source_url}]}
        res = self._tool("ontology_create_page", args)
        self._log("ontology_create_page", {"title": title, "domain": args["domain"]}, str(res)[:200])
        return res


def make_backend(name, url=None, token=None):
    """uc-oss: the local Unity Catalog OSS server. mcp: any Ontology MCP endpoint given by --url. file: JSON files."""
    if name == "file":
        return FileBackend()
    if name == "uc-oss":
        return McpBackend(url or "http://localhost:8080/api/2.1/unity-catalog/mcp/ontology", token, name="uc-oss")
    if name == "mcp":
        if not url:
            raise SystemExit("--backend mcp needs --url (or ONTOLOGY_MCP_URL)")
        return McpBackend(url, token)
    raise SystemExit(f"unknown backend {name}")
