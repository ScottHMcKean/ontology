{
  "domain": "Firm/Corporate",
  "display_name": "Cyber insurance",
  "description": "Insurance the vendor must carry, such as cyber liability cover and its limits.",
  "synonyms": [
    "cyber insurance",
    "cyber liability insurance",
    "insurance cover",
    "insurance requirements"
  ],
  "state": "PUBLISHED"
}
---
# Cyber insurance

## Position

- **Preferred:** Vendor carries cyber liability cover of at least $3,000,000 per claim.
- **Fallback:** Vendor carries cyber liability cover of at least $2,000,000 per claim.
- **Walk-away:** Vendor carries cyber liability cover of at least $1,000,000 per claim.

## Parameters

- preferred: `cyber_insurance_usd_min: 3000000`
- fallback: `cyber_insurance_usd_min: 2000000`
- walk-away: `cyber_insurance_usd_min: 1000000`

## Rationale

Cover should sit above what the vendor's cap would pay out, so the insurer, not the customer, absorbs a large breach.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
