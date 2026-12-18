-- Stage 2 (silver): parse raw sources into snippets with provenance.
-- A snippet is learned knowledge: never edited, replaced on each run, always traceable to its source.
CREATE OR REPLACE TABLE {{schema}}.snippets
COMMENT 'Learned knowledge with provenance: one snippet per source item.' AS
WITH parsed AS (
  SELECT
    r.rel_path,
    r.ingested_at,
    nullif(regexp_extract(r.rel_path, '(M-[0-9]{4}-[0-9]{3})', 1), '') AS matter_id,
    CASE split(r.rel_path, '/')[0]
      WHEN 'email' THEN 'Outlook' WHEN 'chat' THEN 'Teams' ELSE 'SharePoint' END AS source_system,
    split(r.rel_path, '/')[0] AS kind,
    CASE split(r.rel_path, '/')[0]
      WHEN 'email' THEN regexp_extract(r.content, 'Subject: ([^\\n]*)', 1)
      WHEN 'chat' THEN get_json_object(r.content, '$.channel')
      ELSE regexp_extract(r.content, '# ([^\\n]*)', 1) END AS title,
    CASE split(r.rel_path, '/')[0]
      WHEN 'chat' THEN concat_ws('\n', transform(
        from_json(get_json_object(r.content, '$.messages'), 'ARRAY<STRUCT<ts: STRING, `from`: STRING, text: STRING>>'),
        m -> concat(m.ts, ' ', m.`from`, ': ', m.text)))
      ELSE r.content END AS body
  FROM {{schema}}.raw_files r
)
SELECT
  substr(sha2(p.rel_path, 256), 1, 16) AS snippet_id,
  p.matter_id,
  coalesce(d.client, NULL) AS client,
  p.source_system,
  p.kind,
  coalesce(nullif(p.title, ''), d.title, p.rel_path) AS title,
  p.body,
  d.author,
  to_date(d.date) AS source_date,
  p.ingested_at AS learned_at,
  p.rel_path AS source_path
FROM parsed p
LEFT JOIN {{schema}}.documents_index d ON d.path = concat('data/', p.rel_path);

INSERT INTO {{schema}}.audit_log
SELECT current_timestamp(), current_user(), 'ingest', 'snippet', CAST(count(*) AS STRING), 'snippets rebuilt from raw_files'
FROM {{schema}}.snippets;
