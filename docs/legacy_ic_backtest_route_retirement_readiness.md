# Legacy IC/Backtest Route Retirement Readiness

Last updated: 2026-07-14

Mainline: `legacy_ic_backtest_retirement_readiness_in_progress`

## Verdict

**`EVIDENCE_UNAVAILABLE`** (also **`NOT_READY`** for retirement).

Do **not** delete or 410:

- `POST /api/ic_test`
- `GET /api/ga_ic_test`

Repo-only absence of frontend callers is **not** sufficient to start or close a
silent window. This assessment found no deploy proof for tip `dbe451c` and no
pre-existing access logs that can attribute traffic to these two routes.

Gate remains fail-closed: `BACKTEST_CREDIBILITY_BLOCKED`. This document does not
unlock any formal gate flag.

## Baseline Checkpoint

| Item | Value |
|------|--------|
| Local HEAD | `dbe451c756a50028763cf73b4d91ac17ea6716fc` |
| `origin/master` (read at assessment) | `dbe451c756a50028763cf73b4d91ac17ea6716fc` |
| Inventory commit message | `chore(api): inventory legacy IC backtest routes` |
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
| `api/server.py` `@app.post("/api/ic_test")` / `api_ic_test_raw_series` | Definition + legacy metadata + invoke log |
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
| `api/server.py` `@app.get("/api/ga_ic_test")` / `api_ga_ic_test` | Definition + legacy metadata + invoke log |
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
| 10 | Separate retirement authorization | Explicit user/orchestrator authorization for delete/410 | Not granted |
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
| Status | **NOT_STARTED / UNVERIFIABLE** |
| Start | unknown |
| End | unknown |
| Minimum duration | **Proposed** 14 calendar days (readiness proposal only; no prior formal policy found in repo docs) |
| Call counts | unknown (no attributable logs yet) |
| Blocking reason | no deploy proof + no access attribution |

## Minimum Actions To Start A Real Silent Window

1. Deploy an authorized tip that includes both:
   - inventory metadata (`dbe451c` lineage), and
   - `legacy_route_call` invoke logging (this readiness worktree or a later commit).
2. Record deploy evidence: environment name, host, listen port, process start
   time, and running git SHA.
3. Ensure `logging` for logger `api` is captured (stdout file or host log) for
   the whole window; filter on `legacy_route_call`.
4. Mark silent-window start only after steps 1–3 are evidenced.
5. After the proposed 14-day window with zero matching lines for both routes, re-run readiness and
   only then seek **separate** delete/410 authorization.

## Explicit Non-Actions

- No route deletion / 410 in this pass.
- No successor behavior change.
- No gate unlock.
- No real backtest, factor mining, or optimization.
- No commit/push in this pass unless separately authorized later.

## Summary Table

| Route | Repo HTTP callers | Deployed with dbe451c? | Traffic evidence | Ready to retire? |
|-------|-------------------|------------------------|------------------|------------------|
| `POST /api/ic_test` | none | unproven | unavailable | **NO** |
| `GET /api/ga_ic_test` | none | unproven | unavailable | **NO** |

**Final readiness label:** `EVIDENCE_UNAVAILABLE` / `NOT_READY`.
