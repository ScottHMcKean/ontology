# Agent Memory (Beta): what exists, how the shim maps to it, what is verified

Checked 20261218. Sources: Databricks docs (AWS pages under `docs.databricks.com/aws/en/agents/agent-memory/`):
managed-sessions, managed-memory, memory-pipelines, memory-history, store-permissions, and the
"Agent memory and sessions" overview. Read-only probes against shm-shed. The preview was not enabled or changed.

## What exists (from the docs)

All of it is Beta and needs a workspace admin to switch on **Agent Memory Sessions** on the Previews page.

| Piece | Surface | Notes |
|---|---|---|
| Agent sessions | REST `/api/2.0/agents/session-stores` (create store, `…/sessions?session_id=`, `…/sessions/<s>/items:append`, `…/items`) | Short-term, per-interaction transcript, stored in Lakebase. Not cross-conversation memory. Items immutable. `page_size` max 100 |
| Memory store | REST `/api/2.0/agents/memory-stores` (create with `managed_memory_store_id`; entries POST, GET list, PATCH, DELETE, `entries:search`) | Entry keys: `actor_id` (required), `path` (required, e.g. `/preferences/x.md`), `session_id` (optional), `content`, `description` |
| Memory pipelines (dreaming) | REST `/api/2.0/agents/memory-pipelines` (create, list, get, PATCH, DELETE, `/<id>/run`, `/<id>/runs`) | Pairs one session store with one memory store. Reads sessions per `actor_id` with a checkpoint per actor. Writes entries with `source_type` `MANAGED_MEMORY_ENTRY_SOURCE_TYPE_DREAMER`. Can rewrite, merge, split or delete entries. Triggers: `MANUAL_ONLY` (default), `SCHEDULED` (about daily, no custom cron), `ALWAYS_ON`. Model via Unity Gateway |
| Memory History | REST `…/memory-stores/{store_id}/changes` and `…/changes/{change_id}` | Change list and per-entry versions with writer (principal, session, request, pipeline run). Only for managed stores created after 20261208 |
| Access | Store-level `READ` or `WRITE`, granted to users (email) or service principals (app id). Creator and workspace admins manage grants | Docs say the store is the security boundary. `actor_id` and `session_id` filter, they do not restrict |
| SDKs | AgentKit Python (`databricks-agentbricks`), Agent Bricks CLI (`agentbricks memory pipeline …`, 0.7.0+) | Docs say the stores work with any framework, and the REST API from any language |

## Verified on shm-shed

- `GET /api/2.0/agents/memory-pipelines`, `…/session-stores` and `…/memory-stores` all return
  `The Agent Memory Sessions preview is not enabled for this workspace`. The preview is off, so no Agent Memory call works here today.
- Nothing was created, enabled or granted.

## Not verified

- Request and response shapes beyond what the doc snippets show. Nothing was written against the live API.
- Whether a user (on-behalf-of) token can call the stores. The docs show generic bearer tokens and name no scope.
- How dreaming quality compares with our `ai_query` stage. Not run.
- Memory History behaviour, since our stores would be new and the preview is off.
- Whether stores are Unity Catalog governed. The permissions page does not mention UC.
- Pricing. The docs say you pay for the Lakebase instance during the preview.
- The internal Confluence "Managed Memory across Databricks Agents" page was not read. Glean returned only snippets.

## How the shim maps to it

| Shim (Delta, live) | Agent Memory (managed target) |
|---|---|
| `sessions_live` (`memory_log_session`), `sessions` (files) | session store; one session per `session_id`; `actor_id` = `user` |
| `memories` (40, `ai_query`) | memory store entries; `actor_id` = `user`, `path` = matter or topic, `session_id` as the source |
| `40_dreaming.sql` | memory pipeline, `trigger` MANUAL_ONLY (we run it by hand) or SCHEDULED |
| `my_memory` (tier 1, governed view) | `entries:search` filtered to the caller's `actor_id`, plus a matter-path search |
| `audit_log` | Memory History (change-level, with writer). Ours is per call; theirs is per entry version |
| Tier 2 (`pages`, `skills`, `knowledge`) | unchanged. Unity Ontology Pages in the managed target |
| `app/memory.py` `agent_memory` stub | the REST calls listed in that stub |

**Governance gap.** Agent Memory's boundary is the store, and `actor_id` does not restrict access. Our tier 1 is row-level:
matter walls apply per row through `my_matters`. To get the same walls on Agent Memory, each matter group would need its own store, or
the app would have to filter every `entries:search` result through the governed view. Until that's settled, the Delta
backend is the only one that enforces walls.

**Matter scope.** Dreaming writes per actor. A matter memory would be a path such as `/matters/M-2026-001/…` under the
lawyer who produced it, so a second lawyer on the matter would not see it unless the entry is shared. Our Delta view
handles this with `matter_id`. The Agent Memory design would need the same thing.

## What was built (Delta backend, default)

- `pipeline/sql/05_memory.sql`: `sessions_live`, `review_decisions`, `memories` (declared early so the view binds), and the
  governed view `my_memory` (scope `user`: own memories and sessions; scope `matter`: memories for `my_matters`).
- `pipeline/sql/40_dreaming.sql`: dreaming reads `sessions` and `sessions_live`. `memories` carries `user` and `matter_id` as scope keys,
  and `source_table` shows which table each came from.
- `app/memory.py`: adapter. `MEMORY_BACKEND=delta` (default) or `agent_memory`. The second raises NotImplementedError and documents the intended calls.
- MCP tools (in `app/app.py`): `memory_log_session`, `memory_recall`, `review_findings`, `review_decide`.
- UI: `/memory` (tier 1 yours and matter beside tier 2 firm-approved), `/contracts` (findings with accept, edit, reject).

## Demo evidence (20261218, deployed app)

1. `memory_log_session` as `Renewal assistant` on M-2026-001 (session `L-f793fdd402`): created with 4 events, then appended 2 (total 6).
2. Refused: M-2026-017 (not visible to the caller, behind a wall), a `session_id` already used by a file (S-0001), and an unknown event type.
3. `run.py --stages 05,40` distilled it: `memories.source_table = sessions_live`, title "Kestrel / Orbis MSA renewal: indemnity cap kept at 15% of TCV (s. 12.2)", valid from 2026-06-02. A DRAFT dreaming page was created.
   The distillation also flagged that the "no new fee" confirmation rests only on the amendment's silence. That was in my demo session's
   assistant event, not in the source.
4. `memory_recall` (scope user, and matter, with and without query) returned the new memory and session.
5. `/memory` and `/contracts` return 200. `/memory` shows tier 1 and tier 2. Recalls and log calls are audited under the real user.
6. `review_findings` returns the missing-view message. `review_decide` refuses while the view is missing.

## Open issues

- `review_findings_governed` does not exist yet (another engineer's `pipeline/sql/70+`). The findings and decision paths are coded
  against the `docs/framework.md` schema and are untested against real rows. Decisions are refused until the view exists.
- Appending events to a session that already has a memory does not update its DRAFT page. The page MERGE only inserts new
  pages. Re-dreaming regenerates the memory row, but a steward would have to reject the stale draft and rerun.
- A fresh deploy runs `05` before `60`. `my_memory` reads `my_matters`, which 60 creates. On shm-shed it already exists.
- Dreaming reruns `ai_query` on every session on each run (existing behaviour). Cost grows with sessions.
- `docs/shim.md` should list the four new tools. It is not in this change because it was out of scope.
- Memory History and the Agent Memory backend need the preview to be enabled by a workspace admin. That's a decision for the owner, not something to do unilaterally.
