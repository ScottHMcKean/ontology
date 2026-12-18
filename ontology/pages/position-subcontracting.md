{
  "domain": "Firm/Corporate",
  "display_name": "Subcontracting",
  "description": "Whether the vendor may use subcontractors, with consent or notice, and whether the vendor stays liable for them.",
  "synonyms": [
    "subcontractors",
    "sub-processors",
    "delegation",
    "use of third parties"
  ],
  "state": "PUBLISHED"
}
---
# Subcontracting

## Position

- **Preferred:** Vendor needs the customer's consent before subcontracting material services.
- **Fallback:** Vendor may subcontract on 30 days' notice and remains liable for its subcontractors.
- **Walk-away:** Vendor may subcontract on 14 days' notice and remains liable for its subcontractors.

## Parameters

- preferred: `subcontracting_consent_required: true`
- fallback: `subcontracting_consent_required: false, subcontracting_notice_days_min: 30, vendor_remains_liable: true`
- walk-away: `subcontracting_consent_required: false, subcontracting_notice_days_min: 14, vendor_remains_liable: true`

## Rationale

Subcontractors handle customer data. Without notice, the customer cannot assess them.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
