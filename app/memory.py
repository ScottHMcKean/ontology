"""Tier 1 memory: what each lawyer and matter has learned, shared by every assistant that lawyer uses.

Tier 2 (what the firm has approved) stays in store.py: pages and skills, through the knowledge view.

Two backends behind one interface:
- delta (default, used): sessions_live, memories and my_memory in Delta. Writes run as the user, so audit_log
  records the real actor. Dreaming (pipeline/sql/40) distills sessions into memories.
- agent_memory (STUB, not wired): the intended calls to Databricks Agent Memory (Beta). The preview is not
  enabled on shm-shed (checked read-only 20261218: GET /api/2.0/agents/memory-pipelines answers
  "The Agent Memory Sessions preview is not enabled for this workspace"). See docs/agent-memory.md.
"""
import datetime as dt
import json
import os
import re
import uuid

import store
from store import SCHEMA, audit, sql

BACKEND = os.environ.get("MEMORY_BACKEND", "delta")
EVENT_TYPES = ("user", "assistant", "tool_call", "tool_result")
EVENTS_T = "ARRAY<STRUCT<ts: STRING, type: STRING, text: STRING, tool: STRING, ref: STRING, note: STRING, args: MAP<STRING, STRING>>>"
MAX_EVENTS = 200


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_events(events):
    if not isinstance(events, list) or not events:
        raise ValueError("events must be a non-empty array")
    if len(events) > MAX_EVENTS:
        raise ValueError(f"at most {MAX_EVENTS} events per call")
    out = []
    for e in events:
        if not isinstance(e, dict) or e.get("type") not in EVENT_TYPES:
            raise ValueError(f"each event needs type in {EVENT_TYPES}")
        args = {str(k): v if isinstance(v, str) else json.dumps(v) for k, v in (e.get("args") or {}).items()}
        out.append({"ts": e.get("ts") or _now(), "type": e["type"], "text": e.get("text"), "tool": e.get("tool"),
                    "ref": e.get("ref"), "note": e.get("note"), "args": args})
    return out


def log_session(w, assistant, matter_id, events, session_id=None, started_at=None):
    """Store a session, or append events to one this lawyer already logged. Stored as the caller."""
    if BACKEND != "delta":
        return agent_memory_stub("log_session")
    evs = _norm_events(events)
    sid = session_id or f"L-{uuid.uuid4().hex[:10]}"
    c = sql(w, f"""SELECT current_user() AS me,
        (SELECT count(*) FROM {SCHEMA}.my_matters WHERE matter_id = :m) AS visible,
        (SELECT first(logged_by) FROM {SCHEMA}.sessions_live WHERE session_id = :id) AS owner,
        (SELECT count(*) FROM {SCHEMA}.sessions WHERE session_id = :id) AS in_files""", m=matter_id, id=sid)[0]
    if int(c["visible"]) == 0:
        raise PermissionError(f"matter {matter_id} is not visible to you")
    if int(c["in_files"]) > 0:
        raise PermissionError(f"session_id {sid} is already used by a session file; pick another id")
    if c["owner"] and c["owner"].lower() != c["me"].lower():
        raise PermissionError(f"session {sid} belongs to another lawyer")
    ev = json.dumps(evs)
    if c["owner"]:
        mode = "appended"
        sql(w, f"""UPDATE {SCHEMA}.sessions_live SET events = concat(events, from_json(:ev, '{EVENTS_T}'))
            WHERE session_id = :id AND lower(logged_by) = lower(current_user())""", ev=ev, id=sid)
    else:
        mode = "created"
        sql(w, f"""INSERT INTO {SCHEMA}.sessions_live
            SELECT :id, current_user(), :a, :m, coalesce(try_to_timestamp(:st), current_timestamp()),
                   from_json(:ev, '{EVENTS_T}'), current_user(), current_timestamp()""",
            id=sid, a=assistant, m=matter_id, st=started_at, ev=ev)
    total = sql(w, f"SELECT size(events) AS n FROM {SCHEMA}.sessions_live WHERE session_id = :id", id=sid)[0]["n"]
    audit(w, "log_session", "session", sid, f"{assistant} on {matter_id}: {mode}, {len(evs)} events, {total} total")
    return {"session_id": sid, "matter_id": matter_id, "assistant": assistant, "mode": mode,
            "events_in_call": len(evs), "events_total": int(total),
            "next": "Distilled into memory by the next dreaming run (pipeline stage 40)."}


def recall(w, scope="user", query=None, n=10):
    """Tier 1 for the caller. scope user: own memories and sessions. scope matter: visible matters."""
    if BACKEND != "delta":
        return agent_memory_stub("recall")
    if scope not in ("user", "matter"):
        raise ValueError("scope must be user or matter")
    n = max(1, min(int(n or 10), 50))
    toks = [t for t in re.findall(r"[a-z0-9][a-z0-9().%-]*", (query or "").lower()) if len(t) > 1][:8]
    params = {f"t{i}": t for i, t in enumerate(toks)}
    score = " + ".join(f"CASE WHEN instr(lower(concat_ws(' ', title, summary, detail)), :t{i}) > 0 THEN 1 ELSE 0 END"
                       for i in range(len(toks))) or "0"
    rows = sql(w, f"""SELECT id, kind, scope, user, assistant, matter_id, title, summary, detail, learned_at, source,
        ({score}) AS score FROM {SCHEMA}.my_memory WHERE scope = :s
        ORDER BY score DESC, learned_at DESC LIMIT {n}""", s=scope, **params)
    audit(w, "recall", "memory", scope, f"q={query or ''}"[:200] + f" -> {len(rows)} rows")
    return rows


def agent_memory_stub(op):
    """Intended Agent Memory calls (Beta, preview off on shm-shed, not wired):
    log_session: POST /api/2.0/agents/session-stores?session_store_id=<id>, then
                 POST /api/2.0/agents/session-stores/<store>/sessions?session_id=<sid> with body {"actor_id": <user>},
                 then POST .../sessions/<sid>/items:append with body {"items": [{"data": {...}}]}.
    recall:      POST /api/2.0/agents/memory-stores/<store>/entries:search filtered by actor_id (the user).
    Dreaming:    POST /api/2.0/agents/memory-pipelines (session store + memory store), then POST .../<id>/run.
    """
    raise NotImplementedError(f"agent_memory backend: {op} is a stub. The Agent Memory Sessions preview is not "
                              "enabled on this workspace. Use MEMORY_BACKEND=delta.")
