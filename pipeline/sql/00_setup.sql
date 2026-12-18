-- Stage 00 (setup): the governed home. One schema per firm in this demo; in production, one account per firm.
-- Always runs first. Uploads happen after it (run.py).
CREATE SCHEMA IF NOT EXISTS {{schema}}
  COMMENT 'Legal ontology shim: a governed memory layer for legal assistants. Synthetic data only.';

CREATE VOLUME IF NOT EXISTS {{schema}}.raw
  COMMENT 'Raw sources as they arrive: emails (Outlook), chats (Teams), documents and playbooks (SharePoint), agent sessions, ontology-as-code bundle.';

-- Who is allowed to see which matter. Real users are mapped to a persona in the synthetic firm.
-- Moving someone across an ethical wall is an edit to this table.
CREATE TABLE IF NOT EXISTS {{schema}}.access_map (
  user_email STRING COMMENT 'Databricks identity (current_user())',
  persona_id STRING COMMENT 'person_id in the synthetic firm whose matter access the user inherits',
  role STRING COMMENT 'lawyer or steward. Stewards approve drafts; walls still apply to them.'
) COMMENT 'Maps Databricks identities to firm personas. Drives matter-level row security.';

-- Every write the shim makes: the Memory History analog (who, what, when, from where).
CREATE TABLE IF NOT EXISTS {{schema}}.audit_log (
  event_time TIMESTAMP,
  actor STRING,
  action STRING COMMENT 'ingest, distill, mine, create_draft, approve, reject, feedback, search',
  object_kind STRING,
  object_id STRING,
  detail STRING
) COMMENT 'Append-only audit of every write and agent call.';

-- Curated and drafted pages. The pipeline merges source-control pages in; the app adds drafts and approvals.
CREATE TABLE IF NOT EXISTS {{schema}}.pages (
  page_id STRING, domain_id STRING, matter_id STRING, title STRING, description STRING,
  synonyms ARRAY<STRING>, body STRING, state STRING COMMENT 'DRAFT, PUBLISHED or REJECTED',
  page_type STRING, origin STRING COMMENT 'source_control, dreaming, agent or steward',
  source_path STRING, evidence ARRAY<STRING> COMMENT 'snippet source paths that support the page',
  concepts ARRAY<STRING>, valid_from DATE, valid_to DATE,
  created_by STRING, created_at TIMESTAMP, reviewed_by STRING, reviewed_at TIMESTAMP
) COMMENT 'Modeled knowledge: Pages. Drafts are only visible to their owner and stewards.';

-- Versioned procedural memory: a SKILL.md is never applied without review.
CREATE TABLE IF NOT EXISTS {{schema}}.skills (
  skill_id STRING, version INT, state STRING COMMENT 'DRAFT, APPROVED or REJECTED',
  title STRING, body STRING COMMENT 'SKILL.md', support_sessions ARRAY<STRING>, stats STRING,
  created_at TIMESTAMP, reviewed_by STRING, reviewed_at TIMESTAMP
) COMMENT 'Procedural memory: SKILL.md versions mined from agent sessions.';

-- Contract review findings, written by review_contract as the user (the app runs the engine in-process).
-- Read through review_findings_governed, never directly. review_id is contract_id@version, so a re-run keeps decisions.
CREATE TABLE IF NOT EXISTS {{schema}}.review_findings (
  review_id STRING, contract_id STRING, version STRING, matter_id STRING COMMENT 'the contract''s matter, from contract_versions',
  clause_id STRING, clause_type STRING, extracted STRING COMMENT 'JSON of typed values',
  position_met STRING, verdict STRING, severity STRING, rationale STRING, suggested_redline STRING,
  citations ARRAY<STRUCT<kind: STRING, id: STRING, path: STRING>>,
  created_by STRING, created_at TIMESTAMP
) COMMENT 'Contract review findings (README "Review output" shape) plus matter_id and who ran the review.';

CREATE TABLE IF NOT EXISTS {{schema}}.feedback (
  event_time TIMESTAMP, actor STRING, user_question STRING, search_query STRING,
  citations STRING, feedback STRING, outcome STRING
) COMMENT 'ontology_submit_feedback calls from any assistant.';
