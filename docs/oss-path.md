# Contract review on open source: the OSS path

The open-source path of the contract review framework (shared contracts in `docs/framework.md`). It runs on a
local Unity Catalog OSS server (`ontology` branch) for the playbook, client postures and precedents, parses
DOCX and PDF with python-docx and pypdf, and works offline with `--llm none`. An OpenAI-compatible model is
optional. Every stage is a file-based step, so the Databricks path can swap any stage for its accelerator.

Synthetic data only: the firm is Example Law LLP, and the clients and counterparties are invented.

## Run it from a fresh clone

Prerequisites: `uv`, a JDK and Maven access for the UC OSS build, and a checkout of the Unity Catalog repo on the
`ontology` branch (tested at `b71d00c`). Python can be the system 3.9; `uv run` supplies the packages.

1. **Start the UC OSS server** (authorization off for this demo). From the Unity Catalog checkout:
   ```sh
   MAVEN_PROXY_URL=https://maven-proxy.cloud.databricks.com bin/start-uc-server   # if your network needs a mirror
   curl -s http://localhost:8080/api/2.1/unity-catalog/domains?page_size=1 >/dev/null && echo up
   ```
   On macOS, `examples/knowledge-demo/run_demo.sh` is Linux-only (GNU `realpath`, `setsid`, `/proc`, bash 4 arrays).
   `docs/local-oss-learnings.md` has the rest of the gotchas.

2. **Load the firm** (idempotent: domains and pages by id, snippet sources replaced per run):
   ```sh
   cd ontology && PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_ontology.local load
   ```
   This makes sure the 40 domains exist, loads the 52 pages (each also gets the synonym `page-<file stem>`), syncs the
   matter-file snippets, and syncs a second source, *Legal review records*, with client postures and executed precedent clauses. The records
   are parsed from `data/contracts/` with the rules, so the loader needs python-docx and pypdf.

   Optional, the typed ontology (`legal.ttl`, not used by the review itself):
   ```sh
   /path/to/uc-ontology/ai/knowledge/.venv/bin/uc-knowledge-import-rdf --file ontology/legal.ttl --domain firm --publish
   ```

3. **Review a contract version** (offline, no model):
   ```sh
   PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_review review \
     --contract kestrel-orbis-msa --version v1 --as-of 2026-03-24 --backend uc-oss --llm none
   ```
   Outputs go to `build/review/<contract>-<version>/`: `clauses.json`, `classified.json`, `extracted.json`,
   `findings.json` (the framework review shape), `session.json` (the framework sessions shape, with every ontology
   call in it). Add `--accept 12.2` to write a DRAFT decision page for an accepted high-severity deviation through
   `ontology_create_page` (also written to `decisions/12.2.md`). Drafts are never published by this code.

4. **Evaluate** both reviews in `eval/review_expected.json` and every stage against `eval/contracts_truth.json`:
   ```sh
   PYTHONPATH=src uv run --with python-docx --with pypdf python eval/run_review.py --backend uc-oss --llm none
   ```

5. **Add a model** (optional). Any OpenAI-compatible endpoint:
   ```sh
   export OPENAI_BASE_URL=https://api.openai.com/v1 OPENAI_API_KEY=...
   python -m legal_review review ... --llm <model name>
   ```
   Databricks serving endpoints are OpenAI-compatible, so the same flags work. Base URL
   `https://<workspace host>/serving-endpoints`, model `databricks-claude-sonnet-5-5`. Get the token from the SDK's
   own auth, without writing it to a file or the shell history, for example:
   ```python
   from databricks.sdk import WorkspaceClient
   w = WorkspaceClient(profile="<profile>")
   token = w.config.authenticate()["Authorization"].split(" ", 1)[1]   # keep in process; export only in your shell
   ```
   The client never sends `temperature`, because the Claude models on Databricks reject it.

Backends: `--backend uc-oss` (the local server, MCP at `http://localhost:8080/api/2.1/unity-catalog/mcp/ontology`),
`--backend mcp --url <endpoint>` with `ONTOLOGY_MCP_TOKEN` for any Ontology MCP endpoint (the Databricks shim, or
managed Unity Ontology later, which use the same tool names), and `--backend file` (reads the JSON files; no server).

## Stage contracts

| Stage | CLI | Input | Output | Notes |
|---|---|---|---|---|
| parse | `parse --contract C --version V [--format docx\|pdf]` | file in `contracts.json` | `{contract_id, version, format, preamble, clauses[{clause_id, heading, text, page?}]}` | Numbered headings; container headings (`3. Service levels`) are dropped. Headings start with a number and a capital and do not end with a full stop, so wrapped PDF lines are not headings. |
| classify | `classify --in clauses.json [--llm M]` | parse output | adds `clause_type`, `classified_by` | Rules score each taxonomy entry against the heading (exact label, exact synonym, synonym or label inside the heading, word coverage). A tie goes to the LLM. An amendment's "is confirmed without change" clause is `other`. |
| extract | `extract --in classified.json [--llm M]` | classify output | adds `extracted{attr: value}`, `extracted_by`, doc `context` | One regex per attribute. Booleans are a positive pattern, so they are never null. Nulls go to the LLM, with per-type hints. The vendor's home state comes from the parties block. |
| findings | `findings --in extracted.json --as-of D [--backend B] [--llm M]` | extract output | `findings.json`: list in the framework review shape | Deterministic verdict and severity (below). The LLM rewrites only rationale and redline on deviations. |
| memory | `memory --findings f.json --contract C --version V --as-of D --out-dir DIR [--accept IDS]` | findings | `session.json`, `decisions/` | Session log of the review and of every ontology call. Accepted deviations become DRAFT pages. |

### Review rules (`src/legal_review/review.py`)

- **Position.** The best firm tier whose every parameter holds: preferred, then fallback, then walk-away. If none
  holds, `missing` when the walk-away test fails on an absent term (null, or a required yes that is no), otherwise
  `below_walk_away`. `n/a` when the playbook has no position for the type.
- **Client posture.** Stored in the ontology with `valid_from`, applied only when `valid_from <= as_of`. It is a
  stricter floor than the fallback. Meeting the walk-away but not the posture is a posture breach. A posture never
  relaxes the walk-away.
- **Verdict.** `compliant` for preferred or fallback with no breach, or `n/a`. `deviation` for walk_away,
  below_walk_away, missing, or a breach. `missing` (clause_id null) when the playbook covers a type the document lacks.
- **Severity.** `high` for a posture breach, or for below_walk_away or missing on a critical type. `medium` for
  walk_away alone, or for below_walk_away or missing on other types. `low` when compliant. Critical types:
  indemnity_cap, limitation_of_liability, liability_carve_outs, data_protection, audit_rights, price_changes,
  term_and_renewal, termination_for_convenience, governing_law, subcontracting.
- **Precedents.** Cited only on deviations. Executed, not an amendment, effective on or before `as_of`, same clause
  type, and a better firm tier than the one found. At most three, best tier first, then most recent. A contract
  never cites itself.
- **Citations.** Every finding cites its clause (`contract@version#clause`). A finding with a position also cites the position page. Postures cite their
  source file, and precedents cite their contract. The ids match `review_expected.json`'s `must_cite`.

### Ontology layout on the OSS server

| What | How it is stored | How the review finds it |
|---|---|---|
| Playbook position | Page from `ontology/pages/position-*.md`, synonym `page-position-<slug>` | `ontology_search` on the synonym, `ontology_get_asset_info` for the body. Tiers are parsed from the page's *Parameters* section. |
| Client posture | Snippet in *Legal review records*, synonym `posture-<slug>`, body `LEGAL-REVIEW-RECORD {json}` then the reason, `source_update_time = valid_from` | `ontology_search` on `posture-<slug> <client>`, then the JSON record is read and filtered by `valid_from` |
| Executed precedent | Snippet, synonym `precedent-<slug>`, body record then clause text, `source_update_time = effective_date` | `ontology_search` on `precedent-<slug>`, then filtered by date and contract in code |
| Decision draft | Page, state DRAFT, linked to the contract file | `ontology_create_page` |

Search matches hyphenated words, not underscores (`indemnity_cap` finds nothing; `indemnity-cap` works). Results cap
at 10, so the code filters by date and contract after the search, and precedent lookups beyond 10 hits would be truncated.

## Eval results

`eval/run_review.py` scores four stages against `eval/contracts_truth.json` and two reviews against
`eval/review_expected.json`. Numbers are from the current working tree, with the rules (`--llm none`) and with
`databricks-claude-sonnet-5-5` on a Databricks serving endpoint.

| Check | Scope | Rules only (`--llm none`) | With `databricks-claude-sonnet-5-5` |
|---|---|---|---|
| Parse, DOCX | clause ids and headings, 7 documents | 7/7 documents exact, 180/180 clauses | same |
| Parse, PDF | clause ids and headings, 7 documents | 7/7 documents exact, 180/180 clauses | same |
| Classify | `clause_type` on the 180 truth clauses | 180/180 (100.0%) | 180/180 (100.0%) |
| Extract | 209 truth attribute values | 208/209 (99.5%) | 208/209 (99.5%) |
| Review, Kestrel v1 (as of 2026-03-24) | verdict / position_met / severity, 27 clauses each | 27/27, 27/27, 27/27 | same |
| Review, Alder v1 (as of 2026-12-18) | verdict / position_met / severity, 27 clauses each | 27/27, 27/27, 27/27 | same |
| Review, both | deviation precision / recall (13 + 10 expected) | 100.0% / 100.0% | 100.0% / 100.0% |
| Review, both | `must_cite` recall | 53/53 | 53/53 |

The file backend (`--backend file`) gives the same review scores as `uc-oss`. The one extraction miss is the Cobalt
14.2 term above, which the LLM does not change. With the LLM, classification never needed the model (no ambiguous
headings in this corpus); extraction used it for null attributes, and the rationale and redline text on deviations
is LLM-written.

Known gaps, all in the truth or the playbook:

- **Cobalt 14.2 `vendor_remains_liable`.** The truth says `true`. The clause text ("Vendor may not subcontract any
  material part of the Services without Customer's prior written consent.") does not say so, so the rules return
  `false`. The mismatch does not change any finding, because Cobalt meets the preferred tier without that term. Fix the
  truth file or the text, not the extractor.
- **Parameters the taxonomy cannot extract.** `perpetual_licence_to_outputs`, `customer_owns_customer_data` and
  `annual_independent_assessment` have no attribute, so they fail as `missing` when a tier needs them. None of the
  expected findings depend on them.

## What Databricks accelerates

| Stage | Open source here | Databricks accelerator | What changes |
|---|---|---|---|
| Parse | python-docx, pypdf, rules on headings | `ai_parse_document` on a UC volume | Layout-aware for scanned and complex PDFs. The clause rules stay. |
| Classify | Taxonomy rules, then an OpenAI-compatible model for ties | `ai_query` or `ai_classify` with the taxonomy as the enum | Batch in SQL, results in a table. |
| Extract | Regex per attribute, LLM for nulls | `ai_query` with a response schema per clause type | Typed output without parsing JSON. |
| Ontology | UC OSS `ontology` branch: pages, snippets, keyword search | Managed Unity Ontology, or the shim app serving the same MCP tools | Managed has subdomains (OSS domains are flat) and ranked search. |
| Retrieve | `ontology_search`, keyword AND, no embeddings | Vector Search (hybrid), authorized through a governed view | Semantic recall for clause language. Walls and matter bounds apply per user. |
| Review | Python, deterministic verdicts | `ai_query` per clause, `review_findings` table | Same rules; findings are queryable and joined to the matter. |
| Memory | Session JSON files; decision drafts through the MCP | Session-log MCP tool, Agent Memory where available | Shared across agents, audited. |
| Governance | Domain state and visibility on the OSS server | Unity Catalog views (matter bounds, ethical walls), audit log | Walls can apply to matter facts; OSS pages cannot carry walls yet (`docs/local-oss-learnings.md`). |

## Files

- `src/legal_review/`: `parse.py`, `classify.py`, `extract.py`, `review.py`, `knowledge.py` (the backends), `memory.py`,
  `pipeline.py`, `llm.py`, `common.py`, `__main__.py` (CLI).
- `src/legal_ontology/local.py`: `load` (pages with `page-` ids, matter snippets, review records).
- `eval/run_review.py`: the scorer.
- `build/review/`: outputs (not tracked; see the open issues).
