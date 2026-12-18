-- Stage 50 (procedural memory): session steps -> a SKILL.md DRAFT per workflow seen in at least 3 sessions.
-- A knowledge manager approves it in the app; approval assigns the version and writes the file to the volume.
CREATE OR REPLACE TABLE {{schema}}.session_steps AS
SELECT s.session_id, pos AS step_no, e.tool, e.note,
       CASE WHEN s.events[0].text ILIKE 'Review the counterparty%' THEN 'clause-review'
            WHEN s.events[0].text ILIKE 'Find our prior work%' THEN 'precedent-research' END AS workflow
FROM {{schema}}.sessions s
LATERAL VIEW posexplode(filter(s.events, e -> e.type = 'tool_call')) t AS pos, e;

-- Per workflow: each step, how many sessions take it, and where it usually sits.
CREATE OR REPLACE TABLE {{schema}}.skill_candidates AS
WITH totals AS (SELECT workflow, count(DISTINCT session_id) AS n FROM {{schema}}.session_steps
                WHERE workflow IS NOT NULL GROUP BY workflow),
steps AS (
  SELECT st.workflow, st.tool, first(st.note, true) AS note, count(DISTINCT st.session_id) AS with_step,
         percentile_approx(st.step_no, 0.5) AS median_pos, collect_set(st.session_id) AS support, first(t.n) AS n
  FROM {{schema}}.session_steps st JOIN totals t ON t.workflow = st.workflow
  GROUP BY st.workflow, st.tool
),
pattern AS (
  SELECT workflow, max(n) AS n, flatten(collect_list(support)) AS support,
         concat_ws('\n', transform(array_sort(collect_list(struct(median_pos AS pos, concat(
           '- step ', CAST(median_pos + 1 AS STRING), ': ', tool, ' (', coalesce(note, 'no note'), ') seen in ',
           CAST(with_step AS STRING), '/', CAST(n AS STRING), ' sessions') AS line))), x -> x.line)) AS lines
  FROM steps GROUP BY workflow
)
SELECT workflow, lines AS pattern, array_distinct(support) AS support, n,
  ai_query('{{llm}}', concat(
    'Write a SKILL.md for a law firm legal assistant from this observed workflow. ',
    'Start with a two-line header: "name: ', workflow, '" and "description: ..." then numbered steps. ',
    'Keep steps that most sessions follow. Where some sessions skipped a step (for example a conflicts check), ',
    'keep it and say why it matters. Under 250 words. Markdown only.\n\nOBSERVED (', CAST(n AS STRING), ' sessions):\n', lines),
    modelParameters => named_struct('max_tokens', 900)) AS skill_md
FROM pattern WHERE n >= 3;

-- Propose version 0 as a DRAFT. Approval in the app assigns the next version number.
MERGE INTO {{schema}}.skills t
USING {{schema}}.skill_candidates s ON t.skill_id = s.workflow AND t.state = 'DRAFT'
WHEN MATCHED THEN UPDATE SET body = s.skill_md, support_sessions = s.support, stats = s.pattern, created_at = current_timestamp()
WHEN NOT MATCHED THEN INSERT (skill_id, version, state, title, body, support_sessions, stats, created_at)
VALUES (s.workflow, 0, 'DRAFT', initcap(replace(s.workflow, '-', ' ')), s.skill_md, s.support, s.pattern, current_timestamp());

INSERT INTO {{schema}}.audit_log
SELECT current_timestamp(), current_user(), 'mine', 'skill', workflow, concat('from ', CAST(n AS STRING), ' sessions')
FROM {{schema}}.skill_candidates;
