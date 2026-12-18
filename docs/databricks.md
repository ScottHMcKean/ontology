# Databricks accelerator: what it speeds up, and how it runs

The Databricks side of the contract review framework (the review output shape is in the README). It does
not re-implement the review. The ontology in `ontology/legal.ttl` is the single source of truth; the review engine
(`src/legal_review/`, vendored into the app) reads it through MCP tools, and Databricks accelerates the parts around it.
Runs on shm-shed: schema `shm_shed.legal_ontology`, serverless SQL warehouse, LLM `databricks-claude-sonnet-5-5`.

## What each feature accelerates

| Feature | Stage | What it does here | What it replaces |
|---|---|---|---|
| `ai_parse_document` | 51 | Parses every version as DOCX and PDF. Clauses come from numbered headings. | python-docx, pypdf, a regex splitter |
| Rules, then `ai_query` | 53 | Classifies clauses by heading (synonyms from the ontology), then the LLM for the rest | LLM for every clause |
| `ai_extract` per class | 53 | One call per clause class, schema built from the class's attributes | one hand-written 33-field schema |
| Delta bi-temporal `clause_facts` | 53, 60 | Valid time from the contract chain, learned time from ingestion | hand-written `facts.csv` |
| Vector Search (hybrid) | 60 | Finds candidate pages, clauses and snippets; authorization happens after | keyword search |
| Unity Catalog views | 60 | Matter bounds, ethical walls, draft privacy, precedent withholding | app-side filters |
| `ai_query` (dreaming) | 40 | Sessions become DRAFT decision pages for a steward | manual notes |
| `ai_query` (skill mining) | 50 | Repeated session steps become a SKILL.md DRAFT | manual SOPs |
| Databricks Apps | app | MCP tools, review queue, contracts UI; runs as the user | a separate service |

## Two identities

- **The user (on-behalf-of token).** Every read goes through a governed view, and every write runs as the user, so
  `audit_log.actor` is the person. `current_user()` drives the views.
- **The app service principal.** Queries the Vector Search index and triggers syncs. It holds `SELECT` on the index
  (client id 65077d71-28b3-46b9-81d2-913f1606272e) and nothing else. Hits are ids; each one is re-read as the user.

Why: Vector Search cannot sync from a filtered source, and anyone with `SELECT` on the index bypasses the walls. So the
index covers everything (`knowledge_all`) and the user's view decides what comes back.

## Governed views (`60_knowledge.sql`)

| View | Read by | Rule |
|---|---|---|
| `my_matters` | all views | matters on the caller's team, minus ethical walls |
| `knowledge` | search, detail | matter-bounded; drafts visible to owner and stewards; adds `page_type` and `synonyms` from `pages` |
| `clauses_governed` | `review_contract` | clause rows with typed extracted values, for the caller's matters |
| `facts_governed` | `memory_facts` | clause facts for the caller's matters |
| `review_findings_governed` | `review_findings`, UI | the contract's own matter; precedent citations to invisible matters withheld and counted |
| `my_memory` | `memory_recall` | own memories and sessions (scope user); visible matters (scope matter) |

`knowledge_all` is the index source: a stable table, `INSERT OVERWRITE`n from the view. Never `CREATE OR REPLACE` it.

## MCP tools (`app/app.py`, served at `/mcp`)

| Tool | Notes |
|---|---|
| `ontology_search`, `ontology_get_asset_info`, `ontology_create_page`, `ontology_submit_feedback` | same names and arguments as managed Unity Ontology |
| `review_contract` {contract_id, version, as_of} | runs the engine in-process; see below |
| `review_findings` {contract_id, version} | findings from `review_findings_governed`, with your latest decision |
| `review_decide` {review_id, contract_id, version, clause_id, decision, comment} | accept, reject or edit; audited |
| `memory_log_session`, `memory_recall` | tier 1 memory; writes and reads as the caller |
| `memory_facts` {matter_id, valid_on, known_on} | bi-temporal: what was true on a date, and what was known by one |

### review_contract

- The engine reads the ontology through an `OntologyClient` whose `call` dispatches to the app's own tool functions as
  the caller. So it sees the same governed pages an external assistant sees, and matter walls apply to it.
- Clauses come from `clauses_governed`, already typed, so classify and extract are skipped.
- A review makes about 200 to 250 ontology calls and takes 2 to 4 minutes. The call waits 45 s and then returns
  `status: running`; call it again with the same arguments to collect the result.
- Findings are replaced per contract version, with `review_id = contract_id@version`, so decisions survive a re-run.
- `app/deploy.sh` copies `src/legal_review` into `app/legal_review` (gitignored) and syncs from a staging copy.

## Pipeline (`pipeline/run.py`)

Order: 00 setup (uploads data/ right after), 10 bronze, 20 snippets, 30 grounding, 40 dreaming, 50 skills,
51 parse, 53 classify and extract, 60 knowledge and views. Then the index syncs.

Last full run, measured (foreground, 2026-12-18): 00 5 s, 05 2 s, 10 33 s, 20 4 s, 30 4 s, 40 16 s, 50 17 s, 51 45 s,
53 243 s, 60 16 s. Total about 6.5 minutes. Stage 53 is the cost: it calls the LLM for 59 unclear clauses and
`ai_extract` 22 times, once per class.

`knowledge_all` after the run (388 rows): 134 `page` (curated, positions, instructions, 38 CLASS, 38 PROPERTY, the
clause-type index, and drafts), 126 `clause` (99 executed, 27 under review), 106 `snippet`, 12 `concept`,
10 `relationship`. No skill approved.

What the engine can read, by key (the lookup keys the review engine uses, mirrored from the OSS loader):
- CLASS pages: `clause-type-<slug>`, and `CHILD_OF` the "Critical clause" page for critical classes.
- PROPERTY pages: `key:<attribute>` and `clause-type-<slug>`, with `applies_to` and `datatype`.
- Position pages: `position-<slug>`. Instruction pages: `client-<slug>` and `clause-type-<slug>`, with a SOURCE link.
- Executed clause rows: `precedent-<slug>`, and a first line `LEGAL-REVIEW-RECORD {...}` with typed values, the
  effective date and a `precedent` citation. Under-review clauses have no record line.

## Phase 2: the taster

Kept small on purpose.

- `40_dreaming.sql`: sessions with tool results become decision memories, each proposed as a DRAFT decision page.
- `50_procedural.sql`: a workflow seen in 3 or more sessions becomes a SKILL.md DRAFT. Approval in the review queue
  versions it and writes it to the volume.
- `memory_log_session` and `memory_recall` (tier 1, through `my_memory`).
- Facts: `clause_facts` replaces `facts.csv`: valid time is the contract term, learned time is ingestion.

A run publishes and approves nothing; stewards do that in the review queue.

## Results (2026-12-18, shm-shed)

| Block | Result |
|---|---|
| Parse (51) | 180 of 180 PDF clauses, no duplicate clause ids |
| Classify (53) | 180 of 180 (121 by rule from class synonyms, 59 by LLM) |
| Extract (53) | 206–207 of 209 attributes, varying by run. The extraction instructions come from `skos:definition` on each attribute property in `legal.ttl`; without them it was 194 |
| Review via `review_contract`, Kestrel v1 as of 2026-03-24 | 27 of 27 verdict, position and severity; 13 deviations; about 250 ontology calls, about 4 min |
| Review via `review_contract`, Alder v1, run as an Alder-only lawyer | 27 of 27 verdict, position and severity. No precedents cited: the governed view hides other clients' executed clauses from this reviewer, so the engine never sees them |
| Retrieval eval (`eval/run_mcp.py`) | 7 of 8 at top 10, 8 of 8 at top 20 (generic playbook and concept pages crowd the amendment out of the top 10 for Q5) |

## Gotchas worth keeping

1. **Vector Search cannot index a filtered source.** Index the unfiltered table, grant only the app SP, and authorize
   every hit through the governed view. Anyone with `SELECT` on the index bypasses the walls.
2. **Never `CREATE OR REPLACE` the index source.** Keep a stable table and `INSERT OVERWRITE` it.
3. **`ai_extract` needs a literal schema.** A schema built per row fails at compile time. `run.py` expands one
   statement per class, from `clauses.jsonl`. A field's description is only as good as the ontology says: without
   attribute comments, carve-out booleans and forum wording get worse (see open issues).
4. **`ai_query` on this endpoint refuses `responseFormat`** and rejects `temperature` for Sonnet 5.5. Pass `max_tokens`,
   put the JSON shape in the prompt, and parse it.
5. **The `ai_query` failure struct field is `result`**, not `response`, when `failOnError => false`.
6. **`GROUP BY ALL` cannot group on a MAP.** Select the columns you need into a CTE before grouping (sessions carry
   `args` maps).
7. **The statement API returns arrays and maps as JSON text.** Parse them in the app (`store.arr`). Typed values for the
   engine come from the extraction JSON, not `from_json(..., 'map<string,string>')`, which stringifies them.
8. **`databricks sync` honours `.gitignore`.** A vendored directory listed there silently does not reach the workspace.
   Sync from a staging copy (`app/deploy.sh`).

## Agent Memory

The Agent Memory preview is not enabled on shm-shed (checked 2026-12-18; nothing created or granted). The Delta
backend (`sessions_live`, `memories`, `my_memory`) is what runs. Gaps before the managed target: its boundary is the
store, so walls would need a store per matter; whether a user token can call the stores is unverified; enabling the
preview is a workspace-admin decision for the owner.

## Open issues

- **Chain closure.** Kestrel v1 is `superseded` but its successor (v2) was never executed, so its `valid_to` stays open.
  "In force" means `status = executed` and an open `valid_to`.
- **Extraction varies by run** (±1–2 attributes). Verdicts are deterministic given the extracted values.
- **A review takes about 4 minutes** in the app (about 250 MCP lookups, each a governed SQL read). `review_contract` returns
  `status: running` and is called again to collect. Batch the lookups or cache per review to speed it up.
