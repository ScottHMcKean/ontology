-- Stage 60 (knowledge): one index source, and the governed views every reader uses. Readers are the app's
-- routes and MCP tools, which run as the user. The index is built from knowledge_all (app service principal).

-- Typed pages. The lookup keys the review engine searches for are synonyms (docs/oss-path.md): clause-type-<slug>
-- on a clause CLASS and its PROPERTY pages, key:<attribute> on a PROPERTY, position-<slug> on a position (in the
-- bundle), client-<slug> and clause-type-<slug> on an instruction, clause-type-index on the index page.
CREATE OR REPLACE VIEW {{schema}}.pages_source_keyed AS
SELECT s.page_id, s.domain_id, s.matter_id, s.title, s.description,
       CASE WHEN s.body LIKE '%"instruction_id"%' THEN
         array_union(coalesce(s.synonyms, CAST(array() AS ARRAY<STRING>)),
           array(concat('client-', regexp_replace(regexp_replace(lower(regexp_extract(s.body, '"client": "([^"]+)"', 1)), '[^a-z0-9]+', '-'), '^-+|-+$', '')),
                 concat('clause-type-', replace(regexp_extract(s.body, '"clause_type": "([^"]+)"', 1), '_', '-'))))
       ELSE s.synonyms END AS synonyms,
       s.body, s.state, s.page_type, s.source_path
FROM {{schema}}.pages_source s;

-- Ontology pages from the bundle: curated pages and positions (above), and here the clause CLASS pages, PROPERTY
-- pages per attribute (from clauses.jsonl, so the attribute set is the ontology's) and the clause-type index.
-- Rebuilt on every run; origin 'ontology' marks them.
MERGE INTO {{schema}}.pages t
USING {{schema}}.pages_source_keyed s ON t.page_id = s.page_id
WHEN MATCHED AND t.origin = 'source_control' THEN UPDATE SET
  domain_id = s.domain_id, matter_id = s.matter_id, title = s.title, description = s.description,
  synonyms = s.synonyms, body = s.body, state = s.state, source_path = s.source_path
WHEN NOT MATCHED THEN INSERT (page_id, domain_id, matter_id, title, description, synonyms, body, state, page_type,
  origin, source_path, created_by, created_at)
VALUES (s.page_id, s.domain_id, s.matter_id, s.title, s.description, s.synonyms, s.body, s.state, s.page_type,
  'source_control', s.source_path, current_user(), current_timestamp());

DELETE FROM {{schema}}.pages WHERE origin = 'ontology';

INSERT INTO {{schema}}.pages (page_id, domain_id, matter_id, title, description, synonyms, body, state, page_type,
  origin, source_path, created_by, created_at)
-- clause CLASS pages. asset_links carries CHILD_OF 'Critical clause' for critical classes (criticality).
SELECT concat('class-', lower(m.id)), 'firm', NULL, m.label, m.definition,
       array_union(coalesce(m.synonyms, CAST(array() AS ARRAY<STRING>)),
                   filter(array(concat('clause-type-', replace(t.clause_type, '_', '-'))), x -> t.clause_type IS NOT NULL)),
       concat('# ', m.label, '\n\n', m.definition, '\n\n```json\n',
              to_json(named_struct('class', m.id, 'clause_type', t.clause_type, 'critical', coalesce(t.critical, false),
                'asset_links', filter(array(named_struct('category', 'CHILD_OF', 'asset_id', 'pages/class-criticalclause')),
                                      x -> coalesce(t.critical, false)))), '\n```'),
       'PUBLISHED', 'CLASS', 'ontology', 'ontology/legal.ttl', current_user(), current_timestamp()
FROM {{schema}}.model m
LEFT JOIN {{schema}}.clause_ontology t ON t.class = m.id
WHERE m.kind = 'CLASS'
UNION ALL
-- PROPERTY pages: one per attribute. applies_to is the class page; datatype is number, boolean or string.
SELECT concat('property-', replace(t.clause_type, '_', '-'), '-', replace(a.attribute, '_', '-')), 'firm', NULL,
       replace(a.attribute, '_', ' '), concat(t.label, ' attribute, ', a.type),
       array(concat('clause-type-', replace(t.clause_type, '_', '-')), concat('key:', a.attribute)),
       concat('# ', replace(a.attribute, '_', ' '), '\n\nAn attribute of ', t.label, '.\n\n```json\n',
              to_json(named_struct('key', a.attribute, 'applies_to', concat('pages/class-', lower(t.class)),
                'datatype', a.type, 'clause_type', t.clause_type)), '\n```'),
       'PUBLISHED', 'PROPERTY', 'ontology', 'ontology/legal.ttl', current_user(), current_timestamp()
FROM {{schema}}.clause_ontology t
LATERAL VIEW explode(t.attributes) a AS attribute, type
UNION ALL
-- The clause-type index: every class, whether it is critical and which position governs it (missing-clause check).
SELECT 'clause-type-index', 'firm', NULL, 'Clause types', 'Every clause type, whether it is critical, and its playbook position.',
       array('clause-type-index'),
       concat('# Clause types\n\n```json\n', (SELECT to_json(named_struct('clause_types', collect_list(named_struct(
           'clause_type', t.clause_type, 'label', t.label, 'critical', t.critical, 'position_id', p.position_id))))
         FROM {{schema}}.clause_ontology t LEFT JOIN {{schema}}.positions p ON p.clause_type = t.clause_type
         WHERE t.clause_type <> 'other'), '\n```'),
       'PUBLISHED', 'DEFAULT', 'ontology', 'ontology/legal.ttl', current_user(), current_timestamp();

-- Everything retrievable, unfiltered. Private: only the app's service principal reads it, and hits are re-read
-- through the governed view as the user. The index source is a stable table overwritten from this view, so
-- reruns never replace the table under the Vector Search index (which would break the sync).
CREATE OR REPLACE VIEW {{schema}}.knowledge_source AS
WITH sc AS (
  SELECT snippet_id, array_sort(collect_set(label)) AS concepts FROM {{schema}}.snippet_concepts GROUP BY snippet_id
)
-- pages: curated, position and instruction pages, and drafts (state DRAFT). Rejected pages leave the index.
SELECT page_id AS id, 'page' AS kind, title, description, body, domain_id, matter_id, state, owner,
       valid_from, valid_to, learned_at, source_path, evidence, concepts,
       concat_ws('\n', title, concat_ws(', ', synonyms), description, concat_ws(', ', concepts), body) AS search_text
FROM (SELECT *, created_by AS owner, coalesce(reviewed_at, created_at) AS learned_at FROM {{schema}}.pages WHERE state <> 'REJECTED')
UNION ALL
-- snippets: the raw sources (email, chat, documents), with their grounded concepts
SELECT s.snippet_id, 'snippet', s.title, concat(s.source_system, ' ', s.kind, ' by ', coalesce(s.author, 'unknown')),
       s.body, dm.domain_id, s.matter_id, 'LEARNED', NULL, s.source_date, NULL, s.learned_at, s.source_path,
       array(s.source_path), sc.concepts,
       concat_ws('\n', s.title, concat_ws(', ', sc.concepts), s.body)
FROM {{schema}}.snippets s
LEFT JOIN sc ON sc.snippet_id = s.snippet_id
LEFT JOIN {{schema}}.domains dm ON dm.matter_id = s.matter_id
UNION ALL
-- concepts: canonical legal concepts (SKOS)
SELECT concat('concept-', concept_id), 'concept', label, definition,
       concat('# ', label, '\n\n', definition, '\n\nAlso called: ', concat_ws(', ', synonyms)),
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, NULL, NULL, NULL, array(label),
       concat_ws('\n', label, concat_ws(', ', synonyms), definition)
FROM {{schema}}.concepts
UNION ALL
-- ontology relationships (classes and properties are pages above)
SELECT concat('relationship-', lower(replace(m.id, ' ', '-'))), 'relationship', m.label, m.definition,
       concat('# ', m.label, ' (relationship)\n\n', m.definition, '\n\n', m.origin, ' -> ', m.destination, ' (', m.cardinality, ')'),
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, NULL, 'ontology/legal.ttl', NULL, NULL,
       concat_ws('\n', m.label, m.definition)
FROM {{schema}}.model m
WHERE m.kind = 'RELATIONSHIP'
UNION ALL
-- clauses: executed and under-review versions, matter-scoped. Under review is UNDER_REVIEW, not DRAFT, so the matter
-- team can retrieve it. The body carries the typed extracted values as JSON. An executed clause also starts with a
-- LEGAL-REVIEW-RECORD line (its precedent record for the review engine, key precedent-<clause type>).
SELECT concat('clause-', c.contract_id, '-', c.version, '-', c.clause_id), 'clause',
       concat(c.heading, ' (', c.contract_id, ' ', c.version, ', section ', c.clause_id, ')'),
       concat(coalesce(t.label, c.clause_type), ' clause, ', c.status, ', ', c.client),
       concat(CASE WHEN c.status = 'executed' THEN concat('LEGAL-REVIEW-RECORD ',
                concat('{"contract_id":"', c.contract_id, '","version":"', c.version, '","clause_id":"', c.clause_id,
                  '","clause_type":"', c.clause_type, '","client":"', c.client, '","effective_date":"', CAST(cv.valid_from AS STRING),
                  '","extracted":', coalesce(c.extracted, '{}'), ',"citation":{"kind":"precedent","id":"', c.contract_id, '@', c.version,
                  '#', c.clause_id, '","path":"', cv.source_path, '"}}'), '\n\n') ELSE '' END,
              c.text, '\n\n```json\n', coalesce(c.extracted, '{}'), '\n```'),
       coalesce(dm.domain_id, 'firm'), c.matter_id,
       CASE WHEN c.status = 'executed' THEN 'PUBLISHED' ELSE 'UNDER_REVIEW' END, NULL,
       cv.valid_from, cv.valid_to, cv.learned_at, cv.source_path, array(cv.source_path), array(c.clause_type),
       concat_ws('\n', c.heading, coalesce(t.label, ''), c.text,
                 CASE WHEN c.status = 'executed' THEN concat('precedent-', replace(c.clause_type, '_', '-')) ELSE '' END)
FROM {{schema}}.clause_extractions c
JOIN {{schema}}.contract_versions cv ON cv.contract_id = c.contract_id AND cv.version = c.version
LEFT JOIN {{schema}}.clause_ontology t ON t.clause_type = c.clause_type
LEFT JOIN {{schema}}.domains dm ON dm.matter_id = c.matter_id
WHERE c.status IN ('executed', 'under_review')
UNION ALL
-- skills: approved SKILL.md versions only
SELECT concat('skill-', skill_id, '-v', CAST(version AS STRING)), 'skill', concat(title, ' (v', CAST(version AS STRING), ')'),
       concat('Approved workflow from ', CAST(size(support_sessions) AS STRING), ' sessions'), body,
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, reviewed_at, NULL, support_sessions, NULL,
       concat_ws('\n', title, body)
FROM {{schema}}.skills WHERE state = 'APPROVED';

CREATE TABLE IF NOT EXISTS {{schema}}.knowledge_all
TBLPROPERTIES (delta.enableChangeDataFeed = true)
COMMENT 'Vector Search source: pages, snippets, concepts, ontology classes and properties, clauses and approved skills. Not for direct user access.'
AS SELECT * FROM {{schema}}.knowledge_source;

INSERT OVERWRITE {{schema}}.knowledge_all SELECT * FROM {{schema}}.knowledge_source;

-- Governed views. A matter is visible when it is on one of the caller's matter teams and not behind an ethical
-- wall from another of their matters. Firm-wide rows (no matter) are visible to everyone. Drafts are visible to
-- their owner and to stewards.
CREATE OR REPLACE VIEW {{schema}}.my_matters AS
SELECT DISTINCT t.matter_id
FROM {{schema}}.access_map a
JOIN {{schema}}.matter_team t ON t.person_id = a.persona_id
WHERE lower(a.user_email) = lower(current_user())
  AND t.matter_id NOT IN (
    SELECT w.matter_b FROM {{schema}}.ethical_walls w
    JOIN {{schema}}.matter_team t2 ON t2.matter_id = w.matter_a
    JOIN {{schema}}.access_map a2 ON a2.persona_id = t2.person_id
    WHERE lower(a2.user_email) = lower(current_user()));

CREATE OR REPLACE VIEW {{schema}}.knowledge
COMMENT 'Governed knowledge: matter-bounded, ethical walls enforced, drafts private. page_type and synonyms come from pages. Query as the user.' AS
SELECT k.*, p.page_type, p.synonyms
FROM {{schema}}.knowledge_all k
LEFT JOIN {{schema}}.pages p ON p.page_id = k.id
WHERE (k.matter_id IS NULL OR k.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters))
  AND (k.state <> 'DRAFT'
       OR lower(k.owner) = lower(current_user())
       OR EXISTS (SELECT 1 FROM {{schema}}.access_map a WHERE lower(a.user_email) = lower(current_user()) AND a.role = 'steward'));

-- The hand-written facts.csv table is gone: facts are the clause facts, with the contract's valid time and the
-- ingestion time as learned time. DROP TABLE is a no-op after the first run.
DROP TABLE IF EXISTS {{schema}}.facts;

CREATE OR REPLACE VIEW {{schema}}.facts_governed
COMMENT 'Bi-temporal facts from clause_facts: valid time is the contract term, learned time is ingestion. Matter-bounded like knowledge.' AS
SELECT f.fact_id, f.matter_id, concat(f.contract_id, ' ', f.version, ' s.', f.clause_id) AS subject,
       f.attribute, f.value_str AS value, f.status, f.valid_from, f.valid_to, f.learned_at, f.source_path, f.supersedes
FROM {{schema}}.clause_facts f
WHERE f.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters);

-- Clauses with their extracted attributes, for the caller's matters. review_contract reads the engine's input here.
CREATE OR REPLACE VIEW {{schema}}.clauses_governed
COMMENT 'Contract clauses (PDF canonical) with clause_type and extracted attributes as JSON, for the caller matters. Query as the user.' AS
SELECT c.contract_id, c.version, c.matter_id, c.client, c.clause_id, c.clause_type, c.heading, c.text, c.page, c.status,
       c.effective_date, cv.valid_from, cv.valid_to, c.classified_by, c.extracted, cv.source_path
FROM {{schema}}.clause_extractions c
JOIN {{schema}}.contract_versions cv ON cv.contract_id = c.contract_id AND cv.version = c.version
WHERE c.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters);

-- Contract review findings, matter-bounded. The matter is the contract's own, from contract_versions. Precedent
-- citations to matters the caller cannot see are withheld (counted in precedents_withheld).
CREATE OR REPLACE VIEW {{schema}}.review_findings_governed
COMMENT 'Contract review findings for the caller matters. Framework review schema. Precedent citations from matters the caller cannot see are withheld. Query as the user.' AS
WITH vis AS (SELECT collect_list(matter_id) AS m FROM {{schema}}.my_matters),
cmap AS (SELECT map_from_entries(collect_list(struct(contract_id, matter_id))) AS c
         FROM (SELECT DISTINCT contract_id, matter_id FROM {{schema}}.contract_versions))
SELECT f.review_id, f.contract_id, f.version, f.clause_id, f.clause_type, f.extracted, f.position_met, f.verdict,
       f.severity, f.rationale, f.suggested_redline,
       filter(f.citations, x -> x.kind <> 'precedent'
              OR array_contains(vis.m, element_at(cmap.c, split(x.id, '@')[0]))) AS citations,
       size(f.citations) - size(filter(f.citations, x -> x.kind <> 'precedent'
              OR array_contains(vis.m, element_at(cmap.c, split(x.id, '@')[0])))) AS precedents_withheld
FROM {{schema}}.review_findings f
JOIN (SELECT DISTINCT contract_id, version, matter_id FROM {{schema}}.contract_versions) v
  ON v.contract_id = f.contract_id AND v.version = f.version
CROSS JOIN vis CROSS JOIN cmap
WHERE v.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters);

-- Tier 1, governed. The caller's own memories and sessions (scope user), plus memories for matters they can see
-- (scope matter). Walls apply through my_matters. Other lawyers' sessions never appear here.
CREATE OR REPLACE VIEW {{schema}}.my_memory
COMMENT 'Tier 1 memory for the caller. scope user: own memories and sessions. scope matter: memories for matters the caller can see. Query as the user.' AS
SELECT m.memory_id AS id, 'memory' AS kind, 'user' AS scope, m.user AS user, m.assistant AS assistant,
       m.matter_id AS matter_id, m.d.title AS title, m.d.summary AS summary, m.d.rationale AS detail,
       m.learned_at AS learned_at, m.session_id AS source
FROM {{schema}}.memories m
WHERE lower(m.user) = lower(current_user())
UNION ALL
SELECT m.memory_id, 'memory', 'matter', m.user, m.assistant, m.matter_id, m.d.title, m.d.summary, m.d.rationale,
       m.learned_at, m.session_id
FROM {{schema}}.memories m
WHERE m.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters)
UNION ALL
SELECT s.session_id, 'session', 'user', s.user, s.assistant, s.matter_id,
       concat('Session ', s.session_id, ' (', s.assistant, ')'), try_element_at(s.events, 1).text,
       concat(CAST(size(s.events) AS STRING), ' events'), s.started_at, s.session_id
FROM (SELECT session_id, user, assistant, matter_id, started_at, events FROM {{schema}}.sessions
      UNION ALL
      SELECT session_id, user, assistant, matter_id, started_at, events FROM {{schema}}.sessions_live) s
WHERE lower(s.user) = lower(current_user());
