# Framework Credibility Packet

Draft status: static docs-only packet.

This packet is about framework credibility, not real backtest result
credibility. It records what the framework can currently prove about its own
boundaries and refusal behavior while the real adjusted NAV evidence gap remains
open.

## Current State

```yaml
backtest_eligibility_status: BACKTEST_ELIGIBILITY_BLOCKED
backtest_credibility_status: BACKTEST_CREDIBILITY_BLOCKED
adjusted_nav_complete_count: 0
adjusted_nav_complete_codes: []
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
```

## Two Separate Credibility Claims

### 1. Framework Credibility

Framework credibility means the local framework can show that it refuses
incomplete, untrusted, unclear-basis, unclear-timing, or permission-disallowed
data and results.

This claim can advance as a static engineering checkpoint because the framework
evidence is about refusal behavior, gate state, permission flags, and policy
boundaries. It does not require treating any current return series as true.

### 2. Real Backtest Result Credibility

Real backtest result credibility means a real strategy backtest has trustworthy
return evidence. That remains blocked.

The blocking reason is the adjusted NAV source gap: there is no approved
adjusted NAV source, `adjusted_nav_complete_count=0`, and
`adjusted_nav_complete_codes=[]`. Therefore current evidence cannot unlock the
gate or promote any real return, alpha, drawdown, Sharpe, or ranking claim.

## Why Real Backtest Returns Are Not Credible Yet

- There is no approved adjusted NAV source.
- `acc_nav` can only be `research-only`; it must not impersonate
  `adjusted_nav`.
- `unit_nav` and legacy `nav` can only be degraded research evidence or
  execution-price evidence; they must not become a production return basis.
- The manifest can record state, but it cannot create adjusted NAV truth.
- The allowlist can record policy eligibility, but it cannot create adjusted NAV
  truth.
- Documentation can define contracts and decisions, but it cannot create
  adjusted NAV truth.
- Toy tests can prove timing or plumbing behavior, but they cannot create
  adjusted NAV truth or prove real returns credible.

## Framework Credibility Already Demonstrated

The current evidence supports the following framework-level credibility points:

- The framework has a gate and currently reports blocked states:
  `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED`.
- The framework has explicit permission flags and keeps
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- The framework rejects `acc_nav` impersonation of `adjusted_nav`.
- The framework rejects unit-only production return basis claims.
- The framework requires a source contract before an adjusted NAV candidate can
  enter the evidence chain.
- The framework separates toy / research-only evidence from real backtest
  evidence.
- The Research-Only DCA To T Bridge toy test proves timing and plumbing only. It
  does not prove return credibility, alpha, drawdown, Sharpe, strategy quality,
  production readiness, shadow readiness, optimization readiness, or gate
  unlock eligibility.

## Evidence Source Files

This packet is based on the following local evidence sources:

- `docs/project_memory.md`
- `docs/adjusted_nav_source_contract.md`
- `docs/backtest_checker_human_review_packet.md`
- `scripts/check_backtest_credibility.py`
- `scripts/check_backtest_eligibility.py`
- `scripts/research_dca_t_bridge.py`
- `tests/test_research_dca_t_bridge.py`

These files are evidence sources for the framework boundary claim only. Listing
them here does not promote any real backtest result.

## Non-Promotion Statement

This packet is not:

- adjusted NAV source approval
- gate unlock
- a real backtest credibility statement
- optimization permission
- shadow permission
- production permission
- evidence of return, alpha, drawdown, Sharpe, or strategy ranking

No statement in this packet should be read as permission to run factor mining,
parameter optimization, shadow observation, production trading, or any gate
unlock path.

## Minimal Future Path

A. Complete static review of this framework credibility packet first.

B. After explicit authorization, run only narrow tests or checkers that are
specifically approved for this packet review.

C. Real backtest credibility must wait for a separate adjusted NAV evidence
packet with qualified source identity, field semantics, timing semantics,
coverage proof, checksums, reproducible validation, and explicit review scope.

D. Only an explicit future gate re-evaluation can consider any unlock. This
packet itself cannot unlock anything.

## Safety Confirmation

This docs-only draft does not modify `data/**`, `results/**`, manifests,
allowlists, pilot NAV CSV files, `.gitignore`, gate code, production code,
shadow code, strategy code, or backtest code.

This docs-only draft does not run checkers, pytest, backtests, fetch, backfill,
pipeline, market/news/LLM flows, factor mining, optimization, shadow, or
production.
