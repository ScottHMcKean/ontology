{
  "domain": "Firm/Corporate",
  "display_name": "Security certification",
  "description": "The vendor's security program and any independent certification, such as SOC 2 Type II or ISO/IEC 27001.",
  "synonyms": [
    "information security",
    "security measures",
    "safeguards",
    "certification",
    "SOC 2"
  ],
  "state": "PUBLISHED"
}
---
# Security certification

## Position

- **Preferred:** Vendor holds SOC 2 Type II and ISO/IEC 27001 certifications and provides the reports annually.
- **Fallback:** Vendor holds a SOC 2 Type II report and provides it on request.
- **Walk-away:** Vendor commissions an independent security assessment at least annually and shares the summary.

## Parameters

- preferred: `certification_all_of: ["SOC 2 Type II", "ISO/IEC 27001"]`
- fallback: `certification_any_of: ["SOC 2 Type II"]`
- walk-away: `annual_independent_assessment: true`

## Rationale

Independent assurance is the only practical way for a customer to check a vendor's controls. A bare statement of 'industry practice' is not enough.

## Notes

None.

## Sources

- firm default for this synthetic corpus; no playbook file yet
- ontology/playbook/positions.json
