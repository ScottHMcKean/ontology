-- Stage 1 (bronze): land everything as-is from the volume. No parsing yet.
CREATE OR REPLACE TABLE {{schema}}.raw_files
COMMENT 'Every raw source file, whole-text, with when it was ingested (learned time).' AS
SELECT
  regexp_extract(_metadata.file_path, '/raw/(.*)$', 1) AS rel_path,
  value AS content,
  _metadata.file_modification_time AS ingested_at
FROM read_files('{{volume}}/', format => 'text', wholeText => true, recursiveFileLookup => true)
WHERE _metadata.file_path RLIKE '/(documents|email|chat|playbooks)/';

CREATE OR REPLACE TABLE {{schema}}.people AS SELECT * FROM read_files('{{volume}}/people.csv', format => 'csv', header => true);
CREATE OR REPLACE TABLE {{schema}}.clients AS SELECT * FROM read_files('{{volume}}/clients.csv', format => 'csv', header => true);
CREATE OR REPLACE TABLE {{schema}}.matters AS SELECT * FROM read_files('{{volume}}/matters.csv', format => 'csv', header => true);
CREATE OR REPLACE TABLE {{schema}}.matter_team AS SELECT * FROM read_files('{{volume}}/matter_team.csv', format => 'csv', header => true);
CREATE OR REPLACE TABLE {{schema}}.ethical_walls AS SELECT * FROM read_files('{{volume}}/ethical_walls.csv', format => 'csv', header => true);
CREATE OR REPLACE TABLE {{schema}}.documents_index AS SELECT * FROM read_files('{{volume}}/documents_index.csv', format => 'csv', header => true);

-- Bi-temporal facts: valid_from/valid_to = when it was true; learned_at = when the firm recorded it.
CREATE OR REPLACE TABLE {{schema}}.facts
COMMENT 'Bi-temporal facts. Query as of a valid date, as of a learned date, or both.' AS
SELECT fact_id, matter_id, subject, attribute, value, status,
       try_to_date(CAST(valid_from AS STRING)) AS valid_from, try_to_date(nullif(CAST(valid_to AS STRING), '')) AS valid_to,
       try_to_timestamp(CAST(learned_at AS STRING)) AS learned_at, source_path, nullif(CAST(supersedes AS STRING), '') AS supersedes
FROM read_files('{{volume}}/facts.csv', format => 'csv', header => true);

-- Agent sessions from any assistant: the input to dreaming and skill mining.
CREATE OR REPLACE TABLE {{schema}}.sessions AS
SELECT session_id, user, assistant, matter_id, to_timestamp(started_at) AS started_at, events
FROM read_files('{{volume}}/sessions/', format => 'json', multiLine => true,
  schema => 'session_id STRING, user STRING, assistant STRING, matter_id STRING, started_at STRING, events ARRAY<STRUCT<ts: STRING, type: STRING, text: STRING, tool: STRING, ref: STRING, note: STRING, args: MAP<STRING, STRING>>>');

-- Ontology as code, flattened by src/legal_ontology/bundle.py.
CREATE OR REPLACE TABLE {{schema}}.domains AS SELECT * FROM read_files('{{volume}}/ontology/domains.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.concepts AS SELECT * FROM read_files('{{volume}}/ontology/concepts.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.model AS SELECT * FROM read_files('{{volume}}/ontology/model.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.pages_source AS SELECT * FROM read_files('{{volume}}/ontology/pages.jsonl', format => 'json');
