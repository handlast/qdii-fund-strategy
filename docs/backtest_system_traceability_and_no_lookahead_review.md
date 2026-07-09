# Backtest System Traceability And No-Lookahead Review

Draft status: docs-only static review.

Last updated: 2026-07-09.

This file turns current backtest return accuracy and no-lookahead concerns into
a review checklist. It is based only on local source/docs inspection. It is not
a real backtest run, not an evidence review, not source approval, not adjusted
NAV approval, not a manifest update, and not a gate unlock.

Forbidden actions remain forbidden: no data fetch, no backfill, no probe, no
third-party import validation, no real backtest, no checker / pytest / pipeline
run, no CSV / manifest / allowlist / pilot NAV creation, no `data/**` writes,
and no `results/**` writes.

## Current Gate State

- `adjusted_nav` source approved: no.
- AkShare approved as a credible source: no.
- Local libraries approved as credible sources: no.
- Real backtest credibility: `BACKTEST_CREDIBILITY_BLOCKED`.
- Backtest eligibility: `BACKTEST_ELIGIBILITY_BLOCKED`.
- Gate unlock: no.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Reviewed Local Scope

Primary backtest / return paths:

- `core/backtest/engine.py`: modular monthly backtest engine.
- `core/backtest/data.py`: lazy data container for universe, NAV, holdings,
  signals, market index, and optional factor cache.
- `core/backtest/select.py`: candidate selection by sector, factor, holdings,
  or universe.
- `core/backtest/score.py`: quality/factor scoring.
- `core/backtest/position.py`: market-regime position sizing.
- `scripts/_backtest_common.py`: shared NAV loader, monthly return, quality
  scoring, sector mapping, holdings loader, and regime helper.
- `scripts/selection_backtest.py`: legacy walk-forward selection backtest.
- `scripts/unified_backtest.py`: legacy unified policy / sector / selection
  backtest.
- `scripts/pipeline.py`: policy pipeline backtest path.
- `tools/factor_backtest.py`: macro regime / QDII-oriented research backtest
  tool with fetch/cache/write paths in normal execution.

Governance / data-basis docs and gates:

- `docs/adjusted_nav_source_contract.md`.
- `docs/daily_signal_math_contract.md`.
- `docs/framework_credibility_packet.md`.
- `docs/backtest_checker_human_review_packet.md`.
- `docs/data_dictionary.md`.
- `docs/raw_data_dictionary.md`.
- `scripts/check_backtest_credibility.py`.
- `scripts/check_backtest_eligibility.py`.

## Backtest Entry And Artifact Chain

### Modular Engine Path

Entry:

- `core/backtest/engine.py::main()` builds `BacktestConfig`.
- `core/backtest/engine.py::run_backtest(config, data)` executes the monthly
  loop.

Inputs:

- Universe: `data/historical/funds_universe.csv`, loaded through
  `BacktestData.load_universe()`.
- NAV: `data/historical/nav/{code}.csv`, loaded through
  `BacktestData.load_nav()` and `load_all_nav()`.
- Signals: `data/factor/daily/*.json` first, `data/news/daily/*.json` fallback,
  aggregated by `BacktestData.load_signals()`.
- Holdings: `data/reports/holdings_YYYYQN.csv` when available, otherwise
  `data/reports/fund_holdings.csv`, loaded by `BacktestData.load_holdings()`.
- Market index: `data/historical/nav/000300.csv` or fallback names, loaded by
  `BacktestData.load_market_index()`.
- Optional factor cache: `core.factor_cache`, loaded by
  `BacktestData.load_factor_cache()`.

Core functions:

- Candidate selection: `select_by_sector`, `select_by_factor`,
  `select_by_holdings`, or `select_universe`.
- Scoring: `score_quality`, `score_factors`, or `score_combined`.
- Positioning: `apply_regime`, `apply_equal_weight`, or
  `apply_quality_weight`.
- Forward return: `_get_forward_return()` calls `_get_monthly_return()` for the
  month after the signal month.
- Benchmark: `_compute_benchmark()` computes equal-weight next-month returns
  across available universe NAV series.

Current outputs:

- `run_backtest()` returns in-memory `MonthResult` objects.
- If invoked through CLI, later reporting/output behavior depends on the
  selected mode and caller. This review did not run it.

Traceable states that should be persisted in a future manifest:

- `commit`, `command`, `config`, `mode`, `date_range`, `top_k`, `cost_bps`.
- Universe source path and checksum.
- NAV manifest path and per-code `nav_basis_used` / `return_basis`.
- Signal source paths and visible dates.
- Holdings snapshot path, quarter, publication/visible-date assumption.
- Candidate list, filtered list, scored list, selected list, and position list
  for each `signal_month`.
- Return month, NAV rows used for entry/exit return, transaction cost, and
  benchmark membership.

### Legacy Selection Backtest

Entry:

- `scripts/selection_backtest.py::main()`.
- `run_selection_backtest(funds_data, top_k, rebal_days, lookback_days,
  cost_bps)`.

Inputs:

- NAV files from `scripts._backtest_common.NAV_DIR`, scanned by
  `load_local_universe()`.

Core chain:

- `compute_factors(nav_df, eval_date)` uses rows with `date <= eval_date`.
- Cross-sectional z-score normalization.
- Weighted score with `SYNTHESIS_WEIGHTS`.
- Top-K equal-weight holding for `rebal_days`.
- Forward period return from NAV between `eval_date` and `future_date`.

Outputs when run:

- `results/selection_backtest.csv`.
- `results/random_baseline.csv`.

Current review status:

- This path has explicit walk-forward intent, but it writes `results/**` when
  run. It was not run here.
- Its return basis is legacy `nav`, not approved `adjusted_nav`.

### Legacy Unified Backtest

Entry:

- `scripts/unified_backtest.py::main()`.
- `run_unified_backtest(top_k, cost_bps, regime_window, density_threshold)`.

Inputs:

- Universe and NAV through `scripts._backtest_common`.
- Policy / daily factor JSON under `data/factor/daily`.
- Sector density JSON under `data/factor/daily/sector_density`.

Core chain:

- Policy sectors + density sectors.
- Market state from average NAV series.
- Quality scores as of `signal_end = month_end(year, month)`.
- Selected funds are held for the next calendar month.
- Return comes from `get_monthly_return(nav, next_year, next_month)`.

Output when run:

- `results/unified_backtest.csv`.

Current review status:

- It separates signal month and return month.
- It still assumes month-end signal visibility and same-month factor/sector
  visibility without a manifest of publication times.
- It uses legacy `nav`, so real return credibility remains blocked.

### Pipeline Backtest

Entry:

- `scripts/pipeline.py::main()` with `--backtest`.
- `run_pipeline_backtest(signals, universe, holdings, nav_cache, ...)`.

Inputs:

- Policy signals from `extract_policy_signals()`.
- Universe, holdings, and NAV through shared helpers.
- Sector earnings, main-force filter, quality scoring, and market regime.

Core chain:

- Monthly policy signal -> sector filtering -> candidate search -> main-force
  filter -> quality score as of month end -> regime position -> next-month
  returns.
- Strategy return is mean weighted forward return minus turnover cost.
- Benchmarks are selected raw-return mean and all-A-share equal-weight return.

Outputs when run:

- `results/pipeline_backtest.csv`.
- Optional `results/pipeline_fund_details.csv`.

Current review status:

- It has useful intermediate objects (`FundDetail`, selected positioned funds).
- It still needs explicit visible-date and holdings-publication lag evidence.
- It uses legacy `nav`, not approved `adjusted_nav`.

### Macro / QDII Factor Backtest Tool

Entry:

- `tools/factor_backtest.py::run_backtest(years, sample_n, apply)`.

Inputs and side effects when run:

- Fetches FRED and fund/NAV data.
- Uses AkShare / local adapters through helper functions.
- Writes cache under `data/cache/nav_batch_cache.csv`.
- Writes report under `results/macro_regime_backtest.json`.
- With `--apply`, can update code/config.

Current review status:

- This path is outside allowed work for the current blocked state.
- It is not a credible source approval path.
- It must not be used for current real backtest credibility until source,
  timing, checksum, and gate requirements are satisfied.

## Return Calculation Basis

### Single-Period / Daily Return Formulas In Code

Current code uses simple NAV ratios:

- `scripts/_backtest_common.py::get_monthly_return()`:
  `month_data.iloc[-1] / month_data.iloc[0] - 1`.
- `core/backtest/engine.py::_get_monthly_return()`:
  same monthly ratio.
- `scripts/selection_backtest.py` forward return:
  `(sub["nav"].iloc[-1] / sub["nav"].iloc[0] - 1) * 100`.
- `tools/factor_backtest.py::compute_portfolio_sharpe()` daily return:
  `period_nav["nav"].pct_change().dropna()`.
- `core/utils.py::calc_risk_metrics()` daily return:
  `np.diff(nav) / nav[:-1]`.
- `docs/daily_signal_math_contract.md` portfolio validation fixture:
  `daily_return = total_value / previous_total_value - 1`.

Interpretation:

- Single-day return is NAV[t] / NAV[t-1] - 1 when computed from a daily NAV
  series.
- Monthly / forward-period return is last NAV in the period divided by first
  NAV in the period, minus 1.
- These are time-weighted price/NAV-return formulas, not money-weighted
  investor cash-flow returns.

### Cumulative Return Formulas In Code

Current cumulative summaries compound period returns:

- `scripts/selection_backtest.py::print_report()`:
  `np.prod([1 + r / 100 for r in returns]) - 1`.
- `scripts/unified_backtest.py::print_report()`:
  same compounding pattern.
- `scripts/pipeline.py::print_report()`:
  same compounding pattern.

Interpretation:

- Cumulative return is compounded period return.
- It assumes period return series already includes the intended exposure,
  costs, and benchmark membership.
- It is not an XIRR and does not model investor-level cash contribution timing.

### DCA / Cash Flow / XIRR / Money-Weighted Return

Current reviewed backtest selection paths do not compute DCA cash flows, XIRR,
or money-weighted return.

- Selection/unified/pipeline engines use periodic NAV returns and turnover
  costs.
- Portfolio validation fixtures define cash, confirmed positions, pending
  subscriptions, pending redemption receivable, and daily total value, but those
  fixtures are accounting/plumbing evidence only.
- Existing docs mention `validation_xirr` and `holdout_xirr` in strategy
  planning contexts, but the reviewed monthly selection engines do not produce
  XIRR artifacts.

Required future distinction:

- Strategy total return should be time-weighted from portfolio value if the
  goal is model performance.
- Investor DCA performance should separately record contributions, shares,
  fees, ending value, and XIRR / money-weighted return.
- A future artifact must label which basis is used; it must not mix these
  metrics under one "return" field.

### NAV Field Basis

Current code paths mostly use a column or series named `nav`.

Existing docs define:

- `nav`: legacy alias for `unit_nav`; not accumulated NAV and not confirmed
  adjusted NAV.
- `unit_nav`: execution-price style unit NAV.
- `acc_nav`: accumulated NAV from AkShare cumulative NAV coverage when present;
  it is not `adjusted_nav`.
- `adjusted_nav`: currently not provided by an approved source.
- `cumulative_nav`: treated as a synonym-like name that cannot become
  `adjusted_nav` without source-contract proof.

Current implementation gap:

- Monthly selection/backtest returns are computed from `nav`, meaning legacy
  unit NAV unless a future loader explicitly changes basis.
- The current reviewed engines do not select return basis in the order
  `adjusted_nav -> acc_nav -> unit_nav`.
- Current return outputs therefore may be useful only as degraded research or
  execution-price evidence, not production-grade adjusted-return evidence.

Fit to current project thinking:

- The formulas are mechanically reasonable for a time-weighted NAV return
  engine.
- They do not yet satisfy the current project credibility contract because the
  return basis is not an approved adjusted NAV source.
- They are not enough for QDII real-return credibility without FX, dividend,
  publication lag, and calendar evidence.
- They are not enough for DCA investor-return claims without explicit cash-flow
  ledgers and XIRR / money-weighted attribution.

## No-Lookahead Review

### Confirmed Safer Patterns

- `core/backtest/engine.py` selects and scores at the start of a signal month
  using previous month-end data:
  `prev_month_end = month_start - 1 day`; scoring `as_of` is also previous
  month end.
- `core/backtest/engine.py` computes returns for the month after
  `signal_month`.
- `score_factors()` and `_compute_from_nav()` filter NAV to `nav.index <= as_of`
  before calculating factors.
- `select_by_factor()` supports `as_of` and filters NAV to `<= as_of` in its
  real-time calculation fallback.
- `scripts/selection_backtest.py::compute_factors()` uses `date <= eval_date`
  before computing factors.

These are good structural starts. They are not by themselves enough to prove a
real backtest credible because input visibility, source basis, and manifests
are still incomplete.

### Needs Review

- `scripts/unified_backtest.py` and `scripts/pipeline.py` score as of calendar
  month end (`signal_end`) and then use next-month returns. That is plausible if
  the decision is after all month-end inputs are visible, but the exact signal
  generation time is not frozen in an artifact.
- Policy and sector-density JSON are read by file date/month, but the artifact
  chain does not record `publication_date`, `visible_date`, or the earliest
  decision timestamp for each signal item.
- Holdings loading uses nearest quarterly snapshot by quarter label. The code
  chooses snapshots by `as_of` quarter, not by actual public report publication
  timestamp. Fund holdings can be published after quarter-end, so this is a
  possible lookahead source unless fixture evidence proves visible dates.
- Factor cache access chooses the closest panel date `<= as_of`. This is safe
  only if factor panel dates represent visible dates, not valuation dates or
  postcomputed dates.
- `core/backtest/position.py::apply_regime()` uses `data.market_index` as
  loaded and then classifies market regime on the whole series. Unless the
  supplied market index is clipped to the signal date before position sizing,
  this can use future market NAV. The modular engine currently passes the full
  `BacktestData.market_index` into `position_fn`, so this requires review.
- `scripts/_backtest_common.py::classify_market_regime()` can load
  `core.regime` data and call `get_regime(regimes, dt)` where `dt` is the last
  index in the supplied NAV series. If the NAV series is not clipped, the regime
  can be future-contaminated for earlier months.

### Blocked Or Possible Lookahead Risk

- QDII NAV publication timing is unresolved. Valuation date, publication date,
  visible date, trade date, execution availability, and publication lag are not
  proven for the current local source.
- Cross-market inputs such as overseas ETF/index close, FX, DXY, US rates, and
  overseas calendars can be dated differently from China fund NAV and China
  trade/confirmation dates.
- The project docs already require QDII candidates to define China holidays,
  overseas holidays, weekend handling, stale NAV behavior, and NAV visibility.
  Current real source evidence does not satisfy that requirement.
- `tools/factor_backtest.py` fetch/cache/write path is not allowed in the
  current blocked state and cannot be used to prove source or timing credibility.

### Minimal No-Lookahead Rule To Audit

For each strategy decision row, the future manifest should prove:

- `signal_date`: date the signal is generated.
- `signal_visible_timestamp`: latest input timestamp allowed for that signal.
- `feature_as_of_date`: final valuation date included in feature computation.
- `feature_visible_date`: earliest date all feature inputs were observable.
- `order_decision_date`: date the portfolio decision is made.
- `execution_date`: date subscription/redemption is assumed to execute.
- `execution_nav_basis`: unit NAV or other execution price basis.
- `nav_valuation_date`: date represented by the NAV.
- `nav_publication_date`: when the NAV became observable.
- `confirmation_date` and `settlement_date` when cash/share timing matters.
- Assertion: every input `visible_date <= order_decision_date`.
- Assertion: execution price is not used to generate the signal that triggered
  the same execution.

## Traceability Requirements By Output Metric

| Output metric | Current formula / source | Required trace inputs | Current status |
| --- | --- | --- | --- |
| `forward_return` | next-period `last_nav / first_nav - 1` | code, return month, entry NAV row, exit NAV row, NAV basis, visibility dates | needs review; basis blocked |
| `strategy_return` | mean weighted returns minus turnover cost | selected funds, position_pct, cost_bps, new/sold codes, NAV basis | needs review; basis blocked |
| `benchmark_return` | equal-weight available NAV returns | benchmark universe, included codes, missing-code policy, NAV rows | needs review |
| `excess_return` | strategy minus benchmark | both return traces and matching calendar | needs review |
| `cumulative_return` | `prod(1 + period_return) - 1` | ordered period returns and compounding basis | formula safe; input basis blocked |
| `annualized_return` | `(1 + total_return) ** (1 / years) - 1` | NAV series, day count convention, return basis | formula safe; basis blocked |
| `annualized_vol` | std of daily NAV returns * sqrt(252) | NAV daily returns, trading-day convention | needs review for non-daily NAV |
| `Sharpe` | excess annualized return / annualized vol | risk-free rate, return basis, vol basis | needs review |
| `max_drawdown` | NAV / running max - 1 | NAV series and basis | formula safe; basis blocked |
| `Calmar` | annualized return / abs(max_drawdown) | annualized return and drawdown trace | basis blocked |
| `win_rate` | periods with strategy > benchmark | period-level return trace | needs review |
| `turnover` / `trade_cost` | changed selected codes * cost_bps | previous/current holdings, weight model, fee assumption | needs review |
| `position` / `regime` | market regime mapping | market index series clipped to decision time | possible lookahead risk |

## Traceability Requirements By Intermediate State

Each future result artifact should record these states per rebalance period:

- Universe snapshot: file path, checksum, row count, code normalization, frozen
  universe version, missing-code policy.
- NAV coverage: manifest path, checksum, per-code basis, date range, row count,
  duplicate-date policy, missing-date policy, monotonic-date result.
- Source identity: provider/source owner, endpoint/file/table, license/terms,
  source version/publication date, sample scope.
- Signal intake: source files, signal item IDs, source dates, publication dates,
  visible dates, classification, sector mapping, confidence filter.
- Candidate selection: candidate codes, names, sector/match method, filtered
  out codes and reasons.
- Holdings evidence: holdings file, quarter, report date, publication/visible
  date, top holdings used.
- Scoring: as-of date, factor names, factor values, normalization method,
  missing-factor handling, quality score.
- Positioning: market regime input slice, regime rule, position percentage,
  cost and exposure assumptions.
- Execution assumption: decision date, execution date, NAV used for fill,
  cost_bps, subscription/redeem cost split when relevant.
- Return computation: entry NAV row, exit NAV row, return basis, return formula,
  period return, contribution to strategy and benchmark.
- Cash-flow accounting when applicable: cash, confirmed shares, pending
  subscription, pending redemption receivable, fees, total value, daily return.
- Permissions: `research_only`, `production_allowed=false`, gate status, and
  explicit non-promotion statement.

## Artifacts That Need Manifest / Checksum / Source Identity

Future credible artifacts need manifest coverage for:

- Universe CSV and any pool-filter snapshot.
- Every NAV file or vendor export used for return metrics.
- Adjusted NAV source contract evidence bundle.
- Signal JSON files and any generated policy/factor panels.
- Holdings snapshot files and publication-date evidence.
- Factor cache panels or derived factor matrices.
- Market index / FX / overseas proxy files.
- Backtest config, command, code commit, and environment assumptions.
- Result tables, selected-fund detail tables, benchmark membership tables,
  trades/ledger files, and portfolio daily equity if any cash-flow path is used.

Each manifest row should include at least:

- `path`, `sha256`, `row_count`, `date_min`, `date_max`, `schema_fields`.
- `source_identity`, `source_version_or_publication_date`, `retrieval_method`.
- `nav_basis_used`, `return_basis`, `research_only`,
  `production_allowed=false`.
- `valuation_date`, `publication_date`, `visible_date`, `execution_date` when
  timing matters.
- `created_by_command`, `code_commit`, and review scope.

## Risk Matrix

| Area | Classification | Reason | Required next docs-only check |
| --- | --- | --- | --- |
| Simple NAV ratio formula | confirmed safe | `last / first - 1` and `pct_change` are standard time-weighted formulas | Document exact field basis per result |
| Cumulative compounding formula | confirmed safe | `prod(1+r)-1` is standard for period returns | Document period ordering and return units |
| `core/backtest` signal/return month separation | confirmed safe | Uses previous month-end for selection/scoring and next month for return | Add visible-date artifact requirement |
| Unit NAV execution price | confirmed safe | Existing docs allow unit NAV for execution/share math | Keep separate from return credibility |
| Selection/unified/pipeline return basis | blocked by source credibility | Uses legacy `nav` / `unit_nav`, not approved `adjusted_nav` | Record as research/degraded only |
| `acc_nav` use for real returns | blocked by source credibility | `acc_nav` is not `adjusted_nav` and has no source approval | Keep as research-only candidate |
| AkShare / local library route | blocked by source credibility | Route/interface availability is not source identity approval | Wait for offline evidence packet |
| QDII NAV timing | possible lookahead risk | Publication lag, FX basis, and calendars are unresolved | Draft timing evidence checklist |
| Holdings snapshots | possible lookahead risk | Quarter snapshots need report publication/visible dates | Require holdings visible-date manifest |
| Market regime in modular engine | possible lookahead risk | `market_index` may be full-series unless clipped | Require per-month market slice proof |
| Factor cache panels | needs review | Cache panel dates may be computation dates or visible dates | Require panel date semantics |
| Policy/density signals | needs review | File dates do not prove publication/visible times | Require signal source timestamps |
| Trade costs | needs review | Current cost model is simplified turnover * bps | Require fee schedule / assumption record |
| DCA/XIRR claims | needs review | Reviewed selection engines do not compute money-weighted returns | Require cash-flow ledger before any XIRR claim |
| Benchmark membership | needs review | Available-NAV equal-weight benchmark may silently omit missing series | Require benchmark membership artifact |

## Current Blockers

- No approved adjusted NAV source.
- `adjusted_nav_complete_count=0`.
- AkShare / Tiantian / Eastmoney / local-library route remains unapproved.
- Local library importability, adapter behavior, or route availability cannot
  substitute for source identity, field semantics, timing semantics, license,
  coverage, checksum, and explicit approval.
- `unit_nav` / legacy `nav` is degraded research-only for return evidence.
- `acc_nav` is not `adjusted_nav` and cannot clear
  `missing_adjusted_nav_source`.
- Real QDII credibility remains blocked by FX, dividend/split/reinvestment,
  publication lag, calendar, and fund-company rule evidence gaps.
- Current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.

## Docs-Only Next TODO

Allowed minimal next work only:

- Draft a per-engine traceability table that maps each output column to source
  fields and required manifest fields.
- Draft a no-lookahead timing checklist for monthly selection, policy pipeline,
  QDII NAV, market regime, factor cache, and holdings snapshots.
- Draft a return-basis glossary that separates execution unit NAV,
  research-only `acc_nav`, unapproved `adjusted_nav` candidate evidence, and
  production-grade adjusted return evidence.
- Draft a future manifest checklist for result artifacts without creating a
  manifest file or result artifact.
- Draft a source-evidence question list for offline reviewers, limited to docs.

Still forbidden:

- Do not run a real backtest.
- Do not run checker / pytest / pipeline.
- Do not fetch, backfill, probe, or import-validate third-party libraries.
- Do not create CSV, manifest, allowlist, pilot NAV, or result files.
- Do not write `data/**` or `results/**`.
- Do not approve AkShare, local libraries, or any adjusted NAV source.
- Do not unlock any gate.

## Explicit Non-Promotion Statement

This review makes the current backtest system more inspectable, but it does not
make any current return, alpha, drawdown, Sharpe, ranking, parameter choice, or
benchmark comparison credible for production.

No statement in this file approves a source, accepts AkShare or local libraries
as credible, approves `acc_nav` as `adjusted_nav`, authorizes factor mining,
authorizes optimization, authorizes shadow mode, authorizes production, or
unlocks a gate.
