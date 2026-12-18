-- Stage 6 (gold): one knowledge table for retrieval, and the governed view that agents read through.

-- Ontology as code wins for source-controlled pages; steward edits and drafts live alongside.
MERGE INTO {{schema}}.pages t
USING {{schema}}.pages_source s ON t.page_id = s.page_id
WHEN MATCHED AND t.origin = 'source_control' THEN UPDATE SET
  domain_id = s.domain_id, matter_id = s.matter_id, title = s.title, description = s.description,
  synonyms = s.synonyms, body = s.body, state = s.state, source_path = s.source_path
WHEN NOT MATCHED THEN INSERT (page_id, domain_id, matter_id, title, description, synonyms, body, state, page_type,
  origin, source_path, created_by, created_at)
VALUES (s.page_id, s.domain_id, s.matter_id, s.title, s.description, s.synonyms, s.body, s.state, s.page_type,
  'source_control', s.source_path, current_user(), current_timestamp());

-- Everything retrievable, unfiltered. Private: only the owner and the app's service principal read it.
-- search_text carries grounded concept labels, so "12(b)(2)" finds text that says "personal jurisdiction".
-- The union is a view; the index source is a stable table overwritten from it, so reruns never
-- replace the table under the Vector Search index (which would break the sync).
CREATE OR REPLACE VIEW {{schema}}.knowledge_source AS
WITH sc AS (
  SELECT snippet_id, array_sort(collect_set(label)) AS concepts FROM {{schema}}.snippet_concepts GROUP BY snippet_id
)
SELECT page_id AS id, 'page' AS kind, title, description, body, domain_id, matter_id, state, owner,
       valid_from, valid_to, learned_at, source_path, evidence, concepts,
       concat_ws('\n', title, concat_ws(', ', synonyms), description, concat_ws(', ', concepts), body) AS search_text
FROM (SELECT *, created_by AS owner, coalesce(reviewed_at, created_at) AS learned_at FROM {{schema}}.pages WHERE state <> 'REJECTED')
UNION ALL
SELECT s.snippet_id, 'snippet', s.title, concat(s.source_system, ' ', s.kind, ' by ', coalesce(s.author, 'unknown')),
       s.body, dm.domain_id, s.matter_id, 'LEARNED', NULL, s.source_date, NULL, s.learned_at, s.source_path,
       array(s.source_path), sc.concepts,
       concat_ws('\n', s.title, concat_ws(', ', sc.concepts), s.body)
FROM {{schema}}.snippets s
LEFT JOIN sc ON sc.snippet_id = s.snippet_id
LEFT JOIN {{schema}}.domains dm ON dm.matter_id = s.matter_id
UNION ALL
SELECT concat('concept-', concept_id), 'concept', label, definition,
       concat('# ', label, '\n\n', definition, '\n\nAlso called: ', concat_ws(', ', synonyms)),
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, NULL, NULL, NULL, array(label),
       concat_ws('\n', label, concat_ws(', ', synonyms), definition)
FROM {{schema}}.concepts
UNION ALL
SELECT concat(lower(kind), '-', replace(lower(id), ' ', '-')), lower(kind), label, definition,
       concat('# ', label, ' (', kind, ')\n\n', definition,
              CASE WHEN kind = 'RELATIONSHIP' THEN concat('\n\n', origin, ' -> ', destination, ' (', cardinality, ')') ELSE '' END,
              CASE WHEN parent IS NOT NULL THEN concat('\n\nSubclass of: ', parent) ELSE '' END),
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, NULL, 'ontology/legal.ttl', NULL, NULL,
       concat_ws('\n', label, concat_ws(', ', synonyms), definition)
FROM {{schema}}.model
-- Contract clauses (stages 51-53): executed and under-review versions, matter-scoped. Under review is state
-- UNDER_REVIEW, not DRAFT, so the matter team can retrieve it. valid_from/valid_to come from the version chain,
-- so a clause is retrievable with its valid time. Playbook positions are already pages (page-position-*).
UNION ALL
SELECT concat('clause-', c.contract_id, '-', c.version, '-', c.clause_id), 'clause',
       concat(c.heading, ' (', c.contract_id, ' ', c.version, ', section ', c.clause_id, ')'),
       concat(coalesce(tx.label, c.clause_type), ' clause, ', c.status, ', ', c.client),
       c.text, coalesce(dm.domain_id, 'firm'), c.matter_id,
       CASE WHEN c.status = 'executed' THEN 'PUBLISHED' ELSE 'UNDER_REVIEW' END, NULL,
       cv.valid_from, cv.valid_to, cv.learned_at, cv.source_path, array(cv.source_path), array(c.clause_type),
       concat_ws('\n', c.heading, coalesce(tx.label, ''), c.text)
FROM {{schema}}.clause_extractions c
JOIN {{schema}}.contract_versions cv ON cv.contract_id = c.contract_id AND cv.version = c.version
LEFT JOIN {{schema}}.clause_taxonomy tx ON tx.clause_type = c.clause_type
LEFT JOIN {{schema}}.domains dm ON dm.matter_id = c.matter_id
WHERE c.status IN ('executed', 'under_review')
UNION ALL
SELECT concat('skill-', skill_id, '-v', CAST(version AS STRING)), 'skill', concat(title, ' (v', CAST(version AS STRING), ')'),
       concat('Approved workflow from ', CAST(size(support_sessions) AS STRING), ' sessions'), body,
       'firm', NULL, 'PUBLISHED', NULL, NULL, NULL, reviewed_at, NULL, support_sessions, NULL,
       concat_ws('\n', title, body)
FROM {{schema}}.skills WHERE state = 'APPROVED';

CREATE TABLE IF NOT EXISTS {{schema}}.knowledge_all
TBLPROPERTIES (delta.enableChangeDataFeed = true)
COMMENT 'Vector Search source: pages, snippets, concepts, ontology model and approved skills. Not for direct user access.'
AS SELECT * FROM {{schema}}.knowledge_source;

INSERT OVERWRITE {{schema}}.knowledge_all SELECT * FROM {{schema}}.knowledge_source;

-- The governed read path. Every agent and user reads here, as themselves.
-- A row is visible when it is firm-wide, or its matter is on one of the caller's matter teams and not
-- behind an ethical wall from another of their matters. Drafts are visible to their owner and stewards.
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
COMMENT 'Governed knowledge: matter-bounded, ethical walls enforced, drafts private. Query as the user.' AS
SELECT k.*
FROM {{schema}}.knowledge_all k
WHERE (k.matter_id IS NULL OR k.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters))
  AND (k.state <> 'DRAFT'
       OR lower(k.owner) = lower(current_user())
       OR EXISTS (SELECT 1 FROM {{schema}}.access_map a WHERE lower(a.user_email) = lower(current_user()) AND a.role = 'steward'));

CREATE OR REPLACE VIEW {{schema}}.facts_governed
COMMENT 'Bi-temporal facts, matter-bounded like knowledge.' AS
SELECT f.* FROM {{schema}}.facts f WHERE f.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters);

-- Contract review findings, matter-bounded like knowledge. The matter comes from the review request.
-- Columns are exactly the framework.md review schema. Walls and matter teams apply through my_matters.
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
JOIN {{schema}}.review_requests r ON r.review_id = f.review_id
CROSS JOIN vis CROSS JOIN cmap
WHERE r.matter_id IN (SELECT matter_id FROM {{schema}}.my_matters);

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
