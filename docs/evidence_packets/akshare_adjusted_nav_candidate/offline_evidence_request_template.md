# Offline Evidence Request Template

## Purpose

This template requests offline evidence for the AkShare / Tiantian /
Eastmoney adjusted NAV candidate route.

It is a request template only. It does not collect evidence, verify evidence,
approve a source, approve local libraries, approve adjusted NAV, unlock any
gate, or permit real backtest use.

## Current Decision State

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED`.
- Current state remains `BACKTEST_CREDIBILITY_BLOCKED`.
- `adjusted_nav_complete_count=0`.
- `adjusted_nav_complete_codes=[]`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Evidence Request Scope

Provide offline, reviewable evidence for the items below. Do not fetch,
backfill, probe, import third-party libraries for validation, run a real
backtest, run checkers, run pytest, run pipelines, create CSV files, create
manifests, create allowlists, create pilot NAV files, write `data/**`, or
write `results/**` as part of responding to this request.

Evidence should be supplied as future offline documentation or frozen sample
artifacts only after separate authorization. This template itself is not an
authorization to create those artifacts.

## 1. Provider / Source Identity

Requested evidence:

- Legal provider/source name.
- Source owner or publisher.
- Source authority for the NAV-like values.
- Relationship between AkShare, Tiantian, Eastmoney, and the underlying source
  owner.
- Whether AkShare is only a transport wrapper, a normalized interface, or a
  publisher of original data.

Requested answer:

```text
Provider/source name:
Source owner/publisher:
AkShare role:
Tiantian/Eastmoney role:
Source authority basis:
Open questions:
```

## 2. Endpoint / File Identity

Requested evidence:

- Exact endpoint, page, file, table, export, API route, or dataset identifier.
- Stable source URL or offline source reference, if one exists.
- Required request parameters or file naming convention.
- Fund code identifier convention.
- Date range behavior and pagination behavior.

Requested answer:

```text
Endpoint/file identity:
Source URL or offline reference:
Required parameters:
Fund code format:
Date range behavior:
Pagination/export behavior:
Open questions:
```

## 3. License / Terms

Requested evidence:

- Terms of use or license text reference.
- Permission for research use.
- Permission or limits for local storage.
- Redistribution limits.
- Attribution requirements.
- Access constraints, login requirements, rate limits, or paid-use constraints.

Requested answer:

```text
License/terms reference:
Research use permitted:
Local storage permitted:
Redistribution permitted:
Attribution requirements:
Access constraints:
Open questions:
```

## 4. Retrieval Method

Requested evidence:

- Manual export, browser download, documented API, vendor export, or other
  retrieval method.
- Whether the method can be reproduced offline from frozen artifacts.
- Whether the method avoids live network access during validation.
- Whether retrieval creates any side effects.

Requested answer:

```text
Retrieval method:
Manual or automated:
Network required for retrieval:
Offline replay possible:
Side effects:
Open questions:
```

## 5. Source Version / Publication Date

Requested evidence:

- Source version, page version, API version, package version, or publication
  timestamp where applicable.
- Date and time the evidence was published or exported.
- Timezone basis.
- Whether historical rows can change after first publication.

Requested answer:

```text
Source/API/page/package version:
Publication/export date:
Publication/export time:
Timezone:
Historical revision policy:
Open questions:
```

## 6. Field Dictionary

Requested evidence:

- Full field list.
- Field names in original language and normalized names, if any.
- Data type for each field.
- Unit, currency, timezone, and date convention.
- Null, missing, suspended, duplicate, and revised-row behavior.
- Explicit mapping for every NAV-like field.

Requested answer:

```text
Field dictionary reference:
NAV-like fields:
Date fields:
Currency fields:
Null/missing behavior:
Duplicate/revision behavior:
Open questions:
```

## 7. Adjusted NAV Semantics

Requested evidence:

- Proof that the target field is adjusted NAV, or proof of a fully specified
  transform that can produce an adjusted NAV candidate.
- Clear distinction from unit NAV, accumulated NAV, cumulative NAV, and legacy
  `nav`.
- Adjustment convention and base/indexing rules.
- Whether fees, costs, distributions, splits, or FX are embedded.

Requested answer:

```text
Target adjusted NAV field or transform:
Why this is not unit NAV:
Why this is not accumulated/cumulative NAV:
Adjustment convention:
Base/indexing rules:
Embedded items:
Open questions:
```

## 8. Dividend / Reinvestment Treatment

Requested evidence:

- Cash distribution handling.
- Reinvestment assumption.
- Reinvestment price.
- Ex-dividend date, record date, payment date, and publication timing.
- Whether historical values are retroactively adjusted after distributions.

Requested answer:

```text
Cash dividend treatment:
Reinvestment assumption:
Reinvestment price:
Distribution dates used:
Retroactive adjustment behavior:
Open questions:
```

## 9. Split / Share-Class Treatment

Requested evidence:

- Fund split, merger, conversion, share-class change, and share-count change
  treatment.
- Whether source rows are adjusted across share-class changes.
- How old and new fund codes/classes map, if applicable.

Requested answer:

```text
Split treatment:
Merger/conversion treatment:
Share-class treatment:
Fund code/class mapping:
Retroactive adjustment behavior:
Open questions:
```

## 10. FX / Currency Basis

Requested evidence:

- Source currency.
- RMB class handling.
- Whether FX is embedded in the NAV value.
- FX rate source, timestamp, and reference date if a transform uses FX.
- Cross-market valuation basis for QDII holdings.

Requested answer:

```text
Source currency:
RMB class basis:
FX embedded:
FX source and timestamp:
Cross-market valuation basis:
Open questions:
```

## 11. QDII Timing Fields

Requested evidence:

- `valuation_date`.
- `publication_datetime`.
- `visible_date`.
- `trade_date`.
- Execution availability.
- NAV publication lag.
- China and overseas holiday handling.
- Stale NAV handling.

Requested answer:

```text
valuation_date definition:
publication_datetime definition:
visible_date definition:
trade_date definition:
Execution availability:
Publication lag:
Holiday handling:
Stale NAV handling:
Open questions:
```

## 12. Frozen-Universe Coverage

Requested evidence:

- Coverage for the frozen in-scope universe.
- Explicit status for missing QDII codes: `026207`, `026247`, `026292`,
  `026439`, `026647`, and `026704`.
- Start and end date coverage by fund.
- Missing-data policy.
- Whether any rows are unit-only, accumulated-only, or adjusted NAV candidates.

Requested answer:

```text
Frozen universe definition:
Covered codes:
Missing codes:
Coverage start/end by code:
Missing-data policy:
NAV basis by code:
Open questions:
```

## 13. Sample Rows / Checksum

Requested evidence:

- Small frozen sample row set for review, only if separately authorized.
- Exact file name, byte size, row count, and checksum for each sample artifact.
- Column order and encoding.
- Confirmation that samples are not written under `data/**` or `results/**`
  unless separately authorized.

Requested answer:

```text
Sample artifact name:
Sample purpose:
Row count:
Byte size:
Checksum algorithm and value:
Encoding:
Storage location:
Open questions:
```

## 14. Read-Only Validation Design

Requested evidence:

- Proposed no-network validation design.
- Frozen input list.
- Expected checks for source identity, schema, field semantics, timing,
  coverage, checksums, and no write side effects.
- Explicit statement that validation must not run real backtests, factor
  mining, optimization, shadow, production, market/news/LLM, or pipelines.
- Explicit statement that validation must not unlock gates by itself.

Requested answer:

```text
Read-only validation goal:
Frozen inputs:
No-network guarantee:
No-write guarantee:
Checks to perform:
Forbidden checks/actions:
Expected output:
Gate impact:
Open questions:
```

## 15. Explicit Non-Approval Statement

Required statement in any future response:

```text
This evidence response is request-stage or candidate-stage evidence only.
It does not approve AkShare as an adjusted NAV source.
It does not approve local libraries as sources.
It does not approve any adjusted NAV source.
It does not prove real backtest credibility.
It does not unlock any gate.
The project remains BACKTEST_ELIGIBILITY_BLOCKED.
The project remains BACKTEST_CREDIBILITY_BLOCKED.
```

## Submission Boundary

Do not include live fetch output, backfill output, probe output, third-party
library import validation, checker output, pytest output, pipeline output,
real backtest output, market/news/LLM output, factor mining output,
optimization output, shadow output, production output, CSV manifests,
allowlists, pilot NAV files, or files under `data/**` or `results/**`.

The only acceptable next use of this template is to request and organize
offline evidence for a later human review. Any future source review,
validation, artifact creation, or gate re-evaluation requires separate
authorization.
