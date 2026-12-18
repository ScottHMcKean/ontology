# The custom ontology: how it's written, and where Unity Ontology keeps it

`ontology/legal.ttl` is the firm's ontology as code: one Turtle file in source control, reviewed like any other
change. It is **not** how Unity Ontology stores an ontology. Neither the open-source nor the managed product keeps
Turtle at runtime. Turtle is how we write the ontology and move it in and out.

## What's in `legal.ttl`

| Part | Turtle | Used by the review engine for |
|---|---|---|
| Clause classes | `lo:IndemnityCapClause a owl:Class ; rdfs:subClassOf lo:Clause ; skos:altLabel "data breach cap", …` | classifying a clause by its heading and synonyms |
| Criticality | `rdfs:subClassOf lo:CriticalClause` | severity: deviations on critical classes are high |
| Attributes | `lo:indemnityCap_capPctTcv a owl:DatatypeProperty ; rdfs:domain lo:IndemnityCapClause ; rdfs:range xsd:decimal ; lo:key "cap_pct_tcv"` | what to extract from each clause, and its type |
| Relationships | `lo:governedBy` (Clause → PlaybookPosition), `lo:partOf` (Clause → Contract), `lo:overrides` (ClientInstruction → PlaybookPosition) | navigating from a clause to its position, and from a client to its overrides |
| Playbook positions | `lo:position-indemnity-cap a lo:PlaybookPosition ; lo:governs lo:IndemnityCapClause ; lo:preferred [ lo:requires [ lo:onProperty …capPctTcv ; lo:op "min" ; lo:value "20" ] ] …` | the preferred, fallback and walk-away tests |
| Client instructions | `lo:instruction-kestrel-logistics-indemnity-cap a lo:ClientInstruction ; lo:overrides lo:position-indemnity-cap ; lo:source "data/email/…eml" ; lo:validFrom "2026-03-24"^^xsd:date ; lo:requires [ … "min" "15" ]` | raising the floor for one client from a dated, sourced instruction |
| Concepts | `lo:concept-mtd-personal-jurisdiction a skos:Concept ; skos:altLabel "12(b)(2)", …` and `lo:aboutConcept` on classes | grounding ("12(b)(2)" = motion to dismiss for lack of personal jurisdiction) |

`src/legal_ontology/bundle.py` derives everything downstream from this one file: `data/ontology/*.jsonl` for
ingestion, plus a generated Page per position and per client instruction. Nothing else is hand-maintained.

## Where it lives at runtime

### Open-source Unity Ontology (Unity Catalog OSS `ontology` branch)

The server stores domains, pages, typed pages, snippets and asset links in its own database. RDF is interchange:
`uc-knowledge-import-rdf` reads Turtle, N-Triples, RDF/XML or JSON-LD, and `GET /knowledge/export?format=TURTLE`
writes Turtle with OWL back out.

Verified by importing the current file into the `ontology` domain (2026-12-18). It created 38 CLASS, 41 PROPERTY,
10 RELATIONSHIP and 7 DEFAULT pages. Full report in [oss-path.md](oss-path.md#import-report).

| In `legal.ttl` | After import |
|---|---|
| `owl:Class`, `rdfs:subClassOf`, `skos:altLabel` | CLASS pages with synonyms. Every parent becomes a `CHILD_OF` link, so `IndemnityCapClause` keeps both `Clause` and `Critical clause` |
| `owl:DatatypeProperty` with `rdfs:domain` / `rdfs:range` | PROPERTY pages. All 41 keep `applies_to` (their class) and a datatype (DECIMAL, BOOLEAN, STRING, DATE) |
| `owl:ObjectProperty` (+ `owl:FunctionalProperty`) | RELATIONSHIP pages with origin, destination and cardinality |
| `skos:Concept` | DEFAULT pages, but only when the label doesn't clash. 5 of 12 concepts share a name with a class (e.g. "Governing law"), and DEFAULT and CLASS pages share one name scope per domain, so publish drops them. The dry run doesn't show this. |
| Individuals: 20 positions and 2 client instructions, with their tiers and checks | **dropped** |
| Custom predicates: `lo:key`, `lo:clauseType`, `lo:critical`, `lo:aboutConcept`, `lo:requires`, `lo:validFrom`, … | **dropped** |

How the loader (`src/legal_ontology/local.py`) works around the drops:

- **Attribute keys and clause-type ids** are written as synonyms: `key:<attr>` on PROPERTY pages, and `clause-type-<slug>` on CLASS and PROPERTY pages. The engine finds a class's attributes by searching that token.
- **Criticality** survives as the `CHILD_OF` link to `Critical clause`. That is the structural way to model it, and the reason it's a superclass rather than a flag.
- **Positions and client instructions** load as the generated pages with a JSON block (below), with synonyms `position-<slug>` and `client-<client> clause-type-<slug>`.
- **Re-importing the TTL** resets the synonyms on class pages. Always run `python -m legal_ontology.local load` after a manual import.

### Managed Unity Ontology (Databricks, Dec 2026)

The ontology is Unity Catalog objects:

- **Domains:** account-level, each backed by a governed tag (`Firm/Corporate/Kestrel-Logistics/M-2026-001`), up to 5 levels.
  `POST /api/2.0/domains` after creating the tag policy.
- **Pages:** a Markdown body with title, description, synonyms, owner, domain and `DRAFT`/`PUBLISHED` state.
  `/api/2.0/knowledge/pages`. Certification uses `system.certification_status`.
- **Learned snippets:** built automatically from assets and usage. You can't edit them, and they rank below modeled knowledge.
- **Governed assets:** tables, metric views and Genie Agents, joined to domains by tag.

Typed pages (classes, properties, relationships), graph modeling and OWL/RDF import and export are **roadmap**, not
shipped. So the TTL can't be loaded into the managed product directly. `src/legal_ontology/deploy.py` pushes the
generated domains and Pages through the REST APIs instead. Classes and attributes would travel as Pages until typed
pages ship.

## The one convention we invented

Unity Ontology (OSS or managed) has no native primitive for a rule such as "the fallback tier requires
`cap_pct_tcv` ≥ 10", or for "this client instruction raises that floor from 2026-03-24". So `bundle.py` writes each
position and client instruction as an ordinary Page whose body ends with a JSON block:

```json
{"position_id": "position-indemnity-cap", "clause_type": "indemnity_cap",
 "tiers": {"fallback": {"text": "…", "checks": [{"attribute": "cap_pct_tcv", "op": "min", "value": 10}]}, …}}
```

The engine reads the checks from the page through `ontology_get_asset_info`. This works on both products today, and
it stays governed: instruction pages sit in the client's matter domain, so walls apply. But the rule is text inside a
page, not a first-class ontology object.

## Design-partner asks

1. **Rules or constraints on typed pages:** a check on a property, with tiers, natively. That would replace the JSON-in-page convention.
2. **Valid time on pages and facts** ("true from / to"), alongside Memory History's learned time.
3. **Individuals in RDF import:** keep positions and instructions as typed instances instead of dropping them.
4. **Typed pages and OWL/RDF import in the managed product,** so one TTL loads into both.

## Managed reference

- Domains API: `GET/POST /api/2.0/domains`, `PATCH/DELETE /api/2.0/domains/{id}` (`update_mask` required; `force` on delete); needs `MANAGE DISCOVER`. Display names aren't in the REST API or Terraform.
- Pages API: create and list (filter on domain and state) at `/api/2.0/knowledge/pages`; `PATCH /api/2.0/knowledge/pages/{id}?update_mask=…`; publish by setting `state`.
- Ontology MCP tools: `ontology_search` (Pages and snippets, metadata only), `ontology_get_asset_info` (full body), `ontology_create_page` (always a draft), `ontology_submit_feedback`. There is no domain listing, so the caller supplies the domain id. Tool names come from a Dec 2026 docs draft; check them against the live `tools/list`.
- Limits seen: 300 domains per account; no customer-managed keys for ontology storage; free until 2027-02-01, then DBUs.
