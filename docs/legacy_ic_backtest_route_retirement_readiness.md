# Legacy IC/Backtest Route Retirement Readiness

Last updated: 2026-07-15

Mainline: `legacy_ic_backtest_dead_impl_removal_complete`

## Verdict

**`410 retirement implemented`** under owner attestation (silent-window waived).

Former candidates now return HTTP 410:

- `POST /api/ic_test`
- `GET /api/ga_ic_test`

Prior label before owner waiver was `EVIDENCE_UNAVAILABLE` / `NOT_READY` (no
deploy proof / no attributable access logs for tip `dbe451c` / telemetry tip).
Owner later attested personal-local use, no external API users, acceptance of
unknown-caller risk, and **waived** the proposed 14-day silent window for this
retirement only.

Gate remains fail-closed: `BACKTEST_CREDIBILITY_BLOCKED`. This document does not
unlock any formal gate flag. Push/deploy remain separate decisions.

## Baseline Checkpoint

| Item | Value |
|------|--------|
| Parent baseline before 410 | `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174` |
| Inventory tip | `dbe451c756a50028763cf73b4d91ac17ea6716fc` |
| Inventory commit message | `chore(api): inventory legacy IC backtest routes` |
| Telemetry tip | `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174` |
| Candidate routes | `POST /api/ic_test`, `GET /api/ga_ic_test` |
| Successors | `POST /api/ic/test` + `GET /api/ic/test_results`; `POST /api/gp_ic_test` |
| Gate | `BACKTEST_CREDIBILITY_BLOCKED` |

## Method

1. Read inventory, memory, handlers, and focused tests.
2. Full-repo string scan for route paths and handler names (excluding
   `.git`, bulk `data/**` / `results/**` binary churn where scanned).
3. Inspect local launch scripts and search for deploy/proxy/monitor configs.
4. Inspect API logging: middleware, access logs, log files under `logs/`.
5. Check for running local server processes (none observed at assessment time).
6. Record auditable retirement criteria and residual blockers.

## Repo Callers (complete for tracked source)

### `POST /api/ic_test`

| Location | Role |
|----------|------|
| `api/server.py` `@app.post("/api/ic_test")` / `api_ic_test_retired_gone` | HTTP 410 + invoke log (`retired_gone`) |
| `docs/legacy_ic_backtest_route_inventory.md` | Inventory / disposition |
| `docs/project_memory.md` | Memory references |
| `docs/legacy_ic_backtest_route_retirement_readiness.md` | This readiness doc |
| `tests/test_legacy_ic_backtest_routes.py` | Source contracts |

**Not found as HTTP client:**

- `api/static/app.js` (uses `POST /api/ic/test` for the IC significance **task**)
- `api/index.html`
- `tools/**`, `scripts/**` HTTP clients
- reverse-proxy / nginx / docker / k8s manifests (none present)
- schedulers / cron / CI workflow files for these paths (none found)

Note: task name `ic_test` in `api/tasks.py` and UI status keys named `ic_test`
refer to the **task** started by `POST /api/ic/test`, not the legacy REST path
`/api/ic_test`.

### `GET /api/ga_ic_test`

| Location | Role |
|----------|------|
| `api/server.py` `@app.get("/api/ga_ic_test")` / `api_ga_ic_test` | HTTP 410 + invoke log (`retired_gone`) |
| docs / tests / memory | Documentation and contracts only |

**Not found as HTTP client** in frontend, tools, scripts, or deploy configs.
Frontend GP path uses `POST /api/gp_ic_test`.

### Dynamic / generic clients

- No repository client that builds `/api/ic_test` or `/api/ga_ic_test` via
  concatenation was found.
- Generic task transport is `/ws/task` and `/api/task/*`, which do not map to
  these two REST paths.

**Repo scan conclusion:** zero in-repo production callers. External or
out-of-repo callers remain **unknown**.

## Deployment Status of `dbe451c`

| Question | Finding |
|----------|---------|
| Is tip on GitHub `origin/master`? | Yes (local `origin/master` and prior push verification). |
| Does Git push equal deploy? | **No.** |
| Deploy manifests in repo? | **None** (no Docker/K8s/nginx/CI deploy pipeline for the API). |
| Local launch only? | `start.ps1` / `start.bat` start `uvicorn api.server:app` on **localhost:8905** (docstring also mentions 8900). Research UI only. |
| Evidence process was running with `dbe451c`? | **No.** No `uvicorn`/`python` API process observed during assessment. |
| Deploy timestamp for silent-window clock? | **Unavailable.** |

**Deployment conclusion:** `dbe451c` is a **source tip**, not a proven runtime
deploy. Silent window **has not started** and **cannot be verified**.

## Existing Traffic / Log Evidence

| Source | Result |
|--------|--------|
| FastAPI access middleware | **Absent** (only `GZipMiddleware`) |
| Structured per-route access log before this pass | **Absent** |
| `logs/` directory | Dev handoff markdown / progress JSON only; **not** HTTP access logs |
| Exception logs (`log.exception("ic_test failed")` etc.) | Only fire on errors; cannot prove zero traffic |
| External prod monitoring | **Not authorized / not available** in this workspace |

**Traffic conclusion:** no credible pre-existing call counts for either route.

## Instrumentation Added This Pass (not a silent window)

Because existing logs cannot attribute traffic to the two candidates, a
**minimal** structured invoke log was added on both handlers:

- logger: `api` (`logging.getLogger("api")`)
- stable event name: `legacy_route_call` with `event=invoke`
- fields only: `route`, `method`, `disposition`, `research_only=true`
- **one log event per real handler entry**; no process-local counters and no
  in-memory aggregate treated as authority (log platform aggregates events)
- **never** logs body, tokens, cookies, headers, query values, or user ids
- no new dependencies
- successor routes and business responses unchanged

This instrumentation only helps **after** it is deployed and operators capture
logger output. Until then, call volume remains unavailable.

## Auditable Retirement Criteria (must all pass)

| # | Criterion | Required evidence | Current |
|---|-----------|-------------------|---------|
| 1 | Observed environment identified | Named host/env + how traffic reaches uvicorn | Missing |
| 2 | Deployed version is inventory+instrumentation tip | Running process git SHA or equivalent = authorized tip | Missing |
| 3 | Silent window start | Timestamp **after** proven deploy of instrumented build | Not started |
| 4 | Silent window length | **Proposed** minimum **14 consecutive calendar days** with continuous log capture (not a pre-existing formal repo policy) | Not started |
| 5 | Silent window end | Start + proposed 14d, no gaps in capture | N/A |
| 6 | Call counts during window | `legacy_route_call` count for each route = **0** for full window | Unavailable |
| 7 | Known callers | Inventory of all known clients; none remaining on candidates | Repo: none; external: unknown |
| 8 | Successor availability | `POST /api/ic/test`, `GET /api/ic/test_results`, `POST /api/gp_ic_test` still present and FE-used | Met in source |
| 9 | Rollback plan | Re-add route handlers from `dbe451c` (or later tip) in a single revert commit; no data migration | Documented below |
| 10 | Separate retirement authorization | Explicit user/orchestrator authorization for delete/410 | **Granted** (owner attestation + silent-window waiver) |
| 11 | Gate unchanged | Still `BACKTEST_CREDIBILITY_BLOCKED`; no production unlock | Met |

### Rollback plan (for a future authorized retirement only)

1. Revert the retirement commit (or restore the two handlers from the pre-delete
   tip).
2. Redeploy the restored binary to the same observed environment.
3. Confirm `POST /api/ic_test` and `GET /api/ga_ic_test` respond again.
4. Do not claim gate unlock as part of rollback.

## Silent Window State

### Proposed retirement silent-window policy (not pre-existing formal policy)

A repository-wide search of inventory, memory protocol, and readiness materials
found **no** prior formal rule mandating a 14-day quiet period. The following is
therefore a **proposed** criterion for this readiness track only, pending later
explicit adoption:

- Observe continuous `legacy_route_call` capture for at least **14 consecutive
  calendar days** after a proven deploy of the instrumented tip.
- Both candidate routes must show **zero** matching invoke events in that
  window.
- Operators may adopt a longer window; shortening requires separate authorization.


| Field | Value |
|-------|--------|
| Status | **WAIVED by owner attestation** (proposed policy only; never formal repo-wide) |
| Start | n/a (waived) |
| End | n/a (waived) |
| Minimum duration | **Proposed** 14 calendar days — waived for this retirement only |
| Call counts | not required under waiver |
| Notes | Prior state was NOT_STARTED / UNVERIFIABLE without deploy proof |

## Minimum Actions To Start A Real Silent Window

1. Deploy an authorized tip that includes both:
   - inventory metadata (`dbe451c` lineage), and
   - `legacy_route_call` invoke logging (this readiness worktree or a later commit).
2. Record deploy evidence: environment name, host, listen port, process start
   time, and running git SHA.
3. Ensure `logging` for logger `api` is captured (stdout file or host log) for
   the whole window; filter on `legacy_route_call`.
4. Mark silent-window start only after steps 1–3 are evidenced.
5. (Superseded for these two routes by owner-authorized 410 with silent-window
   waiver. Keep as historical procedure for any future retire candidates.)

## 410 Implementation Notes

- Public handlers return 410 without executing `batch_test_factors`.
- Stable JSON: `error`, `legacy_route`, `legacy_successor`,
  `legacy_disposition=retired_gone` (successors match inventory).
- No body/query model on public handlers → empty body, invalid JSON, and missing
  fields all get 410 (not 422).
- **410 tombstones retained.** Unbound retired implementations **removed**:
  `_retired_impl_api_ic_test_raw_series`, `_retired_impl_api_ga_ic_test` (zero
  callers in repo audit; Git remains rollback).
- Reference audit: no exclusive helpers/imports only used by those two functions;
  shared `_error` / `_read_json` / `DATA` / other `batch_test_factors` call sites
  kept.
- `legacy_route_call` disposition distinguishes 410 via `retired_gone`.
- Successors / keep_secondary / gate-blocked routes unchanged.
- Dead unbound implementations removed; 410 tombstones retained. Push/deploy
  remain separate authorizations.

## Explicit Non-Actions

- No successor / keep_secondary behavior change.
- No gate unlock.
- No real backtest, factor mining, or optimization.
- No push/deploy unless separately authorized later.

## Summary Table

| Route | Repo HTTP callers | HTTP | Disposition | Successor |
|-------|-------------------|------|-------------|-----------|
| `POST /api/ic_test` | none | 410 | `retired_gone` | `POST /api/ic/test` + `GET /api/ic/test_results` |
| `GET /api/ga_ic_test` | none | 410 | `retired_gone` | `POST /api/gp_ic_test` |

**Final label:** `legacy_ic_backtest_dead_impl_removal_complete` (410 tombstones kept; dead unbound impls removed).

Owner-attested retirement complete **at code level** for the two routes. Push/deploy remain separate authorizations.
