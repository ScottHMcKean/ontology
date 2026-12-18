-- Stage 10 (bronze): land every source as-is, with no parsing beyond what the file format needs.
-- Ontology files are the bundle written by src/legal_ontology/bundle.py from ontology/legal.ttl.

-- Documents, playbooks, email and chat as whole text, with when each was ingested (learned time).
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

-- Agent sessions from any assistant: the input to dreaming (40) and skill mining (50).
CREATE OR REPLACE TABLE {{schema}}.sessions AS
SELECT session_id, user, assistant, matter_id, to_timestamp(started_at) AS started_at, events
FROM read_files('{{volume}}/sessions/', format => 'json', multiLine => true,
  schema => 'session_id STRING, user STRING, assistant STRING, matter_id STRING, started_at STRING, events ARRAY<STRUCT<ts: STRING, type: STRING, text: STRING, tool: STRING, ref: STRING, note: STRING, args: MAP<STRING, STRING>>>');

-- Ontology as code (bundle.py). Pages carry the playbook positions, client instructions and curated notes.
CREATE OR REPLACE TABLE {{schema}}.domains AS SELECT * FROM read_files('{{volume}}/ontology/domains.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.concepts AS SELECT * FROM read_files('{{volume}}/ontology/concepts.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.model AS SELECT * FROM read_files('{{volume}}/ontology/model.jsonl', format => 'json');
CREATE OR REPLACE TABLE {{schema}}.pages_source AS SELECT * FROM read_files('{{volume}}/ontology/pages.jsonl', format => 'json');

-- Clause classes: synonyms, criticality (CriticalClause subclass), concepts and attributes (key to type).
-- Parsed from text because the attribute keys differ per class, which schema inference cannot merge.
CREATE OR REPLACE TABLE {{schema}}.clause_ontology
COMMENT 'Clause classes from ontology/legal.ttl: rule terms (label and synonyms), critical flag, attributes (key to type).' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/clauses.jsonl', format => 'text'))
SELECT get_json_object(j, '$.clause_type') AS clause_type,
       get_json_object(j, '$.class') AS class,
       get_json_object(j, '$.label') AS label,
       get_json_object(j, '$.definition') AS definition,
       from_json(get_json_object(j, '$.synonyms'), 'array<string>') AS synonyms,
       get_json_object(j, '$.critical') = 'true' AS critical,
       from_json(get_json_object(j, '$.attributes'), 'map<string,string>') AS attributes,
       array_distinct(transform(concat(array(get_json_object(j, '$.label')),
         from_json(get_json_object(j, '$.synonyms'), 'array<string>')), x -> lower(trim(x)))) AS rule_terms
FROM raw;

-- Playbook positions, one row per position. tiers_json is the preferred, fallback and walk_away checks as JSON.
CREATE OR REPLACE TABLE {{schema}}.positions
COMMENT 'Playbook positions from the ontology. The position pages carry the same content for retrieval.' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/positions.jsonl', format => 'text'))
SELECT get_json_object(j, '$.position_id') AS position_id, get_json_object(j, '$.page_id') AS page_id,
       get_json_object(j, '$.clause_type') AS clause_type, get_json_object(j, '$.label') AS label,
       get_json_object(j, '$.rationale') AS rationale, get_json_object(j, '$.tiers') AS tiers_json
FROM raw;

-- Client instructions that override a position, with source and valid-from. checks_json is the check list.
CREATE OR REPLACE TABLE {{schema}}.instructions
COMMENT 'Client instructions from legal.ttl: override a position from valid_from; never relax the walk-away.' AS
WITH raw AS (SELECT value AS j FROM read_files('{{volume}}/ontology/instructions.jsonl', format => 'text'))
SELECT get_json_object(j, '$.instruction_id') AS instruction_id, get_json_object(j, '$.client') AS client,
       get_json_object(j, '$.label') AS label, get_json_object(j, '$.overrides') AS overrides,
       get_json_object(j, '$.clause_type') AS clause_type, get_json_object(j, '$.reason') AS reason,
       get_json_object(j, '$.source_path') AS source_path, to_date(get_json_object(j, '$.valid_from')) AS valid_from,
       get_json_object(j, '$.checks') AS checks_json
FROM raw;
