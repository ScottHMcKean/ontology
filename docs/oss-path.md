# Contract review on the OSS server: the ontology drives every decision

The open-source path of the contract review. One engine (`src/legal_review/engine.py`) makes every decision, and it
reads the ontology only through three Ontology MCP tools: `ontology_search`, `ontology_get_asset_info` and
`ontology_create_page`. The same code runs against the local Unity Catalog OSS server, the Databricks shim, or
managed Unity Ontology. Synthetic data only: Example Law LLP, with invented clients and counterparties.

Source of truth: `ontology/legal.ttl`, derived by `bundle.py` and loaded by `local.py load`. No review code reads a JSON copy of it.

## How the ontology drives each step

| Step | Ontology data it reads | MCP calls (one review, cold cache) |
|---|---|---|
| Classify | CLASS pages: label, synonyms, and the key `clause-type-<slug>` | 1 to 4 searches on heading words |
| Class facts | CLASS parent `CHILD_OF "Critical clause"` gives criticality. PROPERTY pages whose `applies_to` is the class give the attributes (`key:` synonym, datatype) | 1 search and 1 get per class, 1 get per attribute |
| Extract | those attributes; one regex per key in `extract.py`, the LLM only fills nulls | 0 |
| Position | DEFAULT page `position-<slug>`, with tiers and checks in its JSON block | 1 search, 1 get |
| Client instruction | DEFAULT page `client-<slug> clause-type-<slug>`, with checks, `valid_from` and a SOURCE link to the email | 1 search, 1 get |
| Precedents (deviations only) | snippets `precedent-<slug>`, each a LEGAL-REVIEW-RECORD with extracted values and `effective_date` | 1 search |
| Missing clauses | the page `Clause types index` | 1 search, 1 get |
| Accept (`--accept`) | writes a DRAFT page in the matter domain | 1 create |

Checks are generic: `(attribute, op, value)` with `op` in `eq, min, max, in, not, all_of, any_of`. The best tier whose
checks all hold wins (preferred, fallback, walk_away). Otherwise the walk-away failures decide: `missing` when a term
is absent or unstated, else `below_walk_away`. A client instruction in force must also hold, so a failure is a breach;
the walk-away is still checked, so an instruction never relaxes it. Severity is `high` for a breach, or below/missing on
a CriticalClause. Precedents are cited on deviations only: same type, executed, effective by `as_of`, better tier.

## Trace excerpt: Kestrel 12.2, indemnity cap, as of 2026-03-24

`python -m legal_review review ... --trace` prints every call. Hits show the title and type the server returned.

```
search         vendor indemnity cap                        -> Vendor indemnity cap (CLASS); Playbook: Vendor indemnity cap (DEFAULT)
search         clause-type-indemnity-cap                   -> cap pct tcv (PROPERTY); cap amount usd (PROPERTY); Client instruction: Kestrel... (DEFAULT)
get_asset_info pages/7ec0c9cb...                           -> Vendor indemnity cap (CLASS)   [then one get per PROPERTY]
search         position-indemnity-cap                      -> Playbook: Vendor indemnity cap (DEFAULT)
search         client-kestrel-logistics clause-type-indemnity-cap -> Client instruction: Kestrel Logistics: i... (DEFAULT)
search         precedent-indemnity-cap                     -> Precedent: tidewater... (snippet); Precedent: cobalt... (snippet); ...
```

Result: `walk_away`, severity `high`. The 5% cap meets the firm walk-away, but the Kestrel instruction (15% minimum,
from the GC email of 2026-03-24) is breached. No precedent is cited, because they all post-date the review.

## Run it

```sh
cd src && uv run --with rdflib python -m legal_ontology.bundle          # ontology/legal.ttl -> data/ontology/*.jsonl
cd .. && PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_ontology.local load
PYTHONPATH=src uv run --with python-docx --with pypdf python -m legal_review review --contract kestrel-orbis-msa \
  --version v1 --as-of 2026-03-24 --mcp http://localhost:8080/api/2.1/unity-catalog/mcp/ontology [--trace] [--accept 12.2]
uv run --with python-docx --with pypdf python eval/run_review.py --mcp <url> [--token T]
```

`--llm MODEL` uses `OPENAI_BASE_URL`; `--llm-profile PROFILE` uses databricks-sdk's own auth (add
`--with 'databricks-sdk[openai]'`). `--accept` writes a DRAFT decision and publishes nothing.

## Eval (local OSS server, 2026-12-18)

| Stage | Rules only (`--llm none`) | With `databricks-claude-sonnet-5-5` |
|---|---|---|
| Parse, DOCX and PDF | 7/7 documents, 180/180 clauses, both formats | same |
| Classify, clause_type through the ontology | 180/180 (100.0%) | 180/180 (100.0%) |
| Extract, truth attributes | 208/209 (99.5%) | 207 to 208 of 209 (99.0 to 99.5%, two runs: the LLM fills nulls non-deterministically) |
| Review, Kestrel v1: verdict / position / severity | 27/27, 25/27, 27/27 | same |
| Review, Alder v1: verdict / position / severity | 27/27, 26/27, 27/27 | same |
| Deviation precision / recall (13 + 10 expected) | 100.0% / 100.0% | 100.0% / 100.0% |
| must_cite | 53/53 | 53/53 |
| Ontology calls per review (cold cache) | 195 Kestrel, 192 Alder | same |

The three position misses (Kestrel 12.3, 14.1; Alder 12.3) are the same in both runs. Each is a stated "no" on a
walk-away boolean, which the engine reads as `below_walk_away` and `review_expected.json` as `missing` (see Open decision).
The one extraction miss is the known Cobalt 14.2 truth issue (`vendor_remains_liable`). The scorer maps two truth keys
that predate the TTL through `ALIAS`: `fee` becomes `fee_months_fees` in months ("none" is 0), and
`annual_increase_pct_max` becomes `annual_increase_pct`.

## Import report: what `uc-knowledge-import-rdf` kept and dropped

Run on the current `ontology/legal.ttl` into the `ontology` domain (`--publish`). It holds 96 imported pages (38 CLASS,
41 PROPERTY, 10 RELATIONSHIP, 7 DEFAULT for the SKOS concepts) and the loader's clause index page.

- **Kept.** Labels become titles, definitions descriptions, altLabels synonyms. `rdfs:subClassOf` becomes `CHILD_OF`, and
  every parent survives (`IndemnityCapClause` has `Clause` and `Critical clause`). PROPERTY pages keep `applies_to`
  (41 of 41 resolve to a CLASS) and `datatype` (DECIMAL 18, BOOLEAN 17, STRING 5, DATE 1). RELATIONSHIP pages keep
  origin, destination and `axioms` (`owl:inverseOf`). The vocabulary classes (`Check`, `Position tier`, `Playbook
  position`, `Client instruction`) also become CLASS pages.
- **Dropped, as predicted.** The 20 `lo:PlaybookPosition` and 2 `lo:ClientInstruction` individuals ("subject ... is not
  part of the mapping"), so their tiers and checks (blank nodes) never become pages. Custom predicates are dropped:
  `lo:key` (38 properties), `lo:clauseType` (24 classes), `lo:critical` (24), `lo:aboutConcept` (8), and
  `lo:requires`, `lo:onProperty`, `lo:op`, `lo:value`, `lo:text`, `lo:rationale`, `lo:client`, `lo:source`,
  `lo:validFrom`, `lo:preferred`, `lo:fallback`, `lo:walkAway`.
- **Differs from `docs/ontology.md`:**
  1. The attribute key and the clause type id are not on the server. The loader writes them as synonyms: `key:<key>` on
     PROPERTY pages and `clause-type-<slug>` on CLASS and PROPERTY pages. Criticality is only the `CHILD_OF` link, because
     `lo:critical` is dropped.
  2. Five SKOS concepts are not created: `Client instruction`, `Ethical wall`, `Governing law`, `Limitation of liability`,
     `Termination for convenience`. Their labels equal CLASS names in the domain, and DEFAULT and CLASS share a name scope.
     The dry run says "created 5", but publish logs "published display name ... is already in use" and drops them
     (dropped 21 = 12 unlabelled predicates + 3 properties with no domain or class + 1 relationship + 5 collisions).
  3. The loader imports into `--domain ontology`, not `firm`, because curated firm pages such as `Ethical wall` would hit
     the same name clash as item 2. The TTL header still says `--domain firm`.
  4. Each publish resets the synonyms of the 24 clause CLASS pages ("updated 24"). Running the importer by hand removes
     the `clause-type-*` tokens until `local.py load` runs again. Always load after an import.

## What the shim must expose

Without these, the engine returns `other` for every clause or nothing at all:
- `ontology_search` hits with `id`, `title` (or `display_name`), `page_type` (CLASS, PROPERTY, DEFAULT), `synonyms`, and
  `body` for snippets. Search must match whole hyphenated synonyms (`clause-type-indemnity-cap`, `position-...`,
  `client-...`, `precedent-...`). The adapter in `ontology.py` reads both the OSS `{results}` and the shim's
  `{pages, snippets}` shapes; the shim's snippet title is `headline`.
- `ontology_get_asset_info` for a knowledge_page: `display_name`, `page_type`, `synonyms`, `body`, `applies_to` and
  `datatype` (PROPERTY), and `asset_links` (CHILD_OF targets; the SOURCE link on instructions). The shim's
  `{asset_type, detail}` wrapper is read too.
- `ontology_create_page` with `domain` `domains/<matter>` and `linked_assets` of `asset_type` `url`.

## Limits of the OSS server

- Search is keyword AND with at most 10 hits, so the engine never lists classes. It looks each one up by key, which is
  why the clause index page exists (the missing-clause check is skipped without it).
- Flat domains (Tidewater is one domain for two practice groups). Authorization is off, so walls are not enforced.

## Open decision

Stated "no" on a walk-away boolean. The TTL says "a missing right is below walk-away", and the generic `eq` check gives
`below_walk_away`. The earlier engine said `missing`, and `review_expected.json` still does. None of the ontology fixes
changed an expected outcome, so `review_expected.json` is unchanged. Choose: accept the change (update the three
expectations, severity unchanged), or keep `missing` for a stated "no" (a special case in the engine).
