# Backtest Return Contract Implementation Gap Review

Draft status: docs-only implementation review.

Last updated: 2026-07-09.

This review compares current local backtest implementation against:

- `docs/backtest_system_traceability_and_no_lookahead_review.md`.
- `docs/backtest_return_calculation_contract.md`.
- Current source code inspected statically.

This is not a real backtest, not a checker run, not source approval, not
adjusted NAV approval, not artifact manifest approval, and not a gate unlock.
Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` and
`BACKTEST_CREDIBILITY_BLOCKED`.

Forbidden actions remain forbidden: no data fetch, no backfill, no probe, no
third-party import validation, no real backtest, no checker / pytest /
pipeline run, no CSV / manifest / allowlist / pilot NAV creation, no `data/**`
writes, and no `results/**` writes.

## Executive Gap Summary

The implementation has several mechanically valid return formulas, but it does
not yet satisfy the contract for credible, traceable, no-lookahead real
backtest returns.

Main blockers:

- Most monthly backtest paths still load legacy `nav` directly and do not carry
  `nav_basis_used`, `return_basis`, `source_approved`, or degraded-basis
  metadata into result rows.
- Current result tables do not preserve source identity, checksum, artifact
  identity, input row identity, benchmark membership, or per-period trace
  ledgers.
- Several paths separate signal month and return month structurally, but they
  do not prove `publication_date` / `available_date` visibility for signals,
  holdings, factor panels, market regime inputs, NAV, FX, or QDII data.
- Some implementations use full-series NAV or market data in filters/regime
  calculations, which is a possible lookahead risk unless clipped by decision
  date.
- DCA / XIRR code exists, but it is a separate investor cash-flow path and
  cannot be treated as `strategy_return` / `benchmark_return` evidence.
- No approved adjusted NAV source exists, so all real backtest return claims
  remain blocked even where formulas are correct.

## Code Chain Mapping

### Modular Monthly Engine

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `core/backtest/engine.py:348` `main()` builds CLI config. | Entry exists, but normal execution would be a real backtest and was not run here. |
| Main loop | `core/backtest/engine.py:153` `run_backtest(config, data)`. | Contract partially implemented for monthly signal-to-next-month structure. |
| Config | `core/backtest/engine.py:35` `BacktestConfig`. | Missing run identity, source identity, NAV basis policy, timing policy, and manifest identity fields. |
| Result | `core/backtest/engine.py:64` `MonthResult`. | Contains only `month`, `strategy_return`, `benchmark_return`, selected funds, regime, and candidate count. Missing required trace fields. |
| Data container | `core/backtest/data.py:78` `BacktestData`. | Caches universe, NAV, holdings, signals, market index, and factor cache, but not source/checksum/timing metadata. |
| Universe input | `core/backtest/data.py:90` `load_universe()`. | Records code/name in memory only. Missing universe snapshot checksum and frozen universe identity in outputs. |
| NAV input | `core/backtest/data.py:127` `load_nav()`. | Loads `date` plus legacy `nav` directly. Does not use `core.metrics.select_nav_series()`. Blocked by NAV basis. |
| Holdings input | `core/backtest/data.py:175` `load_holdings()`, `core/backtest/data.py:221` `_load_quarterly_holdings()`. | Chooses quarter by `(year, quarter) <= as_of` without report publication / available-date proof. Possible lookahead risk. |
| Signal input | `core/backtest/data.py:267` `load_signals()`. | Aggregates JSON by file date/month. Missing source item identity, `publication_date`, and `available_date`. |
| Factor cache | `core/backtest/data.py:412` `load_factor_cache()`, `core/backtest/data.py:435` `cache_weighted_scores()`. | Chooses panel date `<= as_of`, but panel date semantics are not proven as visible dates. |
| Market regime input | `core/backtest/data.py:386` `load_market_index()`, `core/backtest/position.py:29` `apply_regime()`. | `apply_regime()` uses `data.market_index` full series at `core/backtest/position.py:48-60`; this is a possible lookahead risk. |
| Candidate selection | `core/backtest/select.py:23` `select_by_sector()`, `core/backtest/select.py:127` `select_by_factor()`, `core/backtest/select.py:229` `select_universe()`. | Sector/factor paths support `as_of` in places, but output does not trace candidate/filter reasons. |
| Scoring | `core/backtest/score.py:19` `score_quality()`, `core/backtest/score.py:72` `_compute_from_nav()`. | NAV factor scoring clips `nav.index <= as_of` at `core/backtest/score.py:87`. Good structural pattern, but basis and visible-date metadata missing. |
| Return formula | `core/backtest/engine.py:77` `_get_monthly_return()`, `core/backtest/engine.py:99` `_get_forward_return()`. | Formula is standard time-weighted NAV ratio. Missing NAV row identity and basis metadata. |
| Strategy metric | `core/backtest/engine.py:236-264`. | Weighted forward returns minus simplified new-buy cost. Missing cash/exposure, turnover detail, and row-level trace. |
| Benchmark metric | `core/backtest/engine.py:316` `_compute_benchmark()`. | Equal-weight available NAV returns, but missing membership artifact and omitted-code reasons. |
| Output | `core/backtest/report.py:106` `save_csv()`. | Writes summary/detail when run, but only metric columns at `core/backtest/report.py:116-142`; missing contract trace fields. |

Intermediate states currently available in memory:

- `PolicySignal`: `core/backtest/data.py:22`.
- `FundCandidate`: `core/backtest/data.py:32`.
- `ScoredFund`: `core/backtest/data.py:40`.
- `PositionedFund`: `core/backtest/data.py:49`.
- `FundDetail`: `core/backtest/data.py:59`.

Gap: these states are useful, but they are not persisted with source identity,
checksum, timing semantics, input row IDs, NAV basis, or gate status.

### Legacy Selection Backtest

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `scripts/selection_backtest.py:387` `main()`. | Real run would write `results/**`; not run here. |
| Main loop | `scripts/selection_backtest.py:156` `run_selection_backtest()`. | Walk-forward structure exists, but traceability is weak. |
| Factor input | `scripts/selection_backtest.py:82` `compute_factors()`. | Uses rows with `date <= as_of` at `scripts/selection_backtest.py:84`. |
| Forward return | `scripts/selection_backtest.py:209-211`. | Uses legacy `nav` over `eval_date` to `future_date`; decision/execution dates are not explicit. |
| Portfolio metric | `scripts/selection_backtest.py:228-236`. | Mean selected forward returns minus cost, in percent units. |
| Benchmark metric | `scripts/selection_backtest.py:238-240`. | Mean of all available forward returns; membership/omissions not recorded. |
| Cumulative return | `scripts/selection_backtest.py:324-326`. | Compounds percent returns. Formula ok, but input basis blocked. |
| Output | `scripts/selection_backtest.py:413-414`. | Writes `results/selection_backtest.csv` and `results/random_baseline.csv` when run. Missing manifest/trace fields. |

Key gap: this path uses `nav_df["nav"]` and does not record `nav_basis_used`,
`return_basis`, `source_approved`, NAV row identity, signal visibility, or
benchmark membership.

### Legacy Unified Backtest

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `scripts/unified_backtest.py:409` `main()`. | Real run would write `results/**`; not run here. |
| Main loop | `scripts/unified_backtest.py:173` `run_unified_backtest()`. | Monthly structure exists. |
| Decision anchor | `scripts/unified_backtest.py:252` `signal_end = month_end(year, month)`. | Month-end decision timing is assumed, not proven by `available_date`. |
| Market regime | `scripts/unified_backtest.py:253-258`. | Clips each NAV to `<= signal_end` before regime approximation. Better than full-series use. |
| Scoring | `scripts/unified_backtest.py:272`. | Quality score uses `signal_end`; visible-date evidence missing. |
| Return formula | `scripts/unified_backtest.py:293`, `329`, `338`. | Uses `get_monthly_return()` on legacy `nav`. |
| Benchmark metric | `scripts/unified_backtest.py:335-341`. | All available NAV returns, but no membership trace. |
| Output | `scripts/unified_backtest.py:428`. | Writes `results/unified_backtest.csv` when run. Missing manifest/trace fields. |

Key gap: `signal_end` is an accounting date, not a proven decision date. The
path needs explicit `decision_date`, `publication_date`, `available_date`, and
NAV basis trace before any credible return claim.

### Pipeline Backtest

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `scripts/pipeline.py:824` `main()` with `--backtest`. | Real run writes `results/**`; not run here. |
| Signal extraction | `scripts/pipeline.py:133` `extract_policy_signals()`. | Reads factor/news JSON by file date; no publication/available-date trace. |
| Main loop | `scripts/pipeline.py:512` `run_pipeline_backtest()`. | Monthly policy-to-next-month path exists. |
| Candidate search | `scripts/pipeline.py:254` `search_fund_candidates()`. | Excludes QDII by name keyword, but candidate/filter reasons are not persisted as artifacts. |
| Main-force filter | `scripts/pipeline.py:350` `filter_by_main_force()`. | Uses `nav.iloc[-1] / nav.iloc[-20]` at `scripts/pipeline.py:388`, i.e. full-series tail. This is a likely lookahead bug inside historical monthly loop. |
| Market regime | `scripts/pipeline.py:485` `_build_market_nav()`, used once at `scripts/pipeline.py:567`. | Builds market NAV from full-series recent tail, then reused for every historical month. This is a likely lookahead bug. |
| Scoring | `scripts/pipeline.py:632` `signal_end = month_end(...)`, `scripts/pipeline.py:633` `score_fund_quality()`. | Scoring uses month-end, but visible-date proof missing. |
| Strategy metric | `scripts/pipeline.py:679-682`. | Mean weighted selected returns minus trade cost, in decimal then output percent. |
| Benchmark metric | `scripts/pipeline.py:684-697`. | Selected raw-return benchmark and all-A-share benchmark, but no membership artifact. |
| Output | `scripts/pipeline.py:699-713`, `scripts/pipeline.py:874`. | Outputs percent fields `strategy`, `benchmark`, `all_benchmark`, but not the contract's trace metadata. |

High-priority implementation change: `filter_by_main_force()` and market regime
must accept an `as_of` / `decision_date` and use only data available by that
date. The current full-series tail behavior is not contract compliant.

### Policy Pool Backtest

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `scripts/policy_pool_backtest.py:226` `run_backtest()`, `scripts/policy_pool_backtest.py:409` `main()`. | Real run writes `results/**`; not run here. |
| NAV input | `scripts/policy_pool_backtest.py:239-245`. | Uses shared `load_nav()` from `scripts/_backtest_common.py`, therefore legacy `nav`. |
| Scoring | `scripts/policy_pool_backtest.py:297-299`. | Uses `signal_end`, but visible-date proof missing. |
| Return formula | `scripts/policy_pool_backtest.py:317-333`. | Uses `get_monthly_return()` on next month. |
| Output | `scripts/policy_pool_backtest.py:352-365`, `scripts/policy_pool_backtest.py:403-405`. | Outputs dynamic/static/alpha/cost but no row-level trace. |

Gap: this path is useful for research comparison only. It lacks NAV basis,
source identity, checksum, signal availability, benchmark membership, and gate
status.

### Macro / QDII Factor Backtest Tool

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| Entry | `tools/factor_backtest.py:749` `run_backtest()`, CLI at `tools/factor_backtest.py:897-902`. | Outside current allowed work for credible returns; not run here. |
| Data fetch | `tools/factor_backtest.py:182` `fetch_qdii_universe()`, `tools/factor_backtest.py:223` `fetch_fund_nav_batch()`. | Fetch/cache behavior is forbidden in current blocked state. |
| NAV cache write | `tools/factor_backtest.py:260-262`. | Writes `data/cache/nav_batch_cache.csv` when run. Forbidden for this review. |
| Daily returns | `tools/factor_backtest.py:327` `compute_portfolio_sharpe()`, `tools/factor_backtest.py:344`. | Uses `period_nav["nav"].pct_change()`. Formula ok; source/basis blocked. |
| Result write | `tools/factor_backtest.py:871-873`. | Writes `results/macro_regime_backtest.json` when run. Forbidden here. |
| Auto update | `tools/factor_backtest.py:854-865`. | Can modify config when `--apply`; not allowed for credibility/gate work. |

Gap: this tool should stay excluded from real backtest credibility until source
approval, QDII timing, FX, checksum, and manifest requirements are satisfied.

### DCA And Trading Paths

| Layer | Current implementation | Contract status |
| --- | --- | --- |
| DCA XIRR | `strategies/daily_strategy.py:234` `xirr()`. | Correctly separate money-weighted calculation exists. |
| DCA cash ledger in memory | `strategies/daily_strategy.py:706-709` `cash_flow`, `shares_bought`, `invested`; `strategies/daily_strategy.py:717-720` `portfolio_return`. | Good separation between cash-flow return and time-weighted portfolio return, but not a monthly selection backtest artifact. |
| DCA metrics | `strategies/daily_strategy.py:328` `performance_metrics()`, XIRR at `strategies/daily_strategy.py:355`, TWR at `strategies/daily_strategy.py:356`. | Better aligned with DCA boundary, but source/basis/timing gates still apply. |
| DCA outputs | `strategies/daily_strategy.py:1328` `save_outputs()`. | Writes many `results/**` CSVs when run; forbidden here. Missing source/checksum manifest. |
| Trading daily result | `core/trading/engine.py:36` `DayResult`, `core/trading/engine.py:690-724`. | Records `daily_return` and diagnostics with signal/execution dates in the daily T path. |
| Trading CSV | `core/trading/engine.py:794` `save_csv()`. | Saves only daily value/trade summary at `core/trading/engine.py:801-825`; diagnostics are not persisted. |

Gap: DCA/XIRR is a distinct money-weighted investor path. It must not be used
as `strategy_return` / `benchmark_return` evidence. The trading path has useful
diagnostics but they are not persisted into the output artifact.

## Return Implementation Compared To Contract

### `daily_return`

Contract:

- Single NAV: `NAV[t] / NAV[t-1] - 1`.
- Portfolio: `total_value[t] / total_value[t-1] - 1`.
- Must carry NAV basis, source date, and cash-flow treatment.

Implementation:

- `core/metrics.py:386` `compute_daily_returns()` computes NAV ratios from the
  selected series.
- `core/metrics.py:444` `compute_portfolio_daily_returns()` computes equal
  weight portfolio value ratios.
- `core/trading/engine.py:690-722` computes daily portfolio return from
  `portfolio.total_value / prev_value - 1.0`.
- `core/utils.py:195-208` `calc_risk_metrics()` computes `np.diff(nav) /
  nav[:-1]`.
- `strategies/daily_strategy.py:717-720` computes a time-weighted
  `portfolio_return` before new flow.

Contract result:

- Formula: mostly satisfied.
- Traceability: not satisfied for most outputs. `nav_basis_used`,
  `source_approved`, `nav_date`, `fx_date`, cash-flow treatment, and artifact
  identity are not consistently written.
- Credibility: blocked by adjusted NAV source and timing evidence.

### `cumulative_return`

Contract:

- `product(1 + period_return) - 1`.
- Must state period unit, ordering, source return field, and inherited basis.

Implementation:

- `core/backtest/report.py:16` `print_summary()` compounds `MonthResult`
  strategy and benchmark returns.
- `core/backtest/report.py:162-174` `compare_strategies()` outputs
  `cum_return` and annualized return.
- `scripts/selection_backtest.py:324-326` compounds percent returns.
- `scripts/unified_backtest.py:365-382` compounds percent returns.
- `scripts/pipeline.py:730-742` compounds percent output columns.

Contract result:

- Formula: satisfied where period returns are ordered correctly.
- Traceability: not satisfied. The output does not preserve the exact list of
  input period rows, return basis, source fields, or gate state.
- Credibility: blocked because underlying period returns are mostly legacy
  `nav` or otherwise unapproved.

### `strategy_return`

Contract:

- Strategy period return after selected funds, weights, exposure, and costs.
- Must trace signal/decision/execution dates, selected codes, weights, NAV row
  identities, cost model, cash/exposure rule, NAV basis, and missing-data
  policy.

Implementation:

- Modular engine: `core/backtest/engine.py:236-264` computes weighted forward
  returns normalized by total active weight and subtracts new-position cost.
- Pipeline: `scripts/pipeline.py:679-682` computes mean weighted returns minus
  trade cost.
- Selection: `scripts/selection_backtest.py:227-236` computes selected mean
  return minus cost.
- Unified: `scripts/unified_backtest.py:343-354` outputs unified/selection/
  policy returns.
- Policy pool: `scripts/policy_pool_backtest.py:352-365` outputs dynamic/static
  return and alpha.

Contract result:

- Formula intent: partially satisfied.
- Implementation needs change:
  - Persist selected code list, weights, entry/exit NAV row IDs, cost details,
    omitted return rows, cash/exposure rule, and gate metadata.
  - Convert percent-vs-decimal units into explicit schema fields. Current paths
    mix decimal internal fields and percent output fields.
  - Fix possible lookahead in pipeline full-series filters/regime.
- Credibility: blocked by NAV basis and source approval.

### `benchmark_return`

Contract:

- Same return window as strategy.
- Frozen membership and missing-data policy must be traceable.

Implementation:

- Modular engine: `core/backtest/engine.py:316-345` averages available universe
  next-month returns.
- Selection: `scripts/selection_backtest.py:238-240` averages all available
  forward returns.
- Unified: `scripts/unified_backtest.py:335-341` averages all available NAV
  returns.
- Pipeline: `scripts/pipeline.py:684-697` computes selected raw-return
  benchmark and all-A-share benchmark.

Contract result:

- Formula intent: partially satisfied.
- Implementation needs change:
  - Record benchmark membership per period.
  - Record included/omitted codes and omission reasons.
  - Record benchmark NAV basis and source identity separately from strategy.
  - Record calendar/currency/FX convention for cross-market comparisons.
- Credibility: blocked by NAV basis and traceability gaps.

### DCA / Cash Flow / XIRR / Money-Weighted Return

Contract:

- XIRR and money-weighted return are investor cash-flow metrics.
- They must not be renamed or treated as strategy/benchmark time-weighted
  return.

Implementation:

- `strategies/daily_strategy.py:234` `xirr()` implements irregular cash-flow
  IRR.
- `strategies/daily_strategy.py:336-337` builds cash flows and ending value.
- `strategies/daily_strategy.py:339-356` separates `portfolio_return`,
  time-weighted return, and `XIRR`.
- `strategies/daily_strategy.py:958-994` uses XIRR in optimization objective.

Contract result:

- Separation: partially satisfied in the DCA path.
- Not contract compliant as a credible real backtest artifact because outputs
  still lack source identity, checksum, NAV basis approval, QDII timing proof,
  and gate status.
- Must remain separate from `strategy_return` and `benchmark_return`.

## NAV Basis Comparison

### Current NAV Selection Rules In Code

Safer shared helper:

- `core/metrics.py:21-23` defines NAV candidates and priority:
  `adjusted_nav`, `acc_nav`, `unit_nav`, `nav` for return metrics, and
  `unit_nav`, `nav` for execution.
- `core/metrics.py:88` `classify_nav_basis()` marks `acc_nav` as
  `acc_nav_research_only`, unit/legacy as
  `unit_nav_unadjusted_research_only`, and `production_allowed=false`.
- `core/metrics.py:222` `select_nav_series()` chooses by usage and attaches
  metadata to Series attrs.
- `core/metrics.py:301` `load_nav_series()` uses that selector.

Problem:

- Major monthly backtest paths do not use these helpers.
- `core/backtest/data.py:127-150` loads only `df.set_index("date")["nav"]`.
- `scripts/_backtest_common.py:69-85` also returns only legacy `nav`.
- Selection/unified/pipeline/policy-pool paths therefore mostly consume legacy
  `nav` with no basis metadata.

### `unit_nav`, `acc_nav`, `cumulative_nav`, Legacy `nav`

Observed implementation:

- `core/data_fetcher.py:129-140` creates `unit_nav` and legacy `nav` as
  `unit_nav`.
- `core/data_fetcher.py:160-178` can merge `acc_nav` and label it as
  `return_basis=acc_nav` if available.
- `cumulative_nav` was not found in current code paths; it appears only in docs
  as a forbidden synonym-risk term.

Risk:

- Current monthly engines do not explicitly impersonate `acc_nav` as
  `adjusted_nav`, but they are vulnerable to silent basis drift because they
  use a generic `nav` Series and do not carry `return_basis`.
- A future column named `cumulative_nav` must not be auto-selected or renamed
  into `adjusted_nav` without source-contract approval.
- Even if an `adjusted_nav` column appears, a real return claim remains blocked
  until source identity, semantics, timing, coverage, checksum, and approval
  are recorded.

Blocked paths:

- Modular `core/backtest` monthly engine.
- `scripts/selection_backtest.py`.
- `scripts/unified_backtest.py`.
- `scripts/pipeline.py`.
- `scripts/policy_pool_backtest.py`.
- `tools/factor_backtest.py`.
- DCA / trading outputs where NAV basis and source approval are not persisted.

Gate alignment:

- `scripts/check_backtest_credibility.py:26` defines
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `scripts/check_backtest_credibility.py:110-114` blocks on production claims
  and missing adjusted NAV source.
- `scripts/check_backtest_eligibility.py:28` defines
  `BACKTEST_ELIGIBILITY_BLOCKED`.
- `scripts/check_backtest_eligibility.py:298-311` adds blockers for blocked
  gate, missing adjusted NAV source, missing source contract, and NAV
  impersonation.

Current review conclusion: source/gate remains blocked / not approved / no
gate unlock.

## No-Lookahead Comparison

### Date Semantics Coverage

| Contract field | Current implementation status | Gap |
| --- | --- | --- |
| `signal_date` | Monthly engines mostly use `month_str`; trading path records `signal_date` in diagnostics at `core/trading/engine.py:693`. | Monthly paths need explicit signal date/timestamp and source item visibility. |
| `decision_date` | Modular engine uses previous month end for selection/scoring at `core/backtest/engine.py:205-216`; unified/pipeline use `signal_end`. | Not persisted; not tied to input `available_date`. |
| `execution_date` | Monthly engines imply next-month return window; trading path records `execution_date` at `core/trading/engine.py:694`. | Monthly execution assumption is not explicit and no execution NAV row identity is stored. |
| `nav_date` | NAV index dates are used internally. | Output lacks per-code `nav_date`, entry/exit row ID, publication date, and available date. |
| `fx_date` | DCA summary records lag config; QDII research lists USD/CNY factor at `scripts/research_tfr_qdii_cross_market.py:570`. | No general FX timestamp/source/available-date contract in backtest outputs. |
| `publication_date` | Not generally present in monthly outputs. | Required for signals, holdings, NAV, FX, and factor panels. |
| `available_date` | Not generally present. | Required invariant `available_date <= decision_date` cannot be checked. |

### Safer Patterns

- Modular engine selection/scoring uses previous month end:
  `core/backtest/engine.py:205-216`.
- `core/backtest/score.py:87` clips NAV to `nav.index <= as_of` for realtime
  factor scoring.
- `core/backtest/select.py:115-117` clips NAV to `as_of` in factor selection
  fallback.
- `scripts/selection_backtest.py:82-85` clips factor input to `date <= as_of`.
- `scripts/unified_backtest.py:253-258` clips market NAV to `signal_end`.
- Trading path comments and diagnostics separate signal NAV context and
  execution NAV: `core/trading/engine.py:472-497`, `core/trading/engine.py:683-710`.

These are good structural starts. They are not enough for credible returns
because input visibility and source/basis evidence are missing.

### Possible Lookahead Risks

High priority:

- `scripts/pipeline.py:388` uses `nav.iloc[-1] / nav.iloc[-20]` inside
  `filter_by_main_force()` without an `as_of`. During historical monthly
  backtest this can use future NAV to filter candidates.
- `scripts/pipeline.py:567` builds `market_nav` once from full-series recent
  tails via `_build_market_nav()`, and `scripts/pipeline.py:703` reports regime
  from that same full-series market NAV for all periods.
- `core/backtest/position.py:48-60` applies regime to full
  `data.market_index`, not a decision-date-clipped slice.
- `scripts/_backtest_common.py:207-225` `classify_market_regime()` can use the
  last index of the passed NAV series or cached core regime; callers must
  prove the supplied series is clipped.

Needs visibility proof:

- `core/backtest/data.py:267-383` and `scripts/pipeline.py:133-217` use JSON
  file dates but do not record real publication/available timestamps.
- `core/backtest/data.py:221-264` chooses holdings by quarter label, not report
  publication date.
- `core/backtest/data.py:435-454` chooses factor-cache panel date `<= as_of`,
  but panel date semantics are not known.
- `scripts/selection_backtest.py:209-211` uses `eval_date` as the start NAV of
  the forward return window, but no explicit `decision_date` / `execution_date`
  distinguishes signal input from fill price.

QDII / FX / T+1 / publication delay:

- `core/backtest/select.py:269` `select_qdii()` can select QDII candidates, but
  there is no QDII-specific NAV publication, FX, holiday, T+1, confirmation, or
  settlement evidence in monthly results.
- `scripts/research_tfr_qdii_cross_market.py:37-39` documents a research-only
  strict-next-NAV assumption.
- `scripts/research_tfr_qdii_cross_market.py:698` maps signals to next NAV
  date, which is useful research logic, but it is not integrated into credible
  monthly return artifacts.
- `core/trading/engine.py:367` explicitly labels `fund_rule_calendar` as
  research/backtest fixture input, not production calendar evidence.

Conclusion: no-lookahead proof is incomplete. Some paths likely need code
changes before even research-level implementation can claim contract alignment.

## Traceability Comparison

### What Current Outputs Can Trace

Modular engine:

- `core/backtest/report.py:116-118` stores `strategy_return`,
  `benchmark_return`, and `excess_return`.
- `core/backtest/report.py:133-142` stores selected-fund detail fields such as
  `signal_month`, `return_month`, `code`, `position_pct`, and
  `forward_return`.

Pipeline:

- `scripts/pipeline.py:699-713` stores `signal_month`, `return_month`,
  sectors, regime, position, strategy, benchmark, turnover, cost, and quality.
- `scripts/pipeline.py:805-816` stores selected-fund details when
  `save_fund_details_csv()` is used.

Trading:

- `core/trading/engine.py:692-714` builds diagnostics with signal/execution
  NAV dates.
- `core/trading/engine.py:794-825` writes daily NAV and trades, but omits most
  diagnostics.

### Missing Contract Traceability

Missing for return rows:

- `run_id`.
- `code_commit`.
- `config_hash`.
- command / entrypoint.
- dirty-worktree status.
- `gate_status`.
- `source_approved`.
- `research_only`.
- `production_allowed`.
- `nav_basis_used`.
- `return_basis`.
- `degraded_reason`.
- source identity and source version.
- source path/table identity.
- source checksum.
- artifact checksum.
- universe snapshot checksum.
- NAV row identity for entry and exit.
- `nav_date`, `publication_date`, `available_date`.
- `fx_date`, FX source identity, and FX available date for cross-market paths.
- signal source item IDs.
- holdings report date, publication date, and available date.
- factor panel date semantics.
- benchmark membership list.
- omitted benchmark members and reasons.
- selected candidate/filter/scoring trail.
- missing-NAV policy.
- cost schedule or fee assumption identity.
- cash-flow ledger identity for DCA/XIRR.

Missing artifact layer:

- No run manifest.
- No trace ledger.
- No source identity ledger.
- No checksum ledger.
- No benchmark membership artifact.
- No per-period NAV-row trace artifact.
- No QDII timing evidence artifact.

Contract conclusion: current outputs are not sufficient to reproduce or audit
credible real backtest return calculations without rerunning code and
reconstructing inputs manually.

## Risk Matrix

| Area | Classification | Evidence | Required future change |
| --- | --- | --- | --- |
| NAV daily return formula | contract satisfied | `core/metrics.py:386`, `core/utils.py:202` | Carry basis/source/timing metadata into outputs. |
| Portfolio daily return formula | contract satisfied with gaps | `core/trading/engine.py:690`, `strategies/daily_strategy.py:717` | Persist cash-flow treatment and diagnostics. |
| Cumulative formula | contract satisfied with gaps | `core/backtest/report.py:162-174`, `scripts/selection_backtest.py:324-326`, `scripts/pipeline.py:730-742` | Store ordered period-return trace and inherited basis. |
| Modular `strategy_return` | implementation needs change | `core/backtest/engine.py:236-264` | Add trace fields, NAV basis, cost details, and gate metadata. |
| Modular `benchmark_return` | implementation needs change | `core/backtest/engine.py:316-345` | Persist membership, omissions, NAV rows, and basis. |
| Legacy selection returns | implementation needs change | `scripts/selection_backtest.py:209-240` | Add decision/execution dates, NAV basis, row identity, membership trace. |
| Unified returns | implementation needs change | `scripts/unified_backtest.py:252-354` | Add visible-date proof and trace artifacts. |
| Pipeline main-force filter | possible lookahead risk | `scripts/pipeline.py:388` | Add `as_of` and clip NAV before filter. |
| Pipeline market regime | possible lookahead risk | `scripts/pipeline.py:567`, `scripts/pipeline.py:703` | Build per-period market NAV slice clipped to decision date. |
| Modular market regime | possible lookahead risk | `core/backtest/position.py:48-60` | Pass decision-date-clipped market index into position function. |
| Holdings snapshots | possible lookahead risk | `core/backtest/data.py:221-264` | Select by publication/available date, not quarter only. |
| Signal files | possible lookahead risk | `core/backtest/data.py:267-383`, `scripts/pipeline.py:133-217` | Store item source, publication date, and available date. |
| Factor cache | possible lookahead risk | `core/backtest/data.py:435-454` | Define panel date semantics and visible date. |
| Legacy `nav` basis | blocked by adjusted NAV source | `core/backtest/data.py:127-150`, `scripts/_backtest_common.py:69-85` | Use NAV selector and persist basis metadata; still blocked until source approval. |
| `acc_nav` as credible adjusted NAV | blocked by adjusted NAV source | `core/metrics.py:113-116` marks research-only | Keep blocked; never promote to adjusted NAV without approval. |
| `cumulative_nav` | blocked by adjusted NAV source | Only docs mention it; no current code path found | Keep forbidden synonym until source-contract proof. |
| QDII real returns | not credible for real backtest | QDII timing/FX/calendar evidence missing | Add QDII timing, FX, holiday, confirmation, settlement evidence before claims. |
| DCA/XIRR | implementation needs separate artifact | `strategies/daily_strategy.py:234`, `strategies/daily_strategy.py:328-356` | Build cash-flow ledger trace; keep separate from strategy return. |
| Macro factor backtest | not credible for real backtest | `tools/factor_backtest.py:223-262`, `tools/factor_backtest.py:871-873` fetch/write paths | Keep excluded until separately authorized and source-approved. |
| Gate status | blocked by adjusted NAV source | `scripts/check_backtest_credibility.py:110-114`, `scripts/check_backtest_eligibility.py:298-311` | Maintain `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`. |

## Minimum Future Implementation Tasks

These are future implementation tasks only. This review does not implement
them, run tests, create artifacts, or enter real backtest.

1. Route all return NAV loading through a single NAV-basis selector.
   - Replace direct `["nav"]` return-metric loading in
     `core/backtest/data.py:127-150` and `scripts/_backtest_common.py:69-85`
     with a helper that returns both series and metadata.
   - Persist `nav_basis_used`, `return_basis`, `research_only`,
     `production_allowed`, `source_approved`, and `degraded_reason`.

2. Add per-period return trace objects.
   - For each selected code, store entry NAV row, exit NAV row, entry/exit
     `nav_date`, NAV basis, return formula, raw return, weight, and
     contribution.
   - For each result period, store cost model, turnover, cash/exposure rule,
     and weight normalization rule.

3. Add benchmark membership artifacts.
   - Persist included codes, omitted codes, omission reasons, member weights,
     member NAV basis, and benchmark calendar/currency convention.

4. Fix pipeline lookahead risks.
   - Change `filter_by_main_force()` to accept `as_of` and compute 1-month
     return only on `nav[nav.index <= as_of]`.
   - Build market regime per month using NAV sliced to `decision_date`, not
     full-series recent tails.

5. Fix modular regime timing.
   - Change `apply_regime()` or its caller to pass a decision-date-clipped
     market index slice.
   - Persist the regime input date range and source identity.

6. Add explicit timing fields.
   - Add `signal_date`, `decision_date`, `execution_date`, `return_start_date`,
     `return_end_date`, `nav_date`, `publication_date`, and `available_date`
     to future artifacts.
   - Enforce `available_date <= decision_date` for all signal inputs.

7. Add holdings visibility handling.
   - Extend holdings snapshots with report date, publication date, and
     available date.
   - Select holdings by available date, not quarter label alone.

8. Add signal source visibility handling.
   - Carry source file path, signal item ID, source publication timestamp, and
     visible timestamp from policy/news/factor JSON into backtest rows.

9. Define factor-cache date semantics.
   - Distinguish valuation date, computation date, publication date, and
     available date for each factor panel.

10. Add QDII timing and FX requirements before QDII return claims.
    - Record China and overseas calendars, NAV publication/available dates,
      FX source/timestamp/available date, T+1/T+2 handling, stale NAV policy,
      confirmation date, and settlement date.

11. Keep DCA/XIRR separate.
    - Build a DCA cash-flow ledger artifact only for money-weighted return.
    - Never write XIRR into `strategy_return` or `benchmark_return`.

12. Add future manifest/checksum/source identity layer.
    - Cover config, command, commit, universe, NAV, signals, holdings, factor
      panels, market index, FX, calendars, fee schedules, results, trades,
      cash flows, and benchmarks.

13. Preserve gate behavior.
    - Keep `BACKTEST_ELIGIBILITY_BLOCKED` and
      `BACKTEST_CREDIBILITY_BLOCKED` until a later approved adjusted NAV source
      and explicit gate re-evaluation exist.

## Non-Promotion Statement

This review identifies implementation gaps. It does not make any current
return, alpha, drawdown, Sharpe, XIRR, ranking, parameter choice, or benchmark
comparison credible for production.

No statement in this document approves AkShare, local libraries, accumulated
NAV, cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source. No
statement authorizes factor mining, optimization, shadow mode, production, or
gate unlock.
