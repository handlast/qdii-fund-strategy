---
name: quant-strategy
description: Explicitly invoke as `$quant-strategy` to build, review, refactor, profile, and test research-only Python quantitative trading and investment strategy code, including data adapters, factors, signals, sizing, backtests, and metrics. This skill does not discover NAV sources, assess adjusted-NAV evidence, diagnose transport, override project data contracts, or change Gate/production restrictions.
---

# Quant Strategy

## Project Boundary

This skill is explicit-only in this repository. Before editing or reviewing
strategy code, read `AGENTS.md` and the `Current Snapshot` in
`docs/project_memory.md`.

Treat the current project Gate, data-write, and real-backtest restrictions as
part of the strategy contract:

- Keep strategy work `research_only=true`, `gate_unlock=false`, and
  `production_allowed=false` unless the current project scope explicitly says
  otherwise.
- Do not write `data/**` or `results/**`, change Gate state, or perform
  production actions as part of strategy work.
- Use the project's existing data contracts and schemas. Real-data or
  production-credible backtests require the current project authorization and
  evidence boundary; a local mechanical test is not that authorization.

## Core Workflow

Start by identifying the strategy contract before editing code:

- Asset universe, frequency, trading calendar, fees, slippage, tax, and cash assumptions.
- Data source, adjusted price convention, time zone, missing data behavior, and survivorship risk.
- Signal timing: what is known before the order, when the order is placed, and what price is used for execution.
- Portfolio rules: sizing, rebalance cadence, max exposure, leverage, cash handling, stop-loss, take-profit, and cooldown rules.
- Validation target: expected outputs, metrics, test cases, and acceptable runtime.

If assumptions are missing, infer conservatively from the repo and state the assumptions in the response.

## Runtime And Bounded Replay

When a research replay is slow or appears stalled:

1. Run a bounded baseline before editing. Prefer
   `scripts/profile_research_factor_t_bridge.py`, whose default sample is
   limited to five funds and 1,200 dates; use `--profile-full-run` only when
   explicitly justified. Keep profiling artifacts under `D:\\tmp`.
2. Record the exact input inventory/hash, fund count, date range, fold count,
   comparison count, wall time, function-call count, and cumulative hotspots.
   Separate transport/I/O, NAV parsing/validation, factor computation, model
   fitting, execution, and result aggregation; do not treat an unchanged
   external endpoint as proof that local computation is fast.
3. Make factor input and execution input identical when a frozen staging
   mapping is already loaded. Do not let an executor silently reload a
   repository NAV file for a factor calculation that used staging data.
4. Reuse an existing project accelerator only after checking its semantic
   contract. For example, pass a precomputed Hurst value through the existing
   `hurst_value` interface and preserve strict pre-signal/as-of boundaries.
5. For scalar-to-NumPy refactors, keep a reference implementation and test
   tie/constant/NaN behavior, ranking semantics, deterministic output, and
   public call compatibility before comparing timings.
6. Re-profile the same bounded input after each material optimization. A long
   run that produces no manifest/result artifact is incomplete; stop claiming
   replay success and return to bounded profiling.
7. Use single-fold cProfile to locate a hotspot, then use the project's
   no-cProfile bounded benchmark for end-to-end timing. Full-run cProfile can
   multiply runtime enough to hit a timeout and must not be treated as a
   failed research replay when it leaves no report or manifest. Select profile
   codes from the fresh diagnostic output; never assume codes from an older
   staging snapshot remain eligible.
8. Record the executor used by every benchmark. A factor-only
   `_benchmark_executor` does not measure real `run_t_trading`; before claiming
   end-to-end improvement, run the same bounded input through the default
   executor and record call count plus cumulative execution time. When a
   module has parallel `run_trading` and `run_t_trading` branches, profile and
   patch the branch actually named by the slow run.
9. Keep provenance inputs identical when comparing timings or result hashes:
   diagnostic cohort, source metadata, input mapping, date window, fold plan,
   and executor. Omitting cohort or metadata can change the serialized result
   hash without changing the computation being timed, so label that run as a
   different input instead of calling it a parity failure.

## Fast-Stop Triage And Replay Closure

When the user reports a long run with low CPU, close the diagnosis in this
order:

1. Stop waiting for a full replay if its bounded budget expires without a
   manifest/result artifact. Check the process and output directory, then use
   single-fold cProfile; do not use full-run cProfile as the first diagnostic.
2. For report replay, pass the complete provenance tuple every time:
   `--cohort`, `--manifest`, `--funds-universe`, `--nav-dir`, the exact
   `--start/--end`, and any official-evidence directory, together with
   `--replay-of`. Missing one of these can change only provenance fields and
   still produce a false hash mismatch.
3. When hashes differ, compare `window` and `input_artifacts` before comparing
   strategy rows. If they match, compare canonical JSON and byte hashes. A
   replay is closed only when `replay_check.json` says `match=true`.
4. Validate the actual report schema: fund-level source hashes and nested
   `left_locator`/`right_locator` values must resolve to the same fund code in
   `/comparisons/{index}`. Do not assume every locator is a top-level field.
5. Separate cold first-call cost, hot-cache cost, cProfile stage time, and
   no-cProfile default-executor wall time. A hot-cache win or a cProfile
   hotspot is not an end-to-end speedup; require identical result hash and
   repeat the bounded timing when the difference is not clearly material.
6. End the session with a handoff containing completed artifacts, hashes,
   interrupted/incomplete commands, residual hotspot, and exactly one next
   bounded action. Never label a partial or factor-only run as full research
   completion.

Runtime engineering is not strategy-parameter optimization. It never changes
the cohort threshold, history bar, source-credibility status, Gate flags, or
production permissions.

## Data Access

Prefer existing project adapters and schemas. When adding data access:

- Use structured clients or documented APIs for akshare, tushare, yfinance, broker/exchange data, or local CSV/Parquet stores.
- Normalize to explicit columns such as `date`, `symbol`, `open`, `high`, `low`, `close`, `volume`, `adj_close`, and `nav`.
- Preserve raw data separately from adjusted/derived fields when the project has a data layer.
- Guard against duplicate timestamps, non-trading days, suspended assets, currency mismatch, and stale values.
- Cache only when the project already has a cache pattern or the request requires repeated runs.

## Strategy Logic

Keep factor, signal, sizing, and execution code separate when the codebase allows it:

- Factors should be deterministic transformations of historical data.
- Signals should avoid look-ahead bias by using shifted or previous-bar values when today's close or NAV is not known at decision time.
- Position sizing should explicitly handle cash, caps, min order size, leverage, and unavailable signals.
- Risk controls should define whether they trigger intraday, at close, or next bar.
- Parameter defaults should be realistic and named by economic meaning, not curve-fit labels.

## Backtest Integrity

Check these issues before trusting results:

- Look-ahead bias from same-bar signal and fill, future-adjusted constituents, future NAV, or current-day macro/market data.
- Incorrect return basis from unit NAV instead of accumulated/adjusted NAV, missing dividends, or unadjusted splits.
- Unrealistic execution from close-to-close fills, zero slippage, zero fees, unlimited liquidity, or impossible QDII timing.
- Distorted risk metrics caused by cash flows; use time-weighted equity curves where appropriate.
- In-sample overfitting from parameter sweeps without walk-forward, holdout, or robustness checks.

## Metrics And Output

For strategy reports, prefer a concise but complete table:

- Total return, annualized return, annualized volatility, Sharpe, max drawdown, Calmar, win rate, turnover, exposure, and benchmark-relative return.
- For DCA or irregular cash flows, include invested capital, final value, money-weighted return such as XIRR, and a comparable fixed-budget baseline.
- Export daily equity, positions, trades, and parameter results when useful for debugging.

## Testing And Refactoring

Before changing shared strategy code, read the existing framework and match its style. Add focused tests for:

- Indicator alignment and `shift` behavior.
- Missing data, zero prices, duplicate dates, and empty ranges.
- Order sizing and cash constraints.
- Fee/slippage application.
- Metric calculations on small known datasets.

For refactors, keep public outputs stable unless the user asks for a behavior change. Run the project's tests or the narrowest reproducible backtest after edits, and report any commands that could not be run.

## Research Backtest Contract Hardening

For a shared monthly, factor, or personal-replay change, make these invariants
explicit in both code and tests:

- The factor CLI and Python API must call the same runner with the same default
  timing contract. The personal `next_available_nav` contract is an explicit
  opt-in for lot replay, not an implicit factor-CLI default. Keep `dynamic` as
  a compatibility alias for `ic`, and do not emit it as a second `all` result.
- Model complete weight turnover, including first allocation, rebalancing,
  sells, and clearing. Missing NAV stays cash at the nominal weight; it is not
  redistributed silently. Record benchmark members, valid members, exclusions,
  weights, cash, gross/net return, cost, and the NAV dates used.
- Every research result and ledger carries a calculation status, source-
  evidence status, input-manifest hash, return basis, timing contract, and a
  fresh fail-closed Gate snapshot. Passing a structural artifact checker never
  promotes source credibility or production permission.
- Use synthetic NAV fixtures for parity, future-data perturbation, fee/turnover,
  duplicate/invalid-position, and manifest-mismatch tests. If the default
  pytest temp directory is ACL-blocked, use an approved temporary root such as
  `D:\\tmp` with cache writing disabled and report the residual environment risk;
  never compensate by writing research fixtures into `data/` or `results/`.
- Run the artifact checker on at least one generated fixture artifact, then
  review `git diff --check`, the modified-file `py_compile`, and the final diff
  for duplicate legacy runners or unrelated data/log changes. If the codegraph
  service is unavailable after an edit, record that limitation and use narrow
  direct reads only for the affected files.

## Optimizer Refactoring Guardrails

When improving research-only optimizer Python, separate computation speed from
research authorization:

- Batch matrix/rank calculations only behind a scalar reference contract. Test
  IC, ICIR, central-difference gradients, random-weight rounding, and tie or
  constant-column behavior against the pre-refactor definition on synthetic
  fixtures before claiming a performance improvement.
- Make the objective direction explicit. For a maximization objective, every
  optimizer must move along `+gradient`; weight decay must still shrink the
  vector, and a reported best score must be recomputable from the returned best
  weights.
- Bound candidate batches with a memory-aware size. Do not replace a Python
  loop with one unbounded `(candidates × windows × funds)` allocation merely to
  make code look vectorized.
- Preserve public call signatures, deterministic seed behavior, and any
  serialized rounding rules unless a contract change is explicitly requested.
  Research scripts must remain directly importable without triggering a
  package-level circular import; use lazy loading or a narrower dependency
  boundary when shared backtest modules depend on script helpers.
- Tests may use synthetic arrays and measure structural parity only. Never run
  a real parameter search, write optimizer outputs to `data/**` or `results/**`,
  or describe an optimizer winner as trusted while
  `optimization_allowed=false` / `BACKTEST_CREDIBILITY_BLOCKED` remains active.
