{
  "domain": "Firm/Corporate",
  "display_name": "Customer termination for convenience",
  "description": "A right to end the contract without proving breach, with its notice period and any fee.",
  "synonyms": [
    "T4C",
    "termination without cause",
    "convenience termination",
    "termination at will"
  ],
  "state": "PUBLISHED"
}
---
# Customer termination for convenience

## Position

- **Preferred:** Customer may terminate for convenience on 90 days' notice with no fee.
- **Fallback:** Customer may terminate for convenience on 180 days' notice with a fee of up to 3 months of fees.
- **Walk-away:** Customer may terminate for convenience on 365 days' notice.

## Parameters

- preferred: `customer_right: true, notice_days_max: 90, fee: "none"`
- fallback: `customer_right: true, notice_days_max: 180, fee_max: "3 months of fees"`
- walk-away: `customer_right: true, notice_days_max: 365`

## Rationale

Without a convenience right, the customer is locked in through any change in its business. A missing right is below walk-away.

## Notes

Only the customer's right counts. A vendor's right to terminate for convenience is a separate risk.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
