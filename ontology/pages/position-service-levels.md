{
  "domain": "Firm/Corporate",
  "display_name": "Availability commitment",
  "description": "Measurable performance commitments, such as monthly availability.",
  "synonyms": [
    "SLA",
    "service level agreement",
    "availability commitment",
    "uptime",
    "service levels"
  ],
  "state": "PUBLISHED"
}
---
# Availability commitment

## Position

- **Preferred:** Monthly availability of at least 99.95%.
- **Fallback:** Monthly availability of at least 99.9%.
- **Walk-away:** Monthly availability of at least 99.5%.

## Parameters

- preferred: `availability_pct_min: 99.95`
- fallback: `availability_pct_min: 99.9`
- walk-away: `availability_pct_min: 99.5`

## Rationale

Availability should match the operational dependence on the service. The firm default for production cloud services is 99.9%.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
