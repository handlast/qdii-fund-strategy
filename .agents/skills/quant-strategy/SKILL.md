---
name: quant-strategy
description: Explicitly invoke as `$quant-strategy` to build, review, refactor, and test research-only Python quantitative trading and investment strategy code, including data adapters, factors, signals, sizing, backtests, and metrics. This skill does not discover NAV sources, assess adjusted-NAV evidence, diagnose transport, override project data contracts, or change Gate/production restrictions.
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
