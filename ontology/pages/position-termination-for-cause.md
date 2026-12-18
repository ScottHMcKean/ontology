{
  "domain": "Firm/Corporate",
  "display_name": "Cure period",
  "description": "Rights to end the contract for material breach or insolvency, including the cure period.",
  "synonyms": [
    "termination for breach",
    "material breach",
    "cure period",
    "default"
  ],
  "state": "PUBLISHED"
}
---
# Cure period

## Position

- **Preferred:** Cure period of at most 15 days.
- **Fallback:** Cure period of at most 30 days.
- **Walk-away:** Cure period of at most 45 days.

## Parameters

- preferred: `cure_period_days_max: 15`
- fallback: `cure_period_days_max: 30`
- walk-away: `cure_period_days_max: 45`

## Rationale

A long cure period keeps the customer paying for a service that is not performing.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
