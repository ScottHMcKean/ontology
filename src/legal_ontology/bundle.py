"""Flatten ontology-as-code into JSON Lines under data/ontology/ for ingestion.

  uv run --with rdflib python -m legal_ontology.bundle

  domains.jsonl        Firm > Practice group > Client > Matter (with parent ids, so the tree survives)
  pages.jsonl          curated pages from ontology/pages/*.md (includes the playbook position pages)
  concepts.jsonl       canonical legal concepts (grounding vocabulary)
  model.jsonl          classes, properties and relationships from ontology/legal.ttl
  clauses.jsonl        clause taxonomy from ontology/clauses.json
  positions.jsonl      playbook positions (preferred, fallback, walk-away) from ontology/playbook/positions.json
  client_posture.jsonl client-specific overrides with provenance, from ontology/playbook/client_posture.json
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


def model():
    import rdflib
    from rdflib.namespace import OWL, RDF, RDFS, SKOS
    g = rdflib.Graph().parse(ROOT / "ontology" / "legal.ttl")
    label = lambda n: str(g.value(n, RDFS.label) or n.split("/")[-1])  # noqa: E731
    rows = []
    for c in g.subjects(RDF.type, OWL.Class):
        rows.append({"kind": "CLASS", "id": label(c), "label": label(c), "definition": str(g.value(c, SKOS.definition) or ""),
                     "synonyms": [str(x) for x in g.objects(c, SKOS.altLabel)],
                     "parent": label(g.value(c, RDFS.subClassOf)) if g.value(c, RDFS.subClassOf) else None})
    for kind, t in (("RELATIONSHIP", OWL.ObjectProperty), ("PROPERTY", OWL.DatatypeProperty)):
        for p in g.subjects(RDF.type, t):
            rng_ = g.value(p, RDFS.range)
            rows.append({"kind": kind, "id": label(p), "label": label(p), "definition": str(g.value(p, SKOS.definition) or ""),
                         "origin": label(g.value(p, RDFS.domain)),
                         "destination": label(rng_) if kind == "RELATIONSHIP" else str(rng_).split("#")[-1],
                         "cardinality": "MANY_TO_ONE" if (p, RDF.type, OWL.FunctionalProperty) in g else "MANY_TO_MANY"})
    return sorted(rows, key=lambda r: (r["kind"], r["id"]))


def contract_taxonomy():
    return json.loads((ROOT / "ontology" / "clauses.json").read_text())["clauses"]


def positions():
    return json.loads((ROOT / "ontology" / "playbook" / "positions.json").read_text())["positions"]


def client_posture():
    return json.loads((ROOT / "ontology" / "playbook" / "client_posture.json").read_text())["postures"]


def contracts():
    return json.loads((ROOT / "data" / "contracts" / "contracts.json").read_text())["contracts"]


def main():
    concepts = json.loads((ROOT / "ontology" / "concepts.json").read_text())["concepts"]
    print({"domains": jsonl("domains.jsonl", domains()), "pages": jsonl("pages.jsonl", pages()),
           "concepts": jsonl("concepts.jsonl", concepts), "model": jsonl("model.jsonl", model()),
           "clauses": jsonl("clauses.jsonl", contract_taxonomy()), "positions": jsonl("positions.jsonl", positions()),
           "client_posture": jsonl("client_posture.jsonl", client_posture()),
           "contracts": jsonl("contracts.jsonl", contracts())})


if __name__ == "__main__":
    main()
