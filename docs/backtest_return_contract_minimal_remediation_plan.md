# Backtest Return Contract Minimal Remediation Plan

Draft status: docs-only remediation plan.

Last updated: 2026-07-09.

This document defines the smallest safe remediation plan for aligning current
backtest implementation with the return-calculation contract. It is based on:

- `docs/backtest_system_traceability_and_no_lookahead_review.md`.
- `docs/backtest_return_calculation_contract.md`.
- `docs/backtest_return_contract_implementation_gap_review.md`.

This is only a planning document. It is not a code change, not a real backtest,
not source approval, not adjusted NAV approval, not artifact manifest approval,
and not a gate unlock.

Current gate state remains:

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`.

## Planning Boundary

Allowed future implementation work before source approval:

- Pure code safety.
- Naming isolation that prevents NAV-basis misuse.
- Assertions and guards that fail on ambiguous dates or NAV basis.
- Return formula helpers that standardize decimal/percent units.
- Explicit timing fields in in-memory objects or function signatures.
- Lookahead guards on existing in-memory Series/DataFrame inputs.
- Trace ledger structures and typed schemas that do not write real artifacts.
- Unit tests using tiny synthetic fixtures only.

Still not allowed before source approval:

- Fetching, probing, importing third-party libraries for validation, or
  backfilling data.
- Running real backtests, checkers, pytest, pipeline, or any production flow.
- Creating CSV files, manifests, allowlists, pilot NAV files, or result
  artifacts.
- Writing `data/**` or `results/**`.
- Treating `acc_nav`, `cumulative_nav`, `unit_nav`, or legacy `nav` as
  `adjusted_nav`.
- Claiming credible real backtest performance.

## What Can Be Done Immediately

These changes are code-level safety improvements that do not depend on an
approved adjusted NAV source and do not require any real data run. They should
be implemented later only after explicit authorization.

| Phase | Target file / function | Remediation | Why it does not unlock gate | Tests needed | Blocked by adjusted NAV source? | Risk |
| --- | --- | --- | --- | --- | --- | --- |
| Phase 1 | `scripts/pipeline.py::filter_by_main_force()` and caller in `run_pipeline_backtest()` | Add an explicit `as_of` / `decision_date` argument; compute the 1-month filter only on `nav[nav.index <= as_of]`; return a diagnostic reason when data is insufficient after clipping. | This only removes one lookahead vector. It does not approve NAV source, create adjusted NAV, run a backtest, or create trace artifacts. | Yes: synthetic NAV Series where future tail values would change the filter decision. | No. | High, because current full-series tail use is a possible lookahead bug. |
| Phase 1 | `scripts/pipeline.py::_build_market_nav()` and `apply_market_regime()` use | Build market regime input per month from NAV slices clipped to `decision_date`; do not reuse one full-series recent market NAV for all historical months. | Timing guard only; return credibility remains blocked by NAV basis and source approval. | Yes: synthetic monthly loop proving regime input max date `<= decision_date`. | No. | High. |
| Phase 1 | `core/backtest/position.py::apply_regime()` | Require a clipped market index or accept `as_of` and internally clip `data.market_index`; assert max input date `<= as_of` when provided. | Prevents future market data in position sizing only. It does not change source approval or output credibility. | Yes: unit test for full-series input with future dates. | No. | High. |
| Phase 1 | `core/backtest/data.py::load_nav()` and `scripts/_backtest_common.py::load_nav()` | Rename or wrap legacy NAV loading so return callers cannot mistake generic `nav` for adjusted NAV. Prefer metadata such as `return_basis=unit_nav_unadjusted_research_only` when only legacy `nav` is loaded. | Better naming and metadata do not create an approved adjusted NAV source. | Yes: fixture CSV with `nav` only must be labeled legacy/unit unadjusted. | No for the guard; yes for any credible adjusted return claim. | Medium. |
| Phase 1 | `core/metrics.py::select_nav_series()` and `classify_nav_basis()` | Add an explicit `source_approved` / `credibility_status` output field and make all selected bases default to research-only unless source approval is passed in by a future gate path. | It makes the blocked state harder to misread; it does not approve a source. | Yes: tiny DataFrames for `adjusted_nav`, `acc_nav`, `unit_nav`, and `nav`. | Partly: the future approved state is blocked; the default blocked metadata is not. | Medium. |
| Phase 1 | `core/backtest/engine.py::_get_monthly_return()` and `scripts/_backtest_common.py::get_monthly_return()` | Centralize period-return math behind a helper that returns decimal return plus optional trace metadata: start date, end date, start value, end value, formula, and unit. | Formula standardization does not solve NAV source credibility or run a backtest. | Yes: small known NAV arrays for normal, missing, duplicate, and insufficient rows. | No. | Medium. |
| Phase 1 | `scripts/selection_backtest.py::run_selection_backtest()` | Split `eval_date`, `decision_date`, and `execution_date` fields in records; avoid using `eval_date` as both signal anchor and fill/start date without an explicit assumption. | Field clarity only. It does not approve input visibility or real execution assumptions. | Yes: unit-level function test with synthetic dates. | No. | Medium. |
| Phase 1 | `core/backtest/data.py::_load_quarterly_holdings()` | Add a future `publication_date` / `available_date` placeholder contract and fail closed when a caller requests production/credible mode without those dates. | Placeholder and assertion only; no holdings evidence is created. | Yes: fixture holdings metadata with missing available date should fail in credible mode. | No. | Medium. |
| Phase 1 | `core/backtest/data.py::cache_weighted_scores()` | Rename or annotate panel date as `panel_as_of_date`; require future metadata to distinguish valuation, computation, publication, and available dates. | Date semantics are clarified, but panel source evidence remains missing. | Yes: synthetic panel date selection test. | No. | Medium. |
| Phase 1 | `core/trading/engine.py::save_csv()` | Preserve existing diagnostics such as `signal_date`, `execution_date`, `signal_nav_date_by_code`, and `execution_nav_date_by_code` in a future in-memory/export schema when explicitly enabled. | Diagnostics do not approve NAV basis or source. No real artifact should be written until later authorization. | Yes: unit test for row serialization from synthetic `DayResult`. | No. | Low to medium. |
| Phase 2 | New or existing typed structure such as `core/backtest/trace.py` | Define `ReturnTrace`, `BenchmarkTrace`, `TimingTrace`, and `NavBasisTrace` as dataclasses / TypedDicts. Keep them in memory only. | Schema wiring without real artifact output cannot unlock gate. | Yes: pure serialization/validation tests with synthetic values. | No for structure; yes for approved `adjusted_nav` fields. | Low. |
| Phase 2 | `core/backtest/report.py::save_csv()` and equivalent script report builders | Add optional wiring path to accept trace objects, but keep real artifact output disabled by default and gated by future explicit command flags. | Optional wiring does not create real artifacts and does not bind checksums/source identity. | Yes: unit test that default path writes no extra artifact. | No. | Medium. |
| Phase 2 | `scripts/pipeline.py`, `scripts/unified_backtest.py`, `scripts/selection_backtest.py` result builders | Reserve fields for `nav_basis_used`, `return_basis`, `research_only`, `production_allowed`, `gate_status`, and `source_approved=false`. | Default blocked metadata is not source approval. | Yes: synthetic result row construction tests. | No for default false fields; yes for true approval state. | Low. |
| Phase 2 | Benchmark return builders: `core/backtest/engine.py::_compute_benchmark()`, `scripts/pipeline.py` all-benchmark block | Return benchmark member inclusion/omission lists in memory, with no file output. | Membership trace without approved NAV/source still cannot make returns credible. | Yes: synthetic universe with missing NAV. | No. | Medium. |

## Items That Must Wait For Source Approval

These tasks are currently blocked. They should not start from this plan alone.

| Blocked item | Required prerequisite | Why blocked now |
| --- | --- | --- |
| `adjusted_nav` as production-grade return input | Approved adjusted NAV source with source identity, field semantics, timing semantics, license/terms, coverage proof, and explicit review decision | Current state has no approved adjusted NAV source. |
| Credible real backtest return claim | Approved adjusted NAV source, complete timing evidence, benchmark trace, source identity, checksums, and gate review | Formula correctness alone is not enough. |
| Real artifact manifest and checksum binding | Authorized artifact manifest workflow plus real source files/tables and checksums | Current work must not create manifests or real artifacts. |
| QDII real return credibility | NAV publication/available dates, FX source and timestamp, China/overseas calendars, T+1/T+2 rules, stale NAV policy, confirmation/settlement rules | These market-contract issues remain unresolved. |
| Source-approved data integration | Source approval decision and explicit later authorization for data integration | No source is currently approved. |
| Gate unlock | Separate gate re-evaluation after approved source and evidence artifacts exist | Gate remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`. |

## Strictly Forbidden Work

Do not perform these actions as part of this remediation plan:

- Do not fetch data.
- Do not backfill.
- Do not probe interfaces.
- Do not import third-party libraries to validate availability or behavior.
- Do not run a real backtest.
- Do not run checker / pytest / pipeline.
- Do not create CSV files.
- Do not create manifests.
- Do not create allowlists.
- Do not create pilot NAV files.
- Do not write `data/**`.
- Do not write `results/**`.
- Do not process `docs/backtest_result_artifact_manifest_schema.md`.
- Do not approve AkShare, local libraries, accumulated NAV, cumulative NAV,
  unit NAV, legacy NAV, or any adjusted NAV source.
- Do not unlock any gate.

Field-specific prohibitions:

- `acc_nav` must remain `acc_nav_research_only` unless a future policy says
  otherwise; it must not become `adjusted_nav`.
- `cumulative_nav` is only a name until source-contract proof exists; it must
  not be auto-selected as adjusted NAV.
- `unit_nav` and legacy `nav` may support execution/share math or degraded
  research, but not credible adjusted-return claims.
- Any future `adjusted_nav` column is still not credible unless source approval
  and gate review explicitly say so.

## Recommended Remediation Order

### Phase 1: Pure Code Safety / Naming / Assertions

Goal:

- Remove obvious lookahead vectors.
- Prevent NAV-basis mislabeling.
- Make return units and timing assumptions explicit.
- Add small synthetic-fixture tests only after authorization.

Allowed examples:

- Add `as_of` clipping guards.
- Add assertions that input max date is not after decision date.
- Rename generic legacy NAV paths or wrap them with blocked metadata.
- Centralize return formula helpers.
- Add explicit `decision_date` / `execution_date` fields in internal rows.

Gate impact:

- No gate unlock. This phase only makes bad states harder to produce.

### Phase 2: Traceability Artifact Schema Wiring, No Real Artifact Output

Goal:

- Prepare in-memory trace structures and optional report plumbing.
- Do not create real manifests, CSVs, or result artifacts.
- Keep default metadata blocked: `source_approved=false`,
  `research_only=true`, `production_allowed=false`.

Allowed examples:

- Define `ReturnTrace`, `BenchmarkTrace`, `TimingTrace`, and `NavBasisTrace`.
- Let report builders accept trace objects in memory.
- Reserve fields for future artifact rows.
- Add tests that prove default code does not write files.

Gate impact:

- No gate unlock. Schema wiring without approved source and real checksum
  binding is only preparation.

### Phase 3: Source-Approved Data Integration

Current status: blocked.

Required before starting:

- A source approval decision record explicitly approves an adjusted NAV source.
- The approved scope names source identity, fields, timing semantics, coverage,
  license/terms, retrieval method, and review evidence.
- Explicit authorization exists to perform data integration work.

Not allowed now:

- No adjusted NAV fetch/backfill.
- No pilot NAV.
- No real artifact manifest.
- No credible return claim.

### Phase 4: Gate Review

Current status: blocked.

Required before starting:

- Source-approved adjusted NAV integration exists.
- Timing and no-lookahead evidence exists.
- Manifest/checksum/source identity artifacts exist.
- Benchmark and trace ledgers exist.
- A separate gate-review command/process is explicitly authorized.

Gate impact:

- Only this phase can consider changing gate state, and only after all evidence
  exists. Nothing in this plan changes gate state.

## Minimal First-Cut Recommendation

First code change candidate:

- Target: `scripts/pipeline.py::filter_by_main_force()` and its call site in
  `scripts/pipeline.py::run_pipeline_backtest()`.
- Change: add an `as_of` / `decision_date` parameter, clip each NAV series to
  `nav.index <= as_of`, and compute the 1-month return filter from that clipped
  slice. If fewer than 20 rows remain after clipping, keep the existing
  insufficient-data behavior but record a diagnostic reason in memory.
- Why this is the best first cut:
  - It is a small, reviewable change.
  - It directly addresses a concrete possible lookahead risk identified in the
    implementation gap review.
  - It does not touch `data/**` or `results/**`.
  - It does not require adjusted NAV source approval.
  - It does not require real backtest execution.
  - It can be tested with tiny synthetic NAV Series.
- Why it will not unlock gate:
  - It does not approve any source.
  - It does not create adjusted NAV.
  - It does not create source identity, checksum, manifest, or benchmark trace
    artifacts.
  - It does not run or validate a real backtest.
- Suggested future test, when explicitly authorized:
  - A synthetic NAV Series where the last 20 full-series rows would trigger
    exclusion, but the `as_of`-clipped rows would not. The test should assert
    the clipped result is used.
- Blocked by adjusted NAV source: no.
- Risk level: high remediation value, low implementation scope.

This document does not implement that change.

## Non-Promotion Statement

This plan defines a safe order of future work. It does not make any current
return, alpha, drawdown, Sharpe, XIRR, ranking, parameter choice, benchmark
comparison, or implementation path credible for production.

No statement in this document approves a source, approves local libraries,
treats `acc_nav` / `cumulative_nav` / `unit_nav` / legacy `nav` as
`adjusted_nav`, authorizes factor mining, authorizes optimization, authorizes
shadow mode, authorizes production, or unlocks a gate.
