{
  "domain": "Firm/Corporate",
  "display_name": "General liability cap",
  "description": "The general cap on each party's total liability, usually expressed as months of fees paid or payable.",
  "synonyms": [
    "liability cap",
    "limitation of liability",
    "LoL",
    "cap on damages",
    "general liability cap"
  ],
  "state": "PUBLISHED"
}
---
# General liability cap

## Position

- **Preferred:** General cap of at least 24 months of fees.
- **Fallback:** General cap of at least 12 months of fees.
- **Walk-away:** General cap of at least 6 months of fees.

## Parameters

- preferred: `cap_months_fees_min: 24`
- fallback: `cap_months_fees_min: 12`
- walk-away: `cap_months_fees_min: 6`

## Rationale

A short general cap leaves the customer carrying losses the vendor caused. The 12-month default is the firm standard for corporate services deals.

## Notes

Applies to the general cap. The data breach cap is a separate clause (indemnity cap).

## Sources

- data/playbooks/limitation-of-liability.md
- ontology/playbook/positions.json
