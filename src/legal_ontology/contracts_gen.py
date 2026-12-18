"""Deterministic synthetic contract corpus: DOCX, PDF and ground-truth clauses from one structure.

Fictional parties only. Run from src/:
  uv run --with python-docx --with reportlab python -m legal_ontology.contracts_gen

Writes:
  data/contracts/contracts.json                 one row per contract version (README.md)
  data/contracts/<contract_id>/<version>.docx   python-docx, numbered Heading styles
  data/contracts/<contract_id>/<version>.pdf    reportlab, same text and numbered headings
  eval/contracts_truth.json                     ground-truth clauses (clause_id, heading, type, attributes, text)

Clause ids are the section numbers as printed ("12.2"). A top-level section with sub-clauses is a
heading only; its sub-clauses are the classified clauses. Every value in `attributes` is the value
printed in the text, so the ground truth and the documents cannot drift apart.
"""
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "contracts"
EVAL = ROOT / "eval"
FIXED = datetime(2026, 1, 1, 0, 0, 0)   # fixed timestamps keep DOCX and PDF bytes identical across runs
AUTHOR = "Example Law LLP (synthetic)"


def money(n):
    return f"${n:,}"


def leaf(cid, heading, ctype, attrs, text):
    return {"id": cid, "heading": heading, "type": ctype, "attrs": attrs, "text": text}


def parent(cid, heading, children):
    return {"id": cid, "heading": heading, "children": children}


# --------------------------------------------------------------------------------------------
# Master and vendor services agreement skeleton (20 numbered sections). Parameters carry both the
# human text and the typed value the reviewer should extract, so ground truth is printed in the text.
# --------------------------------------------------------------------------------------------

def msa_sections(p):
    cap_amt = p["tcv"] * p["cap_pct"] // 100
    S = []
    S.append(leaf("1", "Definitions", "other", {},
                  "Customer Data means all data, including personal data, that Customer or its users submit to the Services. "
                  "Confidential Information means non-public information disclosed by one party to the other that is marked as confidential "
                  "or would reasonably be understood to be confidential. Security Incident means unauthorised access to, or loss, alteration "
                  f"or disclosure of, Customer Data. Services means the services described in the Order Forms. Total Contract Value means the "
                  f"fees payable over the Initial Term, which is {money(p['tcv'])}."))
    S.append(leaf("2", "Services", "other", {},
                  "Vendor will provide the Services to Customer in accordance with this Agreement and each Order Form. Vendor will perform "
                  "the Services in a professional and workmanlike manner, consistent with the service description in the Order Form."))
    S.append(parent("3", "Service levels", [
        leaf("3.1", "Availability", "service_levels", {"availability_pct": p["avail"]},
             f"Vendor will make the production Services available at least {p['avail']}% of the time in each calendar month, excluding "
             "scheduled maintenance that Vendor notifies to Customer at least 48 hours in advance."),
        leaf("3.2", "Service credits", "service_credits", {"max_credit_pct_fees": p["credit"]},
             "If availability in a calendar month falls below the commitment in Section 3.1, Vendor will credit Customer up to "
             f"{p['credit']}% of the monthly fees for that month. Service credits are Customer's sole and exclusive remedy for "
             "availability failures."),
    ]))
    S.append(parent("4", "Fees and payment", [
        leaf("4.1", "Payment terms", "payment_terms", {"payment_days": p["pay_days"]},
             f"Customer will pay each undisputed invoice within {p['pay_days']} days after the invoice date. Customer may withhold "
             "amounts it disputes in good faith and will notify Vendor of the dispute."),
        leaf("4.2", "Price changes", "price_changes", {"annual_increase_pct": p["price_pct"]},
             ("Vendor may change the fees on 60 days' written notice to Customer, including by an increase at any time, and there is no "
              "cap on the amount of any increase.") if p["price_pct"] is None else
             f"Fees may increase once in each contract year by no more than {p['price_pct']}%. Any other change to the fees requires "
             "Customer's written consent."),
    ]))
    if p["auto"]:
        term_text = (f"The Initial Term is {p['term_months']} months from the Effective Date. This Agreement then renews automatically for "
                     "successive 12-month periods unless Customer gives written notice of non-renewal at least "
                     f"{p['nonrenewal']} days before the end of the then-current term.")
        term_attrs = {"initial_term_months": p["term_months"], "auto_renew": True, "nonrenewal_notice_days": p["nonrenewal"]}
    else:
        term_text = (f"The Initial Term is {p['term_months']} months from the Effective Date. This Agreement does not renew automatically "
                     "and ends at the end of the Initial Term unless the parties sign a written renewal.")
        term_attrs = {"initial_term_months": p["term_months"], "auto_renew": False, "nonrenewal_notice_days": None}
    S.append(leaf("5", "Term and renewal", "term_and_renewal", term_attrs, term_text))
    S.append(parent("6", "Termination", [
        (leaf("6.1", "Termination for convenience", "termination_for_convenience",
              {"customer_right": True, "notice_days": p["t4c_notice"], "fee_months_fees": 0 if p["t4c_fee"] == "none" else p["t4c_fee"]},
              f"Customer may terminate this Agreement for convenience on {p['t4c_notice']} days' written notice to Vendor. "
              + ("No termination fee is payable." if p["t4c_fee"] == "none" else f"Customer will pay a termination fee of {p['t4c_fee']}."))
         if p["t4c"] else
         leaf("6.1", "Termination for convenience", "termination_for_convenience",
              {"customer_right": False, "notice_days": None, "fee_months_fees": None},
              "Only Vendor may terminate this Agreement for convenience, on 90 days' written notice. Customer has no right to terminate "
              "this Agreement for convenience.")),
        leaf("6.2", "Termination for cause", "termination_for_cause", {"cure_period_days": p["cure"]},
             "Either party may terminate this Agreement on written notice if the other party commits a material breach and does not cure "
             f"it within {p['cure']} days after receiving written notice describing the breach."),
    ]))
    S.append(leaf("7", "Confidentiality", "confidentiality", {"survival_years": p["survival"]},
                  "Each party will protect the other party's Confidential Information with at least reasonable care and will use it only to "
                  f"perform this Agreement. These obligations continue for {p['survival']} years after this Agreement ends."))
    S.append(parent("8", "Data protection and security", [
        leaf("8.1", "Data protection", "data_protection", {"breach_notice_hours": p["breach_hours"]},
             f"Vendor will notify Customer of any Security Incident affecting Customer Data {p['breach_text']}, and will give Customer "
             "the information it reasonably needs to meet its legal reporting duties."),
        (leaf("8.2", "Security controls", "security", {"certification": p["cert"]},
              f"Vendor will maintain an information security program covering the Services and will keep its controls certified under "
              f"{p['cert']}. Vendor will provide the current audit report to Customer on request.")
         if p["cert"] else
         leaf("8.2", "Security controls", "security", {"certification": None},
              "Vendor maintains administrative, physical and technical safeguards that it considers consistent with industry practice.")),
    ]))
    if p["audit"]:
        S.append(leaf("9", "Audit rights", "audit_rights", {"audit_right": True, "audit_notice_days": p["audit_days"]},
                      "Customer may audit Vendor's compliance with this Agreement once in each contract year, on "
                      f"{p['audit_days']} days' written notice, during business hours."))
    else:
        S.append(leaf("9", "Audit rights", "audit_rights", {"audit_right": False, "audit_notice_days": None},
                      "Vendor will not permit audits of its facilities, systems or records by Customer. On request, Vendor will provide a "
                      "summary of its most recent third-party audit report."))
    if p["outputs_owned"]:
        S.append(leaf("10", "Intellectual property and data ownership", "ip_ownership", {"customer_owns_outputs": True},
                      "As between the parties, Customer owns Customer Data and all outputs generated for Customer by the Services. Vendor "
                      "owns its platform and tools."))
    else:
        S.append(leaf("10", "Intellectual property and data ownership", "ip_ownership", {"customer_owns_outputs": False},
                      "Customer owns Customer Data. Vendor owns all outputs and derived data, and grants Customer a perpetual licence to use "
                      "them for its internal business."))
    S.append(leaf("11", "Insurance", "insurance", {"cyber_insurance_usd": p["insurance"]},
                  "During the Term and for two years after it ends, Vendor will maintain cyber liability insurance with limits of at least "
                  f"{money(p['insurance'])} per claim, and will provide a certificate of insurance on request."))
    S.append(parent("12", "Liability", [
        leaf("12.1", "Limitation of liability", "limitation_of_liability", {"cap_months_fees": p["cap_months"]},
             "Except as stated in Section 12.3, each party's total liability under this Agreement is limited to the fees paid or payable "
             f"under this Agreement in the {p['cap_months']} months before the event giving rise to the claim."),
        leaf("12.2", "Vendor indemnity cap", "indemnity_cap",
             {"cap_pct_tcv": p["cap_pct"], "cap_amount_usd": cap_amt},
             "Vendor's total liability for claims arising from a data breach of Customer Data is limited to "
             f"{p['cap_pct']}% of the Total Contract Value, which is {money(cap_amt)} on the current TCV."),
        leaf("12.3", "Liability carve-outs", "liability_carve_outs",
             {"confidentiality_carved_out": p["carve_conf"], "data_breach_carved_out": p["carve_data"]},
             carve_text(p)),
    ]))
    S.append(leaf("13", "Indemnification", "indemnification", {"ip_indemnity": p["ip_ind"], "data_indemnity": p["data_ind"]},
                  "Vendor will indemnify Customer against third-party claims that the Services infringe a third party's intellectual "
                  "property rights. " + ("Vendor will also indemnify Customer against third-party claims arising from a data breach caused by "
                                         "Vendor. " if p["data_ind"] else "Data breach claims are addressed in Section 12.")))
    S.append(parent("14", "Assignment and subcontracting", [
        leaf("14.1", "Assignment", "assignment",
             {"vendor_assignment_requires_consent": p["assign_consent"], "affiliate_exception_on_notice": p["assign_aff"],
              "successor_exception": p["assign_succ"]},
             assign_text(p)),
        leaf("14.2", "Subcontracting", "subcontracting",
             {"subcontracting_consent_required": p["subcon_consent"], "subcontracting_notice_days": p["subcon_notice"],
              "vendor_remains_liable": p["subcon_liable"]},
             subcon_text(p)),
    ]))
    S.append(leaf("15", "Force majeure", "force_majeure", {},
                  "Neither party is liable for delay or failure caused by events beyond its reasonable control, provided it gives prompt "
                  "notice and uses reasonable efforts to resume performance. A failure by a subcontractor is not an event beyond control "
                  "unless the subcontractor is itself affected by such an event."))
    S.append(leaf("16", "Notices", "notices", {"notice_method": "email"},
                  "Notices must be in writing and sent by email to the notice addresses in the Order Form. Notices of breach or termination "
                  "must also be sent by courier to the signatory's address. A notice sent by email is effective on the next business day "
                  "after it is sent."))
    S.append(leaf("17", "Governing law", "governing_law", {"jurisdiction": p["gov_law"]},
                  f"This Agreement is governed by the laws of the State of {p['gov_law']}, without regard to its conflict of laws rules."))
    S.append(leaf("18", "Dispute resolution", "dispute_resolution", {"forum": f"courts of {p['gov_law']}"},
                  "The parties will first refer any dispute to senior executives, who will meet within 30 days. Any dispute not resolved in "
                  f"that time is subject to the exclusive jurisdiction of the state and federal courts located in {p['gov_law']}."))
    S.append(leaf("19", "General", "other", {},
                  "This Agreement may be amended only by a written instrument signed by both parties. A waiver is effective only if it is in "
                  "writing. If any provision is unenforceable, the remaining provisions continue in effect."))
    S.append(leaf("20", "Entire agreement and order of precedence", "other", {},
                  "This Agreement, its Order Forms and its Schedules are the entire agreement between the parties on their subject matter. "
                  "If they conflict, this Agreement prevails over the Order Forms unless an Order Form refers by number to the clause it "
                  "overrides."))
    return S


def carve_text(p):
    if p["carve_conf"] and p["carve_data"]:
        return ("The limits in Sections 12.1 and 12.2 do not apply to breach of Section 7 (Confidentiality) or to data breach claims.")
    if p["carve_conf"]:
        return ("The limits in Sections 12.1 and 12.2 do not apply to breach of Section 7 (Confidentiality). Data breach claims remain "
                "subject to Section 12.2.")
    return ("The limits in Sections 12.1 and 12.2 apply to all claims, including claims for breach of Section 7 (Confidentiality) and "
            "Section 8 (Data protection and security).")


def assign_text(p):
    if not p["assign_consent"]:
        return ("Vendor may assign this Agreement, in whole or in part, to any person without Customer's consent.")
    exceptions = []
    if p["assign_aff"]:
        exceptions.append("an Affiliate")
    if p["assign_succ"]:
        exceptions.append("a successor to all or substantially all of its business")
    text = "Vendor may not assign this Agreement without Customer's prior written consent"
    if exceptions:
        text += ", except that Vendor may assign to " + " or ".join(exceptions) + " on written notice to Customer"
    return text + "."


def subcon_text(p):
    if p["subcon_consent"]:
        return ("Vendor may not subcontract any material part of the Services without Customer's prior written consent.")
    if p["subcon_notice"] is None:
        return ("Vendor may subcontract any part of the Services to any third party without notice to, or consent from, Customer. "
                "Vendor remains responsible for its subcontractors.")
    return (f"Vendor may subcontract any part of the Services to a third party on {p['subcon_notice']} days' prior written notice to "
            "Customer. Vendor remains responsible for the acts and omissions of its subcontractors.")


def amendment_sections(p):
    """Amendment No. 1: sections 3.1 and 3.2 change the agreement; the rest confirm it. 16 numbered sections."""
    S = []
    S.append(leaf("1", "Background", "other", {},
                  "The parties entered into the Master Services Agreement in the form of draft v2 dated 2026-04-10 (the Agreement). The "
                  "parties now amend the Agreement as set out in this Amendment No. 1."))
    S.append(leaf("2", "Definitions and interpretation", "other", {},
                  "Capitalised terms have the meanings given in the Agreement. A reference to a Section is a reference to a Section of the "
                  "Agreement."))
    S.append(parent("3", "Amendment to Section 12 (Liability)", [
        leaf("3.1", "Vendor indemnity cap", "indemnity_cap", {"cap_pct_tcv": 15, "cap_amount_usd": 1800000},
             "Section 12.2 is replaced with the following: Vendor's total liability for claims arising from a data breach of Customer Data is "
             "limited to 15% of the Total Contract Value, which is $1,800,000."),
        leaf("3.2", "Confidentiality carve-out", "liability_carve_outs",
             {"confidentiality_carved_out": True, "data_breach_carved_out": False},
             "The following sentence is added at the end of Section 12.3: The limits in Sections 12.1 and 12.2 do not apply to breach of "
             "Section 7 (Confidentiality)."),
        leaf("3.3", "Limitation of liability", "limitation_of_liability", {"cap_months_fees": 12},
             "Section 12.1 is confirmed without change: each party's liability is limited to the fees paid or payable in the 12 months "
             "before the event giving rise to the claim."),
    ]))
    confirmations = [
        ("4", "Service levels", "Section 3 (Service levels) is confirmed without change."),
        ("5", "Fees and payment", "Section 4 (Fees and payment) is confirmed without change."),
        ("6", "Term and renewal", "Section 5 (Term and renewal) is confirmed without change."),
        ("7", "Termination", "Section 6 (Termination) is confirmed without change."),
        ("8", "Confidentiality", "Section 7 (Confidentiality) is confirmed without change, subject to the carve-out in Section 12.3 as "
                                 "amended by this Amendment."),
        ("9", "Data protection and security", "Section 8 (Data protection and security) is confirmed without change."),
        ("10", "Audit rights", "Section 9 (Audit rights) is confirmed without change."),
        ("11", "Intellectual property and data ownership", "Section 10 is confirmed without change."),
        ("12", "Insurance", "Section 11 (Insurance) is confirmed without change."),
        ("13", "Indemnification and assignment", "Sections 13 and 14 are confirmed without change."),
        ("14", "Force majeure, notices and governing law", "Sections 15, 16 and 17 are confirmed without change."),
        ("15", "Dispute resolution and general terms", "Sections 18, 19 and 20 are confirmed without change."),
    ]
    for cid, heading, text in confirmations:
        S.append(leaf(cid, heading, "other", {}, text))
    S.append(leaf("16", "Effect of this Amendment", "other", {},
                  "Except as amended by this Amendment No. 1, the Agreement remains in full force and effect. If this Amendment conflicts "
                  "with the Agreement, this Amendment prevails."))
    return S


# --------------------------------------------------------------------------------------------
# Documents. Parameters are fictional; state names are used only for governing law.
# --------------------------------------------------------------------------------------------

KESTREL_V1 = dict(
    customer="Kestrel Logistics, Inc.", vendor="Orbis Cloud, Inc.", vendor_state="California", tcv=12000000, term_months=36,
    avail=99.9, credit=3, pay_days=30, price_pct=None, auto=True, nonrenewal=180, t4c=False, t4c_notice=None, t4c_fee=None,
    cure=30, survival=3, breach_text="without undue delay", breach_hours=None, cert=None, audit=False, audit_days=None,
    outputs_owned=True, insurance=1000000, cap_months=3, cap_pct=5, carve_conf=False, carve_data=False, ip_ind=True,
    data_ind=False, assign_consent=False, assign_aff=False, assign_succ=False, subcon_consent=False, subcon_notice=30,
    subcon_liable=True, gov_law="California")

KESTREL_V2 = dict(
    KESTREL_V1, vendor_state="California", gov_law="New York", credit=10, pay_days=45, price_pct=3, nonrenewal=60, t4c=True,
    t4c_notice=90, t4c_fee="none", survival=5, breach_text="within 72 hours after Vendor becomes aware of it", breach_hours=72,
    cert="SOC 2 Type II", audit=True, audit_days=30, insurance=2000000, cap_months=12, cap_pct=10, assign_consent=True,
    assign_aff=True, assign_succ=False)

KESTREL_EXECUTED = dict(KESTREL_V2, cap_pct=15, carve_conf=True)

TIDEWATER = dict(
    customer="Tidewater Foods, Inc.", vendor="Quarry Lane Software, Inc.", vendor_state="Delaware", tcv=6500000, term_months=36,
    avail=99.9, credit=10, pay_days=45, price_pct=5, auto=True, nonrenewal=60, t4c=True, t4c_notice=90, t4c_fee="none", cure=30,
    survival=5, breach_text="within 72 hours after Vendor becomes aware of it", breach_hours=72, cert="SOC 2 Type II", audit=True,
    audit_days=30, outputs_owned=True, insurance=3000000, cap_months=12, cap_pct=12, carve_conf=True, carve_data=False,
    ip_ind=True, data_ind=False, assign_consent=True, assign_aff=True, assign_succ=False, subcon_consent=False,
    subcon_notice=30, subcon_liable=True, gov_law="New York")

COBALT = dict(
    customer="Cobalt Mobility, Inc.", vendor="Pelham Ridge Software, Inc.", vendor_state="Delaware", tcv=4200000, term_months=36,
    avail=99.95, credit=15, pay_days=45, price_pct=3, auto=False, nonrenewal=None, t4c=True, t4c_notice=90, t4c_fee="none",
    cure=15, survival=5, breach_text="within 24 hours after Vendor becomes aware of it", breach_hours=24,
    cert="SOC 2 Type II and ISO/IEC 27001", audit=True, audit_days=30, outputs_owned=True, insurance=5000000, cap_months=24,
    cap_pct=20, carve_conf=True, carve_data=True, ip_ind=True, data_ind=True, assign_consent=True, assign_aff=False,
    assign_succ=False, subcon_consent=True, subcon_notice=None, subcon_liable=True, gov_law="New York")

ALDER = dict(
    customer="Alder Health, Inc.", vendor="Corrin Ledger Analytics, Inc.", vendor_state="Nevada", tcv=2400000, term_months=36,
    avail=99.9, credit=10, pay_days=30, price_pct=10, auto=True, nonrenewal=120, t4c=True, t4c_notice=90, t4c_fee="none",
    cure=30, survival=5, breach_text="within 30 days after discovery", breach_hours=720, cert="SOC 2 Type II", audit=False,
    audit_days=None, outputs_owned=True, insurance=5000000, cap_months=3, cap_pct=8, carve_conf=False, carve_data=False,
    ip_ind=True, data_ind=False, assign_consent=True, assign_aff=True, assign_succ=True, subcon_consent=False,
    subcon_notice=None, subcon_liable=True, gov_law="Nevada")


def msa_doc(contract_id, version, matter_id, client, counterparty, title, paper, status, effective, supersedes, p,
            doc_title, parties, status_line=""):
    block = [
        parties,
        f"Effective date: {effective}",
        status_line,
    ]
    return {"contract_id": contract_id, "version": version, "matter_id": matter_id, "client": client,
            "counterparty": counterparty, "title": title, "paper": paper, "status": status, "effective_date": effective,
            "supersedes": supersedes, "doc_title": doc_title, "block": block, "sections": msa_sections(p)}


def build_documents():
    kv1 = msa_doc(
        "kestrel-orbis-msa", "v1", "M-2026-001", "Kestrel-Logistics", "Orbis Cloud",
        "Master services agreement: Kestrel Logistics and Orbis Cloud", "counterparty", "superseded", "2026-03-04", None,
        KESTREL_V1, "MASTER SERVICES AGREEMENT",
        "Between Kestrel Logistics, Inc. (Customer) and Orbis Cloud, Inc., a California corporation (Vendor).",
        )
    kv1["block"][2] = "Vendor draft v1 on Vendor paper. Superseded by draft v2."
    kv2 = msa_doc(
        "kestrel-orbis-msa", "v2", "M-2026-001", "Kestrel-Logistics", "Orbis Cloud",
        "Master services agreement: Kestrel Logistics and Orbis Cloud", "firm", "superseded", "2026-04-10", "v1",
        KESTREL_V2, "MASTER SERVICES AGREEMENT",
        "Between Kestrel Logistics, Inc. (Customer) and Orbis Cloud, Inc., a California corporation (Vendor).")
    kv2["block"][2] = "Firm draft v2. Superseded by Amendment No. 1."
    amend = {
        "contract_id": "kestrel-orbis-msa", "version": "amendment-1", "matter_id": "M-2026-001", "client": "Kestrel-Logistics",
        "counterparty": "Orbis Cloud", "title": "Amendment No. 1 to the Kestrel and Orbis master services agreement",
        "paper": "firm", "status": "executed", "effective_date": "2026-06-02", "supersedes": "v2",
        "doc_title": "AMENDMENT NO. 1 TO MASTER SERVICES AGREEMENT",
        "block": [
            "Between Kestrel Logistics, Inc. (Customer) and Orbis Cloud, Inc., a California corporation (Vendor).",
            "Effective date: 2026-06-02",
            "Amends the Master Services Agreement in the form of draft v2 dated 2026-04-10.",
        ],
        "sections": amendment_sections(KESTREL_V2),
    }
    kex = msa_doc(
        "kestrel-orbis-msa", "executed", "M-2026-001", "Kestrel-Logistics", "Orbis Cloud",
        "Master services agreement: Kestrel Logistics and Orbis Cloud (as amended)", "firm", "executed", "2026-06-02",
        "amendment-1", KESTREL_EXECUTED, "MASTER SERVICES AGREEMENT (AS AMENDED)",
        "Between Kestrel Logistics, Inc. (Customer) and Orbis Cloud, Inc., a California corporation (Vendor).")
    kex["block"][2] = "Executed. Draft v2 as amended by Amendment No. 1 (effective 2026-06-02)."
    tide = msa_doc(
        "tidewater-vendor-services-agreement", "executed", "M-2026-005", "Tidewater-Foods", "Quarry Lane Software",
        "Vendor services agreement: Tidewater Foods and Quarry Lane Software", "counterparty", "executed", "2026-05-11", None,
        TIDEWATER, "VENDOR SERVICES AGREEMENT",
        "Between Tidewater Foods, Inc. (Customer) and Quarry Lane Software, Inc., a Delaware corporation (Vendor).")
    tide["block"][2] = "Executed."
    cob = msa_doc(
        "cobalt-data-services-agreement", "executed", "M-2026-024", "Cobalt-Mobility", "Pelham Ridge Software",
        "Data services agreement: Cobalt Mobility and Pelham Ridge Software", "firm", "executed", "2026-08-14", None,
        COBALT, "DATA SERVICES AGREEMENT",
        "Between Cobalt Mobility, Inc. (Customer) and Pelham Ridge Software, Inc., a Delaware corporation (Vendor).")
    cob["block"][2] = "Executed."
    alder = msa_doc(
        "alder-vendor-services-agreement", "v1", "M-2026-007", "Alder-Health", "Corrin Ledger Analytics",
        "Vendor services agreement: Alder Health and Corrin Ledger Analytics", "counterparty", "under_review", "2026-11-20", None,
        ALDER, "VENDOR SERVICES AGREEMENT",
        "Between Alder Health, Inc. (Customer) and Corrin Ledger Analytics, Inc., a Nevada corporation (Vendor).")
    alder["block"][2] = "Vendor draft v1 on Vendor paper, under review by the Customer."
    return [kv1, kv2, amend, kex, tide, cob, alder]


# --------------------------------------------------------------------------------------------
# Renderers. Both read the same node list.
# --------------------------------------------------------------------------------------------

def _heading_text(node, top):
    return f"{node['id']}. {node['heading']}" if top else f"{node['id']} {node['heading']}"


def _walk(nodes):
    """Yield (node, top_level) in document order."""
    for n in nodes:
        if "children" in n:
            yield n, True
            for c in n["children"]:
                yield c, False
        else:
            yield n, True


def _stable_zip(path, raw):
    """python-docx writes wall-clock zip timestamps; rewrite entries with a fixed one for byte-identical output."""
    src = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            zi = zipfile.ZipInfo(info.filename, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            dst.writestr(zi, src.read(info.filename))
    path.write_bytes(out.getvalue())


def render_docx(path, doc):
    from docx import Document
    d = Document()
    cp = d.core_properties
    cp.author = AUTHOR
    cp.last_modified_by = AUTHOR
    cp.title = doc["doc_title"]
    cp.created = FIXED
    cp.modified = FIXED
    cp.revision = 1
    d.add_heading(doc["doc_title"], level=0)
    for line in doc["block"]:
        d.add_paragraph(line)
    for node, top in _walk(doc["sections"]):
        if "children" in node:
            d.add_heading(_heading_text(node, True), level=1)
            continue
        d.add_heading(_heading_text(node, top), level=1 if top else 2)
        d.add_paragraph(node["text"])
    buf = io.BytesIO()
    d.save(buf)
    _stable_zip(path, buf.getvalue())


def render_pdf(path, doc):
    from reportlab import rl_config
    rl_config.invariant = 1  # fixed creation date and file ID
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    st = getSampleStyleSheet()
    story = [Paragraph(escape(doc["doc_title"]), st["Title"])]
    for line in doc["block"]:
        story.append(Paragraph(escape(line), st["Normal"]))
    story.append(Spacer(1, 12))
    for node, top in _walk(doc["sections"]):
        if "children" in node:
            story.append(Paragraph(escape(_heading_text(node, True)), st["Heading1"]))
            continue
        story.append(Paragraph(escape(_heading_text(node, top)), st["Heading1"] if top else st["Heading2"]))
        story.append(Paragraph(escape(node["text"]), st["BodyText"]))
    SimpleDocTemplate(str(path), pagesize=(612, 792), title=doc["doc_title"], author=AUTHOR,
                      leftMargin=72, rightMargin=72, topMargin=72, bottomMargin=72).build(story)


def leaves(nodes):
    out = []
    for node, _ in _walk(nodes):
        if "children" in node:
            continue
        out.append({"clause_id": node["id"], "heading": node["heading"], "clause_type": node["type"],
                    "attributes": node["attrs"], "text": node["text"]})
    return out


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    docs = build_documents()
    rows, truth = [], []
    for d in docs:
        base = DATA / d["contract_id"]
        base.mkdir(parents=True, exist_ok=True)
        docx_path = base / f"{d['version']}.docx"
        pdf_path = base / f"{d['version']}.pdf"
        render_docx(docx_path, d)
        render_pdf(pdf_path, d)
        rows.append({"contract_id": d["contract_id"], "version": d["version"], "matter_id": d["matter_id"],
                     "client": d["client"], "counterparty": d["counterparty"], "title": d["title"], "paper": d["paper"],
                     "status": d["status"], "effective_date": d["effective_date"], "supersedes": d["supersedes"],
                     "docx": str(docx_path.relative_to(ROOT)), "pdf": str(pdf_path.relative_to(ROOT))})
        truth.append({"contract_id": d["contract_id"], "version": d["version"], "clauses": leaves(d["sections"])})
    dump(DATA / "contracts.json", {"contracts": rows})
    dump(EVAL / "contracts_truth.json", {"documents": truth})
    print({"documents": len(rows), "clauses": sum(len(t["clauses"]) for t in truth)})


if __name__ == "__main__":
    main()
