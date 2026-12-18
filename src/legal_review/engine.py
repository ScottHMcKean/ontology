"""The review engine: every decision comes from the ontology, read through an OntologyClient (MCP tools only).

review(contract, clauses, as_of, onto, llm=None) -> findings in the README "Review output" shape. Stdlib only, so
the Databricks app can import it in-process with its own OntologyClient.

Per clause: classify (heading vs clause-class labels and synonyms), extract (the class's attributes), position (the
tiers, generically), instruction (a client instruction in force must also hold; it never relaxes the walk-away),
severity (high for a breach, or a missing/below term on a CriticalClause), precedents (deviations only).
A playbook clause type the document lacks is a "missing" finding with no clause_id.
"""
import json
import re

from .extract import extract_clause
from .ontology import words

TIERS = ("preferred", "fallback", "walk_away")
RANK = {"preferred": 3, "fallback": 2, "walk_away": 1, "below_walk_away": 0, "missing": -1}
LABEL = {"preferred": "Meets the firm preferred position.",
         "fallback": "Meets the firm fallback position.",
         "walk_away": "Meets only the firm walk-away position; the fallback is not met.",
         "below_walk_away": "Below the firm walk-away position.",
         "missing": "Missing: the protection is absent or not stated."}
NO_CHANGE = re.compile(r"^Sections? [^:]*?\b(is|are) confirmed without change\b", re.I)


def _norm(v):
    return v.lower().strip() if isinstance(v, str) else v


OPS = {
    "eq": lambda got, want: _norm(got) == _norm(want),
    "not": lambda got, want: _norm(got) != _norm(want),
    "min": lambda got, want: got >= want,
    "max": lambda got, want: got <= want,
    "in": lambda got, want: _norm(got) in [_norm(w) for w in want],
    "all_of": lambda got, want: all(_norm(w) in _norm(got) for w in want),
    "any_of": lambda got, want: any(_norm(w) in _norm(got) for w in want),
}


def check(c, extracted):
    """One check {attribute, op, value} against the extracted values. Returns (ok, reason): reason is
    'missing' when the attribute has no value, 'below' when the value fails the check, None when it holds."""
    got = extracted.get(c["attribute"])
    if got is None:
        return False, "missing"
    try:
        ok = bool(OPS[c["op"]](got, c["value"]))
    except (TypeError, KeyError):
        ok = False
    return ok, None if ok else "below"


def evaluate(tiers, extracted):
    """Return (position_met, failed walk-away checks as [(check, reason)])."""
    for name in TIERS:
        if all(check(c, extracted)[0] for c in tiers[name]["checks"]):
            return name, []
    failed = [(c, check(c, extracted)[1]) for c in tiers["walk_away"]["checks"] if not check(c, extracted)[0]]
    return ("missing" if any(r == "missing" for _, r in failed) else "below_walk_away"), failed


def _heading_score(heading, cls):
    """Exact label 3, exact synonym 2, synonym or label inside the heading 1.5 or 1.2, all words covered 1, 60% 0.5."""
    h = re.sub(r"\s+", " ", heading.lower().replace("’", "'")).strip(" .")
    label = cls["label"].lower()
    syns = [s.lower() for s in cls["synonyms"]]
    if h == label:
        return 3.0
    if h in syns:
        return 2.0
    if any(s in h for s in syns):
        return 1.5
    if label in h:
        return 1.2
    hw = set(words(heading))
    pool = set(words(cls["label"])).union(*[words(s) for s in syns])
    cover = len(hw & pool) / len(hw) if hw else 0.0
    return 1.0 if cover == 1.0 else 0.5 if cover >= 0.6 else 0.0


def classify(clause, onto, llm=None):
    """clause_type for a clause. 'other' when no class matches the heading."""
    if NO_CHANGE.match(clause["text"]) and ":" not in clause["text"]:
        return "other"  # an amendment confirming an earlier clause without change
    cands = onto.class_candidates(clause["heading"])
    scored = sorted(((_heading_score(clause["heading"], c), c) for c in cands), key=lambda x: -x[0])
    if not scored or scored[0][0] < 0.5:
        return "other"
    tied = [c for s, c in scored if s == scored[0][0]]
    if len(tied) > 1 and llm is not None:  # a tie goes to the LLM, which may only pick one of the tied classes
        menu = "\n".join(f"- {c['clause_type']}: {c['label']}" for c in tied)
        reply = llm.json('Pick the clause_type that matches the heading. Reply {"clause_type": "..."}.',
                         f"Heading: {clause['heading']}\nText: {clause['text'][:800]}\nOptions:\n{menu}")
        if reply.get("clause_type") in {c["clause_type"] for c in tied}:
            return reply["clause_type"]
    return scored[0][1]["clause_type"]


def _severity(critical, met, breach):
    if breach:
        return "high"
    if met == "walk_away":
        return "medium"
    return "high" if critical else "medium"


def _rationale(extracted, met, failed, instr):
    stated = ", ".join(f"{k}={'not stated' if v is None else v}" for k, v in extracted.items())
    parts = [f"Stated: {stated or 'no terms'}.", LABEL[met]]
    if failed and met in ("below_walk_away", "missing"):
        parts.append("Failed: " + ", ".join(c["attribute"] for c, _ in failed) + ".")
    if instr and instr["breach"]:
        parts.append(f"Client instruction ({instr['label']}, in force from {instr['valid_from']}) requires "
                     f"{_describe(instr['checks'])}; not met.")
    return " ".join(parts)


def _describe(checks):
    return "; ".join(f"{c['attribute'].replace('_', ' ')} {c['op']} {json.dumps(c['value'])}" for c in checks)


def _redline(pos, met, instr):
    if instr and instr["breach"]:
        return f"Redline to the client instruction ({_describe(instr['checks'])}). Firm fallback: {pos['tiers']['fallback']['text']}"
    if met in ("preferred", "fallback"):
        return ""
    return f"Redline to the firm fallback: {pos['tiers']['fallback']['text']}"


def _precedent_cites(clause_type, met, pos, as_of, contract_id, onto):
    better = []
    for p in onto.precedents(clause_type, as_of, contract_id):
        pm, _ = evaluate(pos["tiers"], p["extracted"])
        if RANK[pm] > RANK[met]:
            better.append((RANK[pm], p["effective_date"], p["citation"]))
    better.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [c for _, _, c in better[:3]]


def _finding(contract, as_of, clause_id, clause_type, extracted, met, verdict, severity, rationale, redline, cites):
    return {"review_id": f"{contract['contract_id']}@{contract['version']}/{as_of}", "contract_id": contract["contract_id"],
            "version": contract["version"], "clause_id": clause_id, "clause_type": clause_type, "extracted": extracted,
            "position_met": met, "verdict": verdict, "severity": severity, "rationale": rationale,
            "suggested_redline": redline, "citations": cites}


def review_clause(clause, contract, as_of, onto, llm=None):
    ct = clause.get("clause_type") or classify(clause, onto, llm)
    info = onto.clause_type(ct) if ct != "other" else None
    cite = {"kind": "clause", "id": f"{contract['contract_id']}@{contract['version']}#{clause['clause_id']}",
            "path": contract.get("docx", "")}
    pos = onto.position(ct) if info else None
    if info is None or pos is None:
        return _finding(contract, as_of, clause["clause_id"], ct, clause.get("extracted") or {}, "n/a", "compliant", "low",
                        "No playbook position for this clause type; nothing to test against.", "", [cite])
    extracted = clause.get("extracted")
    if extracted is None:
        extracted = extract_clause(clause["text"], info["attributes"], contract.get("context"), llm,
                                   clause["clause_id"], clause["heading"])
    met, failed = evaluate(pos["tiers"], extracted)
    instr = onto.instruction(contract["client"], ct, as_of)
    if instr:
        instr["breach"] = not all(check(c, extracted)[0] for c in instr["checks"])
    breach = bool(instr and instr["breach"])
    deviation = breach or met not in ("preferred", "fallback")
    cites = [cite, pos["citation"]] + ([instr["citation"]] if instr else [])
    if deviation:
        cites += _precedent_cites(ct, met, pos, as_of, contract["contract_id"], onto)
    severity = _severity(info["critical"], met, breach) if deviation else "low"
    finding = _finding(contract, as_of, clause["clause_id"], ct, extracted, met,
                       "deviation" if deviation else "compliant", severity,
                       _rationale(extracted, met, failed, instr), _redline(pos, met, instr) if deviation else "", cites)
    return finding


def review(contract, clauses, as_of, onto, llm=None):
    """Findings for one contract version as of a date. contract: contract_id, version, client, docx and context
    ({vendor_home_state}). clauses: parsed clauses, or clauses that already carry clause_type and extracted."""
    findings = [review_clause(c, contract, as_of, onto, llm) for c in clauses]
    present = {f["clause_type"] for f in findings}
    for entry in onto.clause_index() or []:
        if entry["clause_type"] in present or entry["clause_type"] == "other" or not entry.get("position_id"):
            continue
        pos = onto.position(entry["clause_type"])
        if pos is None:
            continue
        findings.append(_finding(contract, as_of, None, entry["clause_type"], {}, "missing", "missing",
                                 "high" if entry["critical"] else "medium",
                                 f"No {entry['label'].lower()} clause ({entry['clause_type']}) in this document.",
                                 f"Insert a clause meeting the firm fallback: {pos['tiers']['fallback']['text']}",
                                 [pos["citation"]]))
    return findings
