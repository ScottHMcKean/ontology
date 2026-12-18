# Contract review on Databricks: the accelerator path

The Databricks path of the contract review framework (see `docs/framework.md` for the shared contracts). It runs
on a serverless SQL warehouse in `shm_shed.legal_ontology`, with the review written to Delta and read through a
governed view. The open-source path (`src/legal_review/`) builds the same tables and the same review shape.

Run for this path (stage 00 always runs; `--skip-upload` avoids re-uploading the volume):

```bash
uv run --with databricks-sdk python pipeline/run.py --profile shm-shed --warehouse 6f355b96726d2689 \
  --stages 51,53,55,60 --skip-upload
uv run --with databricks-sdk python eval/run_review_sql.py --profile shm-shed --warehouse 6f355b96726d2689
```

## Results (2026-12-18, shm-shed, last run)

| Block | Measure | Result |
|---|---|---|
| Parse (`51`) | clause ids, precision and recall vs truth, PDF | 180/180 ids, text exact 180/180, heading exact 180/180 |
| Parse | same, DOCX | 180/180 ids, text exact 179/180 |
| Classify (`53`) | clause_type exact (canonical PDF) | 180/180 (121 by rule, 59 by LLM) |
| Extract (`53`) | attribute exact vs truth | 207/209 (99.0%) |
| Review (`55`) | verdict, position_met, severity, clause_type | 54/54 each, both reviews |
| Review | deviations, precision and recall | 1.00 and 1.00 (23 deviations) |
| Review | must_cite recall | 53/53 |

Run-to-run variance is real. Extraction is LLM-backed, so across four runs the attribute score ranged from 203/209 to
207/209, and one review position moved (Alder 14.2 subcontracting, from missing to below walk-away) when an
extracted notice period came back as 0 instead of null. The fix is in the prompt (`never zero`), and the last run
is the one reported above. The two residual attribute misses are amendment-1 3.2 (`data_breach_carved_out`, not
reviewed) and executed 14.2 (`vendor_remains_liable`, flips between True and False). Neither changes a finding.

## Stages

| Stage | File | Tables | Databricks feature | Open-source equivalent it replaces |
|---|---|---|---|---|
| Parse | `51_contracts_parse.sql` | `contract_documents`, `contract_elements`, `clauses` | `read_files` (binaryFile) over the volume, `ai_parse_document` (PDF and DOCX), `posexplode` and `last()` window to attach clauses to headings | `python-docx`, `pypdf` and a regex splitter |
| Classify and extract | `53_contracts_classify_extract.sql` | `clause_taxonomy`, `positions`, `client_posture`, `clause_extractions`, `contract_versions`, `preamble_facts`, `clause_facts` | rules on heading, then `ai_query` with taxonomy definitions; `ai_extract` with one literal schema; bi-temporal `clause_facts` | LLM with a JSON schema per clause type |
| Review | `55_contracts_review.sql` | `review_requests`, `position_checks`, `review_*` views, `review_findings` | SQL comparison (`_min`, `_max`, equality, lists, `_not`), posture clamp, precedent query on valid time; `ai_query` only for rationale and redline on deviations | Python rules plus LLM |
| Knowledge | `60_knowledge.sql` | `knowledge_all` (new `clause` rows), `review_findings_governed` view | Vector Search Delta Sync (existing index), governed views through `my_matters` | OSS `ontology_search` keyword search |
| Eval | `eval/run_review_sql.py` | (reads only) | statement execution API | (none) |

### Parse

- `ai_parse_document` works on this workspace for both formats. We parse every version as DOCX and as PDF
  (14 parses, one CTAS, 36s). PDF is the canonical format because its text is exact on 180 of 180 clauses; DOCX is
  exact on 179 of 180 and is kept for comparison.
- A numbered header (`3.1 Availability`, `1. Definitions`) starts a clause. A parent header with no body of its
  own (`3` above `3.1`) produces no clause, which is why truth has no `3`. The printed number is the `clause_id`.
- Preamble "a California corporation (Vendor)" gives `vendor_home_state`, a regex over the first two elements. The
  governing-law check needs it, because the walk-away is "not the vendor's home state".

### Classify and extract

- Rules first: a clause whose heading equals one taxonomy label or synonym (case-insensitive) takes that type. 121
  of 180 clauses resolve this way.
- Guard: a clause that says a section is "confirmed without change" is never classified from its heading, because
  the amendment restates headings from the base agreement. Those clauses, and any clause without a rule hit, go to
  `ai_query`. The prompt lists every taxonomy definition and says a confirmation sentence is `other` unless it
  states a term.
- Extraction uses `ai_extract` with one literal schema covering all taxonomy attributes, each with a description.
  The schema is a literal because `ai_extract` rejects a dynamic schema string. A field's description carries the
  semantics the truth expects: "Customer right" for termination for convenience, "false when silent" for booleans,
  "bare place name" for jurisdiction, "never zero" for day and percent counts. Each clause keeps only the
  attributes of its classified type.
- `clause_facts` is bi-temporal per contract version, clause and attribute. `valid_from` is the version's effective
  date. `valid_to` is the effective date of the version that supersedes it (the `supersedes` chain). `learned_at` is
  the ingestion time. `supersedes` names the version replaced. Nulls are kept, because "no term stated" is an
  observation.

### Review

- Positions are flattened into `position_checks`. Each key is `_min`, `_max`, `_all_of`, `_any_of`, `_in`, `_not`, or
  equality. A level is met when all its checks pass, in the order preferred, fallback, walk-away.
- `missing` means a walk-away check is null, or a required right is false (for example, the Customer has no
  termination for convenience). `below_walk_away` means a numeric check failed on a value that is present.
- Client posture replaces the fallback threshold from its `valid_from` date, and only for the review's client. The
  replacement is clamped so it never relaxes the walk-away. Kestrel's 15% indemnity floor (valid 2026-03-24) takes
  the 5% cap from walk-away to a high-severity finding.
- Precedents are executed versions that are in force on the review's `as_of` date (`valid_from <= as_of` and not
  yet superseded), with the same clause type and a better position. Kestrel's review (as_of 2026-03-24) cites zero
  precedents, because Tidewater (2026-05-11), Cobalt (2026-08-14) and Kestrel's executed version (2026-06-02) all
  post-date it.
- Severity: compliant is low. A walk-away is medium, or high when a client posture applies to that clause. Below
  walk-away or missing is high for ten high-tier clause types (indemnity cap, liability and carve-outs, data
  protection, audit rights, price changes, term, termination for convenience, governing law, subcontracting), else
  medium.
- `verdict` is `compliant` or `deviation`. The framework lists `missing` as a verdict too, but the expected file uses
  `deviation` with `position_met = missing`, so we follow the expected file.
- `ai_query` runs only for deviations (23 calls). It writes `rationale` and `suggested_redline`. It never sets
  `position_met`, `verdict` or `severity`.

### Citations and shape

`review_findings` has exactly the framework columns. `citations` is `ARRAY<STRUCT<kind, id, path>>`, not a JSON
string. Kinds used: `clause` (the reviewed clause), `position` (page id, path under `ontology/pages/`),
`client_posture` (id `client_posture:{client}:{clause_type}`, path to the source email) and `precedent` (id
`{contract_id}@{version}#{clause_id}`). `path` is repo-relative (`data/contracts/...`). `extracted` is a JSON
string with typed values.

### Knowledge and governance

- `knowledge_source` adds `clause` rows for executed and under-review versions. Under-review rows are state
  `UNDER_REVIEW`, not `DRAFT`, so the matter team can retrieve them. Owners are not set, so drafts are not exposed.
  `valid_from`, `valid_to` and `learned_at` come from the version chain. Playbook positions are already pages, so
  nothing new was added for them.
- `review_findings_governed` joins `review_requests` to `my_matters`. The user sees only findings for matters on
  their team, with walls applied. Checked as `scott.mckean` (persona P-001): it returns the Kestrel review and not
  the Alder review.
- Vector Search returns clause rows (for example, the Tidewater, Cobalt and Kestrel 12.2 caps for an indemnity-cap
  query). Hits are ids; re-read them through `knowledge`, as the shim does.

## Statement durations and cost

Serverless Pro warehouse. Times from the stage runs (`run.py` prints per-file times). Repeat runs of the same
stage vary.

| Stage | Duration | AI calls | Notes |
|---|---|---|---|
| 00 (with upload of 148 files) | ~55s total | 0 | upload dominates |
| 51 parse | 36s | 14 `ai_parse_document` | DOCX and PDF of 7 versions |
| 53 classify and extract | 65s to 105s | 59 `ai_query` (LLM rows only), 180 `ai_extract` | `ai_classify` version 105s; `ai_query` on all rows 90s to 94s; `ai_query` on LLM rows only 65s to 74s |
| 55 review | 46s to 105s | 23 `ai_query` (deviations only) | first run included warm-up |
| 60 knowledge and index sync | 11s to 12s | 0 | includes the Vector Search sync |
| eval | 8s | 0 | |

A full run is roughly 280 AI calls and about 3 minutes end to end, excluding the upload. Re-running 53 re-extracts
everything, so change the prompt or the taxonomy and re-run 53 and 55 together.

## Gotchas

1. **`responseFormat` is refused on this endpoint.** `ai_query` with `{"type":"json_object"}` or a `json_schema`
   returns "responseFormat is invalid or unsupported by the model" on `databricks-claude-sonnet-5-5`. Put the JSON
   shape in the prompt and parse it (`regexp_extract` on `(?s)\{.*\}`, then `from_json`).
2. **`ai_extract` needs a literal schema.** A schema built per row fails at compile time ("requires a literal
   string"). One union schema with a description on every field works, and the descriptions carry the semantics.
3. **The `ai_query` failure struct field is `result`, not `response`.** The skill reference says `.response`. With
   `failOnError => false` on this workspace it returned `{"result": null, "errorMessage": ...}`. A `.response`
   access raised `FIELD_NOT_FOUND` on the run.
4. **Heading rules mislabel amendments.** Amendment-1 says "Section 3 (Service levels) is confirmed without change",
   which a heading rule types as `service_levels`. The truth says `other`. We guard those clauses and send them to
   the LLM.
5. **`ai_classify` over bare labels fails on generic headings.** With only the 24 labels, "Definitions" came back as
   `confidentiality` or `security`, and "Services" as `service_levels`. Passing each label's definition and the
   "confirmation is other" rule into `ai_query` took classification from 157/180 to 180/180. The stage uses `ai_query`
   for classification because `ai_classify` only takes label names.
6. **Silent booleans come back null.** `successor_exception` and `data_indemnity` returned null when the clause was
   silent. "true or false. Answer false when the clause is silent" fixed most of them.
7. **Day and percent counts come back as 0 for "no notice".** A null subcontracting notice became 0. Zero fails the
   14-day walk-away, so the position became below walk-away instead of missing. "Null if not stated, never zero" fixed it.
8. **Customer rights need their own wording.** "Only Vendor may terminate for convenience, on 90 days' notice" has to
   return `customer_right = false` and `notice_days = null`. The description says "null if the Customer has no such
   right".
9. **Restricting an LLM call takes a filter before the projection.** A `CASE WHEN ... THEN ai_query(...)` is not the
   same as filtering the rows first. We moved the call behind a filtered subquery, which cut the classify stage from
   90 to 65 to 74 seconds. We did not measure the per-row call count directly.
10. **`map_from_entries` and `from_json` make generic playbook checks possible.** `from_json(params, 'map<string,string>')`
    turns booleans into `'true'`/`'false'` and arrays into JSON text. Each check becomes one row (`position_checks`),
    with no per-type SQL.
11. **Extraction is not deterministic.** Four runs gave 203 to 207 of 209 attributes. Tighter descriptions narrowed
    the range; we have no temperature control on this model (see the shim gotcha on `temperature`).
12. **Amendments with status `executed` are partial versions.** `amendment-1` is `executed` but superseded on the day
    the consolidated version takes effect, so its clause rows are `PUBLISHED` in the index. The app should filter on
    `valid_to` at query time, as the review does.
13. **A duplicate-free index needs a one-row-per-matter domain.** `domains` joins on `matter_id`. Checked: one domain
    per matter, so clause ids stay unique (0 duplicates in `knowledge_all`).

## Open issues

- **Cross-matter precedents.** A finding on the Alder matter (M-2026-007) cites the Tidewater (M-2026-005), Cobalt
  (M-2026-024) and Kestrel executed versions, as the expected file requires. The governed view hides the finding from
  people not on M-2026-007, but the citation ids and the redline's wording still come from other matters. Decide
  whether precedents should be anonymised or restricted to matters the reviewer can see. This needs a steward call
  and an ethical-wall check.
- **Posture gate tested by construction only.** Kestrel's posture applies from `valid_from` (2026-03-24, inclusive),
  and the review's `as_of` equals that date. We have not run a negative case (an `as_of` before the posture date) to
  confirm the fallback reverts. The predicate is `cp.valid_from <= s.as_of` in `review_postures`.
- **Clamp not exercised.** The walk-away clamp (`never relaxes`) has no test case in the data, because no posture
  sits below a walk-away.
- **Verdict vocabulary.** `framework.md` lists `missing` as a verdict. The expected file uses `deviation` with
  `position_met = missing`. Confirm which one the other path should emit.
- **Rationale and redline are unscored.** The eval scores the deterministic fields only. A lawyer should read the
  redlines before they go anywhere.
- **Two reviews only.** Amendments and the Cobalt and Tidewater executed versions are parsed and indexed but not
  reviewed.
- **Residual extraction errors.** `vendor_remains_liable` on executed 14.2 flips between runs, and the amendment-1
  3.2 carve-out is null where the truth says false. Neither affects a finding today.
- **DOCX text.** One DOCX clause (amendment-1 §1) differs in whitespace or punctuation from the truth text. PDF matches
  all 180. We did not diff it character by character.
