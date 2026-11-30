# Task System Formal Gate Scope Inventory

Last updated: 2026-08-18

Status: `task_system_formal_gate_scope_closure_complete` (local commit intended;
not pushed/deployed; **TASK_REGISTRY gate closure only**)

Baseline tip: `e5401694a07e1ea335ca766f213d1df915d70d3b`
(`fix(api): gate daily signal and pipeline tasks`)

Gate: `BACKTEST_CREDIBILITY_BLOCKED` (mining/optimization/shadow/production/unlock all false)

## Universe

**Primary universe:** `api/tasks.py` `TASK_REGISTRY` (13 names).

**Shared launch spine:**

```
REST POST /api/task/start/{task_name}
WS   /ws/task {action:start, task, args}
  → start_task(task_name)
  → _evaluate_task_gate → evaluate_formal_gate(task_name)
  → if blocked: TaskBlockedError (no UUID, no thread, no Popen)
  → else: subprocess.Popen([python, script, ...])
```

**Dedicated task wrappers (also call `start_task`):**

| Wrapper | Task | Gate handling after this pass |
|---------|------|-------------------------------|
| `POST /api/daily_fetch/start` | `daily_fetch` or `daily_pipeline` | `TaskBlockedError` → 409 for **both** names under blocked Gate |
| `POST /api/ic/test` | `ic_test` | `TaskBlockedError` → 409 |

**Non-registry formal scopes** (API in-process, not TASK_REGISTRY):
`ga_save`, `gp_register`, `backtest_run`, `backtest_unified`, `backtest_dual`,
`backtest_compare` — already call `_formal_gate_response` before engines.

**Direct CLI** of the same scripts is **trusted-operator** and is **not** HTTP Gate.

## Scope sets (post minimal fix in worktree)

| Set | Location | Contents |
|-----|----------|----------|
| `FORMAL_GATE_SCOPES` | `scripts/check_backtest_eligibility.py` | factor_mine, gp_evolve, walkforward, ga_save, gp_register, backtest_compare, backtest_run, backtest_unified, backtest_dual, daily_signal, daily_pipeline, **daily_fetch**, **ic_full, ic_rolling, alphalens, ic_test, factor_eval, register**, **industry_daily** |
| `GATE_CAPABILITY_SCOPES` | `api/server.py` | UI pre-hint subset: prior list + same six new task scopes (**not** ga_save) + industry_daily |
| FE `GATE_SCOPES` / `SCOPE_BUTTONS` | `api/static/app.js` | aligned with capabilities; IC buttons now mapped; `btnIndustryDaily` → industry_daily |

### Known intentional asymmetries

| Item | Note |
|------|------|
| `ga_save` | In `FORMAL_GATE_SCOPES` + API gate; **absent** from capability/FE lists (API still fail-closed; UI pre-hint gap only) |
| In-process IC/factor REST | Not task names; listed under residual High (next independent mainline) |
| TASK_REGISTRY | **All 13 names** now in `FORMAL_GATE_SCOPES` for HTTP/task launch |

## Classification table (TASK_REGISTRY)

| task_name | script | REST start | WS | Other wrapper | Nested/subprocess | Primary outputs | Classification | In FORMAL_GATE_SCOPES |
|-----------|--------|------------|----|---------------|-------------------|-----------------|----------------|------------------------|
| daily_signal | strategies/daily_strategy.py | `/api/task/start/daily_signal` | yes | — | historical `run_backtest` + signal CSVs | `results/*_daily_backtest.csv`, suggestions | **mixed** (signal+backtest) | **yes** (prior) |
| daily_pipeline | scripts/daily_pipeline.py | `/api/task/start/daily_pipeline` | yes | daily_fetch/start `run_signal=true` | nests daily_strategy via Popen | fetch logs + nested backtest CSVs | **mixed** | **yes** (prior) |
| industry_daily | scripts/industry_report_daily.py | `/api/task/start/industry_daily` | yes | — | — | 行业研报采集 + L2/L3 热力写 `data/` 与 `results/` | **mixed** (ops + factor mining) | **yes (this pass)** |
| daily_fetch | scripts/daily_fetch.py | `/api/task/start/daily_fetch` | yes | daily_fetch/start `run_signal=false` | `core.daily_fetch` steps: news/policy/report/market; default profile includes **policy/report_mine/market_mine** | fetch_runs, factor daily snapshots | **mixed** (ops + nested factor mining); disposition **`keep_gate_blocked`** (conservative temporary whole-task fail-closed) | **yes (this pass)** |
| factor_mine | scripts/ga_factor_combine.py | task start | yes | FE ga mode | GA search, writes factor JSON | data/factor GA outputs | **factor_mining** | **yes** |
| gp_evolve | scripts/gp_factor_evolve.py | task start | yes | FE ga mode gp | GP evolution, writes JSON | data/factor GP outputs | **factor_mining** | **yes** |
| walkforward | scripts/factor_walkforward.py | task start | yes | FE wf | multi-period research WF metrics | data/factor walkforward JSON | **research_backtest** | **yes** |
| ic_full | scripts/ic_suite.py full | task start | yes | FE icRunBtn | multi-library historical IC | data/factor/ic/ic_full_*.json | **factor_mining** (IC research) | **yes (this pass)** |
| ic_rolling | scripts/ic_suite.py rolling | task start | yes | FE rollingRunBtn | rolling IC windows | data/factor/ic/ic_rolling_* | **factor_mining** | **yes (this pass)** |
| alphalens | scripts/ic_alphalens_all.py | task start | yes | FE completion hooks | multi-lib IC | data/factor/ic/ic_alphalens_all_*.json | **factor_mining** | **yes (this pass)** |
| ic_test | scripts/ic_test.py | task start | yes | **POST /api/ic/test** | IC significance series | data/factor/ic/ic_test_status.json | **factor_mining** | **yes (this pass)** |
| factor_eval | scripts/factor_eval.py | task start | yes | FE evalRunBtn | multi-period IC + **quantile / long-short returns** | data/factor/ic/factor_eval_status.json | **mixed** (eval + research_backtest-like quantile PnL) | **yes (this pass)** |
| register | scripts/_register_factors.py | task start | yes | FE done→loadFactors | reads IC JSON → writes registry | data/factor/registered_factors.json | **mixed** (research promotion into backtest/opt inputs) | **yes (this pass)** |

## Execution chains (high-impact unscoped → now gated)

### ic_full / ic_rolling / alphalens / ic_test / factor_eval / register

```
REST/WS task start (or POST /api/ic/test for ic_test)
  → start_task(name)
  → evaluate_formal_gate(name)  # restricted
  → blocked under BACKTEST_CREDIBILITY_BLOCKED:
       HTTP 409 / WS blocked; subprocess=0; task record=0; write=0
  → if allowed: Popen(script) → historical IC/quantile writes under data/factor/
```

### Already gated (prior)

- factor_mine, gp_evolve, walkforward
- daily_signal, daily_pipeline
- industry_daily (this pass)
- Non-registry: backtest_* POST, ga_save, gp_register

## Residual gaps (severity ranked; not all fixed this pass)

| Sev | Item | Evidence | Why not bulk-fixed |
|-----|------|----------|--------------------|
| **Med (follow-up)** | Restore pure operational fetch after profile split | Default profile still nests mine steps; whole `daily_fetch` is now fail-closed as temporary measure | Future: split pure-fetch profile/task with evidence, then consider un-gating that subtask only |
| **High** | In-process REST: `/api/gp_ic_test`, `/api/batch_ic_significance`, `/api/ic/full_eval` (+ multi_period/quantile/group), `/api/factor/combine` | server handlers compute IC/combine without `evaluate_formal_gate` | Outside TASK_REGISTRY spine; inventory records only — no Gate architecture refactor this pass |
| **High** | `/api/factor_cache/build` (+ build_missing) | background thread builds/saves factor panels for mining | Same: non-registry; record only |
| **Med** | `ga_save` missing from capability/FE lists | API gated; UI may not pre-disable | Pre-hint only; not launch bypass |
| **Low** | Task names vs retired REST `/api/ic_test` 410 | Different path; live path is `/api/ic/test` | Documented; no change |

## Operational-only / not mis-blocked

| Path | Evidence unscoped remains correct? |
|------|------------------------------------|
| `daily_fetch` API launch under current Gate | **blocked** (conservative; whole task fail-closed until pure-fetch split) |
| Read-only GETs (`/api/daily_signals`, daily_backtest CSV read, IC result GETs) | No subprocess launch; not in registry start path |
| Direct CLI of any script | Trusted operator; intentionally not HTTP Gate |

## Minimal production change (this pass)

1. `FORMAL_GATE_SCOPES` += `ic_full`, `ic_rolling`, `alphalens`, `ic_test`, `factor_eval`, `register`, **`daily_fetch`**
2. `GATE_CAPABILITY_SCOPES` + FE `GATE_SCOPES`/`SCOPE_BUTTONS` aligned (incl. `dailyFetchRunBtn` → `daily_fetch`)
3. `POST /api/ic/test` catches `TaskBlockedError` → formal 409
4. `POST /api/daily_fetch/start` already catches `TaskBlockedError` for both `daily_fetch` and `daily_pipeline`
5. Contract tests: full TASK_REGISTRY ⊆ FORMAL_GATE_SCOPES; four daily_fetch launch faces blocked; ic/test wrapper

### daily_fetch disposition (explicit)

- Classification: **mixed** (operational fetch + nested factor mining in default profile).
- Gate disposition: **`keep_gate_blocked`** under current credibility Gate.
- This is a **conservative temporary measure**: the whole API-reachable task is fail-closed
  rather than claiming an unproven operational-only subset.
- **Future (not this pass):** split a pure-fetch profile/task with data-flow evidence that
  excludes policy/report_mine/market_mine; only that subtask may later be considered for
  unscoped operational use. Profile split is **not** implemented here; no algorithm change.
- Conclusion scope: **TASK_REGISTRY closure** only — not whole-API Gate closure.

## 2026-08-18 follow-up pass: industry_daily

`industry_daily` (`scripts/industry_report_daily.py`) was already in
`TASK_REGISTRY` (行业研报每日增量采集 + L2/L3 热力重算) but absent from
`FORMAL_GATE_SCOPES` — HTTP/WS task launch bypassed the formal Gate. This pass:

1. `FORMAL_GATE_SCOPES` += `industry_daily` (TASK_REGISTRY now fully gated, 13/13)
2. `GATE_CAPABILITY_SCOPES` + FE `GATE_SCOPES`/`SCOPE_BUTTONS` aligned
   (`btnIndustryDaily` → `industry_daily`) for UI pre-hint consistency
3. Contract test universe updated to 13 names; REST/WS blocked side-effect
   coverage now parametrized over `industry_daily` too

Classification: **mixed** (industry research report collection + L2/L3 heatmap
recompute writing `data/` and `results/`); Gate disposition **keep_gate_blocked**
under current credibility Gate, consistent with `daily_fetch`. No Gate unlock;
no algorithm change; no commit/push/deploy.

## Explicit non-actions

- No real task/subprocess execution in this inventory
- No Gate unlock; no algorithm change; no results rewrite
- No commit/push/deploy claimed from this document alone
- Prior daily_signal / daily_pipeline classification unchanged
- Pre-existing dirty scripts/tools/data/results untouched

## Verification intent

Monkeypatch Popen/task gate; assert blocked starts create no process and no task record;
registry contract lists confirmed high-impact names inside `FORMAL_GATE_SCOPES`.
