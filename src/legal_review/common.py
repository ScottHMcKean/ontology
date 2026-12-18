"""Repo paths and JSON helpers shared by every stage. Stdlib only."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAXONOMY = ROOT / "ontology" / "clauses.json"
POSITIONS = ROOT / "ontology" / "playbook" / "positions.json"
POSTURES = ROOT / "ontology" / "playbook" / "client_posture.json"
CONTRACTS = ROOT / "data" / "contracts" / "contracts.json"
TRUTH = ROOT / "eval" / "contracts_truth.json"
EXPECTED = ROOT / "eval" / "review_expected.json"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def contract_record(contract_id, version):
    for c in read_json(CONTRACTS)["contracts"]:
        if c["contract_id"] == contract_id and c["version"] == version:
            return c
    raise SystemExit(f"unknown contract {contract_id} {version} (see data/contracts/contracts.json)")


def taxonomy():
    """clause_type -> taxonomy entry (label, synonyms, attributes)."""
    return {c["clause_type"]: c for c in read_json(TAXONOMY)["clauses"]}
