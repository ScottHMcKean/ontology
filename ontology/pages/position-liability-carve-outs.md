{
  "domain": "Firm/Corporate",
  "display_name": "Liability carve-outs",
  "description": "Claims excluded from the liability and indemnity caps, such as confidentiality breaches or data breaches.",
  "synonyms": [
    "carve-out",
    "exclusions from the cap",
    "uncapped liability",
    "super-cap"
  ],
  "state": "PUBLISHED"
}
---
# Liability carve-outs

## Position

- **Preferred:** Confidentiality breaches and data breaches sit outside both the general cap and the indemnity cap.
- **Fallback:** Confidentiality breaches are uncapped. Data breach claims stay under the indemnity cap.
- **Walk-away:** Confidentiality breaches are uncapped. Nothing less is acceptable.

## Parameters

- preferred: `confidentiality_carved_out: true, data_breach_carved_out: true`
- fallback: `confidentiality_carved_out: true, data_breach_carved_out: false`
- walk-away: `confidentiality_carved_out: true`

## Rationale

Confidentiality breaches are the hardest loss to size and the easiest to hide. Fallback and walk-away coincide on confidentiality: it must be carved out.

## Notes

Check every cap in the contract. A carve-out that appears only in a recital or definition does not count.

## Sources

- data/playbooks/limitation-of-liability.md
- ontology/playbook/positions.json
