{
  "domain": "Firm/Corporate",
  "display_name": "IP and data indemnity",
  "description": "The vendor's obligation to defend and pay third-party claims, such as intellectual property infringement or data breach.",
  "synonyms": [
    "indemnity",
    "indemnify",
    "hold harmless",
    "defence and indemnity"
  ],
  "state": "PUBLISHED"
}
---
# IP and data indemnity

## Position

- **Preferred:** Vendor indemnifies for IP infringement and for data breaches it causes.
- **Fallback:** Vendor indemnifies for IP infringement. Data breach claims are handled under the indemnity cap.
- **Walk-away:** Vendor indemnifies for IP infringement. Nothing less is acceptable.

## Parameters

- preferred: `ip_indemnity: true, data_indemnity: true`
- fallback: `ip_indemnity: true, data_indemnity: false`
- walk-away: `ip_indemnity: true`

## Rationale

IP infringement indemnity is market standard and must be present. The data indemnity is the lever that makes the cap position matter.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
