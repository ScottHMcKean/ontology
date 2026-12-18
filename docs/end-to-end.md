# End to end: contract review with a governed legal memory

One worked example, run two ways: on open source, and on Databricks as an accelerator. Both paths read the same
inputs and write the same outputs (`docs/framework.md`), and both score 54/54 on the expected review findings.
That score is in-sample: the corpus and rules were built together. Treat it as a regression check, not a benchmark.

## The story

Example Law LLP acts for **Kestrel Logistics**, which is buying cloud services from **Orbis Cloud** (matter M-2026-001).
Orbis sends its paper (v1, 2026-03-04) with a 5% indemnity cap. On 2026-03-24 Kestrel's GC emails: *the client can't
take this risk below $1.8M*, which is 15% of the $12M contract and equals its cyber insurance retention. The firm's draft v2
says 10% (superseded). Amendment 1 (2026-06-02) sets 15% and carves confidentiality out of the cap.

A second, unrelated review proves the framework is general: **Alder Health's** health-data vendor agreement
(M-2026-007), with a 30-day breach notice against a 72-hour playbook and a client posture of 48 hours.

## The loop

| # | Step | Open source | Databricks accelerator | Primitive |
|---|---|---|---|---|
| 1 | Model the firm | `ontology/legal.ttl`, `clauses.json`, `playbook/*.json`, `pages/*.md` → UC OSS server (domains, typed pages) | same files → `pipeline/sql/00–10`, shim app, or managed Pages API (`deploy.py`) | Domains, Pages, typed pages (CLASS/RELATIONSHIP) |
| 2 | Ingest sources | email, chat and documents → snippets through a knowledge source | `read_files` → `snippets` with provenance (`20`) | Snippets (learned layer) |
| 3 | Ground | synonym rules over `concepts.json` | `30_grounding.sql`; concept labels indexed with each snippet | Canonical concepts |
| 4 | Parse contracts | `python-docx`, `pypdf` | `ai_parse_document` (`51`) | Snippets per clause |
| 5 | Classify and extract | rules, then any OpenAI-compatible model | rules, then `ai_query`; `ai_extract` for terms (`53`) | Clause classes, properties |
| 6 | Bi-temporal facts | `valid_from` from effective dates | `clause_facts`, `facts`: valid time, learned time, supersession | Facts |
| 7 | Review | deterministic positions, posture and precedents; a model writes the prose only | the same rules in SQL; `ai_query` writes rationale and redline (`55`) | Pages (positions), snippets (precedents) |
| 8 | Govern | OSS can't wall pages (see `local-oss-learnings.md`) | `review_findings_governed`: matter-bounded, precedent citations from other clients withheld | Unity Catalog permissions |
| 9 | Decide | `--accept 12.2` → a DRAFT decision page | `review_decide` MCP tool or `/contracts` → `review_decisions`, audited | Draft → steward review |
| 10 | Remember | session JSON | `memory_log_session` → `sessions_live`; dreaming (`40`) → DRAFT decision pages | Tier 1 memory → tier 2 Pages |
| 11 | Learn the workflow | sessions → SKILL.md | `50_procedural.sql` → SKILL.md draft → approve → versioned file in the volume | Procedural memory |
| 12 | Serve any assistant | OSS MCP endpoint | shim `/mcp` (managed tool names) → managed Ontology MCP later | Ontology MCP |

## Run it

```bash
# 0. Generate the firm, contracts and ontology bundle
cd src && python3 -m legal_ontology.gen \
  && uv run --with python-docx --with reportlab python -m legal_ontology.contracts_gen \
  && uv run --with rdflib python -m legal_ontology.bundle && cd ..

# 1a. Open source: local Unity Catalog OSS server (docs/oss-path.md), then
PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_review review \
  --contract kestrel-orbis-msa --version v1 --as-of 2026-03-24 --backend uc-oss --llm none
PYTHONPATH=src uv run --with python-docx --with pypdf python eval/run_review.py --backend uc-oss --llm none

# 1b. Databricks: pipeline, then the app (docs/accelerator.md, docs/shim.md)
uv run --with databricks-sdk python pipeline/run.py --profile <p> --warehouse <id> --schema <catalog>.legal_ontology
uv run --with databricks-sdk python eval/run_review_sql.py
```

## What the assistant sees (Kestrel 12.2, via MCP as the Kestrel lead)

- `review_findings` → `deviation`, `high`, `walk_away`. Citations: the clause, `page-position-indemnity-cap`, and the client
  posture (sourced from the GC's email). Precedents are not citable, because none were executed by 2026-03-24.
- Rationale: the 5% cap sits at the walk-away floor and below the client's confirmed 15% minimum.
  Redline: cap at the greater of 15% of TCV and $1.8M.
- `review_decide` (accept) records the decision as the real user. The session goes to `memory_log_session`, dreaming
  drafts a decision page, and a steward publishes it. The next assistant then gets "why is the cap 15%?" from
  `ontology_search` with citations.
- The Alder review is invisible to the Kestrel lead. An Alder-only lawyer sees Alder findings with 3 precedent citations
  withheld, because they come from other clients' matters, and the generated prose never names them.

## Who builds what

| Databricks provides (managed, or accelerated here) | The legal-tech builder owns |
|---|---|
| Parsing and extraction at scale (`ai_parse_document`, `ai_extract`, `ai_query`) | Clause taxonomy, extraction rules for legal terms |
| Governed storage, matter bounds and walls (Unity Catalog), audit | Playbook positions, severity rules, client posture capture |
| Vector Search; OntoRank search in managed Unity Ontology | Legal concept grounding |
| Agent Memory sessions, dreaming and Memory History (preview; not enabled on the test workspace) | Valid-time and staleness rules, promotion to Pages and SKILL.md |
| Unity Ontology Pages, Ontology Manager, Ontology MCP | The assistant UX |

## Open issues

- Evaluation is in-sample. Build a held-out corpus (new counterparty papers) before claiming accuracy.
- Cross-client precedents: the governed view withholds the citations, and the prose is instructed not to name them. Whether
  precedents from other clients may inform a review at all is a firm policy decision.
- Agent Memory needs the `agent_memory_sessions` preview. Tier 1 runs on Delta behind `app/memory.py` until then.
- Managed Unity Ontology needs an account with domain headroom. The test account is at 300/300.
- The OSS path has no per-row governance. Use it to learn the primitives, not to hold walled matter content.
