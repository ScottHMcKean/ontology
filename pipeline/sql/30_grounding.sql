-- Stage 30 (grounding): link snippets to canonical concepts from concepts.jsonl (SKOS in legal.ttl).
-- "12(b)(2)" and "motion to dismiss for lack of personal jurisdiction" resolve to the same concept.
-- A rule-based matcher on labels and altLabels: a placeholder for the firm's own grounding model.
CREATE OR REPLACE TABLE {{schema}}.concept_terms AS
SELECT concept_id, label, term
FROM {{schema}}.concepts
LATERAL VIEW explode(array_union(array(label), synonyms)) t AS term;

CREATE OR REPLACE TABLE {{schema}}.snippet_concepts
COMMENT 'Which canonical concepts each snippet mentions, and the surface term that matched.' AS
SELECT DISTINCT s.snippet_id, c.concept_id, c.label, c.term
FROM {{schema}}.snippets s
JOIN {{schema}}.concept_terms c
  ON s.body RLIKE concat('(?i)(^|[^A-Za-z0-9])\\Q', c.term, '\\E($|[^A-Za-z0-9])');
