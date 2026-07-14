# Standalone IC / Backtest Legacy Route Inventory

Last updated: 2026-07-15

Status: `legacy_ic_backtest_dead_impl_removal_complete` — 410 tombstones
retained; unbound retired implementations removed at code level. Other route
dispositions remain confirmed. This document does **not** unlock the formal
Gate, approve adjusted NAV sources, authorize real backtests, factor mining,
optimization, shadow mode, or production trading. Push/deploy are separate.

## Scope

Inventory covers FastAPI routes in `api/server.py` related to IC evaluation and
backtest surfaces, compared against `api/static/app.js` and `api/index.html`
usage as of HEAD `6b4710c` plus current worktree frontend.

Method:

1. Enumerate `@app.get/post/websocket` routes from `api/server.py`.
2. Mark frontend usage from string references in `api/static/app.js` /
   `api/index.html`.
3. Classify each IC/backtest route as canonical, secondary dual path, or
   retire-candidate.
4. Record disposition without deleting routes in this pass.

## Formal Gate (unchanged)

- `gate_status=BACKTEST_CREDIBILITY_BLOCKED`
- `factor_mining_allowed=false`
- `optimization_allowed=false`
- `shadow_allowed=false`
- `production_allowed=false`
- `gate_unlock=false`

All routes below remain research-only. Backtest POST routes stay fail-closed
through `_formal_gate_response` / task gate evaluation.

## Canonical Keep (frontend primary)

| Method | Path | Role | Disposition |
|--------|------|------|-------------|
| GET | `/api/ic` | IC summary table for IC tab (`source=all` only; legacy tsfresh disabled) | keep |
| POST | `/api/ic/test` | Start factor-library IC significance task | keep |
| GET | `/api/ic/test_results` | Load IC significance results | keep |
| GET | `/api/ic/factors` | Factor list for IC tooling | keep |
| GET | `/api/ic/detail` | Single-factor detail | keep |
| GET | `/api/ic/eval_results` | Load factor-eval task results | keep |
| GET | `/api/ic_rolling` | Rolling IC standalone tab | keep |
| GET | `/api/walkforward` | Walk-forward standalone tab | keep |
| POST | `/api/gp_ic_test` | GP expression IC significance (FE uses) | keep |
| POST | `/api/batch_ic_significance` | Batch significance helper (FE uses) | keep |
| POST | `/api/backtest/compare` | Research strategy compare UI (gate-blocked) | keep; gate-blocked |
| POST | `/api/backtest/run` | Research backtest UI (gate-blocked) | keep; gate-blocked |
| POST | `/api/backtest/unified` | Unified research backtest UI (gate-blocked) | keep; gate-blocked |
| POST | `/api/backtest/dual` | Dual research backtest UI (gate-blocked) | keep; gate-blocked |
| WS | `/ws/task` | Primary task transport for IC/WF/eval/backtest tasks | keep |

## Legacy / Secondary Dual Paths

| Method | Path | Frontend | Successor / dual | Disposition |
|--------|------|----------|------------------|-------------|
| POST | `/api/ic_test` | orphan | Successor (confirmed): `POST /api/ic/test` + `GET /api/ic/test_results`. | **retired_gone (HTTP 410 tombstone)** — old impl removed |
| GET | `/api/ga_ic_test` | orphan | Successor (confirmed): `POST /api/gp_ic_test`. | **retired_gone (HTTP 410 tombstone)** — old impl removed |
| POST | `/api/ic/multi_period` | orphan | FE factor-eval tab uses WS `factor_eval` + `/api/ic/eval_results` | **keep_secondary** debug dual; mark legacy dual; do not expose new FE control |
| POST | `/api/ic/quantile` | orphan | same as above | **keep_secondary** |
| POST | `/api/ic/group` | orphan | same as above | **keep_secondary** |
| POST | `/api/ic/full_eval` | orphan | same as above | **keep_secondary** |

## Related Non-IC Orphans (out of primary residual, noted only)

These are not IC/backtest residual work, listed so they are not mistaken for
blocking the residual:

- `/api/factor_cache/factors`, `/api/cache/status`, `/api/factor_cache/uncached`,
  `/api/factor_cache/build_missing` — diagnostic cache helpers.
- `/api/policy/sector_trend`, `/api/policy/heatmap`,
  `/api/policy/report_sentiment`, `/api/policy/events` — superseded by
  `/api/policy/batch` for primary UI.
- `/api/tasks`, `/api/task/{task_id}`, `/api/task/start/{task_name}` — REST dual
  of `/ws/task`.
- `/test_e2e.html` — local E2E harness page.

## Name Collision Note

`api/server.py` historically defined two handlers named `api_ic_test`:

1. `POST /api/ic_test` — raw series significance.
2. `POST /api/ic/test` — start library IC task.

FastAPI kept both route objects, but the duplicate Python name was confusing
and unsafe for direct imports/tests. This pass renames the legacy handler to
`api_ic_test_raw_series`.

## Decisions Locked By This Inventory

1. Owner-authorized **HTTP 410 tombstones** for `POST /api/ic_test` and
   `GET /api/ga_ic_test` retained. Unbound `_retired_impl_*` calculation bodies
   **removed** after zero-caller audit (Git remains rollback). Silent-window was
   waived earlier by owner attestation. Push/deploy remain separate.
2. Do **not** add new frontend controls for secondary dual REST IC eval routes.
3. Canonical FE path for factor evaluation remains: WS `factor_eval` +
   `GET /api/ic/eval_results`.
4. Canonical FE path for IC significance remains: `POST /api/ic/test` +
   `GET /api/ic/test_results` (+ optional WS progress).
5. Backtest POST routes remain present for research UI but stay fail-closed
   under `BACKTEST_CREDIBILITY_BLOCKED`; presence is not credibility approval.
6. Response metadata on marked legacy/secondary routes must include:
   - `legacy_route=true`
   - `legacy_route_path`
   - `legacy_successor`
   - `legacy_disposition` (`retired_gone` for 410 routes, or `keep_secondary`)
   - `research_only=true`
   - `production_allowed=false`
7. No data fetch, real backtest run, factor mining, optimization, shadow, or
   production write is authorized by this inventory.

## Implementation Applied With This Document

- Docs: this inventory (dead-impl removal status).
- Code:
  - 410 **tombstones** retained on `POST /api/ic_test` and `GET /api/ga_ic_test`
    with stable JSON: `error`, `legacy_route`, `legacy_successor`,
    `legacy_disposition=retired_gone`.
  - `_retired_impl_api_ic_test_raw_series` and `_retired_impl_api_ga_ic_test`
    **deleted** after reference audit found zero callers.
  - No exclusive dead helpers/imports found beyond those two functions; shared
    symbols (`_error`, `_read_json`, `DATA`, `batch_test_factors` elsewhere)
    retained.
  - `legacy_route_call` logs unchanged (`disposition=retired_gone`).
  - keep_secondary + successors unchanged.
- Tests: 410 contracts + static assert retired impl names absent.
- Memory mainline: `legacy_ic_backtest_dead_impl_removal_complete`.

## Owner Attestation (2026-07-15)

- Personal/local project only; no external API users.
- Owner accepts residual unknown-caller risk.
- Proposed 14-day silent-window policy waived for this retirement only.
- Code-level retirement complete once dead unbound implementations are removed
  (this pass); commit/push still separate.

## Next Authorized Steps (not auto-run)

1. Separate **push** authorization (then optional deploy).
2. Optional later: REST task center panel for `/api/tasks*` (separate mainline).
3. Gate unlock still requires approved adjusted NAV source evidence; unchanged.
