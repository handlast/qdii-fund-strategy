# Source Approval Review Rubric

## Purpose

This document defines the future review rubric for deciding whether the
AkShare / Tiantian / Eastmoney adjusted NAV candidate route is credible enough
to enter a separate source approval decision.

This is a review rubric only. It is not an approval record, not evidence
collection, not evidence verification, not source approval, and not a gate
unlock.

## Current Status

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

## Review Scope

This rubric applies only to adjusted NAV source credibility for the
AkShare / Tiantian / Eastmoney candidate route.

The review may evaluate:

- whether the source identity is credible.
- whether the NAV-like field semantics prove adjusted NAV.
- whether source terms allow the intended use.
- whether timing, coverage, checksums, and read-only reproducibility are
  reviewable.

The review must not evaluate strategy return, alpha, drawdown, Sharpe,
optimization quality, factor quality, shadow readiness, production readiness,
or any real backtest result.

## Prerequisites

This rubric may be used only after the candidate packet has reached the
`evidence complete` stage under the offline evidence review checklist.

Required before source approval review can start:

- all required offline evidence categories are present.
- evidence is internally reviewable without live fetch, probe, backfill, or
  third-party import validation.
- source identity, endpoint/file identity, field dictionary, terms,
  adjusted NAV semantics, QDII timing, coverage, samples, checksums, and
  read-only validation design are included.
- evidence completeness has been recorded separately from source approval.

If evidence is missing, ambiguous, or not reviewable, the route must remain
blocked and must not enter source approval review.

## Minimum Approval Evidence

A future source approval decision cannot be considered unless all items below
are present and pass review:

- Legal provider/source identity, source owner or publisher, and source
  authority for the NAV-like values.
- Exact endpoint, file, table, export, API route, or dataset identifier tied to
  the reviewed evidence.
- Clear relationship between AkShare, Tiantian, Eastmoney, and the underlying
  source owner.
- License or terms showing whether research use, local storage, attribution,
  access, and redistribution are permitted or constrained.
- Full field dictionary for all date, currency, NAV-like, and metadata fields.
- Proof that the target field is adjusted NAV, or a fully specified transform
  that can produce an adjusted NAV candidate.
- Explicit distinction from unit NAV, accumulated NAV, cumulative NAV, and
  legacy `nav`.
- Dividend and reinvestment treatment.
- Split, merger, conversion, share-class, and fund-share change treatment.
- FX and currency basis for RMB QDII classes and any cross-market valuation.
- QDII timing definitions for `valuation_date`, `publication_datetime`,
  `visible_date`, `trade_date`, execution availability, publication lag,
  holidays, and stale NAV handling.
- Frozen-universe coverage, including explicit status for `026207`, `026247`,
  `026292`, `026439`, `026647`, and `026704`.
- Sample rows, row counts, byte sizes, encodings, column order, and checksums.
- Read-only reproducibility design using frozen inputs and no write side
  effects.
- A planned independent approval decision record.

All minimum evidence is mandatory. There is no partial approval.

## Mandatory Rejection Criteria

Any item below requires rejection or continued blocked status:

- Source owner, provider, publisher, or authority is missing or inferred only
  from library names, endpoint names, screenshots, or interface labels.
- Endpoint, file, table, export, API route, or dataset identity is missing,
  unstable, or not tied to the submitted evidence.
- License or terms are missing, prohibit the intended use, or leave research
  use, local storage, attribution, access constraints, or redistribution
  materially unclear.
- Field dictionary is incomplete or cannot define every NAV-like field.
- Adjusted NAV semantics are inferred from a field name only.
- `acc_nav`, accumulated NAV, cumulative NAV, unit NAV, or legacy `nav` is
  renamed, inferred, or promoted into `adjusted_nav`.
- Dividend, reinvestment, split, share-class, FX, currency, publication lag, or
  stale NAV treatment is missing or inconsistent.
- `valuation_date`, `publication_datetime`, or `visible_date` is missing,
  ambiguous, or treated as same-day availability without proof.
- Frozen-universe coverage is partial, unlabeled, checksum-free, or missing
  required in-scope QDII codes.
- Sample rows are mutable, checksum-free, not traceable to the source, or not
  manually reviewable.
- Reproducibility depends on live fetch, endpoint probing, backfill, data
  mutation, `data/**` writes, `results/**` writes, real backtests, checker
  runs, pytest, pipeline runs, market/news/LLM flows, factor mining,
  optimization, shadow, or production flows.
- AkShare adapter availability, local library importability, package version,
  or wrapper behavior is used as a substitute for source approval evidence.
- The review attempts to unlock gates or approve a source without a separate
  decision record.

## Adjusted NAV Field Semantics

The reviewed evidence must prove the exact meaning of `adjusted_nav`.

At minimum, the decision record must be able to state:

- source field name or transform name.
- original source label and normalized label.
- whether the value is a level, index, price-like value, or return-derived
  value.
- base value or indexing convention, if any.
- whether distributions, reinvestment, splits, share-class changes, fees, costs,
  FX, or currency conversion are embedded.
- why the value is not unit NAV, accumulated NAV, cumulative NAV, or legacy
  `nav`.

If any of these semantics cannot be proven from the evidence, source approval
must be rejected.

## Dividend And Reinvestment Treatment

The reviewed evidence must define how distributions affect the adjusted NAV
series.

Required items:

- cash distribution handling.
- reinvestment assumption.
- reinvestment price or formula.
- ex-dividend date, record date, payment date, and publication timing.
- whether historical rows are retroactively adjusted.
- how missing or revised distribution records are handled.

Unknown dividend or reinvestment treatment is a mandatory rejection.

## QDII Timing Requirements

The reviewed evidence must define separate timing fields and must not assume
same-day visibility.

Required definitions:

- `valuation_date`: date the NAV value economically represents.
- `publication_datetime`: date and time the value was published by the source,
  including timezone.
- `visible_date`: first date the value could be used by the project without
  lookahead.
- `trade_date`: date used for simulated or real execution logic, if applicable.
- publication lag between valuation and visibility.
- China and overseas holiday handling.
- stale NAV behavior.

If `valuation_date`, `publication_datetime`, and `visible_date` cannot be
separated, the route must not be approved for credible adjusted NAV use.

## Frozen-Universe Coverage

The review must confirm coverage against the frozen in-scope universe, not only
against convenient samples.

Required coverage evidence:

- frozen universe definition.
- covered and missing fund codes.
- start and end date by fund code.
- NAV basis by fund code.
- missing-data policy.
- explicit status for `026207`, `026247`, `026292`, `026439`, `026647`, and
  `026704`.
- evidence that coverage does not silently mix adjusted NAV, accumulated NAV,
  unit NAV, and legacy `nav`.

Partial coverage may be documented as evidence, but it cannot approve the route
as a credible adjusted NAV source for real backtest credibility.

## License And Terms

The review must include a terms or license basis that is sufficient for the
intended project use.

Required review points:

- research/backtest use permission.
- local storage permission.
- redistribution limits.
- attribution requirements.
- access constraints, login requirements, payment constraints, or rate limits.
- whether sample rows and checksums can be retained for audit.

Missing or unclear terms keep the route blocked.

## Reproducibility And Read-Only Validation

The evidence must support a future read-only validation process.

The design must specify:

- frozen input artifacts.
- expected schema and checksum checks.
- expected source identity, field semantics, timing, and coverage checks.
- no-network guarantee.
- no-write guarantee for `data/**` and `results/**`.
- no backfill, probe, real backtest, factor mining, optimization, shadow, or
  production side effects.
- expected review output.
- explicit statement that validation output cannot unlock gates by itself.

This rubric does not run validation. It only defines what a future
separately authorized validation design must prove.

## Sample Rows And Checksum Manual Review

Sample rows and checksums are required for human review before any source
approval decision.

The reviewer must be able to inspect:

- exact artifact name.
- artifact purpose.
- row count.
- byte size.
- checksum algorithm and value.
- encoding and column order.
- selected sample rows across multiple funds and dates.
- at least one example showing QDII timing fields.
- at least one example showing distribution or adjustment treatment if such an
  event exists in the covered period.
- traceability from sample rows back to source identity and field dictionary.

Checksum presence is necessary but not sufficient. Manual review must confirm
that sampled rows match the documented semantics and timing.

## AkShare And Local Library Boundary

AkShare, local libraries, adapters, wrappers, and package versions can only be
route or tool evidence.

They can help identify how data might be retrieved or normalized, but they
cannot by themselves prove:

- source ownership.
- legal permission.
- adjusted NAV semantics.
- dividend or reinvestment treatment.
- QDII timing visibility.
- frozen-universe coverage.
- checksum traceability.
- source approval.

No local library or AkShare adapter may be approved as the source unless the
underlying source evidence independently satisfies this rubric.

## Approval Decision Boundary

Approval, if ever considered, must be recorded in a separate independent
decision record. That record must state the reviewed evidence, reviewer,
decision date, approved scope, limitations, rejection handling, and gate impact.

This rubric cannot approve the source automatically. Passing every rubric item
only means a future reviewer may create and evaluate a separate source approval
decision record.

Gate re-evaluation, if ever considered, must be separately authorized after a
source approval decision exists. This rubric has no gate impact.

## Explicit Non-Approval Statement

This review rubric is planning documentation only.
It does not collect evidence.
It does not verify evidence.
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
The project remains `BACKTEST_ELIGIBILITY_BLOCKED`.
The project remains `BACKTEST_CREDIBILITY_BLOCKED`.
