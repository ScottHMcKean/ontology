{
  "domain": "Firm/Corporate",
  "display_name": "Payment terms",
  "description": "How long the customer has to pay an invoice, and any right to withhold disputed amounts.",
  "synonyms": [
    "payment",
    "net terms",
    "invoicing",
    "due date"
  ],
  "state": "PUBLISHED"
}
---
# Payment terms

## Position

- **Preferred:** Payment within 45 days of invoice.
- **Fallback:** Payment within 30 days of invoice.
- **Walk-away:** Payment within 15 days of invoice.

## Parameters

- preferred: `payment_days_min: 45`
- fallback: `payment_days_min: 30`
- walk-away: `payment_days_min: 15`

## Rationale

Longer terms help cash flow. The customer must be able to withhold disputed amounts in good faith.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
