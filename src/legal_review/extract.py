"""Stage 3: clause -> typed attributes (the "attributes" of each taxonomy entry).

Deterministic regular expressions first. Attributes the rules cannot find (value None) go to the LLM when one is
configured. Boolean attributes are decided by a positive pattern, so they are True or False, never None.
Document-level context (the vendor's home state, from the parties block) is passed to rules that need it.
"""
import re

from .common import taxonomy


def _first(pattern, cast=str):
    rx = re.compile(pattern, re.I)

    def rule(text, ctx):
        m = rx.search(text)
        return cast(m.group(1)) if m else None
    return rule


def _num(pattern, scale=1):
    def cast(s):
        v = float(s.replace(",", "")) * scale
        return int(v) if v == int(v) else v
    return _first(pattern, cast)


def _flag(pattern):
    rx = re.compile(pattern, re.I)
    return lambda text, ctx: bool(rx.search(text))


def _hours(text, ctx):
    m = re.search(r"within (\d+) (hours|days)", text, re.I)
    if not m:
        return None
    n = int(m.group(1))
    return n if m.group(2).lower() == "hours" else n * 24


def _termination_convenience(attr):
    customer_right = _flag(r"Customer may terminate this Agreement for convenience")

    def rule(text, ctx):
        if attr == "customer_right":
            return customer_right(text, ctx)
        if not customer_right(text, ctx):
            return None  # a notice period or fee only exists where the customer holds the right
        if attr == "notice_days":
            return _num(r"(\d+) days' written notice")(text, ctx)
        if re.search(r"No termination fee", text, re.I):
            return "none"
        return _first(r"termination fee of ([^.]+)\.")(text, ctx)
    return rule


RULES = {
    "indemnity_cap": {"cap_pct_tcv": _num(r"limited to (\d+(?:\.\d+)?)% of the Total Contract Value"),
                      "cap_amount_usd": _num(r"\$([\d,]+)")},
    "limitation_of_liability": {"cap_months_fees": _num(r"in the (\d+) months? before")},
    "liability_carve_outs": {"confidentiality_carved_out": _flag(r"do not apply to breach of Section 7"),
                             "data_breach_carved_out": _flag(r"or to data breach claims")},
    "indemnification": {"ip_indemnity": _flag(r"indemnify Customer against third-party claims that the Services infringe"),
                        "data_indemnity": _flag(r"indemnify Customer[^.]*data breach")},
    "confidentiality": {"survival_years": _num(r"continue for (\d+) years")},
    "data_protection": {"breach_notice_hours": _hours},
    "security": {"certification": _first(r"certified under ([^.]+)\.")},
    "service_levels": {"availability_pct": _num(r"at least (\d+(?:\.\d+)?)% of the time")},
    "service_credits": {"max_credit_pct_fees": _num(r"up to (\d+)% of the monthly fees")},
    "term_and_renewal": {"initial_term_months": _num(r"Initial Term is (\d+) months"),
                         "auto_renew": _flag(r"renews automatically"),
                         "nonrenewal_notice_days": _num(r"non-renewal at least (\d+) days")},
    "termination_for_convenience": {a: _termination_convenience(a) for a in ("customer_right", "notice_days", "fee")},
    "termination_for_cause": {"cure_period_days": _num(r"does not cure it within (\d+) days")},
    "payment_terms": {"payment_days": _num(r"within (\d+) days after the invoice date")},
    "price_changes": {"annual_increase_pct_max": _num(r"no more than (\d+(?:\.\d+)?)%")},
    "ip_ownership": {"customer_owns_outputs": _flag(r"Customer owns [^.]*outputs")},
    "audit_rights": {"audit_right": _flag(r"Customer may audit"),
                     "audit_notice_days": _num(r"on (\d+) days' written notice")},
    "insurance": {"cyber_insurance_usd": _num(r"limits of at least \$([\d,]+)")},
    "assignment": {"vendor_assignment_requires_consent": _flag(r"may not assign"),
                   "affiliate_exception_on_notice": _flag(r"assign to an Affiliate\b[^.]*on written notice"),
                   "successor_exception": _flag(r"successor")},
    "subcontracting": {"subcontracting_consent_required": _flag(r"may not subcontract[^.]*without Customer's prior written consent"),
                       "subcontracting_notice_days": _num(r"(\d+) days' prior written notice"),
                       "vendor_remains_liable": _flag(r"remains responsible")},
    "governing_law": {"jurisdiction": _first(r"laws of the State of ([A-Z][A-Za-z ]+?)[,.]")},
    "dispute_resolution": {"forum": lambda text, ctx: (lambda s: f"courts of {s}" if s else None)(
        _first(r"courts located in ([A-Z][A-Za-z ]+?)\.")(text, ctx))},
    "notices": {"notice_method": _first(r"sent by (email|courier|post)")},
}


def document_context(preamble):
    """Facts from the parties block that rules need, e.g. the vendor's state of organisation."""
    m = re.search(r"\ba ([A-Z][a-z]+(?: [A-Z][a-z]+)?) (?:corporation|company|limited liability company)\s*\(Vendor\)",
                  preamble)
    return {"vendor_home_state": m.group(1) if m else None}


HINTS = {
    "termination_for_convenience": "The notice period and fee are the customer's, and apply only if the customer "
                                   "holds the right to terminate for convenience. Otherwise return null for both.",
    "subcontracting": "Report only what the clause states about subcontracting and the vendor's liability.",
}


def _llm_fill(llm, clause, attrs):
    """Ask the LLM for the attributes the rules left empty. Returns {attr: value}."""
    keys = ", ".join(attrs)
    reply = llm.json(
        "Extract contract terms from the clause. Reply as JSON with exactly these keys: " + keys + ". "
        "Use null when the clause does not state the value. Numbers are plain numbers (no units), "
        "booleans are true or false, strings are short phrases. " + HINTS.get(clause["clause_type"], ""),
        f"Clause {clause['clause_id']} ({clause['heading']}):\n{clause['text'][:1500]}")
    return {a: reply.get(a) for a in attrs}


def extract_clause(clause, ctx, llm=None):
    attrs = taxonomy().get(clause["clause_type"], {}).get("attributes", {})
    rules = RULES.get(clause["clause_type"], {})
    values = {a: rules[a](clause["text"], ctx) if a in rules else None for a in attrs}
    by = "rule"
    empty = [a for a, v in values.items() if v is None]
    if empty and llm is not None:
        values.update({k: v for k, v in _llm_fill(llm, clause, empty).items() if v is not None})
        by = "rule+llm"
    return values, by


def extract(doc, llm=None):
    ctx = document_context(doc.get("preamble", ""))
    out = []
    for clause in doc["clauses"]:
        values, by = extract_clause(clause, ctx, llm)
        out.append({**clause, "extracted": values, "extracted_by": by})
    return {**doc, "context": ctx, "clauses": out}
