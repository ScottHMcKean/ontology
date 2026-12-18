# Legal ontology: a governed memory layer for legal assistants

An open build of a governed memory and context layer for legal AI assistants, using the
[Unity Ontology](https://docs.databricks.com/aws/en/unity-ontology) primitives. Everything here is synthetic:
a fictional firm, **Example Law LLP**, with no real firms, clients or matters.

**Start here: [docs/end-to-end.md](docs/end-to-end.md)**, a contract review run end to end on open source and on Databricks.

It has three parts:

1. **Local Unity Ontology (OSS):** load the firm into the open-source Unity Catalog `ontology` branch to learn the
   primitives: domains, pages, typed pages, snippets, sources and the Ontology MCP tools.
   See [docs/local-oss-learnings.md](docs/local-oss-learnings.md).
2. **The shim on Databricks:** ingestion, grounding, dreaming and skill mining in SQL; Vector Search for recall;
   Unity Catalog for matter bounds and ethical walls; a Databricks App serving the Ontology MCP contract
   with a steward review UI.
3. **Managed Unity Ontology:** `src/legal_ontology/deploy.py` pushes the same ontology-as-code to the managed
   Domains and Pages APIs, when an account has room.

## What legal memory needs, and where the shim covers it

| Requirement | How the shim does it |
|---|---|
| Control over the ontology and how facts connect | Ontology as code: `ontology/legal.ttl`, `ontology/pages/*.md`, `domains.json`. Every page lists its evidence |
| Agent-agnostic | One MCP endpoint (`/mcp`) using the managed Ontology MCP tool names, for any assistant |
| Semantic memory: link the *why* to the *what* | Emails, chats and documents become snippets with provenance. Sessions are distilled into decision drafts that cite them |
| Procedural memory | Sessions → step patterns → a SKILL.md candidate → a knowledge manager approves → a versioned `SKILL.md` |
| Grounded in canonical legal concepts | `concepts.json` (e.g. `12(b)(2)` = motion to dismiss for lack of personal jurisdiction). Grounded labels are indexed with each snippet |
| Bi-temporal | `facts` keeps valid time and learned time. Pages and snippets carry `valid_from` / `learned_at` |
| Bounded by matter, ethical walls | The governed view `knowledge` filters by `current_user()` → persona → matter team, minus walled matters. Drafts stay private |
| Nothing applied without review | Dreaming and agents only create drafts. Stewards publish in the app |
| Traceable | `audit_log` records every ingest, distillation, draft, approval, search and feedback call |

## The worked example

*"Why is the indemnity cap 15% for Kestrel?"* The answer is spread over the client GC's email ("the client can't take
this risk": 15% of the $12M contract value equals the $1.8M cyber insurance retention), a Teams thread, an amendment and a memo.
There is a superseded 10% draft and a 12% cap on another client as distractors, and three adverse matters behind an ethical wall.

## Layout

```
src/legal_ontology/   gen.py (firm, documents), gen_memory.py (concepts, facts, sessions), contracts_gen.py (DOCX/PDF
                      contracts), bundle.py, local.py + probe.py (local OSS server), deploy.py (managed APIs)
src/legal_review/     open-source contract review: parse → classify → extract → review → memory (docs/oss-path.md)
ontology/             legal.ttl, concepts.json, clauses.json, playbook/*.json, domains.json, pages/*.md (ontology as code)
data/                 generated sources, sessions, facts and the ontology bundle
pipeline/sql/         00 setup → 05 memory → 10 bronze → 20 snippets → 30 grounding → 40 dreaming → 50 skills
                      → 51 parse → 53 classify/extract → 55 review → 60 knowledge + governed views (docs/accelerator.md)
pipeline/run.py       upload, run the SQL stages, seed access, create or sync the Vector Search index
app/                  FastAPI Databricks App: MCP endpoint and steward UI
eval/                 questions.json + run_mcp.py (retrieval), review_expected.json + run_review.py / run_review_sql.py
```

## Run

```bash
cd src && python3 -m legal_ontology.gen && uv run --with rdflib python -m legal_ontology.bundle && cd ..
uv run --with databricks-sdk python pipeline/run.py --profile <profile> --warehouse <warehouse-id> --schema <catalog>.legal_ontology
```

Then deploy `app/` as a Databricks App, with a SQL warehouse resource and user authorization scopes `sql` and
`files`. Grant the app's service principal `SELECT` on `knowledge_index`.
