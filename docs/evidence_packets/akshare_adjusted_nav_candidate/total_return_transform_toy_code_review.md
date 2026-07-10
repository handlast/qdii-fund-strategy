# Total Return Transform Toy Code Review

## Review Status

**PASS_WITH_REQUIRED_CHANGES**

This is an independent static review of
`tests/test_total_return_transform_toy.py` against
`total_return_transform_proof_contract.md`. It reviews only the synthetic,
test-only reference model. It does not modify or approve the fixture, a
source, a formula, a transform, adjusted NAV, real data, a backtest, or a
Gate.

The fixture covers useful mechanical invariants: Decimal wealth conservation,
basic receivable journals, basic split/conversion bridges, correction visibility
selection, and rejection of an index as an execution price. It does not yet
enforce enough evidence, timing, and consumer integrity to satisfy the full
contract. The required changes below must be made and independently reviewed
before the fixture can be described as testing every listed contract mechanic.

## Required Changes

| # | Test file location | Contract section(s) | Finding and risk | Minimum revision required |
| --- | --- | --- | --- | --- |
| 1 | `validate_strategy_consumer`, lines 513-517; tests 920-924 | 5.2, 5.3, 7 | The consumer checks only `series_purpose`, a timezone-aware cutoff, and nonempty policy/snapshot strings. It has no selected-record evidence to verify that every selected version was visible by the cutoff. A manually constructed `SeriesProduct` can claim `strategy_as_of` while containing a correction that was not visible. This permits look-ahead despite valid labels. | Make strategy-consumer validation receive immutable selected version evidence, recompute the selection under the declared policy, and reject any selected record whose `first_visible_datetime > as_of_cutoff`. Add a forged late-correction consumer test. |
| 2 | `SeriesProduct`, lines 414-419; `VersionStore._snapshot`, lines 457-459; output construction, lines 469-473 and 505-510 | 1.1, 5.2, 5.3, 7 | A product retains only a mutable values dictionary and an arbitrary snapshot string. It omits each selected versioned key, source identity, revision identity, first-visible time, and input snapshot identity. `_snapshot` is only a comma-joined version-id label and is not checked by the consumer. A caller can fabricate both values and provenance. | Store immutable per-value provenance containing the contract versioned-record key, input snapshot identity, and visibility time. Derive the output snapshot from that evidence and have the consumer verify it rather than merely test nonemptiness. Add tests for forged values, forged snapshot text, and mismatched selected keys. |
| 3 | `DividendFacts.validate`, lines 96-113; `ReinvestmentFacts`, lines 116-129; reinvestment methods, lines 167-224 | 2.1, 3.1, 3.2, 7 | Dividend facts require three aware datetimes but never enforce `entitlement_cutoff <= receivable_recognition <= payment_datetime`. Reinvestment facts contain no economic datetime at all, so neither cash nor direct paths can prove the required payment/reinvestment order. The model can accept economically reversed journals. | Add ex-NAV and reinvestment economic datetimes and enforce the applicable path order: entitlement through recognition through payment through cash reinvestment; or recognition through a proven direct reinvestment with no intermediate cash credit. Reject and test every reversed or ambiguous ordering. |
| 4 | `VersionRecord.validate`, lines 390-410; `synth_version`, lines 584-607; visibility property test, lines 1006-1025 | 1.1, 5, 7 | Publication and visibility are only checked for timezone awareness. The model accepts `first_visible_datetime < first_publication_datetime`, contrary to the documented availability meaning, and no test exercises this invalid order. That can make information strategy-eligible before publication. | Require `first_publication_datetime <= first_visible_datetime` in version validation and add deterministic plus generated invalid-order tests. |
| 5 | `TotalReturnLedger`, lines 283-329; `ordered_same_day_events`, lines 334-348; `closing_baseline`, lines 354-374 | 2.1, 2.2, 4.1, 7 | Index points need an aware time but are not required to be after the baseline or prior point; duplicate and descending valuation times are accepted. Events are not registered in the ledger timeline, and the same-day helper orders solely by ordinal even when economic datetimes differ. The baseline helper checks one supplied boundary flag but cannot establish that the state, events, and index points form a legal timeline. | Maintain a typed chronological ledger of baseline, event journals, and index points. Reject non-increasing point times, events after a paired valuation, incompatible time/sequence combinations, and baseline/state mismatches. Add boundary, duplicate-time, descending-time, and sequence-versus-datetime tests. |
| 6 | `validate_qdii_observation`, lines 537-548; QDII tests, lines 748-753 and 927-930 | 6, 7, 8 | The QDII validator only requires source and three timestamps. It does not encode or execute the five contract rows: domestic holiday, overseas holiday, valuation lag, delayed publication, and stale NAV. There is no actual index-point, signal-eligibility, maximum-staleness, defer, or reject decision. Only one delayed-publication visibility example is tested. | Add a typed QDII condition with the required rule/evidence and an evaluator implementing every table row's index, signal, and staleness result. Add positive and rejection coverage for all five conditions, including stale observations never becoming a new point. |
| 7 | `VersionRecord`, lines 377-412; lineage selection, lines 422-511; correction test, lines 755-767 | 1.1, 5.2, 5.3, 7, 8 | The model represents only a linear `supersedes` string. It has no withdrawal status, withdrawal relationship, authoritative supersession evidence, or selection rule that excludes a withdrawn record while preserving it in the audit trail. A withdrawal without a replacement cannot be represented, and no withdrawal test exists. | Represent correction, replacement, and withdrawal explicitly with authoritative relationships and audit-retained records. Reject unresolved or withdrawn final selections; add correction, withdrawal-without-replacement, replacement, conflict, and earlier-cutoff cases. |
| 8 | `FXJournal`, lines 55-80; `DividendFacts`, lines 83-113; `LedgerState.set_nav`, lines 151-163 | 2.3, 3.1, 3.2, 3.3, 7 | The FX journal has only currencies, a rate, and an entry id. It lacks FX source and immutable version identity, rate economic datetime, direction, and timezone. FX is not modelled for NAV conversion, reinvestment price, conversion compensation, fees, taxes, or fractional amounts. The duplicate-id set proves only one narrow repeated-call case. | Add typed FX evidence with source/version identity, rate time, direction, timezone, native and ledger amounts, and journal linkage for every cross-currency field. Validate a component is converted once, including reinvestment and conversion legs; add missing-field, inverted-direction, repeated-overlay, and cross-leg tests. |
| 9 | `ReinvestmentFacts`, lines 115-129; reinvestment methods, lines 167-224; reinvestment rejection test, lines 860-870 | 3.2, 7 | Reinvestment validation checks path, price, and three nonempty rule strings only. It has no source/version/snapshot identity, allocation/reinvestment datetime, native/ledger currencies, FX evidence, pricing convention, or documented intermediate-cash proof. A caller can satisfy the checks with arbitrary strings and an unrelated price. | Expand the reinvestment record to carry and validate the required identity, time, currency, FX, allocation, pricing-convention, fee/tax, and fractional evidence. Bind cash and direct methods to the corresponding proven journal. Add missing-identity, time, currency, FX, and wrong-path tests. |
| 10 | `record_event_without_nav`, lines 308-310; event-without-NAV test callback, lines 736-742 | 2.1, 2.2, 4.1, 7 | `record_event_without_nav` invokes an unrestricted callback. Its required test callback calls `state.set_nav(D("99"))` on the unvalued event date before recording the dividend. That NAV has no source/version identity, valuation time, compatibility proof, or relationship to the event. Although it emits no index point, it can silently change the valuation basis used by later state operations. | Replace the unrestricted callback with a typed event journal that can change only evidenced balances and records before/after bases. Forbid a NAV mutation on an unvalued event unless separately supplied as a compatible, identified valuation. Add a rejection test for the current callback pattern. |
| 11 | Property tests, lines 937-1025 | 2.1, 4.1, 5.2, 5.3, 6, 7, 8 | The four randomized loops generate only valid positive no-event, dividend, split, and correction paths. They do not generate cutoff-before-publication, reversed publication/visibility, reversed event/reinvestment order, descending index times, QDII states, or forged `SeriesProduct` provenance. The existing visibility loop covers correction equality at the cutoff but begins at original visibility and cannot detect all no-look-ahead boundaries. | Add fixed-seed negative-property families for visibility boundary ordering, illegal economic order, non-monotonic timeline, forged series provenance, and all QDII states. Each failure message should continue to include seed, case index, and complete generated input. |

## Focus-Item Disposition

| Requested focus | Disposition |
| --- | --- |
| Actual selected versions visible by cutoff | Not enforced; required change 1. |
| Version keys, snapshots, and visibility proof retained | Not retained sufficiently; required change 2. |
| Dividend and reinvestment time order | Not enforced; required change 3. |
| Publication no later than visibility | Not enforced; required change 4. |
| Index, event, and baseline chronology | Not enforced end-to-end; required change 5. |
| QDII five-row table execution | Not implemented; required change 6. |
| Correction, withdrawal, supersession | Correction/supersession partly modelled; withdrawal missing; required change 7. |
| Complete FX evidence and one-time conversion | One narrow duplicate conversion check only; required change 8. |
| Complete reinvestment evidence | Not modelled; required change 9. |
| Event without NAV does not inject unproven NAV | Current test injects one; required change 10. |
| Boundary and adversarial property coverage | Incomplete; required change 11. |

## Non-Approval Boundary

This review does not alter `total_return_transform_proof_contract.md` or
`tests/test_total_return_transform_toy.py`. It does not approve a real source,
event feed, formula, transform, adjusted NAV, performance result, backtest, or
Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED` remain
active, and all allowed flags remain false.
