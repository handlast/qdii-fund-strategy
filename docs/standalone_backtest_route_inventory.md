# Standalone Backtest Route Inventory

Last updated: 2026-07-15

Status: `legacy_standalone_backtest_route_inventory_complete`

Baseline tip: `7f4ec360ee11f9c0924c4a6af6802c9936996e2a`

This inventory covers **standalone backtest** HTTP surfaces (launch, wrap,
status/result) after legacy IC 410 retirement. It does **not** unlock the formal
Gate, approve adjusted NAV sources, authorize real backtests, factor mining,
optimization, shadow mode, or production trading.

Gate remains fail-closed:

- `gate_status=BACKTEST_CREDIBILITY_BLOCKED`
- `factor_mining_allowed=false`
- `optimization_allowed=false`
- `shadow_allowed=false`
- `production_allowed=false`
- `gate_unlock=false`

## Scope And Method

1. Enumerate `@app.get/post/websocket` routes in `api/server.py` related to
   backtest launch, dual/unified wrappers, result reads, task start, and Gate
   capability pre-hints.
2. Cross-check FE callers in `api/static/app.js` / `api/index.html`.
3. Cross-check scripts/tools for HTTP clients targeting `/api/backtest/*`
   (none found as callers of those paths).
4. Trace each **launch** path to execution function and Gate boundary.
5. Distinguish research eligibility vs production eligibility vs credibility
   unlock (see below).

This inventory pass does **not** run real backtests, delete/410 routes, or
change Gate behavior.

## Research Eligibility vs Credibility Unlock

| Concept | Meaning | Does NOT mean |
|---------|---------|----------------|
| `eligible_for_research_backtest=true` | Research-only checker path may classify a universe snapshot as usable for **explicit research-only** analysis | Credibility unlock, production approval, mining/optimization rights |
| `eligible_for_production_backtest` | Currently **false** under blocked Gate | — |
| Formal Gate (`evaluate_formal_gate`) | Runtime enforcement for **restricted scopes only** | Same as research eligibility helper |
| UI `/api/gate/capabilities` | Read-only pre-hint for buttons | Final enforcement (POST/WS remain authoritative for restricted scopes) |

**Rule:** `eligible_for_research_backtest=true` must never be read as
`gate_unlock` or production permission.

## Formal Gate Scopes (restricted)

From `scripts/check_backtest_eligibility.py` `FORMAL_GATE_SCOPES`:

- `backtest_run`, `backtest_unified`, `backtest_dual`, `backtest_compare`
- `factor_mine`, `gp_evolve`, `walkforward`, `ga_save`, `gp_register`

Scopes **not** in this set return `allowed=True` from `evaluate_formal_gate`
(by design for unscoped names). That is a **scope-boundary** property of the
evaluator, not proof that every task name is “safe.” Task names outside the set
are **not** automatically REST aliases of `/api/backtest/*`.

## A. Four Standalone Backtest Launch POSTs

| Method | Path | Handler | FE caller | Executes after Gate? | Gate scope | Disposition |
|--------|------|---------|-----------|----------------------|------------|-------------|
| POST | `/api/backtest/run` | `api_backtest_run` | `app.js` → `/api/backtest/run` | `run_trading` / `run_t_trading` | `backtest_run` | **active_primary** + **keep_gate_blocked** |
| POST | `/api/backtest/unified` | `api_backtest_unified` | `app.js` → `/api/backtest/unified` | `core.backtest.run_backtest` | `backtest_unified` | **active_primary** + **keep_gate_blocked** |
| POST | `/api/backtest/dual` | `api_backtest_dual` | `app.js` → `/api/backtest/dual` | two `run_backtest` calls | `backtest_dual` | **active_primary** + **keep_gate_blocked** |
| POST | `/api/backtest/compare` | `api_backtest_compare` | `app.js` → `/api/backtest/compare` | `run_trading` / `run_t_trading` | `backtest_compare` | **active_primary** + **keep_gate_blocked** |

### Execution chain (launch POSTs only)

```
HTTP POST /api/backtest/{run|unified|dual|compare}
  → light body validation
  → _formal_gate_response("<scope>")
       → evaluate_formal_gate(scope)
       → if not allowed: HTTP 409 blocked JSON (engine not called)
  → only if allowed: run_trading / run_t_trading / run_backtest
```

Under current Gate (`BACKTEST_CREDIBILITY_BLOCKED` + all permission flags false),
`evaluate_formal_gate` returns `allowed=false` for these four scopes.

## B. Result / Status-Only GETs

| Method | Path | Role | Recompute? | Gate | Disposition |
|--------|------|------|------------|------|-------------|
| GET | `/api/daily_backtest/{code}` | Read latest `*_daily_backtest.csv` for a fund code | **No** — file read only | none | **result/status_only** |
| GET | `/api/gate/capabilities` | UI pre-hint map (includes four backtest scopes) | No tasks/subprocesses | read-only; fail-closed on checker error | **result/status_only** |
| GET | `/api/tasks` | Task list | No | none | **result/status_only** |
| GET | `/api/task/{task_id}` | Task status | No | none | **result/status_only** |

## C. Task / WebSocket Launch Entries (not REST duals of `/api/backtest/*`)

| Surface | Path / transport | Role | Gate | Notes |
|---------|------------------|------|------|-------|
| POST | `/api/task/start/{task_name}` | Start registered subprocess task | `start_task` → `_evaluate_task_gate(task_name)` → `evaluate_formal_gate` | Restricted **task names** blocked; unscoped names allowed by evaluator |
| WS | `/ws/task` | Start/subscribe task progress (FE primary task transport) | same `start_task` Gate | Same scope rules as REST task start |
| Task name | `walkforward` | WF research script | **restricted** (`walkforward` ∈ `FORMAL_GATE_SCOPES`) | Related research; not a standalone backtest REST path |
| Task names | `factor_mine`, `gp_evolve` | Mining / evolution | restricted | Listed so they are not mistaken for `/api/backtest/*` |
| Task names | `ic_test`, `ic_full`, `ic_rolling`, `factor_eval`, `daily_fetch`, `daily_pipeline`, `alphalens`, `register` | Other research tasks | unscoped unless later added | **Internal task names ≠ REST paths** (e.g. task `ic_test` ≠ retired REST `/api/ic_test`) |

## D. Next-Round Scope-Boundary Review: `daily_signal`

| Fact | Current record |
|------|----------------|
| In `FORMAL_GATE_SCOPES`? | **No** → `evaluate_formal_gate("daily_signal")` returns `allowed=True` by unscoped rule |
| Can write `daily_backtest` CSV artifacts? | **Yes** (via `strategies/daily_strategy.py` task script) |
| Classified this pass as backtest launch REST? | **No** |
| Classified this pass as Gate bypass of the four `/api/backtest/*` POSTs? | **No** |
| Classified this pass as “safe”? | **No — not assessed as security clearance** |
| Behavior change this pass? | **None** |

**Next-round work (not authorized here):** dedicated scope-boundary review of
whether `daily_signal` (and related unscoped tasks that write backtest-like
artifacts) should enter `FORMAL_GATE_SCOPES` or another explicit policy. That
review must not be confused with the four launch-POST fail-closed audit below.

## Fail-Closed Audit (scoped claim)

### Launch paths checked

| Entry | Gate before engine? | Current blocked? | Engine callable while blocked? |
|-------|---------------------|------------------|--------------------------------|
| POST `/api/backtest/run` | Yes (`backtest_run`) | Yes | **No** (409; spies = 0) |
| POST `/api/backtest/unified` | Yes (`backtest_unified`) | Yes | **No** |
| POST `/api/backtest/dual` | Yes (`backtest_dual`) | Yes | **No** |
| POST `/api/backtest/compare` | Yes (`backtest_compare`) | Yes | **No** |
| POST `/api/task/start/walkforward` (restricted task) | Yes via `start_task` | Yes under blocked Gate | **No** subprocess when blocked |
| WS start `walkforward` / `factor_mine` (restricted) | Yes | Yes | **No** when blocked |

### Alias / dual search (standalone backtest REST)

| Candidate | Finding |
|-----------|---------|
| Second REST path for same engines | **None** besides the four POST routes above |
| FE dynamic URLs to other backtest launch paths | FE uses literal `/api/backtest/{run,unified,dual,compare}` |
| scripts/tools HTTP clients to `/api/backtest/*` | **None** found |
| Task name confused with REST path | Task names are not `/api/backtest/*` aliases |

### Bypass verdict (limited wording)

**No confirmed Gate bypass** was found for:

1. the four inventory standalone backtest launch POSTs
   (`/api/backtest/run|unified|dual|compare`), and
2. the **currently restricted** task/WS scopes that appear in
   `FORMAL_GATE_SCOPES` and were traced in this audit (`walkforward`,
   `factor_mine`, and the four backtest scopes when used as Gate scopes).

This verdict **does not** claim that the entire task system has no Gate boundary
gaps. Unscoped task names (including `daily_signal`) remain a **separate**
scope-boundary topic for the next review.

No minimal fail-closed production-code change was required for the four launch
POSTs in this pass.

## Disposition Summary

| Disposition | Surfaces |
|-------------|----------|
| `active_primary` + `keep_gate_blocked` | POST `/api/backtest/run`, `/unified`, `/dual`, `/compare` |
| `result/status_only` | GET `/api/daily_backtest/{code}`, `/api/gate/capabilities`, `/api/tasks`, `/api/task/{id}` |
| Next-round scope-boundary review | Task `daily_signal` (unscoped; can write daily_backtest CSV; not cleared) |
| `internal_non_http` | `core.backtest.run_backtest`, `core.trading.engine.run_trading` |
| `retire_candidate` / `migrate_candidate` | **None** for standalone backtest REST this pass |

## Explicit Non-Actions

- No real backtest / mining / optimization run.
- No Gate unlock.
- No delete/410 of backtest routes.
- No change to legacy IC 410 tombstones.
- No behavior change to `daily_signal` or other unscoped tasks.
- Push/deploy remain separate authorizations.

## Next Recommended Step

1. Separate **push** authorization for this inventory commit (if committed).
2. Separate authorization for **scope-boundary review of `daily_signal`**
   (and optionally other unscoped artifact-producing tasks).
