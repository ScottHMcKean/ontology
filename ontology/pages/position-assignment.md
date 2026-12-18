{
  "domain": "Firm/Corporate",
  "display_name": "Vendor assignment",
  "description": "Whether a party may transfer the agreement, and whether consent is needed.",
  "synonyms": [
    "assignment and transfer",
    "change of control",
    "transfer of agreement",
    "successors and assigns"
  ],
  "state": "PUBLISHED"
}
---
# Vendor assignment

## Position

- **Preferred:** Vendor needs consent to assign, with no exceptions.
- **Fallback:** Vendor needs consent to assign, except to an affiliate on written notice.
- **Walk-away:** Vendor needs consent, except to an affiliate or a successor on written notice.

## Parameters

- preferred: `vendor_assignment_requires_consent: true, affiliate_exception_on_notice: false, successor_exception: false`
- fallback: `vendor_assignment_requires_consent: true, affiliate_exception_on_notice: true, successor_exception: false`
- walk-away: `vendor_assignment_requires_consent: true, affiliate_exception_on_notice: true, successor_exception: true`

## Rationale

The customer chose this vendor for its controls. Free assignment can move the data to a party the customer never assessed.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
