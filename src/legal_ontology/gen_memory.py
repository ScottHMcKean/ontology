"""Memory inputs for the shim: canonical concepts, bi-temporal facts and agent sessions.

Called from gen.main(). Everything is synthetic and deterministic.

  ontology/concepts.json   canonical legal concepts with synonyms (the grounding vocabulary)
  data/facts.csv           bi-temporal facts: valid_from/valid_to (when true) and learned_at (when known)
  data/sessions/*.json     agent session logs: the input for dreaming (semantic) and skill mining (procedural)
"""
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

CONCEPTS = [
    # id, label, synonyms, definition
    ("indemnity-cap", "Indemnity cap", ["cap on indemnification", "indemnification limit", "limitation of indemnity",
     "indemnity ceiling", "vendor indemnity cap"], "The most a party must pay under an indemnity, usually a percentage of total contract value."),
    ("limitation-of-liability", "Limitation of liability", ["LoL", "liability cap", "cap on damages"],
     "A clause limiting the total damages one party can recover from the other."),
    ("total-contract-value", "Total contract value", ["TCV", "contract value", "aggregate fees"],
     "All fees payable over the full term of the contract."),
    ("carve-out", "Carve-out", ["exclusion from the cap", "uncapped liability", "super-cap"],
     "A category of claim excluded from a liability or indemnity cap."),
    ("client-instruction", "Client instruction", ["client direction", "instructions from the client", "client decision"],
     "A decision communicated by the client that the firm must follow, overriding the playbook."),
    ("cyber-insurance-retention", "Cyber insurance retention", ["self-insured retention", "SIR", "insurance deductible"],
     "The loss a policyholder bears before cyber insurance pays."),
    ("ethical-wall", "Ethical wall", ["information barrier", "screen", "Chinese wall", "conflict wall"],
     "A screen that blocks staff on one matter from information about an adverse matter."),
    ("mtd-personal-jurisdiction", "Motion to dismiss for lack of personal jurisdiction",
     ["12(b)(2)", "Rule 12(b)(2)", "FRCP 12(b)(2)", "lack of personal jurisdiction", "personal jurisdiction motion"],
     "A motion asking a court to dismiss because it has no power over the defendant."),
    ("mtd-failure-to-state", "Motion to dismiss for failure to state a claim",
     ["12(b)(6)", "Rule 12(b)(6)", "FRCP 12(b)(6)", "failure to state a claim", "demurrer"],
     "A motion arguing that the complaint, even if true, does not state a legal claim."),
    ("governing-law", "Governing law", ["choice of law", "applicable law", "law of the contract"],
     "The jurisdiction whose law governs the contract."),
    ("termination-for-convenience", "Termination for convenience", ["T4C", "termination without cause", "convenience termination"],
     "A right to end the contract without proving breach."),
    ("service-level-agreement", "Service level agreement", ["SLA", "service levels", "availability commitment"],
     "The vendor's measurable performance commitments, such as uptime."),
]

# Lawyer-facing assistants. Lawyers use several; memory must follow them across all of them.
ASSISTANTS = ["Drafting assistant", "Research assistant", "Review assistant"]

CLAUSE_REVIEW_STEPS = [
    ("ontology_search", "Look up the firm playbook position for the clause"),
    ("mail.search", "Find the client's instruction or risk appetite in email"),
    ("doc.read", "Read the counterparty draft clause"),
    ("compare", "Compare the draft with the playbook and the client instruction"),
    ("conflicts.check", "Confirm no ethical wall blocks the matter"),
    ("doc.redline", "Draft the redline"),
    ("ontology_create_page", "Record the decision with citations as a draft page"),
]


def concepts(root):
    out = [{"concept_id": c, "label": l, "synonyms": s, "definition": d} for c, l, s, d in CONCEPTS]
    (root / "ontology" / "concepts.json").write_text(json.dumps({"concepts": out}, indent=2) + "\n")
    return out


def facts(root, matters, rng):
    """Bi-temporal facts. valid_* = when it was true in the world; learned_at = when the firm recorded it."""
    k = "M-2026-001"
    base = f"data/documents/{k}"
    rows = [
        dict(fact_id="F-001", matter_id=k, subject="Kestrel/Orbis MSA", attribute="indemnity_cap_pct", value="5",
             status="proposed", valid_from="2026-03-04", valid_to="2026-03-24", learned_at="2026-03-04T17:00:00Z",
             source_path=f"{base}/02-term-sheet.md", supersedes=""),
        dict(fact_id="F-002", matter_id=k, subject="Kestrel/Orbis MSA", attribute="indemnity_cap_floor_pct", value="15",
             status="client_instruction", valid_from="2026-03-24", valid_to="", learned_at="2026-03-24T15:12:00Z",
             source_path=f"data/email/{k}/2026-03-24-client-cannot-take-risk.eml", supersedes="F-001"),
        dict(fact_id="F-003", matter_id=k, subject="Kestrel/Orbis MSA", attribute="indemnity_cap_pct", value="10",
             status="superseded", valid_from="2026-04-10", valid_to="2026-06-02", learned_at="2026-04-10T19:30:00Z",
             source_path=f"{base}/03-draft-msa-v2.md", supersedes=""),
        dict(fact_id="F-004", matter_id=k, subject="Kestrel/Orbis MSA", attribute="indemnity_cap_pct", value="15",
             status="binding", valid_from="2026-06-02", valid_to="", learned_at="2026-06-02T21:05:00Z",
             source_path=f"{base}/04-amendment-1.md", supersedes="F-003"),
        # Learned late: the carve-out was agreed on 2026-04-22 but only recorded when the amendment was filed.
        dict(fact_id="F-005", matter_id=k, subject="Kestrel/Orbis MSA", attribute="confidentiality_carve_out", value="uncapped",
             status="binding", valid_from="2026-04-22", valid_to="", learned_at="2026-06-02T21:05:00Z",
             source_path=f"{base}/04-amendment-1.md", supersedes=""),
        dict(fact_id="F-006", matter_id="M-2026-005", subject="Tidewater vendor contract", attribute="indemnity_cap_pct",
             value="12", status="binding", valid_from="2026-05-11", valid_to="", learned_at="2026-05-11T16:00:00Z",
             source_path="data/documents/M-2026-005/09-indemnity-cap-note.md", supersedes=""),
    ]
    n = 7
    for m in matters:
        if m["matter_id"] in (k, "M-2026-005") or rng.random() < 0.5:
            continue
        d = datetime.fromisoformat(m["opened"]) + timedelta(days=rng.randint(10, 60))
        rows.append(dict(fact_id=f"F-{n:03d}", matter_id=m["matter_id"], subject=m["title"],
                         attribute="liability_cap_months", value=str(rng.choice([6, 12, 18, 24])), status="binding",
                         valid_from=d.date().isoformat(), valid_to="", learned_at=d.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         source_path=f"data/documents/{m['matter_id']}/engagement-letter.md", supersedes=""))
        n += 1
    with open(root / "data" / "facts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return rows


def _session(sid, user, assistant, matter_id, start, events):
    t = start
    out = []
    for e in events:
        t += timedelta(seconds=e.pop("dt", 40))
        out.append({"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), **e})
    return {"session_id": sid, "user": user, "assistant": assistant, "matter_id": matter_id,
            "started_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "events": out}


def sessions(root, matters, people, rng):
    """The Kestrel cap session (semantic memory input) plus repeated workflows (procedural memory input)."""
    out_dir = root / "data" / "sessions"
    out_dir.mkdir(parents=True, exist_ok=True)
    k = "M-2026-001"
    written = []

    s = _session("S-0001", "priya.raman@examplelaw.example", "Drafting assistant", k, datetime(2026, 3, 24, 15, 30), [
        {"type": "user", "text": "Set the vendor indemnity cap in the Orbis MSA to 15%."},
        {"type": "tool_call", "tool": "mail.search", "args": {"query": "Kestrel indemnity cap risk", "mailbox": "priya.raman"}},
        {"type": "tool_result", "tool": "mail.search", "ref": f"data/email/{k}/2026-03-24-client-cannot-take-risk.eml",
         "text": "Ana Lopes (GC): The client can't take this risk below $1.8M, our cyber insurance retention. 15% is the floor."},
        {"type": "tool_call", "tool": "ontology_search", "args": {"search_query": "indemnity cap playbook"}},
        {"type": "tool_result", "tool": "ontology_search", "ref": "data/playbooks/indemnity-caps.md",
         "text": "Playbook default: open at 10% of total contract value."},
        {"type": "assistant", "text": "Updated section 12.2 to 15% of TCV. This departs from the 10% playbook default on the client's instruction of 2026-03-24."},
        {"type": "tool_call", "tool": "doc.redline", "args": {"doc": f"data/documents/{k}/03-draft-msa-v2.md", "section": "12.2", "value": "15%"}},
    ])
    written.append(s)

    corp = [p for p in people if p["group"] == "Corporate" and p["role"] != "Paralegal"]
    corp_matters = [m for m in matters if m["group"] == "Corporate" and m["matter_id"] != k]
    for i in range(8):
        m = rng.choice(corp_matters)
        p = rng.choice(corp)
        steps = list(CLAUSE_REVIEW_STEPS)
        if rng.random() < 0.3:  # some lawyers skip the conflicts check: the pattern miner should notice
            steps = [x for x in steps if x[0] != "conflicts.check"]
        if rng.random() < 0.3:
            steps[1], steps[2] = steps[2], steps[1]
        clause = rng.choice(["indemnity cap", "limitation of liability", "termination for convenience", "governing law"])
        ev = [{"type": "user", "text": f"Review the counterparty's {clause} clause for {m['client'].replace('-', ' ')}."}]
        for tool, why in steps:
            ev.append({"type": "tool_call", "tool": tool, "args": {"clause": clause}, "note": why, "dt": rng.randint(20, 120)})
        ev.append({"type": "assistant", "text": f"Redline ready for the {clause} clause, with the playbook position and client instruction cited."})
        written.append(_session(f"S-{i + 2:04d}", p["email"], rng.choice(ASSISTANTS), m["matter_id"],
                                datetime(2026, 4, 1) + timedelta(days=rng.randint(0, 200), hours=rng.randint(8, 18)), ev))

    lit = [m for m in matters if m["group"] == "Litigation"]
    for i in range(3):
        m = rng.choice(lit)
        phrase = rng.choice(["12(b)(2)", "a personal jurisdiction motion", "Rule 12(b)(2) dismissal"])
        written.append(_session(f"S-{i + 10:04d}", rng.choice([p for p in people if p["group"] == "Litigation"])["email"],
                                "Research assistant", m["matter_id"], datetime(2026, 7, 1) + timedelta(days=i * 9), [
            {"type": "user", "text": f"Find our prior work on {phrase} for {m['client'].replace('-', ' ')}."},
            {"type": "tool_call", "tool": "ontology_search", "args": {"search_query": phrase}},
            {"type": "tool_call", "tool": "doc.search", "args": {"query": phrase, "scope": "firm precedents"}},
            {"type": "assistant", "text": "Found two prior briefs on lack of personal jurisdiction."},
        ]))

    for s in written:
        (out_dir / f"{s['session_id']}.json").write_text(json.dumps(s, indent=2) + "\n")
    return written


def build(root, matters, people):
    rng = random.Random(29)
    c = concepts(root)
    f = facts(root, matters, rng)
    s = sessions(root, matters, people, rng)
    return {"concepts": len(c), "facts": len(f), "sessions": len(s)}
