{
  "domain": "Firm/Corporate",
  "display_name": "Audit rights",
  "description": "The customer's right to audit the vendor's compliance, with notice and frequency terms.",
  "synonyms": [
    "audit",
    "right to audit",
    "inspection rights",
    "compliance audit"
  ],
  "state": "PUBLISHED"
}
---
# Audit rights

## Position

- **Preferred:** Customer may audit once a year on 30 days' notice.
- **Fallback:** Customer may audit once a year on 60 days' notice.
- **Walk-away:** Customer may audit on 90 days' notice. Receiving only a summary report is below walk-away.

## Parameters

- preferred: `audit_right: true, audit_notice_days_max: 30`
- fallback: `audit_right: true, audit_notice_days_max: 60`
- walk-away: `audit_right: true, audit_notice_days_max: 90`

## Rationale

For regulated data, the customer must be able to verify the vendor's controls, not only receive a summary.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
