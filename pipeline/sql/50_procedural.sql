-- Stage 5 (procedural memory): observe workflows -> find patterns -> recommend a SKILL.md.
-- A knowledge manager approves it in the app; only then does it become a versioned skill.
CREATE OR REPLACE TABLE {{schema}}.session_steps AS
SELECT s.session_id, s.user, s.assistant, s.matter_id, pos AS step_no, e.tool, e.note,
       s.events[0].text AS task
FROM {{schema}}.sessions s
LATERAL VIEW posexplode(filter(s.events, e -> e.type = 'tool_call')) t AS pos, e;

-- The observed pattern for clause review: how often each step occurs and where.
CREATE OR REPLACE TABLE {{schema}}.workflow_patterns
COMMENT 'Step frequency and typical position per workflow, mined from sessions.' AS
WITH wf AS (
  SELECT *, CASE WHEN task ILIKE 'Review the counterparty%' THEN 'clause-review'
                 WHEN task ILIKE 'Find our prior work%' THEN 'precedent-research' END AS workflow
  FROM {{schema}}.session_steps
),
totals AS (SELECT workflow, count(DISTINCT session_id) AS sessions_total FROM wf GROUP BY workflow)
SELECT wf.workflow, tool, first(note, true) AS note,
       count(DISTINCT session_id) AS sessions_with_step,
       first(t.sessions_total) AS sessions_total,
       percentile_approx(step_no, 0.5) AS median_position,
       collect_set(session_id) AS support
FROM wf JOIN totals t ON t.workflow = wf.workflow
WHERE wf.workflow IS NOT NULL
GROUP BY wf.workflow, tool;

CREATE OR REPLACE TABLE {{schema}}.skill_candidates AS
WITH p AS (
  SELECT workflow,
         concat_ws('\n', transform(array_sort(collect_list(struct(median_position AS pos, concat(
           '- step ', CAST(median_position + 1 AS STRING), ': ', tool, ' (', coalesce(note, 'no note'), ') seen in ',
           CAST(sessions_with_step AS STRING), '/', CAST(sessions_total AS STRING), ' sessions') AS line))), x -> x.line)) AS pattern,
         flatten(collect_list(support)) AS support,
         max(sessions_total) AS n
  FROM {{schema}}.workflow_patterns
  GROUP BY workflow
)
SELECT workflow, pattern, array_distinct(support) AS support, n,
  ai_query('{{llm}}', concat(
    'Write a SKILL.md for a law firm legal assistant from this observed workflow. ',
    'Start with a two-line header: "name: ', workflow, '" and "description: ..." then numbered steps. ',
    'Keep steps that most sessions follow. Where some sessions skipped a step (for example a conflicts check), ',
    'keep it and say why it matters. Under 250 words. Markdown only.\n\nOBSERVED (', CAST(n AS STRING), ' sessions):\n', pattern),
    modelParameters => named_struct('max_tokens', 900)) AS skill_md
FROM p WHERE n >= 3;

-- Propose version 0 as a DRAFT. Approval in the app assigns the next version number.
MERGE INTO {{schema}}.skills t
USING {{schema}}.skill_candidates s ON t.skill_id = s.workflow AND t.state = 'DRAFT'
WHEN MATCHED THEN UPDATE SET body = s.skill_md, support_sessions = s.support, stats = s.pattern, created_at = current_timestamp()
WHEN NOT MATCHED THEN INSERT (skill_id, version, state, title, body, support_sessions, stats, created_at)
VALUES (s.workflow, 0, 'DRAFT', initcap(replace(s.workflow, '-', ' ')), s.skill_md, s.support, s.pattern, current_timestamp());

INSERT INTO {{schema}}.audit_log
SELECT current_timestamp(), current_user(), 'mine', 'skill', workflow, concat('from ', CAST(n AS STRING), ' sessions')
FROM {{schema}}.skill_candidates;
