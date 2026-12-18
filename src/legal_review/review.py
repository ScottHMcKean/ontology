"""Stage 4: extracted clauses + ontology -> findings in the docs/framework.md review shape.

Position test, on the firm ladder for each clause type:
  position_met is the best tier whose every parameter holds: preferred, then fallback, then walk_away.
  If none holds: "missing" when the walk-away test fails on an absent term (null, or a required yes that is no),
  otherwise "below_walk_away". "n/a" when the playbook has no position for the clause type.

Client posture (in force from valid_from): a stricter floor than the firm fallback. A value that meets the firm
walk-away but not the posture is a posture breach. A posture never relaxes the walk-away.

Verdict:
  compliant  position_met is preferred or fallback with no posture breach, or n/a
  deviation  position_met is walk_away, below_walk_away or missing, or there is a posture breach
  missing    the playbook covers a clause type the document does not contain (clause_id is null)

Severity:
  high    a posture breach, or below_walk_away / missing on a critical clause type
  medium  walk_away alone, or below_walk_away / missing on any other clause type
  low     compliant

Critical clause types (exposure-driving): indemnity_cap, limitation_of_liability, liability_carve_outs,
data_protection, audit_rights, price_changes, term_and_renewal, termination_for_convenience, governing_law,
subcontracting.

Precedents are cited only on deviations: executed, effective on or before as_of, same clause type, and a better
firm tier than the one found. At most three, best tier first, then most recent.
The LLM, if one is configured, rewrites rationale and suggested_redline on deviations. It never changes a verdict.
"""
import json

from .common import taxonomy

TIERS = ("preferred", "fallback", "walk_away")
CRITICAL = frozenset({"indemnity_cap", "limitation_of_liability", "liability_carve_outs", "data_protection",
                      "audit_rights", "price_changes", "term_and_renewal", "termination_for_convenience",
                      "governing_law", "subcontracting"})
RANK = {"preferred": 3, "fallback": 2, "walk_away": 1, "below_walk_away": 0, "missing": -1}
SUFFIXES = ("_all_of", "_any_of", "_min", "_max", "_in", "_not")
LABEL_TEXT = {"preferred": "Meets the firm preferred position.",
              "fallback": "Meets the firm fallback position.",
              "walk_away": "Meets only the firm walk-away position; the fallback is not met.",
              "below_walk_away": "Below the firm walk-away position.",
              "missing": "Missing: the protection is absent or not stated."}


def _split(name):
    for s in SUFFIXES:
        if name.endswith(s):
            return name[: -len(s)], s
    return name, ""


def check(name, want, extracted, ctx):
    """One tier parameter. Returns (ok, reason) where reason is 'missing' or 'below'."""
    base, op = (name, "") if name in extracted else _split(name)  # exact attribute names win (annual_increase_pct_max)
    if base not in extracted:
        return False, "missing"  # the taxonomy does not extract this term, so it cannot be verified
    got = extracted[base]
    if op == "" and isinstance(want, bool):
        ok = (got is True) if want else (got is not True)
        return ok, None if ok else ("missing" if want else "below")
    if got is None:
        return False, "missing"
    if base == "fee" and op == "_max":  # fee_max: no fee, or a stated fee within the limit
        ok = str(got).lower() in ("none", str(want).lower())
    elif op == "_min":
        ok = got >= want
    elif op == "_max":
        ok = got <= want
    elif op == "_in":
        ok = got in want
    elif op == "_not":
        other = ctx.get("vendor_home_state") if want == "vendor home state" else want
        ok = other is not None and got != other
    elif op == "_all_of":
        ok = all(w.lower() in str(got).lower() for w in want)
    elif op == "_any_of":
        ok = any(w.lower() in str(got).lower() for w in want)
    else:
        ok = str(got).lower() == str(want).lower()
    return ok, None if ok else "below"


def evaluate(tiers, extracted, ctx):
    """Return (position_met, failed walk-away checks as [(name, reason)])."""
    for t in TIERS:
        if all(check(k, v, extracted, ctx)[0] for k, v in tiers[t]["params"].items()):
            return t, []
    failed = [(k, check(k, v, extracted, ctx)[1]) for k, v in tiers["walk_away"]["params"].items()
              if not check(k, v, extracted, ctx)[0]]
    return ("missing" if any(r == "missing" for _, r in failed) else "below_walk_away"), failed


def describe(params):
    return "; ".join(f"{k.replace('_', ' ')} {json.dumps(v)}" for k, v in params.items())


def _severity(ct, met, breach):
    if breach:
        return "high"
    if met == "walk_away":
        return "medium"
    return "high" if ct in CRITICAL else "medium"


def _rationale(clause, met, failed, posture):
    stated = ", ".join(f"{k}={'not stated' if v is None else v}" for k, v in clause["extracted"].items())
    parts = [f"Stated: {stated or 'no terms'}.", LABEL_TEXT[met]]
    if failed and met in ("below_walk_away", "missing"):
        parts.append("Failed: " + ", ".join(k for k, _ in failed) + ".")
    if posture and posture["breach"]:
        parts.append(f"Client posture ({posture['client']}, in force from {posture['valid_from']}) requires "
                     f"{describe(posture['params'])}; not met.")
    return " ".join(parts)


def _redline(pos, met, posture):
    fallback = pos["tiers"]["fallback"]["text"]
    if posture and posture["breach"]:
        return f"Redline to the client posture ({describe(posture['params'])}). Firm fallback: {fallback}"
    if met in ("preferred", "fallback"):
        return ""
    return f"Redline to the firm fallback: {fallback}"


def _precedent_citations(clause_type, met, pos, as_of, exclude, backend):
    better = []
    for p in backend.precedents(clause_type, as_of, exclude):
        pm, _ = evaluate(pos["tiers"], p["extracted"], p.get("context", {}))
        if RANK[pm] > RANK[met]:
            better.append((RANK[pm], p["effective_date"], p["citation"]))
    better.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [c for _, _, c in better[:3]]


def _review_clause(clause, doc, contract, backend, as_of, llm):
    ct, extracted, ctx = clause["clause_type"], clause["extracted"], doc.get("context", {})
    clause_cite = {"kind": "clause", "id": f"{doc['contract_id']}@{doc['version']}#{clause['clause_id']}",
                   "path": contract["docx"]}
    base = {"review_id": f"{doc['contract_id']}@{doc['version']}/{as_of}", "contract_id": doc["contract_id"],
            "version": doc["version"], "clause_id": clause["clause_id"], "clause_type": ct, "extracted": extracted}
    pos = backend.position(ct) if ct != "other" else None
    if pos is None:
        return {**base, "position_met": "n/a", "verdict": "compliant", "severity": "low",
                "rationale": "No playbook position for this clause type; nothing to test against.",
                "suggested_redline": "", "citations": [clause_cite]}

    met, failed = evaluate(pos["tiers"], extracted, ctx)
    posture = backend.client_posture(contract["client"], ct, as_of)
    if posture:
        posture = {**posture, "client": contract["client"],
                   "breach": not all(check(k, v, extracted, ctx)[0] for k, v in posture["params"].items())}
    breach = bool(posture and posture["breach"])
    deviation = breach or met not in ("preferred", "fallback")
    cites = [clause_cite, pos["citation"]] + ([posture["citation"]] if posture else [])
    if deviation:
        cites += _precedent_citations(ct, met, pos, as_of, doc["contract_id"], backend)
    finding = {**base, "position_met": met, "verdict": "deviation" if deviation else "compliant",
               "severity": _severity(ct, met, breach) if deviation else "low",
               "rationale": _rationale(clause, met, failed, posture),
               "suggested_redline": _redline(pos, met, posture) if deviation else "", "citations": cites}
    if deviation and llm is not None:
        _llm_wording(llm, finding, pos, posture)
    return finding


def _llm_wording(llm, finding, pos, posture):
    facts = {"clause_type": finding["clause_type"], "position_met": finding["position_met"],
             "verdict": finding["verdict"], "severity": finding["severity"], "extracted": finding["extracted"],
             "firm_fallback": pos["tiers"]["fallback"]["text"], "firm_walk_away": pos["tiers"]["walk_away"]["text"],
             "client_posture": describe(posture["params"]) if posture else None,
             "draft_rationale": finding["rationale"], "draft_redline": finding["suggested_redline"]}
    reply = llm.json("You write the rationale and suggested redline for one contract finding, in plain English, "
                     "at most two sentences each. Keep every fact in the input. Do not change the verdict, the "
                     "severity or the position. Reply JSON: {\"rationale\": \"...\", \"suggested_redline\": \"...\"}.",
                     json.dumps(facts))
    finding["rationale"] = reply.get("rationale") or finding["rationale"]
    if finding["suggested_redline"]:
        finding["suggested_redline"] = reply.get("suggested_redline") or finding["suggested_redline"]


def _missing_clause(ct, doc, contract, pos, as_of):
    fallback = pos["tiers"]["fallback"]["text"]
    return {"review_id": f"{doc['contract_id']}@{doc['version']}/{as_of}", "contract_id": doc["contract_id"],
            "version": doc["version"], "clause_id": None, "clause_type": ct, "extracted": {},
            "position_met": "missing", "verdict": "missing",
            "severity": "high" if ct in CRITICAL else "medium",
            "rationale": f"No {taxonomy()[ct]['label'].lower()} clause ({ct}) in this document.",
            "suggested_redline": f"Insert a clause meeting the firm fallback: {fallback}",
            "citations": [pos["citation"]]}


def review_document(doc, contract, backend, as_of, llm=None):
    """doc is the extract stage output. Returns findings in document order, then any missing playbook clauses."""
    findings = [_review_clause(c, doc, contract, backend, as_of, llm) for c in doc["clauses"]]
    present = {c["clause_type"] for c in doc["clauses"]}
    for ct in taxonomy():
        if ct == "other" or ct in present:
            continue
        pos = backend.position(ct)
        if pos:
            findings.append(_missing_clause(ct, doc, contract, pos, as_of))
    return findings
