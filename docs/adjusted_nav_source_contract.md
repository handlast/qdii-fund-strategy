# Adjusted NAV Source Contract

This document defines the read-only proof contract that any future adjusted
NAV source candidate must satisfy before it can enter the backtest credibility
evidence chain. It is not a source approval, not a data-fetch plan, not a
manifest update, and not a gate unlock.

## Research-Only Policy Boundary

The absence of an approved adjusted NAV source does not prohibit a bounded
internal research-only calculation from using already-present local inputs,
provided their use is otherwise permitted. Local presence is not treated as
proof of source permission, retention rights, or redistribution rights. The
calculation still requires explicit labels and scope:

- every result must carry `research_only=true` and its exact NAV/return basis;
- `unit_nav` and `acc_nav` may be used only as degraded or research bases, never
  as adjusted NAV or credible total-return evidence;
- missing or unit-only universe rows must be reported, not silently dropped;
- research-only output must not clear `missing_adjusted_nav_source`,
  `BACKTEST_CREDIBILITY_BLOCKED`, or any permission flag;
- this policy does not authorize network fetching, batch scraping, source
  approval, data retention, redistribution, factor mining, optimization,
  shadow mode, or production trading.
- no new `data/**` or `results/**` artifact may be written without a separate
  explicit write authorization.

Research eligibility and backtest credibility are separate results. A checker
may return `RESEARCH_BACKTEST_ELIGIBLE` while the credibility gate remains
`BACKTEST_CREDIBILITY_BLOCKED`.

## Qualified Adjusted NAV Source Criteria

- A qualified source must explicitly provide an adjusted NAV series for the fund. `acc_nav` is not `adjusted_nav`.
- The source must be clear enough to separate adjusted NAV from unit NAV, accumulated NAV, dividends, splits or share changes, FX treatment, and NAV publication lag.
- The allowlist is independent of this source contract. `docs/qdii_nav_backfill_allowlist.csv` only controls future backfill / policy guard eligibility; it is not the truth source for adjusted NAV.
- Current project state has no trusted adjusted NAV source.

## Candidate Source Entry Bundle

A candidate source cannot be evaluated until a read-only evidence bundle names
and freezes the source identity:

- `provider`: legal/provider identity and source owner.
- `endpoint_or_file`: exact endpoint, file path, table name, or published dataset
  identifier used for the sample.
- `license_or_terms`: terms, redistribution limits, and permitted research use.
- `retrieval_method`: manual download, documented API call, vendor export, or
  other method, with no implied full fetch or write path.
- `source_version_or_publication_date`: source version, as-of date, publication
  timestamp, or vendor release identifier.
- `sample_scope`: fund codes, date range, row count, and whether the sample is
  frozen-universe coverage, a tiny fixture, or an out-of-universe probe.
- `field_schema`: exact source columns, types, units, currency, timezone/date
  convention, and null handling.

Missing source identity keeps `missing_adjusted_nav_source` active. A docs note,
allowlist row, screenshot, partial memory record, or unexplained CSV column is
not a candidate source entry bundle.

## Field Semantics Proof

The candidate must define what `adjusted_nav` means before any checker or
manifest can treat it as adjusted NAV evidence:

- Whether the value includes cash dividend reinvestment, distribution treatment,
  split/share-class changes, fund share changes, and any corporate-action
  adjustments.
- Whether the value is unit-price based, total-return indexed, accumulated NAV,
  vendor-adjusted NAV, or another convention. If it is `acc_nav`, it must stay
  named `acc_nav`; it cannot be renamed to `adjusted_nav`.
- Currency and FX basis for QDII funds, including source currency, RMB class
  handling, FX timestamp or reference rate, and whether the series embeds FX.
- Whether fees, subscription/redemption costs, taxes, sales-channel fees, or
  platform costs are included. These should normally remain outside NAV unless
  the provider explicitly defines otherwise.
- Adjustment convention and formula reference, including base date/indexing if
  the adjusted series is normalized rather than a NAV-level field.

Unknown semantics reject the candidate. A field named `nav`, `unit_nav`,
`acc_nav`, `net_value`, `cumulative_nav`, or any translated synonym is not
`adjusted_nav` unless the source contract proves the adjusted-return semantics.

## Identity Checks

The proof chain must keep `unit_nav`, `acc_nav`, and `adjusted_nav` separate:

- `unit_nav` / legacy `nav` may be execution-price evidence or degraded
  research evidence only. It must not clear `missing_adjusted_nav_source`.
- `acc_nav` may be research-basis evidence after explicit policy approval. It
  must not impersonate `adjusted_nav` and must not create production-grade
  return claims.
- `adjusted_nav` requires a separately proven source field or transform with
  the field semantics above.
- Allowlist approvals, manifest flags, or docs can record decisions after proof;
  they cannot create adjusted NAV truth by themselves.
- If a row claims `adjusted_nav` while `has_adjusted_nav=false`, or derives the
  claim only from `acc_nav` / `unit_nav`, it must be rejected by fixture-level
  checks before any gate promotion is considered.

## QDII Timing Semantics

A QDII candidate must define the dates needed to avoid look-ahead use:

- `valuation_date`: the portfolio/NAV valuation date represented by the value.
- `publication_date` or `publication_timestamp`: when the fund company/provider
  made the NAV observable.
- `visible_date`: the earliest date the strategy/backtest may use the value.
- `trade_date`: the trade date or subscription/redemption request date that the
  value may affect.
- `execution_availability`: whether the NAV is available before signal
  generation, order submission, confirmation, or settlement.
- `nav_publication_lag`: rule for lag between valuation and visibility,
  including China holidays, overseas holidays, weekend handling, and stale NAV
  behavior.

If these dates are absent or ambiguous, the source may be logged only as an
unverified candidate. It cannot support factor inputs, optimization, shadow
observation, production, or a claim that current blocked returns are credible.

## Coverage And Data Quality Requirements

Before a candidate can be considered for any future gate re-evaluation, the
read-only evaluation must prove:

- Frozen-universe coverage, including every in-scope code and explicit handling
  of `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- Complete positive values for every required date/code after the chosen start
  date, with no zero or negative adjusted NAV values.
- No duplicate `(code, date)` rows unless the source contract defines a
  deterministic correction rule and the fixture proves it.
- Strictly monotonic dates per fund after normalization.
- Explicit missing-data policy: missing dates, suspensions, holidays, stale
  values, and terminated funds must be classified, not silently filled.
- Basis markers for every row: `nav_basis_used`, `return_basis`, `research_only`,
  `production_allowed=false`, and degraded reason when applicable.

Partial samples are allowed for read-only candidate-source evaluation fixtures
and bounded research-only calculations. They cannot clear
`missing_adjusted_nav_source` or support a credible, production, or shadow
conclusion.

## Reproducibility Requirements

Every future candidate evaluation must be reproducible from frozen inputs:

- Candidate-source contract file and source identity bundle.
- Sample file checksum or vendor export checksum.
- Manifest/checksum record for evaluated files.
- Config containing universe version, date range, expected fields, timing
  assumptions, and rejected-field aliases.
- Exact read-only command used for the evaluation.
- Code commit and checker/test version.
- Output limited to stdout or fixture-local test artifacts unless a future task
  explicitly authorizes a write path.

Without a reproducibility bundle, the candidate remains outside the proof chain.

## Rejection Rules

The following must not clear `missing_adjusted_nav_source`:

- Documentation text without a source identity bundle and sample/schema proof.
- `docs/qdii_nav_backfill_allowlist.csv` rows or any allowlist approval flag.
- `acc_nav`, accumulated NAV, cumulative NAV, or pilot accumulated-NAV files.
- `unit_nav`, legacy `nav`, execution NAV, or a computed return from unit NAV.
- Partial samples that do not cover the frozen universe.
- Unknown field semantics, unknown FX basis, unknown dividend/reinvestment
  treatment, unknown split/share-class handling, or unknown publication lag.
- A candidate that requires network fetch, full backfill, `data/**` writes, or
  `results/**` writes in order to be evaluated in the current blocked state.

Rejection keeps the gate blocked and keeps all allowed flags false.

## Allowed Next Step

The allowed next implementation step is either a minimal read-only
candidate-source evaluation fixture/checker design or a separately scoped
research-only calculation that consumes already-present local inputs and
preserves the labels and constraints above.

That future step must not fetch data, backfill NAV, update allowlist rows, update
the real manifest, write `data/**`, write `results/**`, run factor mining, run
optimization, start shadow observation, or wire production trading.

## Upgrade Preconditions

- Docs-only contract notes cannot clear `missing_adjusted_nav_source`.
- The real gate must stay `BACKTEST_CREDIBILITY_BLOCKED` with `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, all allowed flags false, and `missing_adjusted_nav_source` retained.
- The real gate should not output the future source taxonomy below in the current state.
- Even after a future source contract is verified, the next state must be research-only first. Factor mining, optimization, shadow mode, and production remain prohibited unless a later explicit gate change says otherwise.
- `missing_adjusted_nav_source` may only be reconsidered after a candidate passes
  this contract, a read-only checker/fixture, manifest/checksum evidence, and an
  explicit future gate re-evaluation. This document does not perform that
  reconsideration.

## Future Taxonomy Vocabulary

These names are vocabulary only. They are not current gate output and do not grant permission.

- `adjusted_nav_source_candidate_unverified`
- `adjusted_nav_source_contract_missing`
- `adjusted_nav_source_contract_verified_research_only`
