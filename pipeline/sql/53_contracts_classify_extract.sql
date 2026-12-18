-- Stage 53 (contracts, classify and extract). Reads 51 (clauses, contract_documents) and clause_ontology (bundle).
-- 1. Classify each canonical (PDF) clause. A heading equal to a class label or synonym is a rule hit. Everything
--    else goes to ai_query with every class definition. A clause that only confirms another section ("confirmed
--    without change") is never classified from its heading.
-- 2. Extract attributes per class. run.py repeats the block between the markers once per class that has
--    attributes, with that class's keys as a literal ai_extract schema (ai_extract needs a literal). The preamble
--    rides along so governing_law.is_vendor_home_state can compare the law with the vendor's home state.
-- 3. Contract versions with their valid time, and bi-temporal clause_facts (one row per version, clause, attribute).

-- Vendor preamble per version: the parties paragraph, which names the vendor's state of incorporation.
CREATE OR REPLACE TABLE {{schema}}.preambles AS
SELECT contract_id, version, concat_ws(' ', collect_list(content)) AS preamble
FROM {{schema}}.contract_elements
WHERE format = 'pdf' AND type = 'text' AND pos <= 2
GROUP BY contract_id, version;

CREATE OR REPLACE TABLE {{schema}}.clause_classified AS
WITH cl AS (SELECT * FROM {{schema}}.clauses WHERE format = 'pdf'),
rule_hits AS (
  SELECT cl.contract_id, cl.version, cl.clause_id, collect_set(t.clause_type) AS rule_types
  FROM cl JOIN {{schema}}.clause_ontology t ON array_contains(t.rule_terms, lower(trim(cl.heading)))
  WHERE NOT (cl.text RLIKE '(?i)(without change|no change|remains in full force|confirmed)')
  GROUP BY cl.contract_id, cl.version, cl.clause_id
),
defs AS (
  SELECT concat_ws('\n', collect_list(concat('- ', clause_type, ': ', definition))) AS defs,
         collect_set(clause_type) AS all_types
  FROM {{schema}}.clause_ontology
),
ruled AS (
  SELECT cl.*, p.preamble, CASE WHEN size(r.rule_types) = 1 THEN r.rule_types[0] END AS rule_type
  FROM cl
  LEFT JOIN rule_hits r USING (contract_id, version, clause_id)
  LEFT JOIN {{schema}}.preambles p USING (contract_id, version)
),
llm AS (
  SELECT n.contract_id, n.version, n.clause_id,
    ai_query('{{llm}}', concat(
        'Classify one clause of a commercial contract into exactly one clause type. Answer with the clause type id only, nothing else.\n\n',
        'Clause types:\n', d.defs, '\n\n',
        'A clause that only confirms, restates, or cross-refers to another section without stating a term is other. If it states a term, even inside a confirmation or amendment sentence, classify by that term.\n\n',
        'Heading: ', n.heading, '\n\nClause text:\n', n.text),
      failOnError => false, modelParameters => named_struct('max_tokens', CAST(30 AS INT))).result AS llm_raw
  FROM (SELECT * FROM ruled WHERE rule_type IS NULL) n
  CROSS JOIN defs d
)
SELECT r.contract_id, r.version, r.matter_id, r.client, r.status, r.effective_date, r.clause_id, r.heading, r.text,
       r.page, r.preamble,
       coalesce(r.rule_type, CASE WHEN array_contains(d.all_types, lower(trim(o.llm_raw))) THEN lower(trim(o.llm_raw)) ELSE 'other' END) AS clause_type,
       CASE WHEN r.rule_type IS NOT NULL THEN 'rule' ELSE 'llm' END AS classified_by
FROM ruled r
LEFT JOIN llm o ON o.contract_id = r.contract_id AND o.version = r.version AND o.clause_id = r.clause_id
CROSS JOIN defs d;

-- Attribute extraction, one ai_extract per class with attributes (see the note at the top).
CREATE OR REPLACE TABLE {{schema}}.clause_ai (contract_id STRING, version STRING, clause_id STRING, extracted STRING);

-- @each-class
INSERT INTO {{schema}}.clause_ai
SELECT contract_id, version, clause_id,
  CAST(ai_extract(concat(heading, '\n', text, '\n\nVendor preamble: ', coalesce(preamble, '')),
    '{{extract_schema}}', map('version', '2.0')):response AS STRING)
FROM {{schema}}.clause_classified
WHERE clause_type = '{{clause_type}}';
-- @end-each-class

CREATE OR REPLACE TABLE {{schema}}.clause_extractions
COMMENT 'Canonical clauses with clause_type (rule or LLM), classified_by, and the ai_extract result as JSON (null for classes without attributes).' AS
SELECT c.*, a.extracted
FROM {{schema}}.clause_classified c
LEFT JOIN {{schema}}.clause_ai a USING (contract_id, version, clause_id);

-- Valid time per version. valid_from is the effective date. valid_to is the effective date of the EXECUTED version
-- that supersedes it; a draft or under-review successor does not close the term.
CREATE OR REPLACE TABLE {{schema}}.contract_versions
COMMENT 'Versions with the valid-time chain: valid_from = effective date, valid_to = effective date of the executed successor.' AS
WITH closers AS (
  SELECT contract_id, supersedes AS version, min(effective_date) AS valid_to
  FROM {{schema}}.contract_documents
  WHERE format = 'pdf' AND status = 'executed' AND supersedes IS NOT NULL
  GROUP BY contract_id, supersedes
)
SELECT v.contract_id, v.version, v.matter_id, v.client, v.status, v.effective_date AS valid_from,
       c.valid_to, v.supersedes, v.ingested_at AS learned_at, concat('data/contracts/', v.volume_path) AS source_path
FROM {{schema}}.contract_documents v
LEFT JOIN closers c ON c.contract_id = v.contract_id AND c.version = v.version
WHERE v.format = 'pdf';

-- Bi-temporal clause facts: one row per contract version, clause and class attribute. Nulls are kept ("no term
-- stated" is an observation). learned_at is ingestion time. supersedes names the version replaced.
CREATE OR REPLACE TABLE {{schema}}.clause_facts
COMMENT 'Bi-temporal clause facts. valid_from/valid_to: when the term was in force. learned_at: ingestion time. supersedes: version replaced.' AS
WITH attrs AS (
  SELECT e.contract_id, e.version, e.matter_id, e.clause_id, e.clause_type, e.extracted, a.attribute
  FROM {{schema}}.clause_extractions e
  JOIN {{schema}}.clause_ontology t ON t.clause_type = e.clause_type
  LATERAL VIEW explode(map_keys(t.attributes)) a AS attribute
),
vals AS (
  SELECT x.*, try_element_at(from_json(x.extracted, 'map<string,string>'), x.attribute) AS value FROM attrs x
)
SELECT concat(f.contract_id, '@', f.version, '#', f.clause_id, '.', f.attribute) AS fact_id,
       f.contract_id, f.version, f.matter_id, f.clause_id, f.clause_type, f.attribute,
       f.value AS value_str,
       try_cast(f.value AS DOUBLE) AS value_num,
       CASE WHEN lower(f.value) IN ('true', 'false') THEN lower(f.value) = 'true' END AS value_bool,
       v.valid_from, v.valid_to, v.learned_at, v.supersedes, v.source_path, v.status
FROM vals f
JOIN {{schema}}.contract_versions v ON v.contract_id = f.contract_id AND v.version = f.version;
