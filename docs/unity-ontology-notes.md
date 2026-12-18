# Unity Ontology notes (Dec 2026)

## Model
- **Modeled knowledge** (you define it): domains, subdomains (up to 5 levels), Pages, metric views, certification.
- **Learned knowledge**: snippets extracted from assets and usage. Not editable; ranked below modeled knowledge.
- Domain = governed tag (`tag_key`, e.g. `Firm/Corporate/Kestrel-Logistics`). Create the tag policy first, then the domain.
- Pages belong to exactly one domain. States: `DRAFT`, `PUBLISHED`. Certification via `system.certification_status`.

## APIs
- Domains: `GET/POST /api/2.0/domains`, `PATCH/DELETE /api/2.0/domains/{id}` (`update_mask` required, `force` on delete). Needs `MANAGE DISCOVER`.
- Pages: `/api/2.0/knowledge/pages` (create, list with `filter` on domain and state), `PATCH /api/2.0/knowledge/pages/{id}?update_mask=...`. Publish by setting `state`.
- Governed tags: tag policies API (`w.tag_policies`).
- Display names and Discover section customisation are not in the REST API or Terraform.

## Ontology MCP (on the Genie One MCP server)
- `ontology_search`: returns Pages and snippets (context only, no SQL).
- `ontology_get_asset_info`: full Page body or asset detail.
- `ontology_create_page`: always creates a DRAFT for a steward to publish.
- `ontology_submit_feedback`: records usefulness metadata.
- Cannot list domains; the caller must know the domain id. Search returns Page metadata, not the body.
- Source: internal docs draft dated 2026-12-10; tool names and rollout flags were still changing. Verify against the live `tools/list`.

## Open items for the sprint
- Permissions follow the user, so wall tests need two principals with different domain grants.
- Valid-time facts are not covered by Memory History (learned-time only). Model validity in Page bodies or Delta.
- Ontology storage has no customer-managed keys today.
- Pricing: free until 2027-02-01, then DBUs.
