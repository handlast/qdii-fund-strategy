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
- `assembly_authorized=false`.
- Real evidence received: no.
- Real evidence assembled: no.
- Actual packet status: `REAL_SOURCE_PACKET_NOT_SUBMITTED`.
- `read_only_evidence_probe_eligible=false`.
- Real backtest credibility: still blocked.
- Gate unlock: no.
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
  `ASSEMBLY_PLAN_APPROVED`; no assembly authorization.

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

The only next step is to request a separate, explicit, bounded assembly
authorization. Until that authorization is granted, real evidence must not be
assembled. Even if it is granted later, it permits only offline assembly under
the approved plan; it does not establish packet admission, probe eligibility,
probe execution authorization, source or adjusted NAV approval, real-backtest
authorization, or Gate clearance.

## Forbidden Actions

- Do not fetch data.
- Do not backfill data.
- Do not probe live endpoints.
- Do not run a real backtest.
- Do not run checker, pytest, pipeline, market/news/LLM, factor mining,
  optimization, shadow, or production flows.
- Do not create CSV, manifest, allowlist, pilot NAV, data, or result artifacts.
- Do not approve AkShare.
- Do not approve an `adjusted_nav_source_contract`.
- Do not unlock any gate.
- Do not treat `acc_nav` as `adjusted_nav`.
