{
  "domain": "Firm/Corporate",
  "display_name": "Governing law",
  "description": "The jurisdiction whose law governs the contract.",
  "synonyms": [
    "choice of law",
    "applicable law",
    "law of the contract",
    "governing law and jurisdiction"
  ],
  "state": "PUBLISHED"
}
---
# Governing law

## Position

- **Preferred:** New York or Delaware law.
- **Fallback:** New York, Delaware, Illinois or Massachusetts law.
- **Walk-away:** Any US state law other than the vendor's home state.

## Parameters

- preferred: `jurisdiction_in: ["New York", "Delaware"]`
- fallback: `jurisdiction_in: ["New York", "Delaware", "Illinois", "Massachusetts"]`
- walk-away: `jurisdiction_not: "vendor home state"`

## Rationale

The vendor's home-state law favours the vendor's form and courts. Neutral, well-developed commercial law is the firm default.

## Notes

Use the vendor's state of incorporation or organisation from the parties block of the contract.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
