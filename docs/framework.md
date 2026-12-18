# Contract review framework: shared contracts

An end-to-end legal review framework that runs on open source and uses Databricks as an accelerator. This page
defines the data contracts every component builds against. If you change one, change it here first.

```
corpus (DOCX/PDF)  ─▶  parse into clauses  ─▶  classify to clause taxonomy  ─▶  extract terms as bi-temporal facts
                                                                                        │
playbook positions + client posture + precedents (ontology)  ◀── retrieve ──────────────┤
                                                                                        ▼
                                               review: deviation, severity, citations, suggested redline
                                                                                        │
                       lawyer accepts / rejects  ─▶  session log  ─▶  dreaming (decision drafts) + skill mining
```

| Stage | Open source path (`src/legal_review/`) | Databricks accelerator (`pipeline/sql/7x_*.sql`, `app/`) |
|---|---|---|
| Parse | `python-docx`, `pypdf` | `ai_parse_document` on a UC volume |
| Classify | rules over the taxonomy, then any OpenAI-compatible LLM | `ai_query` / `ai_classify` |
| Extract | LLM with a JSON schema | `ai_query` with a response schema |
| Ontology | Unity Catalog OSS `ontology` branch (domains, typed pages, snippets, MCP) | managed Unity Ontology, or the shim app |
| Retrieve | OSS `ontology_search` (keyword) | Vector Search hybrid, authorized through the governed view |
| Review | Python + LLM | `ai_query` per clause, results in Delta |
| Memory | session JSON files | session-log MCP tool, Agent Memory where available |
| Governance | OSS domain/page rules | Unity Catalog views (matter bounds, ethical walls), audit |

## Identifiers

- Schema on Databricks: `{schema}` (the demo uses `shm_shed.legal_ontology`). Volume `/Volumes/{catalog}/{schema}/raw`.
- `contract_id`: kebab-case, e.g. `kestrel-orbis-msa`. `version`: `v1`, `v2`, `amendment-1`, `executed`.
- `clause_id`: the section number as printed, e.g. `12.2`.
- `clause_type`: one id from the taxonomy below.

## Clause taxonomy (`ontology/clauses.json`, mirrored as classes in `ontology/legal.ttl`)

```
indemnity_cap, indemnification, limitation_of_liability, liability_carve_outs, confidentiality,
data_protection, security, service_levels, service_credits, term_and_renewal, termination_for_convenience,
termination_for_cause, payment_terms, price_changes, ip_ownership, audit_rights, insurance,
assignment, subcontracting, governing_law, dispute_resolution, force_majeure, notices, other
```

Each entry: `{"clause_type", "label", "definition", "synonyms": [...], "concepts": [concept_id from ontology/concepts.json], "attributes": {name: type}}`.
Attributes are the terms extracted as facts, e.g. `indemnity_cap` → `{"cap_pct_tcv": "number", "cap_amount_usd": "number"}`,
`governing_law` → `{"jurisdiction": "string"}`, `termination_for_convenience` → `{"notice_days": "number", "fee": "string"}`.

## Contracts corpus

`data/contracts/contracts.json`:
```json
{"contracts": [{"contract_id": "kestrel-orbis-msa", "version": "v1", "matter_id": "M-2026-001", "client": "Kestrel-Logistics",
  "counterparty": "Orbis Cloud", "title": "...", "paper": "counterparty|firm", "status": "draft|executed|superseded|under_review",
  "effective_date": "YYYY-MM-DD", "supersedes": "v0 or null", "docx": "data/contracts/kestrel-orbis-msa/v1.docx",
  "pdf": "data/contracts/kestrel-orbis-msa/v1.pdf"}]}
```

Ground truth, `eval/contracts_truth.json`: `{"documents": [{"contract_id", "version", "clauses": [{"clause_id", "heading", "clause_type", "attributes": {...}, "text"}]}]}`.

## Playbook positions and client posture

`ontology/playbook/positions.json` (the firm acts for the **customer** buying services):
```json
{"positions": [{"clause_type": "indemnity_cap", "label": "Vendor indemnity cap",
  "preferred": {"text": "...", "params": {"cap_pct_tcv_min": 20}},
  "fallback": {"text": "...", "params": {"cap_pct_tcv_min": 10}},
  "walk_away": {"text": "...", "params": {"cap_pct_tcv_min": 5}},
  "rationale": "...", "page_id": "page-position-indemnity-cap"}]}
```

`ontology/playbook/client_posture.json`: client-specific overrides with provenance and valid time:
```json
{"postures": [{"client": "Kestrel-Logistics", "clause_type": "indemnity_cap", "params": {"cap_pct_tcv_min": 15},
  "reason": "...", "source_path": "data/email/M-2026-001/2026-03-24-client-cannot-take-risk.eml", "valid_from": "2026-03-24"}]}
```
A client posture overrides the firm's fallback, but never relaxes its walk-away.

## Review output (both paths produce the same shape)

Python: a list of findings as JSON. Databricks: `{schema}.review_findings`.
```json
{"review_id": "...", "contract_id": "...", "version": "...", "clause_id": "12.2", "clause_type": "indemnity_cap",
 "extracted": {"cap_pct_tcv": 5}, "position_met": "preferred|fallback|walk_away|below_walk_away|missing|n/a",
 "verdict": "compliant|deviation|missing", "severity": "low|medium|high",
 "rationale": "...", "suggested_redline": "...",
 "citations": [{"kind": "position|client_posture|precedent|clause|fact", "id": "...", "path": "..."}]}
```

Expected findings, `eval/review_expected.json`:
`{"reviews": [{"contract_id", "version", "findings": [{"clause_id", "clause_type", "verdict", "severity", "position_met", "must_cite": [ids or paths]}]}]}`.

## Databricks tables (accelerator)

`contract_documents` (parsed), `clauses` (clause_id, clause_type, text, page, contract_id, version, matter_id),
`clause_facts` (bi-temporal: valid_from from the document's effective date, learned_at = ingestion, supersedes),
`positions`, `client_posture`, `review_findings`, `review_decisions` (lawyer accept/reject with comment).
Matter-scoped tables get a governed view the same way as `knowledge` (see `pipeline/sql/60_knowledge.sql`).

## Sessions (memory input)

Same shape as `data/sessions/*.json`: `{"session_id", "user", "assistant", "matter_id", "started_at", "events": [{"ts", "type": "user|assistant|tool_call|tool_result", "text", "tool", "ref", "note", "args"}]}`.

## Rules for every component

- Synthetic data only. No real firms, clients, products or people; no vendor or customer company names in the repo.
- Keep stage boundaries file-based (JSON in, JSON out), so each stage can run on either path.
