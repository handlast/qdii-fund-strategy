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

The next allowed action is docs-only evidence indexing against the committed
spec. Any future evidence packet work must stay read-only and must not fetch,
backfill, probe, validate, or promote any source unless separately authorized.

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
