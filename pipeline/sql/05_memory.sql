-- Stage 5b: tier 1 memory, what each lawyer and matter has learned. Delta-backed stand-in for Agent Memory
-- sessions and memory pipelines (see docs/agent-memory.md). Writes come from the app, as the user.
-- Depends on my_matters from 60_knowledge. On shm-shed it already exists, so this stage can run on its own.

-- Sessions logged live from any assistant (memory_log_session). Same shape as sessions, plus who logged it.
CREATE TABLE IF NOT EXISTS {{schema}}.sessions_live (
  session_id STRING,
  user STRING COMMENT 'the lawyer the session belongs to (their user scope)',
  assistant STRING COMMENT 'which assistant logged it',
  matter_id STRING,
  started_at TIMESTAMP,
  events ARRAY<STRUCT<ts: STRING, type: STRING, text: STRING, tool: STRING, ref: STRING, note: STRING, args: MAP<STRING, STRING>>>,
  logged_by STRING COMMENT 'current_user() of the call that wrote the row',
  logged_at TIMESTAMP
) COMMENT 'Sessions logged live from any assistant through memory_log_session. A later call with the same session_id appends events.';

-- Lawyer decisions on review findings. Append-only; the latest row per finding is the decision.
CREATE TABLE IF NOT EXISTS {{schema}}.review_decisions (
  review_id STRING, contract_id STRING, version STRING, clause_id STRING,
  decision STRING COMMENT 'accept, reject or edit',
  comment STRING, decided_by STRING, decided_at TIMESTAMP
) COMMENT 'Lawyer accept, reject or edit on a review finding, written through review_decide and audited.';

-- Distilled memories, written by 40_dreaming. Declared here so my_memory binds before dreaming first runs.
-- Scope keys: user (whose session it came from) and matter_id (the matter it belongs to).
CREATE TABLE IF NOT EXISTS {{schema}}.memories (
  memory_id STRING, session_id STRING,
  user STRING COMMENT 'scope key: user',
  assistant STRING,
  matter_id STRING COMMENT 'scope key: matter',
  d STRUCT<title: STRING, summary: STRING, attribute: STRING, value: STRING, decided_by: STRING, valid_from: STRING,
    rationale: STRING, overrides: STRING, evidence: ARRAY<STRING>, concepts: ARRAY<STRING>>,
  raw STRING, learned_at TIMESTAMP, model STRING
) COMMENT 'Decisions distilled from sessions (semantic memory). Scope keys: user and matter_id.';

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
