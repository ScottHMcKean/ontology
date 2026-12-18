{
  "domain": "Firm/Corporate",
  "display_name": "Automatic renewal",
  "description": "The initial term, whether the agreement renews automatically, and the notice needed to stop renewal.",
  "synonyms": [
    "term",
    "auto-renewal",
    "automatic renewal",
    "renewal",
    "non-renewal notice"
  ],
  "state": "PUBLISHED"
}
---
# Automatic renewal

## Position

- **Preferred:** No automatic renewal. The contract ends at the end of the initial term unless renewed in writing.
- **Fallback:** Automatic renewal is acceptable if the customer can opt out on at most 60 days' notice.
- **Walk-away:** Automatic renewal with at most 90 days' notice to opt out.

## Parameters

- preferred: `auto_renew: false`
- fallback: `auto_renew: true, nonrenewal_notice_days_max: 60`
- walk-away: `auto_renew: true, nonrenewal_notice_days_max: 90`

## Rationale

Long opt-out notice periods lock the customer in. The notice a customer must give should be shorter than its budgeting cycle.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
