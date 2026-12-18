"""Stage 5: session log and lawyer decisions.

Writes the review as a session (docs/framework.md sessions shape) and the findings into the output directory.
With --accept CLAUSE_IDS, each accepted high-severity deviation gets a DRAFT decision page through
ontology_create_page (MCP backends), and a markdown copy in decisions/. Drafts are not published.
"""
from datetime import datetime, timezone
from pathlib import Path

from .common import taxonomy, write_json

DECISION_HOST = "https://files.examplelaw.example/"


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _decision_markdown(f, contract, as_of, label):
    refs = ", ".join(c["id"] for c in f["citations"])
    return "\n".join([
        "Status: DRAFT, accepted by the reviewing lawyer. Needs a steward to publish.",
        f"Contract: {contract['contract_id']} {contract['version']}, as of {as_of}.",
        f"Clause {f['clause_id']} ({label}): {f['position_met']} position, severity {f['severity']}.",
        f"Finding: {f['rationale']}",
        f"Redline offered: {f['suggested_redline'] or 'none'}",
        f"Sources: {refs}",
    ]) + "\n"


def write_review(out_dir, contract, as_of, findings, backend, llm_name, accept=()):
    out = Path(out_dir)
    write_json(out / "findings.json", findings)
    events = [{"ts": _now(), "type": "user",
               "text": f"Review {contract['contract_id']} {contract['version']} as of {as_of}."}]
    for c in backend.calls:
        events.append({"ts": _now(), "type": "tool_call", "tool": c["tool"], "args": c["args"]})
        events.append({"ts": _now(), "type": "tool_result", "tool": c["tool"], "note": c["note"]})
    labels = taxonomy()
    for cid in accept:
        f = next((x for x in findings if x["clause_id"] == cid), None)
        if not f or f["verdict"] != "deviation" or f["severity"] != "high":
            events.append({"ts": _now(), "type": "user",
                           "note": f"accept {cid} ignored: not a high-severity deviation"})
            continue
        label = labels[f["clause_type"]]["label"]
        title = f"Decision: {label} at {contract['contract_id']} {contract['version']} clause {cid}"
        content = _decision_markdown(f, contract, as_of, label)
        (out / "decisions").mkdir(parents=True, exist_ok=True)
        (out / "decisions" / f"{cid}.md").write_text(f"# {title}\n\n{content}", encoding="utf-8")
        if backend.name != "file":
            res = backend.create_decision_draft(title, content, contract["matter_id"], DECISION_HOST + contract["docx"])
            events.append({"ts": _now(), "type": "tool_result", "tool": "ontology_create_page",
                           "ref": str(res.get("id", res.get("name", ""))), "note": f"draft: {title}"})
        else:
            events.append({"ts": _now(), "type": "tool_result", "tool": "decision_markdown",
                           "note": f"written to decisions/{cid}.md (file backend)"})
    deviations = [f for f in findings if f["verdict"] != "compliant"]
    high = sum(1 for f in deviations if f["severity"] == "high")
    summary = (f"{len(findings)} findings: {len(deviations)} deviations ({high} high). High: "
               + ", ".join(f"{f['clause_id'] or f['clause_type']} ({f['position_met']})"
                           for f in deviations if f["severity"] == "high") + ".")
    events.append({"ts": _now(), "type": "assistant", "text": summary})
    session = {"session_id": f"review-{contract['contract_id']}-{contract['version']}-{as_of}", "user": "legal-review-cli",
               "assistant": f"legal_review ({backend.name}, llm {llm_name})", "matter_id": contract["matter_id"],
               "started_at": events[0]["ts"], "events": events}
    write_json(out / "session.json", session)
    return out / "session.json"
