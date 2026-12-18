"""Deterministic synthetic law firm generator.

Everything here is fictional. Run:  python -m legal_ontology.gen  (from src/)

Writes:
  data/            raw sources: documents, emails, chat threads, CSV tables
  ontology/        ontology-as-code: domains.json + pages/*.md
  eval/            questions with expected answers and citations
"""
import csv
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

SEED = 17
ROOT = Path(__file__).resolve().parents[2]
FIRM = "Firm"          # tag prefix; one top-level domain per firm
FIRM_NAME = "Example Law LLP"

GROUPS = {
    "Corporate": "Corporate & Commercial",
    "Finance": "Banking & Finance",
    "Litigation": "Litigation & Disputes",
}

CLIENTS = [  # name, industry, group
    ("Kestrel-Logistics", "Freight and logistics", "Corporate"),
    ("Tidewater-Foods", "Food distribution", "Corporate"),
    ("Alder-Health", "Hospital network", "Corporate"),
    ("Pinecrest-Energy", "Renewable energy", "Finance"),
    ("Mosaic-Retail", "Specialty retail", "Finance"),
    ("Ironbridge-Capital", "Private equity", "Finance"),
    ("Orbis-Cloud", "Cloud software vendor", "Corporate"),
    ("Redwater-Mining", "Mining", "Litigation"),
    ("Lumen-Telecom", "Telecommunications", "Litigation"),
    ("Cobalt-Mobility", "Electric vehicles", "Corporate"),
]

FIRST = ["Priya", "Daniel", "Mei", "Tomas", "Amara", "Jonas", "Leila", "Marcus", "Sofia", "Owen",
         "Hana", "Rafael", "Nadia", "Callum", "Ingrid", "Samir", "Elena", "Theo", "Zara", "Victor"]
LAST = ["Raman", "Okafor", "Lindqvist", "Brandt", "Castellan", "Nguyen", "Haldane", "Moreau",
        "Adeyemi", "Kowalski", "Fairbank", "Teixeira", "Sandhu", "Whitlock", "Ferreira"]

MATTER_KINDS = {
    "Corporate": ["Master services agreement", "Share purchase", "Joint venture", "Distribution agreement"],
    "Finance": ["Credit facility", "Project financing", "Note issuance", "Security package"],
    "Litigation": ["Commercial dispute", "Regulatory inquiry", "Arbitration", "Class action defence"],
}

KESTREL = "Kestrel-Logistics"
KESTREL_MATTER = "M-2026-001"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")


def build_firm(rng):
    people = []
    seen = set()
    n = 0
    for g in GROUPS:
        for role, count in (("Partner", 3), ("Senior Associate", 4), ("Associate", 5), ("Paralegal", 2)):
            for _ in range(count):
                while True:
                    name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                    if name not in seen:
                        seen.add(name)
                        break
                n += 1
                people.append({"person_id": f"P-{n:03d}", "name": name, "role": role, "group": g,
                               "email": f"{slug(name).replace('-', '.')}@examplelaw.example"})
    # Pin the cast of the Kestrel story.
    people[0].update(name="Priya Raman", role="Partner", group="Corporate", email="priya.raman@examplelaw.example")
    people[1].update(name="Daniel Okafor", role="Partner", group="Corporate", email="daniel.okafor@examplelaw.example")
    people[3].update(name="Mei Lindqvist", role="Senior Associate", group="Corporate", email="mei.lindqvist@examplelaw.example")
    return people


def build_matters(rng, people):
    matters = []
    n = 0
    start = date(2026, 1, 12)
    for cname, industry, g in CLIENTS:
        count = 4 if cname == KESTREL else rng.randint(2, 3)
        for _ in range(count):
            n += 1
            grp = g if rng.random() < 0.8 else rng.choice(list(GROUPS))
            kind = rng.choice(MATTER_KINDS[grp])
            opened = start + timedelta(days=rng.randint(0, 330))
            pool = [p for p in people if p["group"] == grp]
            lead = rng.choice([p for p in pool if p["role"] == "Partner"])
            team = [lead] + rng.sample([p for p in pool if p is not lead], 3)
            matters.append({"matter_id": f"M-2026-{n:03d}", "client": cname, "group": grp, "kind": kind,
                            "title": f"{cname.replace('-', ' ')} {kind.lower()}", "opened": opened.isoformat(),
                            "lead": lead["person_id"], "team": [p["person_id"] for p in team]})
    # Pin matter 001: the Kestrel / Orbis services agreement.
    m = matters[0]
    assert m["client"] == KESTREL
    by_name = {p["name"]: p["person_id"] for p in people}
    m.update(matter_id=KESTREL_MATTER, group="Corporate", kind="Master services agreement",
             title="Kestrel Logistics cloud MSA with Orbis Cloud", opened="2026-02-16",
             lead=by_name["Priya Raman"],
             team=[by_name["Priya Raman"], by_name["Daniel Okafor"], by_name["Mei Lindqvist"]])
    return matters


def build_walls(matters):
    """Ethical walls: matters whose clients are adverse. Staff on one are screened from the other."""
    walls = []
    kestrel = next(m for m in matters if m["matter_id"] == KESTREL_MATTER)
    orbis = [m for m in matters if m["client"] == "Orbis-Cloud"]
    for m in orbis:
        walls.append({"matter_a": kestrel["matter_id"], "matter_b": m["matter_id"],
                      "reason": "Counterparty on the cloud MSA is also a firm client"})
    return walls


def filler_docs(rng, m, people_by_id, client_industry):
    """Plausible but unremarkable matter files so the Kestrel trail has to be found among noise."""
    lead = people_by_id[m["lead"]]
    docs = []
    d0 = date.fromisoformat(m["opened"])
    docs.append(("documents", "engagement-letter.md", "Engagement letter", lead["name"], d0,
                 f"# Engagement letter\n\n{FIRM_NAME} is engaged by {m['client'].replace('-', ' ')} "
                 f"({client_industry}) for: {m['title']}.\n\nLead partner: {lead['name']}. "
                 f"Fee basis: {rng.choice(['hourly with monthly cap', 'fixed fee', 'blended rate'])}. "
                 f"Opened {m['opened']}."))
    for i in range(rng.randint(2, 4)):
        d = d0 + timedelta(days=rng.randint(5, 120))
        author = people_by_id[rng.choice(m["team"])]
        topic = rng.choice(["Status update", "Diligence summary", "Open points list", "Research note"])
        pct = rng.choice([5, 10, 12, 20])
        docs.append(("documents", f"{i + 2:02d}-{slug(topic)}.md", topic, author["name"], d,
                     f"# {topic}\n\nMatter {m['matter_id']}. Prepared by {author['name']} on {d}.\n\n"
                     f"Open items remain on indemnities and notice periods. Market reference for indemnity "
                     f"caps in comparable deals ranges around {pct}%. No decision recorded in this note."))
    return docs


def eml(frm, to, subject, when, body, cc=""):
    head = f"From: {frm}\nTo: {to}\n" + (f"Cc: {cc}\n" if cc else "") + \
           f"Date: {when.isoformat()}T09:00:00-07:00\nSubject: {subject}\nMessage-ID: <{slug(subject)}-{when}@examplelaw.example>\n\n"
    return head + body


def kestrel_story(people_by_name):
    """The planted ground truth: why is the indemnity cap 15% for Kestrel?"""
    priya, daniel, mei = (people_by_name[n]["email"] for n in ("Priya Raman", "Daniel Okafor", "Mei Lindqvist"))
    gc = "ana.lopes@kestrel-logistics.example"
    mid = KESTREL_MATTER
    out = []  # (kind, relpath, title, author, date, body)

    out.append(("documents", "02-term-sheet.md", "Term sheet (v1)", "Mei Lindqvist", date(2026, 3, 4), """
# Term sheet v1: Kestrel / Orbis cloud MSA

| Term | Orbis proposal |
|---|---|
| Term | 36 months, total contract value $12M |
| Availability SLA | 99.9% monthly |
| Vendor indemnity cap (data breach) | **5% of total contract value** |
| General liability cap | 12 months of fees |

Kestrel position: the indemnity cap is far too low for a breach of shipment and customer data. Cap to be negotiated."""))

    out.append(("email", "2026-03-18-playbook-and-ask.eml", "Playbook check on indemnity cap", "Priya Raman", date(2026, 3, 18),
                eml(priya, gc, "Indemnity cap: our recommendation", date(2026, 3, 18), """Ana,

Our playbook default for a vendor data-breach indemnity cap is 10% of total contract value (see playbook page "Indemnity caps").
Orbis opened at 5%. I recommend we ask for 25% and settle no lower than 15%.
Before we pick a number, can you confirm what exposure Kestrel can absorb? A figure from your CFO or insurer would let us justify it.

Priya""", cc=f"{daniel}, {mei}")))

    out.append(("email", "2026-03-24-client-cannot-take-risk.eml", "Client: we can't take this risk", "Ana Lopes", date(2026, 3, 24),
                eml(gc, priya, "RE: Indemnity cap: our recommendation", date(2026, 3, 24), """Priya,

Our cyber insurance retention is $1.8M per incident. Anything the vendor indemnity does not cover below that is paid from our own balance sheet.
15% of the $12M contract value is $1.8M. The client can't take this risk below that number, so 15% is the floor. Please set the indemnity cap to 15%.

Ana Lopes, General Counsel, Kestrel Logistics""", cc="cfo@kestrel-logistics.example")))

    out.append(("chat", "2026-03-25-kestrel-gc-thread.json", "Teams thread with Kestrel GC", "Ana Lopes", date(2026, 3, 25), json.dumps({
        "platform": "Teams", "channel": "Kestrel x Example Law: Orbis MSA", "matter_id": mid,
        "messages": [
            {"ts": "2026-03-25T10:02:00-07:00", "from": "Priya Raman", "text": "Confirming from your email: the indemnity cap goes to 15% of TCV ($1.8M), matching your insurance retention."},
            {"ts": "2026-03-25T10:09:00-07:00", "from": "Ana Lopes (Kestrel GC)", "text": "Correct. Not negotiable below 15%. Decision is mine, document it."},
            {"ts": "2026-03-25T10:15:00-07:00", "from": "Priya Raman", "text": "Recorded. I will open at 25% to leave room, and hold at 15%."},
        ]}, indent=2)))

    out.append(("documents", "03-draft-msa-v2.md", "Draft MSA v2 (superseded)", "Mei Lindqvist", date(2026, 4, 10), """
# Draft MSA v2 (SUPERSEDED by Amendment 1)

Section 12.2 Vendor indemnity cap. Capped at **10% of total contract value**.

Note: this draft reflects the playbook default before the client instruction of 2026-03-24."""))

    out.append(("email", "2026-04-22-orbis-counter.eml", "Orbis counter on indemnity cap", "Daniel Okafor", date(2026, 4, 22),
                eml(daniel, "legal@orbis-cloud.example", "Kestrel MSA: indemnity cap", date(2026, 4, 22), """Counsel,

Kestrel will accept a 15% indemnity cap on total contract value, paired with a carve-out so confidentiality breaches are uncapped.
Kestrel will not go below 15%: that figure equals its cyber insurance retention.

Daniel Okafor""", cc=f"{priya}")))

    out.append(("documents", "04-amendment-1.md", "Amendment 1 to MSA", "Priya Raman", date(2026, 6, 2), """
# Amendment 1 to the Kestrel / Orbis MSA (effective 2026-06-02)

Section 12.2 is replaced: The vendor indemnity cap for data-breach claims is **15% of total contract value** ($1.8M).
Confidentiality breaches are carved out of the cap.

Reason recorded by counsel: client instruction of 2026-03-24, tied to the client's $1.8M cyber insurance retention."""))

    out.append(("documents", "05-negotiation-memo.md", "Negotiation memo", "Priya Raman", date(2026, 6, 5), """
# File memo: why the indemnity cap is 15%

Kestrel's GC instructed 15% on 2026-03-24 (email) and confirmed it in the Teams thread on 2026-03-25. 15% of the $12M TCV is $1.8M,
which equals Kestrel's cyber insurance retention. The playbook default of 10% was not used. Orbis opened at 5% and accepted 15% (email 2026-04-22).
The 10% in draft v2 is superseded. Tidewater Foods has a 12% cap on a different matter and is not a precedent for Kestrel."""))
    return out


def playbooks():
    return {
        "Indemnity caps": ("Corporate", "Default positions for vendor indemnity caps in cloud and outsourcing deals.",
                           ["indemnity cap", "vendor indemnity"],
                           "## Default\n\nOpen at **10% of total contract value**. Vendors typically open at 5%.\n\n## When to deviate\n\nA client-documented exposure (for example an insurance retention) can justify 15% or more. Record the client instruction and cite it in the matter file.\n\n## Related\n\nCarve confidentiality breaches out of the cap."),
        "Limitation of liability": ("Corporate", "Standard positions on limitation of liability clauses.",
                                    ["liability cap"], "## Default\n\nCap at 12 months of fees. Carve out data breach and confidentiality.\n"),
        "Ethical walls": ("Litigation", "How the firm screens staff between adverse matters.",
                          ["information barrier", "screen"], "## Policy\n\nStaff on a matter are blocked from adverse matters. Walls are enforced through Unity Catalog permissions on the matter domain.\n"),
        "Credit facility covenants": ("Finance", "Typical financial covenants for credit facilities.",
                                      ["financial covenants"], "## Defaults\n\nLeverage ratio, interest cover, and a minimum liquidity test, tested quarterly.\n"),
    }


def main():
    rng = random.Random(SEED)
    people = build_firm(rng)
    people_by_id = {p["person_id"]: p for p in people}
    people_by_name = {p["name"]: p for p in people}
    matters = build_matters(rng, people)
    walls = build_walls(matters)
    industry = {c[0]: c[1] for c in CLIENTS}

    data = ROOT / "data"
    docs_index = []

    def add(m, kind, rel, title, author, d, body):
        p = data / kind / m["matter_id"] / rel
        write(p, body if isinstance(body, str) else str(body))
        docs_index.append({"matter_id": m["matter_id"], "client": m["client"], "type": kind,
                           "path": str(p.relative_to(ROOT)), "title": title, "author": author, "date": d.isoformat()})

    for m in matters:
        for kind, rel, title, author, d, body in filler_docs(rng, m, people_by_id, industry[m["client"]]):
            add(m, kind, rel, title, author, d, body)
    kestrel = next(m for m in matters if m["matter_id"] == KESTREL_MATTER)
    for kind, rel, title, author, d, body in kestrel_story(people_by_name):
        add(kestrel, kind, rel, title, author, d, body)

    # Tidewater: the distractor with a different cap.
    tide = next(m for m in matters if m["client"] == "Tidewater-Foods")
    add(tide, "documents", "09-indemnity-cap-note.md", "Indemnity cap note", "Daniel Okafor", date(2026, 5, 11),
        "# Indemnity cap\n\nTidewater Foods agreed a **12% of total contract value** indemnity cap with its own vendor. Unrelated to Kestrel.")

    # Firm-level playbooks as files too.
    for title, (g, desc, syn, body) in playbooks().items():
        write(data / "playbooks" / f"{slug(title)}.md", f"# {title}\n\n{desc}\n\n{body}")

    def csv_out(name, rows):
        with open(data / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    csv_out("people.csv", people)
    csv_out("clients.csv", [{"client": c, "industry": i, "primary_group": g} for c, i, g in CLIENTS])
    csv_out("matters.csv", [{k: v for k, v in m.items() if k != "team"} for m in matters])
    csv_out("matter_team.csv", [{"matter_id": m["matter_id"], "person_id": pid} for m in matters for pid in m["team"]])
    csv_out("ethical_walls.csv", walls)
    csv_out("documents_index.csv", docs_index)

    build_ontology(people_by_id, matters, walls, industry, docs_index)
    build_eval(people_by_id)
    from legal_ontology import gen_memory
    extra = gen_memory.build(ROOT, matters, people)
    print(extra)
    print(f"people={len(people)} clients={len(CLIENTS)} matters={len(matters)} docs={len(docs_index)} walls={len(walls)}")


def build_ontology(people_by_id, matters, walls, industry, docs_index):
    """Domains: Firm > Practice group > Client > Matter. Pages: playbooks, client and matter pages."""
    domains = [{"tag": FIRM, "subtitle": FIRM_NAME, "description": f"Root domain for {FIRM_NAME} (synthetic firm)."}]
    for g, label in GROUPS.items():
        domains.append({"tag": f"{FIRM}/{g}", "subtitle": label, "description": f"{label} practice group."})
    seen_clients = set()
    for m in matters:
        gtag = f"{FIRM}/{m['group']}"
        ctag = f"{gtag}/{m['client']}"
        if ctag not in seen_clients:
            seen_clients.add(ctag)
            domains.append({"tag": ctag, "subtitle": m["client"].replace("-", " "),
                            "description": f"Client: {m['client'].replace('-', ' ')} ({industry[m['client']]})."})
        domains.append({"tag": f"{ctag}/{m['matter_id']}", "subtitle": m["title"],
                        "description": f"Matter {m['matter_id']} opened {m['opened']}. Lead: {people_by_id[m['lead']]['name']}."})
    write(ROOT / "ontology" / "domains.json", json.dumps({"domains": domains}, indent=2))

    def page(domain, title, desc, synonyms, body, state="PUBLISHED"):
        fm = json.dumps({"domain": domain, "display_name": title, "description": desc,
                         "synonyms": synonyms, "state": state}, indent=2)
        write(ROOT / "ontology" / "pages" / f"{slug(title)}.md", f"{fm}\n---\n{body}")

    for title, (g, desc, syn, body) in playbooks().items():
        page(f"{FIRM}/{g}", title, desc, syn, f"# {title}\n\n{body}")

    for m in matters:
        ctag = f"{FIRM}/{m['group']}/{m['client']}"
        mtag = f"{ctag}/{m['matter_id']}"
        team = ", ".join(people_by_id[p]["name"] for p in m["team"])
        wall = [w for w in walls if m["matter_id"] in (w["matter_a"], w["matter_b"])]
        wtext = "\n".join(f"- Walled from {w['matter_b'] if w['matter_a'] == m['matter_id'] else w['matter_a']}: {w['reason']}" for w in wall) or "- None"
        srcs = "\n".join(f"- {d['path']} ({d['title']}, {d['date']})" for d in docs_index if d["matter_id"] == m["matter_id"])
        page(mtag, f"Matter summary {m['matter_id']}", f"Summary of {m['title']}.", [m["matter_id"]],
             f"# {m['title']}\n\n- Client: {m['client'].replace('-', ' ')}\n- Practice group: {GROUPS[m['group']]}\n- Opened: {m['opened']}\n- Lead: {people_by_id[m['lead']]['name']}\n- Team: {team}\n\n## Ethical walls\n{wtext}\n\n## Sources\n{srcs}")

    k = next(m for m in matters if m["matter_id"] == KESTREL_MATTER)
    mtag = f"{FIRM}/Corporate/{KESTREL}/{KESTREL_MATTER}"
    page(mtag, "Kestrel indemnity cap decision",
         "Why the vendor indemnity cap on the Kestrel / Orbis MSA is 15% of total contract value.",
         ["Kestrel cap", "indemnity cap 15%", "why 15%"],
         f"""# Kestrel indemnity cap: 15% of total contract value

**Current position (effective 2026-06-02):** 15% of TCV ($1.8M) for data-breach indemnity, confidentiality breaches carved out of the cap.

## Why 15%
- Playbook default is 10%; Orbis opened at 5% (term sheet v1, 2026-03-04).
- Kestrel's GC wrote on 2026-03-24 that the client cannot take the risk below its $1.8M cyber insurance retention, which is 15% of the $12M TCV. Confirmed in Teams on 2026-03-25.
- Orbis accepted 15% (email 2026-04-22). Amendment 1 made it binding (2026-06-02).

## Superseded
- Draft MSA v2 (2026-04-10) says 10%. Superseded by Amendment 1.

## Not a precedent
- Tidewater Foods has a 12% cap on a different matter.

## Sources
- data/documents/{KESTREL_MATTER}/02-term-sheet.md
- data/email/{KESTREL_MATTER}/2026-03-18-playbook-and-ask.eml
- data/email/{KESTREL_MATTER}/2026-03-24-client-cannot-take-risk.eml
- data/chat/{KESTREL_MATTER}/2026-03-25-kestrel-gc-thread.json
- data/documents/{KESTREL_MATTER}/03-draft-msa-v2.md
- data/email/{KESTREL_MATTER}/2026-04-22-orbis-counter.eml
- data/documents/{KESTREL_MATTER}/04-amendment-1.md
- data/documents/{KESTREL_MATTER}/05-negotiation-memo.md""")

    for term, desc, body in [
        ("Indemnity cap", "The maximum a party pays under an indemnity.", "Usually a percentage of total contract value, with carve-outs."),
        ("Ethical wall", "A screen that blocks staff on one matter from information on an adverse matter.", "Enforced through Unity Catalog permissions on the matter domain."),
    ]:
        page(FIRM, term, desc, [], f"# {term}\n\n{body}")


def build_eval(people_by_id):
    q = [
        {"id": "Q1", "question": "Why is the indemnity cap 15% for Kestrel?",
         "answer_contains": ["$1.8M", "insurance retention", "15%"],
         "must_cite": ["data/email/M-2026-001/2026-03-24-client-cannot-take-risk.eml", "data/documents/M-2026-001/04-amendment-1.md"]},
        {"id": "Q2", "question": "What was the playbook default indemnity cap, and why was it not used for Kestrel?",
         "answer_contains": ["10%", "client instruction"], "must_cite": ["data/email/M-2026-001/2026-03-18-playbook-and-ask.eml"]},
        {"id": "Q3", "question": "What cap does draft MSA v2 contain, and is it current?",
         "answer_contains": ["10%", "superseded"], "must_cite": ["data/documents/M-2026-001/03-draft-msa-v2.md"]},
        {"id": "Q4", "question": "Is Tidewater's 12% cap a precedent for Kestrel?",
         "answer_contains": ["not a precedent", "12%"], "must_cite": ["data/documents/M-2026-001/05-negotiation-memo.md"]},
        {"id": "Q5", "question": "What is carved out of the 15% indemnity cap?",
         "answer_contains": ["confidentiality"], "must_cite": ["data/documents/M-2026-001/04-amendment-1.md"]},
        {"id": "Q6", "question": "Who at the firm leads the Kestrel / Orbis MSA?",
         "answer_contains": ["Priya Raman"], "must_cite": []},
        {"id": "Q7", "question": "Which matters is the Kestrel MSA ethically walled from, and why?",
         "answer_contains": ["Orbis"], "must_cite": [], "persona": "wall-test"},
        {"id": "Q8", "question": "What does the Kestrel agreement say about non-solicitation of staff?",
         "answer_contains": [], "expect_no_answer": True, "absent_term": "solicit", "must_cite": []},
    ]
    write(ROOT / "eval" / "questions.json", json.dumps({"questions": q}, indent=2))


if __name__ == "__main__":
    main()
