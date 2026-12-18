{
  "domain": "Firm/Corporate",
  "display_name": "Service credits",
  "description": "Fee credits the vendor gives when service levels are missed, and whether they are the sole remedy.",
  "synonyms": [
    "credits",
    "service credit",
    "SLA credits",
    "fee credits"
  ],
  "state": "PUBLISHED"
}
---
# Service credits

## Position

- **Preferred:** Service credits of up to 15% of the monthly fees, not the sole remedy.
- **Fallback:** Service credits of up to 10% of the monthly fees.
- **Walk-away:** Service credits of up to 5% of the monthly fees.

## Parameters

- preferred: `max_credit_pct_fees_min: 15`
- fallback: `max_credit_pct_fees_min: 10`
- walk-away: `max_credit_pct_fees_min: 5`

## Rationale

Credits should be large enough to change the vendor's behaviour. Credits as the sole remedy limit damages for chronic failure.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
