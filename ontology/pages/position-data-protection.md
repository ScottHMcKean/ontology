{
  "domain": "Firm/Corporate",
  "display_name": "Security incident notice",
  "description": "Obligations on personal and customer data, including how fast the vendor must notify the customer of a security incident.",
  "synonyms": [
    "data processing",
    "privacy",
    "personal data",
    "breach notification",
    "security incident notice"
  ],
  "state": "PUBLISHED"
}
---
# Security incident notice

## Position

- **Preferred:** Vendor notifies the customer of a security incident within 24 hours of discovery.
- **Fallback:** Vendor notifies the customer within 72 hours of discovery and gives the information needed for regulatory reporting.
- **Walk-away:** Vendor notifies the customer within 120 hours of discovery. Anything longer, or 'without undue delay', is below walk-away.

## Parameters

- preferred: `breach_notice_hours_max: 24`
- fallback: `breach_notice_hours_max: 72`
- walk-away: `breach_notice_hours_max: 120`

## Rationale

The customer must meet its own reporting duties, which run from its awareness of the incident. A vague notice term delays that clock. A client's regulator can require a shorter window (see client posture).

## Notes

A notice term with no number ('without undue delay') is treated as missing, not as a fallback.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
