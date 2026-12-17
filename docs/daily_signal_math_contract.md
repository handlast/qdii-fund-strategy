# Daily Signal Math Contract

Last updated: 2026-07-07

This document is the authoritative contract for daily signal math definitions and boundaries.

## Layered Architecture Contract

The daily strategy path is separated into five layers:

- `factor input`: deterministic inputs used by the model, such as NAV-derived features and legacy daily factors. Factor inputs are not orders, not buy/sell advice, and not position sizing decisions.
- `signal`: the model score layer. `compute_score()` produces the daily `score` from eligible factor inputs. Daily DCA score polarity is high score = buy more, low score = buy less or pause.
- `sizing`: the amount-conversion layer. The lagged daily execution score is converted into daily amount fields such as `dynamic_model_amount`, `pause_dynamic_amount`, `primary_buy_amount`, and final `buy_amount`.
- `execution`: the trade-day layer. It uses the lagged `execution_score`, known execution-day constraints, and available order context to produce an executable daily DCA amount.
- `risk overlay`: constraints or guards that may cap, pause, or otherwise restrict execution. Risk overlays must not silently reverse score polarity or make research-only sidecars affect production sizing.

## Daily DCA Score Definitions

- `score`: daily DCA model score. Higher `score` means buy more; lower `score` means buy less or pause.
- `execution_score`: lagged daily DCA execution score used on the execution day. Higher `execution_score` means buy more. It preserves the daily DCA polarity after signal-to-execution lagging.
- `dynamic_model_amount`: model-derived daily amount produced from the daily DCA sizing path before later pause, primary-buy, and final-order constraints are applied.
- `pause_dynamic_amount`: daily amount after pause logic has been applied to the dynamic model amount.
- `primary_buy_amount`: primary daily buy amount selected for the fund/order path before final presentation or order-output constraints.
- `buy_amount`: final daily DCA buy amount exposed by the daily strategy output. It is the production-facing amount field and must only be affected by approved daily strategy inputs, sizing, execution, and risk overlay rules.

## T-Trading Score Definitions

`generate_t_signal` currently uses the opposite trading polarity from daily DCA:

- Low T score means buy or add.
- High T score means sell or reduce.

This conflicts with the daily `execution_score` polarity, where high score means buy more. Therefore daily `execution_score` must not be passed directly into T-trading logic. Any T integration must use separately named T scores and explicitly documented polarity.

T-trading adapters must use names such as `t_score` or `t_heat_score`. Daily DCA `execution_score` must not be accepted as a T score without an explicit research-only transform that documents timing, polarity, and non-production scope.

## T-Trading Backtest Timing Contract

- T backtests must separate `signal_date` and `execution_date`.
- A signal generated for date `t` may only use information visible before `t`, including NAV history strictly earlier than `signal_date` for fallback NAV-derived T scores.
- A T signal must execute on the next available NAV date for that fund. It must not use the `signal_date` NAV as both signal input and fill price.
- `execution_date` NAV may be used only for execution price, portfolio marking, and trade records on that execution day.
- External `t_scores` are keyed by `signal_date`; the backtest engine is responsible for carrying actionable signals forward to the next NAV execution date.
- If a `signal_date` has no later NAV date in the requested range, the signal remains unexecuted and must not be converted into a same-day fill.
- T backtests must record active execution assumptions in diagnostics or summary output, including next-NAV execution, buy cost bps, redeem cost bps, whether short-redemption penalties are enabled, subscribe/redeem lag days, `settlement_lag_basis`, `settlement_roll_rule`, settlement calendar / holiday fixture status, whether redeem constraints are enabled, whether purchase restrictions are enabled, and whether minimum redeem constraints are enabled.
- When enabled, T backtests model short-redemption fees from FIFO buy lots. Lots held for fewer than the configured short-redemption days use the configured short-redemption cost bps; older lots use ordinary `redeem_cost_bps`.
- `fee_schedule` is an optional T-trading execution fee table. `None` preserves the legacy scalar fee behavior exactly.
- Subscribe fee schedule rows match by `fund_code`, `side="subscribe"`, execution date, and gross subscription amount. Amount tiers use `[amount_min, amount_max)`. `effective_from <= execution_date < effective_to`; an empty `effective_to` means no upper date bound. If no row matches, subscribe fees fall back to `cost_bps`.
- Redeem fee schedule rows match by `fund_code`, `side="redeem"`, execution date, and FIFO lot `holding_days`. Holding-day tiers use `[holding_days_min, holding_days_max)`. `effective_from <= execution_date < effective_to`; an empty `effective_to` means no upper date bound. If no row matches, redeem fees fall back to the existing short-redemption rule first, then `redeem_cost_bps`.
- The 7-day boundary remains the existing definition: only `holding_days < short_redemption_days` is short redemption. A lot held exactly 7 days is not short redemption when `short_redemption_days=7`.
- Schedule row cost is `gross_slice_amount * fee_bps / 10000 + fixed_fee`; `fixed_fee` is zero when empty.
- T-trading confirmation / settlement lag is a research/backtest-only execution assumption.
- `subscribe_confirm_lag_days` controls the subscription confirmation delay. Before confirmation, bought shares stay pending and must not enter `positions` or FIFO `lots`.
- `redeem_settlement_lag_days` controls the redemption cash settlement delay. Before settlement, redeemed cash stays pending and must not enter available `cash`.
- `settlement_lag_basis` supports `calendar_days` and `business_days`; omitting it preserves the default `calendar_days` behavior.
- `calendar_days` preserves the prior natural-day behavior exactly: `trade_date + lag_days`, with no business-day or holiday rolling.
- `business_days` is a research/backtest fixture capability only. It counts from the day after the execution date, skips Saturday/Sunday, and skips dates supplied in `settlement_holidays`.
- `settlement_holidays` is a fixture list/set/tuple of date-like values for the business-day resolver. It is not a purchase suspension, redeem suspension, NAV calendar, QDII fund-company calendar, sales-channel calendar, or production settlement rule source.
- `settlement_roll_rule` currently supports only `following` for diagnostics and future extension.
- `fund_rule_calendar` is an optional fixture-level QDII/fund rule input for the resolver. Rule rows may match on `fund_code`, `side`, `trade_date`, `lag_days`, `lag_basis`, `settlement_holidays`, and `roll_rule`, and may return `confirm_date` / `confirmation_date` for subscribe or `settlement_date` for redeem. Missing rules fall back to the existing `calendar_days` / `business_days` logic.
- `lag_days <= 0` always resolves to `trade_date`, even when `fund_rule_calendar` is present. Fixture rules must not override immediate-confirm / immediate-settlement semantics.
- QDII fixture rules are research/backtest-only. They are not real fund-company calendars, combined China+overseas holiday calendars, sales-channel rules, quota rules, production trading approval, or NAV publication guarantees.
- `total_value` includes available cash, confirmed position market value, and pending redemption receivable. Available cash does not include pending redemption receivable.
- Portfolio position market value uses confirmed shares only; pending subscription shares must not contribute to position market value before confirmation.
- Short-redemption holding days start from the subscribe confirmation date, not the trade date when confirmation is delayed.
- The current lag model is not a real China/overseas trading-day calendar, complete holiday-roll convention, or QDII fund-company settlement-rule calendar.
- When a fund/date is marked redeem-suspended, T sell signals for that execution date must be skipped and diagnostics must record the skipped reason. This remains a backtest execution constraint, not production trading approval.
- When a fund/date is marked purchase-suspended, T buy signals for that execution date must be skipped and diagnostics must record `purchase_suspended`; sell signals are not blocked by purchase suspension. This remains a research/backtest execution constraint, not production trading approval.
- When configured, `min_redeem_amount` and `min_redeem_shares` block T sell execution below the configured threshold and diagnostics must record `below_min_redeem_amount` or `below_min_redeem_shares`. These are research/backtest execution constraints, not production trading approval.

## Portfolio Validation MVP Contract

`scripts/check_portfolio_baseline.py --check` is a deterministic research/backtest accounting fixture validator. It is not a production data path, not a real-data fetch, not a shadow-mode hook, and not a full T-trading engine replay.

- The checker validates `tests/fixtures/portfolio_validation` only. It must check the legacy root fixture and each direct scenario subdirectory fixture.
- `production_allowed` must be `false`.
- `return_basis` and `nav_basis_used` are credibility markers. Current accepted marker is `unit_nav_unadjusted_research_only`; it must not be relabeled as `adjusted_nav` or production-grade return evidence.
- QDII NAV publication lag and NAV basis remain bounded by fixture evidence. A unit-NAV-only fixture must stay marked `unit_nav_unadjusted_research_only`; the presence of a QDII/fund rule calendar does not make returns adjusted, accumulated, or production-grade.
- Execution price / trade shares continue to use unit NAV. Return-metric NAV basis is a separate marker and must not change execution share math.
- `cash` means available settled cash only.
- `confirmed_position_value` means confirmed shares multiplied by the selected fixture NAV basis. Pending subscription shares must not enter this value or `n_positions` before `confirm_date`.
- `pending_subscription_amount` records unconfirmed subscription principal after execution cash has been deducted. It does not enter `total_value`.
- `pending_redemption_receivable` records unsettled net redemption proceeds. It enters `total_value` but not available `cash` before `settlement_date`.
- `total_value = cash + confirmed_position_value + pending_redemption_receivable`.
- `daily_return = total_value / previous_total_value - 1`; the first previous value is `initial_cash`.
- `fees` is total daily fixture fee. `subscribe_fee`, `redeem_fee`, and `short_redemption_fee` are explicit fixture attribution fields when `fee_type` is present. Legacy fixtures without attribution fields remain compatible.
- `n_trades` counts actual execution rows in `trades.csv` for that date.
- `settlement_lag_basis`, `confirm_date`, and `settlement_date` in portfolio validation fixtures are expected-ledger assumptions. The checker does not resolve real QDII business calendars or fund-company settlement rules.
- Passing the portfolio validation fixtures does not prove real QDII accounting, complete adjusted/accumulated NAV coverage, production return accuracy, or live execution readiness.

## NAV Basis Coverage Contract

NAV basis metadata is a research/backtest-only credibility contract. It describes what local NAV columns can support; it does not create production-grade returns.

- Execution price and trade-share math continue to use unit NAV through `unit_nav` or legacy `nav`.
- Return credibility is constrained by `nav_basis_used`, `return_basis`, `return_basis_candidate`, `research_only`, `production_allowed`, `degraded`, and `degraded_reason` metadata.
- Return-style research may use `adjusted_nav` first when complete and positive, then complete positive `acc_nav`, then unit NAV / legacy `nav`.
- `adjusted_nav_research_candidate` is only allowed when complete positive `adjusted_nav` exists.
- Current local data has no approved production `adjusted_nav` source.
- `acc_nav_research_only` is allowed when `acc_nav` is complete and positive but `adjusted_nav` is missing or unusable. `acc_nav` is not `adjusted_nav`.
- `unit_nav_unadjusted_research_only` is required when only unit NAV / legacy `nav` is usable. It is degraded and must not be relabeled as adjusted return evidence.
- `production_allowed` remains `false` for the current manifest and QDII research path. Missing `adjusted_nav` means no production-grade return claim.
- QDII real dividends, splits, FX conversion, cross-market NAV publication lag, combined China/overseas holidays, fund-company calendars, and sales-channel rules remain unresolved.
- `scripts/check_nav_basis_coverage.py` is a read-only coverage inventory checker. It may read the NAV manifest, local NAV CSV files, optional universe metadata, and optional fund names, then print table/CSV/JSON to stdout.
- The coverage checker must not perform real backfill, fetch network data, create directories, or write `data/**` or `results/**`. Machine-readable output must stay on stdout.
- Coverage inventory rows keep the research boundary explicit: `research_only=true` and `production_allowed=false`, including complete positive `adjusted_nav` candidates.
- Universe-only, manifest-only, file-only, and both-present cases are reconciliation evidence only. Missing local NAV files are degraded with `missing_nav_file`.
- Unit-only NAV remains `unit_nav_unadjusted_research_only` and degraded. Complete positive `acc_nav` remains `acc_nav_research_only`; it does not become `adjusted_nav` or production-grade return evidence.
- Detailed credibility blockers are remediation taxonomy, not permission. They do not change allowed flags; factor mining, optimization, shadow mode, and production remain false while the gate is blocked.
- `acc_nav_research_basis_only` must not be treated as `adjusted_nav`. `unit_only_in_universe_remediation_queue` and `unit_only_out_of_universe_legacy_observed` are buckets only; unit NAV remains degraded research-only.
- `frozen_universe_missing_nav_policy` means missing NAV is explicitly guarded by policy. It does not allow missing frozen-universe NAV rows to pass silently.
- Unresolved QDII market-contract issues, including FX basis, dividends, splits, cross-market NAV publication lag, China+overseas calendars, fund-company settlement rules, and sales-channel rules, stay in documentation notes rather than gate blockers to avoid mixing local NAV gaps with production market-contract gaps.

## Adjusted NAV Source Feasibility Contract

This contract records the current read-only adjusted-NAV source feasibility audit. It does not change code, tests, policy CSV, local data, results, taxonomy output, backfill behavior, or production permissions.

- Current local state has no trusted or approved `adjusted_nav` source.
- `data/historical/nav` has 1980 CSV files; 0 files contain an `adjusted_nav` field.
- Gate output must remain blocked with `status=BACKTEST_CREDIBILITY_BLOCKED` and `adjusted_nav_complete_count=0`.
- Gate allowed flags must remain `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, and `production_allowed=false`.
- Coverage output must have `adjusted_nav_complete_codes=[]`.
- `acc_nav_complete_count=3`: `012922` 易方达全球成长精选混合(QDII)人民币C is in universe and `acc_nav_research_only`; `017641` 摩根标普500指数(QDII)人民币A is an out-of-universe candidate and `acc_nav_research_only`; `021842` 国富全球科技互联混合(QDII)人民币C is in universe and `acc_nav_research_only`.
- The manifest three-row state is `has_acc_nav=true`, `has_adjusted_nav=false`, `return_basis=acc_nav_research_only`, `production_allowed=false`, and `degraded_reason=missing_adjusted_nav`.
- Allowlist `expected_nav_basis` distribution is `acc_nav=3`, `missing_nav_file=6`, and `adjusted_nav=0`.
- `acc_nav` is not `adjusted_nav`. It may be used only as a research basis and must not support production-grade return evidence.
- `missing_adjusted_nav_source` cannot be cleared by docs-only work. The current effective detailed blockers are `no_approved_adjusted_nav_source` and `acc_nav_research_basis_only`.
- `adjusted_nav_source_candidate_unverified` and `adjusted_nav_source_contract_missing` are future taxonomy names only. They must not be emitted in the current local state because there is no local adjusted-NAV source candidate evidence.
- Eliminating the adjusted-NAV blocker requires provider/source name, field definition, adjustment convention, dividend/split/FX treatment, publication-time lag, schema, sample files, complete positive validation, source contract documentation, and tests.
- Remediation order is fixed: define the adjusted NAV source contract; obtain sample files and schema; run read-only coverage proof; only then consider gate taxonomy expansion to source-candidate-unverified / contract-missing; only after that consider backfill or production gate unlock.
- Until those steps are completed and explicitly approved, factor mining, optimization, shadow mode, and production remain prohibited.
- `docs/adjusted_nav_source_contract.md` is the current docs-only source contract decision note.
- `acc_nav` remains separate from `adjusted_nav`; accumulated NAV evidence cannot clear `missing_adjusted_nav_source`.
- The adjusted NAV source taxonomy names are a future vocabulary only. They do not change `factor_mining_allowed=false`, `optimization_allowed=false`, `shadow_allowed=false`, or `production_allowed=false`.

## Unit-Only Degraded NAV Stratification Contract

This contract records the read-only stratification audit performed at HEAD `550898d` (`Document frozen-universe missing NAV triage`). It is remediation planning evidence only.

- The gate status remains `BACKTEST_CREDIBILITY_BLOCKED`; factor mining, optimization, shadow mode, and production allowed flags remain false.
- `unit_only_degraded_nav` totals 1977 rows: 127 in-universe remediation queue rows and 1850 out-of-universe legacy observed rows.
- All 1977 rows are legacy `nav` column rows caused by `legacy_nav_column_unit_nav_unadjusted`; there is no mixed partial `acc_nav` or partial `adjusted_nav` secondary reason in this bucket.
- Unit-only NAV remains degraded research-only and is not a production-grade return basis.
- `acc_nav` is still not `adjusted_nav`; a future accumulated-NAV candidate can improve research basis only after explicit policy approval.
- The 127 in-universe unit-only rows are the blocker main remediation queue.
- The 1850 out-of-universe legacy observed rows are not used to close the blocker.
- Out-of-universe stratification is 35 explicit QDII future `acc_nav` candidates, 10 overseas/global/Hang Seng keyword future candidates, 4 Hong Kong Stock Connect observe-or-exclude candidates, and 1801 obvious non-QDII legacy observed / exclude rows.
- The 35 explicit QDII plus 10 overseas keyword rows are only a future `acc_nav` candidate queue. They are not dry-run approved and do not change `docs/qdii_nav_backfill_allowlist.csv`.
- The 4 Hong Kong Stock Connect rows require manual confirmation of universe identity before promotion, exclusion, or backfill policy work.
- The 1801 obvious non-QDII rows must not enter factor mining, optimization, shadow mode, or production.
- Remediation order is fixed for the next planning pass: first the 127 in-universe unit-only rows, then the 35 explicit QDII plus 10 overseas keyword future candidates, then the 4 Hong Kong Stock Connect manual confirmations, while the 1801 obvious non-QDII rows remain legacy observed / exclude queue.

## Acc NAV Backfill Guard / Allowlist MVP

`scripts/check_acc_nav_backfill_guard.py` is a read-only guard for future accumulated-NAV backfill dry-run eligibility. It is not a real backfill, not a network job, not production return validation, and not a writer for `data/**` or `results/**`.

- The frozen QDII universe for this MVP is the current local `data/historical/funds_universe.csv` universe. Keyword, strict keyword, and broad 港股/恒生/互联 matches are observation/candidate evidence only and must not automatically enter the approved universe.
- `docs/qdii_nav_backfill_allowlist.csv` is the machine-readable allowlist policy. Only rows explicitly marked `approved_acc_nav_pilot` and `approved_for_backfill_dry_run=true` may be requested for future dry-run evaluation.
- Current approved dry-run pilots are `012922` and `021842`. They are complete positive `acc_nav` within the frozen universe, but this remains `acc_nav_research_only`, not adjusted NAV and not production-grade return evidence.
- `017641` is an out-of-universe observed candidate with complete positive `acc_nav`. It must stay marked candidate / `out_of_universe_candidate` unless a future explicit universe decision promotes it.
- `026207`, `026247`, `026292`, `026439`, `026647`, and `026704` are frozen-universe missing-NAV blockers. The guard must list them as `missing_nav_file`; they must not pass silently.
- `approved_for_production` must remain `false` for every policy row, and coverage `production_allowed=true` is a guard failure.
- Current local coverage still has no complete positive `adjusted_nav` production source. If `adjusted_nav` complete coverage is zero, any production-grade claim must fail.
- Unit-only or legacy `nav` coverage must not be relabeled as `acc_nav`, `adjusted_nav`, or production-grade return evidence.
- The guard prints summaries to stdout, does not provide `--write`, does not run `scripts/backfill_acc_nav.py`, does not fetch network data, and does not write `data/**` or `results/**`.
- `scripts/backfill_acc_nav.py` must run the same allowlist policy preflight before any fetch/write path. Fetch/write requires explicit `--codes`; there is no implicit default fetch list.
- `scripts/backfill_acc_nav.py --policy-only` is a no-network / no-write preflight. Without `--codes` it prints the overall policy summary; with `--codes` it validates only the requested codes.
- `--write` remains explicit opt-in and still requires allowlist approval first. `012922` and `021842` are dry-run approved pilots only; `017641` is a candidate and must not enter the fetch path.

## Backtest Credibility Gate MVP

`scripts/check_backtest_credibility.py` is a read-only credibility gate for current local backtest return evidence. It answers whether the current inputs are eligible to be trusted; it does not approve production.

- The gate reuses NAV basis coverage rows and the accumulated-NAV allowlist guard instead of creating a separate NAV classification rule set.
- It must not fetch network data, invoke backfill, create directories, write `data/**` or `results/**`, or enter factor mining, shadow mode, optimization, production trading, `api/**`, `core/trading/**`, `daily_strategy`, or DCA sizing paths.
- Summary output is stdout only, in table or JSON format.
- The summary reports total codes, universe codes, missing NAV files, complete positive adjusted NAV count, complete positive acc NAV count, unit-only degraded count, `production_allowed` count, `research_only` count, QDII missing NAV codes, approved acc-NAV pilot codes, out-of-universe candidate codes, blockers, and final status.
- A `production_allowed=true` row is an immediate blocker and the status must be `BACKTEST_CREDIBILITY_BLOCKED`.
- If complete positive `adjusted_nav` coverage is zero, the gate must include `missing_adjusted_nav_source` as a blocker.
- `detailed_blockers` are remediation taxonomy only. They do not grant permission, do not relax the legacy blockers, and do not change the allowed flags; `factor_mining_allowed`, `optimization_allowed`, `shadow_allowed`, and `production_allowed` remain false in the current blocked state.
- Unit-only / legacy NAV rows remain degraded blockers for trustworthy return evidence. Frozen-universe rows without local NAV files are QDII universe blockers.
- Complete positive `acc_nav` can count as research-only accumulated-NAV coverage, but missing `adjusted_nav` still blocks production-grade trust.
- If all available data is research-only and no blockers remain, status may be `RESEARCH_ONLY`; there is no production-pass status in this MVP.
- A passing accounting fixture or engine test can prove cash/position/fee/settlement math under declared assumptions, but it must not be treated as production-grade return evidence while NAV basis and market-data blockers remain open.

## `resonance_score`

- `resonance_score` is a legacy factor input.
- It comes from `daily_factors.resonance_score`.
- It may enter `compute_score()`.
- It may affect the path `score -> execution_score -> buy_amount`.
- When missing in the daily strategy path, it is neutralized to `50`.
- It is not a new TFR observation layer.

## Research-Only And Sidecar Boundaries

The following are research-only or sidecar context unless a future explicit approval changes the contract:

- TFR must not affect `buy_amount`.
- A-share market state must not affect `buy_amount`.
- GP/GA results must not affect `buy_amount`.
- TFR, A-share market state, and GP/GA must not enter `daily_strategy`, shadow mode, or production trading before approval.

### Research-Only DCA-To-T Bridge

An offline research bridge may test whether lagged daily DCA execution scores can be transformed into T-trading scores before calling `run_t_trading(..., t_scores=...)`.

- Source name: `dca_execution_score`; this is the already-lagged daily DCA execution score. Its polarity is high score = buy more.
- Output name: `research_t_score`; this is a research-only T score. Its polarity is low score = buy/add and high score = sell/reduce.
- Transform rule: `research_t_score = 100 - dca_execution_score`.
- Timing boundary: the bridge may only consume already-lagged DCA execution scores. It must not compute same-day T scores from current-day NAV, same-day unknown market data, or any other future-information input.
- Production boundary: `research_t_score` must not be written into production daily outputs, must not affect `buy_amount`, and must not enter `daily_strategy`, shadow mode, production trading, or order sizing without a future explicit approval.
- Direct wiring ban: `dca_execution_score` must not be passed directly as `t_score`; the explicit transform and separate research naming are required.
- Diagnostic boundary: the bridge may write research-only diagnostics under `results/research/dca_t_bridge_diagnostics/`, including `research_t_score` distribution, default T trigger coverage (`buy=35`, `sell=65` unless overridden in the research script), NAV/score date coverage, and a no-trade cause label. These diagnostics are plumbing and trigger-coverage evidence only; they are not a return conclusion and do not approve production wiring.
- Threshold-grid boundary: the bridge may run an offline threshold grid that varies T buy/sell thresholds only for coverage and backtest diagnostics. Grid outputs must not be described as recommended thresholds, production settings, or shadow-mode candidates without a future explicit approval.
- Scale-sanity boundary: the bridge may run an offline cash / base-buy-amount / cost-bps grid to test whether tiny DCA-to-T returns are explained by position scale, transaction costs, or min-buy / max-position constraints. Scale-sanity outputs are research diagnostics only and must not be written into production daily outputs, recommended thresholds, production settings, shadow mode, or order sizing without a future explicit approval.
- Pre-fix DCA-to-T bridge, threshold-grid, and scale-sanity returns produced before T signal/execution date separation are not execution-realistic and must be rerun before being used as return evidence.

### Retired Research-Only Laya-To-T Bridge

Historical status: retired on 2026-12-02. The scripts and results remain for
reproduction only; do not run them for new research or connect them to any
current decision path. `scripts/research_laya_t_bridge.py` consumed the
research-only JSON emitted by `scripts/research_laya.py t-signals`. It was a
decision and execution bridge, not a production signal source.

- Input action names are `buy`, `sell`, and `hold`; the bridge preserves
  `fund_code` and `date` so one file can contain multiple funds.
- High uncertainty, a truncated Laya response, or a missing probability payload
  fails closed to `hold`.
- Score polarity is explicit: Laya `buy` maps to T score `0`, `sell` to `100`,
  and `hold` to `50`. Low T score buys; high T score sells.
- `--base-buy-pct X` is the per-fund one-time base position: a first buy uses
  `initial_cash * X`, and later buy signals are held instead of adding.
- `--sell-pct N` sells `N` of the currently held position on each accepted
  sell signal.
- `--action-source filtered` was the default Laya-confirmed mode;
  `--action-source baseline` runs the original T actions under the same sizing
  and execution contract for comparison.
- `--nav-dir` can load the frozen `unit_nav.csv` inputs from a research run;
  rows are restricted to the requested start/end period before aggregation.
- The bridge passes `base_position_only=true` to the T engine. Existing
  stop-loss and take-profit checks still override the Laya action.
- Signal information is keyed by `signal_date`; execution remains on the next
  available unit-NAV date. No same-day signal-to-fill shortcut is allowed.
- The output records `research_only=true`, `production_allowed=false`, and
  `gate_unlock=false`.
- The CLI refuses to write under repository `data/` or `results/`.
- An industry-to-fund crosswalk is not inferred by this bridge. Any fund/industry
  routing must be supplied explicitly upstream and reviewed before use.

The historical two-step reproduction command is:

```powershell
D:\Python\Python312\python.exe -X utf8 scripts\research_laya.py t-signals --input signals.csv --output laya-t.json
D:\Python\Python312\python.exe -X utf8 scripts\research_laya_t_bridge.py --laya-report laya-t.json --fund-code 000001 --base-buy-pct 0.20 --sell-pct 0.30 --output D:\tmp\laya-t-plan.json
```

## T-Trading Integration Preconditions

Before any T-trading integration touches daily strategy wiring, all of the following must be true:

- Naming isolation is explicit: use names such as `dca_execution_score` for daily DCA and `t_heat_score` or `t_entry_score` for T-trading.
- Score polarity is explicit for every T score and every DCA score.
- Signal day, execution day, and NAV visibility are explicitly documented.
- T-trading has independent sizing, execution, and risk overlay definitions.
- Research-only backtests and tests pass before any integration into daily strategy, shadow mode, or production trading.
