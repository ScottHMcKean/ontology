{
  "domain": "Firm/Corporate",
  "display_name": "Vendor indemnity cap",
  "description": "The maximum a vendor pays for indemnified claims, usually a percentage of total contract value (TCV). Governs the data breach cap in the Kestrel and Alder agreements.",
  "synonyms": [
    "indemnity cap",
    "vendor indemnity cap",
    "cap on indemnification",
    "indemnification limit",
    "data breach cap"
  ],
  "state": "PUBLISHED"
}
---
# Vendor indemnity cap

## Position

- **Preferred:** Data breach cap of at least 20% of total contract value.
- **Fallback:** Data breach cap of at least 10% of total contract value. Below this needs partner approval.
- **Walk-away:** Data breach cap of at least 5% of total contract value. Do not sign below this.

## Parameters

- preferred: `cap_pct_tcv_min: 20`
- fallback: `cap_pct_tcv_min: 10`
- walk-away: `cap_pct_tcv_min: 5`

## Rationale

The cap should scale with the contract value and the customer's exposure. A client-documented exposure, such as an insurance retention, can raise the floor (see client posture).

## Notes

Kestrel's 15% floor is a client posture, not a change to this position. Priya Raman's 2026-03-18 email asked for 25% and settled no lower than 15%: the ask above the preferred line is a matter-level choice and is not recorded here.

## Sources

- data/playbooks/indemnity-caps.md
- ontology/pages/indemnity-caps.md
- data/email/M-2026-001/2026-03-18-playbook-and-ask.eml
- ontology/playbook/positions.json
