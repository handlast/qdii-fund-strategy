# Non-Registry Quant REST Gate Inventory

Last updated: 2026-07-15

Status: `non_registry_quant_rest_gate_scope_inventory_complete`
(tip `d65ca7d` **pushed** to origin/master; **not deployed**; **not** whole-API
Gate closure)

Pushed tip: `d65ca7d2ab855a5f3b3b2d1400ee337819a8e9ef`
(`fix(api): gate non-registry factor operations`)

Parent tip: `d9beddaa1b72d64bb3b592eee750d7848795c330`
(`fix(api): close formal gate gaps in task registry`)

Gate: `BACKTEST_CREDIBILITY_BLOCKED`

**Conclusion scope:** non-registry in-process quant REST classification + minimal
fixes. Scheduler accepted this limited scope on `d65ca7d`. **Not** whole-API
Gate closure. **Not** deployment. TASK_REGISTRY 12/12 remains fail-closed from
prior tip.

`eligible_for_research_backtest=true` is **not** a mining/optimization/production
unlock.

## Universe

POST routes that bypass `TASK_REGISTRY` / `start_task` and run quant work
in-process (or already use `_formal_gate_response` outside the registry).

Also scanned: other mutating POSTs (`policy/backfill_today`). Read-only GETs
are out of launch-gate scope unless they write.

## Classification table

| Method path | Handler | FE/caller | Compute chain | Persist? | Consumers | Prior Gate | Disposition |
|-------------|---------|-----------|---------------|----------|-----------|------------|-------------|
| POST `/api/ga_save` | `api_ga_save` | FE auto after GA/GP stream | none (client payload) | **yes** `data/factor/ic/{ga_combine\|gp_evolve}_*.json` | GA result reload | `ga_save` formal | **keep_gate_blocked** (API already; capability/FE aligned this pass) |
| POST `/api/gp_register` | `api_gp_register` | FE GP register | GP factor array + IC | **yes** npy + cache index + `gp_factors.json` | factor registry / mining | `gp_register` formal | **keep_gate_blocked** (unchanged) |
| POST `/api/factor/combine` | `api_factor_combine` | FE combine UI | panel IC + equal/IC/**cvxpy** weights + combo IC / ann_ret / max_dd | **no** (JSON only; `research_only`) | UI display | unscoped | **keep_gate_blocked** → scope `factor_combine` (this pass) |
| POST `/api/policy/backfill_today` | `api_policy_backfill_today` | optional FE/tools | `news_fetch` + **`policy_mine`** in executor | **yes** `data/factor/daily/{date}.json` | daily factors / fetch | unscoped | **keep_gate_blocked** → scope `policy_backfill` (this pass) |
| POST `/api/gp_ic_test` | `api_gp_ic_test` | FE GP IC | load NAV → expression IC series → significance | **no** | UI diagnostics | unscoped | **research_only_allowed** |
| POST `/api/batch_ic_significance` | `api_batch_ic_significance` | FE batch IC | cache or live panels → IC series → batch tests + WF stats | **no** (`research_only`) | UI diagnostics | unscoped | **research_only_allowed** |
| POST `/api/ic/multi_period` | `api_ic_multi_period` | dual / debug | multi-period panel IC | **no**; disposition `keep_secondary` | dual of WS `factor_eval` | unscoped | **research_only_allowed** (keep_secondary retained) |
| POST `/api/ic/quantile` | `api_ic_quantile` | dual / debug | quantile / long-short returns | **no**; `keep_secondary` | dual of `factor_eval` | unscoped | **research_only_allowed** (keep_secondary retained) |
| POST `/api/ic/group` | `api_ic_group` | dual / debug | group IC by fund type | **no**; `keep_secondary` | dual of `factor_eval` | unscoped | **research_only_allowed** (keep_secondary retained) |
| POST `/api/ic/full_eval` | `api_ic_full_eval` | dual / debug | multi-period + quantile + group | **no**; `keep_secondary` | dual of `factor_eval` | unscoped | **research_only_allowed** (keep_secondary retained) |
| POST `/api/factor_cache/build` | `api_factor_cache_build` | FE cache build | `cache.build` thread | **yes** factor panel cache files | IC/combine/register inputs | unscoped | **operational_only_allowed** (reproducible panels; no strategy select/publish) |
| POST `/api/factor_cache/build_missing` | `api_factor_cache_build_missing` | FE/tools | incremental `cache.build` + `save` | **yes** cache | same | unscoped | **operational_only_allowed** |
| POST `/api/factor_cache/clear` | `api_factor_cache_clear` | tools | `cache.clear` | **yes** (delete cache) | ops | unscoped | **operational_only_allowed** (destructive ops; not strategy) |
| POST `/api/ic/test` | `api_ic_test` | FE IC test | `start_task("ic_test")` | via task | — | registry scope `ic_test` | **keep_gate_blocked** (TASK_REGISTRY; prior) |
| POST `/api/backtest/*` | various | FE | engines | results | UI | formal scopes | **keep_gate_blocked** (prior inventory) |
| POST `/api/ic_test` (legacy) | 410 | none | none | no | — | n/a | retired 410 (unchanged) |

## Decision evidence

### research_only_allowed

- **gp_ic_test / batch_ic_significance / ic/* eval duals**: handlers return JSON only;
  no `write_text` / registry / cache mutation in request path; do not start
  subprocess tasks; do not auto-register or promote factors.
- **keep_secondary** on ic/* duals retained: primary gated path is WS task
  `factor_eval`; REST duals stay research diagnostics without persistence.
- New evidence was **not** sufficient to reclassify duals as keep_gate_blocked
  solely because quantile computes long-short returns: no artifact write, no
  pipeline promotion.

### operational_only_allowed

- **factor_cache/build***: builds reproducible factor panels for research compute;
  does not choose strategy parameters, optimize portfolios, register factors, or
  publish production configs. Persistence is cache machinery only.
- **factor_cache/clear**: operational maintenance of the same cache.

### keep_gate_blocked (this pass)

- **factor_combine**: named high-impact combine + **cvxpy/IC weight optimization**
  producing portfolio-like metrics (combo IC, ann_ret, max_dd). Gate before
  cache/NAV/IC compute.
- **policy_backfill**: nests **policy_mine** and writes daily factor JSON — factor
  mining persistence, not pure fetch.
- **ga_save / gp_register**: already formal-gated; this pass only aligns
  capability/FE for `ga_save`.

## Minimal production change

1. `FORMAL_GATE_SCOPES` += `factor_combine`, `policy_backfill`
2. `POST /api/factor/combine` → `_formal_gate_response("factor_combine")` before cache/IC
3. `POST /api/policy/backfill_today` → `_formal_gate_response("policy_backfill")` before mine
4. `GATE_CAPABILITY_SCOPES` += `ga_save`, `factor_combine`, `policy_backfill`
5. FE `GATE_SCOPES` same; FE skips auto `ga_save` when capability blocked

## Residuals (not closed this pass)

- Research duals remain callable under blocked Gate (by design research_only).
- Cache build remains callable under blocked Gate (operational_only) — operators
  can still materialize panels; mining/register/combine/backtest stay blocked.
- No claim that entire API surface is fail-closed.

## Explicit non-actions

- No real IC/combine/cache/mine/backtest execution in this inventory
- No algorithm change; no Gate unlock; no results rewrite
- No commit/push/deploy claimed from this document alone
