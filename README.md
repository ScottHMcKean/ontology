# Legal ontology: contract review driven by a custom ontology

A minimal, open build of ontology-driven contract review for legal AI assistants, using the
[Unity Ontology](https://docs.databricks.com/aws/en/unity-ontology) primitives. It runs on open source, and Databricks
accelerates it. Everything is synthetic: a fictional firm, **Example Law LLP**, with no real firms, clients or matters.

**The idea:** the firm's knowledge lives in one ontology file, and one review engine makes every decision by reading
that ontology through the Ontology MCP tools. Swap the server (local open source, the Databricks app, or managed Unity
Ontology later) and the same engine gives the same review.

```
ontology/legal.ttl ──bundle──▶ ontology server ◀──── Ontology MCP ────▶ review engine (src/legal_review)
 clause classes                  (OSS or Databricks)   search / get_asset_info      classify → extract → check → cite
 attributes                                            / create_page                       │
 playbook positions                                                                        ▼
 client instructions                                         findings · lawyer decides · draft page · steward publishes
 concepts
```

## The worked example

Example Law acts for **Kestrel Logistics**, which is buying cloud services from **Orbis Cloud** (matter M-2026-001).
Orbis's draft (v1) caps the vendor's indemnity at 5% of the contract value. Kestrel's GC emails: *the client can't take
this risk below $1.8M*, which is 15% of the $12M contract and equals its cyber insurance retention. Reviewing v1 as of
that date:

- The engine classifies 12.2 as `IndemnityCapClause` (class synonyms) and extracts `cap_pct_tcv = 5` (a property of that class).
- It follows `governedBy` to the indemnity cap position (preferred ≥ 20, fallback ≥ 10, walk-away ≥ 5) and finds the
  Kestrel client instruction that `overrides` it (≥ 15, from 2026-03-24, sourced to the email).
- Verdict: **deviation, high** (a critical class, and the client instruction is breached). It cites the clause, the
  position page and the instruction's email, and redlines to the 15% floor.
- The lawyer accepts, which creates a draft decision page in the matter. A steward publishes it, and any assistant then
  answers "why is the cap 15%?" with citations.

A second review, **Alder Health's** health-data vendor agreement (M-2026-007), shows the approach is general: a 30-day
breach notice against a 72-hour playbook and a 48-hour client instruction, a 3-month liability cap, vendor-state law,
and more.

## The ontology does the work

| Step | What it reads from the ontology | Where it lives in `legal.ttl` |
|---|---|---|
| Classify a clause | class labels and synonyms | `lo:IndemnityCapClause skos:altLabel "data breach cap", …` |
| Extract terms | the class's attribute properties, with type and extraction instructions | `lo:indemnityCap_capPctTcv rdfs:domain lo:IndemnityCapClause ; rdfs:range xsd:decimal ; skos:definition "…"` |
| Test the position | preferred, fallback and walk-away checks on those properties | `lo:position-indemnity-cap lo:governs lo:IndemnityCapClause ; lo:fallback [ lo:requires [ …min 10 ] ]` |
| Apply the client's instruction | an instruction that overrides a position, with source and valid-from date | `lo:instruction-kestrel-logistics-indemnity-cap lo:overrides … ; lo:validFrom "2026-03-24"` |
| Set severity | criticality as a superclass | `rdfs:subClassOf lo:CriticalClause` |
| Cite precedents | executed clauses of the same class, in force on the review date | contract versions from `data/contracts/` |
| Ground terms | SKOS concepts | `"12(b)(2)"` = motion to dismiss for lack of personal jurisdiction |

How Unity Ontology stores this (Turtle is the source-control format, not the runtime store), what its RDF import keeps
and drops, and the one convention we invented: **[docs/ontology.md](docs/ontology.md)**.

## Two ways to run it

| | Open source ([docs/oss-path.md](docs/oss-path.md)) | Databricks accelerator ([docs/databricks.md](docs/databricks.md)) |
|---|---|---|
| Ontology server | Unity Catalog OSS `ontology` branch, local | the shim app (Ontology MCP contract) over governed Delta tables |
| Parse | `python-docx`, `pypdf` | `ai_parse_document` |
| Extract | regex per attribute, optional model | `ai_extract`, schema built per class from the ontology |
| Search | keyword | Vector Search (hybrid), authorized through the governed view |
| Governance | none per row | matter bounds, ethical walls and draft privacy, enforced as the user |
| Review | `python -m legal_review review …` | `review_contract` MCP tool: the same engine, in-process |
| Result (in-sample) | 54/54 verdict, position and severity | 54/54 verdict, position and severity (Kestrel and Alder through the app) |

The scores are in-sample: the contracts and rules were written together. Treat them as a regression check, not a benchmark.

## Phase 2: a taster of legal memory

Kept deliberately small. Each one is a single short stage or tool:

- **Semantic memory:** assistants log sessions (`memory_log_session`). Dreaming (`pipeline/sql/40`) distills a session
  and the evidence it fetched into a DRAFT decision page.
- **Procedural memory:** `pipeline/sql/50` mines session steps into a SKILL.md draft. A knowledge manager approves it as a versioned file.
- **Bi-temporal facts:** clause terms carry valid time (contract effective dates, closed by an executed successor) and
  learned time (ingestion). `memory_facts` answers "true on" and "known by".
- **Agent Memory** (Databricks, Beta) is the managed target. The preview isn't enabled on the test workspace, so this tier runs on Delta behind `app/memory.py`.

## Layout

```
ontology/legal.ttl     THE ontology: classes, attributes, positions, client instructions, concepts
ontology/domains.json  Firm › Practice group › Client › Matter        ontology/pages/*.md  curated prose pages
src/legal_ontology/    gen.py + gen_memory.py + contracts_gen.py (synthetic firm, documents, sessions, DOCX/PDF contracts)
                       bundle.py (legal.ttl → data/ontology/*.jsonl and generated pages), local.py (load the OSS server),
                       deploy.py (managed Domains and Pages APIs)
src/legal_review/      the review engine: ontology.py (MCP client + trace), engine.py, extract.py, parse.py, CLI
pipeline/              run.py + sql/: 00 setup, 05 memory, 10 bronze, 20 snippets, 30 grounding, 40 dreaming,
                       50 skills, 51 parse, 53 classify and extract, 60 knowledge and governed views
app/                   Databricks App: /mcp (Ontology MCP + review and memory tools) and a small steward UI
eval/                  run_review.py (review, any MCP endpoint), run_mcp.py (retrieval), expected findings and truth
docs/                  ontology.md · oss-path.md · databricks.md · local-oss-learnings.md (OSS primitives and gotchas)
```

## Quick start

```bash
cd src && python3 -m legal_ontology.gen \
  && uv run --with python-docx --with reportlab python -m legal_ontology.contracts_gen \
  && uv run --with rdflib python -m legal_ontology.bundle && cd ..
```

Then follow [docs/oss-path.md](docs/oss-path.md) (local server, engine, eval) or [docs/databricks.md](docs/databricks.md)
(pipeline, app, `review_contract`).

## Review output

Both paths produce the same finding shape:

```json
{"review_id": "kestrel-orbis-msa@v1", "contract_id": "kestrel-orbis-msa", "version": "v1", "clause_id": "12.2",
 "clause_type": "indemnity_cap", "extracted": {"cap_pct_tcv": 5, "cap_amount_usd": 600000},
 "position_met": "preferred|fallback|walk_away|below_walk_away|missing|n/a", "verdict": "compliant|deviation",
 "severity": "low|medium|high", "rationale": "…", "suggested_redline": "…",
 "citations": [{"kind": "clause|position|client_instruction|precedent", "id": "…", "path": "…"}]}
```

## Open questions for the Unity Ontology team

Native rules or constraints on typed pages (so the playbook checks stop being JSON in a page body), valid time on pages,
individuals in RDF import, and typed pages plus OWL import in the managed product. See [docs/ontology.md](docs/ontology.md#design-partner-asks).
