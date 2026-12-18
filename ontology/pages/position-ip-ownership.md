{
  "domain": "Firm/Corporate",
  "display_name": "Ownership of outputs",
  "description": "Who owns customer data, generated outputs and the vendor's platform.",
  "synonyms": [
    "intellectual property",
    "IP ownership",
    "work product",
    "ownership of outputs",
    "licence"
  ],
  "state": "PUBLISHED"
}
---
# Ownership of outputs

## Position

- **Preferred:** Customer owns customer data and all outputs generated for it.
- **Fallback:** Vendor owns outputs but grants the customer a perpetual licence to use them for its internal business.
- **Walk-away:** Customer owns customer data at all times. Outputs may be licensed to the customer on a perpetual basis.

## Parameters

- preferred: `customer_owns_outputs: true`
- fallback: `customer_owns_outputs: false, perpetual_licence_to_outputs: true`
- walk-away: `customer_owns_customer_data: true, perpetual_licence_to_outputs: true`

## Rationale

Outputs are the work the customer pays for. Customer data must stay the customer's in every case.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
