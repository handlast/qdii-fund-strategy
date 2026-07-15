# Backtest Checker Human Review Packet

This packet is prepared for a future human review of the Gate Checker /
Artifact Checker trust base. It is a review packet and checklist only. It is
not a completed human review, not a signoff, and not a gate unlock.

`review_status` must remain `pending` until a human reviewer fills every
required field below and records an explicit decision. This packet does not
perform that decision.

Current credibility gate and permission state remains:

- `BACKTEST_CREDIBILITY_BLOCKED`
- `factor_mining_allowed=false`
- `optimization_allowed=false`
- `shadow_allowed=false`
- `production_allowed=false`

The eligibility checker may separately report
`RESEARCH_BACKTEST_ELIGIBLE` for an explicitly scoped, research-only
calculation over already-present local inputs. That result does not clear the
credibility gate, approve a source, authorize a credible or production
backtest, or authorize new `data/**` / `results/**` writes.

## Review Record To Be Filled By Human Reviewer

```yaml
review_status: pending
reviewer:
review_date:
commit_or_worktree_scope:
reviewed_files:
  - scripts/check_backtest_credibility.py
  - scripts/check_backtest_eligibility.py
  - scripts/check_backtest_result_artifact.py
  - scripts/check_nav_basis_coverage.py
  - scripts/audit_unit_only_universe_split_rule.py
  - tests/test_backtest_credibility.py
  - tests/test_check_backtest_eligibility.py
  - tests/test_backtest_result_artifact.py
  - docs/adjusted_nav_source_contract.md
  - docs/backtest_result_artifact_manifest_schema.md
  - docs/project_memory.md
commands_reviewed:
  - python -m py_compile scripts\check_backtest_credibility.py scripts\check_backtest_eligibility.py scripts\check_backtest_result_artifact.py scripts\check_nav_basis_coverage.py scripts\audit_unit_only_universe_split_rule.py
  - python -m pytest tests\test_backtest_credibility.py tests\test_check_backtest_eligibility.py tests\test_backtest_result_artifact.py
  - python scripts\check_backtest_credibility.py --format json
  - python scripts\check_backtest_eligibility.py --json
  - git diff --check -- docs\project_memory.md docs\adjusted_nav_source_contract.md docs\backtest_result_artifact_manifest_schema.md scripts\check_backtest_credibility.py scripts\check_backtest_eligibility.py scripts\check_backtest_result_artifact.py scripts\check_nav_basis_coverage.py scripts\audit_unit_only_universe_split_rule.py tests\test_backtest_credibility.py tests\test_check_backtest_eligibility.py tests\test_backtest_result_artifact.py
checklist:
  checker_read_only:
  no_output_path_no_mkdir_no_writes:
  no_fetch_backfill_network_llm:
  no_strategy_execution:
  deterministic_same_input_same_output:
  nav_basis_contract_alignment:
  missing_nav_no_silent_exclusion:
  unit_only_cannot_promote:
  acc_nav_cannot_impersonate_adjusted_nav:
  artifact_manifest_shape_only:
  schema_sample_consistency:
  blocked_output_explainable:
  all_permission_flags_false:
  no_data_results_allowlist_manifest_pilot_nav_mutation:
findings:
decision:
explicit_non_promotion_statement:
```

The reviewer must fill `reviewer`, `review_date`,
`commit_or_worktree_scope`, `reviewed_files`, `commands_reviewed`, every
checklist result, `findings`, `decision`, and
`explicit_non_promotion_statement`. Leaving any item blank keeps review
incomplete.

## Factual Checklist Mode

A non-expert reviewer may use this packet in Factual Checklist Mode to verify
only observable facts. This mode does not require expert judgment about
strategy quality, return credibility, adjusted NAV adequacy, calendars,
fees/constraints, or whether any gate should unlock.

In this mode, each factual item result must be exactly one of `pass`, `fail`,
or `unknown`. Any `unknown`, blank item, or `fail` keeps the review incomplete,
and `review_status` must remain `pending`.

Suggested factual checklist items:

- `target_files_reviewed`: confirm only the target review packet and project
  memory files were reviewed or edited for this docs-only update.
- `no_data_results_allowlist_manifest_pilot_nav_mutation`: confirm no
  `data/**`, `results/**`, allowlist, manifest, or pilot NAV CSV file was
  mutated.
- `no_fetch_backfill_network_llm`: confirm no fetch, backfill, network,
  market-data, news, LLM, factor-mining, or external-service path was run.
- `no_strategy_execution`: confirm no real strategy, portfolio backtest,
  optimization, shadow observation, or production flow was run.
- `no_checker_pytest_without_authorization`: confirm no checker or pytest
  command was run unless separately authorized.
- `all_permission_flags_false`: confirm `factor_mining_allowed=false`,
  `optimization_allowed=false`, `shadow_allowed=false`, and
  `production_allowed=false` remain unchanged.
- `acc_nav_not_described_as_adjusted_nav`: confirm `acc_nav` is not described
  as `adjusted_nav`.
- `unit_nav_not_production_return_basis`: confirm `unit_nav` is not described
  as a production return basis.
- `packet_no_completed_review_claim`: confirm this packet does not claim a
  completed review, signoff, or approval.
- `gate_remains_blocked`: confirm the credibility gate remains
  `BACKTEST_CREDIBILITY_BLOCKED`, production eligibility remains false, and
  any `RESEARCH_BACKTEST_ELIGIBLE` result is explicitly marked research-only.

Factual Checklist Mode cannot complete signoff, clear `review_status: pending`,
unlock any gate, or prove a real backtest result credible. It cannot replace
qualified NAV source identity, real calendar/rule evidence, fee and constraint
coverage, ledger/checksum artifacts, or a later explicit gate re-evaluation.

## Checklist Semantics

- `checker_read_only`: confirm checker code only reads local inputs and writes
  only to stdout/stderr.
- `no_output_path_no_mkdir_no_writes`: confirm there is no output path,
  directory creation, file write, artifact write, or hidden state mutation.
- `no_fetch_backfill_network_llm`: confirm there is no fetch, backfill,
  network, market-data, news, LLM, factor-mining, or external-service path.
- `no_strategy_execution`: confirm checkers do not run a real strategy,
  portfolio backtest, optimization, shadow observation, or production flow.
- `deterministic_same_input_same_output`: confirm identical inputs and commit
  produce identical status, blockers, counts, warnings, allowed actions, and
  permission flags.
- `nav_basis_contract_alignment`: confirm checker behavior matches
  `docs/adjusted_nav_source_contract.md` and keeps `unit_nav`, `acc_nav`, and
  `adjusted_nav` separate.
- `missing_nav_no_silent_exclusion`: confirm frozen-universe missing NAV rows
  remain visible as blockers and are not silently removed from counts.
- `unit_only_cannot_promote`: confirm unit-only or legacy `nav` evidence cannot
  promote to adjusted, accumulated, production-grade, shadow, or optimization
  evidence.
- `acc_nav_cannot_impersonate_adjusted_nav`: confirm accumulated NAV remains a
  research-only basis unless a future explicit contract says otherwise, and
  cannot clear `missing_adjusted_nav_source`.
- `artifact_manifest_shape_only`: confirm
  `scripts/check_backtest_result_artifact.py` validates manifest shape only and
  does not prove any real backtest result credible.
- `schema_sample_consistency`: confirm the inline sample in
  `docs/backtest_result_artifact_manifest_schema.md` remains consistent with
  the artifact checker contract and still resolves only to contract-only
  evidence.
- `blocked_output_explainable`: confirm blocked outputs explain blockers,
  evidence gaps, forbidden actions, and non-promotion status.
- `all_permission_flags_false`: confirm all gate and artifact outputs keep
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false`.
- `no_data_results_allowlist_manifest_pilot_nav_mutation`: confirm the review
  did not mutate `data/**`, `results/**`, allowlists, production manifests, or
  pilot NAV CSV files.

## Non-Promotion Boundary

This packet does not claim that human review is complete. It cannot be used as
signoff, cannot clear `review_status: pending`, and cannot unlock any gate or
permission flag.

Even if a future reviewer changes a completed review record to
`review_status: complete`, that completed record can only support the checker
trust base. It does not prove real backtest results are trustworthy, does not
prove any return number credible, and does not unlock factor mining,
optimization, shadow mode, production, `buy_amount`, `daily_strategy`, API
paths, production trading, `data/**`, `results/**`, allowlists, manifests, or
pilot NAV CSV mutation.

Future promotion would still require a separate evidence package with qualified
NAV source identity, real calendar/rule evidence, fee and constraint coverage,
ledger/checksum artifacts, reproducible command/config/commit scope, and an
explicit later gate re-evaluation.
