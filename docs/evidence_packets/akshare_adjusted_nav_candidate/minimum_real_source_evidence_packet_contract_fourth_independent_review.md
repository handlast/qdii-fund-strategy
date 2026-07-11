# Minimum Real-Source Evidence Packet Contract Fourth Independent Review

## 1. Fixed Commits And Review Scope

This is a new independent, static, adversarial review by Sol. The review object
and comparison are fixed to these Git objects:

| Item | Fixed value |
| --- | --- |
| Third independent review | `03a1024f99efbb82ddbfb83617ec73caa2d32d67` |
| Third-review title | `docs: third-review real-source contract` |
| Candidate revision | `e2e11a126210d84d47ffd8efd72955e9b68a9167` |
| Candidate title | `docs: correct event fee continuity equation` |
| Expected and actual parent | `03a1024f99efbb82ddbfb83617ec73caa2d32d67` |
| Controlling report | `minimum_real_source_evidence_packet_contract_third_independent_review.md` at `03a1024...` |
| Contract | `minimum_real_source_evidence_packet_contract.md` at `e2e11a1...` |
| Index | `packet_index.md` at `e2e11a1...` |

The third report's complete N-01 finding, rather than its delivery summary or
the index wording, is the controlling closure baseline. This review rechecks
N-01 and F-05 and performs regression review of F-01, F-02, F-03, F-04, F-06,
and F-07. Fixed content was read with `git show`; the exact revision was read
with `git diff 03a1024... e2e11a1... -- <path>`. Working-tree content,
including `README.md`, `docs/project_memory.md`, code, data, and results, is not
review evidence.

No probe, API or network request, fetch, scrape, third-party import validation,
checker, pipeline, transform, test, backfill, sample creation, or backtest was
run. No `data/**` or `results/**` file was written.

## 2. Commit Fact Verification

| Check | Result |
| --- | --- |
| Parent of `e2e11a1...` | PASS: exactly `03a1024f99efbb82ddbfb83617ec73caa2d32d67`. |
| Candidate changed files | PASS: exactly the contract and `packet_index.md`. |
| First review report changed | No; blob remains `48ef32ddc0e51a76f1947e2d77e05cd2548d8aef`. |
| Second review report changed | No; blob remains `3d02e57797fbf36cc5d568faf4e8c71e58946518`. |
| Third review report changed | No; blob remains `ed8e180b5f94df8b0e05afef83a1e8e0a9b1f3c0`. |
| Contract status | `REAL_SOURCE_CONTRACT_REVIEW_READY`. |
| Actual packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED`. |
| Probe eligibility | `read_only_evidence_probe_eligible=false`; unqualified and unauthorized. |
| Backtest states | `BACKTEST_ELIGIBILITY_BLOCKED`; `BACKTEST_CREDIBILITY_BLOCKED`. |
| Allowed flags | `factor_mining_allowed=false`; `optimization_allowed=false`; `shadow_allowed=false`; `production_allowed=false`. |
| Gate | `gate_unlock=false`. |

`REAL_SOURCE_CONTRACT_REVIEW_READY` means only that this revision was eligible
for independent design review. It is not itself `PASS`, approved status, packet
submission, packet admission, probe eligibility, or execution authorization.
This report records the review result but, under the scope instruction, does
not edit the contract's formal status field.

## 3. Final Conclusion

**PASS**

N-01 is `CLOSED` and F-05 is `CLOSED`. F-01, F-02, F-03, F-04, F-06, and
F-07 remain `CLOSED`. New required findings: **0**.

The candidate uses the sole required gross-to-net convention, closes the
third-review fee sign/side defect, aligns R-06 with the detailed bridge, and
introduces no regression in data quality, provenance, matrix completeness,
event ordering, lifecycle controls, or FX failure closure. The result is a
contract-design review only. It does not change the actual packet, probe,
source, transform, adjusted NAV, backtest, allowed-flag, or Gate states.

## 4. N-01 And Seven-Finding Closure Matrix

| Finding | Severity | Fourth-review status | Basis |
| --- | --- | --- | --- |
| N-01 | High | CLOSED | `F_event >= 0` is deducted once on the pre-net side; the canonical and equivalent equations agree; post-side negative fee placement is prohibited. |
| F-01 | High | CLOSED | Missing, invalid, duplicate, conflicting, and non-monotonic data still hard reject; silent row repair and fill remain prohibited. |
| F-02 | High | CLOSED | Immutable artifact layers, checksum/parent provenance, locators, declared channels, cleanup, and separate persistence authority remain intact. |
| F-03 | High | CLOSED | R-01 through R-15 retain required evidence, objective pass/reject/defer outcomes, actors, records, result states, and result-specific next permissions. |
| F-04 | High | CLOSED | The deterministic cross-event total order and fail-closed unresolved-tie rules are unchanged. |
| F-05 | High | CLOSED | Units, directed ratio, gross consideration, exclusive entitlement buckets, residual exclusion, component identity, class/FX/as-of evidence, and the corrected fee bridge are complete. |
| F-06 | Medium | CLOSED | Contract and packet states, named actors, immutable decisions, invalidation, fallback, and independent re-review remain fail-closed. |
| F-07 | Medium | CLOSED | FX identity, direction, visibility, single application, rejection, and the sole authority-bounded stale defer remain fail-closed. |

## 5. Fee Formula Algebra Verification

The only normative formula is:

```text
V_pre_gross = Q_pre * NAV_pre

V_pre_net = V_pre_gross - F_event

V_post_consideration = Q_post_retained * NAV_post
                     + C_regular
                     + C_cash_in_lieu
                     + V_non_cash

continuity_error = abs(V_pre_net - V_post_consideration)

pass iff continuity_error <= epsilon
```

Substitution proves the stated equivalent form:

```text
abs(V_pre_net - V_post_consideration)
= abs((V_pre_gross - F_event) - V_post_consideration)
= abs(V_pre_gross - (V_post_consideration + F_event))
```

| Static scenario | Calculation | Contract outcome |
| --- | --- | --- |
| No fee, `100 -> 100` | `abs((100 - 0) - 100) = 0` | Pass when `epsilon >= 0`, but only with authoritative no-holder-fee evidence. |
| Holder fee 1, `100 gross -> 99 post` | `abs((100 - 1) - 99) = 0` | Pass when every other condition holds. |
| Fee incorrectly deducted on post side | Old/post-net placement gives `abs(100 - (99 - 1)) = 2`; double deduction against `V_pre_net` gives `abs(99 - 98) = 1`. | Cannot pass as a zero-error bridge; a positive fee deducted from the post side is also an explicit R-06 hard reject. |
| Error exceeds tolerance | `continuity_error > epsilon` | Hard reject. |
| Tolerance lacks authority or pre-frozen precision contract | No admissible `epsilon`. | Hard reject; reviewer may not choose or enlarge it per event. |

No `F_event_adjustment`, `V_post_accounted`, or standalone old `V_pre` symbol
remains in the fixed contract. No alternative sign convention or conflicting
example remains.

## 6. Sign, Units, Gross/Net, And Fee Components

`F_event` is a non-negative holder-borne event fee/tax cost in the single
ledger currency `L`, mapped to the common timezone-aware `T_bridge`. It is the
sum of separately evidenced positive fee components. It is zero only when
authoritative evidence proves that the holder bears no event fee or tax.
Unknown, incomplete, or unsettled fee evidence may not be treated as zero.

Refunds, rebates, returns, and positive compensation are independent positive
consideration components in the applicable existing bucket. They cannot be
encoded as negative fees. Fund-borne fees are excluded from `F_event` unless
authoritative NAV or event evidence states a holder-level effect.

`C_regular`, `C_cash_in_lieu`, and `V_non_cash` are uniformly gross. An
authority-provided net amount requires a verifiable gross-to-net bridge naming
every deduction and component ID. Unknown or mixed gross/net treatment, or a
net component combined with the full `F_event`, hard rejects. The same fee may
not enter both `F_event` and any cash/non-cash consideration component.

Every fee/tax component requires a unique `component_id`, fee type, positive
amount, unit, component currency, valuation/conversion timestamp and
`T_bridge` mapping, holder bearer identity, valuation/source evidence,
checksum/provenance, and source event ID. The following each have one
deterministic outcome, R-06 hard rejection: missing or duplicate component ID;
duplicate reference; unknown bearer; missing amount, unit, currency, FX,
timestamp, source, checksum/provenance, source event ID, or fee type; a
fund-borne fee represented as holder-borne without authority; and an unknown
fee defaulted to zero.

`Q_pre` and `Q_post_retained` are respectively pre- and post-event shares;
`NAV_pre` and `NAV_post` are respectively `L / pre-event share` and
`L / post-event share`; `r` is directed as post-event shares per pre-event
share. Products and all consideration terms therefore reduce to `L` at
`T_bridge`. Share-class identity, valuation basis, currency, each FX direction,
source, visibility, and as-of boundary must be proved; missing or incompatible
identity fails closed.

## 7. R-06 Review

| R-06 column | Fourth-review result |
| --- | --- |
| Required evidence | Complete: taxonomy, authoritative class mapping, directed ratio, every gross consideration component, every positive holder fee/tax component, bearer, currency/FX, timestamps, provenance, and section 8.1 bridge. |
| Pass condition | Complete: directed share bridge and gross-to-net value bridge both close within `epsilon`; `F_event >= 0` is deducted once from `V_pre_gross`; dispositions are exclusive; class identity is exact. |
| Reject condition | Complete: incorporates every section 8.1.4 hard rejection plus missing input/provenance, incompatible basis, ambiguous class, ratio inversion, fee duplication, unknown gross/net basis, and negative fee. |
| Defer condition | Complete and bounded: only fixed-authority `UNSETTLED_RESIDUAL`, or an otherwise fully evidenced unsettled holder fee/tax with fixed settlement identity/time/terms and the detailed section 8.1.4 attributes. Neither can pass the bridge. |
| Result state | Pass is `requirement_passed` without promotion; reject is `requirement_rejected` / `REAL_SOURCE_PACKET_REVIEW_FAILED`; defer is `requirement_deferred` / `REAL_SOURCE_PACKET_INCOMPLETE` with `continuity_deferred_pending_settlement`. |
| Next permission | Pass evaluates R-07 only; reject permits evidence replacement through `evidence_incomplete`; defer permits submission only of the named settlement evidence. No operational permission follows. |
| Decision actor | Independent Sol reviewer. |
| Audit record | R-06 decision record, bound by the matrix-wide requirement ID, exact evidence IDs, reviewer identity, timestamp, one exclusive result, cited objective condition, and resulting formal state. |

An unsettled fee cannot make continuity pass. Fee defer additionally requires
the authority-fixed future settlement event, identity, time, terms, positive
amount, bearer, currency, and provenance; an unknown amount hard rejects. The
final authoritative settlement component must be submitted before the same
independent reviewer re-evaluates R-06. Defer grants no source, probe,
transform, adjusted NAV, backtest, or Gate permission. There is no indefinite
defer, estimation, imputation, or silent zero.

## 8. Adversarial Failure Scenarios

| Scenario | Deterministic result |
| --- | --- |
| Cash-in-lieu also included in `C_regular` | R-06 hard reject. |
| Fractional entitlement both retained and cash-settled | R-06 hard reject. |
| `V_non_cash` also represented in retained post-event fund shares | R-06 hard reject. |
| `V_residual` inserted into the settled formula | Cannot pass; only the fixed-authority defer is available, otherwise hard reject. |
| Missing/duplicate `entitlement_id`, missing disposition, or two dispositions | R-06 hard reject. |
| Missing/duplicate `component_id` or repeated component reference | R-06 hard reject. |
| Ratio direction absent, inverted, or share units do not close | R-06 hard reject. |
| Share class, NAV basis, currency, FX direction, or `T_bridge` ambiguous | R-06 hard reject. |
| FX applied twice or applied to a value already in `L` | R-06/R-08 hard reject. |
| Holder fee entered in both `F_event` and consideration | R-06 hard reject. |
| Net consideration combined with full `F_event` | R-06 hard reject. |
| Refund encoded as a negative fee | R-06 hard reject. |
| Fund-borne fee treated as holder-borne without authoritative effect evidence | R-06 hard reject. |
| Fee unknown or unsettled and silently set to zero | R-06 hard reject. |
| Fully evidenced but unsettled fee with fixed future settlement | Deterministic defer only; bridge cannot pass; Sol re-review after final evidence. |
| `continuity_error > epsilon` or epsilon is not authoritative/pre-frozen | R-06 hard reject. |
| Nonclosing bridge is smoothed, spliced, or imputed | R-06 hard reject. |

## 9. Regression Review

| Finding | Regression target | Result |
| --- | --- | --- |
| F-01 | Silent correction, row drop, forward-fill, backfill, interpolation, nearest/date substitution, coercion, guessed values | No regression; all remain prohibited/hard reject. |
| F-02 | Provenance bypass, undeclared persistence, checksum-only authority, automatic artifact promotion | No regression; complete immutable parent/locator/version bindings and separate authorization remain required. |
| F-03 | Missing or contradictory R-01 through R-15 result semantics | No regression; rows retain exclusive pass/reject/defer, actor, audit record, state, and next permission. |
| F-04 | File/API order, non-comparable versions, unresolved same-instant ties | No regression; deterministic total order and hard rejection remain. |
| F-06 | Historical as-of rewrite, automatic status promotion, contract PASS implying probe eligibility, eligibility implying execution authority | No regression; states remain separate, actor-controlled, invalidating, and non-operational. |
| F-07 | FX auto-fill, nearest/carry/interpolation, inversion, repeated conversion, cutoff-invisible or latest revision used historically | No regression; all remain prohibited, with only the exact authority-bounded `stale_fx` defer. |

The revised formula creates no conflict with the matrix, state machine, or
defer rules. It contains no implicit approval of a source, transform, adjusted
NAV, backtest, strategy use, or Gate. It does not convert contract `PASS` into
packet admission or probe eligibility.

## 10. New Findings

New required findings: **0**.

No advisory finding is recorded. There is no remaining N-01 or F-05 revision
requirement.

## 11. State Machine And Permission Boundary

The contract and packet state machines remain separate. This review's `PASS`
is the independent design-review result for the exact candidate, but this
docs-only review window does not edit the contract's formal status field. The
recorded current state therefore remains:

```text
real_source_contract_status: REAL_SOURCE_CONTRACT_REVIEW_READY
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

Formal status closeout requires the later independent documentation window.
Even a formal `REAL_SOURCE_CONTRACT_APPROVED` state would only allow later
packet assembly and review. It would not admit a packet or make a probe
eligible. A later packet admission `PASS` could establish eligibility only;
eligibility would still require a separate bounded execution authorization.
No state automatically promotes another state.

## 12. Explicit Non-Approval Statement

This review does not approve AkShare, Eastmoney, Tushare, a local library, an
endpoint, or any real data source. It does not approve or submit a real-source
evidence packet. It does not authorize or execute a probe, frozen evidence
collection, transform, adjusted NAV construction, strategy input, factor
mining, optimization, shadow mode, production, real backtest, eligibility or
credibility change, or Gate unlock.

The only positive conclusion is that the contract design at `e2e11a1...`
passes this fourth independent static review. All downstream evidence and
execution decisions remain separate and blocked.

## 13. Read-Only Checks Actually Run

| Check | Purpose/result |
| --- | --- |
| `git show --no-patch --format=fuller e2e11a1...` | Confirmed exact candidate and title. |
| `git show --no-patch --format=%P e2e11a1...` | Confirmed exact parent `03a1024...`. |
| `git diff-tree --no-commit-id --name-status -r e2e11a1...` | Confirmed only contract and index changed. |
| `git ls-tree 03a1024... <three review paths>` and the same at `e2e11a1...` | Confirmed all three prior-review blob IDs are unchanged. |
| `git show 03a1024...:<third review>` | Read the complete controlling N-01 finding. |
| `git show e2e11a1...:<contract>` | Reviewed the exact contract, not working-tree content. |
| `git show e2e11a1...:<packet_index>` | Verified current states and non-approval boundaries. |
| `git diff 03a1024... e2e11a1... -- <contract/index>` | Reviewed the exact candidate revision. |
| `git diff --check 03a1024... e2e11a1... -- <contract/index>` | Found no whitespace errors. |
| `rg` over `git show` output for fee/value/gross/net terms | Found the canonical formula and no old `F_event_adjustment`, `V_post_accounted`, or standalone old `V_pre`. |
| `rg` over `git show` output for correction/fill/FX/provenance/as-of/state/permission terms | Confirmed the six closure regressions remain fail-closed. |
| `git status --short --branch` and `git diff --cached --name-status` | Identified and preserved unrelated working-tree changes; the initial index was empty. |

These were text-only checks. No prohibited operation or evidence-producing
command was performed.
