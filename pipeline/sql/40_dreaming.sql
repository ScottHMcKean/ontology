-- Stage 4 (semantic memory, "dreaming"): distill a session plus the evidence it fetched into a decision.
-- Stand-in for Agent Memory's managed dreaming pipeline. Output is always a DRAFT page for a steward.
-- Dreaming reads the session files and the sessions logged live from any assistant (memory_log_session).
CREATE OR REPLACE TABLE {{schema}}.session_evidence AS
WITH all_sessions AS (
  SELECT session_id, user, assistant, matter_id, started_at, events, 'sessions' AS source_table FROM {{schema}}.sessions
  UNION ALL
  SELECT session_id, user, assistant, matter_id, started_at, events, 'sessions_live' AS source_table FROM {{schema}}.sessions_live
)
SELECT s.session_id, s.user, s.assistant, s.matter_id, s.started_at, s.source_table,
       concat_ws('\n', transform(s.events, e -> concat(e.ts, ' [', e.type, coalesce(concat(' ', e.tool), ''), '] ',
         coalesce(e.text, ''), coalesce(concat(' (source: ', e.ref, ')'), '')))) AS transcript,
       filter(transform(s.events, e -> e.ref), x -> x IS NOT NULL) AS refs
FROM all_sessions s
WHERE exists(s.events, e -> e.type = 'tool_result');

CREATE OR REPLACE TABLE {{schema}}.memories
COMMENT 'Decisions distilled from sessions (semantic memory). Scope keys: user and matter_id. source_table says which session table it came from.' AS
WITH ctx AS (
  SELECT e.*,
         concat_ws('\n\n---\n\n', collect_list(concat('SOURCE ', n.source_path, ' (', n.source_system, ', ', coalesce(CAST(n.source_date AS STRING), ''), '):\n', substr(n.body, 1, 3000)))) AS sources
  FROM {{schema}}.session_evidence e
  LEFT JOIN {{schema}}.snippets n ON array_contains(e.refs, concat('data/', n.source_path)) OR array_contains(e.refs, n.source_path)
  GROUP BY ALL
),
gen AS (
  SELECT ctx.*, ai_query(
    '{{llm}}',
    concat(
      'You distill legal assistant sessions into decision memories for a law firm. ',
      'Use only the transcript and sources. Return one JSON object with keys: ',
      'title (short, name the client and clause), summary (one sentence: what was decided), ',
      'attribute (snake_case, e.g. indemnity_cap_pct), value (string), decided_by (person and role), ',
      'valid_from (YYYY-MM-DD, when the decision took effect per the sources), ',
      'rationale (2-3 sentences: why, quoting the source), overrides (what default it departs from, or empty), ',
      'evidence (array of source paths you relied on), concepts (array of legal concept names). No prose outside JSON.',
      '\n\nTRANSCRIPT:\n', transcript, '\n\nSOURCES:\n', coalesce(sources, '')),
    modelParameters => named_struct('max_tokens', 1200)
  ) AS raw
  FROM ctx
)
SELECT
  concat('mem-', session_id) AS memory_id, session_id, user, assistant, matter_id, source_table,
  from_json(regexp_extract(raw, '(\\{[\\s\\S]*\\})', 1),
    'title STRING, summary STRING, attribute STRING, value STRING, decided_by STRING, valid_from STRING, rationale STRING, overrides STRING, evidence ARRAY<STRING>, concepts ARRAY<STRING>') AS d,
  raw, current_timestamp() AS learned_at, '{{llm}}' AS model
FROM gen;

-- Propose each memory as a DRAFT decision page in its matter domain. Never published automatically.
MERGE INTO {{schema}}.pages t
USING (
  SELECT m.memory_id AS page_id, dm.domain_id, m.matter_id, m.d.title AS title, m.d.summary AS description,
         array(m.d.attribute) AS synonyms,
         concat('# ', m.d.title, '\n\n**Decision:** ', m.d.summary,
                '\n\n**Value:** ', m.d.value, ' (', m.d.attribute, ')',
                '\n\n**Decided by:** ', m.d.decided_by, '\n\n**Effective:** ', m.d.valid_from,
                '\n\n## Why\n', m.d.rationale,
                CASE WHEN m.d.overrides <> '' THEN concat('\n\n## Departs from\n', m.d.overrides) ELSE '' END,
                '\n\n## Evidence\n', concat_ws('\n', transform(m.d.evidence, x -> concat('- ', x))),
                '\n\n_Distilled from session ', m.session_id, ' (', m.assistant, ', ', m.user, ') by ', m.model, '._') AS body,
         m.d.evidence AS evidence, m.d.concepts AS concepts, try_to_date(m.d.valid_from) AS valid_from, m.user AS created_by
  FROM {{schema}}.memories m
  LEFT JOIN {{schema}}.domains dm ON dm.matter_id = m.matter_id
  WHERE m.d IS NOT NULL
) s ON t.page_id = s.page_id
WHEN NOT MATCHED THEN INSERT (page_id, domain_id, matter_id, title, description, synonyms, body, state, page_type, origin,
  source_path, evidence, concepts, valid_from, valid_to, created_by, created_at)
VALUES (s.page_id, s.domain_id, s.matter_id, s.title, s.description, s.synonyms, s.body, 'DRAFT', 'DECISION', 'dreaming',
  NULL, s.evidence, s.concepts, s.valid_from, NULL, s.created_by, current_timestamp());

INSERT INTO {{schema}}.audit_log
SELECT current_timestamp(), current_user(), 'distill', 'memory', memory_id, concat('from session ', session_id, ' with ', model)
FROM {{schema}}.memories;
