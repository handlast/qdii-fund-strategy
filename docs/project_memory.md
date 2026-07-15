# Project Memory

Last updated: 2026-07-15

This file records confirmed project decisions so future work does not reopen settled questions.

## Current Snapshot

Snapshot time: `2026-07-15 +08:00` (factor-cache chronology guardrail **accepted + pushed** through `48cdf57` on origin/master; not deployed)

- Read this section first. It is the authoritative current state; dated sections
  below are history and may have been superseded.
- Durable accepted + pushed chain (factor-cache remote sync closed):
  - **accepted + pushed code tip** = `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`
    (`fix(backtest): require factor cache availability metadata`);
  - **accepted + pushed memory reconciliation** =
    `48cdf57fe0eb70f832da64384235ea4cd63f118f`
    (`docs(memory): record accepted factor-cache chronology guardrail`);
  - **parent of code tip** = `f837b8c3dffd519f8d83dd7720af2974040e28d3`
    (holdings as-of; previously accepted + pushed);
  - ordinary fast-forward remote sync confirmed for range
    `f837b8c..48cdf57` onto `origin/master`;
  - at sync closure: local HEAD, `origin/master`, and remote
    `refs/heads/master` were all `48cdf57…`; ahead/behind **0 / 0**;
  - independent review of `8ee1ac1`: **PASS**; scheduler: **accepted** for both
    commits in the push range;
  - **not deployed**; accepted/pushed ≠ Gate unlock or real-backtest authorization;
  - exact **current** Git tip after any later docs-only commits: **read from Git**
    (this file does not hard-code this reconciliation commit’s own future hash).
- Legacy route invariant retained:
  `legacy_ic_backtest_dead_impl_removal_complete`; retired implementations removed;
  HTTP 410 tombstones retained. No push authorization is pending for that closed
  historical route line. Gate remains `BACKTEST_CREDIBILITY_BLOCKED`.
- Current mainline assessment:
  `factor_cache_chronology_guardrail_accepted_pushed` through
  `48cdf57fe0eb70f832da64384235ea4cd63f118f` (code tip `8ee1ac1` + memory
  reconciliation) on top of accepted+pushed
  `holdings_availability_as_of_remediation` (`f837b8c`), accepted
  `market_regime_as_of_remediation`, and `backtest_framework_readiness_assessed`.
  Independent acceptance of `8ee1ac1`: **PASS**; scheduler **accepted**; ordinary
  fast-forward push of the accepted chain is **complete**. Accepted/pushed does
  **not** authorize deploy, Gate unlock, or a real backtest.
  "Framework ready" remains split into three claims:
  - **bounded research-only guardrails: READY** for explicitly scoped runs that
    satisfy the checker constraints and do not use an unresolved legacy timing
    path;
  - **unified credible real backtest: NOT READY**;
  - **production backtest/trading: NOT READY**.
- Explicit conclusion: 回测基础设施和拒绝机制基本成型，市场 regime、holdings
  可见性、以及 factor-cache snapshot chronology 的 decision-date 工程护栏已
  **accepted + pushed**（code tip `8ee1ac1` 与 memory reconciliation `48cdf57`
  已在 `origin/master`；**not deployed**），但真实 factor/NAV publication 证据
  仍缺，统一可信回测与生产回测仍 **NOT READY**；不得推广任何真实收益、Sharpe、
  回撤、XIRR 或生产结论。 Backtest infrastructure and fail-closed rejection
  mechanisms are largely in place, including synthetic holdings and
  accepted+pushed factor-cache chronology guardrails, but real factor/NAV
  publication evidence is still missing and the unified credible real-backtest
  framework is not complete. Do not promote any real return, Sharpe, drawdown,
  XIRR, or production conclusion.
  **Accepted/pushed ≠ deploy / Gate unlock / production / real backtest.**
- Checker / credibility (unchanged product gate surface):
  - `status=RESEARCH_BACKTEST_ELIGIBLE` (**research-only** execution scope;
    explicitly labeled local inputs)
  - `eligible_for_production_backtest=false`
  - `gate_status=BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `missing_universe_nav_codes=6`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
  - `gate_unlock=false`
- Holdings availability as-of remediation (**accepted + pushed** at
  `f837b8c3dffd519f8d83dd7720af2974040e28d3`):
  - `core/backtest/data.py::filter_holdings_as_of` requires parseable
    `report_date` / `publication_date` / `available_date` with
    `report_date <= publication_date <= available_date <= as_of`; missing
    columns, NaT, chronology contradictions, and future publication/available
    dates fail closed;
  - quarter/filename identity is never treated as visibility proof; no invented
    publication/available dates from `holdings_YYYYQN.csv` names;
  - per fund, only the latest visible report period is kept;
  - modular `engine` loads holdings, selects, and displays top_holdings with the
    same previous month-end `as_of`;
  - `select_by_sector` / `select_by_holdings` pass `as_of` into `load_holdings`
    and do not undated-reload static full holdings on the historical path;
  - pipeline builds per-month `visible_holdings` at `signal_end` and reuses that
    slice for sector_map, candidate matching, and top_holdings;
  - empty visible holdings allows name matching to continue with empty
    holdings-match and empty top_holdings;
  - tz-aware vs tz-naive holdings/as_of mismatch and mixed awareness fail closed
    to empty without raising TypeError (no cross-timezone business conversion);
  - this is a **synthetic guardrail only**, not real holdings source/disclosure
    evidence or production authorization.
- Factor-cache chronology guardrail (**accepted + pushed** at code tip
  `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`, with accepted+pushed memory
  reconciliation `48cdf57fe0eb70f832da64384235ea4cd63f118f`; independent review
  **PASS**; **not deployed**):
  - each historical factor snapshot used for scoring requires explicit
    `valuation_date` / `publication_date` / `available_date` /
    `computation_date` with
    `panel_key == valuation_date` and
    `valuation_date <= publication_date <= available_date <= computation_date <= as_of`;
  - missing fields, NaT, unparseable dates, chronology contradictions, future
    available/computation dates, and tz-aware/naive mismatches fail closed;
  - dates are never invented from panel key, `built_at`, filename, mtime, or
    build time; old/source-only metadata remains readable via `get()` /
    `get_all()` for research, but historical backtest consumers reject it;
  - builder without real publication/available evidence marks
    `chronology_status=not_established` and does not write fabricated snapshot
    chronology;
  - `cache_weighted_scores` returns None when `as_of` is missing/illegal, when
    any requested factor is missing/opaque/unqualified, when factor weights are
    non-finite, or when only partial weights would be available; picks the
    latest qualified snapshot per factor; scores only the per-code full
    requested-factor intersection of **finite** values (NaN/+inf/-inf/non-numeric
    treated as missing; final scores must be finite);
  - `select_by_factor` no longer substitutes `9999-12-31` for missing `as_of`;
    cache None keeps research-only real-time NAV fallback (publication semantics
    still not closed);
  - this is a **synthetic guardrail only**; real factor/NAV publication evidence
    remains absent; credible/production backtest still **NOT READY**.
- Market-regime as-of remediation (**accepted by scheduler**, prior commit):
  - pipeline and modular regime inputs clip to decision-date boundaries.
- What is ready at framework level:
  - fail-closed eligibility/credibility gates and permission flags;
  - NAV-basis separation (`adjusted_nav` / `acc_nav` / unit/legacy NAV) with
    degraded and research-only labels;
  - walk-forward chronology checks for feature as-of / available dates;
  - decision-date/as-of clipping for pipeline and modular market-regime inputs
    with synthetic regression coverage;
  - decision-date holdings visibility filtering for modular + pipeline paths
    with synthetic regression coverage;
  - decision-date factor-cache snapshot chronology filtering for historical
    weighted scores with synthetic regression coverage;
  - T-trading fixture coverage for confirmation, settlement, business-day /
    holiday handling, pending cash, and lot-level short-redemption fees;
  - contract-only result-manifest rejection for missing checksums, timing,
    basis, ledger, permissions, and unknown NAV basis;
  - API task and non-registry Gate coverage retained from pushed Gate tips.
- Why the unified framework is still not ready for a credible real backtest:
  - holdings as-of is a synthetic code guardrail only; real publication/available
    source evidence and dated holdings datasets are not approved;
  - factor-cache chronology is a synthetic consumer guardrail only; real factor
    valuation/publication/available/computation evidence is not established, and
    current builder writes `not_established` rather than inventing dates;
  - the result-artifact checker validates a contract shape only; no approved
    real manifest, source/checksum chain, ledger, benchmark membership trace,
    QDII FX/calendar/publication evidence, or independently reproducible real
    result exists;
  - the adjusted-NAV source remains unapproved and complete adjusted coverage
    remains zero.
- Closed by recent remediations (engineering look-ahead residuals, synthetic only):
  - holdings load/select/display using quarter identity or undated static full
    holdings on historical decision paths — **closed** (synthetic guardrail;
    accepted+pushed at `f837b8c`);
  - factor-cache historical scoring using panel-key `<= as_of` without explicit
    snapshot chronology, silent partial weights, non-finite values, and
    `9999-12-31` as_of sentinel — **closed** (synthetic guardrail; **accepted**
    at `8ee1ac1`; independent review PASS; still not real publication evidence);
  - prior market-regime full-series look-ahead residuals remain **closed**.
  Real factor/NAV publication evidence is still missing; do not treat chronology
  residual closure as credibility or production readiness.
- Verification for the accepted factor-cache code tip `8ee1ac1` (independent
  acceptance agent + executor; basetemp only under `D:\\tmp`):
  - independent review verdict: **PASS**;
  - focused `tests/test_backtest_factor_cache_as_of.py` → **23 passed**;
  - related holdings/regime/credibility/eligibility → **107 passed**;
  - `python -m py_compile` on the **four Python paths** in the accepted
    five-file code tip
    (`core/factor_cache.py`, `core/backtest/data.py`, `core/backtest/select.py`,
    `tests/test_backtest_factor_cache_as_of.py`) → pass;
  - five-file `git diff --check` on the accepted code tip → pass;
  - independent probe (finite helper, chronology visibility, opaque metadata
    reject, `get`/`get_all`) → pass.
- Source-tree residual: pre-existing modified tracked scripts/tools plus many
  untracked data/result artifacts remain outside the accepted factor-cache code
  tip and this docs-only memory reconciliation. They are preserved, not accepted,
  and prevent treating this dirty worktree as clean release evidence.
- Accepted code tip scope (exactly five paths at `8ee1ac1`):
  - `core/factor_cache.py`
  - `core/backtest/data.py`
  - `core/backtest/select.py`
  - `tests/test_backtest_factor_cache_as_of.py`
  - `docs/project_memory.md` (then superseded by this docs-only reconciliation
    commit on top; read current docs commit hash from Git)
- Explicit non-claims (unchanged fail-closed product state):
  - **not deployed**
  - **not** source approval
  - **not** evidence packet admission
  - **not** NAV backfill
  - **not** credible/production backtest authorization
  - **not** Gate unlock
  - **not** whole-API Gate closure
  - **not** a real backtest run or promoted return/Sharpe/drawdown/XIRR claim
  - **not** real holdings disclosure/publication evidence
- Next action only:
  - wait for the user to **explicitly choose/authorize** a subsequent evidence-
    completion task (real factor/NAV publication evidence, dated holdings source
    approval, adjusted-NAV coverage, result-artifact provenance), if any;
  - do **not** auto-start real backtest, data fetch/backfill, optimization, or
    production workflows.
  Do **not** read accepted/pushed as Gate unlock, deploy permission, or
  real-backtest authorization. Later source approval, real packet admission,
  NAV backfill, or production backtest work still requires **new separate
  authorization**. Do **not** re-open push authorization for `8ee1ac1` /
  `48cdf57` — that remote sync is closed.
- Pre-existing dirty worktree files outside the accepted factor-cache chain
  remain out of scope (not cleaned by remote sync or this memory note).
- Memory maintenance rules are defined in `docs/memory_protocol.md`.




## 2026-07-15 Factor Cache Remote Sync Closure Cutpoint

- Status: **confirmed** for ordinary fast-forward remote sync of the accepted
  factor-cache chain. Docs-only memory note; no code change in this cutpoint’s
  later reconciliation commit. Read exact current Git tip from Git after any
  subsequent docs commits.
- Push range: `f837b8c3dffd519f8d83dd7720af2974040e28d3` →
  `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  (`git push origin HEAD:master`; non-force).
- Commits in range (both scheduler-accepted before push):
  1. `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9` —
     `fix(backtest): require factor cache availability metadata`
     (five-file code tip);
  2. `48cdf57fe0eb70f832da64384235ea4cd63f118f` —
     `docs(memory): record accepted factor-cache chronology guardrail`
     (docs-only acceptance memory).
- Sync-complete tips (verified):
  - local HEAD = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - `origin/master` = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - remote `refs/heads/master` = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - ahead/behind = **0 / 0**
- Non-actions during sync: no force push, pull, merge, rebase, amend, or reset;
  no deploy; no Gate unlock; no real backtest; no data fetch/backfill/pipeline/
  optimization/production; no worktree dirt cleanup.
- Boundaries unchanged after sync:
  `RESEARCH_BACKTEST_ELIGIBLE`; `eligible_for_production_backtest=false`;
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; real
  factor/NAV publication evidence still absent; unified credible/production
  backtest still **NOT READY**. Accepted/pushed ≠ deploy / Gate unlock /
  real-backtest authorization.
- Next action: wait for explicit user choice/authorization of a subsequent
  evidence-completion task if any. Do not re-request push for `8ee1ac1` /
  `48cdf57`.

## 2026-07-15 Factor Cache Chronology Guardrail Acceptance Memory Reconciliation Cutpoint

- Status: **confirmed** historically for docs-only acceptance memory at
  `48cdf57fe0eb70f832da64384235ea4cd63f118f` after scheduler **accepted**
  `8ee1ac1` (independent review **PASS**). That docs tip is now **accepted +
  pushed** as part of the ordinary fast-forward remote sync of
  `f837b8c..48cdf57` (see Remote Sync Closure cutpoint below). Pre-sync
  “ahead 2 / unpushed” wording that appeared in earlier drafts of this section
  is **historical only** and is superseded by the sync closure.
- Facts recorded at acceptance reconciliation time (still durable for audit):
  - accepted code tip = `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`
  - parent of accepted code tip = `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  - acceptance memory commit = `48cdf57fe0eb70f832da64384235ea4cd63f118f`
  - independent review verdict = **PASS**
  - focused tests = **23 passed**; related = **107 passed**
  - `py_compile` on the **four Python paths** in the accepted five-file code
    tip; five-file `git diff --check`; independent probe = pass
- Non-claims retained: `RESEARCH_BACKTEST_ELIGIBLE`; production=false;
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; real
  factor/NAV publication evidence absent; unified credible/production backtest
  **NOT READY**. Accepted/pushed ≠ Gate unlock or real-backtest authorization.

## 2026-07-15 Factor Cache Chronology Guardrail Cutpoint

- Status: **accepted** (scheduler formal acceptance after independent review
  **PASS**). Accepted commit:
  `8ee1ac11da0e2ec24c33568cf8277ec57145c1e9`
  (`fix(backtest): require factor cache availability metadata`).
  Parent remains `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  (`fix(backtest): enforce holdings availability as of decision date`,
  accepted+pushed). Code tip `8ee1ac1` and acceptance-memory tip `48cdf57` are
  now **accepted + pushed** via ordinary fast-forward remote sync of
  `f837b8c..48cdf57` (see Remote Sync Closure cutpoint). Pre-sync “ahead 2 /
  not pushed” wording is historical only. **Not deployed.**
- Historical executor handoff (superseded by the acceptance above, retained for
  audit only): the implementation tip was previously recorded as **finalized /
  pending scheduler acceptance** by the execution agent; that pending state is
  no longer current. Acceptance was assigned only by the independent acceptance
  agent / scheduler, not by the executor.
- Scope (exactly five paths when committed):
  - `core/factor_cache.py` — read-only `get_factor_metadata`; builder marks
    `chronology_status=not_established` without inventing publication/available
    dates; metadata still stored in existing index JSON only.
  - `core/backtest/data.py` — snapshot chronology resolve/visibility helpers;
    fail-closed `cache_weighted_scores` requiring every requested factor to have
    a qualified snapshot and selecting the latest qualified one.
  - `core/backtest/select.py` — drop `9999-12-31` as_of sentinel; retain
    research-only real-time NAV fallback when cache returns None.
  - `tests/test_backtest_factor_cache_as_of.py` — synthetic regression suite.
  - `docs/project_memory.md` — this cutpoint + current snapshot.
- Contract enforced:
  - `panel_key == valuation_date`;
  - `valuation_date <= publication_date <= available_date <= computation_date <= as_of`;
  - missing/NaT/bad chronology/tz awareness mismatch/future dates fail closed;
  - no derivation from panel key / built_at / mtime / filename / build time;
  - opaque or partial requested factors → whole score None;
  - only finite per-code full requested-factor intersection is scored
    (`math.isfinite` on values, weights, and final scores; NaN/+inf/-inf/invalid
    strings treated as missing; non-finite weight → whole None);
  - old `get()` / `get_all()` research reads preserved.
- Verification evidence recorded at acceptance (independent agent + executor;
  basetemp only under `D:\tmp`):
  - independent review verdict: **PASS**;
  - focused `tests/test_backtest_factor_cache_as_of.py` → **23 passed**;
  - related holdings/regime/credibility/eligibility → **107 passed**;
  - `python -m py_compile` on the **four Python paths** in the accepted
    five-file code tip → pass;
  - five-file `git diff --check` on the accepted code tip → pass;
  - independent in-process probe (finite helper, chronology visibility, opaque
    metadata reject, `get`/`get_all` research path) → pass;
  - executor full suite (historical, 4 batches under `D:\tmp`) had been
    **639 passed, 1 skipped, 45 subtests** prior to acceptance; not re-run in
    this memory-only reconciliation.
- Gate / readiness surface **unchanged** after acceptance:
  `RESEARCH_BACKTEST_ELIGIBLE`, `eligible_for_production_backtest=false`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`. Real
  factor/NAV publication evidence still absent; unified credible/production
  backtest still **NOT READY**. Acceptance is **not** Gate unlock and **not**
  real-backtest authorization.
- Explicit non-claims:
  - real factor/NAV publication evidence still absent;
  - `RESEARCH_BACKTEST_ELIGIBLE` research-only scope unchanged;
  - `eligible_for_production_backtest=false`;
  - `gate_status=BACKTEST_CREDIBILITY_BLOCKED`;
  - `adjusted_nav_complete_count=0`;
  - credible/production backtest still **NOT READY**.
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no rewrite of live `data/factor/cache`; no `data/**` or `results/**` writes
  from this remediation.

## 2026-07-15 Holdings Availability As-Of Remediation Cutpoint

- Status: **accepted + pushed** at `f837b8c3dffd519f8d83dd7720af2974040e28d3`
  (was finalized by executor; scheduler acceptance completed).
  Historical body retained for audit; no further Gate unlock or production claim.
- Parent (pre-commit): `e2dd70897b85e2f3dcd0df35464cf82ed42e17f3`
  (`fix(backtest): clip market regime inputs as of decision date`). Exact
  commit hash is read from Git after commit; not invented here.
- Title (fixed): `fix(backtest): enforce holdings availability as of decision date`
- Files (exactly six):
  - `core/backtest/data.py`
  - `core/backtest/engine.py`
  - `core/backtest/select.py`
  - `scripts/pipeline.py`
  - `tests/test_backtest_holdings_as_of.py`
  - `docs/project_memory.md`
- Completed behavior:
  - fail-closed `filter_holdings_as_of` chronology gate;
  - no filename-derived publication/available dates;
  - latest visible report period per fund;
  - modular engine shared previous month-end as_of for load/select/display;
  - pipeline monthly `visible_holdings` at `signal_end` shared by
    sector_map/selection/top_holdings;
  - undated static holdings excluded from historical holdings matching;
  - tz-aware/naive mismatch and mixed awareness fail closed without TypeError.
- Three-layer readiness after this remediation (unchanged product posture):
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Remaining open blockers:
  - factor-cache date semantics
  - real source/checksum/ledger/benchmark/QDII evidence chain
  - adjusted-NAV source/coverage
  - real dated holdings source/disclosure evidence (guardrail is synthetic only)
- Closed engineering residual (modular + pipeline both closed):
  - holdings publication/available-date historical look-ahead code path
- Verification evidence:
  - focused: **20 passed** (`tests/test_backtest_holdings_as_of.py`)
  - related: **96 passed**
  - full: **605 passed, 1 skipped, 14 warnings, 45 subtests**
  - `py_compile` on five Python files: pass
  - `git diff --check` on staged six files: pass
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no promotion of return/Sharpe/drawdown/XIRR/production conclusions; no
  staging of dirty scripts/tools or data/results outside the six-file set.

## 2026-07-15 Market Regime As-Of Lookahead Remediation Cutpoint

- Status: **`finalized`** for executor delivery; market-regime as-of remediation
  **accepted by scheduler** for the five-file commit scope. No push, deploy,
  Gate unlock, or production claim.
- Parent (pre-commit): `9380d3de432fdca67aa572d70805ecf63ceb2e8a`
  (`docs: record backtest framework readiness`). Exact commit hash is read from
  Git after commit; not invented here.
- Title (fixed): `fix(backtest): clip market regime inputs as of decision date`
- Files (exactly five):
  - `core/backtest/engine.py`
  - `core/backtest/position.py`
  - `scripts/pipeline.py`
  - `tests/test_backtest_regime_as_of.py`
  - `docs/project_memory.md`
- Completed behavior:
  - pipeline position and metadata regime share one `signal_end`-clipped market
    slice;
  - modular engine injects previous month-end `as_of` into position fns;
  - `as_of` / `decision_date` are engine-reserved and not overridable by future
    caller kwargs;
  - RangeIndex / numeric index fail closed;
  - timezone-aware comparisons do not crash;
  - duplicate-date fund series fail-closed excluded.
- Three-layer readiness after acceptance (unchanged product posture):
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Remaining blockers (still open):
  - holdings publication/available date
  - factor-cache date semantics
  - real source/checksum/ledger/benchmark/QDII evidence chain
  - adjusted-NAV source/coverage
- Closed residuals:
  - pipeline full `market_nav` not clipped by `signal_end`
  - modular `apply_regime` full `market_index` without decision-date
- Verification evidence:
  - focused: **29 passed** (`tests/test_backtest_regime_as_of.py`)
  - full: **585 passed, 1 skipped, 12 warnings, 45 subtests**
  - `py_compile` on the four Python files: pass
  - `git diff --check` on staged five files: pass
  - memory mainline first-5000 legacy/410/Gate invariants: pass
- Explicit non-actions: no push; no deploy; no Gate unlock; no real backtest;
  no promotion of return/Sharpe/drawdown/XIRR/production conclusions; no
  staging of dirty scripts/tools or data/results outside the five-file set.

## 2026-07-15 Backtest Framework Readiness Reassessment Cutpoint

- Status: **`verified`** for a memory-only assessment; no framework code, data,
  results, Gate, or permission flag changed by this task.
- Verdict: bounded research-only guardrails are usable under explicit checker
  constraints; the unified credible-real and production backtest framework is
  **not ready**.
- Three-layer readiness:
  - bounded research-only guardrails: READY
  - unified credible real backtest: NOT READY
  - production backtest/trading: NOT READY
- Explicit conclusion: 回测基础设施和拒绝机制基本成型，但统一可信回测框架尚未完成；
  不得推广任何真实收益、Sharpe、回撤、XIRR 或生产结论。
- Current checker (exit 0, cited not re-run in this memory-only closeout):
  `RESEARCH_BACKTEST_ELIGIBLE` / `eligible_for_production_backtest=false` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`; 3 acc-NAV
  research-only; 127 in-universe unit-only; 1,850 out-of-universe legacy rows;
  6 missing universe NAV; mining/optimization/shadow/production all false.
- Confirmed engineering residuals: unclipped full-series market-regime inputs
  in pipeline/modular paths, holdings publication visibility, factor-panel date
  semantics, and absence of a real source/checksum/ledger/benchmark/QDII timing
  evidence chain.
- Final test evidence after restoring the Current Snapshot 5000-character
  legacy/gate invariant:
  - targeted:
    `python -m pytest -q tests/test_legacy_ic_backtest_routes.py::test_readiness_and_memory_mainline --basetemp D:\\tmp\\pytest_memory_invariant_executor`
    → **1 passed**
  - full:
    `python -m pytest -q tests --basetemp D:\\tmp\\pytest_backtest_readiness_executor`
    → **556 passed, 1 skipped, 11 warnings, 45 subtests**
- No real backtest was run. No commit/push/deploy. No current return, Sharpe,
  drawdown, XIRR, alpha, factor ranking, or parameter choice is promoted by
  this assessment.

## 2026-07-15 Remote Sync Closure Cutpoint

- Status: `confirmed` — remote sync for the adjusted-NAV content-review docs
  closeout chain is closed at pre-memory tip
  `288e70287adf1c9f094736e5fa6031edcaf50c2c`.
- Pushed and accepted commits:
  - `3d9c042502a3d130bfa7a4a044d551a4d3da1187`
    (`docs: close official adjusted NAV content review`)
  - `288e70287adf1c9f094736e5fa6031edcaf50c2c`
    (`docs: reconcile gate and evidence closeout state`)
- Pre-this-memory-commit refs: HEAD = origin/master = remote master =
  `288e702`; ahead/behind = 0/0.
- Meaning: docs closeout + state rebaseline are on remote. Still **not**
  deployed; still **not** source approval, packet admission, NAV backfill, or
  Gate unlock.
- Supersedes current-state claims that local commits were still waiting for
  push, or that HEAD/origin remained on `d65ca7d` / ahead 1–2.
- Historical cutpoints below retain as-of wording.
- This memory commit's own hash is not written here; read it from Git after
  commit/push.

## 2026-07-15 Official Adjusted NAV Content Review Docs Closeout Local Commit Cutpoint

- Status: `confirmed` — local docs-only commit accepted by scheduler; **not**
  pushed; **not** deployed.
- Commit: `3d9c042502a3d130bfa7a4a044d551a4d3da1187`
- Parent: `d65ca7d2ab855a5f3b3b2d1400ee337819a8e9ef`
- Title: `docs: close official adjusted NAV content review`
- Files (exactly six): adjusted_nav_source_contract, human_review_packet,
  packet README, evidence_gap_log, official_source_terms_schema_document_content_review,
  packet_index.
- Verification evidence (scheduler / executor): staged set exactly six files;
  `git diff --check` pass; content keeps research-only vs production credibility
  separation; source approval false; `BACKTEST_CREDIBILITY_BLOCKED`; no Gate
  unlock / data fetch / production claim; post-commit six targets clean; branch
  was ahead 1 / behind 0 vs origin/master.
- Meaning: records completed official content-review documentation + consistency
  repair and research/credibility boundary wording. Does **not** approve a
  source, admit a real evidence packet, backfill NAV, clear credibility, or
  unlock Gate.
- Next action only: separate push authorization / sync decision for local
  commits beyond `d65ca7d`.

## 2026-07-15 Post-Push Mainline Memory Reconciliation Cutpoint

- Status: `confirmed` docs-only reconciliation after push of
  `d65ca7d2ab855a5f3b3b2d1400ee337819a8e9ef`.
- Facts reconciled: HEAD / origin/master / remote master aligned; ahead/behind
  0/0; title `fix(api): gate non-registry factor operations`; **pushed**,
  **not deployed**.
- Acceptance scope: scheduler accepted **only** non-registry quant REST Gate
  inventory + minimal fixes; **not** whole-API Gate closure; **not** deploy.
- Gate-protection mainline for this scoped work is **ended**. No new product
  mainline invented.
- Credibility Gate remains fail-closed; adjusted NAV source still unapproved
  (`adjusted_nav_complete_count=0`, `missing_universe_nav_codes=6`).
- Supersedes current-state claims that `d65ca7d` was unpushed or that next
  action was still "wait for push authorization". Historical cutpoints below
  retain their as-of wording.
- This cutpoint is docs-only: no commit/push/deploy from this reconciliation.

## 2026-07-15 Non-Registry Quant REST Gate Inventory Complete Cutpoint

- Status: `confirmed` for non-registry inventory + minimal `factor_combine` /
  `policy_backfill` gates + `ga_save` capability/FE alignment in a local commit;
  **not** pushed/deployed; **not** whole-API Gate closure.
- Mainline: `non_registry_quant_rest_gate_scope_inventory_complete`.
- Parent baseline: `d9beddaa1b72d64bb3b592eee750d7848795c330`.
- Gate order contract: for `ga_save` / `gp_register` / `factor_combine` /
  `policy_backfill`, formal Gate runs before write/register/expensive compute;
  blocked paths spy write/compute=0.
- Next action only: wait for separate push authorization, then end today's work.

## 2026-07-15 Task System Formal Gate Scope Closure Complete Cutpoint

- Status: `confirmed` for **TASK_REGISTRY gate closure** in a local commit;
  **not** pushed/deployed; **not** whole-API Gate closure.
- Mainline: `task_system_formal_gate_scope_closure_complete`.
- Parent baseline: `e5401694a07e1ea335ca766f213d1df915d70d3b`.
- All 12 registry task names restricted; seven new scopes vs parent as listed in
  Current Snapshot.
- Non-registry residuals retained (gp_ic_test, batch_ic_significance, ic/*
  eval routes, factor/combine, factor_cache/build*, ga_save UI pre-hint gap).
- Next action only: wait for separate push authorization.

## 2026-07-15 daily_signal Scope-Boundary Gate Closure Complete Cutpoint

- Status: `confirmed` for classification + minimal FORMAL_GATE_SCOPES closure in a
  local commit; **not** pushed/deployed.
- Mainline: `daily_signal_scope_boundary_gate_closure_complete`.
- Parent baseline: `3bfad668edbfb243bafdcbc26678f5e224a3efc5`.
- Classification: `mixed_signal_and_backtest` for `daily_signal` and homologous
  alias `daily_pipeline` (nested `strategies/daily_strategy.py`).
- Bypass gap closed for HTTP REST/WS task names `daily_signal` and
  `daily_pipeline`, plus `POST /api/daily_fetch/start` with `run_signal=true`.
- Direct CLI of scripts remains trusted-operator boundary (not HTTP Gate bypass);
  bare `daily_fetch` stays operational-only and unscoped.
- Next action only: wait for separate push authorization.

## 2026-07-15 Standalone Backtest Route Inventory Complete Cutpoint

- Status: `historical` for inventory tip
  `3bfad668edbfb243bafdcbc26678f5e224a3efc5`; live mainline is the
  daily_signal scope-boundary gate closure complete cutpoint above.
- Mainline at that tip: `legacy_standalone_backtest_route_inventory_complete`.
- Parent: `7f4ec360ee11f9c0924c4a6af6802c9936996e2a`.
- Bypass verdict limited to four `/api/backtest/*` launch POSTs and restricted
  task/WS scopes traced in inventory — not whole-task-system clearance.
- Next-round residual at that tip: `daily_signal` scope-boundary review (closed
  in the cutpoint above).

## 2026-07-15 Legacy Route Dead Impl Removal Complete Cutpoint

- Status: `historical` for dead-impl removal tip
  `7f4ec360ee11f9c0924c4a6af6802c9936996e2a`; live mainline is the standalone
  backtest inventory complete cutpoint above.
- Mainline at that tip: `legacy_ic_backtest_dead_impl_removal_complete`.
- Parent: `1d204685ed7c912aef1f5ff29b4f66c12947484b`.
- 410 tombstones retained; dead `_retired_impl_*` removed.
- Explicit non-actions: no push; no deploy; no Gate unlock.

## 2026-07-15 Legacy Route 410 Retirement Implemented Cutpoint

- Status: `historical` for the 410 tombstone introduction commit tip
  `1d204685ed7c912aef1f5ff29b4f66c12947484b`; live mainline is the dead-impl
  removal complete cutpoint above.
- Mainline at that tip: `legacy_ic_backtest_route_410_retirement_implemented`.
- Parent: `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174`.
- Silent-window waiver recorded; prior readiness was `EVIDENCE_UNAVAILABLE` /
  `NOT_READY` before waiver.
- Explicit non-actions: no push; no deploy; no Gate unlock; no successor/secondary
  route deletion; no physical delete of `_retired_impl_*`.

## 2026-07-14 Legacy Route Retirement Readiness Local Commit Cutpoint

- Status: `historical` for telemetry/readiness tip
  `c8bcbfec51c4cd5e2f28d9ca5dccb8dc6f191174`; superseded as live mainline by the
  410 retirement cutpoint above.
- Parent: `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
- Verdict at that tip: `EVIDENCE_UNAVAILABLE` / `NOT_READY` (pre-waiver).
- Scope was four files: server telemetry helper, tests, readiness doc, memory.

## 2026-07-14 Legacy Route Retirement Readiness Assessment Cutpoint

- Status: `historical` for the pre-commit worktree assessment; superseded by the
  local-commit cutpoint above once the readiness commit lands.
- Baseline tip assessed: `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
- Verdict: `EVIDENCE_UNAVAILABLE` / `NOT_READY`.

## 2026-07-14 Legacy IC/Backtest Route Inventory Local Commit Cutpoint

- Status: `confirmed` for local inventory commit; later push completed under
  separate authorization to tip `dbe451c756a50028763cf73b4d91ac17ea6716fc`.
  Live next action is retirement readiness, not another inventory commit.
- Parent before inventory commit: `6b4710c9b8218854be98f780fffa8c6d733d4421`.
- Four-file inventory commit content remains the baseline for route dispositions.

## 2026-07-14 Remote Sync Closure Cutpoint

- Status: `historical`. Source tip progressed beyond `6b4710c` to inventory tip
  `dbe451c` on `origin/master`. Do not re-read as the live mainline.

## 2026-07-14 Memory Protocol Adoption Cutpoint

- Status: `confirmed` for local docs-only adoption; push remains `pending`
  (not authorized).
- Mainline: `source_checkpoint_documented_local_pending_push_decision`.
- Checkpoint status: `CHECKPOINT_DOCUMENTED_LOCAL`; scheduler `accepted`.
- Files in this docs-only child commit (exactly two):
  - `docs/project_memory.md` — single project-memory entrypoint; records the
    accepted integration checkpoint and retained verification.
  - `docs/memory_protocol.md` — read/update protocol for durable handoffs; not a
    second state file.
- Parent of the docs-only commit: integration
  `ccb5639de24a3d0a49fabf1ea7cb9fe63c64a697` (tree
  `7b7b2757639d214f31ac0af9f66644babc45d4af`). The docs commit hash itself is
  not inlined here; obtain it from Git history after the commit lands.
- Expected branch state after docs commit: `master` ahead of `origin/master` by
  `7`. Next decision is push only.

## 2026-07-14 Integration Commit Cutpoint

- Status: `confirmed` for local integration commit; push remains `pending`
  (not authorized). The earlier visual-acceptance commit-pending state is
  completed by this cutpoint and must not be read as the current mainline.
- Mainline: `source_checkpoint_committed_pending_memory_docs_decision`.
- Checkpoint status: `CHECKPOINT_COMMITTED_LOCAL`; scheduler `accepted`.
- Commit: `ccb5639de24a3d0a49fabf1ea7cb9fe63c64a697`
  - parent: `cf64eb3e71d414ec45e60ce85c48ca7537cc6682`
  - tree: `7b7b2757639d214f31ac0af9f66644babc45d4af`
  - title: `feat: integrate research UI, formal gate, and factor analysis stack`
  - scope: `70` files, `+20788` / `-1262`
- Branch after commit: `master` ahead of `origin/master` by `6`; index empty vs HEAD.
- Verification carry-forward: full `483 passed, 1 skipped, 11 warnings, 45
  subtests`; focused frontend `13 passed`; Playwright 1440/1024/390 PASS; node
  and staged-diff checks passed pre-commit.
- Gate unchanged fail-closed (`BACKTEST_CREDIBILITY_BLOCKED`; mining /
  optimization / shadow / production / unlock all false).
- Not pushed. Memory docs (`project_memory.md` unstaged, `memory_protocol.md`
  untracked) intentionally excluded from the code commit; next decision is docs
  only.

## 2026-07-14 Visual Acceptance Cutpoint

- Status: `confirmed` for visual checkpoint acceptance; commit remains
  `pending` (not authorized).
- Mainline advanced to
  `source_checkpoint_visual_accepted_pending_commit_decision`; checkpoint
  status `CHECKPOINT_ACCEPTED_VISUAL`; scheduler `accepted`.
- Frozen identity: HEAD `cf64eb3e71d414ec45e60ce85c48ca7537cc6682`; staged
  files `70`; staged tree `7b7b2757639d214f31ac0af9f66644babc45d4af` (from prior
  `33f756b9a51c0e83d64f8d0dc21f166fcf9152c1` via empty-chart fix only on
  `api/static/app.js` and `tests/test_frontend_empty_chart_contract.py`).
- Verification: focused `13 passed`; full
  `483 passed, 1 skipped, 11 warnings, 45 subtests passed`;
  `node --check api/static/app.js` and `git diff --cached --check` passed.
- Browser residual closed: `MANUAL_DAYTIME_CHECK_PENDING` completed via
  authorized Playwright/Chromium headless substitute (in-app Browser Skill
  unavailable). Host report/screenshots under `D:\tmp\browser_qa_20260714_rerun\`
  are ephemeral host evidence, not repository products. Result PASS; only low
  KaTeX CDN font residual with fallback.
- Gate unchanged and fail-closed (`BACKTEST_CREDIBILITY_BLOCKED`; mining /
  optimization / shadow / production / unlock all false). No real restricted
  workload run. No commit, push, or refs update.

## 2026-07-13 Backend Finalization and Frontend Integration Handoff Cutpoint

- Cutpoint status is `confirmed` for backend finalization and `pending` for
  frontend integration and independent checkpoint acceptance.
- Frozen staged tree: `835a21ef2b0e4540ab9e88032325800f865fde9d`; staged file count:
  `66`.
- Full verification in both the current workspace and isolated staged tree:
  `465 passed, 1 skipped, 11 warnings, 45 subtests passed`. Focused NAV/WF/review
  verification: `68 passed, 5 warnings`. Compile/import, staged diff checks,
  and safety scanning passed.
- The checkpoint remains uncommitted. Frontend/backend integration has not
  entered the real repository. The frontend prototype is
  `D:\tmp\frontend_ux_proto_20260713` and is not in the staged tree.
- Formal Browser Skill visual acceptance is pending, and checkpoint acceptance
  is pending. The Gate remains fail-closed; no production or factor-mining
  permission was granted.
- Handoff residual risk: standalone IC/backtest legacy routes still need a
  separately authorized migration or explicit retirement review.

## 2026-07-13 Verification and Commit Scope Cutpoint

- Repair verification was repeated without changing, staging, reverting, or
  committing any code: `python -m pytest -q tests/test_review_fixes.py` passed
  `28`; `python -m pytest -q tests` passed `425 passed, 1 skipped, 45 subtests
  passed`; and `git diff --check` reported only existing CRLF conversion
  warnings.
- Commit-scope isolation was assessed and is pending confirmation, not blocked
  by tests. The late-starting-fund panel fix in `core/ic_engine.py` depends on
  vectorized NAV-factor helpers in the mixed, uncommitted
  `core/factor_utils.py`; the malformed-`is_real` fix depends on the untracked
  `core/extraction/` framework. Neither is safe to present as an independent
  partial-hunk commit relative to `HEAD`.
- No files are staged. Existing user source, data, results, logs, evidence
  packets, and unrelated worktree changes remain preserved. The formal
  credibility Gate is unchanged and remains fail-closed.

## 2026-07-13 Review Finding Remediation Cutpoint

- The review finding that a late-starting fund could enter a NAV factor panel
  before its own `min_nav` history was fixed. Factor and composite-panel writes
  now require each fund's finite NAV count to meet the configured threshold.
- The review finding that a malformed LLM `is_real` object could be truthy and
  enter the policy output was fixed. Only booleans and explicitly recognized
  boolean strings are accepted; all other types become `false`.
- The unused composite-factor `_safe` helper, which always returned zero, was
  removed rather than left as a future silent-failure path.
- Added regression coverage for late-starting fund exclusion and malformed
  `is_real` rejection. `tests/test_review_fixes.py` passed `28`; the project
  test contract `python -m pytest -q tests` passed `425 passed, 1 skipped, 45
  subtests passed`; `git diff --check` and targeted `py_compile` passed.
- The formal credibility Gate remains unchanged. Commit scope isolation is the
  next mainline action; no files have been staged.

## 2026-07-12 Independent Repair Review Cutpoint

- External old-credential deletion was confirmed by the user. The local project
  was separately scanned without reading `.env`; the direct credential-format
  occurrence was redacted from an untracked log and no remaining source-format
  matches were found.
- Independent review confirmed and repaired four defects before acceptance:
  flat Hurst inputs now use a finite default; a missing interior monthly point
  no longer suppresses an observed drawdown; incompatible cache axes now reject
  incremental builds rather than preserving partial old panels; and GP cache
  axis validation now occurs before any factor file write.
- Verification passed: `python -m pytest -q tests` reported `423 passed, 1
  skipped, 45 subtests passed`; `tests/test_review_fixes.py` reported `26
  passed`; `git diff --check` and targeted `py_compile` passed.
- A repo-root pytest invocation collected vendored `_libs` tests and failed on
  their missing optional `nose_parameterized` dependency. That is outside the
  project test contract and does not affect the `tests/` result above.
- Review status is `REVIEW_PASSED_PENDING_SCOPE_ISOLATION`. The worktree still
  contains unrelated source, document, data, and result changes, so no commit
  has been staged. The formal credibility Gate is unchanged.

## 2026-07-12 Repair Verification Cutpoint

- Corrected the focused test contract: a true zero-Spearman sample, approximate
  float comparison, standard-sector validation, a price-moving staggered-start
  cash case, and source-only credential scanning that does not read `.env`.
- `scripts/ic_all_sources.py` now treats calculation failures as invalid rather
  than real zero IC, filters non-finite observations, compounds monthly returns,
  aligns each month-end market factor with the next month's return, and does not
  attach a fake panel IC to time-series factors.
- Provider-specific keys now route through `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, and `DEEPSEEK_API_KEY`; the active provider may still use
  `LLM_API_KEY` as its generic fallback. Weekly and monthly news reports now use
  the same provider-aware model resolver as item analysis.
- Added focused checks for market-factor chronology, zero-versus-invalid IC,
  provider-specific key selection, and the per-factor cache/API status contract.
- Verification passed: focused repair set `26 passed`; expanded acceptance set
  `87 passed, 1 skipped`; full suite `411 passed, 1 skipped, 45 subtests passed`;
  `git diff --check` clean; actual eligibility stayed research-only and
  production/Gate flags stayed blocked/false.
- No commit or staging was performed because the worktree contains unrelated
  changes and independent review plus external credential-rotation confirmation
  remain pending.

## 2026-07-12 Research-Only Policy Boundary

- The current policy separates execution scope from credibility. Existing local
  inputs may be used for a bounded internal research-only calculation when the
  eligibility checker returns `RESEARCH_BACKTEST_ELIGIBLE` and every input row
  is explicitly marked with `research_only=true` and a recognized NAV/return
  basis. Local presence is not treated as proof of source permission,
  retention rights, or redistribution rights; R-02 remains `not_established`.
- `RESEARCH_BACKTEST_ELIGIBLE` does not approve AkShare, local libraries, an
  adjusted NAV source, or a credible total-return basis. The credibility state
  remains `BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_source_approved=false`,
  and all factor/optimization/shadow/production flags remain false.
- Research-only scope must state fund/date coverage, NAV basis, missing-data
  handling, and `research_only=true`; missing or unit-only rows cannot be
  silently dropped. No network fetch, backfill, source approval, evidence
  retention, redistribution, factor mining, optimization, shadow, production,
  or new `data/**` / `results/**` write is authorized by this boundary.
- The next mainline implementation step is a separately scoped local
  research-only calculation or read-only checker work. It must not be called a
  credible, production-grade, or approved backtest and cannot clear any
  existing source or Gate blocker.
- The 2026-07-12 read-only default-input check returned
  `status=RESEARCH_BACKTEST_ELIGIBLE`, `eligible_for_research_backtest=true`,
  `eligible_for_production_backtest=false`, and
  `gate_status=BACKTEST_CREDIBILITY_BLOCKED`. The snapshot contains 1,986
  research-only rows, 3 complete positive `acc_nav` rows, 1,977 unit-only
  degraded rows, and 6 frozen-universe missing-NAV codes
  (`026207`, `026247`, `026292`, `026439`, `026647`, `026704`). This is an
  eligibility classification only; no strategy calculation or result artifact
  was run or written.

## 2026-07-12 PDF Skill Documentary Review Completion Cutpoint

- The browser PDF plugin remains unusable for text extraction, but this is no
  longer the project blocker. Under the user's explicit direction, the
  approved `pdf:pdf` skill read the fixed official PDF URLs as bounded
  in-memory streams with `pypdf`; no PDF was written to the repository, retained
  as an artifact, hashed, or added to an evidence packet.
- Parsed official materials were: `012922` contract (119 pages), updated
  prospectus, C-RMB product summary, custody agreement; `021842` contract (91
  pages), updated prospectus, C-RMB product summary, C-class amendment notice,
  and 2026 overseas-holiday notice.
- Established documentary clauses include: class-specific NAV identity and
  cumulative NAV disclosure; RMB/USD class relationship and FX conversion;
  shared investment and FX-conversion cost treatment; QDII open-day and
  overseas-market closure rules; valuation/publication timing; cash
  distribution and reinvestment rules; class-conversion restrictions; document
  update cadence; valuation-error correction; `021842` C-class effective date
  `2024-07-25`; and dated 2026 holiday applicability for `021842`.
- Documentary status is now: `R-01=partial`, `R-02=not_established`,
  `R-03=partial`, `R-07=partial`, `R-08=partial`, `R-09=not_established`,
  `R-10=partial`, `R-12=partial`. The full page-level excerpts and URLs are in
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
- Remaining blockers are explicit method-specific automation/processing/
  retention rights; official machine-readable NAV/event schema and source
  behavior; historical `first_visible_datetime` and revision/as-of semantics;
  inception-to-cutoff completeness and authoritative no-event proof; and a
  computationally closed QDII FX anti-double-counting rule.
- No NAV/event interface, API, crawler, automated pagination, data/result write,
  packet assembly, source approval, backtest, Gate mutation, factor mining,
  optimization, shadow, or production flow occurred.
- Formal state is unchanged: `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `source_approval_status=not_approved`, `adjusted_nav_source_approved=false`,
  `BACKTEST_ELIGIBILITY_BLOCKED`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Next mainline action is limited to resolving the remaining documentary
  blockers or executing the separately recorded bounded research-only path.
  Do not collect NAV/events, retain evidence, approve a source, run a credible
  or production backtest, or unlock any downstream research/production flow.

## 2026-07-12 Official Content Review Resume Cutpoint

- Browser access is now working for the bounded official-source review. The
  resumed execution reached the fixed E Fund `012922`, Franklin Templeton
  Sealand `021842`, and CSRC `006373`/public-fund pages through the permitted
  browser boundary.
- The docs-only addendum is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
  It records current page identity, visible NAV field labels, official
  disclosure-directory metadata, the CSRC legal declaration, and the remaining
  fail-closed gaps.
- The `012922` current contract PDF opened in the browser viewer and showed a
  119-page document, but the supported page DOM exposed no readable PDF text
  layer. No PDF body clause, source file, webpage copy, screenshot, hash, or
  evidence ID was retained through that browser-only path.
- At the user's direction, the approved `pdf:pdf` skill then read the fixed
  official PDF URLs as bounded in-memory streams using `pypdf`, without writing
  or retaining source files. It parsed the `012922` contract (119 pages),
  `021842` contract (91 pages), both updated prospectuses, both C-RMB product
  summaries, the `012922` custody agreement, the `021842` C-class amendment
  notice, and the 2026 overseas-holiday notice.
- The document review now establishes contract-level clauses for NAV identity,
  open-day/overseas-market timing, valuation/publication timing, RMB/USD class
  relationships, FX conversion relationships, distributions, conversion
  restrictions, document-update cadence, valuation-error correction, and the
  dated `021842` C-class effective date. It does not establish machine-readable
  schema behavior, historical first-visible, complete inception-to-cutoff
  coverage, authoritative no-event semantics, or method-specific
  automation/retention rights.
- The resumed review established browser reachability, partial source
  identity/field-label facts, and the document clauses recorded in the report.
  It did not establish automation/retention rights, official machine-readable
  schema semantics, historical first-visible/revision rules,
  completeness/no-event semantics, or computationally closed QDII FX treatment.
- No NAV/event interface, API, crawler, automated pagination, download,
  fallback network method, packet assembly, data/result write, source approval,
  backtest, or Gate mutation occurred.
- Formal state remains unchanged: `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `source_approval_status=not_approved`, `adjusted_nav_source_approved=false`,
  `BACKTEST_ELIGIBILITY_BLOCKED`, `BACKTEST_CREDIBILITY_BLOCKED`,
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Next mainline action is limited to the remaining documentary blockers:
  explicit method-specific rights, official machine-readable schema and source
  behavior, historical visibility/revision semantics, completeness/no-event
  proof, and computationally closed QDII FX/anti-double-counting treatment.
  Do not proceed to source approval, evidence retention, NAV/event collection,
  backtest, factor research, optimization, shadow, or production flow.

## 2026-07-12 Superseded PDF Body Access Blocker Cutpoint

- The official `012922` contract PDF remains visible in the native browser PDF
  viewer, but its supported page DOM has no readable text layer. Standard PDF
  page-fragment navigation also failed to expose a usable text view, and the
  screenshot channel timed out during a second-page positioning attempt.
- An internal viewer-address workaround was rejected by the browser safety
  policy. No raw CDP route, alternate browser surface, download, network
  fetch, local PDF parser, or third-party conversion was attempted.
- At that cutpoint the remaining blocker was the permitted browser's PDF-body
  reading capability. Do not reinterpret that historical browser-plugin failure
  as a source-content finding.
- Runtime restoration checks found the current Desktop executable at
  Chromium version `150.0.7871.101`, installed WebView2 version
  `150.0.4078.65`, caller CLI `codex-cli 0.143.0`, and only
  `visibility`/`viewport` browser capabilities. A fresh PDF tab still
  had an empty DOM, zero observable page assets, and a screenshot timeout.
  This is not a stale-tab or old-install issue.
- This cutpoint was superseded later the same day when the user authorized the
  `pdf:pdf` skill path and the fixed official PDFs were read as bounded
  in-memory streams. Formal project state remains unchanged; source approval,
  evidence retention, NAV/event collection, backtest, factor research,
  optimization, shadow, and production remain prohibited.

## Tonight Pause - Browser Runtime Repair Cutpoint

- 2026-07-11 work is paused for the night. Do not continue the official
  content review, evidence retention, packet assembly, probe, source approval,
  backtest, factor research, optimization, shadow, or production flow tonight.
- The official content review remains unexecuted at the source-content level.
  Both the original attempt and a fresh-session retry failed before any
  JavaScript or external navigation with
  `codex/sandbox-state-meta: missing field sandboxPolicy`. No official URL or
  PDF body was opened, and no alternative network method was used.
- Runtime diagnosis confirmed a component mismatch: the `node_repl` binding
  points to Codex Desktop CLI `0.133.0`, while the current caller CLI is
  `0.143.0` and the observed sandbox command component is `0.144.1`. This is
  the current browser-runtime blocker; it is not a finding against E Fund,
  Franklin Templeton Sealand, CSRC, or their source content.
- The official Codex Desktop update flow has been started through
  `ChatGPT Installer.exe`, but the installer is still awaiting interactive
  completion. No updated Desktop component or successful browser verification
  has been confirmed. Do not describe the runtime as repaired yet.
- Global configuration was backed up outside the repository at
  `C:\Users\32427\.codex\config.toml.pre-codex-desktop-update.20260711-230900.bak`.
  The original config was not modified during that step.
- A separate Microsoft Store cache issue was observed, but Store cache reset
  is not currently authorized and is not part of the next mainline action.
  The separate broken `ponytail-local` marketplace manifest is also not a
  proven cause of the browser failure and must not be changed as part of the
  mainline without a separate decision.
- Next-session resume order: finish the official Codex Desktop installer;
  restart only the affected Codex Desktop processes; verify compatible
  Desktop/CLI/`node_repl` components; require
  `nodeRepl.write("node-repl-ok")` to succeed; then verify Browser bootstrap
  and one bounded navigation to the `012922` official E Fund page. Only after
  those checks pass may the already authorized official terms/schema/document
  content review be re-invoked.
- Formal project state is unchanged: `evidence_received=no`,
  `evidence_complete=no`,
  `real_source_packet_status=REAL_SOURCE_PACKET_NOT_SUBMITTED`,
  `read_only_evidence_probe_eligible=false`,
  `source_approval_status=not_approved`,
  `adjusted_nav_source_approved=false`, `BACKTEST_ELIGIBILITY_BLOCKED`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.

## Official Content Review Execution Cutpoint

- Authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` was executed within
  its fixed `official_source_terms_schema_document_content_review_only` scope.
  The docs-only report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/official_source_terms_schema_document_content_review.md`.
- The required browser runtime failed before external navigation because the
  restricted environment lacked required sandbox metadata. No official URL,
  webpage, document page, PDF body, terms page, schema/help page, or data
  interface was actually visited. The fixed intended E Fund, Franklin Templeton
  Sealand, and CSRC URLs are listed as `access_blocked` in the report.
- Consequently, terms/access/retention rights, schema/field/pagination/error/
  revision behavior, QDII chronology, historical `first_visible`, completeness,
  authoritative no-event semantics, document-level NAV/distribution/conversion
  clauses, and RMB FX/anti-double-count treatment are `not_established`.
  Pre-existing metadata identity mapping is only `partial`; `021842 -> 006373
  -> 2030-1040` is not extended to unread substantive clauses, and `012922`
  parent code remains `not_established`.
- Hard blockers remain browser access, explicit method-specific rights, official
  versioned schema and source behavior, historical visibility/revision
  semantics, complete coverage/no-event proof, QDII FX treatment, and all
  fixed-document substantive clauses. No fallback network method is authorized
  for this review. The next decision is whether to restore permitted browser
  access and issue a new bounded review invocation; no source-content retention
  or packet work follows from this report.
- This report is not frozen evidence. `evidence_received=no`,
  `evidence_complete=no`, and
  `real_source_packet_status=REAL_SOURCE_PACKET_NOT_SUBMITTED` are unchanged.
  Source approval remains `not_approved`,
  `adjusted_nav_source_approved=false`, both backtest states remain blocked,
  and `read_only_evidence_probe_eligible=false`.
- All Gate and allowed flags remain unchanged: `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.

## Official Content Review Authorization Cutpoint

- Active authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` is recorded
  in `minimum_real_source_evidence_packet_official_content_review_authorization.md`.
  Its fixed scope is `official_source_terms_schema_document_content_review_only`.
  This round created the authorization record only; no online content review
  has been executed.
- A future separately invoked task may temporarily use public browser pages
  within the allowed Chinese CSRC disclosure platform, the official websites
  of 易方达基金 and 国海富兰克林基金, and lawful publisher pages directly linked by
  those official pages. It may read official HTML, terms, help, copyright and
  field explanations, and directly linked PDF body text solely to make a
  docs-only report. Search engines, aggregators, mirrors, third-party data
  providers, AkShare, Tushare, and local libraries remain inadmissible.
- Fixed objects are `012922` (易方达全球成长精选混合(QDII)人民币C), `021842`
  (国富全球科技互联混合(QDII)人民币C), and confirmed parent `006373` for
  `021842`. The parent-fund code for `012922` can be recorded only when
  official content explicitly supports it; no inference, additional fund, or
  batch/full-fund expansion is authorized.
- The future report may assess documentary prerequisites for R-01 through
  R-03, R-07 through R-10, and R-12: method-specific access and retention
  rights; schema/field/pagination/error/revision semantics; QDII chronology
  and historical `first_visible`; completeness and authoritative no-event
  semantics; FX and anti-double-count rules; and deterministic event-order
  inputs. Every conclusion must be `established`, `partial`, or
  `not_established`; missing or ambiguous support remains fail-closed.
- Expected output is docs-only: access/retention, schema/field/pagination/
  error/revision, and two-pilot applicability matrices; historical visibility,
  completeness/no-event, and FX findings; short necessary quotations with
  section/page, official URL, displayed date, observation time, and scope;
  plus remaining hard blockers and a fail-closed conclusion. It cannot mark a
  contract row passed or create an `evidence_id`.
- The authorization still prohibits saving/submitting source files, webpages,
  screenshots, complete text, frozen evidence, SHA-256, evidence repositories,
  data-interface calls, API/curl/crawler/batch collection, credentials or
  technical-limit bypass, packet/manifest/CSV/raw/normalized/candidate/pilot
  NAV artifacts, `data/**` or `results/**` writes, transform/checker/pytest/
  pipeline/backtest execution, approvals, and any mutation of
  `execution_score`, `buy_amount`, Gate, or allowed flags.
- Formal state is unchanged: `assembly_plan_approved=true`,
  `evidence_received=no`, `evidence_complete=no`,
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`; source approval remains
  `not_approved`, `adjusted_nav_source_approved=false`, both backtest states
  remain blocked, and `factor_mining_allowed`, `optimization_allowed`,
  `shadow_allowed`, `production_allowed`, and `gate_unlock` remain false.
  This authorization does not change the prior discovery-only assembly scope.

## Official Source Discovery Agent Workflow Cutpoint

- The `012922` / `021842` official-source discovery was performed by three
  agents, not by a collector script, crawler, batch downloader, NAV fetcher, or
  reusable software pipeline. Two agents independently inspected each fund's
  allowed official pages; a third agent designed the shared evidence layers and
  scale-out rules. The root agent reviewed, indexed, committed, and pushed the
  combined results.
- No script currently automates this discovery. Do not tell the user that a
  batch collector exists. A future script requires separate authorization for
  its actual access and retention method, then implementation review against
  the agent-verified pilot outputs.
- Added `official_source_agent_discovery_workflow.md` as the standard reusable
  method. The topology is two parallel fund-discovery agents plus one shared
  governance agent. Fund agents own separate output files and do not commit;
  the governance agent owns evidence layering, reuse, gap and scale-out logic;
  the root owns cross-checking, index/README/memory, staging, commits, and push.
- The fixed workflow commit is
  `0795333e27fc03412bdbde8c1b2eae0e5bcf8552` (`docs: add official source
  agent workflow`); it contains only the workflow, `packet_index.md`, and the
  packet `README.md`.
- Each run freezes exact codes, allowed official domains, allowed metadata
  fields, prohibited actions, and output paths before delegation. Unsupported
  mappings or semantics stay `not_established`; agents must not infer them from
  adjacent codes, names, page structure, publication dates, current empty
  lists, record counts, or third-party data.
- Evidence reuse is hierarchical: source/company/parent references are reused
  only for their exact claim, version, scope, and effective interval;
  share-class identity and event facts remain specific. For a future fund under
  an already-covered company/parent, dispatch a delta-only agent rather than
  repeating the full legal-document search.
- Efficiency rule: check the shared-layer report first, then choose exactly one
  of source/company discovery, parent/share-class delta discovery, or event-only
  discovery. Human review is reserved for ambiguous mappings, unusual FX,
  special clauses, and complex company actions.
- Quality gates require official citations for every mapping edge; page/record
  counts are not completeness; empty listings are not no-event proof; document
  titles are not verified document contents; publication dates are not
  historical first visibility; public access is not retention permission; and
  discovery metadata is not packet evidence.
- The workflow itself is process documentation and grants no new permission.
  Current authorization and formal blocked/false states remain unchanged.

## Official Source Metadata Discovery Deliverables Cutpoint

- Under authorization `AA-20260711-OFFICIAL-DISCOVERY-01`, three docs-only
  discovery deliverables are complete:
  `official_source_metadata_012922.md`,
  `official_source_metadata_021842.md`, and
  `official_source_shared_evidence_layers.md`.
- The fixed discovery-deliverables commit is
  `c26578727478799fe5970771b5e507fe4fee447a` (`docs: add two-pilot official
  source metadata`); it contains only
  the three discovery reports, `packet_index.md`, and the packet `README.md`.
- `012922` official E Fund metadata establishes the exact C RMB share-class
  identity, inception date, official discovery pages, and selected contract,
  prospectus, product-summary, and custody-agreement link metadata. Its
  parent-fund code and classification code remain `not_established`; neither
  was inferred.
- `021842` official Franklin Templeton Sealand and CSRC metadata establishes
  `021842 -> 006373 -> fundId 5717 -> classification 2030-1040`, plus selected
  official document-link metadata. Previously observed page/record counts and
  a current "no data" distribution listing are discovery context only, not NAV
  completeness or authoritative no-event evidence.
- The shared-layer report separates reusable data-source, fund-company, and
  parent-fund metadata from share-class and event-specific facts. It confirms
  that legal documents should not be collected again for every share class;
  reuse must still be claim-, version-, scope-, and effective-period-specific.
- Discovery-stage `metadata_reference_id` values are not packet `evidence_id`
  values. No webpage or PDF content was retained, no SHA-256 was produced for
  source content, no NAV/event interface was called, and no evidence was
  received.
- Shared blockers remain: explicit access/retention rights; official
  field/schema, pagination, revision, withdrawal, and error semantics;
  historical `first_visible_datetime`; inception-to-cutoff completeness;
  authoritative no-event semantics; FX basis; and frozen provenance.
- Formal state remains `ASSEMBLY_PLAN_APPROVED`,
  `assembly_plan_approved=true`, and `assembly_authorized=true` only within
  `official_source_metadata_discovery_only`; `evidence_received=no`,
  `evidence_complete=no`, `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`. Source approval and all
  Gate/allowed flags remain false/blocked.
- The next decision is whether to issue a separate bounded authorization for
  official source terms/schema/document-content review. Current authorization
  does not permit downloading/retaining content, inspecting PDF content,
  collecting NAV/events, creating packet artifacts, or running any validation,
  transform, test, pipeline, or backtest.

## Official Source Metadata Discovery Authorization Cutpoint

- Authorization `AA-20260711-OFFLINE-INTAKE-01` is withdrawn by
  `minimum_real_source_evidence_packet_assembly_authorization_withdrawal.md`.
  Withdrawal reason: 手工逐基金投递不可扩展，改为官方来源分层发现. No evidence
  was received or read, and no packet was created under the withdrawn
  authorization.
- Active authorization `AA-20260711-OFFICIAL-DISCOVERY-01` is recorded in
  `minimum_real_source_evidence_packet_official_source_discovery_authorization.md`.
  Its sole scope is `official_source_metadata_discovery_only` for pilots
  `012922` (易方达全球成长精选混合(QDII)人民币C) and `021842` (国富全球科技互联混合(QDII)人民币C),
  including parent fund `006373` for `021842`.
- The source boundary is limited to the 中国证监会资本市场统一信息披露平台, the
  official websites of 易方达基金 and 国海富兰克林基金, and legal-publisher pages
  directly referenced by those official sources. No aggregator, mirror,
  third-party provider, API, or local library is authorized.
- The active authorization permits public-page metadata discovery only: query
  the fixed codes and parent codes; record title, publication date, official
  URL, PDF URL, classification, and applicability; establish only
  official-evidence-supported `share_class_code -> parent_fund_code ->
  classification_code` mappings; distinguish data-source, fund-company,
  parent-fund, share-class, and event evidence; and record stated license,
  retention right, `first_visible`, authoritative no-event semantics, and
  completeness gaps.
- It does not permit downloading or retaining PDFs/webpage copies; NAV or
  corporate-action interface calls; bulk collection; `data/**` or `results/**`
  writes; packet/manifest/CSV/raw/normalized/candidate artifacts; transform,
  checker, pipeline, test, or backtest execution; inference of a missing
  license, retention, visibility, no-event, or completeness fact; source
  approval; or Gate unlock.
- `ASSEMBLY_PLAN_APPROVED` and `assembly_plan_approved=true` remain unchanged
  for plan commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` and blob
  `e6844901dcd9100459a2daf2861e76ca2d7c2840`. The current authorization state
  is `assembly_authorized=true` only within
  `official_source_metadata_discovery_only`.
- Formal state remains `evidence_received=no`, `evidence_complete=no`,
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`. Source approval remains
  `not_approved`; `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`,
  `production_allowed=false`, and `gate_unlock=false`.
- Only next step: under the active authorization, automatically establish the
  two-pilot official-source metadata directory and shared evidence-layer
  report. Do not download materials or collect NAV.

## Superseded Bounded Offline Intake Authorization Cutpoint

- Historical authorization `AA-20260711-OFFLINE-INTAKE-01` was recorded in commit
  `8838ff6355493c53a3261f11169ec51ab5299732` (`docs: authorize bounded
  offline evidence intake`).
- Its former scope was `offline_intake_only` for pilot share classes `012922` and `021842`.
  The exact authorized input root is
  `D:\tmp\real_source_evidence_inbox\AA-20260711-OFFLINE-INTAKE-01`. The
  authorization expires at `2026-07-18T23:59:59+08:00` unless invalidated
  earlier.
- The authorization binds approved plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688`, independent PASS review commit
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c`, and formal closeout commit
  `1aca06767cbe4426ae1ebf56f578dd0af10ccf65`. The approved plan blob remains
  `e6844901dcd9100459a2daf2861e76ca2d7c2840`.
- The former `assembly_authorized=true` applied only to bounded receipt
  accounting for user-supplied offline materials under `offline_intake_only`.
  It is now withdrawn and grants no current permission.
- No evidence has been received, inspected, read, hashed, copied, or assembled.
  `evidence_received=no`, `evidence_complete=no`, the packet remains
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`.
- Source approval remains `not_approved`; no adjusted NAV source is approved;
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain;
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- This authorization-record task did not create or inspect the inbox and did
  not execute intake. It created no packet directory, raw/normalized/candidate
  artifact, manifest, CSV, allowlist, sample, or NAV file and made no API,
  network, probe, fetch, backfill, `data/**`, or `results/**` action.
- At the time of its historical record, the only next step was to wait for the
  user to manually provide offline materials. That workflow is withdrawn and
  superseded by `AA-20260711-OFFICIAL-DISCOVERY-01`.
- The authorization becomes invalid at expiry, upon user withdrawal, any plan
  byte change, invalidation of the PASS or closeout, any operation outside
  `offline_intake_only`, or any unapproved pilot, route, input-root, or scope
  change.

## Assembly Plan Formal Approval Cutpoint

- 2026-07-11 independent formal closeout approves only the evidence-packet
  assembly method frozen in plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` after independent PASS review
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c`.
- Formal closeout commit:
  `1aca06767cbe4426ae1ebf56f578dd0af10ccf65` (`docs: close real-source
  assembly plan status`). The closeout touched only the new formal-closeout
  record, `packet_index.md`, and the packet `README.md`.
- Formal transition:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` ->
  `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true`.
- Approval scope is the assembly-method design only. `assembly_authorized=false`;
  evidence has not been received or assembled; the actual packet remains
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`; and
  `read_only_evidence_probe_eligible=false`.
- `REAL_SOURCE_CONTRACT_APPROVED` remains unchanged. Source approval remains
  `not_approved`; no adjusted NAV source is approved; both backtest states stay
  blocked; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, `production_allowed=false`, and `gate_unlock=false`.
- Only next step: separately request an explicit, bounded assembly
  authorization. Real evidence assembly must not begin before that separate
  authorization. A future assembly authorization would permit only offline
  assembly under the approved plan and would not establish packet admission,
  probe eligibility, execution authorization, source approval, adjusted NAV
  approval, real-backtest authorization, or Gate clearance.
- This closeout performed no real evidence collection, receipt, or assembly; no
  API, network/endpoint probe, fetch, backfill, third-party import validation,
  test, checker, pipeline, transform, or backtest; and no `data/**` or
  `results/**` write. It did not change `execution_score` or `buy_amount`.
- The plan body was not modified. Its working-tree and fixed-commit blob at
  closeout were both `e6844901dcd9100459a2daf2861e76ca2d7c2840`.
- Any later byte change to the plan immediately invalidates this approval,
  returns the plan to `ASSEMBLY_PLAN_REVIEW_READY`, and requires a new fixed
  plan commit, independent design review, and independent formal closeout.

## Minimum Real-Source Evidence Packet Contract Cutpoint

- 2026-07-11 second independent Sol design re-review of fixed assembly-plan
  commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` is recorded in
  `b117b176e250b952aee0add4e97f2ba72ba8cc8c` (`docs: second review real-source
  assembly plan`). Touched only the second-review report and `packet_index.md`.
- Verdict: **PASS**. F-01 through F-07 are **CLOSED**. New required findings: 0.
  New advisory findings: 0.
- Landing state from this design re-review only:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`.
  `assembly_plan_approved` remains **false**. This review does **not** set
  `ASSEMBLY_PLAN_APPROVED`, `assembly_authorized`,
  `read_only_evidence_probe_eligible=true`, or any Gate/allowed flag.
- Prior first independent review
  `462966e1103f4be7af65bcf05d1ae67aa8a932f4` of `1cc0617...` remains the
  historical `PASS_WITH_REQUIRED_CHANGES` record; current plan status is driven
  by the second re-review of `6f6c24a`.
- Only next step: a **separate** independent formal closeout may set
  `ASSEMBLY_PLAN_APPROVED` for exact plan commit
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` if plan bytes are unchanged and this
  design-review PASS remains valid. Do not assemble real evidence, submit a
  packet, or discuss/execute a probe until formal closeout and a later separate
  assembly authorization exist.
- Formal status after this re-review:
  `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`;
  `assembly_plan_approved=false`;
  `REAL_SOURCE_CONTRACT_APPROVED` (contract baseline still
  `e2e11a126210d84d47ffd8efd72955e9b68a9167`);
  `REAL_SOURCE_PACKET_NOT_SUBMITTED`;
  `read_only_evidence_probe_eligible=false`;
  `BACKTEST_ELIGIBILITY_BLOCKED`; `BACKTEST_CREDIBILITY_BLOCKED`;
  `factor_mining_allowed=false`; `optimization_allowed=false`;
  `shadow_allowed=false`; `production_allowed=false`; `gate_unlock=false`.
- This re-review window ran no API, network/endpoint probe, fetch, backfill,
  sample generation, pytest, checker, pipeline, transform, backtest, or
  `data/**` / `results/**` write. Assembly-plan body and first independent review
  report were not modified.
- 2026-07-11 assembly-plan F-01..F-07 revision candidate frozen in
  `6f6c24af4478809dbbf71c88c5461e0da8ffe688` (`docs: revise real-source assembly
  plan`). Touched only
  `minimum_real_source_evidence_packet_assembly_plan.md` and `packet_index.md`.
- Prior independent Sol design review
  `462966e1103f4be7af65bcf05d1ae67aa8a932f4` of fixed plan commit
  `1cc0617e8c1d0cbe83fe151378b4ca98171427c4` was
  `PASS_WITH_REQUIRED_CHANGES`; that historical baseline is superseded for
  current plan design status by the second re-review PASS above.
- 2026-07-11 synthetic contract-mechanics documentation closeout is complete.
  The final synthetic review and index closeout commits are `44a1a4b` and
  `7746214`.
- `packet_index.md` and
  `total_return_transform_toy_final_code_review.md` now record final synthetic
  review `PASS`: `49 passed`, `45 subtests passed`, 4,000 positive property
  cases, 1,250 negative property cases, and common QDII chronology
  `economic <= publication <= visible <= observation` including no-valuation
  holiday states.
- This closes only synthetic contract mechanics. It does not approve a real
  source, transform, adjusted NAV, backtest, strategy input, or Gate action.
- Added
  `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract.md`
  as the pre-probe admission contract for the official unit NAV plus official
  corporate-action candidate route.
- The contract requires, before any later probe is considered: legal publisher
  and upstream authority; exact endpoint/file/archive identity; permission for
  the actual access and evidence-retention method; source/schema/document and
  wrapper versions; official unit NAV semantics; complete distribution and
  split/conversion semantics; immutable corrections and as-of history; QDII
  economic/publication/first-visible/observation timing; single-count FX;
  authoritative inception-to-cutoff enumerability or no-event semantics; and a
  deterministic bounded no-write probe design.
- Core rule: a probe may verify documented behavior but may not discover or
  invent permission, publisher identity, economic field/event semantics,
  historical first visibility, revision history, or completeness rules.
- Minimum pilots remain `012922` and `021842` for future review scope only.
  This contract provides no real sample and approves neither fund nor source.
- The fixed contract baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`
  passed its fourth independent review in `d3c6966812cf269fae4c985082ca17b6f6d14d20`.
  N-01 and F-01 through F-07 are `CLOSED`; new required findings are zero.
- Formal contract status is now `REAL_SOURCE_CONTRACT_APPROVED` via formal
  closeout commit `ff24762ee35f81c4702eba4d2a27ca5021066c5b`. The reviewed
  normative baseline remains `e2e11a126210d84d47ffd8efd72955e9b68a9167`. The
  fourth-round `PASS` and this closeout approve contract design only; they are
  not source, packet, probe, transform, adjusted NAV, backtest, strategy-input,
  or Gate approval.
- Actual packet status remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`, and
  `read_only_evidence_probe_eligible=false`.
- Ordered status:
  1. Complete: synthetic contract mechanics.
  2. Complete: minimum real-source contract design and four independent
     reviews.
  3. Complete: formal contract status closeout
     (`REAL_SOURCE_CONTRACT_APPROVED`).
  4. Complete for design re-review only: assembly-plan revision
     `6f6c24af4478809dbbf71c88c5461e0da8ffe688` second independent Sol review
     `PASS` -> `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; formal plan
     closeout still required separately; do not execute a probe.
  5. Then: after formal plan approval and separate assembly authorization,
     submit the real evidence packet.
  6. Then: independent packet admission review.
  7. Only after packet `PASS` may bounded probe eligibility be discussed.
  8. Probe execution still requires a separate, bounded, explicit authorization.
  9. After adjusted NAV and backtest Gate clearance, GP/RF factor research may
     be considered.
  10. RF remains only a research challenger after IC/IR prefilter and does not
      enter `buy_amount`.
- Currently forbidden: no GP, GA, or random-forest runs; no factor mining or
  optimization; no API or endpoint probe; no fetch, backfill, or real sample
  generation; no transform, checker, pipeline, or backtest; no `data/**` or
  `results/**` writes; no change to `execution_score` or `buy_amount`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

## Daily Signal Pipeline

- Stable daily entry is `python scripts\daily_pipeline.py signals --signals-only --signal-fund <fund> --fast-daily`.
- This entry is for "latest available NAV signal refresh", not "today's real-time market quote".
- For 012922 and 021842, the latest known NAV date during validation was 2026-07-02.
- Do not run full `daily_pipeline`, `daily_fetch`, `market_fetch.py`, LLM/news flows, or A-share full backfill unless the user explicitly asks.
- Do not use `git add -A`; keep future commits narrow and review staged files explicitly.

Confirmed commits:

- `f58caff Add signals-only signal pipeline mode`
- `33de7ad Clarify daily fetch signal boundaries`
- `5cdbada Guard stale optional market data merges`
- `c0bc241 Add fund signal argument baseline`

## Daily Signal Math Contract

- `docs\daily_signal_math_contract.md` is the authoritative contract for daily signal math definitions.
- Daily DCA uses high score = buy more; T-trading uses low score = buy/add and high score = sell/reduce.
- Do not directly reuse daily `execution_score` as a T-trading input.
- `resonance_score` is a legacy factor input and may affect `buy_amount` through `score -> execution_score -> buy_amount`.
- TFR, A-share market state, and GP/GA currently do not affect `buy_amount`.

## Research-Only DCA To T Bridge

- `scripts\research_dca_t_bridge.py` is research-only.
- It transforms `dca_execution_score` into `research_t_score = 100 - dca_execution_score`.
- `research_t_score` may be passed to `run_t_trading(..., t_scores=...)`.
- It must not affect `daily_strategy`, `buy_amount`, production trading, or shadow mode.
- Smoke run for 012922 produced no trades; this validates plumbing only, not strategy efficacy.
- Trigger coverage diagnostics are research-only and may be written under `results\research\dca_t_bridge_diagnostics`.
- Diagnostics may report score distribution, buy/sell trigger coverage, NAV/score date coverage, and a direct no-trade cause label. They must not be treated as return evidence or production approval.
- Threshold grid runs are research-only offline diagnostics. They may compare T buy/sell thresholds for trigger coverage, trade count, exposure, turnover, drawdown, and return noise, but must not record recommended thresholds or production advice.
- Scale sanity runs are research-only offline diagnostics. They may vary initial cash, T base buy amount, explicit buy/sell cost bps, and already selected threshold pairs to check whether tiny returns are amount-scale noise, cost sensitivity, or min-buy / position-cap effects. They must not record recommended thresholds, production settings, or shadow-mode candidates.
- T backtest signal/execution date separation is required: `t_scores` are aligned by `signal_date`, signals may only use information visible before `signal_date`, and actionable T signals execute on the next available NAV date for that fund.
- DCA-to-T bridge/grid/scale-sanity return outputs produced before the T signal/execution separation fix are pre-fix and not execution-realistic. They need to be rerun before any return, drawdown, turnover, or scale conclusion is cited.
- This fix scope is limited to research/backtest timing integrity. It does not change `daily_strategy` production `buy_amount`, production daily signals, shadow mode, factor mining, or parameter optimization.

### Post-Fix DCA To T Rerun

- After `ac84257`, T backtests execute signals on the next available NAV date.
- Post-fix diagnostics for 012922 over 2026-01-01 to 2026-06-30 still show no default entry trigger: buy 0/113, sell 7/113, n_trades=0.
- Post-fix threshold grid produced trades in 16/16 combinations, n_trades 57-108, total_return 0.00408% to 0.09076%, max_drawdown -0.03592% to -0.00166%.
- Post-fix scale sanity produced trades in 81/81 combinations, total_return 0.000395% to 12.1299%, max_drawdown down to -2.9433%.
- The evidence remains research-only. Returns are mainly threshold/exposure/scale effects, not production-ready alpha.
- Do not enter factor mining, parameter optimization, shadow mode, or production based on this result.

## Backtest Integrity Follow-Up Priorities

- After the T-trading cost/constraint foundation, the next priority remains backtest framework integrity. Do not start factor mining, parameter optimization, shadow mode, or production wiring until the remaining High findings are addressed or explicitly accepted as research-only limitations.
- Remaining high-priority repair areas are adjusted/accumulated NAV data coverage, real fund constraint coverage, real business-day/QDII fund-rule settlement calendars, locked baselines, and portfolio-level validation.
- Current portfolio/accounting math is credible only inside the declared research/backtest contracts: signal/execution separation, fixture settlement lag, confirmed positions, pending subscriptions, pending redemption receivable, and fee attribution are covered by tests and baseline fixtures.
- Current return conclusions are not production-trustworthy yet. The blockers are no approved production `adjusted_nav` source, only three tracked `acc_nav` pilot files, mostly legacy/unit-only local NAV files, six frozen-universe QDII codes missing local NAV, and unresolved QDII FX/dividend/split/NAV-lag/calendar/fund-rule contracts.
- The read-only backtest credibility gate is now complete and intentionally reports the current local state as blocked. The next implementation priority is a blocker remediation route audit: decide how to close or explicitly accept each credibility blocker before factor mining, optimization, shadow observation, or production wiring.
- Existing T research outputs after `ac84257` are execution-timing realistic, but they are still not full real-world executable results. Lot-level short-redemption fees, redeem suspension, purchase suspension, minimum redeem constraints, `fee_schedule`, and calendar-day confirmation/settlement lag only apply when explicitly supplied to the research backtest; QDII quota limits, real business-day/QDII settlement calendars, complete real fee-table coverage, and NAV return integrity remain open.
- DCA historical backtests can apply historical purchase status, minimum purchase, daily limit, and cash budget when `purchase_constraints` is explicitly supplied. Default `purchase_constraints=None` preserves old model-amount behavior.
- NAV return integrity remains an open audit item. The data layer should record NAV type metadata, distinguish unit NAV from accumulated or adjusted NAV where available, and avoid treating dividend-driven unit NAV drops as strategy loss without an explicit choice.
- Any future DCA-to-T diagnostics, grid, or scale-sanity output must state the active execution assumptions: next-NAV execution, cost bps, redeem cost bps, whether short-redemption penalties are modeled, and whether purchase/redeem constraints are active.

### Backtest Credibility Gate Status

- `scripts\check_backtest_credibility.py` now implements the read-only backtest credibility gate before any factor mining, parameter optimization, shadow mode, or production discussion resumes.
- The gate reuses the existing NAV basis coverage inventory and accumulated-NAV allowlist guard rather than introducing new data classification rules.
- Inputs default to the current manifest, NAV directory, funds universe, fund names, and `docs\qdii_nav_backfill_allowlist.csv`; output is table/JSON to stdout only.
- Output includes total codes, universe codes, missing NAV count, adjusted NAV complete count, acc NAV complete count, unit-only degraded count, production_allowed count, research_only count, QDII missing NAV codes, approved pilot codes, candidate codes, blockers, and final status.
- Current local status is `BACKTEST_CREDIBILITY_BLOCKED`, not pass. Observed blockers are `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`.
- `b7bd04f Add backtest credibility blocker taxonomy` is complete and synced to `origin/master`. It adds blocker taxonomy / policy-boundary tests only; it is not a NAV backfill, production approval, shadow approval, factor-mining approval, or optimization approval.
- The legacy gate blockers remain `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`. The detailed remediation taxonomy is `no_approved_adjusted_nav_source`, `acc_nav_research_basis_only`, `unit_only_in_universe_remediation_queue`, `unit_only_out_of_universe_legacy_observed`, and `frozen_universe_missing_nav_policy`.
- Current coverage snapshot: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- QDII market-contract blockers remain docs/policy notes only and do not enter gate logic yet: FX basis, dividends, splits, cross-market NAV publication lag, China+overseas calendars, fund-company settlement rules, and sales-channel rules.
- The gate keeps the same boundary: no factor mining, no optimization, no shadow mode, no production approval, no `data/**` or `results/**` writes, and no network/fetch calls.
- Tests use tmp fixtures and cover unit-only NAV, missing adjusted NAV, acc-only not being production-grade, missing universe NAV, production_allowed=true failure, JSON/table stdout, no `data/**` or `results/**` writes, and no network/fetch calls.

### Unit-Only Degraded NAV Stratification Audit

- This read-only audit is documented against current HEAD `550898d` (`Document frozen-universe missing NAV triage`).
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`; this audit does not change gate allowed flags or approve factor mining, optimization, shadow mode, or production.
- Current `unit_only_degraded_nav` total is 1977: 127 in-universe remediation queue rows and 1850 out-of-universe legacy observed rows.
- All 1977 rows are legacy `nav` column rows with `legacy_nav_column_unit_nav_unadjusted`; no partial `acc_nav` or `adjusted_nav` secondary reason is mixed into this bucket.
- The 127 in-universe unit-only rows are the blocker main remediation queue.
- The 1850 out-of-universe legacy observed rows do not close the blocker and must not be used as blocker remediation evidence.
- Out-of-universe stratification: 35 explicit QDII future `acc_nav` candidates, 10 overseas/global/Hang Seng keyword future candidates, 4 Hong Kong Stock Connect observe-or-exclude candidates requiring manual universe confirmation, and 1801 obvious non-QDII legacy observed / exclude rows.
- The 35 explicit QDII plus 10 overseas keyword rows are only a future `acc_nav` candidate queue. They are not dry-run approved and must not be added to `docs\qdii_nav_backfill_allowlist.csv` without a future explicit policy change.
- The 4 Hong Kong Stock Connect rows need manual confirmation of universe identity before any remediation decision.
- The 1801 obvious non-QDII out-of-universe rows should remain legacy observed / exclude queue and must not enter factor mining, optimization, shadow mode, or production.
- Unit-only NAV remains degraded research-only evidence, not a production-grade return basis. `acc_nav` remains distinct from `adjusted_nav`.
- Recommended remediation order: first fix the 127 in-universe unit-only rows; then review the 35 explicit QDII plus 10 overseas keyword future candidates; then separately confirm the 4 Hong Kong Stock Connect rows; keep the 1801 obvious non-QDII rows as legacy observed / exclude queue.

### Adjusted NAV Source Feasibility Audit

- This is a docs-only, read-only feasibility audit after pushed commit `e7ba981 Document unit-only NAV remediation stratification`. It does not add code taxonomy, tests, policy rows, data/results, backfill, network fetches, or AkShare calls.
- Current conclusion: there is no trusted or approved `adjusted_nav` source. `data/historical/nav` has 1980 CSV files, and 0 files contain an `adjusted_nav` field.
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, and `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.
- Coverage output has `adjusted_nav_complete_codes=[]`.
- The three complete positive `acc_nav` rows are research-only, not adjusted NAV:
  - `012922` 易方达全球成长精选混合(QDII)人民币C: in universe, `acc_nav_research_only`.
  - `017641` 摩根标普500指数(QDII)人民币A: out-of-universe candidate, `acc_nav_research_only`.
  - `021842` 国富全球科技互联混合(QDII)人民币C: in universe, `acc_nav_research_only`.
- Manifest state for all three pilot rows is `has_acc_nav=true`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, `production_allowed=false`, and `degraded_reason=missing_adjusted_nav`.
- Allowlist `expected_nav_basis` distribution is `acc_nav=3`, `missing_nav_file=6`, and `adjusted_nav=0`.
- `acc_nav` is not `adjusted_nav`; it can only be a research basis and must not be used for production-grade return claims.
- `missing_adjusted_nav_source` cannot be eliminated by documentation alone. The current detailed blockers `no_approved_adjusted_nav_source` and `acc_nav_research_basis_only` are the valid current split.
- `adjusted_nav_source_candidate_unverified` and `adjusted_nav_source_contract_missing` are future taxonomy only. They should not be emitted now because there is no local candidate-source evidence.
- To remove this blocker, a future implementation must provide the provider/source name, field definition, adjustment convention, dividend/split/FX treatment, publication lag, schema, sample files, complete positive validation, source contract documentation, and tests.
- Remediation order: first define the adjusted NAV source contract; then obtain sample files and schema; then run read-only coverage proof; then consider gate taxonomy expansion to source-candidate-unverified / contract-missing; only after that consider backfill or production gate unlock. Current work does none of those implementation steps.
- Factor mining, optimization, shadow mode, and production remain prohibited.

### Adjusted NAV Source Contract Docs MVP

- Added `docs\adjusted_nav_source_contract.md` as a short contract decision note for what can count as a qualified adjusted NAV source.
- This is docs-only. It is not parser logic, not a schema, not fixture or test work, and not gate logic.
- The note keeps `acc_nav` separate from `adjusted_nav` and keeps the allowlist separate from source-contract truth.
- The credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`; `missing_adjusted_nav_source` remains active, `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and all allowed flags remain false.
- The future taxonomy names in the note are vocabulary only and must not be emitted by the current real gate.
- `662bb6f Document adjusted NAV source contract` is complete and synced to `origin/master`.
- Today's NAV credibility work makes the blockers and governance route clearer; it does not make current backtest return results production-trustworthy.
- The credible part is the read-only gate / policy boundary: it keeps factor mining, optimization, shadow mode, and production disabled while NAV basis blockers remain open.

### Adjusted NAV Source Proof Contract Next Step

- This docs-only closure expands `docs\adjusted_nav_source_contract.md` from a short decision note into the read-only source-proof contract for any future adjusted NAV candidate.
- The contract now requires a source identity bundle: provider, endpoint/file, license or terms, retrieval method, source version/publication date, sample scope, and field schema.
- Field semantics must prove what `adjusted_nav` means before any candidate can enter the evidence chain: dividend/distribution reinvestment, split/share-class treatment, FX/currency basis, fees or costs, adjustment convention, and base/indexing rules must be explicit.
- `unit_nav`, legacy `nav`, and `acc_nav` remain separate identities. They cannot be renamed, inferred, or policy-approved into `adjusted_nav`; docs, allowlist rows, manifest flags, screenshots, partial samples, or unknown-schema CSVs cannot create adjusted NAV truth.
- QDII timing semantics must be explicit before any future use: `valuation_date`, publication timestamp/date, `visible_date`, `trade_date`, execution availability, NAV publication lag, China/overseas holiday behavior, and stale NAV handling.
- Coverage and data-quality entry requirements are frozen-universe coverage, complete positive values, duplicate-date rejection or deterministic correction, monotonic dates, explicit missing-data policy, and row-level basis markers with `production_allowed=false`.
- Reproducibility requirements are a candidate-source contract file, sample checksum, manifest/checksum record, config, read-only command, commit, and checker/test version.
- Rejection rules are explicit: documentation alone, allowlist policy, `acc_nav`, accumulated/cumulative NAV, unit NAV, partial samples, unknown field semantics, unknown FX/dividend/split/publication-lag treatment, or any path requiring fetch/backfill/`data/**`/`results/**` writes cannot clear `missing_adjusted_nav_source`.
- The current gate remains `BACKTEST_CREDIBILITY_BLOCKED`; current eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- No checker/test change is required in this round because there is no candidate-source input surface yet and existing eligibility fixtures already reject `acc_nav` impersonation, unit-only production claims, unknown NAV basis, write/fetch/backtest flags, and forbidden permission flags. The next minimal checker/test gap is future-only: a read-only candidate-source evaluation fixture that consumes tiny local fixtures and verifies this contract before any real source, manifest, or gate re-evaluation is considered.

### In-Universe Unit-Only NAV Remediation Queue Audit

- This docs-only audit record is complete and synced in `b23de72 Document unit-only NAV queue and opacity rejection`. It does not change code, tests, data/results, allowlist policy, backfill behavior, factor mining, optimization, shadow mode, production, `daily_strategy`, DCA sizing, `core/trading/**`, or `api/**`.
- The 127 in-universe unit-only degraded NAV rows have been audited as read-only evidence and cannot be released from the credibility gate.
- Current gate status remains `BACKTEST_CREDIBILITY_BLOCKED`: `adjusted_nav_complete_count=0`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- All 127 rows have `source=nav_file+universe`, CSV fields `date|nav|daily_return_pct`, `nav_basis_used=nav`, and `degraded_reason=legacy_nav_column_unit_nav_unadjusted`.
- All 127 rows are absent from the current `docs\qdii_nav_backfill_allowlist.csv`. This is not a conflict; it means these rows have not entered an explicit policy decision.
- This audit does not modify `docs\qdii_nav_backfill_allowlist.csv`, add policy rows, approve dry-run backfill, or create a new policy CSV.
- Queue split status for the 127 in-universe unit-only rows:
  - 16 manual identity confirmation rows are reproducible hard facts: `000043`, `002393`, `003385`, `003387`, `004998`, `012228`, `022888`, `024773`, `025662`, `050015`, `070012`, `160141`, `164906`, `241001`, `501029`, and `501300`. All 16 are inside the 127 in-universe unit-only rows.
  - The remaining pool after removing those 16 rows is a reproducible hard fact: 127 - 16 = 111 rows.
  - The former 60 explicit-QDII / 51 possible-exclusion split is `pending_reproducible_rule`, not a locally reproducible classification result. The complete 51 code set is not present in local docs, scripts, tests, policy, or machine-readable data.
  - `docs/project_memory.md` currently provides only representative 51 examples: `005963` 宝盈人工智能股票C, `007942` 恒生前海恒扬纯债债券C, and `020357` 华夏半导体材料设备ETF联接C. These examples must not be expanded into a fabricated 51-row table.
  - `scripts\check_backtest_credibility.py` does not calculate the 60/51 split; it reads policy codes from the allowlist and reports gate/blocker status. A QDII keyword reverse rule produced 78/33, not 60/51, and would misclassify known exclusion sample `007942` to the retain side, so it is not an accepted reproducible split rule.
  - 127 blocked pending adjusted-source-contract rows. This is a covering layer, not a mutually exclusive queue; every row remains blocked by `missing_adjusted_nav_source` and the missing adjusted NAV source contract.
  - 0 missing name/type/policy conflict rows.
- Even if a future review obtains complete `acc_nav` for any confirmed row, that can only become research-basis evidence after explicit policy approval; it still cannot clear `missing_adjusted_nav_source` or create production-grade adjusted NAV evidence.
- Policy work must wait until a reproducible classification rule is defined and explicit decisions exist. The 67 asserted uncertain rows remain prohibited from `docs\qdii_nav_backfill_allowlist.csv`; confirmed or uncertain rows must not receive dry-run or production approval from this docs-only record.
- Until the adjusted NAV source contract exists and policy decisions are explicit, these 127 rows remain unit-only degraded blockers and must not feed factor mining, parameter optimization, shadow observation, production wiring, or production return claims.

### Backtest Opacity Rejection Principle

- The current credibility governance is traceable, but current backtest return results are still not production-trustworthy. The credible state is the blocked gate plus the explicit false permission boundary.
- The backtest framework must reject opaque results by default. A result without explicit data basis, return basis, timing basis, policy/universe basis, and production boundary can only be `BACKTEST_CREDIBILITY_BLOCKED` or explicitly research-only; it must not be interpreted as a credible backtest.
- An opaque pass is more dangerous than a blocked result. The framework must prefer `BACKTEST_CREDIBILITY_BLOCKED` over an opaque pass whenever evidence is incomplete.
- Data basis opacity is a rejection condition: unknown NAV source, unknown field meaning, or unknown `unit_nav` / `acc_nav` / `adjusted_nav` identity must block credibility.
- Return basis opacity is a rejection condition: `acc_nav` must not impersonate `adjusted_nav`, unit-only NAV must not impersonate total return, and docs or policy notes must not impersonate a real data source.
- Timing basis opacity is a rejection condition: signal date, visible-data date, execution date, NAV publication date, confirmation date, and settlement date must be distinguished before a result can be trusted.
- Policy/universe opacity is a rejection condition: every fund must have a recorded reason for being in the universe, being eligible for backfill, or being excluded. The allowlist must not carry unconfirmed fund identity.
- Production-boundary opacity is a rejection condition: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false` are the default state. Each flag may only be opened by a complete evidence chain for that specific permission.
- Blockers cannot be removed by docs-only work, assumption, naming, or intent. They require concrete evidence and, where applicable, code/tests/policy/data changes in an approved future scope.
- Current effective gate status must remain `BACKTEST_CREDIBILITY_BLOCKED`, and current allowed flags must remain all false.

### Unit-Only Universe Split Rule Decision Package

- This docs-only decision package supersedes the immediate TODO recorded after `a5be08d` and the next-step reminder in `271dd7f`. It changes only governance memory; it is not code, tests, allowlist policy, data/results, backfill, network fetch, factor mining, optimization, shadow mode, or production work.
- Accepted local candidate rule input: current read-only NAV basis coverage rows for the 127 in-universe unit-only degraded NAV rows, the recorded 16 manual identity confirmation codes, and the universe `fund_name` field for the remaining rows.
- Deterministic rule steps:
  - Start with the 127 rows where the local NAV coverage row is in-universe, unit-only, and degraded by `legacy_nav_column_unit_nav_unadjusted`.
  - Remove the 16 recorded manual identity confirmation codes: `000043`, `002393`, `003385`, `003387`, `004998`, `012228`, `022888`, `024773`, `025662`, `050015`, `070012`, `160141`, `164906`, `241001`, `501029`, and `501300`.
  - On the remaining 111 rows, split by whether the universe `fund_name` exactly contains the literal ASCII substring `QDII`; do not use regex expansion, synonym expansion, translated keywords, universe `type`, allowlist status, manifest status, or NAV filename evidence for this split.
- Count-level result: 16 manual identity rows plus 111 rule-evaluable rows; the 111 rows split into 60 exact-`QDII` rows and 51 no-exact-`QDII` rows.
- Known sample protection: `007942` 恒生前海恒扬纯债债券C, `005963` 宝盈人工智能股票C, and `020357` 华夏半导体材料设备ETF联接C all fall on the no-exact-`QDII` side and are not misclassified into the exact-`QDII` bucket.
- This is a locally machine-reproducible candidate split rule at count level. It is not a row-level historical reconstruction of the old 60/51 lists, because the complete old 60-code and 51-code lists are not present in local docs, scripts, tests, policy CSVs, or other machine-readable evidence.
- Rejected split routes remain rejected:
  - The broad keyword reverse rule is not acceptable: it produced 78/33 rather than 60/51 and misclassified known exclusion sample `007942` to the retain side.
  - Universe `type` alone is not acceptable: it mixes `active`, `bond`, `passive`, `other`, and policy buckets and does not encode QDII identity or NAV basis.
  - `docs\nav_historical_manifest.csv` is not acceptable for this split: it covers only the three pilot NAV rows and does not cover the 127-row unit-only queue.
  - `docs\qdii_nav_backfill_allowlist.csv` is not acceptable for this split: current overlap with the 127 in-universe unit-only rows is 0, and the allowlist remains a policy/backfill guard rather than an unverified queue.
  - NAV file presence, filename, or unit-only NAV columns are not acceptable as QDII identity evidence and cannot distinguish confirmed QDII from possible exclusions.
- Governance state is unchanged: all 127 rows remain unit-only degraded blockers with no approved adjusted NAV source; the gate remains `BACKTEST_CREDIBILITY_BLOCKED`, with `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This package does not modify `docs\qdii_nav_backfill_allowlist.csv`, approve any dry-run or real backfill, approve any `acc_nav` or `adjusted_nav` source, release any row from the credibility blocker, or authorize factor mining, parameter optimization, shadow observation, production wiring, production trading, or production return claims.
- Next recommended step: after this docs-only decision package, assign a separate minimal read-only audit script design only if the rule needs to become a repeatable checker output. If no repeatable output is needed, keep this as documentation-only governance and do not add machinery.

### Unit-Only Universe Split Rule Audit Script MVP

- `scripts\audit_unit_only_universe_split_rule.py` is complete as a minimal read-only governance audit with focused tests in `tests\test_audit_unit_only_universe_split_rule.py`. It is not a gate unlock, backfill, allowlist approval, factor-mining approval, optimization approval, shadow approval, or production approval.
- The audit CLI prints to stdout only: default table output or `--json`. Fixture override parameters are input paths only; the script has no output/write parameter and must not write `data/**`, `results/**`, policy CSVs, manifests, or research artifacts.
- The split rule remains the literal universe-name rule: after removing the 16 manual identity rows from the 127 in-universe unit-only degraded rows, classify the remaining 111 rows by exact ASCII `QDII` containment in `data\historical\funds_universe.csv` `name` / `fund_name`. `data\fund_names.json` must not replace the universe `fund_name` rule.
- Current real audit output is locked at `unit_only_in_universe=127`, `manual_identity=16`, `remaining=111`, `exact_qdii=60`, and `no_exact_qdii=51`.
- Known exclusions `005963`, `007942`, and `020357` are on the no-exact-`QDII` side. Current `allowlist_overlap=0`, `adjusted_nav_complete_count=0`, and gate status remains `BACKTEST_CREDIBILITY_BLOCKED`.
- Current allowed flags remain all false: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The audit does not approve any allowlist rows, NAV backfill, factor mining, parameter optimization, shadow observation, production wiring, production trading, or production return claims. It also does not treat unit-only NAV or `acc_nav` as adjusted NAV.

### Backtest Evidence Layer Matrix

- This docs-only governance layer is recorded after `f9644e8 Add unit-only universe split audit`. It is not the start of strategy backtesting; it defines the evidence qualifications and gate boundaries required before any backtest can become credible.
- Current gate remains `BACKTEST_CREDIBILITY_BLOCKED`. Current snapshot: `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3` research-only, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- The unit-only split audit is locked at `127 / 16 / 111 / 60 / 51`. The current allowed flags remain `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- Under this gate, only docs, read-only audit/checker design, and fixture-level credibility work may proceed. Unit-only NAV and `acc_nav` cannot produce production-grade return evidence.

| Evidence Class / 数据证据类型 | 当前状态 | 是否允许 under `BACKTEST_CREDIBILITY_BLOCKED` | 可用于什么 | 禁止用于什么 | required evidence | blocking failure | promotion condition |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `adjusted_nav` | No approved source; complete count is `0`. | Only docs/read-only source-contract evaluation is allowed. | Future qualified total-return basis candidate. | Cannot be assumed, synthesized from `unit_nav` / `acc_nav`, or used for current production returns. | Approved source contract, schema, sample files, dividend/split/reinvestment/FX/calendar/lag definitions, complete positive coverage, manifest and tests. | `missing_adjusted_nav_source`, ambiguous field definition, incomplete coverage, or no provider contract. | Complete approved adjusted NAV coverage plus reproducible validation and explicit gate promotion. |
| `acc_nav` | Three complete positive pilot rows: `012922`, `017641`, `021842`; all research-only. | Yes, for research-only inventory, pilots, fixtures, and checker evidence. | Limited research return basis and schema regression samples. | Must not impersonate `adjusted_nav` or support production-grade return claims. | Manifest/allowlist identity, complete positive `acc_nav`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, `production_allowed=false`. | Treating `acc_nav` as adjusted NAV, missing policy row, partial/negative coverage, or production flag. | Can expand only as explicit research-basis evidence after policy approval; cannot promote to adjusted NAV without a real adjusted source. |
| `unit_nav` / `nav` | Legacy/unit-only degraded NAV dominates; `127` in-universe and `1850` out-of-universe. | Yes, only as degraded observation, execution price input, or fixture basis with markers. | Trade-share math, degraded research fixtures, and blocker inventory. | Production total-return evidence, dividend-aware return claims, factor mining, optimization, shadow, or production. | Explicit `unit_nav_unadjusted` marker, source path, date coverage, universe status, and degraded reason. | Missing marker, mislabeled `acc_nav` / `adjusted_nav`, or unqualified return use. | Replace with approved `adjusted_nav` or explicit research `acc_nav`; unit-only alone never promotes. |
| `missing_nav_file` | Frozen universe blockers: `026207`, `026247`, `026292`, `026439`, `026647`, `026704`. | Yes, as blocker evidence only. | Gap inventory, gate failure, and remediation queue. | Return construction, silent exclusion, or pass-through universe coverage. | Frozen-universe membership plus explicit missing-file policy row / checker output. | Missing universe code omitted from guard output or treated as eligible. | A qualified NAV file with basis metadata and policy validation is added in a future approved scope. |
| allowlist-approved source | Allowlist supports dry-run policy boundaries; `adjusted_nav=0`, `acc_nav=3`, `missing_nav_file=6`; production approval is false. | Yes, as policy guard evidence. | Dry-run eligibility boundaries and explicit deny/allow records. | Source truth, universe truth, production approval, or adjusted NAV proof. | Explicit row with expected basis, approval flags, reason, universe status, and no production flag. | Row absence, stale policy, `approved_for_production=true`, or using policy as source evidence. | Future policy update after source contract, validation, and explicit approval. |
| manual identity confirmation | `16` in-universe unit-only rows are confirmed identity facts. | Yes, identity evidence only. | Unit-only queue split and manual confirmation trail. | NAV-basis promotion, backfill approval, production returns, or fabricated row expansion. | Recorded code list, confirmation source/notes, and reproducible linkage to the 127-row queue. | Incomplete/fabricated list or using identity as return evidence. | Machine-readable review record may improve governance; still needs NAV source evidence for return promotion. |
| universe membership | Frozen universe is the membership boundary for current gate checks. | Yes, for read-only membership and gap checks. | Eligibility boundary, missing-NAV blocker detection, and audit scope. | QDII identity proof by itself, NAV source proof, or production eligibility. | Versioned universe file, fund code/name, membership reason, and checker reconciliation. | Silent universe drift, future-adjusted membership, or missing reason. | Explicit versioned universe policy and reproducible checker acceptance. |
| `fund_name` exact-QDII split | After removing the 16 manual rows, 111 rows split into 60 exact-`QDII` and 51 no-exact-`QDII`. | Yes, for count-level read-only triage. | Prioritizing unit-only remediation and preserving known exclusions. | Old row-list reconstruction, allowlist approval, NAV basis proof, or production evidence. | Universe `fund_name` literal ASCII `QDII` containment rule and locked counts. | Regex/synonym expansion, `data\fund_names.json`, allowlist overlap, or NAV filename evidence replacing the rule. | Repeatable checker output or decision record; still blocked until NAV basis evidence exists. |
| corporate action / dividend / reinvestment evidence | Not approved locally. | Docs/read-only contract design only. | Defining requirements for adjusted-return eligibility. | Adjusting returns, correcting unit-NAV drops, or production-grade attribution. | Provider method, dividend/distribution/reinvestment fields, split handling, tests, and source contract. | Missing distribution method, unverified adjustment convention, or dividend-driven unit-NAV loss treated as strategy loss. | Verified corporate-action source and tested adjusted-return construction. |
| FX / QDII calendar / publication lag evidence | Open policy blockers; currently docs/fixture notes only. | Docs/read-only fixture design only. | Timing assumptions, no-lookahead checks, and future QDII contract requirements. | Same-day QDII execution claims, production timing, or gate unlock. | FX basis, China+overseas calendar, NAV publication lag, confirmation/settlement rules, and sales-channel constraints. | Unknown lag/calendar/FX basis or using unavailable NAV in signals/execution. | Real contract + calendar fixtures + no-lookahead tests + explicit promotion. |
| research factor input | Factor mining remains disabled. | Only docs/read-only eligibility design and fixture metadata are allowed. | Future sandbox input qualification after data gates improve. | New factor mining, optimization, shadow candidates, production signals, or parameter recommendations. | Input source, visible-date timing, NAV basis marker, universe policy, and research-only flag. | Input derived from blocked NAV, future information, or unqualified outputs. | Eligibility checker and research sandbox gate pass after NAV/return blockers are handled. |
| backtest output artifact | Existing outputs are not production-trustworthy under current gate. | Read-only audit labels and fixture outputs only. | Fixture math validation, diagnostics, and blocker visibility. | Alpha claims, strategy approval, production return evidence, shadow/production promotion. | Data basis, return basis, timing basis, cost/constraint assumptions, universe version, commit, config, and reproducibility manifest. | Opaque output missing basis/timing/policy/reproducibility evidence. | Full module gate pass, reproducible artifact, and explicit promotion approval. |

| Module Gate Matrix / 模块门禁 | `allowed_under_BACKTEST_CREDIBILITY_BLOCKED` | allowed activity | forbidden activity | required artifact | promotion condition |
| --- | --- | --- | --- | --- | --- |
| Data Source Contract Layer | Yes, docs/read-only only. | Define source contracts, field meanings, and validation requirements. | Network fetch, backfill, provider scraping, or source substitution. | Adjusted/acc/unit NAV source contract and sample/schema checklist. | Approved source contract with samples and validation plan. |
| NAV Basis / Adjusted NAV Eligibility Layer | Yes, read-only inventory/checker/fixture only. | Classify NAV basis and record degraded reasons. | Treating `acc_nav` or unit-only `nav` as adjusted NAV. | NAV basis coverage report, manifest fields, and blocker taxonomy. | Complete qualified adjusted NAV coverage or explicit research-only downgrade path. |
| Frozen Universe / Membership Layer | Yes. | Read-only membership reconciliation and missing-NAV blocker tracking. | Silent universe edits, future-adjusted membership, or automatic keyword inclusion. | Frozen universe version, membership reasons, and missing codes list. | Versioned universe policy accepted by checker. |
| Corporate Action / Distribution / Reinvestment Evidence Layer | Docs/read-only only. | Define dividend, split, distribution, and reinvestment evidence requirements. | Synthetic adjustment, inferred reinvestment, or production return correction. | Corporate-action evidence contract and fixture cases. | Verified source + tests proving adjusted-return construction. |
| Return Construction Layer | Fixture/design only. | Specify return basis precedence, no-lookahead timing, and degraded labels. | Production-grade returns from unit-only or `acc_nav` evidence. | Return-basis manifest, timing contract, and validation fixtures. | NAV basis and corporate-action gates pass with reproducible return tests. |
| Signal / Factor Research Sandbox Layer | Docs/read-only eligibility only. | Define eligible inputs and timing constraints. | Factor mining, optimization, shadow candidates, or production signals. | Factor-input eligibility checklist with visible-data timing and NAV basis tags. | Explicit research sandbox promotion after data/return gates are no longer blocked. |
| Backtest Execution Layer | Fixture-level only. | Validate execution timing, next-NAV assumptions, and diagnostic labels. | New strategy backtests for performance claims or parameter selection. | Frozen config, execution assumptions, and fixture ledger. | Return construction, costs, constraints, and reproducibility gates pass. |
| Cost / Slippage / Trading Constraint Layer | Fixture/design only. | Record fee, slippage, lot, suspension, quota, and settlement assumptions. | Real executable claims without full constraints. | Fee/constraint/calendar contract and tests. | Real fee tables, calendar rules, and constraint coverage are validated. |
| Performance Attribution Layer | Docs/read-only only. | Define attribution fields and reject opaque metrics. | Attribution or alpha claims from blocked returns. | Equity curve basis, benchmark, cash-flow, exposure, and metric provenance. | Credible backtest artifact exists with complete return and execution evidence. |
| Audit Manifest / Reproducibility Layer | Yes, read-only/checker/fixture only. | Define required manifests, checksums, configs, and commit references. | Writing new result artifacts or treating ad hoc outputs as approved evidence. | Input checksum manifest, config, commit, command, and output-basis record. | Reproducible run can be independently checked against frozen inputs. |
| Gate / Promotion Layer | Yes, status documentation and checker boundary only. | Keep `BACKTEST_CREDIBILITY_BLOCKED` explicit and list blockers. | Flipping allowed flags, gate bypass, factor mining, optimization, shadow, or production. | Gate report with blockers and false permission flags. | Evidence chain closes all blockers and receives explicit future approval. |

- Governance conclusion: the current gate remains `BACKTEST_CREDIBILITY_BLOCKED`; current work can only advance docs, read-only checks, checker design, and fixture-level validation.
- Do not start factor mining, parameter optimization, shadow observation, or production wiring from this state.
- Unit-only NAV and `acc_nav` cannot create production-grade return evidence. The minimal backtest eligibility checker step is now recorded below.

### Backtest Eligibility Checker MVP

- `3da22ac Add backtest eligibility checker` is complete and pushed. It adds `scripts\check_backtest_eligibility.py` and `tests\test_check_backtest_eligibility.py`.
- `906af5b Document backtest eligibility checker` is the local docs-only memory closure for this MVP. It changes only `docs\project_memory.md`; it does not change checker logic, tests, data/results, allowlist policy, manifest, factor mining, optimization, shadow mode, or production wiring.
- The checker only answers whether the current inputs are eligible to enter the backtest layer. It does not run strategy backtests, generate returns, approve allowlist rows or NAV backfill, or unlock the credibility gate.
- Current real expected run result is exit `1` with status `BACKTEST_ELIGIBILITY_BLOCKED`; the overall gate remains `BACKTEST_CREDIBILITY_BLOCKED`.
- Current snapshot remains `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`, `unit_only_in_universe=127`, `unit_only_out_universe=1850`, and missing universe NAV codes are `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`.
- `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- Unit-only NAV and `acc_nav` must not be treated as production-grade return evidence or as `adjusted_nav`.
- Allowed work is limited to docs, read-only audits/checkers, checker fixtures, and research plumbing without strategy conclusions.

### Backtest Credibility Blocker Remediation Route Audit

- This is a docs-only, read-only remediation route audit for the current `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED` state. It does not change checker logic, tests, strategy code, `data/**`, `results/**`, allowlist policy, manifest rows, factor mining, optimization, shadow mode, or production wiring.
- Existing checker output and project memory are sufficient for this audit route: `scripts\check_backtest_credibility.py` emits the legacy blockers `missing_adjusted_nav_source`, `unit_only_degraded_nav`, and `qdii_universe_missing_nav`; `scripts\check_backtest_eligibility.py` adds eligibility blockers and warnings around source contracts, unit-only rows, missing universe NAV, `acc_nav` impersonation, and forbidden permission flags. Calendar and portfolio-validation blockers remain documented governance blockers, not current gate-output blocker names.
- Current gate remains `BACKTEST_CREDIBILITY_BLOCKED` and current eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`. `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

| blocker | current evidence | why blocked | allowed next step | forbidden misuse | promotion condition |
| --- | --- | --- | --- | --- | --- |
| `missing_adjusted_nav_source` | Credibility checker reports `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and blocker `missing_adjusted_nav_source`; memory records no approved adjusted NAV source contract. | There is no provider/source contract proving field meaning, dividend/split/reinvestment/FX treatment, NAV lag, schema, samples, and complete positive coverage. | Docs-only source-contract review, read-only schema/sample evaluation if a source candidate is explicitly supplied, and fixture tests for rejection semantics. | Do not synthesize adjusted returns from `unit_nav` or `acc_nav`; do not treat policy notes, allowlist rows, or docs as a data source; do not use current returns for factor mining, optimization, shadow, or production. | A future approved source contract plus reproducible schema, samples, full coverage proof, manifest/checker evidence, and explicit gate re-evaluation. |
| `unit_only_degraded_nav` | Credibility checker reports unit-only degraded rows; current memory snapshot is `unit_only_in_universe=127`, `unit_only_out_universe=1850`, total `1977`. | Legacy `nav` / `unit_nav` rows are unadjusted and can distort dividend-aware return, drawdown, IC, TFR, and DCA/T conclusions. | Keep the 127 in-universe rows as the main remediation queue; add only read-only classification/checker fixtures until an approved source or explicit research-basis policy exists. | Do not use out-of-universe legacy observed rows as remediation evidence; do not relabel `unit_nav` as total-return evidence; do not silently exclude in-universe rows to improve status. | In-universe unit-only rows are replaced by qualified adjusted NAV evidence or explicitly approved research `acc_nav` evidence, with manifest/checker coverage and no silent exclusions. |
| `qdii_universe_missing_nav` | Credibility checker lists frozen-universe missing NAV codes `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`; allowlist policy marks them as `universe_missing_nav` / `missing_nav_file`. | Frozen-universe membership has no local NAV file, so universe coverage is incomplete and cannot support return construction or silent eligibility. | Read-only gap inventory, policy consistency checks, and future explicit source/backfill design after source approval. | Do not drop the codes from the universe, infer returns, use keyword candidates as coverage, or approve backfill/write paths from this audit. | Each missing universe code has qualified NAV data with explicit basis metadata, policy validation, coverage tests, and reproducible checker evidence. |
| `acc_nav_research_only_not_adjusted` | Current positive `acc_nav` pilots are `012922`, `017641`, and `021842`; manifest rows have `has_acc_nav=true`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, and `production_allowed=false`. Eligibility warns `acc_nav_research_basis_only_not_adjusted_nav` and blocks impersonation. | `acc_nav` can be useful research evidence, but it is not an approved adjusted NAV source and does not close dividend/split/FX/NAV-lag/calendar/fund-rule gaps. | Maintain pilot rows as research-only fixtures and use read-only checks to prevent impersonation or production permission drift. | Do not write or describe `acc_nav` as `adjusted_nav`; do not use `acc_nav` pilots to clear `missing_adjusted_nav_source`, approve production returns, or expand allowlist scope without explicit future policy. | Research-basis expansion only after explicit policy approval; production-grade consideration still requires a separate approved adjusted NAV source contract and complete coverage proof. |
| `fund_rule_calendar_not_production` | Memory records fixture-level `fund_rule_calendar` support and diagnostics, but also states it is not a real QDII calendar and lacks fund-company announcements, sales-channel settlement rules, China+overseas combined holidays, quota limits, and NAV publication SLAs. | Fixture rules prove accounting behavior under supplied assumptions, not executable real-world QDII settlement or availability. | Design read-only calendar/fund-rule contract requirements and add fixture-level tests that reject missing or ambiguous rule provenance. | Do not route fixture calendar behavior into shadow/production, real trading timing, optimization, or return credibility claims. | A future real fund-rule/calendar evidence package with source provenance, effective dates, holiday sets, channel rules, quota/NAV-lag policy, and reproducible validation. |
| `portfolio_fixture_only_validation` | Portfolio validation MVP checks deterministic fixtures for cash, confirmed positions, pending subscription, pending redemption receivable, fees, daily return, trades, and `nav_basis_used`, while requiring `production_allowed=false` and `unit_nav_unadjusted_research_only` markers. | Expected-ledger fixtures validate accounting invariants only; they do not replay the full T engine with real data, prove adjusted/accumulated NAV completeness, or validate real QDII settlement. | Keep fixture validation read-only, strengthen invariant checks, and later define a production-grade portfolio baseline contract after NAV and calendar evidence improves. | Do not treat fixture success as production portfolio-return evidence, do not use it to change `buy_amount` / `daily_strategy`, and do not generate new `results/**` artifacts from this route. | A future reproducible portfolio validation package with qualified NAV basis, real fee/constraint/calendar evidence, input/output manifests, expected ledger coverage, and explicit gate re-evaluation. |

### Unit-Only And Missing NAV Gap Proof Design Next Step

- This docs-only closure defines a future read-only gap proof design for the `unit_only_degraded_nav` and `qdii_universe_missing_nav` data coverage blockers. It does not fetch NAV, write data, change allowlists or manifests, change checker logic, or move any row out of blocker status.
- The current 127 in-universe unit-only degraded NAV rows and the 6 `qdii_universe_missing_nav` rows are blocker evidence only. They are not usable backtest return evidence, total-return evidence, factor input evidence, optimization evidence, shadow evidence, or production evidence.
- The 127 in-universe unit-only rows can currently serve only as a remediation queue. The 16 manual identity rows are identity facts only. The remaining 111-row exact ASCII `QDII` split is a reproducible classification rule only, not NAV basis promotion, backfill approval, adjusted NAV evidence, or `acc_nav` approval.
- The 6 missing NAV rows must remain explicitly listed as `026207`, `026247`, `026292`, `026439`, `026647`, and `026704`. They must not be silently deleted, removed from the frozen universe, hidden by coverage summaries, or replaced by keyword matches, `data\fund_names.json`, universe names, or any non-NAV metadata as if NAV coverage existed.
- A future row-level gap proof must include at least: frozen universe version and code list; row-level fund identity source; current NAV file status; current NAV basis status; reason for remediation inclusion; source-candidate eligibility status; explicit `adjusted_nav` / `acc_nav` / `unit_nav` / `missing_nav_file` basis distinction; no silent exclusions; manifest/checksum/config/command/commit evidence.
- Mandatory rejection rules: `unit_nav` must not be treated as adjusted or total-return evidence; the `acc_nav` pilot must not be generalized to all unit-only rows; the 16 manual identity rows must not be treated as backfill approval; the exact-`QDII` keyword split must not be treated as source truth; missing NAV rows must not be silently excluded; allowlist absence must not be treated as a deny/pass conclusion; any data coverage audit must not authorize factor mining, optimization, shadow mode, or production.
- Allowed next steps are limited to read-only row-level remediation ledger schema design, checker fixtures for no silent exclusion, checker fixtures proving unit-only rows cannot promote themselves, and source-candidate queue design after an adjusted NAV source contract exists.
- Promotion condition remains future-only: a row can only be reconsidered after row-level identity, qualified NAV source, basis metadata, coverage proof, policy decision, and manifest/checker evidence are all closed, followed by explicit gate re-evaluation. This round does not move any row out of blocker status.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Unit-Only And Missing NAV Read-Only Test Closure

- This closure adds fixture coverage for the two minimal proof gaps from the prior docs-only design. It changes only `tests\test_backtest_credibility.py` and this memory note; it does not change checker logic, `data/**`, `results/**`, allowlist policy, manifest rows, pilot NAV CSVs, fetch/backfill paths, factor mining, optimization, shadow mode, production wiring, `buy_amount`, `daily_strategy`, `api/**`, or core trading paths.
- `test_frozen_universe_missing_nav_cannot_be_silently_excluded_without_policy` constructs a frozen-universe code with no NAV file and no policy row, and asserts the credibility gate still counts the code, reports the missing NAV code, keeps `qdii_universe_missing_nav`, and remains `BACKTEST_CREDIBILITY_BLOCKED` with all permission flags false.
- `test_in_universe_unit_only_manual_qdii_without_allowlist_cannot_promote` constructs an in-universe unit-only row using a manual-identity code, an exact `QDII` name, and no allowlist row. It asserts the row remains unit-only degraded, does not become `acc_nav` / `adjusted_nav`, does not create production evidence, keeps blockers, and leaves all permission flags false.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Finite Trust Base And Traceable Backtest Design

- Backtest credibility must not depend on an LLM judgment or on a checker self-certifying its own correctness. The intended trust chain is finite: written contract -> small read-only checker -> golden and misuse fixtures -> narrow tests -> human review -> gate output.
- The recursion stops at a finite trust base, not at another higher-level checker. Checker credibility comes from deterministic code that is small enough to review, fixture cases with hand-checkable expected answers, negative tests for known misuse paths, and reproducible commands. Do not create an endless checker-of-checker chain.
- Gate checkers must stay read-only and deterministic: no network fetch, no backfill, no `data/**` or `results/**` writes, no strategy execution for performance claims, no LLM calls, and no hidden state mutation. The same input files, config, command, and commit must produce the same status, blockers, counts, warnings, allowed actions, and forbidden actions.
- Every material blocker should have a three-part proof surface: a docs contract that defines the rule, checker logic that implements the rule, and fixture tests that prove both the expected path and the dangerous misuse path. Examples include `acc_nav` impersonating `adjusted_nav`, unit NAV claiming production return basis, missing universe NAV disappearing silently, or `production_allowed=true` appearing under a blocked gate.
- A persuasive backtest result must be an auditable artifact, not just a return number. It should carry the full evidence chain: universe version and inclusion/exclusion reasons; data source identity and field semantics; raw/derived file checksums; NAV basis per fund; return basis and degraded markers; signal date, visible date, valuation date, publication date, execution date, confirmation date, and settlement date; fee, slippage, quota, suspension, and calendar assumptions; portfolio ledger; benchmark and cash-flow attribution; config, command, commit, and output manifest.
- The framework should separate layers rather than compress them into one backtest function: source contract and ingestion; NAV basis classification; universe and policy reconciliation; signal eligibility; execution and settlement modeling; portfolio ledger construction; performance attribution; reproducibility manifest; gate and promotion review. A later layer must not silently repair or reinterpret evidence missing from an earlier layer.
- Result credibility is progressive. A blocked gate can still be credible if it clearly explains missing evidence and prevents misuse. A research-only result can be credible only within its declared basis, timing, and fixture limits. A production-grade result requires qualified NAV basis, real fund rules/calendars, fee and constraint coverage, manifests, ledger validation, benchmark/cash-flow attribution, and explicit gate re-evaluation.
- Current project state remains inside the blocked finite-trust-base buildout. The right next review is a narrow Gate Checker Credibility Review MVP over `scripts\check_backtest_credibility.py`, `scripts\check_backtest_eligibility.py`, and their fixtures: confirm they are read-only, deterministic, contract-aligned, negative-test covered, and explainable. This review must not unlock factor mining, optimization, shadow mode, production, or any allowed flag by itself.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Gate Checker Trust Base Audit

- This audit checked the gate checker trust base for `scripts\check_backtest_credibility.py`, `scripts\check_backtest_eligibility.py`, `scripts\check_nav_basis_coverage.py`, and `scripts\audit_unit_only_universe_split_rule.py`. It did not unlock a gate, run a backtest, fetch/backfill data, write `data/**` or `results/**`, update an allowlist, update the NAV manifest, or modify pilot NAV CSVs.
- Checker logic remains unchanged. The only code changes are fixture tests that pin finite-trust-base behavior: deterministic repeated credibility summaries for the same local fixture, and explainable blocked eligibility output containing blockers, counts, missing code lists, forbidden actions, evidence requirements, and all false permission flags.
- The read-only audit found no checker logic defect requiring a production code change. The checker CLIs expose input path and format flags only, print to stdout, and do not provide output paths, mkdir/write flows, fetch/backfill/network/LLM calls, strategy execution, factor mining, optimization, shadow, or production paths.
- Contract alignment is covered by docs, checker logic, and negative fixtures: `unit_nav` / legacy `nav` cannot promote, `acc_nav` remains research-only and cannot impersonate `adjusted_nav`, missing frozen-universe NAV cannot disappear silently, unknown NAV bases block, and `production_allowed=true` is itself a blocker.
- This round is not an independent human review closure. Its evidence may only be described as an execution-window read-only review statement plus automated fixture/test evidence. `human review` remains a pending step in the promotion chain and must not be counted as completed by this audit.
- Current output remains intentionally blocked and explainable: `BACKTEST_CREDIBILITY_BLOCKED` and `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Human Review Pending For Gate Checker Trust Base

- A real human review record is still pending for the gate checker trust base. At minimum, it must record reviewer identity or review owner, review date, exact commit or working tree scope, reviewed files, checklist items, findings or no findings, and an explicit statement that the gate remains blocked and no flags are unlocked.
- Until that record exists, the project must not claim that human review or artificial/manual audit has been completed, and must not use this audit to unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

Human review record template for future manual audit only:

```yaml
review_status: pending / complete / rejected
reviewer:
review_date:
commit_or_worktree_scope:
reviewed_files:
commands_reviewed:
checklist:
  - read_only_no_write_paths:
  - deterministic_same_input_same_output:
  - no_network_fetch_backfill_llm:
  - no_data_results_allowlist_manifest_mutation:
  - nav_basis_contract_alignment:
  - blocker_output_explainable:
  - permission_flags_remain_false:
  - negative_fixtures_cover_known_misuse:
findings:
decision:
explicit_non_promotion_statement:
```

- An empty template or `review_status: pending` template is not human review closure and must not be treated as signoff.
- Missing any required review item means signoff is incomplete: `reviewer`, `review_date`, `commit_or_worktree_scope`, `reviewed_files`, `commands_reviewed`, `checklist`, `findings`, `decision`, and `explicit_non_promotion_statement` must all be filled before a future record can be considered complete.
- Even a future `review_status: complete` record can only support the gate checker trust base. It does not automatically prove backtest results credible and does not automatically unlock factor mining, optimization, shadow mode, production, or any permission flag.

### Backtest Result Artifact Contract

- A credible backtest result is not a return number or a summary metrics table. It is a set of auditable artifacts that lets a reviewer reconstruct what strategy ran, what data was visible, how orders and ledger values were produced, and what gate state existed at run time.
- Each future credible result must record at least: `strategy_id` / `strategy_version`; `command`; config path plus config checksum; code commit plus dirty worktree state; input universe version plus inclusion/exclusion reasons; source identity for each data source; raw input file paths plus checksums; NAV basis per fund as `unit_nav`, `acc_nav`, `adjusted_nav`, or `unknown`; return basis plus degraded/research-only marker; `signal_date`, `visible_date`, `valuation_date`, `publication_date`, `execution_date`, `confirmation_date`, and `settlement_date`; fund rule calendar / QDII calendar evidence; fee, slippage, quota, and suspension assumptions; portfolio ledger path/checksum; trades/orders path/checksum; benchmark and cash-flow attribution basis; metrics path/checksum; stdout/stderr/log path/checksum; gate status snapshot and blockers at run time; and explicit permissions snapshot for `factor_mining_allowed`, `optimization_allowed`, `shadow_allowed`, and `production_allowed`.
- Rejection rules: missing NAV basis cannot be credible; missing timing basis cannot be credible; missing ledger or input checksums cannot be credible; summary metrics alone cannot be credible; research-only or degraded basis must not impersonate production-grade evidence; while the gate is blocked, results must not be used for factor mining, optimization, shadow mode, production, or any permission expansion.
- Promotion condition: only a future evidence package with closed source identity, NAV basis, calendar, fee/constraint, ledger, manifest, checker, and human review evidence may enter future gate re-evaluation. This artifact contract by itself does not unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Backtest Result Artifact Checker MVP

- `scripts\check_backtest_result_artifact.py` is a minimal read-only artifact contract checker. It accepts only a manifest JSON path and `--format json/table`, reads that local JSON, prints a summary to stdout, and has no output path, mkdir/write flow, fetch/backfill/network/LLM call, real backtest run, factor mining, optimization, shadow, or production path.
- The checker validates contract shape only: required strategy, command, config checksum, commit/dirty state, universe, source identity, raw input checksums, per-fund NAV basis, return basis, timing dates, calendar evidence, fee/constraint assumptions, ledger, trades/orders, benchmark/cash-flow attribution, metrics/log checksums, gate snapshot, blockers, and all false permission flags.
- Rejection fixtures in `tests\test_backtest_result_artifact.py` use only `tmp_path` JSON manifests and cover summary-metrics-only manifests, missing ledger/checksums, unknown NAV basis, missing timing basis, permission flag drift, and research-only/degraded basis not becoming production-grade credible.
- A complete contract-shaped fixture can only return `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`; rejected fixtures return `BACKTEST_RESULT_ARTIFACT_REJECTED`. Neither status proves real backtest credibility or unlocks factor mining, optimization, shadow mode, production, or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### Backtest Credibility Current TODO

- Current uncommitted working-tree state includes the verified Backtest Result Artifact Checker MVP files `scripts\check_backtest_result_artifact.py` and `tests\test_backtest_result_artifact.py`, plus this memory file. They remain unstaged/uncommitted and must be handled narrowly if a future commit is requested.
- Narrow verification reported for the artifact checker MVP: `python -m py_compile scripts\check_backtest_result_artifact.py` passed; `python -m pytest tests\test_backtest_result_artifact.py` passed with `8 passed` and only a pytest cache permission warning; `git diff --check -- scripts\check_backtest_result_artifact.py tests\test_backtest_result_artifact.py docs\project_memory.md` passed with only the existing LF/CRLF notice for this memory file.
- The next smallest gap is not a real backtest. It is a fixture-level contract sample or golden JSON schema note that documents the accepted manifest shape for `scripts\check_backtest_result_artifact.py`, still using only local fixtures and not writing real `results/**`.
- Human review remains pending and separate. The artifact checker MVP and its tests can support the finite trust base, but they do not complete the human review template, prove any real backtest result credible, or unlock factor mining, optimization, shadow mode, production, or any permission flag.
- Do not run or authorize fetch/backfill/pipeline/market/LLM/news jobs, real backtests, factor mining, optimization, shadow mode, production, or writes to `data/**`, `results/**`, allowlist, manifest, or pilot NAV CSV from this TODO.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

### T-Trading Cost And Constraint Foundation

- `run_t_trading` now keeps lot-level T positions: each buy creates a FIFO lot with `buy_date`, `shares`, `cost_basis`, and `nav`.
- T sells consume lots FIFO. If short-redemption modeling is enabled, lots held for fewer than the configured `short_redemption_days` use `short_redemption_cost_bps`; older lots use ordinary `redeem_cost_bps`.
- `run_t_trading` remains backward compatible: short-redemption fees are disabled unless `short_redemption_days > 0` and `short_redemption_cost_bps` is provided.
- `run_t_trading` can take per-fund redeem suspension dates. A sell signal on a suspended execution date is skipped, the pending signal is removed, and diagnostics record `reason=redeem_suspended`.
- `run_t_trading` can take per-fund purchase suspension dates through `purchase_suspensions` or `buy_suspensions`. A buy signal on a suspended execution date is skipped, the pending signal is removed, diagnostics record `reason=purchase_suspended`, and sell signals are not blocked by purchase suspension.
- `run_t_trading` supports `min_redeem_amount` and `min_redeem_shares`. If the execution-day sell amount or sell shares are below the configured threshold, the sell is skipped and diagnostics record `below_min_redeem_amount` or `below_min_redeem_shares`.
- `run_t_trading` supports optional `fee_schedule` for subscribe/redeem fees: rows match fund, side, execution date, gross subscribe amount or FIFO lot holding days; amount/holding-day tiers and effective dates are half-open; `fixed_fee` is supported; no-match rows fall back to scalar fees.
- T `DayResult.diagnostics["assumptions"]` records `next_nav_execution`, `cost_bps`, `redeem_cost_bps`, short-redemption settings, whether `fee_schedule` is enabled, whether redeem constraints are enabled, whether purchase restrictions are enabled, and whether minimum redeem constraints are enabled.
- Current T-side foundation includes signal/execution date separation, FIFO lots, short-redemption fees, subscribe/redeem suspensions, minimum redeem amount/share checks, `fee_schedule`, and diagnostics assumptions.
- These purchase, redeem, minimum-redeem, and fee-schedule rules are research/backtest execution constraints only. Calendar-day confirmation/settlement lag is documented separately under Settlement Lag Foundation. This is still a minimal research backtest foundation; it does not yet model QDII quota limits, real business-day/QDII settlement calendars, complete real fee-table coverage, adjusted/accumulated NAV backfill, and it does not approve production, shadow mode, parameter optimization, or real trading wiring.

## Current Research Route After T Constraint Foundation

- As of 2026-07-08, local `master` is at `906af5b Document backtest eligibility checker`; `origin/master` is at `3da22ac Add backtest eligibility checker`, so local is ahead by one docs-only memory commit until the next push. Earlier sync notes that stop at `8bc44ec`, `f9644e8`, `271dd7f`, `a5be08d`, `b23de72`, `06a6f97`, `662bb6f`, `b7bd04f`, `5d5cde5`, `6c24e693`, `42e9369`, `e9d717a`, `3611fae`, `7dcb2e9`, `16542af`, `bd1e636`, or `f94f5e5` are stale.
- The T-trading cost/constraint foundation remains research/backtest infrastructure only. It does not approve production, shadow mode, parameter optimization, or real trading wiring.
- The unit-only universe split rule is now documented as a docs-only decision package. The next step is only an optional minimal read-only audit script design if repeatable checker output is needed; otherwise keep document governance unchanged.
- Remaining high-priority integrity work is adjusted/accumulated NAV data coverage, real fund constraint coverage, real business-day/QDII fund-rule settlement calendars, locked baselines, and portfolio-level validation.
- DCA historical backtests now accept date-aligned `purchase_constraints` in `run_strategy` and `run_backtest`; default `purchase_constraints=None` preserves old unconstrained behavior.
- Historical constraints apply `purchase_status`, `daily_purchase_limit`, cash budget, and `min_purchase_amount` in that order after the model amount is produced.
- Latest recommendation output has `cap_latest_amount_by_purchase_limit` and `purchase_execution_status`, but this only covers the latest row and does not make historical backtests constrained.
- Minimal historical purchase-constraint input should be a `purchase_constraints` DataFrame aligned by `date` and `fund_code`, with `purchase_status`, `min_purchase_amount`, `daily_purchase_limit`, and optional metadata such as `source` and `report_date`.
- Before parameter optimization, lock NAV basis, signal/execution timing, fees, trading constraints, cash flows, benchmark, capital scale, and output metrics.
- Future optimization must use walk-forward, holdout, rolling-window, and sensitivity-grid checks, preferring stable parameter regions over a single best historical point.
- DCA optimization should focus on amount mapping; T optimization may only study research-only add/reduce triggers; fund-selection optimization may only study pool eligibility and candidate weights.
- All optimization conclusions default to research-only and must not enter `buy_amount`, shadow mode, or production. No parameter optimization, factor mining, shadow mode, or production wiring is allowed from the current foundation.

### NAV Basis Integrity

- Current main data flow treats `nav` as unit NAV, not accumulated NAV or confirmed adjusted NAV.
- `fetch_fund_nav_from_akshare` uses AkShare `indicator="单位净值走势"` and renames `单位净值` to `nav`.
- `data/raw/fund/nav` is the local raw/legacy unit-NAV layer; current Git tracked file count there is 0. Legacy local files may contain `date`, `nav`, and `daily_return`, but they do not provide confirmed `nav_type`, `acc_nav`, or `adjusted_nav` coverage.
- The only tracked accumulated-NAV samples are the force-add pilot files under `data/historical/nav`: `012922.csv`, `017641.csv`, and `021842.csv`. They contain `date`, `nav`, `unit_nav`, `daily_return_pct`, and `acc_nav`; they do not contain `adjusted_nav`, and `nav == unit_nav`.
- `docs/raw_data_dictionary.md` must not describe fund `nav` as adjusted unless the source and transform are confirmed. Current code should be documented as unit NAV / unconfirmed adjusted basis.
- Execution-layer trade shares should continue to use `unit_nav`.
- Research metrics such as return, drawdown, momentum, IC, and TFR should prefer `adjusted_nav`, then `acc_nav`, and only fall back to `unit_nav` with a `unit_nav_unadjusted` marker.
- Until fixed, historical backtests and research outputs are `unit_nav_unadjusted_research_only`, especially for dividend-paying funds where returns, drawdowns, IC, TFR, and DCA/T conclusions can be distorted.

### QDII NAV Basis Coverage Metadata MVP

- Current local closure adds an explicit research/backtest-only NAV basis coverage contract for the three tracked pilot NAV files and the QDII cross-market research loader.
- `docs/nav_historical_manifest.csv` now records `adjusted_nav_complete_positive`, `nav_basis_used`, `return_basis_candidate`, `return_basis`, `research_only`, `production_allowed`, `degraded`, and `degraded_reason`.
- The current pilot files have complete positive `acc_nav` and no `adjusted_nav`, so they are marked `nav_basis_used=acc_nav`, `return_basis=acc_nav_research_only`, `production_allowed=false`, `degraded=true`, and `degraded_reason=missing_adjusted_nav`.
- QDII research `load_nav_wide()` now carries `nav_basis_by_code`, `return_basis_by_code`, basis counts, and degraded markers in metadata/inventory notes. Forward-return panels use the selected research basis from that loader, but this remains research-only.
- Unit-only or legacy-`nav` files must be marked `unit_nav_unadjusted_research_only` and degraded. They must not be wrapped as adjusted returns or production-grade return evidence.
- `acc_nav` is not `adjusted_nav`. Complete `acc_nav` coverage can support an `acc_nav_research_only` basis, but it does not close real dividend, split, FX, cross-market NAV lag, real holiday calendar, fund-company rule, or sales-channel rule gaps.
- Execution price and trade-share math remain unit NAV. This metadata contract does not change settlement calendars, portfolio pending semantics, DCA sizing, T-trading execution, `daily_strategy`, shadow mode, production trading, factor mining, or parameter optimization.
- No real network fetch, `data/**` backfill, or `results/**` research output is implied by this closure.

### NAV Basis Coverage Inventory MVP

- `scripts\check_nav_basis_coverage.py` is a default read-only NAV basis coverage inventory checker. It reads the manifest, local NAV CSV directory, optional QDII/fund universe metadata, and optional fund names, then prints table/CSV/JSON to stdout.
- The checker is not a real backfill, not production return validation, not a network job, and not a data/output writer. It must not create directories or write `data/**` or `results/**`.
- The checker reconciles manifest-only, file-only, universe-only, and overlapping sources. It must not miss ignored local `data\historical\nav` files merely because the tracked manifest covers only the three pilots.
- All coverage rows keep `research_only=true` and `production_allowed=false`. Complete positive `adjusted_nav` can only be an `adjusted_nav_research_candidate`, not production approval.
- Current local data has no approved production `adjusted_nav` source.
- `acc_nav` remains distinct from `adjusted_nav`. Complete positive `acc_nav` can support `acc_nav_research_only`, but it does not close real dividend, split, FX, cross-market NAV publication lag, combined China/overseas holiday, fund-company calendar, or sales-channel rule gaps.
- Unit-only or legacy-`nav` files remain degraded `unit_nav_unadjusted_research_only`. Missing local NAV files are degraded with `missing_nav_file`.
- This closure does not affect `buy_amount`, DCA sizing, T-trading, `daily_strategy`, shadow mode, production trading, `api/**`, `data/**`, `results/**`, factor mining, or parameter optimization.

### Acc NAV Backfill Guard / Allowlist MVP

- Current local closure adds a guard / allowlist MVP for future accumulated-NAV backfill dry-run evaluation only.
- `docs\qdii_nav_backfill_allowlist.csv` is the machine-readable policy. It deliberately lists only the MVP decision rows: approved pilots, one out-of-universe observed candidate, and the six frozen-universe missing-NAV blockers.
- `scripts\check_acc_nav_backfill_guard.py` reads the allowlist and reuses `scripts\check_nav_basis_coverage.py` coverage rows, then prints a guard summary to stdout. It does not provide `--write`, does not run `scripts\backfill_acc_nav.py`, does not fetch network data, does not create directories, and does not write `data\**` or `results\**`.
- The frozen QDII universe is the current local `data\historical\funds_universe.csv` universe. Keyword and broad 港股/恒生/互联 hits are observation/candidate evidence only and must not automatically enter the approved universe.
- `012922` and `021842` are the only current `approved_acc_nav_pilot` rows with `approved_for_backfill_dry_run=true`. They are complete positive `acc_nav` inside the frozen universe, but they remain `acc_nav_research_only`, not `adjusted_nav` and not production-grade return evidence.
- `017641` is kept as `out_of_universe_candidate`: complete positive `acc_nav`, observed by QDII/keyword evidence, but not silently added to the frozen universe and not approved for dry-run backfill requests.
- `026207`, `026247`, `026292`, `026439`, `026647`, and `026704` are explicit `universe_missing_nav` blockers. Guard output must list them with `missing_nav_file`; missing universe NAV rows must not pass silently.
- `approved_for_production` remains `false` for every policy row. Coverage `production_allowed=true`, requested codes outside the approved dry-run allowlist, production-grade claims when `adjusted_nav` complete coverage is zero, or unit-only NAV mislabeled as `acc_nav` / `adjusted_nav` must fail the guard.
- `scripts\backfill_acc_nav.py` also enforces the allowlist policy before any fetch/write path. It no longer has implicit default fetch codes; fetch/write requires explicit `--codes`.
- `scripts\backfill_acc_nav.py --policy-only` is a no-network / no-write preflight that may run without `--codes` to print overall policy summary, or with `--codes` to validate only requested codes.
- Current coverage still has no approved production `adjusted_nav` source. This closure does not approve production returns, real backfill, shadow mode, DCA sizing changes, T-trading changes, `daily_strategy`, `api/**`, `core/trading/**`, factor mining, or parameter optimization.

### Backtest Credibility Gate MVP

- `scripts\check_backtest_credibility.py` is a read-only gate for whether current local backtest return evidence is credible enough to trust. It is not a production release gate, not a backfill, not a network job, and not a writer for `data\**` or `results\**`.
- The gate reuses `scripts\check_nav_basis_coverage.py` coverage rows and `scripts\check_acc_nav_backfill_guard.py` allowlist / guard policy. It must not call AkShare, `fetch_fund_nav_from_akshare()`, `scripts\backfill_acc_nav.py`, factor mining, shadow, production, optimization, or trading paths.
- Output is stdout only, in table or JSON format. Summary fields include local code counts, universe counts, missing-NAV counts, complete adjusted/acc NAV counts, unit-only degraded counts, production-allowed count, research-only count, QDII missing universe NAV codes, approved acc-NAV pilots, out-of-universe candidates, blockers, and status.
- Any `production_allowed=true` row is a blocker and yields `BACKTEST_CREDIBILITY_BLOCKED`. If complete positive `adjusted_nav` coverage is zero, the gate adds `missing_adjusted_nav_source`.
- Unit-only / legacy NAV rows and frozen-universe missing-NAV rows are blockers. Complete `acc_nav` can improve research evidence but still does not pass production when `adjusted_nav` is missing.
- With only research-only complete adjusted candidates and no blockers, the gate may report `RESEARCH_ONLY`; it still never emits or implies a production pass.
- Current local coverage is still not production-grade return evidence. This closure does not affect `buy_amount`, DCA sizing, T-trading, `daily_strategy`, `api/**`, `core/trading/**`, real backfill, `data/**`, `results/**`, factor mining, parameter optimization, shadow mode, or production trading.

### NAV And DCA Constraint Foundations

- NAV integrity foundation is partially complete: unified validation, `NavSelection`, return-basis selection, and `unit_nav_unadjusted` fallback marking are in place.
- Current raw NAV is still mostly `unit_nav`; `adjusted_nav` is not provided, and `acc_nav` coverage is limited to the three tracked pilot samples, so many historical studies still fall back to `unit_nav_unadjusted`.
- DCA historical `purchase_constraints` has basic wiring in `run_strategy` and `run_backtest`; default `purchase_constraints=None` keeps old behavior.
- Historical constraint order is fixed: `model_amount -> purchase_status -> daily_purchase_limit -> cash_budget -> min_purchase_amount`.
- Latest-only `purchase_execution_status` still serves only the latest recommendation and does not represent historical backtests.
- `fee_schedule` minimum implementation is complete for T backtests: subscribe/redeem schedule rows, half-open tiers, effective dates, `fixed_fee`, and fallback to scalar fees.
- Portfolio validation read-only design is complete. Current validation can at most prove the `unit_nav_unadjusted_research_only` pipeline; credible portfolio-return validation must wait until NAV basis, fee handling, and constraints are more stable.
- This is still not production-ready: `adjusted_nav`, full `acc_nav` coverage, full real fee-table coverage, real business-day/QDII settlement calendars, QDII quota, and portfolio-level baseline validation are not complete.
- All optimization and factor mining remain research-only and must not enter `buy_amount`, shadow mode, or production.
- Next priority should not be factor mining, parameter optimization, shadow mode, or production trading. If work continues from this closure, start with either real business-day/fund-rule settlement calendar design or portfolio-level validation design.

### Acc NAV Small Batch Backfill Boundary

- `scripts\backfill_acc_nav.py` is the controlled small-batch accumulated-NAV entry. It defaults to dry-run and writes only when `--write` is explicitly supplied.
- The entry is now gated by `docs\qdii_nav_backfill_allowlist.csv` before any fetch or write. `--codes` must be explicit for fetch/write; there is no default implicit fetch list.
- `012922` and `021842` are dry-run approved pilots only. `017641` is an observed candidate and must not enter the fetch path unless a future explicit policy update approves it.
- `--policy-only` performs allowlist/requested-code/coverage preflight only. It does not fetch, create directories, or write `data\**` / `results\**`.
- Write target is limited to `data\historical\nav\{code}.csv`; it does not synchronize `data\raw\fund\nav` and must not write `results\**`.
- The entry reuses `core.data_fetcher.fetch_fund_nav_from_akshare()` and requires `date`, `nav`, `unit_nav`, complete positive `acc_nav`, unique ascending dates, `nav == unit_nav`, and fetched row count not below any existing file.
- It must not create `adjusted_nav`, generate `daily_return`, or synthesize `acc_nav` from `unit_nav` without the fetcher marking the cumulative NAV source.

### Acc NAV Pilot Version Strategy

- The three accumulated-NAV pilot CSVs were force-add tracked despite the broader `data/historical/` ignore rule: `data/historical/nav/012922.csv`, `data/historical/nav/017641.csv`, and `data/historical/nav/021842.csv`.
- Pilot verification passed for all three files: `012922` has 1045 rows, `021842` has 469 rows, and `017641` has 769 rows; each has latest date 2026-07-03 and complete positive `acc_nav`.
- Pilot columns are `date`, `nav`, `unit_nav`, `daily_return_pct`, and `acc_nav`; there is no `adjusted_nav`, and `nav == unit_nav`.
- `data/historical/nav` remains ignored as a whole. The pilot files are tracked exceptions used as schema/regression samples, not evidence that full historical NAV has been committed.
- Default long-term strategy: do not put full `data/historical/nav` into ordinary Git. Keep full NAV data ignored and manage it with manifest/checksum records plus rerunnable scripts.
- `docs/nav_historical_manifest.csv` and `scripts/build_nav_manifest.py` are the pilot NAV manifest/checksum closure. They cover only the three tracked pilot CSVs and `python scripts\build_nav_manifest.py --check` is the fixed local check for accidental pilot data drift.
- `scripts\run_tests.py --check-nav-manifest` is the local test-runner entry for the same fixed manifest check. It calls `python scripts\build_nav_manifest.py --check` and does not change the default pytest path or other test commands.
- This pilot state is not a full 1979/1982 NAV backfill and is not production return evidence. It only improves limited accumulated-NAV coverage for research validation.
- The research boundary remains intact: any output that falls back to unit NAV must stay marked `unit_nav_unadjusted_research_only`, and the pilot `acc_nav` samples do not approve production, shadow mode, parameter optimization, or real trading wiring.

### Recent Closed Work

- `906af5b Document backtest eligibility checker`: recorded the Backtest Eligibility Checker MVP in project memory; docs-only, no checker logic/test/data/results/allowlist/manifest change, and no gate unlock.
- `3da22ac Add backtest eligibility checker`: added the read-only eligibility checker and unit tests; real current status is expected to remain `BACKTEST_ELIGIBILITY_BLOCKED` under the broader `BACKTEST_CREDIBILITY_BLOCKED` gate.
- `8bc44ec Document backtest evidence layer matrix`: documented evidence-layer and module-gate boundaries while keeping factor mining, optimization, shadow mode, and production disabled.
- `f9644e8 Add unit-only universe split audit`: added the unit-only universe split audit path without converting unit-only or `acc_nav` evidence into production-grade return evidence.
- `271dd7f Update memory for unit-only split rule next step`: updated project memory to point the next work at reproducible rule design after the 16 manual-identity rows and before any allowlist or row-level decision record.
- `a5be08d Document pending rule for unit-only universe split`: recorded that the asserted 60/51 split is not locally reproducible, that the 16-row manual-identity set and 111-row remaining pool are the current reproducible facts, and that a rule-design pass must precede any 51-row decision record.
- `b23de72 Document unit-only NAV queue and opacity rejection`: documented the 127-row in-universe unit-only remediation queue and the opacity-rejection principle; only `docs\project_memory.md` changed.
- `06a6f97 Update project memory after NAV credibility governance`: refreshed project memory after NAV credibility governance work while preserving the blocked gate and all false allowed flags.
- `662bb6f Document adjusted NAV source contract`: added a short docs-only adjusted-NAV source contract note; no schema, parser, fixture, test, data source, backfill, or gate logic was added.
- `8bb61ca Document adjusted NAV source feasibility`: recorded that no trusted or approved local `adjusted_nav` source exists and that the three complete `acc_nav` samples remain research-only.
- `e7ba981 Document unit-only NAV remediation stratification`: documented the 1977 unit-only degraded NAV split into 127 in-universe remediation rows and 1850 out-of-universe legacy observed rows.
- `550898d Document frozen-universe missing NAV triage`: recorded reason/notes-only policy triage for the six frozen-universe missing-NAV rows while preserving status and approval flags.
- `6d9f966 Document backtest credibility blocker taxonomy`: documented the legacy blockers, detailed blockers, coverage snapshot, and policy boundary after the blocker taxonomy MVP.
- `b7bd04f Add backtest credibility blocker taxonomy`: added detailed remediation blockers for adjusted-NAV source absence, acc-NAV research-only status, in-universe unit-only remediation, out-of-universe unit-only legacy observation, and frozen-universe missing-NAV policy while preserving the legacy blocked gate status.
- `5d5cde5 Add backtest credibility gate for NAV return basis`: added a read-only backtest credibility gate that reports current local return evidence as `BACKTEST_CREDIBILITY_BLOCKED` and explicitly keeps factor mining, optimization, shadow mode, and production disabled.
- `6c24e693 Gate acc NAV backfill with allowlist policy`: `scripts\backfill_acc_nav.py` now requires explicit `--codes` before any fetch/write path, supports no-network/no-write `--policy-only`, and enforces `docs\qdii_nav_backfill_allowlist.csv` before fetch or write.
- `c60ac8a Add acc NAV backfill guard allowlist MVP`: added the QDII accumulated-NAV allowlist policy and read-only guard summary for future dry-run eligibility; no production approval or real backfill.
- `6ef2ac0 Add read-only NAV basis coverage inventory`: added stdout-only NAV basis coverage inventory across manifest, NAV directory, universe, and fund names.
- `7bc85f0 Add QDII NAV basis metadata contract`: added NAV basis/degraded/research-only metadata for manifest and QDII research loader; QDII research defaults to dry-run and requires `--write` for outputs.
- `2928254 Add QDII fixture calendar contract for backtests`: added fixture-level QDII/fund rule calendar support for research/backtests only.
- `5c7d7f4 Enforce portfolio fee attribution invariant`: enforced explicit fixture fee attribution so `fees == subscribe_fee + redeem_fee + short_redemption_fee` for new portfolio validation scenarios.
- `71a70d7 Add deterministic portfolio accounting baseline fixtures`: expanded portfolio validation fixtures for deterministic expected-ledger accounting coverage.
- `bffc980 Add accumulated NAV fetch support`: `fetch_fund_nav_from_akshare()` now returns `date`, `nav`, and `unit_nav`; `nav == unit_nav`; `daily_return_pct` is optional; `acc_nav` is included only when AkShare cumulative NAV has complete positive coverage; failures or partial coverage fall back to unit-only without creating `adjusted_nav`.
- `0930c63 Expose read-only portfolio validation frontend`: the frontend consumes `/api/factor_sources` for source counts with local fallback, and exposes `/api/trades` plus `/api/portfolio_nav` only in a read-only research panel. The panel is not production return evidence and must not affect `buy_amount`, shadow mode, or production trading.
- `b1bba6b Add guarded accumulated NAV backfill entry`: `scripts\backfill_acc_nav.py` is the explicit dry-run/write-separated pilot backfill entry for `012922`, `021842`, and `017641`; it must not replace the old full raw backfill path or run as a silent full-data job.
- `3611fae Backfill accumulated NAV for pilot funds`: the three pilot CSVs under `data/historical/nav` were force-add tracked after validation; they remain exceptions inside an otherwise ignored data layer.
- `4d7de9f Document accumulated NAV data version strategy`: docs record the pilot-versus-full-data boundary, the force-add exception, and the default strategy of manifest/checksum plus rerunnable scripts rather than committing full NAV data.
- `e9d717a Add pilot NAV manifest checksum`: `docs/nav_historical_manifest.csv` and `scripts/build_nav_manifest.py` establish a rerunnable checksum manifest for the three tracked pilot CSVs; this is the current closure point for NAV pilot data integrity.
- `42e9369 Clarify NAV data documentation boundaries`: `docs/api_registry.md` and `docs/data_dictionary.md` record the pilot-manifest boundary without implying full historical NAV coverage or production return validation.
- Current local closure adds `scripts\run_tests.py --check-nav-manifest` as the test-runner entry for `python scripts\build_nav_manifest.py --check`; it is a local checksum guard only and does not affect `buy_amount`, shadow mode, or trading-side logic.
- These closures do not authorize full NAV ingestion into Git, production trading, shadow mode, parameter optimization, or claims of production-grade portfolio returns.

## GitHub Sync State

- Remote repository is `https://github.com/handlast/qdii-fund-strategy.git`.
- As of 2026-07-08, local `master` is at `906af5b Document backtest eligibility checker`; `origin/master` is at `3da22ac Add backtest eligibility checker`. Local is ahead by one docs-only memory commit.
- Earlier sync notes that stopped at `8bc44ec Document backtest evidence layer matrix`, `f9644e8 Add unit-only universe split audit`, `271dd7f Update memory for unit-only split rule next step`, `a5be08d Document pending rule for unit-only universe split`, `b23de72 Document unit-only NAV queue and opacity rejection`, `06a6f97 Update project memory after NAV credibility governance`, `662bb6f Document adjusted NAV source contract`, `b7bd04f Add backtest credibility blocker taxonomy`, `5d5cde5 Add backtest credibility gate for NAV return basis`, `6c24e693 Gate acc NAV backfill with allowlist policy`, `42e9369 Clarify NAV data documentation boundaries`, `e9d717a Add pilot NAV manifest checksum`, `3611fae Backfill accumulated NAV for pilot funds`, `7dcb2e9 Document fee schedule and validation route`, `16542af Add T trading fee schedule support`, `bd1e636 Add T trading purchase and redeem constraints`, or `f94f5e5 Document TFR research boundaries` are stale.
- GitHub authentication was completed with `gh auth login` as user `handlast`.
- The broader working tree still contains many pre-existing dirty and untracked files; future commits must stay narrow and must not use `git add -A`.

## Frontend API Exposure Audit

- `api/server.py` is the FastAPI backend for `api/static/app.js`. `tools/dashboard.py` is a separate zero-dependency dashboard with its own embedded frontend and should not be mixed into the FastAPI exposure audit unless explicitly merging dashboards.
- The FastAPI frontend already calls the main overview, NAV, daily signal, daily fetch, TFR, A-share state, policy batch, IC test, cache build, GP register, and backtest routes.
- Backend routes present but not directly exposed in `api/static/app.js` include several diagnostic or legacy endpoints: `/api/ga_ic_test`, legacy `/api/ic_test`, `/api/factor_cache/factors`, `/api/cache/status`, `/api/factor_cache/uncached`, and `/api/factor_cache/build_missing`.
- `/api/factor_sources` is front-end consumed only for factor source dropdown counts, with local fallback from `/api/factors` or `/api/ic/factors`; it must not change GA, IC, or factor calculation logic.
- Advanced IC evaluation POST routes `/api/ic/multi_period`, `/api/ic/quantile`, `/api/ic/group`, and `/api/ic/full_eval` exist, but the current frontend primarily uses the WebSocket `factor_eval` task plus `/api/ic/eval_results`; these direct REST routes are not exposed as standalone controls.
- Portfolio/trading read endpoints `/api/trades` and `/api/portfolio_nav` are exposed only in the read-only "组合验证 / 交易流水" frontend panel. The panel is research-only, can at most show `unit_nav_unadjusted_research_only`, is not production return evidence, and must not affect `buy_amount`, shadow mode, or production trading.
- Policy component endpoints `/api/policy/sector_trend`, `/api/policy/heatmap`, `/api/policy/report_sentiment`, and `/api/policy/events` are mostly superseded in the current frontend by `/api/policy/batch`; expose them only if a separate debug or drilldown panel is needed.
- Generic task REST routes `/api/tasks`, `/api/task/{task_id}`, and `/api/task/start/{task_name}` exist, while the frontend mostly uses `/ws/task` plus task-specific starters. A future task-center panel could expose them read-only first.
- Do not expose research, GA/GP, IC, or task-start endpoints as production recommendations. Any new frontend exposure must label research-only routes clearly and must not affect `buy_amount`, shadow mode, or production trading.

## Market And Macro Data

- `data\sp500_valuation.csv` was restored to a usable production file with latest date 2026-05-31, within the 95-day stale guard as of 2026-07-05.
- `data\sp500_breadth.csv` is usable only as a proxy, latest date 2026-07-02, within the 7-day stale guard as of 2026-07-05.
- The breadth source is `proxy_etf_rsp_spy`; never describe it as true S&P 500 constituent breadth.
- A-share raw CSV backfill is not full green. Treat it as partially backfilled unless revalidated.

## A-Share Market State

- A-share sidecar output exists under `data\factor\daily\a_share_market_state`.
- Official anchor for 2026-07-03:
  - `a_share_score = 66.12`
  - `a_share_regime = strong`
  - `top_style = 中证500`
  - component scores: trend 53.64, breadth 77.78, liquidity 73.31, style 76.41, risk 53.74
- A-share stock JSON coverage at validation time:
  - 683 total stock JSON files
  - 680 fresh to 2026-07-03
  - stale symbols: 000524 to 2026-06-23, 601369 to 2026-06-26, 688072 to 2026-06-26
- The A-share breadth used here is a local 683-stock sample proxy, not a production-grade full-market breadth source.

## Production Decision On A-Share State

- `a_share_market_state` remains a sidecar / environment note only.
- It must not change 012922 or 021842 buy amounts.
- It must not feed `score`, `execution_score`, `score_to_amount`, pause logic, or purchase-limit logic.
- It must not be described as a buy signal.
- Suggested wording:
  - `A股市场状态：strong（旁路观察；不改变本次买入金额；历史与 GP 验证未证明其可作为稳定买入信号）`

## A-Share Market State Read-Only Display

- Backend read-only display interfaces now exist:
  - `GET /api/a_share_market_state/latest`
  - `GET /api/research/a_share_market_state_gp`
- Confirmed implementation commit:
  - `779c8a7523f6548d431ccde32a0078ccf843c747`
- Memory-only follow-up commit:
  - `0a3543914552b55d422ce62a6b221ed24fc87e83`
- The daily signal page has a top-level `A股市场状态` card before `dailyKpi`.
- These interfaces and the frontend card are display-only. They are not trading signals and must not affect buy amounts.
- `GET /api/a_share_market_state/latest` must keep `is_trading_signal=false` and `affects_buy_amount=false`.
- `GET /api/research/a_share_market_state_gp` must keep `status=failed`, `reason=no_gp_rule`, `production_allowed=false`, `shadow_mode_allowed=false`, and `ga_allowed_now=false` unless a future explicit research cycle revalidates and the user approves changing the boundary.
- Do not rewrite the failed GP/GA result into trading advice, a buy/sell hint, a risk-on/risk-off recommendation, or a shadow-mode candidate.
- A-share market state remains outside shadow mode, production allocation, `daily_strategy` buy amount logic, and any 012922/021842 order-sizing path.

## Simple Daily Signal

- `GET /api/daily_signal/simple` is the read-only lazy daily summary endpoint.
- Confirmed implementation commit:
  - `4cbe9f41ca0d3b4407252167fb06d008cbe0ed4b`
- Memory-only follow-up commit:
  - `00e127803262a373741dc73608c3de1e609c182d`
- It gives one daily user-facing signal while keeping fund selection dynamic.
- Target scope is not hardcoded to 012922/021842.
- `actionable_funds` may only come from current holdings or explicitly configured daily funds in `core.config.FUNDS`.
- Current holdings should be read before configured daily funds, using positions data such as `positions.db`, holding CSV files, or position history.
- Existing `*_today_buy_amount.csv` and `*_latest_recommendation.csv` files are read only as signal outputs; the endpoint must not run fetch, backfill, daily pipeline, LLM/news, or any network flow.
- `dynamic_pool.json` and watchlist funds are observation-only. They may appear under `watchlist_funds`, but must not generate real `buy_amount` unless they are also held or explicitly configured for daily signals.
- A-share market state and GP/GA research results are context/warnings only.
- They must not affect `signal`, `action`, or `buy_amount`, and must not create trading advice.
- If there are no held funds and no configured daily funds, return no-action/unavailable instead of recommending a new fund.
- The UI card is for display only and must not imply automated trading.

## Current Product State

- The stable daily signal path is now considered functionally closed for daily use:
  - signals-only refresh entry exists
  - daily fetch signal boundaries are clarified
  - stale optional market data guards exist
  - configured fund signal args are centralized
  - simple daily summary API and UI card exist
- The A-share market-state product line is also considered closed at read-only sidecar scope:
  - official state JSON generation exists
  - latest state API exists
  - GP research API exists
  - daily signal page display exists
  - project memory records the no-trading boundary
- There is no current approval to connect A-share state, GP, or GA to live allocation, shadow mode, or buy amounts.
- The default next step is not more production wiring. If future work continues, it should start as research-only and stay separately scoped.

## Backtest Integrity And Fund Factor Plan

- Backtest framework integrity has priority over factor mining and parameter optimization. Do not treat any strategy return as reliable until signal timing, execution timing, NAV visibility, fee/slippage assumptions, cash-flow accounting, and baseline comparisons are audited.
- The intended high-level strategy structure is layered:
  - policy, official-news, and domestic industry signals route or select domestic fund pools;
  - overseas macro and market signals route or select QDII fund pools;
  - daily factors, NAV/K-line structure, and technical indicators may drive research-only T-trading signals;
  - fund manager, fund scale, holdings, style drift, concentration, fee, and long-horizon risk/return quality are slow fund-selection factors, not direct daily T triggers.
- Fund factors must be classified by usable frequency before integration:
  - slow factors: fund manager, fund company, scale, holdings, style drift, long-term drawdown control, fee, and peer-rank stability; use for fund quality and eligibility.
  - medium-speed factors: policy signals, official media confirmation, industry research, sector prosperity, overseas macro, FX, rates, credit spreads, VIX, and major overseas index trends; use for theme routing and fund-pool selection.
  - fast factors: NAV trend, moving averages, momentum, drawdown position, volatility, RSI, Bollinger position, MACD-style trend confirmation, consecutive up/down days, and unusual NAV moves; use only for daily signal or research-only T logic after timing checks.
- "Main force" style inputs must be converted into observable fund-appropriate proxies before research use. Valid proxy families include ETF volume/turnover, ETF premium/discount, ETF share changes, fund share changes, purchase/redemption status, QDII premium/limit state, and linked index/sector flow proxies. Do not use vague stock-style main-force labels as factors.
- CCTV/news/official-source inputs should be treated as source credibility, official confirmation, policy strength, affected industry, and implementation-probability features. They are not truth or buy/sell labels by themselves.
- Industry research reports may become research-only factors only after extraction records source, date, affected sector, direction, confidence, and publication lag. Research report views must be validated with coverage, IC, and out-of-sample stability before entering any selection logic.
- Daily signals may ingest factors only through explicit factor inputs with documented lag, polarity, missing-data behavior, and tests. DCA `execution_score` remains high-score-buy-more; T `t_score` remains low-score-buy/high-score-sell.
- Factor mining and parameter optimization should start only after a backtest integrity audit passes. The expected sequence is: audit backtest framework -> lock baselines -> build factor dictionary -> run coverage/IC/stability checks -> connect to research-only selection or T studies -> walk-forward/holdout validation -> research-only shadow observation -> explicit approval before any production connection.
- Optimization should look for stable parameter regions across time, funds, costs, and neighboring parameter values, not a single best historical point.

## Future Research Direction

- Do not reopen unified A-share market-state timing for all funds unless there is a new explicit research design.
- If the user asks for more A-share timing research, prefer a single-theme fund-pool study first, such as新能源 or 科技成长, with theme-specific factors.
- Future research should use fixed train/test boundaries, locked 2025-2026 sample-out data, de-duplicated fund share classes, and explicit cash-cushion attribution.
- Any future GP/GA experiment must remain research-only until a fixed, non-no-op candidate passes hardened gates before test tuning.
- Do not use the current `strong` state as a buy signal, risk-on instruction, or automatic DCA multiplier.

## Targeted Factor Routing

- TFR means identifying the asset, industry, or market where a factor is economically applicable first, then routing the factor only to the matching fund pool for validation.
- The TFR routing design window is complete:
  - `results\research\tfr_routing_matrix.md`
  - `results\research\tfr_routing_matrix.csv`
  - 19 routes, required columns present, and every `production_allowed` value is `false`.
- Current status: the TFR framework is a valid research design, but it is research-only. It is not approved for production trading, shadow mode, daily_strategy, buy amount changes, GP, or GA.
- A-share sector TFR conclusions:
  - 科技成长 and 金融/红利/周期 have sample-out direction and may enter research-only shadow observation.
  - 新能源 and 宽基/指数主题 are treated as in-sample or non-targeted noise for now; sample-out control checks did not prove the routed theme pool is clearly better than the full-market control.
  - 消费 and 医药 are low confidence because the usable pools are too small: 消费 23 funds, 医药 13 funds.
  - Do not continue 新能源 or 宽基/指数主题 as the next TFR production candidate without a new explicit research design.
- QDII cross-market TFR conclusions:
  - Research-only candidate factors: DXY 60D, USD/CNY level/change, US10Y/TIPS10Y, credit_spread, and crude_oil_vol_20d.
  - DXY 60D is mostly negative for 美国科技/纳指、全球成长、商品 QDII.
  - USD/CNY is directionally positive for 港股科技/港股互联网.
  - US10Y/TIPS10Y and yield_spread_us have direction for 港股科技 and 全球成长, but the economic interpretation is complex.
  - credit_spread, VIX, and crude_oil_vol are better treated as risk-pressure or reversal explanation variables than direct trading signals.
  - Proxy-heavy or sample-insufficient items must not be traded: sp500_breadth/RSP-SPY proxy breadth, SPY/QQQ/Nasdaq/local ETF/global growth proxies with train/test sign flips, sp500_valuation/CAPE/PE with too little test sample, and 港股科技 tests without a confirmed local HSTECH proxy.
- Production boundary: until a route passes portfolio-level backtest, research-only shadow observation, and explicit user approval, TFR must not affect `buy_amount`, `daily_strategy`, shadow mode, trading suggestions, or any 012922/021842 order-sizing path.

## TFR Observation History

- TFR observation history is complete as a research-only feature.
- Confirmed implementation commit:
  - `7410995 Add TFR observation history API`
- Backend interfaces:
  - `GET /api/tfr/daily_observation/history`
  - `GET /api/tfr/daily_observation?record=1`
- Snapshot path:
  - `results\research\tfr_observation_history\YYYY-MM-DD.json`
- Ordinary `GET /api/tfr/daily_observation` does not write snapshot files.
- Snapshot files contain only observation status and pending outcome fields.
- Snapshot files must not contain `buy_amount` or trading actions.
- Fixed production boundary:
  - `production_allowed=false`
  - `is_trading_signal=false`
  - `affects_buy_amount=false`
- The feature remains research-only and must not affect `daily_strategy`, `buy_amount`, trading advice, or any 012922/021842 order-sizing path.

## A-Share Fund Timing Research

- Expanded A-share fund pool validation found only weak full-sample direction and no reliable 2025-2026 out-of-sample edge.
- Sample-out 2025-2026 theme-equal validation failed:
  - 5D Spearman -0.0138, strong minus weak/panic -0.17 pct
  - 20D Spearman -0.0030, strong minus weak/panic -0.19 pct
  - 60D Spearman -0.0875, strong minus weak/panic -0.84 pct
- Simple regime timing did not beat fixed DCA in a production-worthy way.
- `panic` can contain rebound windows; do not interpret regimes linearly as strong=buy and panic=sell.

## GP Research Result

- Research script: `scripts\research_a_share_market_state_gp_dca.py`.
- Report: `results\research\a_share_market_state_gp_report.md`.
- Initial loose research found a rule, but it failed acceptance:
  - `style_score >= 1.1998z` then half allocation, otherwise normal allocation
  - raw `style_score` threshold about 77.02
  - nodes=1, depth=1
- 2025-2026 sample-out result:
  - baseline total return 61.91%, max drawdown -21.86%, Calmar 1.266
  - GP total return 55.54%, max drawdown -20.00%, Calmar 1.259, invested ratio 85.71%
- The loose GP result failed acceptance:
  - total return below baseline
  - Calmar not improved
  - key themes did not pass stability checks
  - invested return improvement is mainly cash-cushion / lower-investment effect
- After tightening the research objective and acceptance gates, no GP rule survived constraints:
  - final acceptance reason: `no_gp_rule`
  - invested ratio is now a hard constraint at >= 95%
  - total return below baseline is a hard rejection
  - validation rule selection includes key-theme stability
  - no-op / baseline-identical rules do not count as theme-stable
- Tightened validation command completed with: `No GP rule survived constraints`.
- Conclusion: GP did not prove the signal is more than noise fitting. Do not enter shadow mode.

## GP / GA Research Guardrails

- Current GP implementation does not show an obvious same-day leakage bug: train standardization, train thresholds, and next-trade signal shift are present.
- The previous loose objective was distorted: fitness over-rewarded invested return, invested-ratio penalties were too soft, acceptance allowed 85% invested ratio, and validation did not enforce theme stability.
- The research-only script was tightened:
  - invested ratio >= 95% is a hard constraint
  - total return below baseline is rejected
  - fitness prioritizes total return and Calmar; invested return is only weak auxiliary evidence
  - key-theme stability is checked in validation, especially新能源、科技成长、宽基/指数主题
  - cash-cushion attribution separates total-return alpha, invested-return alpha, Calmar alpha, drawdown alpha, and invested-ratio gap
- GA is not allowed to continue from the current state because there are no valid GP candidates.
- GA may be used only as research-only validation weighting after fixed, non-no-op GP candidates already satisfy the tightened gates.
- Test data must remain fully locked; do not tune on 2025-2026.

## GP And Random-Forest Factor Selection Decision

- GP remains a research-only candidate-factor discovery mechanism. It may
  propose nonlinear expressions, but a GP expression is not a strategy, an
  approved factor, or evidence of investable alpha by itself.
- The current GP paths are separate:
  - `scripts\gp_factor_evolve.py` writes walk-forward expression candidates to
    `data\factor\ic\gp_evolve_*.json` for research and UI display.
  - The `/api/gp_register` path can compute, cache, and register a specifically
    selected expression through `data\factor\gp\gp_factors.json`, but that file
    was absent during the 2026-07-11 read-only inspection; current evolved
    expressions were therefore not active registered GP factors.
  - `composite_evolved_mom_quality = abs(mom_1m) * gain_loss_ratio` is a prior
    GP discovery manually frozen as an ordinary composite research factor.
  - A-share market-state GP is a separate DCA multiplier study and remains
    failed with `no_gp_rule`.
- Historical GP artifacts must not be promoted on headline IC alone. In
  particular, very high reported OOS IC requires a timing, label, fill,
  duplicate-sample, and NAV-basis audit before it can be interpreted as signal.
- Random forest is approved only as a future research challenger for factor
  selection after the data and backtest gates permit factor research. It must
  not replace the current rule score, write `execution_score`, affect
  `buy_amount`, enter shadow mode, or become a production recommendation.
- Intended random-forest role: screen base factors and GP candidates for
  incremental nonlinear information after data-quality, economic-identity,
  IC/IR, significance, stability, and correlation filtering.
- Do not select factors from impurity/Gini importance alone. Required research
  design is time-ordered walk-forward training, test-only permutation
  importance, grouped permutation for correlated factors, multiple seeds and
  windows, and locked holdout data. Random train/test splitting is prohibited.
- The future comparison must use the same frozen universe, labels, timing,
  costs, and execution assumptions for three challengers: current rule score,
  IC/IR selection, and IC/IR-prefiltered random-forest selection. Evaluate OOS
  IC/IR and importance stability first; only after credible return data exists
  may cost-adjusted return, drawdown, turnover, exposure, and benchmark-relative
  performance be cited.
- Candidate retention should prefer the intersection of stable IC/IR, stable
  grouped OOS permutation importance, independent economic meaning, and low
  redundancy. Random-forest importance is supporting evidence, not automatic
  factor admission.
- Current authorization remains unchanged: `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. No random-forest implementation or experiment is
  authorized while the backtest credibility and eligibility gates are blocked.

### TODO - GP And Random-Forest Route

1. Complete: synthetic contract mechanics.
2. Complete: minimum real-source contract design and four independent reviews.
3. Complete: formal contract status closeout
   (`REAL_SOURCE_CONTRACT_APPROVED` via
   `ff24762ee35f81c4702eba4d2a27ca5021066c5b`).
4. Next: design and freeze the assembly scope for a real-source evidence packet;
   do not execute a probe.
5. Then: submit the real evidence packet.
6. Then: independent packet admission review.
7. Only after packet `PASS` may bounded probe eligibility be discussed.
8. Probe execution still requires a separate, bounded, explicit authorization.
9. After adjusted NAV and backtest Gate clearance, GP/RF factor research may be
   considered.
10. RF remains only a research challenger after IC/IR prefilter and does not
    enter `buy_amount`.
11. Before any factor experiment, obtain an approved return basis and explicit
    Gate re-evaluation that permits factor mining and optimization research.
12. Perform a read-only design audit of factor timestamps, labels, cross-fund
    forward-fill behavior, duplicate samples, frozen universe membership, and
    QDII publication/visibility timing. Treat the current high GP OOS IC as
    untrusted until this audit closes.
13. Freeze a research protocol: universe, factor dictionary, train/test windows,
    purge/embargo rule, forward-return label, costs, seeds, correlation groups,
    baselines, metrics, and rejection thresholds. Keep the final holdout locked.
14. Only after explicit authorization, build a research-only random-forest
    challenger using training-window IC/IR preselection and test-window grouped
    permutation importance. Do not connect it to production scoring.
15. Compare current rules, IC/IR, and RF-assisted selection on identical
    walk-forward folds. Reject RF if importance is unstable, incremental OOS
    signal is absent, or any apparent gain disappears after costs and exposure
    matching.
16. Independently review any surviving factor set. A later shadow proposal
    requires a separate decision; production wiring always requires explicit
    approval.

### Explicit non-TODO / forbidden now

- No random-forest training, feature selection, parameter search, or report.
- No new GP evolution, GP registration, GA continuation, or factor promotion.
- No use of current GP result files as production evidence.
- No change to `core\scoring.py`, `daily_strategy`, `execution_score`,
  `score_to_amount`, or `buy_amount` from GP or random-forest results.
- No factor mining, optimization, shadow mode, production wiring, or Gate
  bypass while the current allowed flags remain false.
- No API call, endpoint probe, fetch, scrape, real sample generation,
  transform, checker, pipeline, or backtest for the real-source route.
- No `data/**` or `results/**` writes for that route.

## Do Not Do Without Explicit User Approval

- Do not connect A-share state or GP/GA results to production buy amounts.
- Do not modify `daily_strategy` allocation logic for 012922 or 021842 based on A-share state.
- Do not call A-share state `strong` a buy signal.
- Do not run full data backfills or slow network-heavy jobs by default.
- Do not clean or delete CSV outputs as part of unrelated research.
- Do not commit research outputs or code unless the user explicitly asks for a commit and the staged range is reviewed.
- Pilot NAV manifest/checksum 已建立，仅覆盖 tracked 的 012922/017641/021842 三个 pilot CSV，仍不代表全量 NAV 入库。

## Portfolio Baseline Checker Closure

- `scripts/check_portfolio_baseline.py --check` adds a read-only portfolio baseline checker over `tests/fixtures/portfolio_validation` only; it is a local regression guard, not a data backfill, network job, shadow-mode hook, or production trading path.
- The fixture is an immediate-confirm research baseline with `return_basis=unit_nav_unadjusted_research_only`, `production_allowed=false`, and `execution_timing=current_immediate_confirm_research_baseline`.
- The checker validates fixture math for cash, position value from `positions * nav`, fees, portfolio value, daily return, open-position count, and trade count. Passing this fixture does not prove production returns or adjusted/accumulated NAV correctness.
- This closure does not change `buy_amount`, shadow mode, production trading, `daily_strategy`, or any core trading logic.
- The earlier read-only settlement-lag test-surface design has now advanced to the Settlement Lag Foundation below.

## Settlement Lag Foundation

- The prior Immediate Next TODO for test-first T trading confirmation / settlement lag is complete in the current local closure.
- Implementation scope stayed narrow: `tests/test_t_trading_e2e.py`, `core/trading/position.py`, `core/trading/executor.py`, `core/trading/engine.py`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- `subscribe_confirm_lag_days` controls calendar-day subscription confirmation lag. Before confirmation, bought shares stay in pending subscriptions and do not enter `positions` or FIFO `lots`.
- `redeem_settlement_lag_days` controls calendar-day redemption cash settlement lag. Before settlement, redeemed cash stays as pending redemption receivable and does not enter available `cash`.
- `total_value` includes available cash, confirmed position market value, and pending redemption receivable. Available cash excludes pending redemption receivable, and position market value uses confirmed shares only.
- Short-redemption holding period starts from the subscribe confirmation date.
- Diagnostics record `settlement_lag_basis: "calendar_days"` with the active lag assumptions.
- This is research/backtest-only execution plumbing. It does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, factor mining, parameter optimization, NAV manifest, portfolio baseline fixture, `data/**`, `results/**`, `api/**`, `strategies/**`, or scripts.
- Validation for this closure: `py_compile` passed; `tests/test_t_trading_e2e.py` passed with 30 tests; `tests/test_research_dca_t_bridge.py tests/test_daily_strategy_math.py` passed with 24 tests; `scripts/run_tests.py --check-nav-manifest` passed; `scripts/check_portfolio_baseline.py --check` passed.
- Remaining limitation: settlement lag is still `calendar_days`, not a real trading-day calendar, business-day calendar, holiday-roll convention, or QDII fund-company settlement-rule calendar.
- Next priority should not be factor mining, parameter optimization, shadow mode, or production trading. If work continues, first design either real business-day/fund-rule settlement calendars or portfolio-level validation.

## Settlement Lag Calendar Resolver MVP

- Current local closure extends the Settlement Lag Foundation with a pluggable settlement-date resolver for T-trading research/backtests.
- Scope stayed narrow: `tests/test_t_trading_e2e.py`, `core/trading/settlement_calendar.py`, `core/trading/engine.py`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- `settlement_lag_basis` now supports `calendar_days` and `business_days`; omitting it keeps the default `calendar_days` behavior.
- `calendar_days` preserves the prior natural-day lag semantics, including confirmation / settlement dates that can fall on non-NAV days and only appear in portfolio state on the next NAV loop date.
- `business_days` is a fixture-only research/backtest resolver. It starts counting after the execution date, skips weekends, and skips dates passed through `settlement_holidays`.
- This MVP does not implement real China/overseas trading calendars, QDII fund-company rules, fund announcements, channel-specific settlement, quota limits, shadow mode, production trading, factor mining, or parameter optimization.
- Portfolio accounting semantics are unchanged: pending redemption receivable enters `total_value` but not available `cash`; confirmed shares only enter positions/lots after confirmation; lot `buy_date` remains the confirmation date; short-redemption holding period still starts from lot `buy_date`.
- Diagnostics now record the lag basis, roll rule, business-day calendar enabled flag, and settlement holiday fixture count/status.
- Next priority remains either portfolio-level validation or real fund-rule / business-day calendar design. Do not route this work into factor mining, parameter optimization, shadow mode, or production wiring.

## QDII Fixture Rule Calendar And NAV-Basis Contract MVP

- Current local closure extends the T-trading settlement resolver with `fund_rule_calendar`, an optional fixture-level QDII/fund rule input for research/backtests only.
- Rule rows may match `fund_code`, `side`, `trade_date`, `lag_days`, `lag_basis`, `settlement_holidays`, and `roll_rule`, and may return subscribe `confirm_date` / `confirmation_date` or redeem `settlement_date`. Missing rules fall back to the existing `calendar_days` / `business_days` behavior.
- `lag_days <= 0` still resolves immediately to `trade_date`, even when QDII fixture rules are present.
- Engine diagnostics now mark `fund_rule_calendar_enabled` and `qdii_fixture_rule_enabled`; Portfolio pending semantics are unchanged.
- QDII fixture tests lock the research accounting boundary: pending subscriptions do not enter positions/value before confirmation, pending redemption receivable enters `total_value` but not available `cash`, and short-redemption lot `buy_date` remains the confirmation date.
- NAV integrity remains separate from settlement rules: execution price uses unit NAV, return metrics may prefer adjusted/acc NAV when actually present, and unit-only QDII fixtures must not be relabeled as adjusted or production-grade.
- This is not a production QDII calendar. It does not implement real fund-company announcements, sales-channel settlement rules, China+overseas combined holidays, quota limits, NAV publication SLAs, factor mining, parameter optimization, shadow mode, or production trading.

## QDII Fund Rule Calendar Proof Contract Next Step

- This docs-only closure defines the read-only proof contract for the `fund_rule_calendar_not_production` blocker. It does not implement a real calendar, fetch announcements, write data/results, change strategy logic, or change gate status.
- Current fixture-level `fund_rule_calendar` can only prove accounting behavior when explicit rules are supplied: delayed subscribe confirmation, delayed redeem settlement, pending subscription exclusion from positions/value, pending redemption receivable inclusion in `total_value`, and short-redemption holding period from confirmed lot `buy_date`. It cannot prove real QDII executable timing or availability.
- A future real calendar/rule source must provide source identity and provenance before it can enter the proof chain: provider/source identity, `fund_code`, sales channel, rule effective dates, subscribe confirmation rule, redeem settlement rule, China holiday calendar, overseas market holiday calendar, combined holiday roll convention, NAV `valuation_date`, NAV `publication_date`, NAV `visible_date`, quota semantics, purchase suspension semantics, redeem suspension semantics, retrieval method, source version, manifest/checksum/config/command/commit.
- Required timing separation: `trade_date`, confirmation date, settlement date, NAV valuation date, NAV publication date, and NAV visible date must be distinct fields or explicitly mapped by source rules. A NAV date alone is not proof that the value was visible to the strategy or executable for a trade.
- Required channel separation: fund-company rules and sales-channel rules must not be mixed unless the source contract states the applicable channel, effective dates, and conflict-resolution rule. A generic fund rule cannot be assumed to apply to every broker/platform/sales channel.
- Mandatory rejection rules: weekend-only `business_days` is not a real QDII calendar; fixture `fund_rule_calendar` rows are not production trading rules; hand-written holiday tables without source provenance are not accepted; NAV date must not be treated as visible date; fund-company and sales-channel rules must not be merged silently; this contract must not be used to start backtests for conclusions, optimization, shadow observation, or production.
- Allowed next step is limited to read-only calendar-rule candidate evaluation design, fixture tests for rejection semantics, and a source provenance checklist. That future work must still avoid fetch/backfill, `data/**`, `results/**`, allowlist/manifest changes, factor mining, optimization, shadow mode, and production wiring unless explicitly assigned in a later scope.
- Promotion condition remains future-only: `fund_rule_calendar_not_production` can only be reconsidered after real source provenance, effective dates, channel rules, China and overseas holidays, combined roll convention, NAV lag/visibility, quota and suspension semantics, manifest/checksum/config/command/commit evidence, and checker evidence are all closed, followed by explicit gate re-evaluation. This round does not move the blocker out.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Portfolio Validation MVP

- Current local closure extends `scripts/check_portfolio_baseline.py --check` from one immediate-confirm fixture into a deterministic portfolio accounting fixture suite.
- Scope stayed narrow: `scripts/check_portfolio_baseline.py`, `tests/test_portfolio_baseline_validation.py`, `tests/fixtures/portfolio_validation/**`, `docs/daily_signal_math_contract.md`, and `docs/project_memory.md`.
- The checker discovers the legacy root fixture plus direct scenario subdirectories. A scenario subdirectory without `manifest.json` fails clearly instead of being silently ignored.
- New scenario fixtures cover immediate confirmation, calendar-day confirmation/settlement lag, business-day fixture dates, short-redemption fee attribution, and NAV basis marker protection.
- The accounting baseline validates `cash`, `confirmed_position_value`, `pending_subscription_amount`, `pending_redemption_receivable`, `total_value`, fee attribution, `daily_return`, `n_positions`, `n_trades`, and `nav_basis_used`.
- `pending_subscription_amount` remains outside `total_value`; `pending_redemption_receivable` enters `total_value` but not available `cash`; confirmed shares only enter position value after `confirm_date`.
- `production_allowed` must be `false`; `return_basis` and `nav_basis_used` must stay marked `unit_nav_unadjusted_research_only` for the current fixture set.
- This is an expected-ledger portfolio accounting baseline, not a full T-trading engine replay, not real QDII settlement validation, not adjusted/accumulated NAV completeness, and not production return evidence.
- This closure does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, `api/**`, `strategies/**`, `data/**`, `results/**`, or core trading engine paths.
- The next priority still must not be factor mining, parameter optimization, shadow mode, or production wiring. Real QDII calendars, full fund-rule settlement, full adjusted/acc NAV coverage, and production-grade portfolio validation remain incomplete.

## Portfolio Validation Proof Contract Next Step

- This docs-only closure defines the read-only proof contract for the `portfolio_fixture_only_validation` blocker. It does not run a real portfolio backtest, generate `results/**`, change trading logic, or change gate status.
- Current portfolio validation proves deterministic fixture accounting invariants only: `cash`, confirmed position value, pending subscription amount, pending redemption receivable, total value, fee attribution, `daily_return`, `n_positions`, `n_trades`, and `nav_basis_used`.
- Current fixture success cannot prove production-grade portfolio returns because the fixtures still use `unit_nav_unadjusted_research_only`, lack qualified NAV basis per fund, real fund-rule/QDII calendars, real fee-table and trading-constraint coverage, real input manifests, full T-engine replay, benchmark definition, and cash-flow/performance attribution.
- Future production-grade portfolio validation must provide qualified NAV basis per fund; separated `signal_date`, `visible_date`, `execution_date`, confirmation date, and settlement date; real fund fee table and fee attribution; purchase/redeem suspension and quota rules; real fund-rule calendar / QDII calendar evidence; input position/trade/cash-flow manifest; expected ledger with cash, position value, pending subscription, pending redemption receivable, fees, total value, exposure, and turnover; benchmark and baseline definition; reproducible command/config/commit/checksum; and no `data/**` or `results/**` writes unless a later task explicitly approves them.
- Mandatory rejection rules: fixture pass is not real backtest pass; `unit_nav_unadjusted_research_only` is not a production return basis; fixture `daily_return` is not strategy alpha; ad hoc results without manifest/checksum/config/commit are not validation evidence; portfolio fixture success must not unlock factor mining, optimization, shadow observation, production, `buy_amount`, or `daily_strategy`.
- Allowed next step is limited to read-only production validation design, fixture rejection-semantics tests, manifest schema design, and an expected-ledger coverage checklist. These future steps must remain fixture/checker scoped unless a later task explicitly authorizes real data or result artifacts.
- Promotion condition remains future-only: `portfolio_fixture_only_validation` can only be reconsidered after qualified NAV, real calendars/rules, fees/constraints, input and output manifests, complete ledger coverage, benchmark/cash-flow attribution, and checker evidence all close, followed by explicit gate re-evaluation. This round does not move the blocker out.
- The gate remains `BACKTEST_CREDIBILITY_BLOCKED`; eligibility remains `BACKTEST_ELIGIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Portfolio Fee Attribution Invariant Quick Fix

- Current workspace has an in-progress, uncommitted quick fix after `71a70d7 Add deterministic portfolio accounting baseline fixtures`.
- The quick fix target is narrow: enforce the portfolio baseline invariant `fees == subscribe_fee + redeem_fee + short_redemption_fee` for new scenario fixtures.
- Reported local implementation files are `scripts/check_portfolio_baseline.py` and `tests/test_portfolio_baseline_validation.py`; this memory update adds `docs/project_memory.md` to the pending target diff.
- Reported implementation behavior: `_compare_expected` calls a fee-attribution check after parsing expected daily amounts and before field-by-field computed comparisons.
- New scenario fixtures should fail if expected `fees` differs from the fee-attribution sum. The error message should include fixture/scenario, date, `fees`, `subscribe_fee`, `redeem_fee`, `short_redemption_fee`, and `attribution_sum`.
- New scenario trades with `fee > 0` and empty `fee_type` should fail; the legacy root fixture remains backward compatible.
- Reported tests added locally: `test_expected_fee_attribution_sum_mismatch_fails_clearly` and `test_new_scenario_positive_fee_requires_fee_type`.
- Reported validation before this memory update: `python -m py_compile scripts\check_portfolio_baseline.py` passed; `python -m pytest tests\test_portfolio_baseline_validation.py` passed with 17 tests; `python scripts\check_portfolio_baseline.py --check` passed with 6 fixtures and 23 days; `git diff --check` passed with only existing line-ending warnings.
- This quick fix has not been re-reviewed after the second implementation attempt, has not been staged, has not been committed, and has not been pushed.
- The next window should start with review, not implementation. Review only these target files: `scripts/check_portfolio_baseline.py`, `tests/test_portfolio_baseline_validation.py`, and `docs/project_memory.md`.
- If review passes, submit only those target files with explicit paths. Do not use `git add -A`; do not stage unrelated dirty/untracked files. Suggested commit message: `Enforce portfolio fee attribution invariant`.
- The workspace still contains many unrelated dirty/untracked files under areas such as `core/**`, `scripts/**`, `tools/**`, `api/**`, `data/**`, and `results/**`; they must remain untouched unless explicitly assigned.
- This quick fix is still research/backtest-only. It does not affect `buy_amount`, `daily_strategy`, shadow mode, production trading, core trading engine paths, factor mining, parameter optimization, `data/**`, or `results/**`.

## Backtest Result Artifact Manifest Schema Closure

- Added `docs\backtest_result_artifact_manifest_schema.md` as a fixture-level contract sample for `scripts\check_backtest_result_artifact.py`.
- This is docs-only. It does not change checker logic, tests, trading logic, `buy_amount`, `daily_strategy`, API paths, production trading, or any gate logic.
- No golden JSON fixture was added; the schema document uses an inline placeholder sample only and does not create a manifest under `data/**`, `results/**`, allowlists, or pilot NAV CSV paths.
- The documented complete shape can only return `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`; it does not prove real data, real backtest execution, credible returns, human review closure, or production-grade credibility.
- The document enumerates the required field groups accepted by the checker: strategy, command, config, code, universe, data_sources, raw_inputs, fund_nav_basis, return_basis, timing, calendar, assumptions, ledger, trades_orders, benchmark, metrics, logs, gate_snapshot, and permission_flags.
- Rejection examples now explicitly cover summary-metrics-only artifacts, missing ledger/checksum evidence, unknown NAV basis, missing timing dates, non-blocked gate snapshots, any true permission flag, and research-only/degraded bases claiming production.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This closure does not run a real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production job, or write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- The next smallest gap remains human review closure and, later, a true evidence package for qualified NAV source, real calendars/rules, fee/constraint coverage, ledger/checksum artifacts, and explicit gate re-evaluation. This schema/sample alone does not promote anything.

## Backtest Result Artifact Manifest Schema Sample Test

- Added a focused test that reads the first `json` fenced block from `docs\backtest_result_artifact_manifest_schema.md`, parses it with `json.loads`, and passes it directly to `build_result_artifact_summary_from_manifest`.
- The test asserts the inline sample remains `BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`, has `production_grade_credible=false`, unlocks no permission flags, preserves blocked eligibility/credibility gate snapshots, and reports no checker blockers.
- This is test/memory only. It does not change checker logic, schema text, trading logic, `buy_amount`, `daily_strategy`, API paths, production trading, or gate logic.
- It does not run a real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production job, or write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- The current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The next smallest gap remains human review closure and, later, a true evidence package for qualified NAV source, real calendars/rules, fee/constraint coverage, ledger/checksum artifacts, and explicit gate re-evaluation.

## Backtest Checker Human Review Packet Prepared

- Added `docs\backtest_checker_human_review_packet.md` as a pending human review packet/checklist for the Gate Checker / Artifact Checker trust base.
- This is docs-only. It does not change checker logic, tests, strategy logic, `buy_amount`, `daily_strategy`, API paths, production trading, or any gate logic.
- The packet explicitly keeps `review_status: pending` and requires a human reviewer to fill `reviewer`, `review_date`, `commit_or_worktree_scope`, `reviewed_files`, `commands_reviewed`, checklist results, `findings`, `decision`, and `explicit_non_promotion_statement`.
- The packet lists the narrow files and commands to be reviewed, including the checker scripts, focused tests, NAV/source/artifact contracts, and project memory. These are review inputs only; this closure does not execute the checker, pytest, real backtest, fetch/backfill/pipeline/market/LLM/news/factor-mining/optimization/shadow/production flows.
- The checklist covers read-only behavior, no output path / mkdir / writes, no fetch/backfill/network/LLM, no strategy execution, deterministic same-input output, NAV basis contract alignment, missing NAV no silent exclusion, unit-only non-promotion, `acc_nav` not impersonating `adjusted_nav`, artifact manifest shape-only validation, schema sample consistency, explainable blocked output, all false permission flags, and no `data/**` / `results/**` / allowlist / manifest / pilot NAV mutation.
- This is not a completed human review and must not be described as human review closure. It does not sign off the trust base, does not prove any real backtest result credible, and does not unlock factor mining, optimization, shadow mode, production, `buy_amount`, `daily_strategy`, API paths, production trading, or any permission flag.
- Even a future `review_status: complete` record can only support the checker trust base. It does not prove real backtest numbers trustworthy and does not bypass the need for qualified NAV source identity, real calendars/rules, fee/constraint evidence, ledger/checksum artifacts, and explicit later gate re-evaluation.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- This closure did not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and did not stage or commit anything.
- The next smallest gap is an actual human review record filled by a human reviewer against this packet. Until that happens, `review_status` remains pending and no gate can be unlocked.

## Stepwise Trust-Base And Strategy Intake Plan

- This docs-only memory update records the next working mode: proceed step by step, with explicit stop conditions, instead of continuing to add recursive checkers or doing strategy intake, data work, real backtests, optimization, and promotion in one batch.
- The current human review packet remains `review_status: pending`. The user does not need to claim expert human signoff. A future review may be downgraded to a factual checklist with `pass` / `fail` / `unknown` items, but any `unknown` or blank required item keeps the review incomplete and cannot unlock gates.
- The finite trust base remains: contract documents, small read-only checkers, focused fixtures/tests, factual human review, and only then a future explicit gate re-evaluation. Do not add a checker-of-checker chain unless a concrete missing deterministic fact cannot be covered by existing contracts, tests, or factual review.
- Open-source strategies may be evaluated later, but only through a separate strategy-intake step. Intake may document license, asset universe, frequency, data assumptions, signal timing, execution price, fees, slippage, cash handling, look-ahead risks, parameter risks, and whether the idea can be reduced to a toy or baseline fixture.
- Open-source strategies must not be copied directly into the current pipeline, used to bypass NAV/source/calendar/ledger blockers, used as production evidence, or used to unlock factor mining, optimization, shadow mode, production, `buy_amount`, `daily_strategy`, API paths, production trading, or any permission flag.
- The preferred sequence is now: first preserve the current docs-only pending-review state; next, if needed, create a factual human-review checklist record; later, perform one narrow open-source strategy intake; after that, test only a minimal baseline or toy fixture before any real data or result artifact work is considered.
- This update does not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Workspace Noise Read-Only Inventory

- After checkpoint `85b37f614261adbf7e847081ab103510f8a2be77 Document stepwise trust-base plan`, the target docs checkpoint is clean: `docs/project_memory.md` and `docs/backtest_checker_human_review_packet.md` both report no pending changes in a path-limited status check.
- A read-only workspace inventory reported `staged=0`, `modified=41`, `deleted=0`, and `untracked=30889`. This inventory is only for token/noise planning and is not a cleanup approval.
- Top-level dirty/untracked distribution reported: `core=18`, `scripts=60`, `tools=10`, `tests=10`, `api=5`, `data=30629`, `results=129`, `logs=55`, `docs=2`, `root=11`, and `other=1`.
- The largest token/noise source is untracked `data/**`, especially `data/factor/**`, followed by `results/**`, `logs/**`, root pytest/log/temp files, and broad source changes under `core/**`, `scripts/**`, `tools/**`, `tests/**`, and `api/**`.
- Read-only suggested categories were: likely generated/cache/logs `850`; likely data artifacts `29948`; likely result artifacts `23`; likely source changes `105`; must-preserve or uncertain `4`; possible `.gitignore` candidates `1437`.
- This inventory did not clean, delete, move, stage, commit, reset, checkout, or write files. It did not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- Next token-saving step should be conservative: either continue path-limited commands only, or prepare a separate `.gitignore` proposal from this inventory without deleting files. Do not remove generated/data/result artifacts unless a later task explicitly names the paths and preservation decision.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Gitignore Proposal Read-Only Inventory

- After checkpoint `6492684 Document workspace noise inventory`, a read-only `.gitignore` review confirmed that `.gitignore` already exists. It currently covers some `data/*` paths, `_libs/`, Python cache/build artifacts, IDE/OS files, and local Claude/Codegraph/Cursor/Gemini/MCP configuration. `.git/info/exclude` contains only Git default comments and no active local exclude rules.
- Existing ignore behavior already covers `__pycache__/` and `*.pyc`. It does not currently ignore `_temp_*.txt`, `.pytest*.log`, `logs/`, `data/factor/cache/`, `data/factor/daily/`, `results/`, `reports/`, `api/test_e2e.html`, or `api/test_result.png`.
- Minimal low-risk ignore candidates are `.pytest*.log` and `_temp_*.txt`. `.pytest_cache/` is also safe but may already be effectively covered by existing Python/test cache rules.
- Generated-artifact candidates are `results/**`, `reports/**`, `api/test_e2e.html`, and `api/test_result.png`. These would reduce future status noise, but `results/**` and `reports/**` may hide new outputs that a later workflow might intentionally want to version, so they require an explicit decision before editing `.gitignore`.
- `logs/**` is not recommended for the smallest patch by default because many `logs/*.md` entries appear to be work records and may be intentionally versioned. Treat it as a later explicit policy decision, not a cleanup shortcut.
- `data/**`, `data/factor/**`, `data/factor/cache/`, and `data/factor/daily/` are not recommended yet. They are the biggest noise source, but they may contain research inputs, reproducibility data, or generated data whose governance has not been decided.
- This review did not edit `.gitignore`, write files, clean, delete, move, stage, commit, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- Next possible token-saving action is a narrow `.gitignore` patch containing only `.pytest*.log`, `_temp_*.txt`, and optionally the two `api/test_*` generated artifacts. Defer `data/**`, `data/factor/**`, `results/**`, `reports/**`, and `logs/**` unless the user explicitly accepts the versioning tradeoff.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Minimal Gitignore Noise Patch

- `f5d5ceb7a06da77b89521c302a1c3c318c9dc60d Ignore local runtime test artifacts` is complete. It changes only `.gitignore`.
- The patch added low-risk local noise rules: `.pytest*.log`, `_temp_*.txt`, `api/test_e2e.html`, and `api/test_result.png`.
- The patch deliberately did not add `data/**`, `data/factor/**`, `results/**`, `reports/**`, or `logs/**` ignore rules. Those paths remain explicit future policy decisions because they may contain research inputs, reproducibility data, generated artifacts, reports, or work records that should not be hidden casually.
- Reported verification: `git diff --check -- .gitignore` passed with only the known LF/CRLF line-ending notice and no whitespace error; `git diff-tree` / commit scope showed only `.gitignore`; post-commit path-limited status for `.gitignore` and `docs/project_memory.md` was clean.
- This `.gitignore` change did not clean, delete, move, stage unrelated paths, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Backtest Checker Factual Checklist Mode

- This docs-only update extends `docs\backtest_checker_human_review_packet.md` with Factual Checklist Mode for non-expert users to mark observable fact items only.
- Each factual item result is limited to `pass`, `fail`, or `unknown`; any `unknown`, blank item, or `fail` keeps the review incomplete.
- `review_status` remains `pending`. This update does not complete signoff, does not claim review completion, and does not unlock any gate.
- Factual Checklist Mode cannot prove real backtest results credible and cannot replace qualified NAV source identity, real calendar/rule evidence, fee and constraint coverage, ledger/checksum artifacts, or later explicit gate re-evaluation.
- This update did not run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This update did not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and did not modify `.gitignore`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Minimal Gitignore Effect Measurement

- After checkpoint `c65cf46 Document minimal gitignore noise patch`, a read-only status measurement confirmed `.gitignore` and `docs/project_memory.md` were clean.
- The visible untracked count decreased from `30889` to `30879`, so the minimal `.gitignore` patch reduced visible untracked noise by `10`.
- The ten specified local noise files disappeared from visible untracked status: `.pytest_daily_fetch.log`, `.pytest_review.log`, `.pytest_review_s.log`, `.pytest_tests_only.log`, `.pytest_ttrading.log`, `_temp_it_cells.txt`, `_temp_it_vals.txt`, `_temp_top_cells.txt`, `api/test_e2e.html`, and `api/test_result.png`.
- Post-patch top-level distribution still shows the main noise source unchanged: `data=30629`, `results=129`, `logs=55`, `core=18`, `scripts=60`, `tools=10`, `tests=10`, `api=3`, `docs=2`, `root=3`, and `other=1`.
- The practical conclusion is that the low-risk ignore patch worked as intended but only removed local runtime/test clutter. Meaningful token reduction now requires either continuing path-limited workflows or making explicit governance decisions for `data/**`, `results/**`, `reports/**`, and `logs/**`.
- This measurement was read-only. It did not write files, clean, delete, move, stage, commit, reset, checkout, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Data Result Log Governance Read-Only Inventory

- After checkpoint `cb28d60 Document minimal gitignore effect`, a read-only governance inventory confirmed `.gitignore` and `docs/project_memory.md` were clean before the inventory.
- Directory overview: `data/` has `tracked=3`, `modified_tracked=0`, `untracked=30629`, about `33323` files, and about `1.33 GB`; `results/` has `tracked=2`, `modified_tracked=0`, `untracked=129`, about `131` files, and about `28.56 MB`; `logs/` has `tracked=39`, `modified_tracked=0`, `untracked=55`, about `94` files, and about `199.93 KB`; `reports/` has `tracked=0`, `modified_tracked=0`, `untracked=1`, about `1` file, and about `1.66 KB`.
- Important tracked anchors remain: `data/historical/nav/012922.csv`, `data/historical/nav/017641.csv`, `data/historical/nav/021842.csv`, `results/signal_factor_coverage.csv`, `results/signal_factor_coverage.json`, and multiple tracked `logs/*.md` work records. These are not cleanup candidates.
- Largest `data/` buckets reported: `data/news/fundamental` with `1433` files and about `294.04 MB`; `data/raw/signal` with `6806` files and about `253.98 MB`; `data/raw/market` with `1781` files and about `183.43 MB`; `data/historical` with `14` files and about `124.42 MB`; `data/market/stock` with `683` files and about `122.74 MB`; `data/factor/cache` with `784` files and about `85.02 MB`; `data/historical/nav` with `1980` files and about `84.47 MB`; `data/factor/daily` with `15858` files and about `74.89 MB`; `data/raw/fund` with `1984` files and about `52.99 MB`; `data/factor/tsfresh` with `6` files and about `50.67 MB`.
- Governance classification: `data/historical/nav/*.csv` tracked pilot NAV files, `results/signal_factor_coverage.csv/json`, tracked `logs/*.md`, and `data/historical/**` source-like data should not be ignored or cleaned now. `data/factor/cache/` is the clearest cache candidate for a future ignore rule. `results/**`, `reports/**`, `data/factor/tsfresh/`, and parts of `data/factor/daily/` may be generated artifacts, but they require explicit policy before hiding them. `data/news/fundamental/`, `data/raw/signal/`, `data/raw/market/`, `data/raw/fund/`, and `data/market/stock/` may be reproducibility or offline data assets and must be preserved until the user decides their data-governance role.
- Practical conclusion: continue path-limited workflows by default. Any next `.gitignore` or cleanup step should be a separate explicit policy decision, probably starting with a narrow read-only review of `data/factor/cache/`; do not broadly ignore or delete `data/**`, `results/**`, `reports/**`, or `logs/**`.
- This inventory was read-only. It did not write files, clean, delete, move, stage, commit, reset, checkout, modify `.gitignore`, or run checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- This memory entry is docs-only. It does not write `data/**`, `results/**`, allowlists, manifests, or pilot NAV CSV files, and it does not change gate status or any permission flag.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Backtest Checker Factual Checklist Static Review Result

- A separate execution window completed a static factual checklist review against `docs\backtest_checker_human_review_packet.md`, `docs\project_memory.md`, and the related checker/test trust-base files. This was a factual checklist result only, not completed human review, not signoff, and not a gate unlock.
- Reported result for every Factual Checklist Mode item was `pass`: `target_files_reviewed`, `no_data_results_allowlist_manifest_pilot_nav_mutation`, `no_fetch_backfill_network_llm`, `no_strategy_execution`, `no_checker_pytest_without_authorization`, `all_permission_flags_false`, `acc_nav_not_described_as_adjusted_nav`, `unit_nav_not_production_return_basis`, `packet_no_completed_review_claim`, and `gate_remains_blocked`.
- `review_status` remains `pending`. The packet still requires a filled review record before any future completed-review claim; any `unknown`, blank, or `fail` item would keep the review incomplete.
- The gate remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- The execution window reported no checker, pytest, real backtest, fetch, backfill, pipeline, market, LLM, news, factor mining, optimization, shadow, or production flows.
- The execution window reported no writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- The execution window reported `git diff --check -- docs\backtest_checker_human_review_packet.md docs\project_memory.md` passed with only Git LF/CRLF notices and no whitespace errors, and `rg` checks hit the required boundary strings.
- The execution window reported the two docs target files were path-limited clean at review time, while unrelated pre-existing workspace noise remained around `tests\test_backtest_credibility.py`, `tests\test_check_backtest_eligibility.py`, `scripts\check_backtest_result_artifact.py`, and `tests\test_backtest_result_artifact.py`; those files were not modified by that review.
- This memory update records the factual checklist result only. It does not promote any backtest result, prove return credibility, approve adjusted NAV source identity, approve calendars/rules/fees/constraints, unlock strategy intake, or authorize data/result artifact writes.

## Adjusted NAV Source Evidence Gap Read-Only Review

- A separate execution window completed a read-only static review of the adjusted NAV source contract and gate-unlock evidence gaps across the requested docs, checker scripts, and tests.
- Current reviewed evidence says there is no approved adjusted NAV source: the source contract records no trusted adjusted NAV source, project memory records `adjusted_nav_complete_count=0` and `adjusted_nav_complete_codes=[]`, and the checkers keep `missing_adjusted_nav_source` active.
- `acc_nav` remains research-only and cannot impersonate `adjusted_nav`; unit NAV and legacy `nav` remain degraded and cannot be used as production return evidence.
- Minimal future unlock evidence requires a real adjusted NAV source identity bundle, field semantics proof, QDII timing semantics, frozen-universe complete positive coverage, data-quality checks, row-level basis markers, checksums, config, command, commit, checker/test evidence, and explicit future gate re-evaluation.
- The review also confirmed that a complete artifact manifest shape alone is contract-only evidence and cannot prove real backtest credibility or unlock any gate.
- The execution window reported no file modification, creation, deletion, staging, or commit; no checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flow; and no writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- This memory update records the evidence-gap review only. It does not approve an adjusted NAV source, complete human review, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Adjusted NAV Candidate Inventory Read-Only Review

- A separate execution window completed a read-only local audit for adjusted NAV source candidates. It found no source-bundle-quality adjusted NAV source that can enter `docs\adjusted_nav_source_contract.md` as an approved source.
- Local evidence contains only scaffolding or unverified ingredients: `core\metrics.py` adjusted NAV field selection, NAV basis tests, manifest timing schema fields, the AkShare unit/acc NAV adapter, AkShare dividend/split catalog entries, QDII interface probe code, and three pilot NAV files.
- The AkShare adapter currently provides unit NAV plus optional accumulated NAV. It does not provide an approved adjusted NAV series, and `acc_nav` remains research-only.
- The three pilot files `data\historical\nav\012922.csv`, `data\historical\nav\017641.csv`, and `data\historical\nav\021842.csv`, plus related allowlist/manifest records, remain `acc_nav_research_only` with `has_adjusted_nav=false` and `production_allowed=false`.
- Missing proof for every candidate still includes provider/source identity, endpoint or file contract, license or terms, source version or publication date, adjusted-field semantics, dividend/split/FX treatment, QDII publication and visible-date timing, frozen-universe coverage, checksum sample proof, and read-only contract validation.
- Rejected evidence includes `acc_nav`, unit NAV, legacy `nav`, temporary test fixtures, ETF/stock qfq/hfq prices, QDII premium or estimated NAV fields, allowlists, manifests, docs memory, and source contracts that only record status.
- The execution window reported this audit was read-only and used only `rg`, `Get-Content`, `Get-ChildItem`, and path-limited `git status`; it did not run checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows, and did not write `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- This memory update records the candidate inventory only. It does not approve any adjusted NAV source, transform `acc_nav` into `adjusted_nav`, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## External Adjusted NAV Source Route Research

- A separate execution window completed an external adjusted NAV source route study. No candidate source was approved, no data was connected or downloaded, and no repo file was written by that review.
- Candidate routes remain evidence-collection only: vendor-direct adjusted or total-return NAV, audited reconstruction from unit NAV plus dividend/split/reinvestment rules, or explicitly limited `acc_nav` research-only use.
- The most practical route is a licensed vendor feed that directly provides an adjusted or total-return fund NAV series, but it still requires field dictionary proof, license/terms review, sample checksums, frozen-universe coverage, currency/FX semantics, and QDII `valuation_date` / `publication_datetime` / `visible_date` semantics.
- The self-built route is highest risk. It can only become reviewable if unit NAV, dividend/distribution events, split/share-class events, reinvestment convention, FX basis, QDII publication lag, holiday/stale NAV rules, formulas, and source checksums are complete and auditable.
- The `acc_nav` route remains valid only for labelled research-only work. It cannot substitute for `adjusted_nav`, cannot make a real backtest credible, and cannot unlock any backtest gate.
- Minimal future evidence packet before any `adjusted_nav_source_contract` review should include `source_contract.md`, `coverage_manifest.csv`, `sample_adjusted_nav.csv`, an `event_proof_packet/` with checksums and source references, a `validation_report.md`, and a future read-only/no-network validation command design.
- Recommended next action is outside the repo: request one offline vendor evidence packet for a small frozen-fund sample, including field dictionary, license terms, sample rows, checksums, coverage, currency basis, and QDII visible-date semantics. Do not connect an API or write local data before that evidence is reviewed.
- This memory update records source-route research only. It does not approve a source, complete human review, promote any result, unlock strategy intake, or authorize data/result artifact writes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Adjusted NAV Gate Internal Decision

- Current engineering decision: without an approved adjusted NAV source, do not continue attempting to unlock the backtest credibility gate.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- `acc_nav` remains `acc_nav_research_only`. It cannot impersonate `adjusted_nav`, cannot clear `missing_adjusted_nav_source`, and cannot support production-grade return evidence.
- Stop condition: no further gate unlock attempt until a future evidence packet provides approved adjusted NAV source identity, field semantics, QDII timing semantics, frozen-universe complete positive coverage, checksums, reproducible read-only validation, and explicit future gate re-evaluation.
- Allowed next work is limited to either pausing gate unlock while waiting for external adjusted NAV evidence, or continuing research-only `acc_nav` / strategy intake while keeping the gate blocked.
- Forbidden work remains: source approval, gate unlock, checker/pytest/backtest/fetch/backfill/pipeline/market/news/LLM/factor mining/optimization/shadow/production flows, and writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.

## Research-Only Strategy Intake Boundary Under Blocked Adjusted NAV Gate

- A separate execution window completed a read-only boundary review for strategy intake while the adjusted NAV gate remains blocked.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- While the adjusted NAV gate is blocked, allowed strategy work is limited to read-only research intake: source and license review, asset universe, frequency, data assumptions, signal timing, execution price, fees, slippage, cash handling, look-ahead risks, parameter risks, and whether the idea can be reduced to a toy or baseline fixture.
- `acc_nav` remains `acc_nav_research_only`; unit NAV and legacy `nav` remain degraded research or execution-price evidence. None may be treated as `adjusted_nav`.
- Forbidden work remains adjusted NAV source approval, gate unlock, real backtest, checker/pytest runs, fetch/backfill/pipeline, market/news/LLM, factor mining, optimization, shadow, production, result promotion, and writes to `data/**`, `results/**`, allowlists, manifests, pilot NAV CSV files, or `.gitignore`.
- Recommended next action is one narrow read-only open-source strategy intake memo for a single candidate strategy, ending with an explicit statement that it is not approved for backtest, optimization, shadow, or production.

## Single Strategy Intake: Research-Only DCA To T Bridge

- A separate execution window completed read-only intake for one existing local strategy idea: `Research-Only DCA To T Bridge`.
- Source basis was `docs\project_memory.md` and `scripts\research_dca_t_bridge.py` header / score transform notes.
- Strategy idea: transform already-lagged DCA `execution_score` into `research_t_score = 100 - dca_execution_score`, where low T score means buy/add and high T score means sell/reduce.
- Decision label: research-only; not approved for backtest, optimization, shadow, or production.
- Required data remains unapproved for production: no approved `adjusted_nav` source; `acc_nav` remains research-only and must not impersonate `adjusted_nav`; unit/legacy NAV remains degraded.
- Key risks include upstream score look-ahead, QDII NAV/factor publication lag, survivorship, FX basis mismatch, dividend/split treatment because adjusted NAV is unavailable, and parameter risk from thresholds, cash, and buy amount choices.
- The idea appears reducible to a future tiny fixture with dated lagged `execution_score`, a minimal NAV date/price table, and explicit next-NAV execution expectations, but no fixture was implemented in this intake.
- The execution window reported this intake was read-only and did not run checker, pytest, backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows, and did not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`.
- Gate state and permission flags remain unchanged: `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Tiny Toy Fixture Spec: Research-Only DCA To T Bridge

- A separate execution window completed a read-only fixture specification for `Research-Only DCA To T Bridge`; no fixture, test, data, or result file was implemented.
- Future toy fixture purpose is limited to signal timing and next-available-NAV execution expectations: `execution_score` must be already lagged, `research_t_score = 100 - execution_score`, T signal dates remain `signal_date`, actions execute on the next available NAV date rather than same-day NAV, and non-triggering scores produce no action.
- Non-goals are explicit: no return credibility, alpha, drawdown, Sharpe, threshold quality, real fund tradability, real QDII timing, adjusted NAV coverage, fee/slippage realism, production readiness, or gate unlock.
- Minimal future inputs should be tiny score rows, toy NAV calendar rows, and expected action rows with explicit `fund_code`, `signal_date`, `execution_date`, NAV basis marker, `lag_status`, trigger expectation, and reason.
- Required timing cases include normal next NAV, missing NAV roll-forward, threshold no-trigger, unknown/unproven upstream lag rejected or marked unknown, and no-later-NAV unexecuted signal with no same-day fallback.
- Any future implementation must stay in test-only fixture paths such as `tests\test_research_dca_t_bridge.py` or a small `tests\fixtures\research_dca_t_bridge_toy\` fixture, and must not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav` is still unapproved, `acc_nav` remains research-only, and `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.

## Research-Only DCA To T Bridge Test-Only Entry Static Review

- A separate execution window completed a read-only static review of test-only entry points for `Research-Only DCA To T Bridge`.
- `scripts\research_dca_t_bridge.py` already exposes direct testable entry points: `dca_execution_score_to_research_t_score()`, `build_research_t_scores_from_scored()`, diagnostics with injectable `nav_df`, and `run_research_bridge()` for transformed `t_scores` wiring.
- For normal numeric in-range inputs, the bridge implements `research_t_score = 100 - execution_score`; tests should account for the existing coercion and clipping behavior on invalid or out-of-range values.
- The bridge does not expose its own pure `signal_date -> next available NAV date` mapper. Next-NAV execution behavior is delegated to `run_t_trading(...)`, so future coverage can use toy in-memory tests or monkeypatching unless a pure helper extraction is explicitly authorized.
- Minimal future toy fixture implementation can be tests-only, limited to `tests\test_research_dca_t_bridge.py` and optionally `tests\fixtures\research_dca_t_bridge_toy\`; no script refactor is needed for the first pass.
- This review was read-only and did not run tests, checkers, backtests, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows; did not write `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, or `.gitignore`; and did not approve adjusted NAV, unlock gates, or create return evidence.

## Research-Only DCA To T Bridge Toy Test

- A separate execution window added a tests-only toy case in `tests\test_research_dca_t_bridge.py` confirming neutral `execution_score=50` transforms to `research_t_score=50` and produces no T action under tiny inline NAV data.
- Existing bridge tests already covered `80 -> 20`, `20 -> 80`, original score dates as `signal_date` keys, and next-NAV execution, so no duplicate fixture was added.
- Reported narrow verification command was `$env:PYTHONDONTWRITEBYTECODE='1'; python -m pytest tests/test_research_dca_t_bridge.py -p no:cacheprovider`, with result `19 passed in 12.11s`.
- Evidence remains research-only timing/plumbing coverage only. It is not return credibility, adjusted NAV approval, production/shadow approval, or gate unlock evidence.
- The execution window reported it modified only `tests\test_research_dca_t_bridge.py`; did not modify strategy scripts, docs, `data/**`, `results/**`, manifests, allowlists, pilot NAV CSV files, `.gitignore`, production/shadow/gate code; and did not run real backtest, fetch, backfill, pipeline, market/news/LLM, factor mining, optimization, shadow, or production flows.
- Gate state and permission flags remain unchanged: `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Framework Credibility Packet Direction Under Blocked Adjusted NAV Gate

- Current scheduling decision: separate framework credibility from real backtest result credibility.
- Real backtest result credibility remains blocked by the external adjusted NAV evidence gap: no approved adjusted NAV source, `adjusted_nav_complete_count=0`, `adjusted_nav_complete_codes=[]`, and `missing_adjusted_nav_source` remains active.
- Framework credibility can still advance under the blocked gate by proving the framework rejects incomplete or ambiguous evidence, preserves timing boundaries, keeps permission flags false, and labels toy/research-only coverage correctly.
- Recommended next deliverable is a framework credibility packet, not a gate unlock attempt. It should summarize checker boundaries, blocked-gate behavior, toy timing/plumbing tests, source-contract rejection rules, and the distinction between framework evidence and return evidence.
- This direction is intended to produce an auditable engineering checkpoint while waiting for a future adjusted NAV evidence packet. It must not approve any adjusted NAV source, claim real return credibility, run real backtests, or enable factor mining, optimization, shadow, or production.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.

## Framework Credibility Narrow Dynamic Evidence

- 2026-07-08 narrow DCA-to-T toy test was run: `python -m pytest tests/test_research_dca_t_bridge.py -p no:cacheprovider`; result: `19 passed in 5.16s`.
- Interpretation: this is only research-only timing/plumbing evidence, not return credibility.
- 2026-07-08 read-only credibility checker was run: `python scripts/check_backtest_credibility.py --format json`; exit code: `0`.
- Key credibility checker output: `status=BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`, `acc_nav_complete_count=3`.
- Credibility checker blockers include: `missing_adjusted_nav_source`, `unit_only_degraded_nav`, `qdii_universe_missing_nav`.
- Credibility checker detailed blockers include: `acc_nav_research_basis_only`, `no_approved_adjusted_nav_source`.
- 2026-07-08 read-only eligibility checker was run: `python scripts/check_backtest_eligibility.py --json`; exit code: `1`.
- Interpretation: the eligibility checker exit code was an expected blocked exit, not a framework failure.
- Key eligibility checker output: `status=BACKTEST_ELIGIBILITY_BLOCKED`, `eligible_for_research_backtest=false`, `eligible_for_production_backtest=false`, `gate_status=BACKTEST_CREDIBILITY_BLOCKED`, `adjusted_nav_complete_count=0`.
- Eligibility checker blockers include: `gate_status_blocked`, `missing_adjusted_nav_source`, `no_approved_adjusted_nav_source_contract`, `qdii_universe_missing_nav`, `unit_only_degraded_nav`, `unit_only_in_universe_blocker`.
- Four permission flags remain false: `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, `production_allowed=false`.
- Boundary: this evidence supports framework credibility / rejection capability only. It does not prove real backtest result credibility. It does not approve adjusted NAV source. It does not unlock gate. It does not permit optimization, shadow, or production.

## Framework Credibility Packet Human Signoff

- 2026-07-08 human factual checklist review passed for `docs/framework_credibility_packet.md`.
- Signoff scope is framework-only:
  - framework boundary
  - rejection capability
  - permission controls
  - research-only DCA-to-T timing/plumbing evidence
  - blocked checker output interpretation
- All factual checklist items were pass.
- This is not real backtest result credibility signoff.
- This is not adjusted NAV source approval.
- This is not gate unlock.
- This does not permit factor mining, optimization, shadow, or production.
- Current state remains:
  - `BACKTEST_ELIGIBILITY_BLOCKED`
  - `BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `adjusted_nav_complete_codes=[]`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
- Remaining blockers include:
  - no approved adjusted NAV source
  - `missing_adjusted_nav_source`
  - `no_approved_adjusted_nav_source_contract`
  - `qdii_universe_missing_nav`
  - `unit_only_degraded_nav`
  - `acc_nav_research_basis_only`
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated untracked work and was not included.

## AkShare Adjusted NAV Evidence Packet Spec

- 2026-07-09 committed docs-only spec:
  `863f2d0 Add AkShare adjusted NAV evidence packet spec`.
- File:
  `docs/akshare_adjusted_nav_evidence_packet_spec.md`.
- Purpose:
  defines offline evidence packet requirements for the AkShare / Tiantian /
  Eastmoney route.
- Current decision:
  - `route ready for adjusted_nav_source_contract review: no`
  - `feasible_now: no`
  - `feasible_after_evidence_packet: unknown`
  - `recommended next action: collect offline evidence packet for AkShare route`
- Important boundary:
  - This spec is not adjusted NAV source approval.
  - This spec is not adjusted_nav_source_contract approval.
  - This spec is not gate unlock.
  - This spec does not permit backtest, factor mining, optimization, shadow, or
    production.
- Current gate state remains:
  - `BACKTEST_ELIGIBILITY_BLOCKED`
  - `BACKTEST_CREDIBILITY_BLOCKED`
  - `adjusted_nav_complete_count=0`
  - `adjusted_nav_complete_codes=[]`
  - `factor_mining_allowed=false`
  - `optimization_allowed=false`
  - `shadow_allowed=false`
  - `production_allowed=false`
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included in commit
  `863f2d0 Add AkShare adjusted NAV evidence packet spec`.

## Next Wave Fast Path - AkShare Evidence Packet Skeleton

- 2026-07-09 coordination checkpoint before pause: the framework credibility
  checkpoint is complete, human signoff is recorded, and the AkShare /
  Tiantian / Eastmoney evidence packet spec is committed.
- Current source decision remains unchanged: AkShare route is a candidate only;
  it is not an approved adjusted NAV source, not an
  `adjusted_nav_source_contract` approval, and not a gate unlock.
- Current gate state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- Fastest next execution prompt should create only a docs-only skeleton under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`: `README.md`,
  `source_identity.md`, and `evidence_gap_log.md`.
- The skeleton must only index existing local evidence and gaps. It must not
  create CSV files, manifests, allowlists, pilot NAV files, data artifacts, or
  results artifacts.
- Forbidden next-wave work remains checker/pytest/backtest/fetch/backfill/probe/
  pipeline/market/news/LLM/factor mining/optimization/shadow/production and any
  approval of adjusted NAV source or gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work unless separately reviewed and explicitly included later.

## AkShare Evidence Packet Skeleton Created

- 2026-07-09 committed docs-only AkShare evidence packet skeleton:
  `8bc8f56 Add AkShare evidence packet skeleton`.
- Added three docs-only files under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`:
  `README.md`, `source_identity.md`, and `evidence_gap_log.md`.
- This skeleton records source-candidate identity and evidence gaps only. It
  does not add CSV files, manifests, allowlists, pilot NAV files, data
  artifacts, or result artifacts.
- No `data/**` or `results/**` files were written by the skeleton commit.
- No checker, pytest, pipeline, market/news/LLM, factor mining, optimization,
  shadow, production, data fetch, backfill, probe, or real backtest action was
  run for the skeleton commit.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included in commit
  `8bc8f56 Add AkShare evidence packet skeleton`.
- Current source and gate state remains unchanged: AkShare is not approved,
  adjusted NAV source approval is not granted, and gate/source approval remain
  blocked / not approved.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

## AkShare Route Feasibility Review

- 2026-07-09 docs-only AkShare / local libraries route feasibility review was
  committed in `5d343e0 Document AkShare route feasibility review`.
- Review file:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/route_feasibility_review.md`.
- Key conclusion: AkShare / Tiantian / Eastmoney can only be candidate routes
  or transport candidates, and local libraries can only be tools, transports,
  or adapter candidates. They cannot replace a credible adjusted NAV source
  based on library names, endpoint names, local installation, or code
  accessibility.
- Minimum evidence still required before any credible adjusted NAV source
  review: source identity, license/terms, field dictionary, `adjusted_nav`
  semantics, dividend/reinvestment treatment, split/share-class treatment,
  FX/currency basis, QDII timing, frozen-universe coverage, checksum,
  read-only validation design, and `adjusted_nav_source_contract` review.
- Current source and gate decisions remain unchanged:
  - AkShare route approved source: no.
  - Local libraries approved source: no.
  - Adjusted NAV source approved: no.
  - Real backtest credibility: still blocked.
  - Gate unlock: no.
  - `BACKTEST_ELIGIBILITY_BLOCKED` / `BACKTEST_CREDIBILITY_BLOCKED`.
  - `adjusted_nav_complete_count=0`.
  - `adjusted_nav_complete_codes=[]`.
  - `factor_mining_allowed=false`.
  - `optimization_allowed=false`.
  - `shadow_allowed=false`.
  - `production_allowed=false`.
- This memory update records the already committed review only. It does not
  approve AkShare, approve local libraries as sources, approve adjusted NAV,
  unlock any gate, authorize backtest/fetch/backfill/probe/checker/test/
  pipeline/market/news/LLM/factor mining/optimization/shadow/production, or
  authorize `data/**` or `results/**` writes.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not included.

## AkShare NAV Evidence Route Cutpoint And TODO

### Completed cutpoint

- `a060fc4`: recorded the AkShare evidence packet skeleton next step.
- `8bc8f56`: committed the three AkShare evidence packet skeleton files under
  `docs/evidence_packets/akshare_adjusted_nav_candidate/`.
- `adb7c058`: recorded the skeleton creation in `docs/project_memory.md`.
- `5d343e0`: committed the AkShare / local libraries route feasibility review.
- `7d7e37f`: recorded the route feasibility review in
  `docs/project_memory.md`.
- `docs/evidence_packets/**` has not been modified after the route feasibility
  review memory record.
- No `data/**` or `results/**` writes were made for this cutpoint, and no
  forbidden actions were run.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Prepare an offline evidence packet request template for the AkShare /
  Tiantian / Eastmoney route.
- The template should request source identity, endpoint/file identity,
  license/terms, field dictionary, `adjusted_nav` semantics,
  dividend/reinvestment treatment, split/share-class treatment, FX/currency
  basis, QDII valuation/publication/visible-date timing, frozen-universe
  coverage, sample checksum, read-only validation design, and
  `adjusted_nav_source_contract` review.
- Keep the template docs-only unless explicitly approved later.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Total Return Synthetic Stage Scheduling Cutpoint

- 2026-07-10 current `HEAD` and `origin/master` are both
  `be4a9e85bcc9fd5c030c433a46b4e7a592994832` with ahead/behind `0/0`.
- Commit `be4a9e8 test: validate all QDII evidence chronology` closes the
  third fixture review's sole QDII chronology implementation blocker in
  `tests/test_total_return_transform_toy.py`.
- The independent final review exists locally at
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_final_code_review.md`
  and records `PASS`, `49 passed`, and `45 subtests passed`. It states that
  the common chronology rule
  `economic <= publication <= visible <= observation` now applies before all
  QDII condition dispatch, including no-valuation holiday states.
- The final review report is currently untracked and has not been committed or
  pushed. Its reported verification was not rerun by this memory update.
- `packet_index.md` has not been closed out and still records the superseded
  third-review state with one QDII chronology change remaining.
- Therefore the synthetic contract-mechanics implementation is independently
  reported as passing, but the docs-only traceability closeout is still
  pending. Do not describe the packet index or repository evidence chain as
  fully closed until the final review report is committed and the index is
  updated.

### Pending work in required order

1. Terra performs the bounded docs-only closeout:
   - commit and push only the final independent review report;
   - update and separately commit only `packet_index.md` so it records the
     final `PASS`, `49 passed`, `45 subtests passed`, 4,000 positive property
     cases, and 1,250 negative property cases;
   - preserve the statement that this completes only the synthetic
     contract-mechanics stage and does not approve a real source, production
     transform, adjusted NAV, backtest, or Gate unlock.
2. Sol performs the high-difficulty next-stage design only after the docs-only
   closeout is complete:
   - define the minimum real-source evidence packet contract for official unit
     NAV, dividends, splits/conversions, source revisions, QDII publication and
     visibility timing, FX evidence, and inception-to-cutoff completeness;
   - do not fetch data, call an API, create a real sample, or execute a
     transform while designing the contract.
3. A separate independent Sol review must pass the real-source evidence packet
   contract before any Terra execution prompt may authorize a minimum read-only
   evidence probe.

### Current decision and authorization boundary

- `BACKTEST_ELIGIBILITY_BLOCKED` remains active.
- `BACKTEST_CREDIBILITY_BLOCKED` remains active.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.
- No real source, event source, transform, adjusted NAV, backtest result, or
  Gate is approved.
- Until the contract design and its independent review pass, no API call, data
  fetch, endpoint probe, real-data transform, backtest, CSV, manifest,
  allowlist, `data/**` write, or `results/**` write is authorized.
- Scheduling convention: Sol handles high-difficulty contract architecture,
  financial semantics, and independent risk review; Terra handles bounded
  implementation, documentation registration, fixed verification commands,
  and narrow commits.

## Total Return Synthetic Fixture Second Code-Review Cutpoint

- 2026-07-10 recorded the second independent code review of hardened synthetic
  total-return fixture commit
  `b40321be9a6e13b53e0615667f5ddf6c5efa6d47`, compared with
  `b3ae30c2758a0001eba34c1d9246183b144ad2e8`.
- The review report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_second_code_review.md`.
- Result: `PASS_WITH_REQUIRED_CHANGES`.
- Allowed verification only:
  - `python -m py_compile tests\\test_total_return_transform_toy.py`: passed.
  - `python -m pytest tests\\test_total_return_transform_toy.py -q`:
    `41 passed`, `43 subtests passed`; pytest reported one cache-write warning
    caused by workspace permissions.
  - `git diff --check -- tests\\test_total_return_transform_toy.py`: passed.
- Seven fixture-only required changes remain:
  - independently trusted immutable audit provenance for strategy consumers;
  - complete cash dividend/payment/reinvestment time ordering;
  - one monotonic event/index timeline with actual same-time ordering proof;
  - QDII actual-valuation chronology and calculated staleness limits;
  - ledger-scoped FX entry/component uniqueness and overlay rejection;
  - typed immutable reinvestment/payment/direct-path evidence links; and
  - source/version-evidenced event journals for event-without-NAV paths.
- The initial first review's eleven required changes are not all closed. The
  hardened fixture remains synthetic and test-only. It does not approve a real
  source, real transform, adjusted NAV, backtest, coverage claim, or Gate.
- Do not begin real-data evidence collection. The only next action is a minimal
  fixture-only revision for those seven required changes, then the same allowed
  verification and another independent code review.
- This cutpoint does not fetch data, call an API, run a transform or backtest,
  write `data/**` or `results/**`, create CSV/manifest/allowlist/pilot NAV
  artifacts, approve a source, or unlock a gate.

## Total Return Synthetic Fixture Third Code-Review Cutpoint

- 2026-07-10 recorded the third independent convergence code review of
  synthetic total-return fixture commit
  `abc69e43aeb24b41daf7c41f639b1cdf26c7c53f`, compared with
  `746c9577e015a432c43fc7828e37fec70b80c56b`.
- The review report is
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_third_code_review.md`.
- Result: `PASS_WITH_REQUIRED_CHANGES`.
- Allowed verification only:
  - `python -m py_compile tests\\test_total_return_transform_toy.py`: passed.
  - `python -m pytest tests\\test_total_return_transform_toy.py -q`:
    `48 passed`, `43 subtests passed`; pytest reported one cache-write warning
    caused by workspace permissions.
  - `git diff --check -- tests\\test_total_return_transform_toy.py`: passed.
- The five negative property loops remain at 250 cases each (1,250 total), and
  the four positive property loops remain at 1,000 cases each (4,000 total).
- Six of the second review's seven required changes are closed: trusted
  `VersionStore` recomputation, complete cash/direct reinvestment timing,
  unified event/index timeline, ledger-scoped FX de-duplication, typed
  payment/reinvestment evidence, and evidenced event journals.
- One fixture-only required change remains. In
  `evaluate_qdii_observation`, no-valuation domestic/overseas holiday states
  defer before validating the required
  `economic <= publication <= visible <= observation` chain. A reversed-time
  no-valuation holiday is therefore accepted as deferred. The minimal next
  revision must validate that chain for all QDII outcomes and add a targeted
  rejection test, while retaining defer/no-index behavior for valid holidays.
- The synthetic fixture has not completed its contract-mechanism stage. Do not
  design or collect real-source evidence, fetch data, run a transform, approve
  adjusted NAV, backtest, or re-evaluate a Gate. The only next action is the
  minimal fixture-only fix, the same limited verification, and another
  independent code review.
- This cutpoint does not fetch data, call an API, run a transform or backtest,
  write `data/**` or `results/**`, create CSV/manifest/allowlist/pilot NAV
  artifacts, approve a source, or unlock a gate.

### Total Return Transform Proof Contract Static Review

- 2026-07-10 independently reviewed
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, the direct-route
  decision, and this project memory.
- Review result: `PASS_WITH_REQUIRED_CHANGES`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_static_review.md`.
- The review does not approve a source, formula, transform, adjusted NAV, real
  data, evidence packet, or toy fixture. It does not unlock any Gate.
- The blocking required changes are:
  - add a source-proven dividend receivable `R` and use
    `V = U * P + C + R`, so the ex-date to payment-date interval cannot create
    a false loss and payment cannot create a false gain;
  - close cash and automatic-reinvestment journals separately, including the
    official recognition, payment, reinvestment, currency, fee, tax, and
    fractional-unit rules;
  - define executable economic instants, NAV valuation state, baseline-day
    treatment, conservation checks for split/conversion/share-class events,
    and a missing-event-day-NAV rejection or deferred-valuation rule;
  - require timezone-aware `visible_datetime`, decision cut-off, source
    version/supersession history, QDII accept/defer/reject boundaries, and
    revision visibility before an as-of series is constructed;
  - define versioned canonical keys, official correction handling, complete
    currency/FX journals, and the distinction between a performance index and
    executable unit NAV;
  - add required future fixture cases for multi-day receivables, two-stage
    reinvestment, correction/withdrawal, missing NAV, same-day ordering, late
    QDII publication, and RMB NAV with embedded FX.
- Because required changes remain, the only next step is to revise the proof
  contract and obtain a new independent static review. Do not create or run a
  toy fixture before that re-review passes.
- Current state is unchanged:
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify code, data, results, CSVs, manifests, source
  approvals, or Gate state. It does not run a test, checker, transform,
  backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Revision

- 2026-07-10 revised only
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  to implement all eleven required changes from the independent static review.
  The original review report remains unchanged.
- The revised candidate contract now requires a separate dividend receivable
  balance `R` and uses `V = U * P + C + R`; cash payment is `R- / C+`, and
  automatic/elected reinvestment is permitted only through an officially
  evidenced cash-intermediate or direct-receivable-to-unit journal.
- It adds timezone-aware economic, publication, visibility, and execution
  times; closing-state `t0`; post-event NAV valuation; versioned event/NAV
  keys with corrections, withdrawal, supersession, and as-of visibility rules;
  conservation of internal corporate actions; explicit external investor-flow
  separation; single-entry FX journals; and performance-index versus execution
  NAV rejection rules.
- The revised contract records validated events without a same-date index point
  where no compatible official NAV exists; it permits valuation only at the
  next compatible official NAV and forbids forward-fill or stale-NAV
  valuation.
- QDII domestic/overseas holiday, valuation-lag, delayed-publication, and
  stale-NAV conditions now have explicit index, signal, visibility, and
  staleness boundaries. The future fixture requirements now cover all eleven
  review gaps, including receivables, two-stage reinvestment, corrections,
  missing NAV, same-day order, `t0`, QDII cutoff, embedded-FX duplication,
  and index-as-execution rejection.
- The contract remains candidate-only. This revision does not approve any
  source, formula, transform, adjusted NAV, real-data sample, or fixture; it
  does not unlock any Gate or change allowed flags.
- The only next step is a second independent static review of the revised
  contract. A toy fixture remains prohibited until that review passes.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- This revision does not modify code, data, results, CSVs, manifests,
  allowlists, source approvals, or Gate state. It does not run a test,
  checker, transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Second Static Review

- 2026-07-10 independently re-reviewed the revised
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against its first static review, `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, and this project
  memory.
- Result: `PASS_WITH_REQUIRED_CHANGES`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_second_static_review.md`.
  The re-review finds all eleven required changes from the first review closed:
  receivable `R` wealth accounting, cash/reinvestment journals, economic-time
  ordering and `t0`, compatible event-conservation bridges, missing-NAV
  handling, version and visibility fields, QDII rules, identity/supersession,
  one-time FX, index-versus-execution separation, and the required fixture
  inventory.
- The re-review also finds the formula, prose, rejection table, and fixture
  list consistent, and confirms that internal-event conservation is correctly
  limited to compatible before/after event valuation bases rather than ordinary
  market-price movement.
- One high-severity no-look-ahead closure remains: the contract must explicitly
  separate a retrospective `performance_economic_series` from a
  `strategy_as_of_series(cutoff)`, reject an economic-performance or mixed
  series as a strategy input, and require a delayed-publication plus correction
  fixture proving an earlier strategy decision cannot see later-visible facts.
- The only next step is to revise that proof-contract requirement and obtain
  another independent static review. Do not design, create, or run a tiny
  synthetic fixture unless that future review passes.
- This second review does not approve an official source, event source,
  formula, transform output, adjusted NAV, real data, backtest, source
  approval, or Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain active;
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify code, `data/**`, `results/**`, CSVs, manifests,
  allowlists, or the proof contract or first review report. It does not run a
  test, checker, transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Series-Separation Revision

- 2026-07-10 revised only
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  in response to the one high-severity no-look-ahead finding in the second
  static review. Neither static review report was modified.
- The candidate contract now defines two labelled data products:
  `performance_economic_series`, an after-the-fact economic performance,
  audit, and reconciliation output marked `series_purpose=performance_only`;
  and `strategy_as_of_series(cutoff)`, the sole strategy input, whose cutoff
  is a timezone-aware `decision_cutoff_datetime`.
- `performance_economic_series` may use confirmed authoritative latest
  versions and restate an earlier economic point with a later correction, but
  it is prohibited as a signal, factor, decision, order, or execution input.
  A strategy consumer must reject that performance-only product, a mixed or
  unlabelled series, and any series lacking its cutoff, version-selection
  evidence, or source snapshot identity.
- `strategy_as_of_series(cutoff)` selects only NAV/event versions with
  `first_visible_datetime <= cutoff`, retains the visible predecessor before a
  correction is visible, and admits a correction only from that correction's
  own visibility time. Every historical decision must use its own cutoff; a
  final-cutoff history cannot rebuild early signals. Execution price remains
  subject to separately proven official `unit_nav` execution rules.
- The future fixture requirement now includes `T0` original economic time,
  `T1` first publication/visibility, a `T2` strategy decision, a `T3`
  correction to `T0`, and a later `T4` cutoff. Final performance history may
  reflect the correction, but `strategy_as_of_series(T2)` must retain the old
  visible version, `strategy_as_of_series(T4)` may select the correction, and
  delayed publication remains unavailable before its own visibility time.
- This remains a candidate contract revision. It approves no source, formula,
  transform, adjusted NAV, fixture, real data, backtest, or Gate change.
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- The only next step is a third independent static review of this revised
  contract. Do not design, create, or run a tiny synthetic fixture unless that
  review passes.
- This revision does not modify code, `data/**`, `results/**`, CSVs, manifests,
  allowlists, sources, reviews, or Gate state. It does not run a test, checker,
  transform, backtest, fetch, probe, or API call.

### Total Return Transform Proof Contract Third Static Review

- 2026-07-10 independently reviewed the series-separation revision in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`
  against both prior reviews, `docs\adjusted_nav_source_contract.md`,
  `docs\akshare_adjusted_nav_evidence_packet_spec.md`, and this project
  memory.
- Result: `PASS`, recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_contract_third_static_review.md`
  by single-file commit `64c0d5e docs: third review total return transform`.
  The current static-review stage is complete; this is not transform, source,
  formula, adjusted NAV, real-data, backtest, or Gate approval.
- The review closes the second review's only remaining no-look-ahead issue.
  `performance_economic_series` is retrospective and
  `series_purpose=performance_only`; `strategy_as_of_series(cutoff)` is the
  sole strategy product, requires its timezone-aware cutoff, visibility-based
  version selection, and source snapshot identity. Consumers reject unlabelled
  or mixed series, performance-only series, incomplete identity evidence,
  final-cutoff reconstruction, early correction backfill, and
  `total_return_index` as an execution price.
- The required future `T0` / `T1` / `T2` / `T3` / `T4` fixture case remains
  consistent: final performance history may restate `T0`, but the historical
  `strategy_as_of_series(T2)` retains the version visible at `T2`; the
  correction becomes selectable only at a later eligible cutoff. The prior
  `U` / `P` / `C` / `R`, dividend/reinvestment, missing-NAV, QDII, FX, and
  execution-unit-NAV controls remain closed.
- `docs\evidence_packets\akshare_adjusted_nav_candidate\packet_index.md` was
  updated by single-file commit `83e0b40 docs: index third transform contract
  review` to register the review and preserve the authorization boundary.
- The next possible step is only a separately authorized tiny synthetic
  fixture; it is not automatically authorized by this pass. Do not approve or
  use a real source, formula, transform, adjusted NAV, backtest, or Gate.
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active; `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- This review does not modify the proof contract, prior reviews, code,
  `data/**`, `results/**`, CSVs, manifests, sources, or Gate state. It does
  not run a fixture, test, checker, transform, backtest, fetch, probe, or API
  call.

### Total Return Transform Synthetic Fixture

- 2026-07-10 added and ran the separately authorized, self-contained
  synthetic fixture `tests\test_total_return_transform_toy.py` in single-file
  commit `b5f335b test: add total return transform synthetic fixture`.
- The fixture uses only `SYNTH_*` identifiers, standard-library `Decimal`
  accounting, and no network, data file, result, CSV, manifest, cache, or real
  source. It is a test-only executable specification, not a production
  transform.
- It covers 30 test methods (25 parameterized rejection subcases), including
  `U * P + C + R` ledger accounting, receivable/payment/reinvestment paths,
  split/conversion conservation, same-day ordering, baseline state, no-NAV
  event deferral, version/supersession visibility, QDII timing, one-time FX,
  and performance versus strategy/execution consumer boundaries.
- Fixed-seed property checks use `random.Random(20260710)`: 1,000 no-event
  NAV paths, 1,000 dividend/payment/reinvestment paths, 1,000 split paths,
  and 1,000 version-visibility cutoffs, for 4,000 property-loop cases total.
  Failure messages include the seed, case index, and generated input.
- Commands and result:
  `python -m py_compile tests\test_total_return_transform_toy.py` passed;
  `python -m pytest tests\test_total_return_transform_toy.py -q` passed with
  `30 passed, 1 warning, 25 subtests passed`; and
  `git diff --check -- tests\test_total_return_transform_toy.py` passed. The
  one pytest warning is an existing `.pytest_cache` permission warning; it did
  not affect fixture execution.
- The fixture exposed no contract ambiguity within its specified synthetic
  mechanics. It does not approve a real source, formula, transform, adjusted
  NAV, real-data result, backtest, or Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` remain active; `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.

### Total Return Transform Synthetic Fixture Independent Code Review

- 2026-07-10 independently reviewed the completed test-only fixture
  `tests\test_total_return_transform_toy.py` against
  `docs\evidence_packets\akshare_adjusted_nav_candidate\total_return_transform_proof_contract.md`.
  Neither the fixture nor the contract was modified by this review.
- The fixture's initial limited run was `30 passed`, `25 subtests`, and 4,000
  fixed-seed property-loop cases. This is useful synthetic-mechanics evidence,
  but it is not complete coverage of the proof contract.
- Review result: `PASS_WITH_REQUIRED_CHANGES`. The report records 11 open
  required changes covering selected-version evidence, immutable provenance,
  event and reinvestment ordering, publication/visibility ordering, complete
  ledger chronology, QDII rule execution, withdrawal/supersession, FX
  evidence, reinvestment evidence, unproven NAV injection, and adversarial
  property coverage.
- The report was committed as a single-file documentation change:
  `48176ae docs: review total return synthetic fixture`, containing only
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_toy_code_review.md`.
- Its packet-index registration was committed separately:
  `7b64cd8 docs: index total return fixture code review`, containing only
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- The only next work is a test-only revision of
  `tests\test_total_return_transform_toy.py`; do not create a production
  module, add an external dependency, or introduce a general framework for
  these evidence-model changes. After revision, rerun only the limited fixture
  tests and obtain a second independent code review before any further step.
- Do not enter real-data evidence collection, source approval, transform
  execution, real backtest, or Gate review. Gate state and allowed flags are
  unchanged: `BACKTEST_ELIGIBILITY_BLOCKED`,
  `BACKTEST_CREDIBILITY_BLOCKED`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`.
- This review record does not run a test, checker, interface, transform,
  backtest, fetch, probe, or API call. It does not write `data/**`,
  `results/**`, CSVs, manifests, or source evidence.

## Total Return Transform Proof Contract Cutpoint

- 2026-07-10 committed docs-only total-return transform proof contract:
  `d64a442 docs: define total return transform proof contract`.
- Commit `d64a442` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_proof_contract.md`.
- The contract defines the candidate proof obligations for the official
  `unit_nav` plus official corporate-action-event route. It is not a transform
  approval, source approval, formula approval, adjusted NAV approval, or real
  data evidence record.
- It requires official identity, terms/publication, field-definition, and
  version evidence for `unit_nav`; separate official evidence for dividends,
  splits/conversions, and share-class events; and treats aggregation interfaces
  only as transport or cross-checking evidence.
- It fixes the future accounting model as a recomputable holdings-and-cash
  ledger with explicit initial units, cash, baseline value, symbolic index base,
  event movements, and a `total_return_index` calculated from post-event
  holdings, cash, and `unit_nav`. It does not approve any real formula.
- Dividend proof must distinguish record date, ex-date, payment date,
  reinvestment date, and reinvestment price. No automatic ex-date reinvestment
  at NAV is assumed. Split/conversion ratio direction, same-day event sequence,
  cash, fractional units, fees, taxes, and share-class identity must be proven.
- `acc_nav` cannot be used to infer missing events, event order, conversion
  ratios, or reinvestment prices.
- The contract separates `economic_date` from `publication_datetime` and
  `visible_date`: economic dates may construct returns, while signals may use
  an input only on or after proven visibility. NAV date, announcement date, or
  file modification time cannot substitute for visibility proof.
- QDII proof must establish the RMB share-class FX basis; an RMB NAV that
  already embeds FX cannot receive a second FX layer. Overseas holidays,
  domestic holidays, valuation lag, delayed publication, and stale NAV must be
  classified. Missing `publication_datetime` keeps the fund blocked.
- No-event interface output is not no-event proof. Each fund/share class needs
  inception-to-cutoff coverage or authoritative no-event proof for every event
  class. `012922` and `021842` remain future minimum pilot identifiers only;
  `026207`, `026247`, `026292`, `026439`, `026647`, and `026704` remain
  coverage blockers and were not supplemented.
- The contract defines future tiny-synthetic-fixture invariants for no-event
  equivalence, dividend wealth continuity, split wealth preservation, same-day
  order, required rejection conditions, visibility timing, duplicate/conflict
  rejection, and non-positive NAV rejection. This round creates no fixture and
  uses no real sample.
- 2026-07-10 committed docs-only packet-index registration:
  `ea92fcd docs: index total return transform proof contract`.
- Commit `ea92fcd` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- The packet index marks the contract as candidate-only with static review
  pending. It records that static review is the only next step; only after that
  review may a separately authorized tiny synthetic fixture be considered.

### Current decision state

- No data source, event source, formula, transform output, or adjusted NAV is
  approved.
- `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
  active.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.
- This cutpoint did not run tests, checker, pipeline, backtest, fetch, probe,
  backfill, or data validation. It did not create real-data samples, CSVs,
  manifests, allowlists, pilot NAVs, `data/**`, or `results/**` files.

### TODO - allowed next work only

- Only static review of
  `docs/evidence_packets/akshare_adjusted_nav_candidate/total_return_transform_proof_contract.md`
  is allowed next.
- After that review passes, consider only a separately authorized tiny
  synthetic fixture; do not proceed directly to real data, a transform run,
  source approval, real backtest, or gate re-evaluation.

### Explicit non-TODO / forbidden next work

- No interface call, data fetch, probe, backfill, real-data sample capture, or
  transform execution.
- No checker, pytest, pipeline, backtest, factor mining, optimization, shadow,
  or production flow.
- No CSV, manifest, allowlist, pilot NAV, `data/**`, or `results/**` write.
- No source approval, adjusted NAV approval, formula approval, or gate unlock.

## Direct Adjusted NAV Route Decision Cutpoint

- 2026-07-10 docs-only investigation decision is recorded in
  `docs\evidence_packets\akshare_adjusted_nav_candidate\direct_adjusted_nav_route_decision.md`.
  It does not run an interface query, probe, fetch, backfill, transform,
  checker, test, or backtest; it does not write `data/**` or `results/**`.
- Eastmoney/AkShare is rejected as a direct adjusted NAV source:
  `fund_open_fund_info_em` is upstreamed from Eastmoney `pingzhongdata`,
  `Data_netWorthTrend` is unit NAV, and `Data_ACWorthTrend` is accumulated NAV
  rather than adjusted NAV. For `012922` and `021842`, the investigated route
  does not provide `adjusted_nav`, `publication_datetime`, or `visible_date`.
- AkShare `fund_fh_em` and `fund_cf_em` remain only unproven future event
  candidates for a self-built transform. qstock `FundMNHisNetList` is
  Eastmoney-sourced and is not independent verification.
- Tushare is rejected as the sole direct total-return basis. Its official
  `fund_nav` definition of `adj_nav` is only "复权单位净值"; the public material
  does not prove the formula, cash-distribution reinvestment, split/conversion
  treatment, adjustment base, historical revision rule, or QDII
  `publication_datetime` / `visible_date` semantics. `ann_date` and `nav_date`
  are dates only and cannot stand in for those timing fields.
- Local environment evidence records `token_configured=true` but query outcome
  `permission_or_api_error`; no token is recorded. `012922.OF` and `021842.OF`
  coverage remain unverified, and the other six in-scope missing codes were
  not queried. Purchasing or upgrading Tushare permission is not recommended
  for this main line because it cannot close the semantic gaps.
- Stop scanning OpenBB, Baostock, yfinance, and similar libraries with no
  direct domestic-public-fund NAV route. The next candidate only is official
  unit NAV plus official dividend events plus official split/conversion events
  plus a documented reproducible total-return transform. It is not approved.
  QDII `visible_date` mapping must be independently established; `nav_date`
  cannot replace it.
- This decision leaves `BACKTEST_ELIGIBILITY_BLOCKED` and
  `BACKTEST_CREDIBILITY_BLOCKED` in force. `adjusted_nav_complete_count=0`,
  `adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false`. No source is approved and no Gate is unlocked.

## Backtest Credibility Guard Main-Chain Closure Cutpoint

- 2026-07-09 recorded main-chain closure cutpoint for backtest credibility
  guard coverage after the trading engine output guard.
- Completed main-chain coverage:
  - `core/backtest/engine.py`.
  - `core/backtest/report.py`.
  - `core/backtest/data.py`.
  - `core/metrics.py`.
  - `core/trading/engine.py`.
  - `api/server.py`.
  - `scripts/pipeline.py`.
  - `scripts/unified_backtest.py`.
  - `scripts/selection_backtest.py`.
  - `scripts/_backtest_common.py`.
- Covered directions:
  - NAV basis explicitness.
  - as-of / lookahead guard.
  - metadata propagation.
  - report/API/script output blocked markers.
  - trading engine output blocked markers.
- Second closure audit conclusion:
  - Main real backtest / API / trading output chain is covered with
    credibility guard metadata.
  - Remaining entries without unified markers are primarily research /
    analysis / optimization / IC/factor evaluation / data tooling scripts.
  - Do not expand another code cut across all research scripts now; the
    disturbance surface is too large for low credibility benefit.
  - If future work must continue, the only candidate next cut is
    `scripts/policy_pool_backtest.py`, because its name is the easiest
    remaining entry to misread as a formal backtest output.
- This cutpoint is not a real backtest, not source approval, and not a gate
  unlock.
- This cutpoint does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- This cutpoint does not run data fetch, backfill, probe, import validation,
  checker, pytest, pipeline, API calls, or any real backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- No `data/**` or `results/**` writes are part of this cutpoint.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Legacy Backtest API Credibility Metadata Cutpoint

- 2026-07-09 committed legacy backtest API credibility metadata exposure:
  `cd72d529517bc266199e3f00e8b4868ab76d1b70 fix: expose legacy backtest API credibility metadata`.
- Commit `cd72d529517bc266199e3f00e8b4868ab76d1b70` contains only:
  `api/server.py`.
- The commit only changes the successful response construction areas for:
  - `/api/backtest/run`.
  - `/api/backtest/compare`.
- `/api/backtest/run` now exposes these credibility fields at the top level
  and inside `metrics`:
  `backtest_credibility`, `source_approval_status`, `gate_unlock`,
  `production_allowed`, `research_only`.
- `/api/backtest/compare` now exposes the same credibility fields at the top
  level, inside `strategy_a`, inside `strategy_b`, and inside each strategy's
  `metrics`.
- The commit does not change return-rate formulas or metric calculation
  formulas.
- This memory cutpoint did not call the API.
- This is not a real backtest.
- This is not source approval.
- This is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Dual Backtest Credibility Metadata Exposure Cutpoint

- 2026-07-09 committed the seventh code safety refactor:
  `a6cb7310c829eb17c6ee925ab9a6f1a4f528ded3 fix: expose dual backtest credibility metadata`.
- Commit `a6cb7310c829eb17c6ee925ab9a6f1a4f528ded3` contains only:
  `api/server.py`.
- The refactor scope is limited to the `/api/backtest/dual`
  `api_backtest_dual` response construction area.
- Domestic and QDII summary plus `months[]` now pass through credibility,
  source, gate, and NAV basis metadata.
- Blend summary and `blend.months[]` now expose conservative blocked /
  non-production metadata.
- The commit did not change return, annualized return, win-rate, drawdown, or
  blend weight calculation formulas.
- No API was called.
- This commit is API metadata exposure / credibility guard only.
- This commit is not a real backtest, does not approve any source, and does not
  unlock any gate.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Unified Backtest API Credibility Metadata Exposure Cutpoint

- 2026-07-09 committed unified backtest API metadata exposure:
  `707ebae769f06f20cdaf56d123b99ee03ced6ed6 fix: expose unified backtest credibility metadata`.
- Commit `707ebae769f06f20cdaf56d123b99ee03ced6ed6` contains only:
  `api/server.py`.
- The code change is limited to the `/api/backtest/unified`
  `api_backtest_unified` response construction block.
- `summary` now exposes:
  - `backtest_credibility`.
  - `source_approval_status`.
  - `gate_unlock`.
  - `production_allowed`.
  - `research_only`.
  - `return_basis`.
  - `nav_basis_used`.
  - `degraded_reason`.
- `months[]` now exposes:
  - `backtest_credibility`.
  - `source_approval_status`.
  - `gate_unlock`.
  - `production_allowed`.
  - `research_only`.
  - `return_basis`.
  - `nav_basis_used`.
  - `degraded_reason`.
- `months[]` also passes through these NAV basis metadata fields when present:
  - `selected_fund_nav_basis`.
  - `return_basis_by_code`.
  - `nav_basis_used_by_code`.
  - `degraded_reason_by_code`.
- The change does not alter return, annualized return, win-rate, or drawdown
  formulas.
- This round did not call the API.
- This commit is API metadata exposure / credibility guard only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only API metadata traceability planning,
  docs-only return-basis clarification, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  API call, data fetch, probe, backfill, import validation, CSV / manifest /
  allowlist / pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Rest Stop - Local Library Evidence Matrix And TODOs

- 2026-07-10 rest-stop memory update after the local-library cross-route
  evidence matrix work.
- Latest pushed HEAD reported by operator:
  `91a5ffbfb2fb519812d6d75982ce8e211b318bbe docs: add local library cross-route evidence matrix`.
- Commit `91a5ffbfb2fb519812d6d75982ce8e211b318bbe` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/local_library_cross_route_evidence_matrix.md`.
- The commit adds a docs-only matrix covering AkShare, Tiantian, Eastmoney,
  local libraries, adapters, transport routes, pandas, and multi-library
  consistency checks.
- The matrix records that these routes can support route feasibility,
  tooling/transport review, and consistency support only. They do not replace
  source identity, field semantics, license / usage-right evidence, coverage,
  checksum / reproducibility, timing proof, independent source approval, or
  later gate review.
- `pandas` remains a processing/tooling layer only. It is not an adjusted NAV
  source route.
- AkShare, Tiantian, Eastmoney, local libraries, adapters, and transport layers
  remain route candidates only. They are not approved adjusted NAV sources.
- The operator reported `git push origin master` succeeded and that
  `origin/master` now points to the same commit as local `master`:
  `91a5ffbfb2fb519812d6d75982ce8e211b318bbe`.
- The packet-index follow-up was completed as a separate single-file commit:
  `ac2e121636684bdff6891f3ce2ebebedd2d2c81b docs: index local library cross-route evidence matrix`.
- Commit `ac2e121636684bdff6891f3ce2ebebedd2d2c81b` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- `git push origin master` for `ac2e121636684bdff6891f3ce2ebebedd2d2c81b`
  succeeded. Local `HEAD` and `origin/master` now point to the same commit.
- Before that push, local `master` was ahead of `origin/master` by 68 commits.
  The operator reported the pushed range did not contain committed `data/**` or
  `results/**`, did not include the unrelated
  `docs/backtest_result_artifact_manifest_schema.md`, and did not show
  sensitive-path or sensitive-term hits in the read-only pre-push review.
- Dirty / untracked workspace items still exist and remain outside this
  rest-stop memory update.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, commit, push, or process them.

### Completed docs-only item

- `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md` now
  registers `local_library_cross_route_evidence_matrix.md` and its evidence
  boundaries.
- This was completed by the single-file commit
  `ac2e121636684bdff6891f3ce2ebebedd2d2c81b` and is no longer a TODO.

### Current decision state

- AkShare route approved source: no.
- Tiantian / Eastmoney route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Source approval status: `not_approved`.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### Next mainline condition

- Obtain qualified offline adjusted NAV source evidence before any real
  backtest credibility work.
- Until evidence arrives or explicit read-only evidence-collection authority is
  granted, pause further expansion of code guards.
- If offline source evidence arrives, do docs-only intake against the existing
  evidence packet templates. Intake alone must not approve a source or unlock a
  gate.
- Any future source approval must separately establish source identity,
  endpoint / file identity, license / usage rights, field dictionary,
  adjusted NAV semantics, dividend / reinvestment semantics, split /
  share-class handling, QDII timing, coverage proof, checksum /
  reproducibility, and an explicit approval decision.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Credibility Report Metadata Exposure Cutpoint

- 2026-07-09 committed the fifth code safety refactor:
  `c26a2fc01b8b1556bf639a5df39759055858ae74 fix: expose backtest credibility metadata in reports`.
- Commit `c26a2fc01b8b1556bf639a5df39759055858ae74` contains only:
  `core/backtest/report.py`.
- Refactor scope:
  - `print_summary()` displays `backtest_credibility`.
  - `print_summary()` displays `source_approval_status`.
  - `print_summary()` displays `gate_unlock`.
  - `print_summary()` displays `production_allowed`.
  - `print_summary()` displays `research_only`.
  - When available, `print_summary()` displays a compact
    `return_basis` / `nav_basis_used` / `degraded_reason` summary.
  - `save_csv()` will write these metadata fields to `summary.csv` in future
    runs.
  - `fund_details.csv` extends basis fields only when basis metadata can be
    obtained by `code`.
  - This round did not run `save_csv()`.
  - This round did not change the return calculation formula.
- This commit is report metadata exposure / credibility guard only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, docs-only
  report metadata traceability planning, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, `save_csv()` run, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No `save_csv()` run.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest NAV Basis Metadata Propagation Guard Cutpoint

- 2026-07-09 committed fourth code safety refactor:
  `b561920b914f9312c34b117feef16842b7db1668 fix: propagate backtest NAV basis metadata`.
- Commit `b561920b914f9312c34b117feef16842b7db1668` contains only:
  `core/backtest/engine.py`.
- The code refactor updates `core/backtest/engine.py::run_backtest()` to read
  NAV basis metadata from `data.nav_cache[code].attrs`.
- The metadata propagation includes:
  - `return_basis`.
  - `nav_basis_used`.
  - `research_only`.
  - `production_allowed`.
  - `degraded_reason`.
- The propagated fields are written into `MonthResult.metadata`.
- `MonthResult` adds default-compatible conservative fields.
- The refactor explicitly preserves:
  - `backtest_credibility="blocked"`.
  - `gate_unlock=False`.
  - `source_approval_status="not_approved"`.
  - `production_allowed=False`.
  - `research_only=True`.
- The refactor does not change the return calculation formula.
- This commit is metadata propagation / credibility guard work only.
- This commit is not a real backtest.
- This commit does not approve any source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  metadata propagation traceability, docs-only credibility guard review, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## BacktestData NAV Return Basis Explicitness Cutpoint

- 2026-07-09 committed minimal code cutpoint:
  `21268ab168e2912ca59004ee1940ef944ddb2913 fix: make BacktestData NAV return basis explicit`.
- Commit `21268ab168e2912ca59004ee1940ef944ddb2913` contains only:
  `core/backtest/data.py`.
- Scope:
  - `BacktestData.load_nav()` no longer silently returns a bare legacy
    `df["nav"]` series as the return input.
  - The function now validates NAV CSV frames with `validate_nav_dataframe()`.
  - It selects the return metric NAV series with
    `select_nav_series(..., usage="return_metric")`.
  - It uses `classify_nav_basis()` to attach explicit basis metadata such as
    `return_basis`, `nav_basis_used`, source column, `research_only`,
    `production_allowed`, and `degraded_reason`.
  - It preserves the public compatibility contract: return type remains
    `pd.Series | None`, `self.nav_cache[code]` still caches the returned
    Series, and failure paths still return `None`.
- Legacy `nav`, `unit_nav`, and `acc_nav` remain research-only /
  non-production basis candidates. They are not treated as approved
  adjusted NAV and do not create production credible return claims.
- This cutpoint is not a real backtest.
- This cutpoint is not a checker, pytest, pipeline, or backtest run.
- This cutpoint is not AkShare approval.
- This cutpoint is not local libraries approval.
- This cutpoint is not adjusted NAV source approval.
- This cutpoint is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest NAV Return Basis Explicitness Cutpoint

- 2026-07-09 committed pure code safety / NAV basis explicitness change:
  `02c84ff758d117bc796a037b0a82e86204f2cb38 fix: make backtest NAV return basis explicit`.
- Commit `02c84ff758d117bc796a037b0a82e86204f2cb38` contains only:
  `scripts/_backtest_common.py`.
- Code safety change:
  - `scripts/_backtest_common.py::load_nav()` no longer silently returns a
    bare `df["nav"]` as the return input.
  - After reading the NAV CSV, `load_nav()` calls `validate_nav_dataframe()`.
  - `load_nav()` uses `select_nav_series(..., usage="return_metric")` to
    choose the return-input NAV series.
  - The return value remains a pandas `Series`.
  - NAV basis metadata is written into `Series.attrs`.
  - Legacy `nav`, `unit_nav`, and `acc_nav` remain marked as
    `research_only=True` and `production_allowed=False`.
  - Legacy `nav`, `unit_nav`, and `acc_nav` are not interpreted as, renamed to,
    or promoted into production-credible `adjusted_nav`.
- This commit is pure code safety / NAV basis explicitness only.
- This commit is not a real backtest.
- This commit does not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.
- This commit does not unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Main-Force As-Of Guard Code Safety Cutpoint

- 2026-07-09 committed pure code safety / lookahead guard:
  `3aed3fe191507394fb7076358d216d2efbcee80d fix: add as-of guard to main-force filter`.
- Commit `3aed3fe191507394fb7076358d216d2efbcee80d` contains only:
  `scripts/pipeline.py`.
- The code safety change adds `as_of` clipping support to
  `scripts/pipeline.py::filter_by_main_force()`.
- `as_of=None` keeps the default behavior compatible with the previous path.
- When `as_of` is provided, it is converted to `pd.Timestamp`.
- For NAV indexed by `DatetimeIndex`, or by an index named `date` /
  `trade_date`, the function keeps only records with date `<= as_of`.
- The monthly pipeline path passes `signal_end = month_end(year, month)` into
  `filter_by_main_force(..., as_of=signal_end)`.
- If there is no recognizable date column/index for clipping, the function
  raises `ValueError` rather than silently using a full series.
- Verification:
  - Did not run `py_compile`, because it would write `__pycache__`.
  - Completed read-only `compile(...)` syntax check successfully.
- This commit is pure code safety / lookahead guard work.
- This commit is not a real backtest.
- This commit is not source approval.
- This commit is not adjusted NAV source approval.
- This commit is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording or explicitly
  authorized pure code-safety changes that do not write artifacts, approve
  sources, run real backtests, or unlock gates.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Contract Minimal Remediation Plan Cutpoint

- 2026-07-09 committed docs-only minimal remediation plan:
  `59daec8ae1c5fab11f3908025ae54b88a11c3ca7 docs: add backtest return contract minimal remediation plan`.
- Commit `59daec8ae1c5fab11f3908025ae54b88a11c3ca7` contains only:
  `docs/backtest_return_contract_minimal_remediation_plan.md`.
- The document is a docs-only minimal remediation plan for organizing:
  - code-safe transformations that can be done immediately.
  - items that must wait for source approval.
  - items that are strictly prohibited.
  - the Phase 1-4 remediation order.
  - each remediation item's target files/functions, risk, and blocked status.
  - first cut suggestion:
    `scripts/pipeline.py::filter_by_main_force()` should add `as_of`
    trimming.
- The document is not a code change.
- The document is not a real backtest.
- The document is not source approval.
- The document is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  remediation planning, docs-only traceability refinement, or future code-safe
  remediation only where it does not require source approval or credibility
  claims.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Calculation Contract Cutpoint

- 2026-07-09 committed docs-only backtest return calculation contract:
  `6cd25d5484413eff9030a705f1dc827fc52bb501 docs: add backtest return calculation contract`.
- Commit `6cd25d5484413eff9030a705f1dc827fc52bb501` contains only:
  `docs/backtest_return_calculation_contract.md`.
- The contract document is docs-only. It defines the return-calculation
  contract for:
  - `daily_return`.
  - `cumulative_return`.
  - `strategy_return`.
  - `benchmark_return`.
  - DCA / cash-flow / XIRR / money-weighted return boundaries.
  - NAV field rules and adjusted NAV source credibility boundary.
  - signal, decision, execution, NAV, FX, publication, and available-date
    timing semantics.
  - no-lookahead invariants.
  - QDII / cross-market / FX / T+1 / publication-delay requirements.
  - output metric traceability fields.
  - future artifact manifest / checksum / source identity coverage.
  - risk classification and docs-only next TODO.
- The contract separates mechanically valid return formulas from credible real
  backtest return claims. Formula safety does not clear source, NAV-basis,
  timing, checksum, or gate blockers.
- The contract is not credible adjusted NAV source approval.
- The contract is not AkShare approval.
- The contract is not local libraries approval.
- The contract is not a real backtest result.
- The contract is not an artifact manifest update.
- The contract is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed by the commit.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  cutpoint does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability refinement, docs-only return-basis clarification, or docs-only
  source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Offline Evidence Review Checklist Cutpoint

- 2026-07-09 committed docs-only offline evidence review checklist:
  `90c9bcb docs: add offline AkShare evidence review checklist`.
- Commit `90c9bcb` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_review_checklist.md`.
- The checklist is docs-only. It only defines how a future human review should
  evaluate offline evidence submitted for the AkShare / Tiantian / Eastmoney
  adjusted NAV candidate route.
- The checklist explicitly distinguishes:
  - evidence received.
  - evidence complete.
  - source approval review eligible.
  - source approved.
- The checklist does not collect evidence, verify evidence, approve a source,
  approve local libraries, approve adjusted NAV, or unlock any gate.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  round must not process, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first complete the offline evidence itself or
  add prerequisite review rules for a future source approval review.
- Until evidence reaches the source approval standard, do not approve AkShare,
  local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Evidence Packet Index Cutpoint

- Last updated: 2026-07-09.
- 2026-07-09 committed docs-only evidence packet index:
  `09182cc docs: add AkShare evidence packet index`.
- Commit `09182cc` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md`.
- `packet_index.md` is a docs-only evidence packet index/status matrix.
- It only indexes existing packet files, commit map, workflow order, current
  status matrix, non-approval boundary, and forbidden next actions.
- It is not evidence review.
- It is not source approval.
- It is not gate unlock.
- It does not prove an adjusted NAV source credible.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current intake and decision state

- `evidence_received: no`.
- `evidence_complete: no`.
- `source_approval_review_eligible: no`.
- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not treat the packet index as submitted evidence, evidence completeness,
  source approval review eligibility, source approval, or gate unlock.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Offline Evidence Intake Packet Template Cutpoint

- Last updated: 2026-07-09.
- 2026-07-09 committed docs-only offline evidence intake packet template:
  `eadf2c8 docs: add offline AkShare evidence intake packet template`.
- Commit `eadf2c8` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_intake_packet_template.md`.
- The file is a docs-only offline evidence intake packet template.
- Its only purpose is to support future registration of human-submitted
  offline evidence material inventories and intake status for the AkShare /
  Tiantian / Eastmoney / local-library route.
- It is not evidence review.
- It is not source approval.
- It is not gate unlock.
- It does not prove an adjusted NAV source credible.
- Future progress still requires the separate
  `offline_evidence_review_checklist.md`, `source_approval_review_rubric.md`,
  and an independent source approval decision record.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current intake and decision state

- `evidence_received: no`.
- `evidence_complete: no`.
- `source_approval_review_eligible: no`.
- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- If the route advances, first wait for or organize actual offline evidence.
  The intake template must not be used as a substitute for evidence.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Source Approval Decision Template Cutpoint

- 2026-07-09 committed docs-only source approval decision record template:
  `9426f0b docs: add AkShare source approval decision record template`.
- Commit `9426f0b` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/source_approval_decision_record_template.md`.
- The template is docs-only. It is only a template for a future source approval
  decision record.
- The template is not the current approval record.
- The template default state is no decision / no approval / blocked.
- The template does not approve AkShare, approve local libraries, approve any
  adjusted NAV source, prove real backtest credibility, or unlock any gate.
- Even if a future source approval decision approves a candidate source, that
  approval cannot automatically run a backtest, generate NAV, create CSV files,
  create manifests, create allowlists, create pilot NAV files, update memory,
  write `data/**` or `results/**`, or unlock any gate.
- Any future source approval still requires separate gate review, separate
  memory update, and explicit authorization for any data, validation, checker,
  pipeline, or backtest action.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- If the route advances, first wait for or organize the offline evidence itself.
  The decision template must not be used as a substitute for evidence.
- Do not approve any source until evidence is complete, the source approval
  rubric has passed, and a separate independent decision record explicitly
  approves the source within a stated scope.
- Source approval, if it ever occurs, still does not automatically generate
  NAV, run a backtest, create allowlists, create manifests, or unlock any gate.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.
- Do not treat `acc_nav`, cumulative NAV, unit NAV, or legacy `nav` as
  `adjusted_nav`.

### Unrelated state

- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and must stay out of this commit.

## AkShare Offline Evidence Request Template Cutpoint

- 2026-07-09 committed docs-only offline evidence request template:
  `cc9d4ab docs: add offline AkShare evidence request template`.
- Commit `cc9d4ab` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_request_template.md`.
- The offline evidence request template is docs-only. It only requests offline
  evidence for the AkShare / Tiantian / Eastmoney adjusted NAV candidate route.
  It does not collect evidence, verify evidence, approve evidence, approve a
  source, or unlock any gate.
- The AkShare evidence packet now has:
  - skeleton.
  - route feasibility review.
  - offline evidence request template.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  round did not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning or evidence review.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first complete the offline evidence packet items:
  source identity, endpoint/file identity, field semantics, license/terms,
  retrieval method, source version/publication date, adjusted NAV semantics,
  dividend/reinvestment treatment, split/share-class treatment, FX/currency
  basis, QDII timing, frozen-universe coverage, sample/checksum, and read-only
  validation design.
- Until evidence reaches the source approval standard, do not approve AkShare,
  local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## AkShare Source Approval Review Rubric Cutpoint

- 2026-07-09 committed docs-only source approval review rubric:
  `2b2406f docs: add AkShare source approval review rubric`.
- Commit `2b2406f` contains only:
  `docs/evidence_packets/akshare_adjusted_nav_candidate/source_approval_review_rubric.md`.
- The rubric is docs-only. It defines future source approval review standards
  for the AkShare / Tiantian / Eastmoney adjusted NAV candidate route.
- The rubric is not an approval record and cannot automatically approve any
  source.
- Any approval decision must be made in a separate independent decision record.
- The rubric covers scope, prerequisites, minimum approval evidence, mandatory
  rejection criteria, adjusted NAV semantics, dividend/reinvestment,
  QDII timing, frozen-universe coverage, license/terms, read-only
  reproducibility, sample/checksum manual review, and the AkShare/local-library
  boundary.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only evidence planning, evidence review, or
  approval-decision template planning.
- Do not proceed directly to data fetch, probe, backfill, or real backtest.
- If the route advances later, first prepare a source approval decision record
  template; the template itself must not approve any source.
- Until evidence reaches the rubric standard and a separate approval decision
  exists, do not approve AkShare, local libraries, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest System Traceability And No-Lookahead Review Cutpoint

- 2026-07-09 committed docs-only backtest system traceability and
  no-lookahead review:
  `f971099a8a73276765a31b292d4015bc7e964fee docs: add backtest traceability and no-lookahead review`.
- Commit `f971099a8a73276765a31b292d4015bc7e964fee` contains only:
  `docs/backtest_system_traceability_and_no_lookahead_review.md`.
- The review document is docs-only. It decomposes current backtest system
  credibility into reviewable checklists for:
  - backtest entry chains.
  - return calculation basis.
  - NAV basis.
  - DCA / XIRR / cash-flow boundaries.
  - no-lookahead risks.
  - output metric traceability.
  - future artifact manifest / checksum / source identity requirements.
  - risk matrix.
  - docs-only next TODO.
- The review turns return accuracy and no-lookahead concerns into a static
  audit checklist. It does not run or validate a real backtest.
- The review is not credible adjusted NAV source approval.
- The review is not AkShare approval.
- The review is not local libraries approval.
- The review is not a real backtest result.
- The review is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability checklist refinement, or docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, or any adjusted
  NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Backtest Return Contract Implementation Gap Review Cutpoint

- 2026-07-09 committed docs-only backtest return contract implementation gap
  review:
  `17f3107bf21c08fd5ff9d891edc910bec5e8bd01 docs: add backtest return contract implementation gap review`.
- Commit `17f3107bf21c08fd5ff9d891edc910bec5e8bd01` contains only:
  `docs/backtest_return_contract_implementation_gap_review.md`.
- The review document is docs-only. It compares the current implementation
  against the return calculation contract across:
  - current code chains.
  - return-rate implementation.
  - NAV basis.
  - no-lookahead risks.
  - traceability gaps.
  - risk matrix.
  - minimum future implementation tasks.
- The review is an implementation gap review only. It is not a code change.
- The review is not a real backtest.
- The review is not credible adjusted NAV source approval.
- The review is not AkShare approval.
- The review is not local libraries approval.
- The review is not a gate unlock.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  implementation gap planning, docs-only return-basis clarification, or
  docs-only source evidence planning.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Pipeline Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed pipeline output credibility guard:
  `ab8dcde497f660d57155fd46ca7f75fd041ef06d fix: mark pipeline backtest outputs as blocked`.
- Commit `ab8dcde497f660d57155fd46ca7f75fd041ef06d` contains only:
  `scripts/pipeline.py`.
- The commit is a pipeline output credibility guard only. It is not a real
  backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA` with:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `run_pipeline_backtest()` now adds those five metadata fields to every
  future results DataFrame row.
- `print_report()` now prints `BACKTEST_CREDIBILITY_BLOCKED` and the
  not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change return-rate, win-rate, cumulative-return,
  monthly-return, or metric calculation formulas.
- The commit did not run `scripts/pipeline.py`.
- The commit did not write `results/**`.
- This memory update does not run pipeline, checker, pytest, API calls, data
  fetch, probe, backfill, import validation, or any real backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Unified Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed unified backtest output credibility guard:
  `e94b762476cae30deddce39b1d0f182ef4c19d40 fix: mark unified backtest outputs as blocked`.
- Commit `e94b762476cae30deddce39b1d0f182ef4c19d40` contains only:
  `scripts/unified_backtest.py`.
- The commit is a unified backtest output credibility guard only. It is not a
  real backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA`.
- `run_unified_backtest()` will add these five metadata fields to every future
  results DataFrame row:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `print_report()` console output now explicitly shows the blocked /
  not-approved / no-gate state:
  - `backtest_credibility=blocked`.
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change return-rate, win-rate, cumulative-return,
  monthly-return, or metric calculation formulas.
- The commit did not run `scripts/unified_backtest.py`.
- The commit did not write `results/**`.
- This memory update does not run unified backtest, checker, pytest, pipeline,
  API calls, data fetch, probe, backfill, import validation, or any real
  backtest.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Selection Backtest Output Credibility Guard Cutpoint

- 2026-07-09 committed eleventh cutpoint selection backtest output
  credibility guard:
  `fa6746e41c8007fc99e27b47bfa2cf11d85c7367 fix: mark selection backtest outputs as blocked`.
- Commit `fa6746e41c8007fc99e27b47bfa2cf11d85c7367` contains only:
  `scripts/selection_backtest.py`.
- The commit is a selection backtest output credibility guard only. It is not
  a real backtest, not source approval, and not a gate unlock.
- The commit adds `BACKTEST_METADATA`.
- `selection_backtest.csv` output rows corresponding to `bt` will add these
  five metadata fields in future runs:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `random_baseline.csv` output rows corresponding to `random_df` will add the
  same five metadata fields in future runs.
- `print_report()` console output now explicitly shows
  `BACKTEST_CREDIBILITY_BLOCKED` and the not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit does not change cumulative return, monthly win rate, random
  baseline, conclusion judgment, or any calculation formula.
- The commit did not run `scripts/selection_backtest.py`.
- The commit did not write `results/**`.
- This memory update does not run selection backtest, checker, pytest,
  pipeline, API calls, data fetch, probe, backfill, import validation, or any
  real backtest.
- This memory update does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.

## Trading Engine Output Credibility Guard Cutpoint

- 2026-07-09 committed twelfth cutpoint trading engine output credibility
  guard:
  `38ba7de3b5946719976a0b0e70a227b7fe22d956 fix: mark trading engine outputs as blocked`.
- Commit `38ba7de3b5946719976a0b0e70a227b7fe22d956` contains only:
  `core/trading/engine.py`.
- The commit is a trading engine output credibility guard only. It is not a
  real backtest, not source approval, and not a gate unlock.
- `print_summary()` console output now explicitly shows
  `BACKTEST_CREDIBILITY_BLOCKED` and the not-approved / no-gate state:
  - `source_approval_status=not_approved`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- `save_csv()` future `daily_nav.csv` and `trades.csv` rows will add these
  five metadata fields:
  - `backtest_credibility="blocked"`.
  - `source_approval_status="not_approved"`.
  - `gate_unlock=False`.
  - `production_allowed=False`.
  - `research_only=True`.
- The commit did not run `save_csv()`.
- The commit does not change cumulative return, Sharpe, win rate, max
  drawdown, or any metric formula.
- This memory update does not run trading engine, real backtest, checker,
  pytest, pipeline, API calls, data fetch, probe, backfill, import validation,
  or any real backtest.
- This memory update does not create CSV, manifest, allowlist, or pilot NAV
  artifacts.
- `docs/backtest_result_artifact_manifest_schema.md` remains unrelated
  untracked work and was not processed.
- `data/**` and `results/**` may contain pre-existing untracked items, but this
  memory update does not write, stage, or commit anything under `data/**` or
  `results/**`.

### Current decision state

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` /
  `BACKTEST_CREDIBILITY_BLOCKED`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

### TODO - allowed next work only

- Next work remains limited to docs-only cutpoint recording, docs-only
  traceability clarification, or another narrowly scoped output credibility
  guard that does not claim real backtest credibility.
- Do not proceed directly to real backtest, checker run, pytest, pipeline,
  data fetch, probe, backfill, import validation, CSV / manifest / allowlist /
  pilot NAV creation, or any `data/**` / `results/**` write.
- Before any real backtest credibility claim, obtain an approved adjusted NAV
  source with source identity, field semantics, timing semantics, coverage
  proof, manifest/checksum evidence, and explicit later gate re-evaluation.
- Until that happens, do not approve AkShare, local libraries, accumulated NAV,
  cumulative NAV, unit NAV, legacy NAV, or any adjusted NAV source.

### Explicit non-TODO / forbidden next work

- No data fetch.
- No backfill.
- No probe.
- No import-based third-party library validation.
- No real backtest.
- No checker, pytest, or pipeline run.
- No API call.
- No market/news/LLM, factor mining, optimization, shadow, or production flow.
- No CSV, manifest, allowlist, or pilot NAV creation.
- No `data/**` or `results/**` writes.
- No source approval.
- No gate unlock.
