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

The next allowed action is to design and freeze the assembly scope and
authorization boundary for a real-source evidence packet under the approved
contract design in
`minimum_real_source_evidence_packet_contract.md`. Formal contract status is
`REAL_SOURCE_CONTRACT_APPROVED` based on independent review decision
`d3c6966812cf269fae4c985082ca17b6f6d14d20` of normative baseline
`e2e11a126210d84d47ffd8efd72955e9b68a9167` (`PASS`; N-01 and F-01 through F-07
`CLOSED`; 0 new required findings). Actual packet status remains
`REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
`read_only_evidence_probe_eligible=false`. After the assembly design is frozen,
submit the actual packet, complete independent packet admission review, and only
then discuss probe eligibility. Probe eligibility still requires a separate,
bounded, explicit execution authorization. Any future evidence packet work must
stay read-only and must not fetch, backfill, probe, validate, or promote any
source unless those later reviews pass and the exact later action is separately
authorized.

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
