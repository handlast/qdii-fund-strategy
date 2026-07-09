# Source Identity

## Candidate Route

AkShare is recorded only as a candidate route for adjusted NAV evidence
evaluation. It is not an approved adjusted NAV source.

The required packet standard is defined in
`docs/akshare_adjusted_nav_evidence_packet_spec.md`.

## Required Identity Fields

- Provider/source name.
- Upstream endpoint or file identity.
- Source access method.
- License or terms basis.
- Field dictionary for any NAV-like fields.
- Explicit adjusted NAV semantics.
- Dividend and reinvestment treatment.
- Split and share-class treatment.
- FX and currency basis.
- QDII valuation, publication, and visible-date timing.
- Frozen-universe coverage basis.
- Validation method and read-only command design.

## Current Known Local Evidence

- Framework credibility checkpoint: achieved.
- Framework human signoff: achieved.
- AkShare evidence packet spec: committed.
- Current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `adjusted_nav_complete_count=0`.
- `adjusted_nav_complete_codes=[]`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Missing Evidence

- Provider/source identity is not proven.
- Endpoint or file identity is not proven.
- License or terms have not been reviewed.
- Field dictionary is not provided.
- Adjusted NAV semantics are not proven.
- Dividend and reinvestment treatment is not proven.
- Split and share-class treatment is not proven.
- FX and currency basis is not proven.
- QDII valuation, publication, and visible-date timing are not proven.
- Frozen-universe coverage is not proven.
- Sample checksum is not available.
- Read-only validation command is not designed or run.

## Decision Status

- AkShare route approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.

## Non-Promotion Statement

This skeleton is an index of required evidence and known gaps only. It does not
promote AkShare, does not approve any adjusted NAV source, does not unlock any
gate, and does not allow `acc_nav` to be treated as `adjusted_nav`.
