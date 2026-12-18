-- Stage 05 (tier 1 memory tables). Writes come from the app as the user (memory_log_session, review_decide), so
-- audit_log records the real actor. The governed views (my_memory, my_matters) are defined in 60_knowledge.sql.
-- Stage 40 writes memories; this stage only declares the tables so the views bind on a fresh schema.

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

