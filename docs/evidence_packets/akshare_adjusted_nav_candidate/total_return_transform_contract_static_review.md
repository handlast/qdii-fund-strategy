# Total Return Transform Proof Contract Static Review

## Review Status

**PASS_WITH_REQUIRED_CHANGES**

This independent static review covers only
`total_return_transform_proof_contract.md` and its stated dependencies:

- `docs/adjusted_nav_source_contract.md`
- `docs/akshare_adjusted_nav_evidence_packet_spec.md`
- `direct_adjusted_nav_route_decision.md`
- `docs/project_memory.md`

No source, formula, transform, adjusted NAV, real-data evidence, or fixture is
approved by this review. It does not unlock any Gate. The required state
remains:

```text
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed=false
optimization_allowed=false
shadow_allowed=false
production_allowed=false
```

The contract cannot proceed to a toy fixture in its current form. The only
next step is to revise the contract for every required change below and submit
the revised contract to a new independent static review.

## Required Changes

| Severity | Contract section(s) | Finding and reason | Minimum revision required |
| --- | --- | --- | --- |
| Critical | 2.1, 2.4, 3, 8 | The ledger has only units `U` and paid cash `C`, and defines `V = U * P + C`. A cash distribution can reduce `P` on the ex-date while `C` is not credited until `payment_date`. The current formula therefore creates a loss through payment and a gain at payment, although neither is investment performance. For example, one unit at `P=100` with a 1-unit distribution and ex-date `P=99` produces `V=99` before payment and `V=100` after payment. | Add a separately recorded `dividend_receivable` balance `R` in the declared ledger currency and change all wealth and return formulas to `V = U * P + C + R`. Define a source-proven `receivable_recognition_economic_datetime`; it may not be assumed to be record date or ex-date. At that official recognition point, credit `R = U_entitled * cash_per_entitled_unit` after required currency treatment. At payment, debit `R` and credit `C` by the same proven amount. Require the fixture to prove that each movement preserves wealth absent a NAV move. |
| Critical | 2.1, 3, 4 | Cash and automatic-reinvestment distribution paths do not separately close. The present payment entry increases `C` without an offsetting debit, and the reinvestment entry can then spend that newly created cash. This causes adjacent-date returns to count the distribution at payment and can double count it around reinvestment. | Specify two complete journals. For the cash path: recognition `R+`, payment `R- / C+`, with no return created by either transfer. For the reinvestment path, require official evidence whether payment first credits cash; use either `R- / C+` followed by `C- / U+`, or a directly evidenced `R- / U+` movement. Define allocation, price, FX, tax, fee, and fractional treatment for every movement. Reject a claimed path when its official journal cannot be proved. |
| High | 2.1, 2.3, 3 | Record-date entitlement, ex-date NAV transition, payment, reinvestment, and the daily NAV valuation have no executable common time model. Section 2.3 orders events, but not the entitlement cut-off, ex-NAV valuation, or daily NAV observation relative to those events. Section 3 also leaves an event on baseline date `t0` undefined. This can select the wrong entitled units or pair pre-event units with post-event NAV. | Require timezone-aware economic instants or explicitly defined market/fund cut-offs for entitlement, each event, and the NAV valuation. Define whether `P_t` is pre-event or post-event and require compatible state snapshots. Define `t0` as a named opening or closing state and prescribe how an event at that boundary is included. Reject any event whose official rule cannot establish a compatible ordering. |
| High | 2.2, 2.3, 2.4, 4, 8 | Split, conversion, and share-class rules require facts to be identified, but the contract does not require a computable conservation equation or explicit rejection for unknown fractional shares, cash compensation, fees, or taxes. It can therefore misstate an internal fund event as an investor deposit/withdrawal or manufacture wealth. | For each internal event, require a before/after invariant using `U * P + C + R`, allowing only separately proven external investor flows. Require an official treatment and ledger entry for fractional-unit disposition, cash consideration, fees, and taxes, or reject the event. State that a share-class conversion is never treated as a simple split without its official exchange and cash rules. Add an explicit rejection row for every missing item. |
| High | 3, 4 | The contract says `V_t` is calculated from `P_t` on each economic date, but does not say what happens when an event occurs on a date for which no compatible official NAV is available. It neither rejects the input nor defines a deferred valuation state. Carrying forward a stale NAV would silently change the return series. | Choose and state one rule: reject an event date without a compatible NAV, or record the event ledger state without an index point and value it only at the next official NAV under a stated return-interval rule. In either case, prohibit silent NAV carry-forward and require the chosen behavior in the fixture. |
| High | 5, 6 | `visible_date` is described as a decision time/date, but its name and required output permit date-only values. A NAV or event published after the strategy decision cut-off on the same date could then be used early. Historical revisions also lack a per-version first-visible time, so an as-of reconstruction can select a later corrected NAV or event. | Replace or supplement `visible_date` with timezone-aware `visible_datetime`; require a documented decision cut-off and execution-availability rule. Reject date-only publication or visibility evidence when it cannot prove that ordering. Require immutable source/version identity, supersession linkage, `first_publication_datetime`, and `first_visible_datetime` for every NAV and event revision; construct any as-of series only from versions visible by that cut-off. |
| High | 6 | QDII observations are classified as holiday, lag, delayed publication, or stale NAV, but the contract does not define which states may form an index point or strategy input, how long staleness is tolerated, or when a delayed observation must be rejected. Classification alone is not a no-look-ahead rule. | Add a deterministic accept/defer/reject table for domestic and overseas holidays, valuation lag, delayed publication, and stale NAV. It must define the economic date, publication and visible datetimes, maximum supported staleness or an official alternative, and the treatment of missing observations. Reject QDII data outside that table or without time evidence. |
| High | 1.1, 1.2, 4, 7 | The canonical event key omits publisher/notice identity, revision identity, and an effective event-leg identity. It cannot distinguish an official correction from a duplicate or from two valid legs sharing an event identifier. Section 4 rejects all conflicts but does not specify whether an official correction replaces an earlier version, retains an audit trail, and changes the as-of history only after it is visible. | Define a business event key and a versioned record key containing the authoritative publisher/notice identifier, version or correction identifier, event-leg identity where needed, and publication/visibility datetimes. Define an authoritative supersession rule: retain both versions, mark the predecessor superseded, and use the replacement only after its own visible time. Reject unresolved competing records. Apply the same version rule to NAV rows. |
| High | 2.1, 2.4, 3, 6 | `C` is declared in one ledger currency but the dividend amount, reinvestment price, cash consideration, and NAV can have other currencies. The formula adds them without a conversion journal. Section 6 forbids a second FX layer for an RMB NAV that already embeds FX, but it does not define the one permitted conversion for an event cash flow. This leaves both unit inconsistency and repeated-FX risk. | Require every ledger amount to state native currency and, when different from ledger currency, one official FX source, rate date/time, direction, and conversion ledger entry. State exactly once where FX enters each return component. For an RMB-class NAV that already embeds FX, prohibit any overlay FX return; add a fixture that rejects such an overlay. |
| Medium | 3, 5 | The contract labels `total_return_index` an index, but does not explicitly forbid using it as the executable unit NAV or conflating its visibility with an orderable price. That conflicts with the source contract's separation of return basis, execution availability, and trade date. | State that `total_return_index` is a performance-measurement output only. Keep the official unit NAV and its separately proven subscription/redemption or execution rule as the only possible execution-price input. Require separate purpose and timing fields, and reject a consumer that uses the index as a tradeable NAV. |
| High | 8 | The minimum toy-fixture list omits several failure modes needed to prove the proposed accounting and no-look-ahead boundaries. Existing cash-dividend and same-day checks do not cover the multi-day receivable, two-stage reinvestment, correction, missing-NAV, QDII intraday visibility, or embedded-FX cases. | After the contract is revised and passes another static review, require fixtures for: (1) an ex-date to payment-date interval spanning multiple dates with `R`; (2) payment followed later by reinvestment; (3) official announcement correction and withdrawal/supersession; (4) event date with no compatible NAV; (5) ordered same-day dividend, split/conversion, and NAV valuation; (6) QDII `publication_datetime` later than the decision cut-off; and (7) RMB NAV that already embeds FX and rejects a second FX layer. |

## Checklist Results

| Review area | Static result |
| --- | --- |
| No-record-is-not-no-event | Satisfied in section 7: coverage or authoritative no-event proof is required. The revision must preserve this condition. |
| Cash dividend receivable | Not satisfied. Required changes 1 and 2 are blocking. |
| Event dating and same-day execution | Not satisfied. Required changes 3 and 4 are blocking. |
| Adjacent-date return and baseline | Not satisfied until `R`, the first-day state, and missing-NAV rule are defined. |
| QDII time and stale-NAV boundary | Not satisfied. Required changes 6 and 7 are blocking. |
| Version, correction, duplicate, and conflict treatment | Not satisfied. Required change 8 is blocking. |
| Currency and FX single-count rule | Partially stated, but not computationally closed. Required change 9 is blocking. |
| Index versus executable NAV | Not explicit. Required change 10 is required. |
| Toy-fixture coverage | Not sufficient. Required change 11 is required before fixture authorization can be reconsidered. |

## Non-Approval Boundary And Next Step

This static review does not approve the official unit-NAV route, an official
event source, the accounting formula, any transform, or adjusted NAV. It does
not change the source-approval status, coverage state, credibility state, or
any allowed flag.

Because required changes remain, this review is not a static-review pass for
the workflow in `packet_index.md`. Do not create or run a toy fixture. Revise
only the proof contract, then obtain a new independent static review before
any separately authorized fixture is considered.
