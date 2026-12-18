"""Data access for the app. Two identities, on purpose:

- The user (on-behalf-of token): every read goes through a governed view (knowledge, facts_governed,
  clauses_governed, review_findings_governed, my_memory), so matter bounds, ethical walls and draft privacy are
  enforced by Unity Catalog for the person asking. Every write runs as the user, so audit_log has the real actor.
- The app service principal: queries the Vector Search index for recall and triggers syncs. Hits are ids only,
  and each one is re-read through the governed view as the user.
"""
import io
import json
import os
import time
import uuid

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem, StatementState

SCHEMA = os.environ.get("ONTOLOGY_SCHEMA", "shm_shed.legal_ontology")
INDEX = f"{SCHEMA}.knowledge_index"
WAREHOUSE = os.environ.get("DATABRICKS_WAREHOUSE_ID", "")
VOLUME = "/Volumes/" + SCHEMA.replace(".", "/") + "/raw"

_sp = None


def sp():
    global _sp
    if _sp is None:
        _sp = WorkspaceClient()
    return _sp


def user_client(token):
    if not token:  # local dev: fall back to your CLI profile
        return WorkspaceClient(profile=os.environ.get("DATABRICKS_CONFIG_PROFILE", "shm-shed"))
    return WorkspaceClient(host=sp().config.host, token=token, auth_type="pat")


def sql(w, statement, **params):
    plist = [StatementParameterListItem(name=k, value=None if v is None else str(v)) for k, v in params.items()]
    r = w.statement_execution.execute_statement(statement=statement, warehouse_id=WAREHOUSE,
                                                parameters=plist, wait_timeout="30s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(0.5)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(r.status.error.message if r.status.error else str(r.status.state))
    if not r.manifest or not r.manifest.schema or not r.manifest.schema.columns:
        return []
    cols = [c.name for c in r.manifest.schema.columns]
    return [dict(zip(cols, row)) for row in (r.result.data_array or [])] if r.result else []


def whoami(w):
    rows = sql(w, f"""SELECT current_user() AS user,
        (SELECT first(role) FROM {SCHEMA}.access_map WHERE lower(user_email) = lower(current_user())) AS role,
        (SELECT first(p.name) FROM {SCHEMA}.access_map a JOIN {SCHEMA}.people p ON p.person_id = a.persona_id
          WHERE lower(a.user_email) = lower(current_user())) AS persona,
        (SELECT concat_ws(', ', array_sort(collect_list(matter_id))) FROM {SCHEMA}.my_matters) AS matters""")
    return rows[0] if rows else {}


def audit(w, action, kind, oid, detail=""):
    sql(w, f"INSERT INTO {SCHEMA}.audit_log VALUES (current_timestamp(), current_user(), :a, :k, :o, :d)",
        a=action, k=kind, o=oid, d=detail[:2000])


COLS = ("id, kind, title, description, domain_id, matter_id, state, valid_from, valid_to, learned_at, source_path, "
        "concepts, page_type, synonyms")


def search(w, query, n=10, as_of=None, kinds=None):
    """Vector Search for recall (as the app), then Unity Catalog for authorization (as the user)."""
    vs = sp().vector_search_indexes.query_index(
        index_name=INDEX, columns=["id"], query_text=query, query_type="HYBRID", num_results=max(100, n * 10))
    ranked = [row[0] for row in (vs.result.data_array or [])]
    if not ranked:
        return [], 0
    params = {f"i{i}": x for i, x in enumerate(ranked)}
    where = f"id IN ({', '.join(':' + k for k in params)})"
    if as_of:
        where += " AND (valid_from IS NULL OR valid_from <= :as_of) AND (valid_to IS NULL OR valid_to > :as_of)"
        params["as_of"] = as_of
    if kinds:
        where += f" AND kind IN ({', '.join(':k' + str(i) for i in range(len(kinds)))})"
        params.update({f"k{i}": k for i, k in enumerate(kinds)})
    rows = {r["id"]: r for r in sql(w, f"SELECT {COLS}, substr(body, 1, 4000) AS body FROM {SCHEMA}.knowledge WHERE {where}", **params)}
    hits = [rows[i] for i in ranked if i in rows]
    for rank, h in enumerate(hits, 1):
        h["rank"] = rank
    return hits[:n], len(ranked) - len(rows)  # second value: candidates the caller may not see


def get(w, oid):
    rows = sql(w, f"SELECT {COLS}, body, evidence, owner FROM {SCHEMA}.knowledge WHERE id = :id", id=oid)
    return rows[0] if rows else None


def by_source(w, path):
    rows = sql(w, f"SELECT id FROM {SCHEMA}.knowledge WHERE kind = 'snippet' AND (source_path = :p OR concat('data/', source_path) = :p)", p=path)
    return rows[0]["id"] if rows else None


def facts(w, matter_id, valid_on=None, known_on=None):
    q = f"SELECT * FROM {SCHEMA}.facts_governed WHERE matter_id = :m"
    p = {"m": matter_id}
    if valid_on:
        q += " AND valid_from <= :v AND (valid_to IS NULL OR valid_to > :v)"
        p["v"] = valid_on
    if known_on:
        q += " AND learned_at <= CAST(:k AS TIMESTAMP) + INTERVAL 1 DAY"
        p["k"] = known_on
    return sql(w, q + " ORDER BY attribute, valid_from", **p)


def create_draft(w, title, content, domain_id, description="", synonyms=None, evidence=None, origin="agent"):
    pid = f"draft-{uuid.uuid4().hex[:12]}"
    m = sql(w, f"SELECT matter_id FROM {SCHEMA}.domains WHERE domain_id = :d", d=domain_id)
    if not m:
        raise ValueError(f"unknown domain {domain_id}")
    syn = "array(" + ", ".join(f":s{i}" for i in range(len(synonyms or []))) + ")"
    ev = "array(" + ", ".join(f":e{i}" for i in range(len(evidence or []))) + ")"
    params = {"id": pid, "d": domain_id, "m": m[0]["matter_id"], "t": title, "ds": description, "b": content, "o": origin}
    params.update({f"s{i}": s for i, s in enumerate(synonyms or [])})
    params.update({f"e{i}": e for i, e in enumerate(evidence or [])})
    sql(w, f"""INSERT INTO {SCHEMA}.pages (page_id, domain_id, matter_id, title, description, synonyms, body, state,
        page_type, origin, evidence, created_by, created_at)
        VALUES (:id, :d, :m, :t, :ds, {syn}, :b, 'DRAFT', 'DEFAULT', :o, {ev}, current_user(), current_timestamp())""", **params)
    refresh_row(w, pid)
    audit(w, "create_draft", "page", pid, title)
    return {"name": f"pages/{pid}", "display_name": title, "state": "DRAFT", "domain": f"domains/{domain_id}"}


def refresh_row(w, pid):
    """Upsert one page into knowledge_all and sync the index, instead of rebuilding everything."""
    sql(w, f"""MERGE INTO {SCHEMA}.knowledge_all t USING (
        SELECT page_id AS id, 'page' AS kind, title, description, body, domain_id, matter_id, state, created_by AS owner,
               valid_from, valid_to, coalesce(reviewed_at, created_at) AS learned_at, source_path, evidence, concepts,
               concat_ws('\\n', title, concat_ws(', ', synonyms), description, concat_ws(', ', concepts), body) AS search_text
        FROM {SCHEMA}.pages WHERE page_id = :id) s ON t.id = s.id
        WHEN MATCHED AND s.state = 'REJECTED' THEN DELETE
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED AND s.state <> 'REJECTED' THEN INSERT *""", id=pid)
    try:
        sp().vector_search_indexes.sync_index(INDEX)
    except Exception:  # a sync already running picks the change up next time
        pass


def drafts(w):
    pages = sql(w, f"""SELECT k.id, k.title, k.description, k.matter_id, k.owner, k.learned_at, p.origin
        FROM {SCHEMA}.knowledge k JOIN {SCHEMA}.pages p ON p.page_id = k.id
        WHERE k.state = 'DRAFT' ORDER BY k.learned_at DESC""")
    skills = sql(w, f"""SELECT skill_id, version, title, body, size(support_sessions) AS sessions, stats, created_at
        FROM {SCHEMA}.skills WHERE state = 'DRAFT' ORDER BY skill_id""")
    return pages, skills


def is_steward(w):
    r = sql(w, f"SELECT count(*) AS n FROM {SCHEMA}.access_map WHERE lower(user_email) = lower(current_user()) AND role = 'steward'")
    return bool(r and int(r[0]["n"]))


def review_page(w, pid, approve):
    if not is_steward(w):
        raise PermissionError("only stewards can review")
    state = "PUBLISHED" if approve else "REJECTED"
    sql(w, f"""UPDATE {SCHEMA}.pages SET state = :s, reviewed_by = current_user(), reviewed_at = current_timestamp()
        WHERE page_id = :id AND state = 'DRAFT'""", s=state, id=pid)
    refresh_row(w, pid)
    audit(w, "approve" if approve else "reject", "page", pid)


def review_skill(w, skill_id, approve):
    if not is_steward(w):
        raise PermissionError("only stewards can review")
    if not approve:
        sql(w, f"UPDATE {SCHEMA}.skills SET state = 'REJECTED', reviewed_by = current_user(), reviewed_at = current_timestamp() WHERE skill_id = :id AND state = 'DRAFT'", id=skill_id)
        audit(w, "reject", "skill", skill_id)
        return None
    nxt = sql(w, f"SELECT coalesce(max(version), 0) + 1 AS v FROM {SCHEMA}.skills WHERE skill_id = :id AND state = 'APPROVED'", id=skill_id)[0]["v"]
    sql(w, f"""UPDATE {SCHEMA}.skills SET state = 'APPROVED', version = CAST(:v AS INT), reviewed_by = current_user(),
        reviewed_at = current_timestamp() WHERE skill_id = :id AND state = 'DRAFT'""", v=nxt, id=skill_id)
    body = sql(w, f"SELECT body FROM {SCHEMA}.skills WHERE skill_id = :id AND version = CAST(:v AS INT)", id=skill_id, v=nxt)[0]["body"]
    path = f"{VOLUME}/skills/{skill_id}/v{nxt}/SKILL.md"
    w.files.upload(path, io.BytesIO(body.encode()), overwrite=True)
    sql(w, f"""MERGE INTO {SCHEMA}.knowledge_all t USING (
        SELECT concat('skill-', skill_id, '-v', CAST(version AS STRING)) AS id, 'skill' AS kind,
               concat(title, ' (v', CAST(version AS STRING), ')') AS title,
               concat('Approved workflow from ', CAST(size(support_sessions) AS STRING), ' sessions') AS description,
               body, 'firm' AS domain_id, CAST(NULL AS STRING) AS matter_id, 'PUBLISHED' AS state, CAST(NULL AS STRING) AS owner,
               CAST(NULL AS DATE) AS valid_from, CAST(NULL AS DATE) AS valid_to, reviewed_at AS learned_at, :path AS source_path,
               support_sessions AS evidence, CAST(NULL AS ARRAY<STRING>) AS concepts, concat_ws('\\n', title, body) AS search_text
        FROM {SCHEMA}.skills WHERE skill_id = :id AND version = CAST(:v AS INT)) s ON t.id = s.id
        WHEN NOT MATCHED THEN INSERT *""", id=skill_id, v=nxt, path=path)
    try:
        sp().vector_search_indexes.sync_index(INDEX)
    except Exception:
        pass
    audit(w, "approve", "skill", f"{skill_id}@v{nxt}", path)
    return path


def feedback(w, args):
    sql(w, f"INSERT INTO {SCHEMA}.feedback VALUES (current_timestamp(), current_user(), :q, :s, :c, :f, :o)",
        q=args.get("user_question", ""), s=args.get("search_query", ""), c=json.dumps(args.get("citations", [])),
        f=json.dumps(args.get("feedback", [])), o=args.get("outcome", ""))


def domains_tree(w):
    return sql(w, f"""SELECT d.domain_id, d.parent_id, d.level, d.label, d.matter_id,
        (d.matter_id IS NULL OR d.matter_id IN (SELECT matter_id FROM {SCHEMA}.my_matters)) AS visible
        FROM {SCHEMA}.domains d ORDER BY d.tag""")


def ontology(w):
    """Clause classes (with synonyms, critical flag, parent) and playbook positions, for the Ontology page."""
    classes = sql(w, f"""SELECT m.id, m.label, m.definition, m.parent, m.synonyms, coalesce(t.critical, false) AS critical,
        t.attributes FROM {SCHEMA}.model m LEFT JOIN {SCHEMA}.clause_ontology t ON t.class = m.id
        WHERE m.kind = 'CLASS' ORDER BY m.label""")
    for c in classes:
        c["synonyms"] = arr(c["synonyms"])
        c["attributes"] = json.loads(c["attributes"]) if c["attributes"] else {}
    positions = sql(w, f"SELECT position_id, page_id, label, clause_type, rationale FROM {SCHEMA}.positions ORDER BY clause_type")
    return classes, positions


# ---------------------------------------------------------------- contract review

def clauses(w, contract_id, version):
    """Clauses of one contract version, read as the user through clauses_governed."""
    return sql(w, f"""SELECT contract_id, version, matter_id, client, clause_id, clause_type, heading, text, page, status,
        effective_date, valid_from, valid_to, extracted, source_path FROM {SCHEMA}.clauses_governed
        WHERE contract_id = :c AND version = :v ORDER BY clause_id""", c=contract_id, v=version)


def arr(v):
    """Arrays come back from the statement API as JSON text."""
    return json.loads(v) if isinstance(v, str) and v.startswith("[") else (v or [])


def review_findings(w, contract_id=None, version=None):
    """Findings from review_findings_governed, with the caller's latest decision per finding."""
    rows = sql(w, f"""SELECT f.*, d.decision, d.comment AS decision_comment, d.decided_by, d.decided_at
        FROM {SCHEMA}.review_findings_governed f
        LEFT JOIN (SELECT review_id, clause_id, max_by(decision, decided_at) AS decision,
                          max_by(comment, decided_at) AS comment, max_by(decided_by, decided_at) AS decided_by,
                          max(decided_at) AS decided_at
                   FROM {SCHEMA}.review_decisions GROUP BY review_id, clause_id) d
          ON d.review_id = f.review_id AND d.clause_id = f.clause_id
        WHERE (:c IS NULL OR f.contract_id = :c) AND (:v IS NULL OR f.version = :v)
        ORDER BY f.contract_id, f.version, f.clause_id""", c=contract_id, v=version)
    for r in rows:
        r["citations"] = arr(r.get("citations"))
    return rows


def save_findings(w, contract_id, version, rows):
    """Replace one review's findings. Runs as the user: review_findings is written with their identity."""
    sql(w, f"DELETE FROM {SCHEMA}.review_findings WHERE contract_id = :c AND version = :v", c=contract_id, v=version)
    if not rows:
        return
    sql(w, f"""INSERT INTO {SCHEMA}.review_findings
        SELECT r.review_id, r.contract_id, r.version, r.matter_id, r.clause_id, r.clause_type, r.extracted,
               r.position_met, r.verdict, r.severity, r.rationale, r.suggested_redline, r.citations,
               current_user(), current_timestamp()
        FROM (SELECT explode(from_json(:rows, 'ARRAY<STRUCT<review_id: STRING, contract_id: STRING, version: STRING,
              matter_id: STRING, clause_id: STRING, clause_type: STRING, extracted: STRING, position_met: STRING,
              verdict: STRING, severity: STRING, rationale: STRING, suggested_redline: STRING,
              citations: ARRAY<STRUCT<kind: STRING, id: STRING, path: STRING>>>>')) AS r)""", rows=json.dumps(rows))


def review_decide(w, review_id, contract_id, version, clause_id, decision, comment=""):
    if decision not in ("accept", "reject", "edit"):
        raise ValueError("decision must be accept, reject or edit")
    seen = sql(w, f"SELECT 1 AS ok FROM {SCHEMA}.review_findings_governed WHERE review_id = :r AND contract_id = :c AND version = :v AND clause_id = :k",
               r=review_id, c=contract_id, v=version, k=clause_id)
    if not seen:
        raise PermissionError("finding not found or not visible to you")
    sql(w, f"INSERT INTO {SCHEMA}.review_decisions VALUES (:r, :c, :v, :k, :d, :cm, current_user(), current_timestamp())",
        r=review_id, c=contract_id, v=version, k=clause_id, d=decision, cm=(comment or "")[:4000])
    audit(w, "decide", "review", f"{review_id}:{clause_id}", f"{decision} {contract_id}@{version}")
    return {"review_id": review_id, "contract_id": contract_id, "version": version, "clause_id": clause_id,
            "decision": decision, "recorded": True}
