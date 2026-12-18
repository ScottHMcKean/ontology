"""Flatten ontology-as-code into JSON Lines under data/ontology/ for ingestion.

  uv run --with rdflib python -m legal_ontology.bundle

  domains.jsonl        Firm > Practice group > Client > Matter (with parent ids, so the tree survives)
  pages.jsonl          curated pages from ontology/pages/*.md, plus one generated page per playbook position
  concepts.jsonl       canonical legal concepts (SKOS in legal.ttl)
  model.jsonl          classes, properties and relationships from ontology/legal.ttl
  clauses.jsonl        clause classes: synonyms, criticality, concepts, attributes      (all from ontology/legal.ttl)
  positions.jsonl      playbook positions: tiers with checks on class attributes        (from ontology/legal.ttl)
  instructions.jsonl   client instructions that override a position, with source and valid-from (from legal.ttl)
  contracts.jsonl      one row per contract version, from data/contracts/contracts.json
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "ontology"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def domain_id(tag):
    return slug(tag.replace("/", "-")) if "/" in tag else "firm"


def matter_of(tag):
    leaf = tag.split("/")[-1]
    return leaf if re.fullmatch(r"M-\d{4}-\d{3}", leaf) else None


def jsonl(name, rows):
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / name, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def domains():
    rows = []
    for d in json.loads((ROOT / "ontology" / "domains.json").read_text())["domains"]:
        tag = d["tag"]
        parent = tag.rsplit("/", 1)[0] if "/" in tag else None
        rows.append({"domain_id": domain_id(tag), "tag": tag, "parent_id": domain_id(parent) if parent else None,
                     "level": tag.count("/"), "label": d["subtitle"], "description": d["description"],
                     "matter_id": matter_of(tag)})
    return rows


def pages():
    rows = []
    for p in sorted((ROOT / "ontology" / "pages").glob("*.md")):
        head, body = p.read_text(encoding="utf-8").split("\n---\n", 1)
        meta = json.loads(head)
        rows.append({"page_id": f"page-{p.stem}", "domain_id": domain_id(meta["domain"]),
                     "matter_id": matter_of(meta["domain"]), "title": meta["display_name"],
                     "description": meta["description"], "synonyms": meta["synonyms"], "body": body.strip(),
                     "state": meta["state"], "page_type": "DEFAULT", "origin": "source_control",
                     "source_path": str(p.relative_to(ROOT))})
    return rows


_G = None
LO = "https://ontology.examplelaw.example/"


def graph():
    global _G
    if _G is None:
        import rdflib
        _G = rdflib.Graph().parse(ROOT / "ontology" / "legal.ttl")
    return _G


def local(n):
    return str(n).replace(LO, "")


def model():
    """Classes, relationships and attribute properties: the typed pages an ontology server holds."""
    from rdflib.namespace import OWL, RDF, RDFS, SKOS
    g = graph()
    label = lambda n: str(g.value(n, RDFS.label) or local(n))  # noqa: E731
    rows = []
    for c in g.subjects(RDF.type, OWL.Class):
        if not str(c).startswith(LO):
            continue
        rows.append({"kind": "CLASS", "id": local(c), "label": label(c), "definition": str(g.value(c, SKOS.definition) or ""),
                     "synonyms": sorted(str(x) for x in g.objects(c, SKOS.altLabel)),
                     "parent": label(g.value(c, RDFS.subClassOf)) if g.value(c, RDFS.subClassOf) else None})
    for kind, t in (("RELATIONSHIP", OWL.ObjectProperty), ("PROPERTY", OWL.DatatypeProperty)):
        for p in g.subjects(RDF.type, t):
            dom = g.value(p, RDFS.domain)
            if dom is None or not str(dom).startswith(LO):  # skip the vocabulary used to write positions
                continue
            rng_ = g.value(p, RDFS.range)
            rows.append({"kind": kind, "id": local(p), "label": label(p), "definition": str(g.value(p, SKOS.definition) or ""),
                         "origin": label(dom),
                         "destination": label(rng_) if kind == "RELATIONSHIP" else str(rng_).split("#")[-1],
                         "cardinality": "MANY_TO_ONE" if (p, RDF.type, OWL.FunctionalProperty) in g else "MANY_TO_MANY"})
    return sorted(rows, key=lambda r: (r["kind"], r["id"]))


def concepts():
    from rdflib.namespace import RDF, SKOS
    g = graph()
    return sorted(({"concept_id": local(c).replace("concept-", ""), "label": str(g.value(c, SKOS.prefLabel)),
                    "synonyms": sorted(str(x) for x in g.objects(c, SKOS.altLabel)),
                    "definition": str(g.value(c, SKOS.definition) or "")}
                   for c in g.subjects(RDF.type, SKOS.Concept)), key=lambda r: r["concept_id"])


def contract_taxonomy():
    """One row per clause class: what an ontology-driven classifier and extractor need."""
    from rdflib import Namespace
    from rdflib.namespace import RDF, RDFS, SKOS, XSD
    g, lo = graph(), Namespace(LO)
    types = {XSD.decimal: "number", XSD.boolean: "boolean", XSD.string: "string"}
    rows = []
    for c in g.subjects(lo.clauseType, None):
        props = [p for p in g.subjects(RDFS.domain, c) if g.value(p, lo.key) is not None]
        attrs = {str(g.value(p, lo.key)): types[g.value(p, RDFS.range)] for p in props}
        notes = {str(g.value(p, lo.key)): str(g.value(p, SKOS.definition) or "") for p in props}
        rows.append({"clause_type": str(g.value(c, lo.clauseType)), "class": local(c), "label": str(g.value(c, RDFS.label)),
                     "definition": str(g.value(c, SKOS.definition) or ""),
                     "synonyms": sorted(str(x) for x in g.objects(c, SKOS.altLabel)),
                     "critical": bool(g.value(c, lo.critical).toPython()),
                     "concepts": sorted(local(x).replace("concept-", "") for x in g.objects(c, lo.aboutConcept)),
                     "attributes": dict(sorted(attrs.items())),
                     "attribute_notes": dict(sorted(notes.items()))})
    return sorted(rows, key=lambda r: r["clause_type"])


def _checks(node):
    from rdflib import Namespace
    g, lo = graph(), Namespace(LO)
    return sorted(({"attribute": str(g.value(g.value(c, lo.onProperty), lo.key)), "op": str(g.value(c, lo.op)),
                    "value": json.loads(str(g.value(c, lo.value)))} for c in g.objects(node, lo.requires)),
                  key=lambda r: r["attribute"])


def positions():
    from rdflib import Namespace
    from rdflib.namespace import RDF, RDFS
    g, lo = graph(), Namespace(LO)
    rows = []
    for p in g.subjects(RDF.type, lo.PlaybookPosition):
        cls = g.value(p, lo.governs)
        tiers = {name: {"text": str(g.value(t, lo.text)), "checks": _checks(t)}
                 for name, pred in (("preferred", lo.preferred), ("fallback", lo.fallback), ("walk_away", lo.walkAway))
                 for t in [g.value(p, pred)]}
        rows.append({"position_id": local(p), "page_id": f"page-{local(p)}", "clause_type": str(g.value(cls, lo.clauseType)),
                     "governs": local(cls), "label": str(g.value(p, RDFS.label)), "rationale": str(g.value(p, lo.rationale)),
                     "tiers": tiers})
    return sorted(rows, key=lambda r: r["clause_type"])


def instructions():
    from rdflib import Namespace
    from rdflib.namespace import RDF, RDFS, SKOS
    g, lo = graph(), Namespace(LO)
    rows = []
    for i in g.subjects(RDF.type, lo.ClientInstruction):
        pos = g.value(i, lo.overrides)
        rows.append({"instruction_id": local(i), "client": str(g.value(i, lo.client)), "label": str(g.value(i, RDFS.label)),
                     "overrides": local(pos), "clause_type": str(g.value(g.value(pos, lo.governs), lo.clauseType)),
                     "reason": str(g.value(i, SKOS.definition)), "source_path": str(g.value(i, lo.source)),
                     "valid_from": str(g.value(i, lo.validFrom)), "checks": _checks(i)})
    return sorted(rows, key=lambda r: r["instruction_id"])


def position_pages():
    """Each playbook position as a curated page, generated from the ontology (never hand-edited)."""
    out = []
    for p in positions():
        lines = [f"# {p['label']}", "", p["rationale"], ""]
        for name in ("preferred", "fallback", "walk_away"):
            t = p["tiers"][name]
            checks = "; ".join(f"{c['attribute']} {c['op']} {json.dumps(c['value'])}" for c in t["checks"])
            lines += [f"**{name.replace('_', '-').capitalize()}:** {t['text']}  ", f"`{checks}`", ""]
        lines += [f"Governs: `{p['governs']}`. Source: `ontology/legal.ttl#{p['position_id']}`.", "",
                  "```json", json.dumps({"position_id": p["position_id"], "clause_type": p["clause_type"], "tiers": p["tiers"]}, indent=1), "```"]
        out.append({"page_id": p["page_id"], "domain_id": "firm-corporate", "matter_id": None, "title": f"Playbook: {p['label']}",
                    "description": f"Firm position on {p['label'].lower()}: preferred, fallback and walk-away.",
                    "synonyms": [p["position_id"], p["clause_type"].replace("_", " ")], "body": "\n".join(lines),
                    "state": "PUBLISHED", "page_type": "DEFAULT", "origin": "source_control",
                    "source_path": f"ontology/legal.ttl#{p['position_id']}"})
    return out


def instruction_pages():
    """Each client instruction as a page in its matter's domain, so matter walls apply to it."""
    doms = {d["matter_id"]: d["domain_id"] for d in domains() if d["matter_id"]}
    out = []
    for i in instructions():
        matter = re.search(r"(M-\d{4}-\d{3})", i["source_path"]).group(1)
        body = [f"# {i['label']}", "", i["reason"], "", f"Overrides `{i['overrides']}` from {i['valid_from']}. "
                "Raises the fallback; never relaxes the walk-away.", f"Source: `{i['source_path']}`.", "",
                "```json", json.dumps({k: i[k] for k in ("instruction_id", "client", "clause_type", "overrides", "valid_from", "checks")}, indent=1), "```"]
        out.append({"page_id": f"page-{i['instruction_id']}", "domain_id": doms[matter], "matter_id": matter,
                    "title": f"Client instruction: {i['label']}", "description": i["reason"][:300],
                    "synonyms": [i["instruction_id"], f"client instruction {i['clause_type'].replace('_', ' ')}"],
                    "body": "\n".join(body), "state": "PUBLISHED", "page_type": "DEFAULT", "origin": "source_control",
                    "source_path": i["source_path"]})
    return out


def contracts():
    return json.loads((ROOT / "data" / "contracts" / "contracts.json").read_text())["contracts"]


def main():
    print({"domains": jsonl("domains.jsonl", domains()), "pages": jsonl("pages.jsonl", pages() + position_pages() + instruction_pages()),
           "concepts": jsonl("concepts.jsonl", concepts()), "model": jsonl("model.jsonl", model()),
           "clauses": jsonl("clauses.jsonl", contract_taxonomy()), "positions": jsonl("positions.jsonl", positions()),
           "instructions": jsonl("instructions.jsonl", instructions()), "contracts": jsonl("contracts.jsonl", contracts())})


if __name__ == "__main__":
    main()
