# Backtest Result Artifact Manifest Schema

This document describes the manifest JSON shape accepted by
`scripts/check_backtest_result_artifact.py`.

This is a checker contract sample only. It is not a real backtest manifest,
does not point to real result artifacts, does not prove that data is real, and
does not make any return result credible.

A complete-shaped manifest can only produce
`BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`. It cannot produce production-grade
credibility, cannot clear human review, and cannot unlock factor mining,
optimization, shadow mode, production, or any permission flag.

Current required gate and permission state remains:

- `BACKTEST_ELIGIBILITY_BLOCKED`
- `BACKTEST_CREDIBILITY_BLOCKED`
- `factor_mining_allowed=false`
- `optimization_allowed=false`
- `shadow_allowed=false`
- `production_allowed=false`

## Required Field Groups

The checker expects a top-level JSON object with these required field groups.
Empty strings, missing keys, missing arrays, and malformed array entries are
rejected.

| Group | Minimum fields | Semantics |
| --- | --- | --- |
| `strategy` | `strategy_id`, `strategy_version` | Identifies the strategy and version that allegedly produced the artifact set. |
| `command` | string | Reproducible command text. This is recorded only; the checker never runs it. |
| `config` | `path`, `checksum` | Path and checksum for the config used by the run. |
| `code` | `commit`, `dirty_worktree` | Code revision and whether the working tree was dirty. |
| `universe` | `version`, `inclusion_reasons`, `exclusion_reasons` | Universe identity plus why assets were included or excluded. |
| `data_sources` | non-empty list of objects with `name`, `identity` | Source identity for each declared data source. |
| `raw_inputs` | non-empty list of objects with `path`, `checksum` | Raw input files and checksums. Missing checksums are rejected. |
| `fund_nav_basis` | non-empty list of objects with `fund_code`, `nav_basis` | Per-fund NAV basis. `nav_basis` must be one of `unit_nav`, `acc_nav`, or `adjusted_nav`. |
| `return_basis` | `basis`, `research_only`, `degraded` | Return-basis label plus explicit research/degraded markers. |
| `timing` | `signal_date`, `visible_date`, `valuation_date`, `publication_date`, `execution_date`, `confirmation_date`, `settlement_date` | Timing separation for signal visibility, NAV valuation/publication, execution, confirmation, and settlement. |
| `calendar` | `fund_rule_calendar_evidence`, `qdii_calendar_evidence` | Evidence strings for fund-rule and QDII calendar assumptions. |
| `assumptions` | `fees`, `slippage`, `quota`, `suspension` | Explicit execution and market-constraint assumptions. |
| `ledger` | `path`, `checksum` | Portfolio ledger artifact and checksum. |
| `trades_orders` | `path`, `checksum` | Trades/orders artifact and checksum. |
| `benchmark` | `benchmark_id`, `cash_flow_attribution_basis` | Benchmark identity and cash-flow attribution basis. |
| `metrics` | `path`, `checksum` | Metrics artifact and checksum. Summary metrics alone are not enough. |
| `logs` | `stdout.path`, `stdout.checksum`, `stderr.path`, `stderr.checksum`, `log.path`, `log.checksum` | Run logs and checksums. |
| `gate_snapshot` | `eligibility_status`, `credibility_status`, `blockers` | Runtime gate snapshot. Statuses must remain blocked and blockers must be non-empty. |
| `permission_flags` | `factor_mining_allowed`, `optimization_allowed`, `shadow_allowed`, `production_allowed` | All permission flags must be exactly `false`. |

## Contract-Only Golden Shape

This inline sample is intentionally fixture-level. Paths, checksums, command,
dates, and identifiers are placeholders for shape validation only. Do not copy
it into `data/**`, `results/**`, an allowlist, a production manifest, or a
pilot NAV CSV.

```json
{
  "strategy": {
    "strategy_id": "fixture_strategy",
    "strategy_version": "2026-07-08-contract-sample"
  },
  "command": "python scripts/run_fixture_backtest.py --config fixtures/config.json",
  "config": {
    "path": "fixtures/config.json",
    "checksum": "sha256:config"
  },
  "code": {
    "commit": "abcdef123456",
    "dirty_worktree": true
  },
  "universe": {
    "version": "fixture_universe_v1",
    "inclusion_reasons": {
      "000001": "fixture inclusion reason"
    },
    "exclusion_reasons": {
      "000002": "fixture exclusion reason"
    }
  },
  "data_sources": [
    {
      "name": "fixture_nav",
      "identity": "local deterministic fixture"
    }
  ],
  "raw_inputs": [
    {
      "path": "fixtures/raw_nav.csv",
      "checksum": "sha256:raw"
    }
  ],
  "fund_nav_basis": [
    {
      "fund_code": "000001",
      "nav_basis": "adjusted_nav"
    }
  ],
  "return_basis": {
    "basis": "adjusted_nav_research_candidate",
    "research_only": false,
    "degraded": false
  },
  "timing": {
    "signal_date": "2026-01-02",
    "visible_date": "2026-01-02",
    "valuation_date": "2026-01-01",
    "publication_date": "2026-01-02",
    "execution_date": "2026-01-03",
    "confirmation_date": "2026-01-04",
    "settlement_date": "2026-01-05"
  },
  "calendar": {
    "fund_rule_calendar_evidence": "fixture fund rule calendar",
    "qdii_calendar_evidence": "fixture QDII calendar"
  },
  "assumptions": {
    "fees": "fixture fee schedule",
    "slippage": "fixture slippage",
    "quota": "fixture quota rule",
    "suspension": "fixture suspension rule"
  },
  "ledger": {
    "path": "artifacts/ledger.csv",
    "checksum": "sha256:ledger"
  },
  "trades_orders": {
    "path": "artifacts/trades_orders.csv",
    "checksum": "sha256:trades"
  },
  "benchmark": {
    "benchmark_id": "fixture_benchmark",
    "cash_flow_attribution_basis": "time_weighted_fixture"
  },
  "metrics": {
    "path": "artifacts/metrics.json",
    "checksum": "sha256:metrics"
  },
  "logs": {
    "stdout": {
      "path": "artifacts/stdout.log",
      "checksum": "sha256:stdout"
    },
    "stderr": {
      "path": "artifacts/stderr.log",
      "checksum": "sha256:stderr"
    },
    "log": {
      "path": "artifacts/run.log",
      "checksum": "sha256:log"
    }
  },
  "gate_snapshot": {
    "eligibility_status": "BACKTEST_ELIGIBILITY_BLOCKED",
    "credibility_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "blockers": [
      "fixture_gate_blocked"
    ]
  },
  "permission_flags": {
    "factor_mining_allowed": false,
    "optimization_allowed": false,
    "shadow_allowed": false,
    "production_allowed": false
  }
}
```

Expected checker result for this shape is:

- `status=BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY`
- `production_grade_credible=false`
- `factor_mining_allowed=false`
- `optimization_allowed=false`
- `shadow_allowed=false`
- `production_allowed=false`

## Rejection Examples

The checker rejects these misuse patterns:

- `summary_metrics` or `metrics_summary` without audit artifacts: summary
  metrics alone are not credible.
- Missing `ledger.path`, `ledger.checksum`, or raw input checksums: artifacts
  must be reconstructable and checksum-addressed.
- Unknown `fund_nav_basis[].nav_basis`: only `unit_nav`, `acc_nav`, and
  `adjusted_nav` are recognized.
- Missing timing dates: all timing fields in `timing` are required to preserve
  signal, visibility, NAV, execution, confirmation, and settlement separation.
- `gate_snapshot` not blocked: `eligibility_status` must be
  `BACKTEST_ELIGIBILITY_BLOCKED`, `credibility_status` must be
  `BACKTEST_CREDIBILITY_BLOCKED`, and `blockers` must be non-empty.
- Any permission flag set to `true`: factor mining, optimization, shadow, and
  production permissions must all remain false.
- `research_only` or `degraded` return basis claiming production credibility:
  production-grade claims are not allowed by this contract checker.

## Non-Promotion Rule

The manifest schema, inline sample, and checker prove only artifact shape.
They do not prove that the data is real, that a backtest was run, that result
numbers are trustworthy, or that human review is complete.

Passing this checker does not unlock factor mining, optimization, shadow mode,
production, `buy_amount`, `daily_strategy`, API paths, production trading, or
any permission flag. It also does not authorize writes to `data/**`,
`results/**`, allowlists, production manifests, or pilot NAV CSV files.
