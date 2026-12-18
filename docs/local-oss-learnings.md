# Unity Ontology on Unity Catalog OSS: local learnings (2026-12-18)

Tested against the `ontology` branch of `unitycatalog/unitycatalog` at `b71d00c` (2026-12-16),
running locally, with the synthetic Example Law firm (39 domains, 49 pages, 101 snippets).
Authorization was off; the permission findings below come from reading the code, not from a test.

## Primitives

| Primitive | What it is | Example Law use |
|---|---|---|
| Domain | Flat container with an id and a free-form `tag_key`. No subdomains, no `/` in keys. Assets join by tag. | firm, 3 practice groups, 10 clients, 25 matters |
| Page (DEFAULT) | Curated Markdown, `DRAFT` or `PUBLISHED`, synonyms, owners, asset links | playbooks, glossary, matter summaries, the Kestrel decision |
| Typed page | `CLASS`, `PROPERTY`, `RELATIONSHIP` (with cardinality); OWL-shaped | `ontology/legal.ttl`: Matter, Client, Decision, ClientInstruction... |
| Snippet | Immutable "learned" knowledge, written only through a knowledge source sync | one per email, chat thread, draft, amendment, memo |
| Knowledge source and sync run | start run, merge up to 1000 items keyed by `external_id`, finish; the run replaces the source's earlier output | "Matter files" |
| Asset links | `SOURCE`, `RELATED_ASSETS`, plus typed `DATA_MAPPING`, `CHILD_OF`, `EQUIVALENT_TO`, `REPLACES`... | source URLs on every snippet |
| MCP endpoint | `/api/2.1/unity-catalog/mcp/ontology`, Streamable HTTP, 5 tools | all 5 exercised by `legal_ontology.probe` |
| RDF/OWL import and Turtle export | `uc-knowledge-import-rdf`, `GET /knowledge/export?format=TURTLE` | `legal.ttl` imported (17 pages), re-import unchanged, export round-trips |

The 5 MCP tools: `ontology_search`, `ontology_get_asset_info`, `ontology_create_page` (always a draft),
`ontology_submit_feedback` (logged, not stored), and `ontology_list_domains`. The last one is not in the managed product.

## What worked

- "Why is the indemnity cap 15% for Kestrel?" as a full sentence returned the decision page at rank 1, then the memo.
- Keyword queries such as `indemnity Kestrel` and `Kestrel 15%` returned the whole evidence trail: GC email, Teams thread, amendment, memo.
- An agent-drafted page (`ontology_create_page`) was searchable immediately, linked to its source.
- The Turtle ontology imported as 9 classes, 3 properties and 7 relationships, with cardinality from `owl:FunctionalProperty`. Re-import is idempotent.

## Gotchas

1. **Ethical walls can't be put on pages.** A non-draft domain is visible to every signed-in user, and a
   published page is readable by anyone who can see its domain (`PageFilterQuery`, `DomainRepository.isVisible`).
   Draft domains are visible to metastore admins only, which hides them from everyone else too.
   Snippets can be walled: a snippet shows only to callers who can read every UC table it links.
   So walled content has to be snippets linked to a per-matter table, with SELECT granted to the matter team.
2. **Snippets without table links have no domain.** In search results their `domains` is `[]`, so there is no domain
   scoping for raw sources unless they link a tagged table.
3. **Flat domains.** The Firm › Practice group › Client › Matter tree has to become flat ids. One client served by two
   practice groups collided (Tidewater). Managed Unity Ontology does have subdomains (up to 5 levels), so the two models diverge.
4. **There is no instance layer.** Classes are schema. "This page is a Decision on matter M-2026-001" isn't a primitive.
   Instances belong in tables, through a CLASS page's `DATA_MAPPING`, and the Kestrel decision stays a DEFAULT page.
5. **Search is lexical and has no staleness signal.** Every term must match (stopwords are dropped). There are no
   embeddings, and `user_question` doesn't affect ranking. The superseded 10% draft ranks next to the binding amendment.
   Supersession only lives in text, unless it is modelled with `REPLACES` (class pages only) or in the page body.
6. **Drafts outrank published pages.** With auth off, the agent-drafted page ranked above the published decision page for `Kestrel`.
   The tool descriptions tell agents to prefer published pages, but ranking doesn't enforce it.
7. **The sync fail-safe:** a run that would drop more than 10 records *and* more than 75% of a source refuses to finish (FAILED_SAFE) unless `--force`.
8. **The RDF import's `dropped N`** in a real run is the sync run's counter, not the dry-run report (which said 0). The hand-written pages in the domain survived.
9. **The demo scripts are Linux-only on macOS:** they use GNU `realpath -m`, `setsid`, `/proc/<pid>/cmdline`, and bash 4+ arrays.
   PyPI and Maven Central are blocked on the corporate network; use `MAVEN_PROXY_URL=https://maven-proxy.cloud.databricks.com`.

## OSS vs managed (Dec 2026)

| | OSS branch | Managed Unity Ontology |
|---|---|---|
| Domains | flat, `tag_key` free-form | up to 5 levels, backed by a governed tag policy, account-level, 300 per account |
| API base | `/api/2.1/unity-catalog/domains`, `/knowledge/pages` | `/api/2.0/domains`, `/api/2.0/knowledge/pages` |
| Typed pages, RDF/OWL | yes | roadmap |
| Snippets | written by your own connectors (sources, runs, merge) | learned automatically from assets and usage |
| MCP tools | 5, including `ontology_list_domains` | 4; no domain listing |
| Search | keyword AND | ranked by OntoRank (not inspectable) |
| Page read | domain visibility + state | domain permissions (`BROWSE`, `MANAGE PAGES`) |

## How we'd build it

1. **Ontology as code** in this repo: `ontology/legal.ttl` (schema) + `ontology/pages/*.md` (curated knowledge) + `domains.json`.
   CI runs `--dry-run`, and merge runs `--publish`. The same files feed managed via `deploy.py`.
2. **Learned layer = our own connector.** Sources (Outlook, Teams, SharePoint) become snippets with `SOURCE` links and
   `source_update_time`, one source per system. The "dreaming" step distills sessions and snippets into **draft** pages through `ontology_create_page`, and stewards publish them.
3. **Walls through tables.** Each matter gets a UC table (or view) tagged with its matter domain. Every matter snippet links it, and SELECT goes to the matter team only.
   Pages stay firm-wide knowledge (playbooks, glossary, schema). Matter facts that must be walled stay snippets until the managed product's permissions apply to pages.
4. **Valid-time** lives in the page body (`Current position (effective ...)`, `Superseded`) and in `source_update_time`.
   Push for a first-class `REPLACES` link on DEFAULT pages, or an `effective_date` field.
5. **The agent loop** (assistant side): search with 1–3 keywords → read pages → follow `SOURCE` links → answer with citations → feedback once → draft a page when the user states a new rule.

## Next

- Run with `--auth`: two users on either side of the Kestrel/Orbis wall, and confirm the snippet-level filtering.
- Load `matters.csv` as UC tables and map the `Matter` class with `DATA_MAPPING`.
- Run `eval/questions.json` through an agent with and without the ontology (the demo's eval harness does this).
