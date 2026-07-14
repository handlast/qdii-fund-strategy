# daily_signal Scope-Boundary Review

Last updated: 2026-07-15

Status: `daily_signal_scope_boundary_gate_closure_complete` (local commit intended;
not pushed/deployed)

Baseline tip: `3bfad668edbfb243bafdcbc26678f5e224a3efc5`

## Classification (unique)

**`mixed_signal_and_backtest`**

Not `operational_signal_only`, not pure `research_backtest_equivalent` only,
not `evidence_unavailable`.

### Why mixed

| Dimension | Evidence |
|-----------|----------|
| Historical performance computation | `strategies/daily_strategy.py` `main()` always calls `run_backtest(scored, cfg)` over the filtered NAV history (`filter_date_range` with `--start`/`--end`, default full available history). |
| Backtest metrics | `performance_metrics` computes invested capital, final market value, total return, **XIRR**, time-weighted return, **annualized return**, annualized volatility, **Sharpe**, **max drawdown**, Calmar, **win rate**, benchmark NAV return/drawdown. |
| Path-level P&amp;L series | `run_strategy` builds daily `shares_bought`, `invested`, `market_value`, `profit`, `return_pct`, `portfolio_return`, fees/cash flows. |
| Artifact write | `save_outputs` writes `results/{prefix}_{code}_daily_backtest.csv` plus summary/suggestion/risk/today_buy_amount CSVs. |
| Operational signal side | Same run also prints “最新建议” and writes suggestion / `*_today_buy_amount.csv` / simple signal files consumed by read-only daily APIs. |
| CLI self-description | argparse description: **“基金动态定投回测系统”**. |

Conclusion: default `daily_signal` task is **not** “single-day signal only.”
It produces both latest operational recommendations **and** historical strategy
backtest series/metrics in one process.

## Entry points audited

| Entry | Path | Gate before this pass | After this pass |
|-------|------|-----------------------|-----------------|
| Task registry | `api/tasks.py` `TASK_REGISTRY["daily_signal"]` → `strategies/daily_strategy.py` | unscoped | **restricted** via `FORMAL_GATE_SCOPES` |
| REST | `POST /api/task/start/daily_signal` → `start_task` → `_evaluate_task_gate` | allowed (unscoped) | **blocked** when Gate blocked |
| WebSocket | `/ws/task` `{action:start, task:daily_signal}` → same `start_task` | allowed | **blocked** when Gate blocked |
| FE | `app.js` `dailyRunBtn` / `SCOPE_BUTTONS` scope `daily_signal`; WS start | capability showed allowed | capability reflects restricted decision |
| UI capabilities | `GET /api/gate/capabilities` includes `daily_signal` in `GATE_CAPABILITY_SCOPES` | unscoped → allowed=true | restricted → allowed=false under current Gate |
| Read-only signal APIs | `GET /api/daily_signal/simple`, `GET /api/daily_signals` | n/a (no subprocess) | unchanged (read existing files only) |
| Homologous alias: `daily_pipeline` | task `daily_pipeline` + `POST /api/daily_fetch/start` (`run_signal=true`) nest `daily_strategy.py` | unscoped alias | **restricted** via `FORMAL_GATE_SCOPES` |

Gate evaluation for restricted scopes: `evaluate_formal_gate` requires
non-blocked credibility status **and** all of
`factor_mining_allowed` / `optimization_allowed` / `shadow_allowed` /
`production_allowed`. Current production state is fail-closed
(`BACKTEST_CREDIBILITY_BLOCKED`, all false).

## Execution chain (task start)

```
REST /api/task/start/daily_signal  OR  WS /ws/task start daily_signal
  → start_task("daily_signal", args)
  → _evaluate_task_gate("daily_signal")
       → evaluate_formal_gate("daily_signal")
       → if not allowed: TaskBlockedError  (no UUID, no thread, no Popen)
  → only if allowed: subprocess: python strategies/daily_strategy.py [args]
       → load NAV / market inputs (historical series)
       → prepare_scored_for_config + filter_date_range
       → run_backtest → performance_metrics + daily path
       → save_outputs → results/*_daily_backtest.csv + signal CSVs
```

## Inputs (script)

- Fund code (`--fund`, default `017641`) and optional name/prefix.
- Optional `--start` / `--end` (default: use available history after prep).
- Strategy parameters (dynamic/pause thresholds, lags, fees, windows, etc.).
- Optional optimization flags can run parameter search with train/validation/holdout
  `run_backtest` calls before final backtest.
- Signal lag defaults (`--signal-lag-days`, fund NAV lag) exist to reduce same-day
  lookahead, but **do not** change the fact that the run is a multi-day historical
  simulation.

## Outputs

Written under `results/` (prefix default `fund_dca`):

| File pattern | Content role |
|--------------|--------------|
| `{prefix}_{code}_daily_backtest.csv` | **Historical backtest path** (date, nav, score, amounts, shares, invested, market_value, profit, return_pct, …) |
| `{prefix}_{code}_summary.csv` | Backtest summary metrics |
| `{prefix}_{code}_daily_suggestion.csv` | Suggestion trail |
| `{prefix}_{code}_risk_alerts.csv` | Risk alerts |
| `{prefix}_{code}_latest_recommendation.csv` / simple / today_buy_amount | Latest operational buy-amount style outputs |

No formal Gate/provenance/source-SHA fields were observed as mandatory columns in
`save_outputs` (artifact is operational/research CSV, not credibility-gated
manifest).

## Consumers

| Consumer | Behavior | Semantics risk |
|----------|----------|----------------|
| `GET /api/daily_backtest/{code}` | Glob `results/*{code}*_daily_backtest.csv`, return rows | Docstring: “每日回测历史（NAV+评分+持仓+买卖）” — **presents as backtest history** |
| FE `loadDailyDetail` | Charts NAV + buy markers, score timeline, PnL (`market_value`/`invested`/`profit`/`return_pct`) | **Displays historical strategy path as analysis charts** |
| `GET /api/daily_signals` / `GET /api/daily_signal/simple` | Read today_buy_amount / simple outputs only | Operational signal presentation (not the launch path) |
| `strategies/ledger.py` / `snapshot.py` | May consume strategy CSVs offline | Related tooling; not HTTP Gate |

## Gate bypass assessment

**Before this pass:** `daily_signal` was **not** in `FORMAL_GATE_SCOPES`, so
`evaluate_formal_gate("daily_signal")` returned `allowed=True` while the four
`/api/backtest/*` launch POSTs remained blocked. Starting the task via REST or WS
could still run historical `run_backtest` and write `*_daily_backtest.csv`
consumed by the daily-backtest UI/API. That is a **scope-boundary gap** relative
to backtest-equivalent work (not a bug in the four already-gated POSTs).

**After this pass (minimal fix):** `"daily_signal"` and `"daily_pipeline"` added to
`FORMAL_GATE_SCOPES`. REST, WS, and `POST /api/daily_fetch/start` (`run_signal=true` → `daily_pipeline`) share `start_task` → blocked before
subprocess when Gate is blocked. Direct CLI of scripts remains trusted-operator boundary (not HTTP bypass).

## Minimal production change (superseded detail)

See **Minimal production change (this pass)** below for the full three-file list
(`daily_signal` + `daily_pipeline` scopes, capability/FE alignment, and
`daily_fetch/start` TaskBlockedError handling). No strategy algorithm change,
no file renames, no data migration, no Gate unlock.


## Homologous task alias table (HTTP/task registry)

| Task name | Script / command | REST start | WS start | Subprocess when allowed | Historical backtest | Writes `*_daily_backtest.csv` | In `FORMAL_GATE_SCOPES` |
|-----------|------------------|------------|----------|-------------------------|---------------------|-------------------------------|-------------------------|
| `daily_signal` | `strategies/daily_strategy.py` | `POST /api/task/start/daily_signal` | `/ws/task` start | yes | **yes** (`run_backtest`) | **yes** | **yes** |
| `daily_pipeline` | `scripts/daily_pipeline.py` → subprocess `strategies/daily_strategy.py` per target | `POST /api/task/start/daily_pipeline`; also `POST /api/daily_fetch/start` with `run_signal=true` | `/ws/task` start | yes (pipeline + nested strategy) | **yes** (via nested strategy) | **yes** | **yes** |
| `daily_fetch` | `scripts/daily_fetch.py` only | `POST /api/task/start/daily_fetch`; `POST /api/daily_fetch/start` without `run_signal` | `/ws/task` | yes | **no** | **no** | no (operational fetch) |
| Other registry tasks (`ic_*`, `factor_mine`, …) | their own scripts | task start | WS | varies | not via daily_strategy | not `*_daily_backtest.csv` from this chain | existing restricted set only |

### `daily_pipeline` classification

**`mixed_signal_and_backtest`** (same class as `daily_signal`).

Evidence (no execution):

- `_signal_command` builds `python strategies/daily_strategy.py --fund … --output-prefix …`.
- `_run_daily_signals` calls `_stream_command(..., _signal_command(...))` which `subprocess.Popen`s that command.
- Default `main()` after successful fetch (or `--signals-only`) always runs `_run_daily_signals`.
- Nested `daily_strategy.py` performs historical `run_backtest` and `save_outputs` → `*_daily_backtest.csv` (see prior sections).

Therefore `daily_pipeline` is a **homologous Gate alias**, not operational-only.

### Direct CLI trust boundary

| Path | In HTTP Gate? | Note |
|------|---------------|------|
| `python strategies/daily_strategy.py …` | **No** | Local trusted-operator / shell boundary; not REST/WS bypass |
| `python scripts/daily_pipeline.py …` | **No** | Same local CLI boundary |
| Any API/task that subprocesses the above | **Yes** | Must be in `FORMAL_GATE_SCOPES` (this pass: `daily_signal`, `daily_pipeline`) |

## Minimal production change (this pass)

1. `scripts/check_backtest_eligibility.py`: add `"daily_signal"` and `"daily_pipeline"` to `FORMAL_GATE_SCOPES`.
2. `api/server.py`: add `"daily_pipeline"` to `GATE_CAPABILITY_SCOPES`; `POST /api/daily_fetch/start` catches `TaskBlockedError` and returns 409 Gate JSON (covers `run_signal=true` → `daily_pipeline`).
3. `api/static/app.js`: include `daily_pipeline` in `GATE_SCOPES` list for capability pre-hint alignment (no algorithm change).

## Explicit non-actions

- No running of daily_signal subprocess or real backtests in this review.
- No deletion of existing `results/*` artifacts.
- No unlocking of Gate.
- Local commit of this closure is authorized separately; do not claim push/deploy.

## Verification intent

Focused tests monkeypatch `subprocess`/task gate boundaries and assert blocked
REST/WS starts create no Popen and no task record under
`BACKTEST_CREDIBILITY_BLOCKED`.
