-- Stage 55 (contracts, review): deterministic comparison of extracted clause facts with the playbook.
-- Positions are checked level by level (preferred, fallback, walk_away). A client posture overrides the fallback
-- from its valid_from date and never relaxes the walk-away. Precedents are executed versions in force at the
-- review's as_of date with a better position for the same clause_type. ai_query writes only rationale and
-- suggested_redline; it never changes position_met, verdict or severity.
-- Reads: 53 (clause_extractions, clause_facts, positions, client_posture, contract_versions, clause_taxonomy).
-- The review_* views are the audit trail of each step. Each is a permanent view so that every statement can read it.

-- Review requests. Seeded from eval/review_expected.json (as_of of each review).
CREATE OR REPLACE TABLE {{schema}}.review_requests
COMMENT 'Reviews to run: one contract version, as of a date. Seeded from eval/review_expected.json.' AS
SELECT * FROM VALUES
  ('rev-kestrel-orbis-msa-v1', 'kestrel-orbis-msa', 'v1', 'M-2026-001', DATE'2026-03-24'),
  ('rev-alder-vendor-services-agreement-v1', 'alder-vendor-services-agreement', 'v1', 'M-2026-007', DATE'2026-12-18')
AS t(review_id, contract_id, version, matter_id, as_of);

-- Playbook checks, one row per position level and check. Keys: _min, _max, _all_of, _any_of, _in, _not, or equality.
-- attribute is the taxonomy attribute the check reads. annual_increase_pct_max keeps its full name because the
-- taxonomy attribute has that name.
CREATE OR REPLACE TABLE {{schema}}.position_checks
COMMENT 'Playbook checks flattened: clause_type, level, check_key, attribute, op (eq, min, max, all_of, any_of, in, not), threshold.' AS
WITH flat AS (
  SELECT p.clause_type, p.level, p.page_id, k.check_key, k.threshold
  FROM {{schema}}.positions p
  LATERAL VIEW explode(p.params) k AS check_key, threshold
),
stripped AS (
  SELECT f.*,
    regexp_extract(check_key, '_(min|max|all_of|any_of|in|not)$', 1) AS suffix,
    regexp_replace(check_key, '_(min|max|all_of|any_of|in|not)$', '') AS stem
  FROM flat f
)
SELECT s.clause_type, s.level, s.check_key,
       CASE WHEN array_contains(map_keys(t.attributes), s.stem) THEN s.stem ELSE s.check_key END AS attribute,
       CASE WHEN s.suffix = '' THEN 'eq' ELSE s.suffix END AS op,
       s.threshold, s.page_id
FROM stripped s
LEFT JOIN {{schema}}.clause_taxonomy t ON t.clause_type = s.clause_type;

-- Subjects: every review, and every canonical clause evaluated firm-only as a precedent pool.
-- Reviews apply the client posture as of the review date. The pool does not.
CREATE OR REPLACE VIEW {{schema}}.review_subjects AS
SELECT r.review_id AS subject_id, 1 AS is_review, c.contract_id, c.version, c.clause_id, c.clause_type, c.client,
       c.matter_id, c.heading, c.text, r.as_of, true AS use_posture, r.review_id
FROM {{schema}}.review_requests r
JOIN {{schema}}.clause_extractions c ON c.contract_id = r.contract_id AND c.version = r.version
UNION ALL
SELECT concat('firm:', c.contract_id, '@', c.version), 0, c.contract_id, c.version, c.clause_id, c.clause_type, c.client,
       c.matter_id, c.heading, c.text, c.effective_date, false, NULL
FROM {{schema}}.clause_extractions c;

-- Posture overrides per subject and check key, only where valid on the subject's as_of date.
CREATE OR REPLACE VIEW {{schema}}.review_postures AS
SELECT s.subject_id, pp.check_key, pp.posture_thr, cp.source_path, cp.reason, cp.client AS posture_client
FROM {{schema}}.review_subjects s
JOIN {{schema}}.client_posture cp ON cp.client = s.client AND cp.clause_type = s.clause_type
LATERAL VIEW explode(cp.params) pp AS check_key, posture_thr
WHERE s.use_posture AND cp.valid_from <= s.as_of;

-- Facts per clause as a map (attribute to value text), and the vendor home state per version.
CREATE OR REPLACE VIEW {{schema}}.review_vals AS
SELECT contract_id, version, clause_id, map_from_entries(collect_list(named_struct('k', attribute, 'v', value_str))) AS m
FROM {{schema}}.clause_facts
GROUP BY contract_id, version, clause_id;

CREATE OR REPLACE VIEW {{schema}}.review_vendor AS
SELECT contract_id, version, value_str AS vendor_state FROM {{schema}}.clause_facts WHERE attribute = 'vendor_home_state';

-- Each subject times each check. A posture replaces the fallback threshold, clamped so it never relaxes the walk-away.
CREATE OR REPLACE VIEW {{schema}}.review_checks AS
SELECT s.subject_id, s.is_review, s.review_id, s.contract_id, s.version, s.clause_id, s.clause_type, s.matter_id,
       pc.level, pc.check_key, pc.attribute, pc.op, pc.page_id,
       CASE WHEN pc.level = 'fallback' AND po.posture_thr IS NOT NULL AND pc.op IN ('min', 'max') THEN
         CAST(CASE WHEN pc.op = 'min'
                   THEN greatest(try_cast(po.posture_thr AS DOUBLE), coalesce(try_cast(w.threshold AS DOUBLE), try_cast(po.posture_thr AS DOUBLE)))
                   ELSE least(try_cast(po.posture_thr AS DOUBLE), coalesce(try_cast(w.threshold AS DOUBLE), try_cast(po.posture_thr AS DOUBLE)))
              END AS STRING)
       ELSE pc.threshold END AS thr,
       try_element_at(v.m, pc.attribute) AS x,
       vd.vendor_state AS vs
FROM {{schema}}.review_subjects s
JOIN {{schema}}.position_checks pc ON pc.clause_type = s.clause_type
LEFT JOIN {{schema}}.review_postures po ON po.subject_id = s.subject_id AND po.check_key = pc.check_key
LEFT JOIN {{schema}}.position_checks w ON w.clause_type = pc.clause_type AND w.check_key = pc.check_key AND w.level = 'walk_away'
LEFT JOIN {{schema}}.review_vals v ON v.contract_id = s.contract_id AND v.version = s.version AND v.clause_id = s.clause_id
LEFT JOIN {{schema}}.review_vendor vd ON vd.contract_id = s.contract_id AND vd.version = s.version;

-- One row per check: passed or not. A null value fails the check and is counted.
CREATE OR REPLACE VIEW {{schema}}.review_eval AS
SELECT c.*,
  coalesce(CASE
    WHEN op = 'eq' THEN x IS NOT NULL AND lower(x) = lower(thr)
    WHEN op = 'min' THEN try_cast(x AS DOUBLE) >= try_cast(thr AS DOUBLE)
    WHEN op = 'max' THEN CASE WHEN try_cast(thr AS DOUBLE) IS NULL THEN x IS NOT NULL
                              ELSE try_cast(x AS DOUBLE) <= try_cast(thr AS DOUBLE) END
    WHEN op = 'all_of' THEN aggregate(from_json(thr, 'array<string>'), true, (acc, e) -> acc AND instr(lower(x), lower(e)) > 0)
    WHEN op = 'any_of' THEN exists(from_json(thr, 'array<string>'), e -> instr(lower(x), lower(e)) > 0)
    WHEN op = 'in' THEN exists(from_json(thr, 'array<string>'), e -> lower(e) = lower(x))
    WHEN op = 'not' THEN CASE WHEN thr = 'vendor home state' THEN x IS NOT NULL AND lower(x) <> lower(vs) ELSE x IS NOT NULL END
    ELSE false END, false) AS passed,
  x IS NULL AS is_null
FROM {{schema}}.review_checks c;

-- Level summary per subject and clause. A level is met when all its checks pass.
CREATE OR REPLACE VIEW {{schema}}.review_levels AS
SELECT subject_id, is_review, review_id, contract_id, version, clause_id, clause_type, matter_id, level,
       count(*) AS n, sum(CASE WHEN passed THEN 1 ELSE 0 END) AS n_pass,
       sum(CASE WHEN is_null THEN 1 ELSE 0 END) AS n_null,
       sum(CASE WHEN NOT passed AND NOT is_null AND op = 'eq' THEN 1 ELSE 0 END) AS n_boolfail
FROM {{schema}}.review_eval
GROUP BY subject_id, is_review, review_id, contract_id, version, clause_id, clause_type, matter_id, level;

-- Position reached. missing: a walk-away check is unanswered (null) or a required right is absent (boolean false).
-- n/a: the clause type has no playbook position.
CREATE OR REPLACE VIEW {{schema}}.review_positions AS
SELECT s.subject_id, s.is_review, s.review_id, s.contract_id, s.version, s.clause_id, s.clause_type, s.matter_id,
       s.heading, s.text, s.client, s.as_of, s.use_posture,
       CASE WHEN l.ok_p THEN 'preferred' WHEN l.ok_f THEN 'fallback' WHEN l.ok_w THEN 'walk_away'
            WHEN l.w_missing THEN 'missing' WHEN l.has_levels THEN 'below_walk_away' ELSE 'n/a' END AS position_met
FROM {{schema}}.review_subjects s
LEFT JOIN (
  SELECT subject_id, clause_id, version, contract_id,
         bool_or(level = 'preferred' AND n_pass = n) AS ok_p,
         bool_or(level = 'fallback' AND n_pass = n) AS ok_f,
         bool_or(level = 'walk_away' AND n_pass = n) AS ok_w,
         bool_or(level = 'walk_away' AND (n_null > 0 OR n_boolfail > 0)) AS w_missing,
         true AS has_levels
  FROM {{schema}}.review_levels GROUP BY subject_id, clause_id, version, contract_id
) l ON l.subject_id = s.subject_id AND l.clause_id = s.clause_id AND l.version = s.version AND l.contract_id = s.contract_id;

-- Rank: preferred 4, fallback 3, walk_away 2, below_walk_away 1, missing 0, n/a -1.
CREATE OR REPLACE VIEW {{schema}}.review_ranked AS
SELECT *, CASE position_met WHEN 'preferred' THEN 4 WHEN 'fallback' THEN 3 WHEN 'walk_away' THEN 2
                            WHEN 'below_walk_away' THEN 1 WHEN 'missing' THEN 0 ELSE -1 END AS rnk
FROM {{schema}}.review_positions;

-- Findings before the write-up: one per clause of a reviewed version.
CREATE OR REPLACE VIEW {{schema}}.review_fnd AS
SELECT f.subject_id AS subject, f.review_id, f.contract_id, f.version, f.clause_id, f.clause_type, f.matter_id,
       f.client, f.heading, f.text, f.as_of, f.position_met, f.rnk,
       CASE WHEN f.position_met IN ('preferred', 'fallback', 'n/a') THEN 'compliant' ELSE 'deviation' END AS verdict
FROM {{schema}}.review_ranked f
WHERE f.is_review = 1;

-- Citable precedents for each deviation: executed, in force on the review's as_of date (valid_from <= as_of and
-- not yet superseded), same clause_type, better position than the finding. Firm-only positions.
CREATE OR REPLACE VIEW {{schema}}.review_precedents AS
SELECT f.review_id, f.clause_id AS finding_clause, f.contract_id AS finding_contract, f.version AS finding_version,
       p.contract_id AS pc, p.version AS pv, p.clause_id AS pclause, cv.source_path AS psrc, p.position_met AS pmet
FROM {{schema}}.review_fnd f
JOIN {{schema}}.review_ranked p ON p.clause_type = f.clause_type AND p.is_review = 0 AND p.rnk > f.rnk
JOIN {{schema}}.contract_versions cv ON cv.contract_id = p.contract_id AND cv.version = p.version
JOIN {{schema}}.review_requests r ON r.review_id = f.review_id
WHERE f.verdict = 'deviation'
  AND cv.status = 'executed'
  AND cv.valid_from <= r.as_of
  AND (cv.valid_to IS NULL OR cv.valid_to > r.as_of)
  AND NOT (p.contract_id = f.contract_id AND p.version = f.version);

-- Assemble the findings in the framework.md schema.
-- citations: ARRAY<STRUCT<kind, id, path>>, kinds clause, position, client_posture, precedent.
CREATE OR REPLACE TABLE {{schema}}.review_findings
COMMENT 'Review findings in the framework.md schema. citations is ARRAY<STRUCT<kind, id, path>>. extracted is a JSON string. Matter-bounded through review_findings_governed.' AS
WITH base AS (
  SELECT f.review_id, f.contract_id, f.version, f.clause_id, f.clause_type, f.position_met, f.verdict,
         f.matter_id, f.client, f.heading, f.text, f.as_of,
         f.clause_type IN ('indemnity_cap', 'limitation_of_liability', 'liability_carve_outs', 'data_protection', 'audit_rights',
                           'price_changes', 'term_and_renewal', 'termination_for_convenience', 'governing_law', 'subcontracting') AS high_tier,
         EXISTS (SELECT 1 FROM {{schema}}.client_posture cp WHERE cp.client = f.client AND cp.clause_type = f.clause_type
                 AND cp.valid_from <= f.as_of) AS posture_applies
  FROM {{schema}}.review_fnd f
),
sev AS (
  -- Severity: compliant is low. A walk-away is medium, or high when a client posture applies to the clause
  -- (the posture raised the floor). Below walk-away or missing is high for high-tier clause types, else medium.
  SELECT *, CASE WHEN verdict = 'compliant' THEN 'low'
                 WHEN position_met = 'walk_away' THEN CASE WHEN posture_applies THEN 'high' ELSE 'medium' END
                 WHEN high_tier THEN 'high' ELSE 'medium' END AS severity
  FROM base
),
ext AS (
  SELECT b.review_id, b.clause_id, b.contract_id, b.version,
    concat('{', concat_ws(', ', transform(array_sort(map_keys(t.attributes)), a ->
      concat('"', a, '": ',
        CASE WHEN try_element_at(t.attributes, a) IN ('boolean', 'number') THEN coalesce(try_element_at(v.m, a), 'null')
             ELSE coalesce(regexp_replace(to_json(array(try_element_at(v.m, a))), '^\\[|\\]$', ''), 'null') END))), '}') AS extracted_json
  FROM sev b
  LEFT JOIN {{schema}}.clause_taxonomy t ON t.clause_type = b.clause_type
  LEFT JOIN {{schema}}.review_vals v ON v.contract_id = b.contract_id AND v.version = b.version AND v.clause_id = b.clause_id
),
prec_agg AS (
  SELECT review_id, finding_clause, finding_contract, finding_version,
         collect_list(named_struct('kind', 'precedent', 'id', concat(pc, '@', pv, '#', pclause), 'path', psrc)) AS prec_cites,
         concat_ws(', ', collect_list(concat(pc, '@', pv, '#', pclause))) AS prec_ids
  FROM {{schema}}.review_precedents
  GROUP BY review_id, finding_clause, finding_contract, finding_version
),
pos_txt AS (
  SELECT clause_type,
         max(CASE WHEN level = 'preferred' THEN text END) AS pref_text,
         max(CASE WHEN level = 'fallback' THEN text END) AS fb_text,
         max(CASE WHEN level = 'walk_away' THEN text END) AS wa_text,
         max(page_id) AS page_id
  FROM {{schema}}.positions GROUP BY clause_type
),
post_txt AS (
  SELECT client, clause_type, first(reason) AS reason, first(source_path) AS source_path
  FROM {{schema}}.client_posture GROUP BY client, clause_type
),
draft AS (
  SELECT s.review_id, s.clause_id, s.contract_id, s.version, s.clause_type, s.position_met, s.verdict, s.severity,
         s.heading, s.text, s.client, s.as_of, s.posture_applies, s.matter_id,
         e.extracted_json,
         pt.pref_text, pt.fb_text, pt.wa_text, pt.page_id,
         pst.reason AS posture_reason, pst.source_path AS posture_source,
         concat_ws('', 'Playbook positions. Preferred: ', coalesce(pt.pref_text, 'none'), ' Fallback: ', coalesce(pt.fb_text, 'none'),
                   ' Walk-away: ', coalesce(pt.wa_text, 'none')) AS positions_text,
         coalesce(pa.prec_ids, '') AS prec_ids,
         coalesce(pa.prec_cites, CAST(array() AS ARRAY<STRUCT<kind: STRING, id: STRING, path: STRING>>)) AS prec_cites
  FROM sev s
  LEFT JOIN ext e ON e.review_id = s.review_id AND e.clause_id = s.clause_id AND e.contract_id = s.contract_id AND e.version = s.version
  LEFT JOIN pos_txt pt ON pt.clause_type = s.clause_type
  LEFT JOIN post_txt pst ON pst.client = s.client AND pst.clause_type = s.clause_type AND s.posture_applies
  LEFT JOIN prec_agg pa ON pa.review_id = s.review_id AND pa.finding_clause = s.clause_id
                       AND pa.finding_contract = s.contract_id AND pa.finding_version = s.version
),
llm_out AS (
  SELECT n.review_id, n.clause_id, n.contract_id, n.version,
    ai_query('{{llm}}', concat(
        'You are drafting review notes for a customer-side lawyer. The facts below were computed by rules. Do not change them. ',
        'Return only JSON with keys rationale (two sentences) and suggested_redline (replacement clause text for the customer, one paragraph). ',
        'Clause ', n.clause_id, ' (', n.heading, '), type ', n.clause_type, '. Position reached: ', n.position_met, '. ',
        n.positions_text, ' ',
        CASE WHEN n.posture_applies THEN concat('Client posture: ', coalesce(n.posture_reason, ''), ' ') ELSE '' END,
        'Extracted values: ', n.extracted_json, '. ',
        CASE WHEN n.prec_ids <> '' THEN concat(CAST(size(split(n.prec_ids, ', ')) AS STRING),
          ' executed firm precedents support a better position. Refer to them only as executed firm precedents. ') ELSE '' END,
        'Never name any client, counterparty or contract other than the clause under review. ',
        'Clause text: ', substring(n.text, 1, 1200)),
        failOnError => false, modelParameters => named_struct('max_tokens', CAST(1500 AS INT))).result AS llm_raw
  FROM (SELECT * FROM draft WHERE verdict = 'deviation') n
),
llm AS (
  SELECT d.*, o.llm_raw
  FROM draft d
  LEFT JOIN llm_out o ON o.review_id = d.review_id AND o.clause_id = d.clause_id AND o.contract_id = d.contract_id AND o.version = d.version
)
SELECT l.review_id,
       l.contract_id,
       l.version,
       l.clause_id,
       l.clause_type,
       l.extracted_json AS extracted,
       l.position_met,
       l.verdict,
       l.severity,
       CASE WHEN l.verdict = 'compliant' AND l.position_met = 'n/a' THEN 'No playbook position covers this clause type. Not a deviation.'
            WHEN l.verdict = 'compliant' THEN concat('Meets the ', l.position_met, ' position. No redline needed.')
            ELSE coalesce(from_json(regexp_extract(l.llm_raw, '(?s)\\{.*\\}', 0), 'struct<rationale:string,suggested_redline:string>').rationale,
                          concat('Reached ', l.position_met, ' on ', l.clause_type, '. Review against the playbook.'))
       END AS rationale,
       CASE WHEN l.verdict = 'deviation' THEN
         from_json(regexp_extract(l.llm_raw, '(?s)\\{.*\\}', 0), 'struct<rationale:string,suggested_redline:string>').suggested_redline
       END AS suggested_redline,
       filter(concat(
         array(named_struct('kind', 'clause', 'id', concat(l.contract_id, '@', l.version, '#', l.clause_id),
                            'path', cv.source_path)),
         array(CASE WHEN l.page_id IS NOT NULL THEN named_struct('kind', 'position', 'id', l.page_id,
                                                  'path', concat('ontology/pages/', replace(l.page_id, 'page-', ''), '.md')) END),
         array(CASE WHEN l.posture_applies THEN named_struct('kind', 'client_posture',
                                               'id', concat('client_posture:', l.client, ':', l.clause_type),
                                               'path', l.posture_source) END),
         l.prec_cites), x -> x IS NOT NULL) AS citations
FROM llm l
LEFT JOIN {{schema}}.contract_versions cv ON cv.contract_id = l.contract_id AND cv.version = l.version;
