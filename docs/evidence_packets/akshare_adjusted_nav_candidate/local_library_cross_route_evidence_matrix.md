# Local Library Cross-Route Evidence Matrix

## Scope

This document records the adjusted NAV evidence boundary for AkShare,
Tiantian, Eastmoney, local libraries, adapters, transports, and pandas-like
processing tools.

This is a docs-only evidence-boundary matrix. It is not data intake, not a
probe, not backfill, not import validation, not a backtest, not source
approval, and not a gate unlock.

## Core Rule

AkShare, Tiantian, Eastmoney, local libraries, adapters, and transports can at
most support route feasibility or consistency checks. They are route
candidates or access paths, not credible adjusted NAV sources by themselves.

Pandas is a processing/tooling layer. It can clean, join, compare, calculate,
or validate data that already has a qualified source identity, but it is not an
adjusted NAV source.

Agreement across multiple libraries can support consistency review only. It
cannot replace source identity, field semantics, license or terms review,
coverage proof, sample checksums, timing proof, or an independent source
approval decision.

## Matrix

| route/tool | role | possible upstream | useful evidence | blocking gaps | can_approve_adjusted_nav_source | allowed_status |
| --- | --- | --- | --- | --- | --- | --- |
| AkShare | Candidate route / access library. | Tiantian, Eastmoney, exchange-like public pages, vendor mirrors, or AkShare-maintained adapters depending on the endpoint. | Endpoint name, request/response schema, sample export, route reproducibility, and cross-route consistency observations. | Upstream owner not proven, endpoint/file identity not approved, license/terms not reviewed, adjusted NAV semantics not proven, dividend/reinvestment treatment missing, split/share-class treatment missing, FX/currency basis missing, QDII timing missing, frozen-universe coverage missing, checksum missing, independent approval missing. | no | route_feasibility_only |
| Tiantian | Possible upstream provider / source-route candidate. | Tiantian Fund published pages, files, APIs, or exports if independently documented. | Provider identity candidate, published field labels, sample files, timestamp evidence, and possible NAV field dictionary. | Field semantics not approved, adjusted NAV definition not proven, terms not reviewed, dividend/split/FX/QDII timing not proven, coverage/checksum evidence missing, independent approval missing. | no | source_candidate_unapproved |
| Eastmoney | Possible upstream provider / source-route candidate. | Eastmoney Fund published pages, files, APIs, or exports if independently documented. | Provider identity candidate, published field labels, sample files, timestamp evidence, and possible NAV field dictionary. | Field semantics not approved, adjusted NAV definition not proven, terms not reviewed, dividend/split/FX/QDII timing not proven, coverage/checksum evidence missing, independent approval missing. | no | source_candidate_unapproved |
| Local libraries | Candidate tooling / transport / adapter layer. | Whatever provider, endpoint, file, or database the library wraps. | Route inventory, available function names, schema observations, normalization behavior, and cross-library consistency checks. | Library name does not prove upstream owner, source terms, field meaning, adjustment convention, timing semantics, coverage, checksums, or approval. | no | tooling_only |
| Local adapters | Project or third-party adapter layer. | AkShare, Tiantian, Eastmoney, local files, databases, or other providers. | Mapping rules, schema normalization, row-level provenance fields, deterministic transforms, and rejection behavior for unknown NAV basis. | Adapter correctness cannot prove source credibility; upstream identity, field semantics, license, coverage, checksum, timing proof, and approval remain missing. | no | adapter_only |
| Transport route | Network, file, database, or cache access path. | Any upstream provider or local artifact. | Reproducible access path, file naming, response metadata, checksum transport, and no-write validation design. | Transport availability does not prove adjusted NAV semantics, provider authority, license, coverage, timing, or approval. | no | transport_only |
| pandas | Processing/tooling layer. | Already-sourced tables, CSVs, parquet files, database extracts, or API responses. | Deterministic joins, comparisons, type checks, duplicate-date checks, missing-value checks, checksum calculation, and consistency reports. | Processing output cannot create source truth; pandas cannot prove provider identity, field semantics, license, dividend/split/FX/QDII timing, coverage, checksum provenance, or approval by itself. | no | processing_only |
| Multiple-library agreement | Consistency support only. | Two or more route/tool outputs that may still share the same upstream or copied data source. | Same date/value comparisons, mismatch logs, schema differences, and anomaly detection. | Agreement may be circular or same-upstream; it cannot replace source identity, field semantics, license, coverage, sample checksum, timing proof, or independent approval. | no | consistency_support_only |

## Approval Boundary

The matrix above can support route feasibility review, route inventory, and
future offline evidence planning. It cannot approve an adjusted NAV source.

A future candidate still needs:

- provider/source identity.
- endpoint or source file identity.
- license or terms review.
- field dictionary for NAV-like values.
- explicit adjusted NAV semantics.
- dividend and reinvestment treatment.
- split and share-class treatment.
- FX and currency basis.
- QDII valuation, publication, visible-date, and execution timing proof.
- frozen-universe coverage proof.
- sample artifacts with checksums.
- read-only validation design from frozen inputs.
- independent source approval decision.
- separate later gate review.

## Current Status

```text
adjusted_nav_source_approved=no
AkShare route approved=no
local libraries approved=no
source_approval_status=not_approved
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
gate_unlock=no
```

No entry in this matrix changes the current source or gate state.
