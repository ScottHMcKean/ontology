{
  "domain": "Firm/Corporate",
  "display_name": "Confidentiality survival",
  "description": "Obligations to protect the other party's non-public information, and how long they survive termination.",
  "synonyms": [
    "non-disclosure",
    "NDA",
    "confidential information",
    "secrecy"
  ],
  "state": "PUBLISHED"
}
---
# Confidentiality survival

## Position

- **Preferred:** Confidentiality obligations survive at least 5 years after termination.
- **Fallback:** Confidentiality obligations survive at least 3 years after termination.
- **Walk-away:** Confidentiality obligations survive at least 2 years after termination.

## Parameters

- preferred: `survival_years_min: 5`
- fallback: `survival_years_min: 3`
- walk-away: `survival_years_min: 2`

## Rationale

Customer data and trade secrets stay sensitive for years after the contract ends.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
