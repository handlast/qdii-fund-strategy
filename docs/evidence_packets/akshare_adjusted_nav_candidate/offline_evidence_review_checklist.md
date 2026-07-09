# Offline Evidence Review Checklist

## Purpose

This checklist defines how a future human review should evaluate offline
evidence submitted for the AkShare / Tiantian / Eastmoney adjusted NAV
candidate route.

It does not collect evidence, verify evidence, approve a source, approve local
libraries, approve adjusted NAV, run validation, run a backtest, or unlock any
gate. Current status remains no approval / blocked.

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

## Review Stage Labels

Use these labels exactly when reviewing future offline evidence:

- Evidence received: evidence files or written answers were provided for
  review. This label does not mean the evidence is complete, correct, usable,
  or approved.
- Evidence complete: all required evidence categories are present and internally
  reviewable. This label does not mean the source is approved.
- Source approval review eligible: evidence appears complete enough to enter a
  separate `adjusted_nav_source_contract` review. This label does not mean the
  source is approved.
- Source approved: only a later explicit source approval decision can assign
  this label. This checklist cannot assign it.

Current allowed label: evidence planning only. No current evidence packet is
complete, source approval review eligible, or source approved.

## Review Rules

- Review must be based only on offline submitted evidence.
- Review must not fetch data, backfill data, probe endpoints, import
  third-party libraries for validation, run real backtests, run checkers, run
  pytest, run pipelines, create CSV files, create manifests, create allowlists,
  create pilot NAV files, write `data/**`, or write `results/**`.
- Library names, local package availability, endpoint names, screenshots,
  policy rows, allowlists, accumulated NAV, cumulative NAV, unit NAV, and
  legacy `nav` cannot by themselves prove adjusted NAV source approval.
- Any unclear or missing item keeps the route blocked.

## Checklist

| Area | Review question | Required for "evidence complete" | Blocking result |
| --- | --- | --- | --- |
| Provider/source identity | Is the provider/source identity traceable to a legal source owner or publisher? | Provider name, source owner, publisher role, AkShare role, Tiantian/Eastmoney role, and source authority are explicit. | Provider, owner, or authority is missing, ambiguous, or only inferred from library/interface names. |
| Endpoint/file identity | Is the endpoint, file, table, export, API route, or dataset identifier stable? | Exact endpoint/file identity, parameters, fund-code convention, date-range behavior, and pagination/export behavior are recorded. | Endpoint identity is missing, unstable, undocumented, or cannot be tied to the submitted evidence. |
| License/terms | Do license or terms allow the intended research/backtest use? | Terms reference covers research use, local storage, redistribution limits, attribution, access constraints, and any rate/login/payment limits. | Terms are missing, prohibit use, do not address research/backtest use, or leave storage/redistribution unclear. |
| Retrieval method | Is retrieval reproducible and read-only from the evidence path? | Manual/export/API/vendor method is documented, reproducible, side-effect-free, and separable from validation. | Method requires undocumented live probing, mutation, backfill, scraping side effects, or unverifiable steps. |
| Source version/publication date | Are source version and publication/export dates explicit? | Source/API/page/package version, export/publication date and time, timezone, and historical revision policy are recorded. | Version, timestamp, timezone, or revision policy is missing or inconsistent. |
| Field dictionary | Is the field dictionary sufficient to prove adjusted NAV semantics? | Full field list, original and normalized names, types, units, currency, date convention, null behavior, duplicate/revision behavior, and every NAV-like field mapping are present. | NAV-like fields are undefined, overloaded, translated ambiguously, or missing type/unit/date semantics. |
| Adjusted NAV semantics | Does the submitted evidence prove the adjusted NAV field or transform? | Evidence distinguishes adjusted NAV from unit NAV, accumulated NAV, cumulative NAV, and legacy `nav`; adjustment convention and base/indexing rules are explicit. | Adjusted NAV is inferred from a name only, confused with `acc_nav`, cumulative NAV, unit NAV, or an undocumented transform. |
| Dividend/reinvestment treatment | Is dividend reinvestment or复权 treatment explicit? | Cash distribution handling, reinvestment assumption, reinvestment price, ex-dividend/record/payment timing, and retroactive adjustment behavior are documented. | Distribution handling or reinvestment basis is missing, inconsistent, or not tied to the adjusted NAV value. |
| Split/share-class/fund-share changes | Are split, share-class, conversion, merger, and fund-share changes handled explicitly? | Split, merger/conversion, share-class mapping, fund-code mapping, and retroactive adjustment behavior are documented. | Share-class or fund-share changes can affect continuity but are undocumented or manually guessed. |
| FX/currency basis | Is FX and currency basis explicit? | Source currency, RMB class basis, embedded FX status, FX source/timestamp if transformed, and cross-market valuation basis are documented. | Currency basis is unclear, FX is mixed across dates/classes, or RMB/QDII conversion treatment is unknown. |
| QDII timing | Are `valuation_date`, `publication_datetime`, and `visible_date` all defined? | Definitions and examples cover valuation date, publication datetime, visible date, trade date, execution availability, publication lag, holiday handling, and stale NAV handling. | Any of valuation/publication/visible timing is missing or same-day availability is assumed without proof. |
| Frozen-universe coverage | Does evidence cover the target fund set? | Coverage states the frozen universe, covered/missing codes, date ranges by code, missing-data policy, and NAV basis by code, including explicit status for `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`. | Target codes are missing, coverage is partial, basis differs by code without labels, or missing-data policy is absent. |
| Sample rows/checksum | Are sample rows and checksums sufficient for manual review? | Sample purpose, file name, row count, byte size, checksum algorithm/value, encoding, column order, and storage location are recorded. | Samples are absent, mutable, checksum-free, not tied to the source identity, or stored under disallowed paths. |
| Read-only validation design | Does the design avoid data fetch, backfill, and probe? | Frozen inputs, no-network guarantee, no-write guarantee, checks, expected output, and explicit no-gate-impact statement are documented. | Design requires network, backfill, probe, data/result writes, real backtests, checker/pytest/pipeline runs, or gate mutation. |

## Review Outcome Matrix

| Outcome | Meaning | Allowed next step | Gate impact |
| --- | --- | --- | --- |
| Evidence received | A submission exists but has not passed completeness review. | Record received categories and missing categories. | None; remains blocked. |
| Evidence complete | Every checklist area has reviewable offline evidence. | Consider separate source approval review eligibility assessment. | None; remains blocked. |
| Source approval review eligible | Evidence completeness appears sufficient for a future `adjusted_nav_source_contract` review. | Run a separately authorized source approval review process. | None by itself; remains blocked. |
| Source approved | A separate future approval process explicitly approves the source. | Only then consider separately authorized gate re-evaluation. | Not granted by this checklist. |

This checklist can support only the first three labels. It cannot grant source
approval and cannot unlock a gate.

## Rejection Criteria

Any of the following keeps the candidate route blocked:

- Provider/source identity is not traceable.
- Endpoint/file identity is missing, unstable, or not tied to the evidence.
- License/terms are missing or do not permit the intended research/backtest
  use.
- Retrieval method is not reproducible or is not read-only.
- Source version, publication date, export date, timezone, or revision policy
  is unclear.
- Field dictionary is incomplete or cannot prove NAV-like field meanings.
- Adjusted NAV semantics are inferred rather than proven.
- Dividend/reinvestment or复权 treatment is missing.
- Split, share-class, conversion, merger, or fund-share change treatment is
  missing.
- FX/currency basis is missing or ambiguous.
- QDII `valuation_date`, `publication_datetime`, or `visible_date` is missing
  or ambiguous.
- Frozen-universe coverage is incomplete or does not explicitly cover required
  target codes.
- Sample rows, checksums, encoding, row counts, or byte sizes are missing.
- Read-only validation design requires fetch, backfill, probe, network access,
  `data/**` writes, `results/**` writes, real backtests, checker/pytest/pipeline
  runs, market/news/LLM flows, factor mining, optimization, shadow, or
  production.
- Evidence relies on AkShare availability, local library importability,
  endpoint names, screenshots, accumulated NAV, cumulative NAV, unit NAV,
  legacy `nav`, or allowlist policy as a substitute for adjusted NAV semantics.

## Explicit Non-Approval Statement

Any future review using this checklist must include this statement:

```text
This review is an offline evidence completeness review only.
It does not collect evidence.
It does not verify live data.
It does not approve AkShare as an adjusted NAV source.
It does not approve local libraries as sources.
It does not approve any adjusted NAV source.
It does not prove real backtest credibility.
It does not unlock any gate.
AkShare route approved source: no.
Local libraries approved source: no.
Adjusted NAV source approved: no.
Real backtest credibility: still blocked.
Gate unlock: no.
The project remains BACKTEST_ELIGIBILITY_BLOCKED.
The project remains BACKTEST_CREDIBILITY_BLOCKED.
```

## Current Conclusion

The current AkShare / Tiantian / Eastmoney route has an evidence request
template and a future review checklist, but it still has no approved adjusted
NAV source. Current status remains no approval / blocked / no gate unlock.
