"""Stage 2: clause -> clause_type (one id from ontology/clauses.json).

Rules first. Each taxonomy entry is scored against the heading:
  3 exact label, 2 exact synonym, 1.5 a synonym inside the heading, 1.2 the label inside the heading,
  1 every heading word appears in the label or synonyms, 0.5 at least 60% of the heading words do.
A tie between two different types is ambiguous and goes to the LLM when one is configured.
A clause that confirms an earlier section "without change" (amendments) is "other", whatever its heading.
"""
import re

from .common import taxonomy

STOP = {"and", "of", "the", "for", "on", "to", "in", "a", "an", "or"}
NO_CHANGE = re.compile(r"^Sections? [^:]*?\b(is|are) confirmed without change\b", re.I)


def _norm(s):
    return re.sub(r"\s+", " ", s.lower().replace("’", "'")).strip(" .")


def _words(s):
    return {w for w in re.findall(r"[a-z0-9][a-z0-9/\-]*", s.lower()) if w not in STOP}


def score(heading, entry):
    h, hw = _norm(heading), _words(heading)
    label = _norm(entry["label"])
    syns = [_norm(s) for s in entry["synonyms"]]
    if h == label:
        return (3, 1.0)
    if h in syns:
        return (2, 1.0)
    if any(s in h for s in syns):
        return (1.5, 1.0)
    if label in h:
        return (1.2, 1.0)
    pool = _words(entry["label"]).union(*[_words(s) for s in syns]) if syns else _words(entry["label"])
    cover = len(hw & pool) / len(hw) if hw else 0.0
    if cover == 1.0:
        return (1.0, cover)
    if cover >= 0.6:
        return (0.5, cover)
    return (0.0, cover)


def rule_classify(heading, text, types):
    """Return (clause_type, method). method is rule, rule-cue, rule-default or tie."""
    if NO_CHANGE.match(text) and ":" not in text:
        return "other", "rule-cue"
    ranked = sorted(((score(heading, types[t]), t) for t in types), reverse=True)
    (best, t1), (second, _) = ranked[0], ranked[1]
    if best[0] < 0.5:
        return "other", "rule-default"
    if best == second:
        return t1, "tie"
    return t1, "rule"


def _llm_classify(llm, clause, types):
    menu = "\n".join(f"- {t}: {e['definition']}" for t, e in types.items())
    reply = llm.json(
        "You classify contract clauses into exactly one clause_type from the list. Reply as JSON: {\"clause_type\": \"...\"}.",
        f"Clause heading: {clause['heading']}\nClause text: {clause['text'][:1200]}\n\nclause_type options:\n{menu}")
    t = reply.get("clause_type")
    return t if t in types else "other"


def classify(doc, llm=None):
    """Add clause_type and classified_by to every clause of a parsed document."""
    types = taxonomy()
    out = []
    for clause in doc["clauses"]:
        ct, method = rule_classify(clause["heading"], clause["text"], types)
        if method == "tie" and llm is not None:
            ct, method = _llm_classify(llm, clause, types), "llm"
        out.append({**clause, "clause_type": ct, "classified_by": method})
    return {**doc, "clauses": out}
