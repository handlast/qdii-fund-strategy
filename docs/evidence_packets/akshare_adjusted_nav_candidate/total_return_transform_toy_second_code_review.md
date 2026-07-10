# Total Return Transform Toy Second Code Review

## Review Status

**PASS_WITH_REQUIRED_CHANGES**

This is the second independent code review of the hardened synthetic fixture at
commit `b40321be9a6e13b53e0615667f5ddf6c5efa6d47`, reviewing the change from
`b3ae30c2758a0001eba34c1d9246183b144ad2e8`. It reviews only
`tests/test_total_return_transform_toy.py` against
`total_return_transform_proof_contract.md` and the first fixture code review.

It does not modify or approve the fixture, a real source, a real transform,
adjusted NAV, backtest, evidence intake, or Gate. The required changes below
must be closed and independently reviewed before this fixture may be described
as covering the current synthetic proof-contract mechanics. No real-data
evidence work may begin from this result.

## Allowed Verification

| Command | Result |
| --- | --- |
| `python -m py_compile tests\\test_total_return_transform_toy.py` | passed |
| `python -m pytest tests\\test_total_return_transform_toy.py -q` | `41 passed`, `43 subtests passed` in `0.21s`; one non-test warning reports that pytest could not write its cache under the workspace permissions |
| `git diff --check -- tests\\test_total_return_transform_toy.py` | passed with no output |

Passing these tests does not cure the static acceptance paths documented below.

## Required Changes

| # | Test file location | Contract section(s) | Finding and reproducible risk | Minimum revision |
| --- | --- | --- | --- | --- |
| 1 | `SeriesProduct`, lines 649-656; `validate_strategy_consumer`, lines 783-800 | 1.1, 5.2, 5.3, 7 | The consumer recomputes selection, which closes the label-only defect, but it trusts the `audit_records` supplied by the same public `SeriesProduct`. A caller can construct a frozen, internally consistent record tuple with a fabricated early `first_visible_datetime`, matching `values`, selected record, and derived snapshot. Recomputing from that supplied tuple accepts the fabricated history. This remains a future-version/look-ahead acceptance path, rather than verification against an independently retained immutable audit record set. | Bind consumer acceptance to a separately retained immutable audit store (or an opaque store-issued provenance object), then recompute against that trusted set. Add a negative test for a fully self-consistent manually constructed product and audit tuple, not only for inconsistent values or snapshot text. |
| 2 | `ReinvestmentFacts.validate`, lines 192-196 and 223-226; test lines 1362-1377 | 2.1, 3.1, 3.2, 7, 8 | Cash-path validation separately requires `entitlement <= recognition <= allocation <= reinvestment` and `payment <= allocation`; it never requires `recognition <= payment`. For example, payment at `T2`, recognition at `T3`, allocation at `T4`, and reinvestment at `T4` passes although cash is paid before the receivable exists. The existing rejection test puts payment after allocation, so it does not exercise this required boundary. This can create a false paid-cash/reinvestment path and wealth timing error. | Enforce the complete linked order `entitlement <= ex-NAV <= recognition <= payment <= allocation <= reinvestment` for cash paths. Bind the reinvestment facts to the dividend/event facts that establish entitlement, ex-NAV, recognition, and payment. Add an explicit payment-before-recognition rejection with a target-rule assertion. |
| 3 | `LedgerJournal.validate`, lines 463-476; `TotalReturnLedger.record_event_without_nav`, lines 503-514; `TotalReturnLedger.index_point`, lines 524-532 | 2.1, 2.2, 4.1, 7, 8 | The event timeline is not unified with already emitted index points. After an index point at `T48`, a first `LedgerJournal` dated `T24` is accepted because event validation compares only the baseline and previous event journals. It retrospectively mutates current state after a later valuation. In addition, actual `LedgerJournal` records have no same-time ordinal; only the separate helper at lines 546-563 has one, so two same-time registered journals are accepted without the contract's proven total order. The existing test covers a future event followed by an earlier new point, not insertion of an earlier event after an existing point. | Keep baseline, event journals, and index points in one ordered timeline. Reject an event inserted before an existing later index point. Require and validate an official positive ordinal when economic datetimes do not establish a total order, including compatibility with the paired NAV valuation. Add direct rejection tests for both cases. |
| 4 | `evaluate_qdii_observation`, lines 843-878; tests lines 1426-1462 and 1540-1561 | 6, 7, 8 | The five outcomes are represented, but several timing and staleness facts are accepted without being proved from the timestamps. Holiday observations with `actual_valuation=True` return at lines 859-863 without requiring economic/publication/visible/observed order. Stale observations accept an arbitrary `staleness` field rather than reconciling it to `economic_datetime` and `observation_datetime`; they also do not require observation after publication/visibility. Lag and delayed-publication paths require a maximum but never compare the actual lag to it. Thus an economically impossible actual valuation or an observation beyond the stated stale maximum can be accepted. The cutoff equality check itself is correct (`visible <= decision`). | Validate the documented economic/publication/visible/observed chronology for every actual-valuation row, calculate lag/staleness from the stated times, and reject an elapsed duration beyond its official maximum. Add target-specific negative tests for holiday actual-valuation chronology, lag beyond maximum, stale duration mismatch, and stale observation after its maximum. Preserve the no-new-stale-point rule. |
| 5 | `FXJournal`, lines 86-115; `LedgerState` conversion callers, lines 275-306 and 321-365; FX test lines 1464-1495 | 2.3, 3.1, 3.2, 3.3, 7 | Duplicate-entry and duplicate-component tracking is scoped to a caller-provided `FXJournal`, not to the ledger or event history. The same foreign dividend facts and `FXEvidence` can be passed twice with two new `FXJournal()` instances, increasing `R` twice with the same conversion entry. The test checks only reuse within one journal. Also, a non-null `fx_overlay_rate` is silently accepted whenever `fx_embedded` is false, because line 289 rejects only the embedded combination. These are FX double-count/illegal-overlay acceptance paths. | Make consumed FX entry and component identities ledger/event scoped and immutable, rather than caller-instance scoped; reject reuse across all conversion legs. Reject any unused FX overlay input rather than silently accepting it. Add cross-`FXJournal` duplicate-entry and duplicate-component tests, plus an overlay-input rejection test. |
| 6 | `ReinvestmentFacts`, lines 160-248; `reinvest_from_cash`, lines 321-341; `reinvest_from_receivable`, lines 343-365 | 3.2, 7 | Reinvestment source, version, snapshot, payment, direct-path, fee, tax, fractional, and pricing fields are independent strings. A cash path is accepted when its arbitrary `cash_payment_journal_identity` equals a string previously added to `_paid_cash_journals`; it is not bound to the dividend version, payment amount/time/currency/FX, or a typed payment record. The direct path has the same problem for its direct journal string. This still permits unrelated or invented reinvestment evidence and can double-count or misattribute returns. | Replace these string links with validated typed references to immutable dividend/reinvestment versions and the actual typed payment or direct-reinvestment journal. Reconcile amount, time, currency, FX, price convention, fee, tax, and fractional treatment through those references. Add unrelated-payment, mismatched dividend-version, wrong-currency/FX, and arbitrary-rule-string rejection tests. |
| 7 | `LedgerJournal`, lines 452-476; `record_event_without_nav`, lines 503-514 | 1.1, 2, 4.1, 7 | The unrestricted callback and `nav_mutation=True` paths are correctly rejected, so a journal cannot directly change `P`. However, the accepted typed journal still contains only an arbitrary identity, kind, before/after values, and raw deltas. It carries no immutable source/version/snapshot identity or event-specific evidence. An invented `SYNTH_DIVIDEND` journal can therefore change `U`, `C`, or `R` and be valued at a later NAV. This is an acceptance path for an unevidenced event-without-NAV, not merely a formatting gap. | Require the event journal to reference a validated immutable event version and prove the permitted balance movement for its event kind; retain the existing prohibition on NAV mutation. Add a test showing that a raw-delta journal with no source/version evidence is rejected while a validated event journal records no index point until an actual compatible NAV arrives. |

## First-Review Required-Change Recheck

| First-review item | Disposition | Evidence |
| --- | --- | --- |
| 1. Consumer recomputes visibility-constrained selection from audit records | **Partially closed; required change 1 remains.** | Lines 783-800 recompute selection and reject an inconsistent late record, but the audit set is supplied by the product being checked. |
| 2. Values, selected records, version keys, and snapshots are immutable and mutually consistent | **Partially closed; required change 1 remains.** | Frozen records, tuples, `MappingProxyType`, deterministic snapshots, and mismatch tests improve consistency, but do not establish an independently trusted immutable audit set. |
| 3. Dividend and reinvestment time order | **Partially closed; required change 2 remains.** | Dividend order at lines 140-144 is complete and direct paths reject payment, but cash-path payment can precede recognition. |
| 4. Publication no later than visibility | **Closed.** | `VersionRecord.validate` enforces `publication <= visible` at lines 620-623; deterministic and 250-case negative coverage exercise the invalid order. |
| 5. Unified monotonic baseline, event, and index timeline | **Partially closed; required change 3 remains.** | Duplicate/descending points and later-event/earlier-point attempts reject, but an earlier event can still be inserted after an existing later point and actual journals lack same-time ordinal proof. |
| 6. Five QDII index/signal/defer/reject rows | **Partially closed; required change 4 remains.** | All five rows and cutoff equality are represented, and stale rows do not create a point, but timestamp reconciliation and actual staleness-bound enforcement are incomplete. |
| 7. Correction, replacement, withdrawal, and cutoff selection | **Closed.** | Lines 624-704 retain lineage/audit records, reject unresolved withdrawal or conflict, and select predecessor/replacement at the tested cutoffs. |
| 8. Typed FX evidence and one-time conversion | **Partially closed; required change 5 remains.** | `FXEvidence.validate` checks source/version/snapshot/rate/time/direction/currencies/amounts; duplicate prevention is not ledger scoped. |
| 9. Reinvestment source/version/time/currency/FX/path evidence | **Partially closed; required change 6 remains.** | Fields exist and some reconcile, but strings are not typed immutable evidence or linked to the actual dividend/payment/direct journal. |
| 10. Event-without-NAV uses typed journal and forbids implicit NAV mutation | **Partially closed; required change 7 remains.** | Callback and journal NAV mutation reject, but a raw typed journal can still invent unproven balance changes. |
| 11. Five negative property families generate target invalid boundaries | **Closed for the five added families.** | Each uses a fixed seed and case input. Static control flow shows the generated publication/visibility, economic-order, index-order, provenance, and QDII inputs reach their intended rejection rule. Assertions are mostly generic `assertRaises`, so a future change should retain target-error checks where practical; this is not a separate required change under the risk-only review rule. |

## Independent-Oracle Check

The property loops share the reference model under test. The fixture still has
independent hand-calculated assertions for no-event return (lines 999-1003),
multi-day receivable continuity (1005-1014), cash/direct reinvestment wealth
closure (1024-1043), split/conversion conservation (1045-1074), and
event-without-NAV valuation (1122-1136). That remains useful independent
mechanical coverage; it does not remove the acceptance paths above.

## Non-Approval Boundary

This result is not permission to fetch or assess real data, approve a source,
run a real transform or backtest, create files under `data/**` or `results/**`,
or change a Gate. `BACKTEST_ELIGIBILITY_BLOCKED` and
`BACKTEST_CREDIBILITY_BLOCKED` remain active.

The only allowed next action is a fixture-only minimal revision for the seven
required changes, followed by the same limited verification and another
independent code review. Real-source evidence planning remains a separate
future decision after a `PASS` result; this review does not make that decision.
