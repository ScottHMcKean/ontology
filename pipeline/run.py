"""Run the ingestion pipeline on Databricks.

  uv run --with databricks-sdk python pipeline/run.py --profile <p> --warehouse <id> [--stages 10,20] [--skip-upload]

1. Upload data/ to the raw volume (the "sources": SharePoint docs, Outlook mail, Teams chat, sessions).
2. Run pipeline/sql/*.sql in order on a SQL warehouse (bronze -> snippets -> grounding -> dreaming -> skills -> knowledge).
3. Seed access_map with the caller (as a persona), so the governed view has someone to filter for.
4. Create the Vector Search index over knowledge_all, or sync it.
"""
import argparse
import re
import sys
import time
from pathlib import Path

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

ROOT = Path(__file__).resolve().parents[1]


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
    if a.stages:
        keep = a.stages.split(",")
        files = [f for f in files if f.name[:2] in keep or f.name.startswith("00")]
    for f in files:
        sql = f.read_text()
        for k, v in subs.items():
            sql = sql.replace(k, v)
        t0 = time.time()
        for i, stmt in enumerate(statements(sql)):
            run_sql(w, a.warehouse, stmt, f"{f.name}#{i}")
        print(f"{f.name}: ok ({time.time() - t0:.0f}s)")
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
