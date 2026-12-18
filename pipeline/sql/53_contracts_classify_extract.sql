-- Stage 53 (contracts, classify and extract): the taxonomy, playbook and client posture from the bundle; each
-- canonical (PDF) clause is classified to a clause_type by rules first (heading equals a label or synonym),
-- then ai_classify for the rest; typed attributes are extracted with ai_extract; clause_facts are bi-temporal.
-- Reads: 51 (contract_documents, clauses), data/ontology/clauses.jsonl, positions.jsonl, client_posture.jsonl.

-- Taxonomy. Attributes come from clauses.jsonl as a map of name to type.
CREATE OR REPLACE TABLE {{schema}}.clause_taxonomy
COMMENT 'Clause taxonomy from ontology/clauses.json (bundled as clauses.jsonl): label, synonyms, attributes.' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/clauses.jsonl', format => 'text'))
SELECT get_json_object(j, '$.clause_type') AS clause_type,
       get_json_object(j, '$.label') AS label,
       get_json_object(j, '$.definition') AS definition,
       from_json(get_json_object(j, '$.synonyms'), 'array<string>') AS synonyms,
       from_json(get_json_object(j, '$.attributes'), 'map<string,string>') AS attributes,
       array_distinct(transform(
         concat(array(get_json_object(j, '$.label')), from_json(get_json_object(j, '$.synonyms'), 'array<string>')),
         x -> lower(trim(x)))) AS rule_terms
FROM raw;

-- Playbook positions in long form: one row per clause_type and level. params are the checks, e.g. cap_pct_tcv_min.
CREATE OR REPLACE TABLE {{schema}}.positions
COMMENT 'Playbook positions per clause_type and level (preferred, fallback, walk_away). params are the checks.' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/positions.jsonl', format => 'text')),
lv AS (
  SELECT get_json_object(j, '$.clause_type') AS clause_type, get_json_object(j, '$.label') AS label, 'preferred' AS level,
         get_json_object(j, '$.preferred.text') AS text, get_json_object(j, '$.preferred.params') AS params_json,
         get_json_object(j, '$.rationale') AS rationale, get_json_object(j, '$.page_id') AS page_id FROM raw
  UNION ALL
  SELECT get_json_object(j, '$.clause_type'), get_json_object(j, '$.label'), 'fallback',
         get_json_object(j, '$.fallback.text'), get_json_object(j, '$.fallback.params'),
         get_json_object(j, '$.rationale'), get_json_object(j, '$.page_id') FROM raw
  UNION ALL
  SELECT get_json_object(j, '$.clause_type'), get_json_object(j, '$.label'), 'walk_away',
         get_json_object(j, '$.walk_away.text'), get_json_object(j, '$.walk_away.params'),
         get_json_object(j, '$.rationale'), get_json_object(j, '$.page_id') FROM raw
)
SELECT clause_type, label, level, text, from_json(params_json, 'map<string,string>') AS params, rationale, page_id
FROM lv;

-- Client posture: client-specific overrides with provenance and valid time. Applies from valid_from only.
CREATE OR REPLACE TABLE {{schema}}.client_posture
COMMENT 'Client-specific playbook overrides with source and valid_from. Overrides the fallback, never the walk-away.' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/client_posture.jsonl', format => 'text'))
SELECT get_json_object(j, '$.client') AS client,
       get_json_object(j, '$.clause_type') AS clause_type,
       from_json(get_json_object(j, '$.params'), 'map<string,string>') AS params,
       get_json_object(j, '$.reason') AS reason,
       get_json_object(j, '$.source_path') AS source_path,
       to_date(get_json_object(j, '$.valid_from')) AS valid_from
FROM raw;

-- Classification and extraction for the canonical (PDF) clauses.
-- Rule: the heading equals exactly one taxonomy label or synonym. Amendment clauses that say a section is
-- "confirmed without change" (or similar) are not classified from their heading; they go to the LLM.
CREATE OR REPLACE TABLE {{schema}}.clause_extractions
COMMENT 'Canonical clauses with clause_type (rule or LLM), classified_by, and the ai_extract result as JSON.' AS
WITH cl AS (
  SELECT * FROM {{schema}}.clauses WHERE format = 'pdf'
),
rule_hits AS (
  SELECT cl.contract_id, cl.version, cl.clause_id, collect_set(t.clause_type) AS rule_types
  FROM cl JOIN {{schema}}.clause_taxonomy t ON array_contains(t.rule_terms, lower(trim(cl.heading)))
  WHERE NOT (cl.text RLIKE '(?i)(without change|no change|remains in full force|confirmed)')
  GROUP BY cl.contract_id, cl.version, cl.clause_id
),
defs AS (
  SELECT concat_ws('\n', collect_list(concat('- ', clause_type, ': ', definition))) AS defs,
         collect_set(clause_type) AS all_types
  FROM {{schema}}.clause_taxonomy
),
ruled AS (
  SELECT cl.*, CASE WHEN size(r.rule_types) = 1 THEN r.rule_types[0] END AS rule_type
  FROM cl
  LEFT JOIN rule_hits r ON r.contract_id = cl.contract_id AND r.version = cl.version AND r.clause_id = cl.clause_id
),
llm_out AS (
  SELECT n.contract_id, n.version, n.clause_id,
    ai_query('{{llm}}', concat(
        'Classify one clause of a commercial contract into exactly one clause type. Answer with the clause type id only, nothing else.\n\n',
        'Clause types:\n', d.defs, '\n\n',
        'A clause that only confirms, restates, or cross-refers to another section without stating a term is other. If it states a term, even inside a confirmation or amendment sentence, classify by that term.\n\n',
        'Heading: ', n.heading, '\n\nClause text:\n', n.text),
      failOnError => false, modelParameters => named_struct('max_tokens', CAST(30 AS INT))).result AS llm_raw
  FROM (SELECT * FROM ruled WHERE rule_type IS NULL) n
  CROSS JOIN defs d
),
classified AS (
  SELECT r.*, o.llm_raw, d.all_types
  FROM ruled r
  LEFT JOIN llm_out o ON o.contract_id = r.contract_id AND o.version = r.version AND o.clause_id = r.clause_id
  CROSS JOIN defs d
)
SELECT contract_id, version, matter_id, client, status, effective_date, clause_id, heading, text, page,
       coalesce(rule_type,
         CASE WHEN array_contains(all_types, lower(trim(llm_raw))) THEN lower(trim(llm_raw)) ELSE 'other' END) AS clause_type,
       CASE WHEN rule_type IS NOT NULL THEN 'rule' ELSE 'llm' END AS classified_by,
       CAST(ai_extract(concat(heading, '\n', text),
         '{"cap_pct_tcv":{"type":"number","description":"vendor data breach or indemnity cap as a percentage of total contract value, for example 15 for 15 percent. Null if not stated, never zero"},"cap_amount_usd":{"type":"number","description":"dollar amount of the vendor indemnity cap, for example 1800000. Null if not stated, never zero"},"cap_months_fees":{"type":"number","description":"general liability cap in months of fees paid or payable, for example 12. Null if not stated, never zero"},"confidentiality_carved_out":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true only if breaches of confidentiality are excluded from the liability and indemnity caps"},"data_breach_carved_out":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true only if data breach claims are excluded from the liability and indemnity caps"},"ip_indemnity":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the clause itself has the vendor indemnify intellectual property infringement claims"},"data_indemnity":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true only if the clause itself has the vendor indemnify data breach claims. A cross-reference to another section does not count, so false"},"survival_years":{"type":"number","description":"years confidentiality obligations survive termination. Null if not stated, never zero"},"breach_notice_hours":{"type":"number","description":"hours from discovery within which the vendor must notify the customer of a security incident. Convert days to hours, 30 days is 720. Null if not stated, never zero"},"certification":{"type":"string","description":"independent security certifications named, for example SOC 2 Type II and ISO/IEC 27001. Null if none"},"availability_pct":{"type":"number","description":"monthly availability commitment as a percentage, for example 99.9. Null if not stated, never zero"},"max_credit_pct_fees":{"type":"number","description":"maximum service credit as a percentage of fees, for example 10. Null if not stated, never zero"},"initial_term_months":{"type":"number","description":"initial term in months, for example 36. Null if not stated, never zero"},"auto_renew":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the agreement renews automatically"},"nonrenewal_notice_days":{"type":"number","description":"days of notice needed to stop automatic renewal. Null if not stated, never zero"},"customer_right":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true only if the Customer, not only the Vendor, may terminate for convenience"},"notice_days":{"type":"number","description":"days of notice the Customer must give to terminate for convenience. Null if the Customer has no such right"},"fee":{"type":"string","description":"fee payable on termination for convenience, for example none. Null if the Customer has no such right or no fee is stated"},"cure_period_days":{"type":"number","description":"days to cure a material breach. Null if not stated, never zero"},"payment_days":{"type":"number","description":"days the customer has to pay an invoice, for example 45. Null if not stated, never zero"},"annual_increase_pct_max":{"type":"number","description":"maximum annual fee increase as a percentage, for example 3. Null if there is no cap on increases"},"customer_owns_outputs":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the customer owns the outputs and work product"},"audit_right":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true only if the Customer may audit the Vendor. False if audits are refused"},"audit_notice_days":{"type":"number","description":"days of notice before an audit. Null if there is no audit right"},"cyber_insurance_usd":{"type":"number","description":"cyber liability insurance the vendor must carry, in dollars, for example 2000000. Null if not stated, never zero"},"vendor_assignment_requires_consent":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the vendor needs the customer consent to assign"},"affiliate_exception_on_notice":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the vendor may assign to an affiliate on notice without consent"},"successor_exception":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the vendor may assign to a successor by merger or acquisition without consent"},"subcontracting_consent_required":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the vendor needs the customer consent to subcontract"},"subcontracting_notice_days":{"type":"number","description":"days of notice the vendor must give before subcontracting. Null if not stated, never zero"},"vendor_remains_liable":{"type":"boolean","description":"true or false. Answer false when the clause is silent. true if the vendor remains liable for its subcontractors"},"jurisdiction":{"type":"string","description":"governing law place as a bare name, for example California or New York, with no State of prefix. Null if not stated, never zero"},"forum":{"type":"string","description":"forum for disputes written as courts of followed by the place, for example courts of New York. Null if not stated, never zero"},"notice_method":{"type":"string","description":"primary method for ordinary notices, for example email. Null if not stated, never zero"}}',
         map('version', '2.0')):response AS STRING) AS extracted
FROM classified;

-- Contract versions with the chain: valid_to of a version is the effective date of the version that supersedes it.
CREATE OR REPLACE TABLE {{schema}}.contract_versions
COMMENT 'Versions with the valid-time chain: valid_from = effective date, valid_to = effective date of the superseding version.' AS
SELECT v.contract_id, v.version, v.matter_id, v.client, v.status, v.effective_date AS valid_from,
       n.effective_date AS valid_to, v.supersedes, v.ingested_at AS learned_at, concat('data/contracts/', v.volume_path) AS source_path
FROM {{schema}}.contract_documents v
LEFT JOIN {{schema}}.contract_documents n ON n.contract_id = v.contract_id AND n.supersedes = v.version AND n.format = 'pdf'
WHERE v.format = 'pdf';

-- Preamble facts. The vendor home state is read from "a <State> corporation (Vendor)" and feeds the governing-law check.
CREATE OR REPLACE TABLE {{schema}}.preamble_facts AS
SELECT contract_id, version, regexp_extract(concat_ws(' ', collect_list(content)), 'a ([A-Za-z]+) corporation\\s*\\(Vendor\\)', 1) AS vendor_home_state
FROM {{schema}}.contract_elements
WHERE format = 'pdf' AND pos <= 2 AND content IS NOT NULL
GROUP BY contract_id, version;

-- Bi-temporal facts: one row per contract version, clause and taxonomy attribute. Nulls are kept: "no term stated"
-- is an observation. learned_at is when the firm ingested the version. supersedes names the version it replaces.
CREATE OR REPLACE TABLE {{schema}}.clause_facts
COMMENT 'Bi-temporal clause facts. valid_from/valid_to: when the term was in force. learned_at: ingestion time. supersedes: version replaced.' AS
WITH ext AS (
  SELECT e.contract_id, e.version, e.matter_id, e.clause_id, e.clause_type, e.extracted,
         from_json(e.extracted, 'map<string,string>') AS vals
  FROM {{schema}}.clause_extractions e
),
attrs AS (
  SELECT x.contract_id, x.version, x.matter_id, x.clause_id, x.clause_type, x.vals, a.attribute
  FROM ext x
  JOIN {{schema}}.clause_taxonomy t ON t.clause_type = x.clause_type
  LATERAL VIEW explode(map_keys(t.attributes)) a AS attribute
),
facts AS (
  SELECT a.contract_id, a.version, a.matter_id, a.clause_id, a.clause_type, a.attribute,
         try_element_at(a.vals, a.attribute) AS value
  FROM attrs a
  UNION ALL
  SELECT p.contract_id, p.version, v.matter_id, 'preamble', 'other', 'vendor_home_state', p.vendor_home_state
  FROM {{schema}}.preamble_facts p
  JOIN (SELECT DISTINCT contract_id, version, matter_id FROM {{schema}}.clauses) v
    ON v.contract_id = p.contract_id AND v.version = p.version
)
SELECT concat(f.contract_id, '@', f.version, '#', f.clause_id, '.', f.attribute) AS fact_id,
       f.contract_id, f.version, f.matter_id, f.clause_id, f.clause_type, f.attribute,
       f.value AS value_str,
       try_cast(f.value AS DOUBLE) AS value_num,
       CASE WHEN lower(f.value) IN ('true', 'false') THEN lower(f.value) = 'true' END AS value_bool,
       v.valid_from, v.valid_to, v.learned_at, v.supersedes, v.source_path,
       v.status
FROM facts f
JOIN {{schema}}.contract_versions v ON v.contract_id = f.contract_id AND v.version = f.version;
