"""Attribute extraction. The attributes come from the ontology (key and datatype of each PROPERTY page); this module
only finds their values in clause text, with one rule per key. Stdlib only.

A flag is True when the clause says so and False when it does not. A term the clause may leave unsaid
(yes_or_none) is None when silent. A number or string is None when the text does not state it. The LLM, if any,
fills only the values the rules left empty.
"""
import re

DATE_RANGE = r"\b(\d+)\s+(hours|days)\b"


def _num(pattern, scale=1):
    rx = re.compile(pattern, re.I)

    def rule(text, ctx):
        m = rx.search(text)
        if not m:
            return None
        v = float(m.group(1).replace(",", "")) * scale
        return int(v) if v == int(v) else v
    return rule


def _text(pattern):
    rx = re.compile(pattern, re.I)

    def rule(text, ctx):
        m = rx.search(text)
        return m.group(1).strip() if m else None
    return rule


def _flag(pattern):
    rx = re.compile(pattern, re.I)
    return lambda text, ctx: bool(rx.search(text))


def _yes_or_none(pattern):
    rx = re.compile(pattern, re.I)
    return lambda text, ctx: True if rx.search(text) else None


def _gated(gate, rule):
    """Only extract when the gate attribute holds, e.g. a notice period exists only if the customer has the right."""
    return lambda text, ctx: rule(text, ctx) if RULES[gate](text, ctx) else None


def _hours(text, ctx):
    m = re.search(DATE_RANGE, text, re.I)
    if not m:
        return None
    n = int(m.group(1))
    return n if m.group(2).lower() == "hours" else n * 24


def _fee_months(text, ctx):
    if re.search(r"No termination fee", text, re.I):
        return 0
    m = re.search(r"termination fee of (\d+(?:\.\d+)?) months?' fees", text, re.I)
    return float(m.group(1)) if m else None


RULES = {
    "cap_pct_tcv": _num(r"limited to (\d+(?:\.\d+)?)% of the Total Contract Value"),
    "cap_amount_usd": _num(r"\$([\d,]+)"),
    "cap_months_fees": _num(r"in the (\d+) months? before"),
    "confidentiality_carved_out": _flag(r"do not apply to breach of Section 7"),
    "data_breach_carved_out": _flag(r"or to data breach claims"),
    "ip_indemnity": _flag(r"indemnify Customer against third-party claims that the Services infringe"),
    "data_indemnity": _flag(r"indemnify Customer[^.]*data breach"),
    "survival_years": _num(r"continue for (\d+) years"),
    "breach_notice_hours": _hours,
    "certification": _text(r"certified under ([^.]+)\."),
    "annual_independent_assessment": _yes_or_none(r"annual(?:ly)? independent (?:security )?assessment"),
    "availability_pct": _num(r"at least (\d+(?:\.\d+)?)% of the time"),
    "max_credit_pct_fees": _num(r"up to (\d+)% of the monthly fees"),
    "initial_term_months": _num(r"Initial Term is (\d+) months"),
    "auto_renew": _flag(r"renews automatically"),
    "nonrenewal_notice_days": _num(r"non-renewal at least (\d+) days"),
    "customer_right": _flag(r"Customer may terminate this Agreement for convenience"),
    "notice_days": _gated("customer_right", _num(r"(\d+) days' written notice")),
    "fee_months_fees": _gated("customer_right", _fee_months),
    "cure_period_days": _num(r"does not cure it within (\d+) days"),
    "payment_days": _num(r"within (\d+) days after the invoice date"),
    "annual_increase_pct": _num(r"no more than (\d+(?:\.\d+)?)%"),
    "customer_owns_outputs": _flag(r"Customer owns [^.]*outputs"),
    "customer_owns_customer_data": _flag(r"Customer owns Customer Data"),
    "perpetual_licence_to_outputs": _yes_or_none(r"perpetual(?:ly)? licen[cs]e"),
    "audit_right": _flag(r"Customer may audit"),
    "audit_notice_days": _num(r"on (\d+) days' written notice"),
    "cyber_insurance_usd": _num(r"limits of at least \$([\d,]+)"),
    "vendor_assignment_requires_consent": _flag(r"may not assign"),
    "affiliate_exception_on_notice": _flag(r"assign to an Affiliate\b[^.]*on written notice"),
    "successor_exception": _flag(r"successor"),
    "subcontracting_consent_required": _flag(r"may not subcontract[^.]*without Customer's prior written consent"),
    "subcontracting_notice_days": _num(r"(\d+) days' prior written notice"),
    "vendor_remains_liable": _flag(r"remains responsible"),
    "jurisdiction": _text(r"laws of the State of ([A-Z][A-Za-z ]+?)[,.]"),
    "forum": lambda text, ctx: (lambda s: f"courts of {s}" if s else None)(
        _text(r"courts located in ([A-Z][A-Za-z ]+?)\.")(text, ctx)),
    "notice_method": _text(r"sent by (email|courier|post)"),
}

# Derived from other values and the document context, not from the text.
DERIVED = {
    "is_vendor_home_state": lambda values, ctx: (values["jurisdiction"] == ctx.get("vendor_home_state")
                                                 if values.get("jurisdiction") and ctx.get("vendor_home_state") else None),
}

HINT = {
    "fee_months_fees": "Months of fees payable on termination for convenience. Use 0 when no fee is payable. "
                       "Null when the customer has no right to terminate for convenience.",
    "notice_days": "Notice the customer gives to terminate for convenience. Null when the customer has no such right.",
}


def document_context(preamble):
    """Facts from the parties block that rules need, e.g. the vendor's state of organisation."""
    m = re.search(r"\ba ([A-Z][a-z]+(?: [A-Z][a-z]+)?) (?:corporation|company|limited liability company)\s*\(Vendor\)",
                  preamble)
    return {"vendor_home_state": m.group(1) if m else None}


def _llm_fill(llm, clause_text, clause_id, heading, keys):
    reply = llm.json(
        "Extract contract terms from the clause. Reply as JSON with exactly these keys: " + ", ".join(keys) + ". "
        "Use null when the clause does not state the value. Numbers are plain numbers (no units), booleans are true "
        "or false, strings are short phrases. " + " ".join(HINT.get(k, "") for k in keys),
        f"Clause {clause_id} ({heading}):\n{clause_text[:1500]}")
    return {k: reply.get(k) for k in keys}


def extract_clause(text, attributes, ctx=None, llm=None, clause_id="", heading=""):
    """attributes is {key: datatype} from the ontology. Returns {key: value}, None where nothing was found."""
    ctx = ctx or {}
    values = {k: RULES[k](text, ctx) if k in RULES else None for k in attributes}
    for k in attributes:
        if k in DERIVED:
            values[k] = DERIVED[k](values, ctx)
    empty = [k for k, v in values.items() if v is None and k not in DERIVED]
    if empty and llm is not None:
        values.update({k: v for k, v in _llm_fill(llm, text, clause_id, heading, empty).items() if v is not None})
    return values
