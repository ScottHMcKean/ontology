"""The only ontology access in the review: ontology_search, ontology_get_asset_info and ontology_create_page (MCP).

OntologyClient(call) takes any transport, call(tool_name, args) -> dict; http(url, token) is one over JSON-RPC.
_hits and _detail read both the OSS shape ({results}, the page itself) and the shim shape ({pages, snippets},
{asset_type, detail}). Lookups are by synonym keys the loader writes (docs/oss-path.md), because search is keyword AND
with at most 10 hits.
"""
import json
import re
import urllib.request

RECORD = "LEGAL-REVIEW-RECORD "
CRITICAL_PARENT = "Critical clause"
SEARCH, DETAIL, CREATE = "ontology_search", "ontology_get_asset_info", "ontology_create_page"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")


def _pid(asset_id):
    return asset_id if "/" in asset_id else f"pages/{asset_id}"


def _hits(res):
    """Search hits as {kind, id, title, page_type, description, synonyms, body} for either server shape."""
    if "results" in res:
        return [{"kind": r.get("kind"), "id": r.get("id"), "title": r.get("title", ""), "page_type": r.get("page_type"),
                 "description": r.get("description", ""), "synonyms": r.get("synonyms", []), "body": r.get("body", "")}
                for r in res["results"]]
    pages = [{"kind": "page", "id": p.get("name"), "title": p.get("display_name", ""), "page_type": p.get("page_type"),
              "description": p.get("description", ""), "synonyms": p.get("synonyms", []), "body": ""}
             for p in res.get("pages", [])]
    snippets = [{"kind": "snippet", "id": s.get("name") or s.get("id"), "title": s.get("headline", ""),
                 "page_type": None, "description": "", "synonyms": s.get("synonyms", []), "body": s.get("body", "")}
                for s in res.get("snippets", [])]
    return pages + snippets


def _detail(res):
    d = res.get("detail", res)  # the shim wraps the asset as {asset_type, detail}
    return {**d, "title": d.get("display_name", d.get("title", "")), "body": d.get("body", ""),
            "links": d.get("asset_links") or d.get("links") or []}


def _json_block(body):
    m = re.search(r"```json\n(.*?)\n```", body or "", re.S)
    return json.loads(m.group(1)) if m else None


STOP = {"and", "of", "the", "for", "on", "to", "in", "a", "an", "or"}


def words(text):
    """Significant words in order, stop words removed."""
    return [w for w in re.findall(r"[a-z0-9][a-z0-9/\-]*", text.lower()) if w not in STOP]


class OntologyClient:
    def __init__(self, call):
        self.call = call
        self.trace = []  # one entry per MCP call: tool, args, hits (id, title, type) returned, cached
        self._memo = {}

    @classmethod
    def http(cls, url, token=None, timeout=60):
        def call(name, args):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}}).encode()
            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Content-Type", "application/json")
            req.add_header("Accept", "application/json")
            if token:
                req.add_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8")
            if text.lstrip().startswith(("event:", "data:")):  # an SSE-framed reply
                text = next(ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:"))
            res = json.loads(text)["result"]
            if res.get("isError"):
                raise RuntimeError(f"{name}: {res['content'][0]['text'][:300]}")
            return res.get("structuredContent") or json.loads(res["content"][0]["text"])
        return cls(call)

    @property
    def calls(self):
        return sum(1 for t in self.trace if not t["cached"])

    def _tool(self, name, args):
        key = name + json.dumps(args, sort_keys=True)
        if key in self._memo:
            self.trace.append({"tool": name, "args": args, "cached": True, "hits": []})
            return self._memo[key]
        res = self.call(name, args)
        self._memo[key] = res
        if name == SEARCH:
            hits = [{"id": h["id"], "title": h["title"], "type": h["page_type"] or h["kind"]} for h in _hits(res)]
        else:
            hits = [{"id": res.get("name"), "title": res.get("display_name", res.get("title", "")),
                     "type": res.get("page_type")}]
        self.trace.append({"tool": name, "args": args, "cached": False, "hits": hits})
        return res

    def search(self, query, n=10):
        return _hits(self._tool(SEARCH, {"search_query": query, "max_results": n}))

    def page(self, page_id):
        """Page detail: title, page_type, description, synonyms, body, applies_to, datatype, links."""
        return _detail(self._tool(DETAIL, {"asset_type": "knowledge_page", "asset_id": page_id}))

    # Clause classes ----------------------------------------------------------------------------------------

    def class_candidates(self, heading):
        """Clause CLASS pages whose label or synonyms match a heading: [{clause_type, label, synonyms}].

        Tries the first three significant heading words as one AND search, then each word alone (longest first).
        """
        ws = words(heading)
        queries = [" ".join(ws[:3])] + sorted(set(ws), key=len, reverse=True)[:3]
        for q in dict.fromkeys(q for q in queries if q):
            found = []
            for h in self.search(q):
                token = next((s for s in h["synonyms"] if s.startswith("clause-type-")), None)
                if h["page_type"] == "CLASS" and token:
                    names = [s for s in h["synonyms"] if not s.startswith(("clause-type-", "key:"))]
                    found.append({"clause_type": token[len("clause-type-"):].replace("-", "_"),
                                  "label": h["title"], "synonyms": names})
            if found:
                return found
        return []

    def clause_type(self, clause_type):
        """The clause class: label, synonyms, criticality (CHILD_OF 'Critical clause') and attributes.

        attributes is {key: datatype} from the PROPERTY pages whose applies_to is this class.
        """
        key = f"clause-type-{slug(clause_type)}"
        hits = self.search(key)
        cls = next((h for h in hits if h["page_type"] == "CLASS" and key in h["synonyms"]), None)
        if cls is None:
            return None
        parents = [self.page(_pid(link["asset_id"])).get("title", "") for link in self.page(cls["id"])["links"]
                   if link.get("category") == "CHILD_OF"]
        attributes = {}
        for h in hits:
            if h["page_type"] != "PROPERTY" or key not in h["synonyms"]:
                continue
            prop = self.page(h["id"])
            if prop.get("applies_to") != cls["id"]:
                continue
            attr = next((s[len("key:"):] for s in h["synonyms"] if s.startswith("key:")), None)
            if attr:
                attributes[attr] = prop.get("datatype")
        return {"clause_type": clause_type, "class_id": cls["id"], "label": cls["title"], "synonyms": cls["synonyms"],
                "critical": CRITICAL_PARENT in parents, "attributes": attributes}

    def clause_index(self):
        """Every clause type and whether it has a playbook position: [{clause_type, label, critical, position_id}]."""
        for h in self.search("clause-type-index"):
            if h["page_type"] == "DEFAULT" and "clause-type-index" in h["synonyms"]:
                return (_json_block(self.page(h["id"]).get("body")) or {}).get("clause_types", [])
        return None  # no index loaded: the missing-clause check is skipped

    # Playbook, client instructions and precedents ------------------------------------------------------------

    def position(self, clause_type):
        """The playbook position for a clause type: {position_id, label, tiers, citation}, or None."""
        key = f"position-{slug(clause_type)}"
        for h in self.search(key):
            if h["page_type"] != "DEFAULT" or key not in h["synonyms"]:
                continue
            data = _json_block(self.page(h["id"]).get("body"))
            if data and data.get("clause_type") == clause_type:
                return {"position_id": data["position_id"], "label": h["title"], "tiers": data["tiers"],
                        "citation": {"kind": "position", "id": f"page-{data['position_id']}",
                                     "path": f"ontology/legal.ttl#{data['position_id']}"}}
        return None

    def instruction(self, client, clause_type, as_of):
        """The client instruction in force for a client and clause type on as_of, or None.

        Returns {instruction_id, label, checks, valid_from, description, citation}; citation.path is the source file.
        """
        keys = f"client-{slug(client)} clause-type-{slug(clause_type)}"
        for h in self.search(keys):
            if h["page_type"] != "DEFAULT":
                continue
            page = self.page(h["id"])
            data = _json_block(page.get("body"))
            if not data or data.get("clause_type") != clause_type or data.get("client") != client:
                continue
            if data.get("valid_from", "") > as_of:
                continue
            source = next((link["asset_id"] for link in page["links"] if link.get("category") == "SOURCE"), "")
            return {"instruction_id": data["instruction_id"], "label": h["title"], "checks": data["checks"],
                    "valid_from": data["valid_from"], "description": page.get("description", ""),
                    "citation": {"kind": "client_instruction", "id": data["instruction_id"],
                                 "path": source.split("files.examplelaw.example/")[-1]}}
        return None

    def precedents(self, clause_type, as_of, exclude_contract):
        """Executed clause records of the same type, effective on or before as_of, from other contracts.

        Each record: {contract_id, version, clause_id, clause_type, extracted, effective_date, citation}.
        """
        key = f"precedent-{slug(clause_type)}"
        out = []
        for h in self.search(key):
            if h["kind"] != "snippet" or not h["body"].startswith(RECORD):
                continue
            rec = json.loads(h["body"][len(RECORD):].split("\n", 1)[0])
            if (rec["clause_type"] == clause_type and rec["effective_date"] <= as_of
                    and rec["contract_id"] != exclude_contract):
                out.append(rec)
        return out

    def create_decision(self, title, content, matter_id, source_url):
        """A DRAFT decision page in the matter's domain. Never publishes."""
        args = {"title": title, "content": content, "domain": f"domains/{slug(matter_id)}",
                "description": "Lawyer-accepted deviation from the playbook. Draft for review.",
                "synonyms": ["contract review decision"],
                "linked_assets": [{"asset_type": "url", "category": "SOURCE", "asset_id": source_url}]}
        res = self.call(CREATE, args)
        self.trace.append({"tool": CREATE, "args": {**args, "content": f"<{len(content)} chars>"}, "cached": False,
                           "hits": [{"id": res.get("name"), "title": args["title"], "type": "DRAFT"}]})
        return res
