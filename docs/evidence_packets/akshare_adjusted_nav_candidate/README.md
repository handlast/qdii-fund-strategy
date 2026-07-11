# AkShare Adjusted NAV Candidate Evidence Packet

## Purpose

This docs-only skeleton indexes the local evidence still required before the
AkShare route can be evaluated as an adjusted NAV candidate source.

The controlling specification is
`docs/akshare_adjusted_nav_evidence_packet_spec.md`.

This skeleton does not contain sample data, checksums, a coverage manifest,
validation results, source approval, or gate approval.

## Current Decision State

- Framework credibility checkpoint: achieved.
- Framework human signoff: achieved.
- AkShare evidence packet spec: committed.
- AkShare route approved source: no.
- Adjusted NAV source approved: no.
- Real-source assembly plan status: `ASSEMBLY_PLAN_APPROVED`.
- `assembly_plan_approved=true`.
- `assembly_authorized=true`, limited to
  `official_source_metadata_discovery_only` under authorization
  `AA-20260711-OFFICIAL-DISCOVERY-01`.
- `assembly_authorization_scope=official_source_metadata_discovery_only`.
- `evidence_received=no`.
- `evidence_complete=no`.
- Real evidence assembled: no.
- Actual packet status: `REAL_SOURCE_PACKET_NOT_SUBMITTED`.
- `read_only_evidence_probe_eligible=false`.
- Real backtest credibility: still blocked.
- `gate_unlock=false`.
- Current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `adjusted_nav_complete_count=0`.
- `adjusted_nav_complete_codes=[]`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Included Skeleton Files

- `README.md`: packet purpose, decision state, non-goals, and allowed next
  action.
- `source_identity.md`: candidate route identity fields, local evidence, and
  source decision status.
- `evidence_gap_log.md`: explicit missing or blocked evidence items.
- `minimum_real_source_evidence_packet_contract.md`: minimum official-source
  identity, semantics, timing, completeness, and bounded-probe requirements
  that must pass independent contract review before an actual source packet
  can enter admission review.
- `minimum_real_source_evidence_packet_assembly_plan.md`: formally approved
  assembly-method design fixed at
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688`.
- `minimum_real_source_evidence_packet_assembly_plan_formal_closeout.md`:
  independent formal transition from design-review PASS recorded to
  `ASSEMBLY_PLAN_APPROVED`.
- `minimum_real_source_evidence_packet_assembly_authorization.md`: bounded
  offline-intake authorization `AA-20260711-OFFLINE-INTAKE-01`, now withdrawn.
- `minimum_real_source_evidence_packet_assembly_authorization_withdrawal.md`:
  withdrawal record for `AA-20260711-OFFLINE-INTAKE-01`.
- `minimum_real_source_evidence_packet_official_source_discovery_authorization.md`:
  active, bounded official-source metadata discovery authorization for the two
  fixed pilots.
- `minimum_real_source_evidence_packet_official_content_review_authorization.md`:
  active, bounded authorization for a separately invoked public-browser review
  of official terms, schema, and document content; it permits only a docs-only
  report and no content retention, data interface, packet, or Gate action.
- `official_source_terms_schema_document_content_review.md`: the bounded
  review attempt under that authorization; browser access failed before
  external navigation, so no official content was read and every new
  terms/schema/documentary conclusion remains fail-closed.
- `official_source_metadata_012922.md`: official-page metadata directory for
  the `012922` pilot; no source content retained and no parent/classification
  code inferred.
- `official_source_metadata_021842.md`: official-page metadata directory for
  the `021842` pilot, including the officially supported `021842 -> 006373 ->
  2030-1040` mapping.
- `official_source_shared_evidence_layers.md`: scalable shared-reference model
  and two-pilot minimum metadata acceptance matrix.
- `official_source_agent_discovery_workflow.md`: repeatable three-agent
  workflow for bounded fund discovery, shared-layer deduplication, root review,
  and future delta-only reuse. The first run was agent-led research, not a
  collector script.

## Explicit Non-Goals

- No sample data.
- No checksum.
- No coverage manifest.
- No validation result.
- No CSV, manifest, allowlist, or pilot NAV artifact.
- No data artifact under `data/**`.
- No result artifact under `results/**`.
- No approval of AkShare as an adjusted NAV source.
- No gate unlock.

## Next Allowed Action

The evidence-packet assembly-method design is formally approved for exact plan
commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` after independent PASS review
commit `b117b176e250b952aee0add4e97f2ba72ba8cc8c`. This approval covers the method
only. Real evidence has not been received or assembled, the packet remains
`REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
`read_only_evidence_probe_eligible=false`.

Authorization `AA-20260711-OFFLINE-INTAKE-01` is withdrawn. Active
authorization `AA-20260711-OFFICIAL-DISCOVERY-01` permits only automatic,
docs-only official-source metadata discovery for `012922` and `021842` within
the Chinese CSRC disclosure platform, the official websites of E Fund and
Franklin Templeton Sealand Fund Management, and legal-publisher pages directly
referenced there. It may record official-page metadata, share-class to
parent-fund to classification mappings, evidence layers, and stated gaps.

The two-pilot official-source metadata directories and shared evidence-layer
report are complete. They show that company and parent-fund references can be
shared rather than collected once per share class. They do not establish
retention rights, source schema/revision semantics, historical first-visible
timestamps, authoritative no-event semantics, complete coverage, or FX basis.

Authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` now permits a future
separately invoked task to temporarily read allowed official public-browser
HTML, terms, schema/help content, and directly linked PDF body text for the
two fixed pilots. It may produce only a docs-only report of short quotations,
locations, URLs, dates, observation times, applicability, and
`established`/`partial`/`not_established` conclusions for access rights,
schema, timing, completeness/no-event, and FX blockers. This authorization
does not itself perform that review.

The separately invoked review attempt is recorded in
`official_source_terms_schema_document_content_review.md`. The required browser
runtime could not initialize before external navigation, so it did not visit an
official URL or read page/PDF content. It did not use a fallback network method.
Terms, schema, historical visibility, completeness, no-event, QDII, and FX
findings remain `not_established`; pre-existing identity metadata remains
metadata only. This report is not frozen evidence and does not change
`evidence_received`, approvals, packet status, or any Gate.

The content-review authorization does not permit saving or submitting source
content, creating frozen evidence/SHA-256/`evidence_id`, calling data
interfaces, using an API/curl/crawler/batch downloader, logging in or
bypassing restrictions, creating any packet artifact, writing `data/**` or
`results/**`, running a transform/checker/pytest/pipeline/backtest, approving
a source or adjusted NAV, or unlocking any Gate. The parent code for `012922`
remains recordable only when official content explicitly establishes it.

## Forbidden Actions

- Do not fetch data.
- Do not backfill data.
- Do not probe live endpoints.
- Do not create `packets/<packet_id>`, raw, normalized, or candidate artifacts.
- Do not download or retain PDF or webpage copies.
- Do not call historical NAV or corporate-action data interfaces.
- Do not bulk scrape funds.
- Do not run a real backtest.
- Do not run checker, pytest, pipeline, market/news/LLM, factor mining,
  optimization, shadow, or production flows.
- Do not create CSV, manifest, allowlist, pilot NAV, data, or result artifacts.
- Do not approve AkShare.
- Do not approve an `adjusted_nav_source_contract`.
- Do not unlock any gate.
- Do not treat `acc_nav` as `adjusted_nav`.
