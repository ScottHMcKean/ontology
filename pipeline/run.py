"""Run the ingestion and acceleration pipeline on Databricks.

  uv run --with databricks-sdk python pipeline/run.py --profile <p> --warehouse <id> [--stages 51,53] [--skip-upload]

1. Run pipeline/sql/*.sql in order on a SQL warehouse: 00 setup, 10 bronze, 20 snippets, 30 grounding,
   40 dreaming, 50 skill mining, 51 parse, 53 classify and extract, 60 knowledge and governed views.
   The stage 00 upload (data/ to the raw volume) runs right after 00 unless --skip-upload.
2. Seed access_map with the caller (as a persona), so the governed views have someone to filter for.
3. Create the Vector Search index over knowledge_all, or sync it.

Stage 53 has a block between "-- @each-class" markers. It runs once per clause class that has attributes, with
that class's attribute keys as the ai_extract schema (ai_extract needs a literal schema, so one statement per class).
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

ROOT = Path(__file__).resolve().parents[1]


# Attribute types in clauses.jsonl, as ai_extract types. Units come from the key suffix (pct, usd, days, hours).
AI_TYPE = {"number": "number", "boolean": "boolean", "string": "string"}
UNIT = {"pct": "a percentage", "usd": "US dollars", "days": "days", "months": "months", "hours": "hours, convert days to hours (30 days is 720)"}
# Fallback hints, used only for an attribute whose property in legal.ttl has no skos:definition.
FORMAT = {"jurisdiction": "bare place name with no State of prefix, for example New York",
          "forum": "courts of the place, for example courts of New York",
          "notice_method": "the primary method only, for example email",
          "certification": "named certifications, for example SOC 2 Type II",
          "fee": "the fee as stated, for example none"}


def field_description(key, typ):
    """What ai_extract is told about one attribute: its name, its unit or format, and how to answer when silent."""
    unit = UNIT.get(key.rsplit("_", 1)[-1]) if typ == "number" else None
    if typ == "boolean":
        rule = "true or false, false when the clause is silent"
    elif typ == "number":
        rule = "null if not stated, never zero"
    else:
        rule = "null if not stated"
    return ". ".join(filter(None, [key.replace("_", " "), unit, FORMAT.get(key), rule]))


def clause_classes(root):
    """Classes with attributes, from the bundle: each becomes one ai_extract statement."""
    out = []
    for line in (root / "data" / "ontology" / "clauses.jsonl").read_text().splitlines():
        c = json.loads(line)
        if not c["attributes"]:
            continue
        notes = c.get("attribute_notes", {})  # skos:definition on each attribute property in legal.ttl
        schema = {k: {"type": AI_TYPE[t], "description": notes.get(k) or field_description(k, t)}
                  for k, t in c["attributes"].items()}
        out.append({"clause_type": c["clause_type"], "schema": json.dumps(schema).replace("'", "''")})
    return out


def expand_classes(sql, classes):
    def repeat(m):
        return "".join(m.group(1).replace("{{clause_type}}", c["clause_type"]).replace("{{extract_schema}}", c["schema"])
                       for c in classes)
    return re.sub(r"-- @each-class\n(.*?)-- @end-each-class\n", repeat, sql, flags=re.S)


def statements(sql):
    sql = re.sub(r"^\s*--.*$", "", sql, flags=re.M)
    return [s.strip() for s in re.split(r";\s*\n", sql) if s.strip()]


def run_sql(w, wh, stmt, label=""):
    r = w.statement_execution.execute_statement(statement=stmt, warehouse_id=wh, wait_timeout="50s")
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
        time.sleep(3)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise SystemExit(f"FAILED {label}: {r.status.error.message if r.status.error else r.status.state}\n{stmt[:600]}")
    return r


def upload(w, volume):
    n = 0
    for p in sorted((ROOT / "data").rglob("*")):
        if p.is_file():
            with open(p, "rb") as f:
                w.files.upload(f"{volume}/{p.relative_to(ROOT / 'data')}", f, overwrite=True)
            n += 1
    print(f"uploaded {n} files to {volume}")


def ensure_index(w, schema, endpoint):
    name = f"{schema}.knowledge_index"
    try:
        w.vector_search_indexes.get_index(name)
        w.vector_search_indexes.sync_index(name)
        print("synced", name)
    except Exception as e:  # noqa: BLE001
        if "does not exist" not in str(e) and "NOT_FOUND" not in str(e) and "RESOURCE_DOES_NOT_EXIST" not in str(e):
            raise
        from databricks.sdk.service.vectorsearch import (DeltaSyncVectorIndexSpecRequest, EmbeddingSourceColumn,
                                                         PipelineType, VectorIndexType)
        w.vector_search_indexes.create_index(
            name=name, endpoint_name=endpoint, primary_key="id", index_type=VectorIndexType.DELTA_SYNC,
            delta_sync_index_spec=DeltaSyncVectorIndexSpecRequest(
                source_table=f"{schema}.knowledge_all", pipeline_type=PipelineType.TRIGGERED,
                columns_to_sync=["id", "kind", "title", "matter_id", "domain_id", "state", "search_text"],
                embedding_source_columns=[EmbeddingSourceColumn(name="search_text",
                                                                embedding_model_endpoint_name="databricks-gte-large-en")]))
        print("created", name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--warehouse", required=True)
    ap.add_argument("--schema", default="shm_shed.legal_ontology")
    ap.add_argument("--endpoint", default="legal-ontology-vs")
    ap.add_argument("--llm", default="databricks-claude-sonnet-5-5")
    ap.add_argument("--persona", default="P-001", help="persona your identity maps to (P-001 is the Kestrel lead partner)")
    ap.add_argument("--stages", help="comma list of stage prefixes to run, e.g. 40,60")
    ap.add_argument("--skip-upload", action="store_true")
    ap.add_argument("--skip-index", action="store_true")
    a = ap.parse_args()

    w = WorkspaceClient(profile=a.profile)
    catalog, sch = a.schema.split(".")
    volume = f"/Volumes/{catalog}/{sch}/raw"
    subs = {"{{schema}}": a.schema, "{{volume}}": volume, "{{llm}}": a.llm}

    files = sorted((ROOT / "pipeline" / "sql").glob("*.sql"))
    classes = clause_classes(ROOT)
    if a.stages:
        keep = a.stages.split(",")
        files = [f for f in files if f.name[:2] in keep or f.name.startswith("00")]
    for f in files:
        sql = expand_classes(f.read_text(), classes)
        for k, v in subs.items():
            sql = sql.replace(k, v)
        t0 = time.time()
        for i, stmt in enumerate(statements(sql)):
            run_sql(w, a.warehouse, stmt, f"{f.name}#{i}")
        print(f"{f.name}: ok ({time.time() - t0:.0f}s)", flush=True)
        if f.name.startswith("00"):
            me = w.current_user.me().user_name
            run_sql(w, a.warehouse, f"DELETE FROM {a.schema}.access_map WHERE lower(user_email) = lower('{me}')")
            run_sql(w, a.warehouse, f"INSERT INTO {a.schema}.access_map VALUES ('{me}', '{a.persona}', 'steward')")
            print(f"access_map: {me} -> {a.persona} (steward)")
            if not a.skip_upload:
                upload(w, volume)
    if not a.skip_index:
        ensure_index(w, a.schema, a.endpoint)


if __name__ == "__main__":
    sys.exit(main())
