# Total Return Transform Proof Contract Second Static Review

## Review Status

**PASS_WITH_REQUIRED_CHANGES**

This second independent static review covers the revised
`total_return_transform_proof_contract.md`, the first static review, and the
following governing documents:

- `docs/adjusted_nav_source_contract.md`;
- `docs/akshare_adjusted_nav_evidence_packet_spec.md`; and
- `docs/project_memory.md`.

It is a contract review only. It does not approve an official source, an event
source, a formula, a transform, an adjusted NAV, real data, a backtest, or a
Gate. No tiny synthetic fixture is authorized by this result.

The eleven required changes from the first review are closed. One additional
high-severity no-look-ahead closure is still required before the contract can
pass and before a separately authorized tiny synthetic fixture can be
considered.

## Required Change

| Severity | Contract section(s) | Finding and reason | Minimum revision required |
| --- | --- | --- | --- |
| High | 4.1, 5, 6, 7, 8 | The contract correctly limits a NAV/event version's signal eligibility to `first_visible_datetime <= decision_cutoff_datetime`, but it does not define two distinct output artifacts or prohibit a consumer from supplying the economically dated, retrospectively corrected `total_return_index` to a strategy. A delayed publication or later correction may therefore appear at its economic valuation time in a historical performance series and be mistaken for a strategy-available history. Sections 5 and 6 state local signal rules, but do not make the series boundary, consumer boundary, and correction behavior an end-to-end rejection rule. | Define `performance_economic_series` and `strategy_as_of_series(cutoff)` as separate, labelled outputs. The former may be a retrospective performance valuation series at economic times, but is performance-only and cannot be a signal, decision, or execution input. The latter must select only authoritative NAV/event versions with `first_visible_datetime <= cutoff`, retain the predecessor at earlier cutoffs, and apply a correction only at or after that correction's own visibility time. Require every strategy consumer to take only the as-of series for its declared cutoff; reject an unlabeled, mixed, or economic-performance series as a strategy input. Add a fixture with a delayed publication and a later correction showing that the final performance-economic history can differ while the earlier strategy as-of decision remains unable to see either later version. |

## First-Review Required-Change Recheck

| # | First-review requirement | Static result | Evidence in revised contract |
| --- | --- | --- | --- |
| 1 | Close `R` in recognition, payment, reinvestment, and wealth formulas. | Closed | Sections 2, 3.1, 3.2, and 4.1 define `V = U * P + C + R`, credit `R` only at a proven recognition time, debit it on payment, and use it in every valuation. |
| 2 | Prevent cash and direct/indirect reinvestment from creating or double-counting wealth. | Closed | Sections 3.1 and 3.2 require exactly one official path: `R- / C+` then `C- / U+`, or directly evidenced `R- / U+`; allocation, price, FX, fees, tax, rounding, and remainders are all reconciled or rejected. |
| 3 | Make entitlement, events, NAV valuation, and `t0` executable in time. | Closed | Sections 2.1 and 2.2 require timezone-aware economic instants/cut-offs, a total same-time order, post-event compatible NAV state, and a closing-state `t0` that rejects an ambiguous boundary. |
| 4 | Preserve wealth, or reject, across split/conversion/fractional/compensation/fee/tax events. | Closed | Sections 2.2 and 3.3 require the compatible before/after `U * P + C + R` bridge, separately reconcile documented external charges, and reject unknown exchange, fraction, compensation, fee, or tax terms. |
| 5 | Do not create an index point on an event date without compatible NAV; prohibit forward-fill. | Closed | Section 4.1 records the ledger event but emits no point until the next compatible actual NAV, fixes the return interval endpoints, and section 7 rejects forward-filled or stale valuation. |
| 6 | Prevent same-day and revised-version look-ahead through visible time, cut-off, execution availability, and history. | Closed for the version-record rule | Sections 1.1 and 5 require immutable version identities, supersession, timezone-aware publication/visibility times, decision cut-offs, separate execution availability, and as-of version selection. The additional required change above closes the remaining output/consumer distinction. |
| 7 | Make QDII accept/defer/reject handling complete and prevent stale NAV from becoming a new point. | Closed | Section 6 gives deterministic domestic holiday, overseas holiday, valuation-lag, delayed-publication, and stale-NAV rows with evidence, index, signal, and staleness rules; stale observations do not create a later point. |
| 8 | Distinguish business key, versioned key, event leg, correction, and supersession. | Closed | Section 1.1 defines separate business and versioned keys for events and NAV, includes `event_leg_id`, preserves prior versions, applies authoritative supersession, and rejects unresolved conflicts. |
| 9 | Count FX once and maintain a complete cross-currency journal. | Closed | Section 2.3 requires native/ledger currencies, a versioned FX source, rate/time/direction, and exact conversion entry; it prohibits a second FX overlay for FX-inclusive RMB NAV. Sections 3 and 7 carry and reject missing FX facts. |
| 10 | Forbid `total_return_index` as an execution price. | Closed | Sections 4.2 and 7 restrict it to performance measurement, require exact-share-class official `unit_nav` plus separately proven execution rules, and reject index-as-price use. |
| 11 | Cover all first-review cases in future fixture acceptance conditions. | Closed | Section 8 covers the multi-day receivable, both reinvestment paths, conversion terms, same-day ordering, `t0`, missing NAV, correction/withdrawal/supersession, QDII cut-off, embedded-FX, and index-as-execution rejection cases. |

## Consistency Checks

| Check | Static result | Basis |
| --- | --- | --- |
| Formulas, prose rules, rejection table, and fixture list agree. | Pass | The `R` journals, compatible valuation rule, missing-NAV prohibition, FX rule, and index-only rule recur consistently in sections 2 through 8. The rejection table and fixture list enforce rather than weaken them. |
| Internal-event conservation does not incorrectly require ordinary market-price movement to be zero. | Pass | Section 2.2 explicitly limits equality to compatible before/after event valuation bases and says it is not tested across an unexplained period of market movement. It uses a compatible NAV bridge and separately reconciles documented external charges. |
| Performance-economic series and strategy as-of series are separated. | Fail | Section 5 restricts record eligibility locally, but sections 4 through 8 do not define labelled separate outputs or reject the retrospective economic-performance series when supplied to a strategy. The required change above is therefore blocking. |

## Fixture And Approval Boundary

Because the result is `PASS_WITH_REQUIRED_CHANGES`, the only next step is to
revise the proof contract for the required series/consumer separation and then
obtain another independent static review. Do not design, create, or run a tiny
synthetic fixture yet.

Even after a future static-review pass, a separately authorized tiny synthetic
fixture would test contract mechanics only. It would not approve real sources,
real formulas, transform outputs, adjusted NAV, real data, backtests, or any
Gate change. `BACKTEST_ELIGIBILITY_BLOCKED` and
`BACKTEST_CREDIBILITY_BLOCKED` remain active, and all allowed flags remain
false.
