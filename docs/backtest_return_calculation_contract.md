# Backtest Return Calculation Contract

Draft status: docs-only contract.

Last updated: 2026-07-09.

This document defines the return-calculation contract for local backtest
outputs. It is based on static inspection of existing code and
`docs/backtest_system_traceability_and_no_lookahead_review.md`.

This is not a real backtest run, not source approval, not adjusted NAV
approval, not artifact manifest approval, and not a gate unlock. Current real
backtest credibility remains blocked until an adjusted NAV source is explicitly
approved and timing/source traceability evidence is complete.

Forbidden actions remain forbidden: no data fetch, no backfill, no probe, no
third-party import validation, no real backtest, no checker / pytest /
pipeline run, no CSV / manifest / allowlist / pilot NAV creation, no `data/**`
writes, and no `results/**` writes.

## Current Gate State

- Adjusted NAV source approved: no.
- AkShare approved as a credible return source: no.
- Local library route approved as a credible return source: no.
- `adjusted_nav_complete_count`: 0 in current local gate context.
- Real backtest return credibility: blocked.
- Backtest eligibility: blocked.
- Gate unlock: no.
- Factor mining, optimization, shadow mode, and production remain prohibited.

## Scope

This contract covers the meaning, formula, timing, traceability, and risk
classification for:

- `daily_return`
- `cumulative_return`
- `strategy_return`
- `benchmark_return`
- DCA, cash-flow, XIRR, and money-weighted return boundaries
- NAV basis rules
- signal, decision, execution, NAV, FX, publication, and available-date timing
- no-lookahead invariants
- QDII, cross-market, FX, T+1, and publication-delay requirements
- future output trace fields and artifact manifest expectations

Unless a field is explicitly named `*_pct` or is display-only, return values
must be stored as decimal returns, for example `0.0123` for `1.23%`.

## Return Metric Contract

### `daily_return`

Definition:

- For a single NAV series, `daily_return[t] = NAV[t] / NAV[t-1] - 1`.
- For a portfolio value curve, `daily_return[t] = total_value[t] /
  total_value[t-1] - 1`.
- For the first portfolio row, `total_value[t-1]` may be the initial capital
  only when this is explicitly recorded as an initialization rule.

Current code alignment:

- `core.metrics.compute_daily_returns()` computes `navs[1:] / navs[:-1] - 1`.
- `core.metrics.compute_portfolio_daily_returns()` computes portfolio value
  ratios across aligned dates.
- `docs/daily_signal_math_contract.md` defines portfolio fixture
  `daily_return = total_value / previous_total_value - 1`.

Contract requirements:

- The NAV column used for the calculation must be recorded as `nav_basis_used`.
- The source date for each NAV value must be recorded as `nav_date`, not
  inferred from file order alone.
- Daily returns must not use an execution-day NAV as a same-day signal input.
- If cash flows occur during the day, the output must either use a
  time-weighted portfolio value method or explicitly label the metric as
  money-weighted / cash-flow affected. It must not silently mix both.

Credibility status:

- The formula is mechanically valid.
- A real return claim is not credible while the NAV basis is legacy `nav`,
  `unit_nav`, research-only `acc_nav`, or any unapproved adjusted-NAV
  candidate.

### `cumulative_return`

Definition:

- `cumulative_return = product(1 + period_return[i]) - 1`.
- The ordered period return sequence may be daily, monthly, or rebalance-period
  returns, but the frequency and ordering must be explicit.

Current code alignment:

- Backtest reports compound monthly or period returns with
  `prod(1 + r) - 1`.

Contract requirements:

- The period return field being compounded must be named.
- The compounding order must be deterministic and traceable.
- The return unit must be decimal, unless the output field is explicitly
  suffixed with `_pct`.
- The compounded return inherits the credibility status of the underlying
  period returns. A formula-safe cumulative result is still blocked if its NAV
  basis or timing evidence is blocked.

### `strategy_return`

Definition:

- `strategy_return` is the strategy portfolio period return for one reported
  period, after applying selected funds, weights, exposure, and modeled trading
  costs.
- In the modular engine, the observed pattern is weighted forward fund return
  normalized by active weight, then reduced by turnover cost.

Current code alignment:

- `core.backtest.engine.run_backtest()` computes fund forward returns for the
  month after the signal month, multiplies them by `position_pct`, normalizes
  by total active weight, and subtracts new-position cost.
- Legacy selection, unified, and pipeline paths use similar period-return
  compounding and cost conventions, but the exact artifact chain differs.

Contract requirements:

- Each `strategy_return` row must trace:
  `signal_date`, `decision_date`, `execution_date`, `return_start_nav_date`,
  `return_end_nav_date`, selected codes, weights, cost basis, turnover basis,
  NAV basis, and missing-data policy.
- The row must state whether cash was fully invested, partially invested, or
  left idle.
- The row must state whether the period return is time-weighted model
  performance or investor-level money-weighted performance.
- Strategy returns derived from legacy `nav`, `unit_nav`, research-only
  `acc_nav`, or unapproved `adjusted_nav` candidates must be labeled
  research-only / degraded and must not be promoted to credible real returns.

### `benchmark_return`

Definition:

- `benchmark_return` is the benchmark period return measured over the same
  decision and return window as `strategy_return`.
- For equal-weight universe benchmarks, it is the available-membership mean of
  per-code period returns, subject to a documented missing-data policy.

Current code alignment:

- `core.backtest.engine._compute_benchmark()` uses next-month returns for the
  universe NAV cache and averages available returns.
- Existing reports compute excess return as `strategy_return -
  benchmark_return`.

Contract requirements:

- Benchmark membership must be frozen for the reported period and traceable.
- Omitted members and omission reasons must be recorded.
- Benchmark NAV basis must be recorded separately from strategy NAV basis.
- Benchmark calendar, market, currency, and FX conventions must match the
  comparison claim. If they do not match, the benchmark is a research comparator
  only.
- Benchmark return credibility is blocked by the same source, NAV-basis,
  calendar, and timing issues as strategy returns.

## DCA, Cash Flow, XIRR, And Money-Weighted Return Boundary

The reviewed selection/backtest paths compute time-weighted strategy or NAV
returns. They do not produce investor-level DCA cash-flow ledgers or XIRR
artifacts for credible return claims.

DCA / cash-flow metrics are allowed only when the artifact has an explicit cash
ledger:

- contribution date
- contribution amount
- subscription fee
- execution NAV / unit NAV used for share calculation
- confirmed shares
- pending subscription amount
- redemption date and amount
- redemption fee
- pending redemption receivable
- settlement date
- ending market value
- residual cash

XIRR / money-weighted return applies when measuring investor cash-flow
experience, such as a periodic DCA plan with irregular contributions or
redemptions. It is not interchangeable with strategy model return.

Time-weighted strategy return applies when measuring the model's selection,
weighting, and timing performance independent of external contribution timing.

Required separation:

- `strategy_return` and `benchmark_return` must remain time-weighted unless
  explicitly renamed and documented as money-weighted.
- XIRR must be reported as `xirr`, `money_weighted_return`, or another explicit
  cash-flow label, not as `strategy_return`.
- DCA evaluation may compare XIRR and time-weighted return side by side, but the
  artifact must explain that they answer different questions.
- A high XIRR caused by lower deployed capital, delayed purchases, or cash drag
  must not be described as superior strategy alpha without a time-weighted
  comparator and cash-utilization trace.

## NAV Field Rules

Approved return-basis rule:

- Production-grade real backtest returns require an explicitly approved
  adjusted NAV source.
- Until that approval exists, real backtest returns remain not credible,
  regardless of whether formulas are mechanically correct.

Strict field prohibitions:

- `acc_nav` must not be treated as `adjusted_nav`.
- `cumulative_nav` must not be treated as `adjusted_nav`.
- `unit_nav` must not be treated as `adjusted_nav`.
- Legacy `nav` must not be treated as `adjusted_nav`.
- A complete positive column is not enough for approval. Source identity,
  field semantics, timing semantics, coverage, checksum, and review approval
  are also required.

Allowed degraded meanings:

- `unit_nav`: execution-price and share-calculation basis. It may be valid for
  fill accounting, but it is not adjusted return evidence.
- Legacy `nav`: current local alias that must be assumed to be unit NAV unless
  proven otherwise.
- `acc_nav`: accumulated NAV research basis only. It may improve dividend
  inclusion research, but it is not an approved adjusted NAV source.
- `cumulative_nav`: name-only evidence. It requires source-contract proof
  before any use, and even then it cannot be silently promoted to adjusted NAV.
- `adjusted_nav`: can support credible return claims only after explicit source
  approval, not merely because a column exists.

Personal gross unit-NAV exception path:

- [`personal_research_unit_nav_return_contract.md`](personal_research_unit_nav_return_contract.md)
  defines the narrow personal-research exception when the intended metric is
  gross unit-NAV price movement rather than net or total return.
- That contract accepts only `unit_nav_unadjusted_research_only`, applies
  next-available/as-of timing rules, and keeps fee-sensitive net/XIRR/TWR
  outputs blocked or unavailable when fee evidence is missing.
- It does not promote `unit_nav` to `adjusted_nav`, does not relax source,
  timing, currency, or license evidence, and does not change the
  `BACKTEST_CREDIBILITY_BLOCKED`/Gate/production boundary in this document.

Required output fields:

- `nav_basis_used`
- `return_basis`
- `dividend_adjusted`
- `research_only`
- `production_allowed`
- `degraded`
- `degraded_reason`
- `source_approved`

Current state:

- No approved adjusted NAV source exists.
- Therefore any current real backtest return must remain blocked / not
  credible, even if a research path can calculate a number.

## Timing Semantics

All backtest rows must use these date meanings consistently.

| Field | Meaning | Rule |
| --- | --- | --- |
| `signal_date` | Date the signal is generated or assigned | Inputs must already be visible before the signal is actionable |
| `decision_date` | Date the portfolio decision is made | Every input `available_date` must be `<= decision_date` |
| `execution_date` | Date the assumed subscription/redemption/fill occurs | Execution NAV must not be used to generate the same decision |
| `nav_date` | Valuation date represented by a NAV value | Not necessarily the date when the NAV became observable |
| `fx_date` | Date and timestamp of the FX rate used | Must match the conversion convention and be visible by decision or valuation use |
| `publication_date` | Date/time when a source published the data | Must be source-evidenced, not guessed from file modification time |
| `available_date` | Earliest date/time the strategy could have observed the data | Must be no later than `decision_date` for signal inputs |

Additional timing fields may be required:

- `return_start_nav_date`
- `return_end_nav_date`
- `feature_as_of_date`
- `feature_available_date`
- `signal_available_timestamp`
- `execution_nav_publication_date`
- `confirmation_date`
- `settlement_date`
- `source_retrieved_at`

## No-Lookahead Invariants

These invariants are mandatory for any future credible artifact:

- Signal inputs must satisfy `available_date <= decision_date`.
- Feature computation must use valuation data no later than the documented
  `feature_as_of_date`.
- Feature visibility must be represented by `feature_available_date`, not only
  by valuation date.
- A same-day or future execution NAV must not be used to create the signal that
  caused that execution.
- Return-window exit NAV must not affect selection, scoring, weighting,
  regime classification, or benchmark membership for that period.
- Holdings snapshots must be selected by report publication / available date,
  not just by quarter end.
- Factor cache panels must state whether panel dates are valuation dates,
  computation dates, publication dates, or available dates.
- Market regime inputs must be clipped to information available by the decision
  date.
- Missing NAV or missing benchmark members must follow a documented policy and
  must not be silently selected based on future availability.
- File names, local cache timestamps, and row order are not proof of real-world
  availability.

## QDII, Cross-Market, FX, T+1, And Publication Delay

QDII and cross-market strategies require stricter timing evidence because the
fund NAV, underlying market, FX rate, and China trading calendar can refer to
different dates.

Required QDII / cross-market fields:

- China trading calendar date.
- Overseas market calendar date.
- Fund valuation date.
- Fund NAV publication date.
- Fund NAV available date.
- Underlying market close timestamp and timezone.
- FX source, pair, timestamp, and conversion convention.
- `fx_date` and `fx_available_date`.
- Subscription trade date.
- Confirmation date.
- Redemption trade date.
- Settlement date.
- Holiday and weekend roll rule.
- Stale NAV policy.
- Suspended subscription/redemption policy.
- Fund-company or sales-channel rule source.

T+1 and delay requirements:

- If a signal uses NAV with valuation date `T`, the artifact must prove when
  that NAV became visible. For QDII this may be later than local `T+1`.
- If an execution occurs on `T+1`, the signal must not rely on NAV, FX, or
  overseas market data that was unavailable at the `decision_date`.
- If overseas market data close after China market hours, the artifact must
  state whether it is usable for the China decision date or only for a later
  decision.
- If FX conversion is needed for return measurement, the chosen FX timestamp
  must be consistent with the NAV source's valuation convention.
- A QDII fixture calendar is research/backtest-only unless independently
  approved as a real fund-company / sales-channel rule source.

Current state:

- QDII FX, dividend/split/reinvestment, cross-market publication lag,
  combined China/overseas calendars, fund-company calendars, and sales-channel
  execution rules remain unresolved.
- Therefore QDII real return credibility remains blocked.

## Output Metric Traceability Fields

Every future result row that reports return metrics should include enough
fields to reproduce and audit the calculation without rerunning the pipeline.

Minimum common fields:

- `run_id`
- `code_commit`
- `strategy_name`
- `config_hash`
- `period_start`
- `period_end`
- `signal_date`
- `decision_date`
- `execution_date`
- `nav_basis_used`
- `return_basis`
- `source_approved`
- `research_only`
- `production_allowed`
- `gate_status`

For `daily_return`:

- `previous_total_value`
- `total_value`
- `cash`
- `position_value`
- `pending_subscription`
- `pending_redemption_receivable`
- `cash_flow_amount`
- `cash_flow_type`
- `cash_flow_treatment`
- `nav_date_by_code`
- `fx_date_by_code` when applicable

For `strategy_return`:

- selected codes
- selected names
- weights / `position_pct`
- entry NAV row identity
- exit NAV row identity
- entry NAV date
- exit NAV date
- cost model
- cost amount or bps
- turnover basis
- missing-code policy
- weight normalization rule
- cash/exposure rule

For `benchmark_return`:

- benchmark name
- benchmark membership list
- member weights
- included members
- omitted members
- omission reasons
- member NAV basis
- benchmark calendar
- benchmark currency and FX convention when applicable

For `cumulative_return`:

- ordered period-return list or linked detail artifact
- period frequency
- compounding formula
- start period
- end period
- return unit
- source metric being compounded

For DCA / XIRR:

- full cash-flow ledger
- XIRR solver convention
- contribution and redemption timestamps
- ending value timestamp
- residual cash treatment
- fee treatment
- failed / pending transaction treatment

## Future Artifact Manifest, Checksum, And Source Identity Coverage

A future credible artifact manifest should cover at least these objects:

- Strategy config and parameters.
- Command line or entrypoint.
- Code commit and dirty-worktree status.
- Python / package / environment assumptions.
- Universe snapshot.
- Pool filters and candidate snapshots.
- Every NAV file, vendor export, or database table used for returns.
- Adjusted NAV source contract evidence.
- Per-code NAV basis classification.
- Signal files and raw signal source identities.
- Factor panels and factor-cache source identities.
- Holdings snapshots and holdings publication evidence.
- Market index files.
- FX files or FX API exports.
- Overseas proxy / index files.
- Trading calendars and settlement calendars.
- Fee schedules and cost assumptions.
- Selected-fund detail tables.
- Benchmark membership tables.
- Trade ledgers.
- Cash-flow ledgers.
- Portfolio daily equity curves.
- Final result tables.

Each manifest row should include:

- object type
- path or table identity
- source identity
- source owner / provider
- endpoint, file, or table name
- retrieval method
- retrieval timestamp
- source publication date
- source available date
- license / terms status when relevant
- schema fields
- row count
- date min
- date max
- sha256 or equivalent checksum
- source version
- `nav_basis_used`
- `return_basis`
- `research_only`
- `production_allowed`
- `source_approved`
- `created_by_command`
- `code_commit`

Manifest coverage is evidence plumbing only. Creating or updating a manifest
does not approve a source, make returns credible, or unlock a gate.

## Risk Classification

| Area | Classification | Reason | Required docs-only next step |
| --- | --- | --- | --- |
| NAV ratio daily return formula | formula safe | `NAV[t] / NAV[t-1] - 1` is standard | Document NAV basis and date rows per output |
| Portfolio daily return formula | formula safe with ledger | `total_value[t] / total_value[t-1] - 1` is standard when cash-flow handling is explicit | Define cash-flow treatment fields |
| Cumulative compounding | formula safe | `product(1+r)-1` is standard | Record ordered period-return source |
| `strategy_return` formula | needs traceability | Weighting and cost logic can be audited, but row-level artifacts are incomplete | Draft per-engine output trace mapping |
| `benchmark_return` formula | needs traceability | Membership and missing-data policy must be frozen | Draft benchmark membership trace fields |
| Legacy `nav` / `unit_nav` return basis | blocked | Not adjusted return evidence | Keep research-only / degraded labels |
| `acc_nav` return basis | blocked for credible returns | Accumulated NAV is not approved adjusted NAV | Keep separate from `adjusted_nav` |
| `cumulative_nav` name | blocked until proven | Name does not prove semantics | Require source-contract proof |
| Adjusted NAV source | blocked | No approved source exists | Continue offline source-evidence documentation |
| QDII timing | possible lookahead risk | NAV publication, FX, overseas calendars, and settlement rules unresolved | Draft QDII timing evidence checklist |
| Holdings snapshots | possible lookahead risk | Quarter date is not publication visibility | Require publication / available-date fields |
| Market regime | possible lookahead risk | Full-series inputs can contaminate earlier decisions if not clipped | Require decision-date clipping proof |
| Factor cache panels | needs review | Panel date semantics must be explicit | Require panel date glossary |
| DCA / XIRR claims | needs separate artifact | Money-weighted return requires cash-flow ledger | Draft DCA ledger field contract |
| Manifest / checksums | planned only | Future evidence layer is not yet a gate unlock | Draft requirements without creating manifest |

## Docs-Only Next TODO

Allowed next documentation work:

- Map each existing backtest output column to formula, unit, NAV basis, and
  required trace fields.
- Draft a per-engine return traceability table for modular, selection,
  unified, pipeline, and QDII research paths.
- Draft a QDII timing evidence checklist covering NAV publication, FX,
  calendars, T+1, confirmation, settlement, and stale NAV.
- Draft a benchmark membership and missing-data policy note.
- Draft a DCA / XIRR ledger field note that keeps money-weighted returns
  separate from time-weighted strategy returns.
- Draft reviewer questions for adjusted NAV source evidence.

Still forbidden:

- Do not fetch, backfill, probe, or import-validate data sources.
- Do not run a real backtest.
- Do not run checker / pytest / pipeline.
- Do not create CSV, manifest, allowlist, pilot NAV, or result artifacts.
- Do not write `data/**` or `results/**`.
- Do not approve AkShare, local libraries, accumulated NAV, cumulative NAV, or
  any adjusted NAV source.
- Do not unlock any gate.

## Non-Promotion Statement

This contract makes return calculations easier to audit. It does not make any
current return, alpha, drawdown, Sharpe, XIRR, ranking, parameter choice, or
benchmark comparison credible for production.

No statement in this document approves a data source, accepts AkShare or local
libraries as credible, treats `acc_nav` / `cumulative_nav` / `unit_nav` /
legacy `nav` as `adjusted_nav`, authorizes factor mining, authorizes
optimization, authorizes shadow mode, authorizes production, or unlocks a gate.
