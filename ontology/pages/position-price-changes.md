{
  "domain": "Firm/Corporate",
  "display_name": "Annual price increase cap",
  "description": "Rules for increasing fees during the term, including any annual cap on increases.",
  "synonyms": [
    "fee increase",
    "price increase",
    "indexation",
    "rate changes",
    "price escalation"
  ],
  "state": "PUBLISHED"
}
---
# Annual price increase cap

## Position

- **Preferred:** Fees increase by no more than 3% in each contract year.
- **Fallback:** Fees increase by no more than 5% in each contract year.
- **Walk-away:** Fees increase by no more than 7% in each contract year.

## Parameters

- preferred: `annual_increase_pct_max: 3`
- fallback: `annual_increase_pct_max: 5`
- walk-away: `annual_increase_pct_max: 7`

## Rationale

Uncapped increases make the total cost of a multi-year contract unknowable. Any increase needs a cap.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
