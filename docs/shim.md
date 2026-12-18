# The shim: Unity Ontology's contract on Databricks, today

A stop gap that serves the managed Ontology MCP contract from a Databricks App while managed Unity Ontology
isn't available on an account. Assistants integrate against the same tool names and arguments, then switch the
MCP URL to the managed endpoint later. The ontology-as-code in `ontology/` deploys to both.

## Flow

```
sources (volume)          pipeline/sql (SQL warehouse)                                  app (Databricks App)
-----------------         ------------------------------------------------------         --------------------------
email/  (Outlook)   ──▶  10 bronze: raw_files, people, matters, walls, facts, sessions
chat/   (Teams)          20 snippets: parsed, with source, author, source_date, learned_at
documents/ playbooks/    30 grounding: snippet ↔ canonical concept (12(b)(2) = lack of PJ)
sessions/ (any agent)    40 dreaming: session + fetched evidence → decision DRAFT page   ──▶  /review: steward publishes
ontology/ (bundle)       50 skills: session steps → pattern → SKILL.md DRAFT           ──▶  /review: approve → v1 in volume
                         60 knowledge_all (unfiltered)  ──▶ Vector Search index (app SP)
                            knowledge (governed view)   ◀── read as the user (OBO)     ◀──  /mcp, / (search), /k/{id}
                            facts_governed (bi-temporal)                               ◀──  memory_facts, /facts/{matter}
                         audit_log  ◀── every write and call, as the real actor
```

## Two identities

- **The user (on-behalf-of).** Every read of knowledge goes through the `knowledge` view, so matter bounds, ethical
  walls and draft privacy are evaluated for the person asking (`current_user()`). Writes run as the user too
  (drafts, approvals, feedback), so `audit_log.actor` is the real person.
- **The app service principal.** Queries the Vector Search index for recall and triggers syncs. It is the only principal granted
  `SELECT` on the index. Hits are ids only, and each one is re-read through the governed view as the user.

## MCP tools

| Tool | Managed equivalent | Notes |
|---|---|---|
| `ontology_search` | same name and arguments (`user_question`, `search_query`, `max_results` 1–20) | hybrid vector + keyword. Returns `pages`, `snippets` and `withheld_by_permissions` |
| `ontology_get_asset_info` | same | `knowledge_page` or `snippet`. Returns the full body, evidence, concepts and valid/learned time |
| `ontology_create_page` | same, always a DRAFT | `domain` is `domains/{id}`. Linked assets become evidence |
| `ontology_submit_feedback` | same | stored in `feedback`, audited |
| `memory_facts` | none (shim extension) | bi-temporal: `valid_on` (true then) and `known_on` (known by then) |

## Gotchas found while building

1. **Vector Search can't sync from a filtered source.** A Delta Sync index needs a plain Delta table with change data feed,
   and it doesn't apply row filters or view logic at query time. Pattern: index the unfiltered table, never
   grant the index to users, and authorize every hit through the governed view. Anyone with `SELECT` on the index bypasses the walls.
2. **Don't `CREATE OR REPLACE` an index source table.** It breaks the sync. Keep a stable table and `INSERT OVERWRITE` it from a view.
3. **`collect_list` ignores a subquery's `ORDER BY`.** Sort an array of structs explicitly when order matters (SKILL.md step order).
4. **`ai_query` model parameters vary by model.** Claude Sonnet 5.5 rejects `temperature`; pass only `max_tokens`.
5. **`read_files` CSV inference** typed an empty date column as DATE and failed on `''`. Cast through STRING with `try_to_date`.
6. **App user scopes:** request `sql` and `files`. The `iam.*` identity scopes are added automatically, and naming them is an error.
7. **Valid time needs rules, not just extraction.** Dreaming set the decision's `valid_from` to the client's instruction date (2026-03-24).
   The contract term only became binding on 2026-06-02. `facts` holds both (`client_instruction` vs `binding`). Which one counts
   as "effective" is a firm rule, and the brief assigns valid-time and staleness rules to the firm's side.
8. **Late learning is real.** The confidentiality carve-out was true from 2026-04-22 but only recorded on 2026-06-02. "Known by
   2026-05-01" correctly omits it, while "true on 2026-05-01" includes it.

## What managed Unity Ontology replaces

| Shim piece | Managed |
|---|---|
| `pipeline/sql/20,30` connectors and snippets | Unity Search (indexed, source permissions) and Unity Gateway MCP connectors (live, per user) |
| `pipeline/sql/40` dreaming | Agent Memory dreaming pipelines and Memory History |
| `pages` table + `/review` | Pages API + Ontology Manager review |
| `knowledge` view walls | Unity Catalog permissions on domains, pages and source assets |
| Vector Search + view | OntoRank search behind Ontology MCP |
| `/mcp` on the app | Ontology MCP on the Genie One MCP server |
