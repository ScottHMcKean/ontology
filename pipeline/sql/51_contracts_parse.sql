-- Stage 51 (contracts, parse): every contract version, as DOCX and as PDF, parsed by ai_parse_document
-- from the raw volume, then split into numbered clauses. Metadata comes from the contracts bundle.
-- Requires DBR 17.3+ or serverless. Run once per corpus change; 53 and 55 read these tables.

CREATE OR REPLACE TABLE {{schema}}.contract_documents
COMMENT 'Contract versions parsed with ai_parse_document: one row per version and format (docx, pdf). parsed is the raw VARIANT output.' AS
WITH meta AS (
  SELECT * FROM read_files('{{volume}}/ontology/contracts.jsonl', format => 'json')
),
docs AS (
  SELECT contract_id, version, matter_id, client, counterparty, title, paper, status, effective_date, supersedes,
         'docx' AS format, regexp_replace(docx, '^data/contracts/', '') AS rel FROM meta
  UNION ALL
  SELECT contract_id, version, matter_id, client, counterparty, title, paper, status, effective_date, supersedes,
         'pdf' AS format, regexp_replace(pdf, '^data/contracts/', '') AS rel FROM meta
),
files AS (
  SELECT regexp_replace(_metadata.file_path, '^.*/contracts/', '') AS rel, content
  FROM read_files('{{volume}}/contracts/', format => 'binaryFile', recursiveFileLookup => true)
)
SELECT d.contract_id, d.version, d.format, d.matter_id, d.client, d.counterparty, d.title, d.paper, d.status,
       to_date(d.effective_date) AS effective_date,
       nullif(d.supersedes, '') AS supersedes,
       d.rel AS volume_path,
       ai_parse_document(f.content) AS parsed,
       current_timestamp() AS ingested_at
FROM docs d
JOIN files f ON f.rel = d.rel;

-- One row per parsed element, in reading order. Pages are 1-based.
CREATE OR REPLACE TABLE {{schema}}.contract_elements
COMMENT 'Flattened ai_parse_document elements (type, content, page), in reading order.' AS
SELECT d.contract_id, d.version, d.format, x.pos,
       variant_get(el, '$.type', 'STRING') AS type,
       variant_get(el, '$.content', 'STRING') AS content,
       variant_get(el, '$.bbox[0].page_id', 'INT') + 1 AS page
FROM {{schema}}.contract_documents d
LATERAL VIEW posexplode(variant_get(d.parsed, '$.document.elements', 'ARRAY<VARIANT>')) x AS pos, el;

-- Clauses: a numbered section header starts a clause; its body is every following element until the next
-- numbered header. Parent headings with no body of their own (for example "3" above "3.1") produce no clause.
-- Headings take the printed number, so clause_id is the section number as printed (framework.md).
CREATE OR REPLACE TABLE {{schema}}.clauses
COMMENT 'Numbered clauses per contract version and format. clause_id is the printed section number. Derived from contract_elements.' AS
WITH tagged AS (
  SELECT e.*,
    CASE WHEN type = 'section_header' AND content RLIKE '^[0-9]+(\\.[0-9]+)?\\.?\\s+\\S'
         THEN regexp_extract(content, '^([0-9]+(\\.[0-9]+)?)\\.?\\s', 1) END AS hdr_id
  FROM {{schema}}.contract_elements e
),
scoped AS (
  SELECT t.*, last(hdr_id, true) OVER (PARTITION BY contract_id, version, format ORDER BY pos
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS sec
  FROM tagged t
),
hdr AS (
  SELECT contract_id, version, format, hdr_id AS clause_id,
         trim(regexp_replace(content, '^[0-9]+(\\.[0-9]+)?\\.?\\s+', '')) AS heading, page
  FROM scoped WHERE hdr_id IS NOT NULL
),
body AS (
  SELECT contract_id, version, format, sec AS clause_id,
         concat_ws('\n', transform(array_sort(collect_list(named_struct('p', pos, 'c', content))), x -> x.c)) AS text
  FROM scoped WHERE sec IS NOT NULL AND hdr_id IS NULL AND content IS NOT NULL
  GROUP BY contract_id, version, format, sec
)
SELECT d.contract_id, d.version, d.format, d.matter_id, d.client, d.status, d.effective_date,
       h.clause_id, h.heading, b.text, h.page
FROM hdr h
JOIN body b ON b.contract_id = h.contract_id AND b.version = h.version AND b.format = h.format AND b.clause_id = h.clause_id
JOIN {{schema}}.contract_documents d ON d.contract_id = h.contract_id AND d.version = h.version AND d.format = h.format;
