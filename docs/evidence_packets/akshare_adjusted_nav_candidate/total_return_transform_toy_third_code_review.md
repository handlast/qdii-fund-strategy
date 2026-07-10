# Total Return Transform Toy Third Code Review

## Review Status

**PASS_WITH_REQUIRED_CHANGES**

Reviewed commit `abc69e43aeb24b41daf7c41f639b1cdf26c7c53f` against
`746c9577e015a432c43fc7828e37fec70b80c56b`. This is a convergence review of
the synthetic, test-only fixture. It does not approve a source, transform,
adjusted NAV, real-data evidence collection, backtest, or Gate.

One reproducible illegal-input acceptance path remains, so the fixture has not
completed its contract-mechanism stage and real-source evidence work must not
start.

## Allowed Verification

- `python -m py_compile tests\\test_total_return_transform_toy.py`: passed.
- `python -m pytest tests\\test_total_return_transform_toy.py -q`: `48
  passed`, `43 subtests passed` in 0.24s. Pytest emitted one cache-write
  permission warning only.
- `git diff --check -- tests\\test_total_return_transform_toy.py`: passed.

The five negative loops remain at 250 cases each (1,250 total). The four
positive loops remain at 1,000 cases each (4,000 total).

## Required Change

| # | Location | Reproducible acceptance path | Minimal fixture-only revision |
| --- | --- | --- | --- |
| 1 | `tests/test_total_return_transform_toy.py:1203` through `:1208` | A no-valuation `SYNTH_DOMESTIC_HOLIDAY` or `SYNTH_OVERSEAS_HOLIDAY` returns a deferred outcome before checking `economic <= publication <= visible <= observation`. For example, construct `QDIIObservation("SYNTH_DOMESTIC_HOLIDAY", "SYNTH_QDII_SOURCE", synth_time(24), synth_time(12), synth_time(18), False, "SYNTH_QDII_RULE", None, synth_time(6))` and call `evaluate_qdii_observation(..., synth_time(48))`. It passes `publication <= visible`, then returns `QDIIOutcome(False, False, True, False)` at line 1208 despite every required timeline relation being invalid. This accepts an impossible QDII evidence record rather than rejecting it. | Require and target-test the common `economic <= publication <= visible <= observation` chain for both actual-valuation and no-valuation outcomes before the condition-specific return. Keep the no-index-point/defer behavior for a valid no-valuation holiday. |

This is a blocking QDII timing/evidence defect under the review scope. It is
not a request for a signature scheme, another trust layer, a global FX registry,
or a broader refactor.

## Seven-Item Recheck

| Item | Result | Review evidence |
| --- | --- | --- |
| 1. Trusted `VersionStore` | Closed. | `validate_strategy_consumer` requires an independently supplied `VersionStore` and recomputes the expected as-of product from it (`:1124`-`:1144`); it does not use product `audit_records` as its trust root. `test_consumer_rejects_self_consistent_product_outside_trusted_store` (`:2020`-`:2037`) rejects a fully internally consistent rogue store/product. No additional cryptographic or trust layer is required. |
| 2. Reinvestment time chain | Closed. | Dividend evidence requires entitlement through payment order (`:161`-`:170`). Cash reinvestment links the registered dividend and requires recognition through payment, allocation, and reinvestment (`:399`-`:445`); direct reinvestment forbids payment and requires recognition through allocation and reinvestment (`:447`-`:465`). Typed evidence binds the dividend version, amounts, times, currencies, FX, and path. The payment-before-recognition rejection is targeted at `:2039`-`:2056`. |
| 3. Unified timeline | Closed. | Baseline, journals, and points share `last_timeline_position` (`:843`-`:876`). Both journal and point positions require a positive ordinal and strict position increase (`:778`-`:789`, `:857`-`:876`); event evidence time must equal journal time (`:796`-`:798`). `test_unified_timeline_rejects_retroactive_events_and_ordinal_conflicts` (`:2058`-`:2090`) covers later-point/earlier-event, event/earlier-point, duplicate ordinal, and sequence contradiction. |
| 4. QDII | **Open: required change 1.** | Actual valuations enforce chronology and elapsed limit (`:1203`-`:1220`); stale observations compute and compare actual elapsed staleness, never create a point, and correctly permit the equality boundary with `<=` (`:1221`-`:1232`). However, no-valuation holiday states bypass that chronology check, as described above. |
| 5. Ledger-scoped FX uniqueness | Closed. | `LedgerState` owns consumed entry/component sets (`:503`-`:504`) and attaches each NAV, dividend, reinvestment, and conversion operation to them (`:540`, `:554`, `:470`-`:489`, `:733`). Any `fx_overlay_rate` is rejected (`:533`). `test_ledger_owns_fx_deduplication_across_journal_instances` (`:2138`-`:2157`) proves a new journal cannot bypass either ledger boundary. Scope is correctly one ledger, not a project-wide registry. |
| 6. Typed payment/reinvestment evidence | Closed. | `PaymentEvidence` and `DirectReinvestmentEvidence` validate source/version/snapshot, dividend link, amount, time, currency, FX, event identity, and path (`:209`-`:232`, `:249`-`:288`). State registration and consumption require those concrete evidence objects (`:574`-`:672`). Targeted tests reject unrelated payment, wrong dividend version, currency/FX mismatch, and arbitrary rule text (`:2159`-`:2191`). |
| 7. Evidenced `LedgerJournal` | Closed. | Journals require `EventVersionEvidence` whose kind, time, and identity match (`:778`-`:798`); permitted U/C/R delta shapes are limited by event kind (`:799`-`:816`). Raw journals are rejected and an evidenced event produces no point before actual NAV in `test_ledger_journal_requires_event_evidence_and_kind_specific_deltas` (`:2193`-`:2228`). |

## Regression Recheck

The existing wealth-conservation and boundary controls remain exercised:

- U/P/C/R wealth, cash/direct dividend reinvestment, split/conversion, T0-T4
  version selection, and performance/strategy-series separation pass.
- Execution accepts only `unit_nav`; `total_return_index` rejects as a price
  (`:1159`-`:1161`). `acc_nav` cannot infer or overwrite the ledger (`:1257`-`:1259`).
- The new targeted tests use `assertRaisesRegex` with the intended time, FX,
  evidence, journal, and QDII error text. The sole open no-valuation holiday
  path has no targeted rejection because it is presently accepted.

## Next Action And Boundary

Do not enter real-source evidence, fetch data, run a real transform, approve
adjusted NAV, backtest, or re-evaluate a Gate. The only permitted next action
is the minimal synthetic-fixture fix and targeted negative tests for required
change 1, followed by the same limited verification and another independent
code review. A real-source evidence packet may be designed only after a
`PASS`, and that later design would still not authorize data collection.
