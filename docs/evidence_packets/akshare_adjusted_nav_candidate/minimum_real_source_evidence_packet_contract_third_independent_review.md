# Minimum Real-Source Evidence Packet Contract Third Independent Review

## 1. Fixed Commits And Scope

This is a third independent, static, adversarial review by Sol. The review
object and comparison are fixed to these Git objects:

| Item | Fixed value |
| --- | --- |
| First independent review | `a8cbd26bbde12e07184fd65b1df311f113cd9d50` |
| Second independent review | `a2ff393b62fb8d8472a283550f91ba98c5c53f9e` |
| Candidate revision | `2e29c62127d70bf873ed0deacdcc776e92d4dcba` |
| Candidate title | `docs: complete real-source contract revisions` |
| Expected and actual parent | `a2ff393b62fb8d8472a283550f91ba98c5c53f9e` |
| Contract | `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract.md` |
| Index | `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md` |

The original F-01 through F-07 findings and the second review's residual F-03
and F-05 text are the controlling closure baseline. Fixed content was read with
`git show`; the revision was reviewed with `git diff a2ff393... 2e29c62...`.
Working-tree changes, including `README.md`, `docs/project_memory.md`, code,
data, and results, are outside scope and were not used as evidence.

No probe, API or network request, fetch, scrape, import validation, checker,
pipeline, transform, test, backfill, sample creation, or backtest was run. No
`data/**` or `results/**` file was written.

## 2. Commit Fact Verification

| Check | Result |
| --- | --- |
| Parent of `2e29c62...` | PASS: exactly `a2ff393b62fb8d8472a283550f91ba98c5c53f9e`. |
| Candidate changed files | PASS: exactly the contract and `packet_index.md`. |
| First review report changed | No; blob remains `48ef32ddc0e51a76f1947e2d77e05cd2548d8aef`. |
| Second review report changed | No; blob remains `3d02e57797fbf36cc5d568faf4e8c71e58946518`. |
| Candidate contract status | `REAL_SOURCE_CONTRACT_REVIEW_READY`. |
| Actual packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED`. |
| Probe eligibility | `read_only_evidence_probe_eligible: false`. |
| Backtest states | `BACKTEST_ELIGIBILITY_BLOCKED`; `BACKTEST_CREDIBILITY_BLOCKED`. |
| Allowed flags | `factor_mining_allowed=false`; `optimization_allowed=false`; `shadow_allowed=false`; `production_allowed=false`. |
| Gate | `gate_unlock=false`. |

`REAL_SOURCE_CONTRACT_REVIEW_READY` means only that the fixed candidate can be
independently reviewed. It is not contract PASS or approval, does not assert
that a packet exists, and grants no source, probe, transform, adjusted NAV,
backtest, strategy, or Gate permission. This blocking review outcome does not
rewrite the fixed candidate blob.

## 3. Final Conclusion

**PASS_WITH_REQUIRED_CHANGES**

F-03 is `CLOSED`. F-05 is `PARTIALLY_CLOSED`. F-01, F-02, F-04, F-06, and
F-07 remain `CLOSED`. One new required finding, N-01, records a sign-placement
error in the otherwise complete general continuity equation. Because F-05 is
not closed and the new required finding count is one, this review cannot be
`PASS`.

The minimum revision is confined to the fee/tax side of the bridge: preserve
`F_event` as a non-negative holder cost and either compare
`V_pre + F_event_adjustment` with post-event holdings and consideration, or
keep the adjustment on the right and define it as the positive fee needed to
reconcile gross pre-event value. The contract must use one convention
consistently in symbol definitions, the equation, R-06, and hard-rejection
examples, then undergo another independent review. This report does not revise
the contract.

## 4. Seven-Finding Closure Matrix

| Finding | Severity | Closure | Third-review basis |
| --- | --- | --- | --- |
| F-01 | High | CLOSED | Missing/invalid/duplicate/non-monotonic data and all silent correction/fill paths still hard reject. |
| F-02 | High | CLOSED | Artifact layers, immutable provenance, parent hashes, locators, and separate persistence authorization remain explicit. |
| F-03 | High | CLOSED | R-01 through R-15 now have exhaustive pass/reject/defer results, actors, records, and result-specific next permissions. |
| F-04 | High | CLOSED | The six-field cross-event total order and fail-closed tie rules remain unchanged and deterministic. |
| F-05 | High | PARTIALLY_CLOSED | General consideration and exclusive buckets are complete, but the fee adjustment is placed on the wrong side of continuity. |
| F-06 | Medium | CLOSED | Separate contract/packet states, named actors, immutable decisions, invalidation, and re-review remain fail-closed. |
| F-07 | Medium | CLOSED | Missing/conflicting/cutoff-invisible FX rejects; only fully authority-bounded `stale_fx` may defer. |

## 5. R-01 Through R-15 Result Review

The matrix preamble makes row results mutually exclusive and distinguishes them
from formal contract and packet states. The table below records the third-round
result of checking each normative row. All reject decisions are made by the
independent Sol reviewer and require the row decision record; all non-defer
rows explicitly use `DEFER_NOT_PERMITTED`.

| Row | Pass result and next permission | Reject result | Defer result | Review |
| --- | --- | --- | --- | --- |
| R-01 | `requirement_passed`; evaluate R-02 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-02 | `requirement_passed`; evaluate R-03 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-03 | `requirement_passed`; evaluate R-04 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-04 | `requirement_passed`; evaluate R-05 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-05 | `requirement_passed`; evaluate R-06 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-06 | `requirement_passed`; evaluate R-07 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | Only fixed-authority `UNSETTLED_RESIDUAL`: `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`; named settlement evidence; Sol re-review; no permission | Structurally consistent; formula defect tracked under F-05/N-01 |
| R-07 | `requirement_passed`; evaluate R-08 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-08 | `requirement_passed`; evaluate R-09 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | Only authority-bounded `stale_fx`: `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`; named fixing evidence; Sol re-review; no permission | Consistent |
| R-09 | `requirement_passed`; evaluate R-10 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-10 | `requirement_passed`; evaluate R-11 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-11 | `requirement_passed`; evaluate R-12 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-12 | `requirement_passed`; evaluate R-13 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-13 | `requirement_passed`; evaluate R-14 only; no status promotion | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |
| R-14 | `requirement_passed`; only Sol may set `REAL_SOURCE_CONTRACT_APPROVED`; packet stays not submitted; consider R-15 only after later packet submission | `requirement_rejected`; `REAL_SOURCE_CONTRACT_REVIEW_FAILED`; packet stays not submitted | `DEFER_NOT_PERMITTED` | Consistent |
| R-15 | `requirement_passed`; only Sol may set `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`; no operation follows | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` | `DEFER_NOT_PERMITTED` | Consistent |

For R-01 through R-13, `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`
is the unchanged entry state of a hypothetical future submitted packet review,
not a state created by a row pass. The matrix says each pass only advances to
the next row and section 18 separately fixes the actual current packet at
`REAL_SOURCE_PACKET_NOT_SUBMITTED`. No current-state misstatement was found.

Unknown, missing, or ambiguous evidence cannot pass. Only the exact R-06 and
R-08 conditions may defer. Neither defer can become indefinite waiting,
nearest-value substitution, forward-fill, or silent pass: each names the
missing authoritative evidence, incomplete state, reason, re-review actor, and
prohibited permissions.

R-14 requires an independent PASS for the exact revision and a complete review
record. It does not approve a source or packet, does not make a probe eligible,
and does not change any Gate or allowed flag. Section 15.1 invalidates approval
after any named contract, schema, source, endpoint, evidence, FX, tool, config,
checker, commit, or provenance change and requires new independent review.

R-15 requires the approved exact contract, immutable packet, and independent
PASS of every mandatory record. Eligibility means only that a separate bounded
execution request may later be considered. It does not authorize network/API
access, writes, packet creation, or any operation; separate authorization,
frozen scope, output channels, limits, cleanup, and stop conditions remain
mandatory. The current actual value remains false.

The aggregation rule requires every mandatory R-01 through R-15 record to pass.
Any hard reject or either defer prevents `matrix_complete` and eligibility. A
row pass is not packet approval; `matrix_complete` is not source approval; and
no automatic promotion, circular authorization, implicit approval, or state
jump was found.

## 6. Continuity Formula, Dimensions, And Exclusive Classification

### Symbols And Dimensions

| Symbol | Contract unit/direction | Review |
| --- | --- | --- |
| `Q_pre` | pre-event shares | Complete |
| `NAV_pre` | `L / pre-event share` | Complete |
| `Q_post_retained` | post-event shares, including only retained fractions | Complete |
| `NAV_post` | `L / post-event share` | Complete |
| `r` | post-event shares / pre-event share; numerator and denominator explicit | Complete |
| `C_regular` | ordinary cash excluding cash-in-lieu, in `L` | Complete |
| `C_cash_in_lieu` | cash only for a fractional entitlement, in `L` | Complete |
| `V_non_cash` | non-cash fair value excluding retained fund shares, in `L` | Complete |
| `V_residual` | unsettled residual fair value in `L`, excluded from a passing bridge | Complete |
| `F_event` | non-negative holder fee/tax cost in `L` | Complete |
| `F_event_adjustment` | defined as `-F_event` | Unambiguous, but placed incorrectly in the equation |
| `FX_x` | `L / native_currency_x`, applied exactly once | Complete |
| `epsilon` | non-negative tolerance in `L`, authority-derived or pre-frozen | Complete |
| `L` | single bridge valuation currency | Complete |
| `T_bridge` | single authority-defined timezone-aware valuation boundary | Complete |

All multiplicative legs reduce dimensionally to `L`; the FX direction is
explicit and repeat conversion rejects. All value components must be valued in
the same `L` and at `T_bridge`. `epsilon` is fixed from authoritative rounding
increments or a versioned precision contract frozen before review.

### Formula Review

The fixed revision states:

```text
V_pre = Q_pre * NAV_pre

V_post_accounted = Q_post_retained * NAV_post
                 + C_regular
                 + C_cash_in_lieu
                 + V_non_cash
                 + F_event_adjustment

continuity_error = abs(V_pre - V_post_accounted)
```

The equation now covers ordinary cash, cash-in-lieu, and multiple non-cash
components; excludes `V_residual`; requires `continuity_error <= epsilon`; and
hard rejects excess error, incompatible units, unclear valuation, missing
provenance, double-counted fees, and unknown epsilon. Those repairs close the
second review's missing-consideration and fractional double-counting examples.

The fee placement remains wrong. Let a fee-bearing event have `V_pre=100 L`,
post-event holdings plus all consideration of `99 L`, and an authoritative
holder cost `F_event=1 L`. The intended net continuity is `100 - 1 = 99`.
The contract instead computes `V_post_accounted = 99 - 1 = 98` and
`continuity_error=2`, rejecting a bridge that reconciles exactly after cost.
Equivalently, if the post components total `100`, the formula reports an error
of `1` despite the separately paid fee. This is a sign-side error, not a unit
error. It can also encourage an inadmissible compensating amount in another
component.

With `F_event_adjustment=-F_event`, the consistent comparison is:

```text
continuity_error = abs((V_pre + F_event_adjustment)
                       - (Q_post_retained * NAV_post
                          + C_regular
                          + C_cash_in_lieu
                          + V_non_cash))
```

An algebraically equivalent convention may instead keep a positive fee term on
the right. Only one convention may be used, and fee netting inside another
component must remain prohibited.

### Exclusive Dispositions And Components

Every fractional/residual entitlement requires one unique `entitlement_id` and
exactly one of four buckets: retained fractional shares only in
`Q_post_retained`; cash settlement only in `C_cash_in_lieu`; other non-cash only
in `V_non_cash`; unsettled residual only in `V_residual`. `C_regular` excludes
cash-in-lieu, `V_non_cash` excludes retained fund shares, and missing IDs,
duplicate classification, omitted dispositions, and non-closing bucket totals
hard reject.

Every ordinary cash, cash-in-lieu, non-cash, fee, tax, and residual component
requires a unique `component_id`, type, amount or quantity, unit, valuation
source and timestamp, currency, checksum/provenance, and source event ID.
Repeated IDs/references, missing fields, and unclear valuation basis hard
reject. Multiple non-cash instruments are allowed only as independently
identified components valued at the common `T_bridge`.

The directed ratio bridge computes `Q_pre * r` at full precision before the
authority-defined allocation/rounding step. It records whole/fractional
allocation, share-equivalent settlement quantities, exact class mapping,
currency conversion evidence, and complete one-time allocation. Ratio
inversion, unknown rounding order, unmapped classes, non-closing quantities,
and smoothing hard reject.

## 7. Adversarial Scenario Results

| Scenario | Deterministic contract outcome | Review |
| --- | --- | --- |
| Cash-in-lieu also in `C_regular` | R-06 hard reject | Closed |
| Fractional shares both retained and cash-settled | R-06 hard reject | Closed |
| `V_non_cash` also in post holding | R-06 hard reject | Closed |
| `V_residual` inserted as settled value | R-06 hard reject; only fixed-authority unsettled state may defer outside the passing formula | Closed |
| Ratio direction absent/ambiguous | R-06 hard reject | Closed |
| Share classes cannot be mapped | R-06 hard reject | Closed |
| Values not in one currency | R-06 hard reject | Closed |
| FX applied twice | R-06/R-08 hard reject | Closed |
| `continuity_error > epsilon` | R-06 hard reject | Closed |
| Epsilon lacks authority/pre-frozen source | R-06 hard reject | Closed |
| Fee sign ambiguous or fee counted twice | R-06 hard reject | Closed as classification; formula sign-side defect remains N-01 |
| Duplicate `component_id` or component reference | R-06 hard reject | Closed |
| Missing `entitlement_id` | R-06 hard reject | Closed |
| Multiple non-cash components use different valuation times | Not all values are at `T_bridge`; unclear/incompatible valuation basis hard rejects | Closed |
| Authoritative holder cost of 1 L with post-event net value 99 L and `V_pre=100 L` | Current equation computes a 2 L error because it subtracts the cost on the post side | Blocking N-01/F-05 |

No listed adversarial case has a silent correction or implicit pass. The only
allowed defer remains the precisely bounded `UNSETTLED_RESIDUAL` case.

## 8. Regression Review

| Regression target | Fixed-revision evidence | Result |
| --- | --- | --- |
| F-01 data-quality hard rejection | Sections 6.1, 12, 14 R-03/R-04/R-09, and 16 prohibit missing/invalid values, duplicates, row drops, fill, backfill, interpolation, coercion, and preferred-value selection | No regression |
| F-02 frozen artifact and provenance | Sections 4.1, 13, 14 R-11/R-13, and 16 preserve layer separation, immutable hashes/parents/locators, output-channel controls, cleanup, and separate persistence authority | No regression |
| F-04 deterministic event order | Sections 7 and 9.1 retain the total key, authority-comparable versions, fixed precedence, UTF-8 event-ID tie-break, and fail-closed unresolved ties | No regression |
| F-06 states and revalidation | Sections 14.1 and 15.1 preserve named actors, records, only-next transitions, invalidation, fallback, and independent re-review | No regression |
| F-07 FX failure closure | Sections 11.1, 14 R-08, and 16 preserve hard rejects, bounded stale defer, as-of visibility, version lineage, and bans on carry/nearest/interpolation/inversion | No regression |

The new matrix and equation introduce no forward-fill, backfill, interpolation,
missing/stale FX completion, provenance bypass, historical as-of rewrite,
automatic status promotion, or implicit source/probe/Gate permission. N-01 is a
new equation correctness defect; it does not reopen the other five findings.

## 9. New Findings

### N-01 - High - Holder Fee Adjustment Is Applied To The Wrong Side

- **Failure scenario:** A bridge has `V_pre=100 L`, independently accounted
  post-event holdings and consideration of `99 L`, and a proven holder fee of
  `1 L`. Net wealth reconciles, but the contract subtracts the fee from the
  already-net post side and reports `continuity_error=2 L`.
- **Location:** Sections 8.1.1 and 8.1.4; R-06 depends on this equation.
- **Impact:** Valid fee-bearing events can never close under the stated
  convention, or another component can be distorted to compensate. The
  objective continuity predicate is therefore not economically closed.
- **Required change:** Keep `F_event` non-negative and frozen to provenance.
  Put `F_event_adjustment=-F_event` on the pre-event side, or use an equivalent
  positive fee term on the right. Align definitions, equation, R-06, and
  rejection examples; continue to prohibit fee netting or duplicate entry.
- **Closure test:** For `V_pre=100`, post holdings/consideration `=99`, and
  authoritative fee `=1`, the revised formula must produce zero error; entering
  the same fee in any consideration component must hard reject.

New required findings: **1**. No advisory finding is recorded.

## 10. State Machine And Permission Review

The contract and packet state machines remain separate. R-14 contract PASS can
only set `REAL_SOURCE_CONTRACT_APPROVED` through the independent reviewer and
complete immutable record; it cannot approve or create a packet and cannot
make a probe eligible. R-15 can set eligibility only after the exact approved
contract and actual immutable packet independently pass all requirements.

Eligibility is not execution authorization. It cannot trigger network access,
API calls, local writes, frozen artifacts, evidence packet creation, or any
other operation. A separate bounded authorization must still freeze endpoint,
method, scope, call/byte limits, output channels, temporary location, cleanup,
and stop conditions. No state automatically promotes another state.

The fixed candidate's actual project state remains:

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

## 11. Explicit Non-Approval Boundary

This review does not approve AkShare, Eastmoney, Tushare, a local library, an
endpoint, a data source, or any real evidence packet. It does not approve a
probe design or execution, frozen evidence collection, a transform, adjusted
NAV, total-return output, strategy input, factor mining, optimization, shadow
mode, production, a real backtest, eligibility/credibility, or Gate unlock.

No real evidence packet has been submitted or reviewed. The contract candidate
remains a review-ready design artifact only. Because the outcome is
`PASS_WITH_REQUIRED_CHANGES`, the contract is not approved and no downstream
permission follows.

## 12. Read-Only Checks Actually Run

| Check | Purpose/result |
| --- | --- |
| `git show -s --format=fuller 2e29c62...` | Confirmed exact candidate hash and title. |
| `git rev-parse 2e29c62...^` | Confirmed exact parent `a2ff393...`. |
| `git diff-tree --no-commit-id --name-status -r 2e29c62...` | Confirmed only contract and index changed. |
| `git ls-tree a2ff393... <review paths>` and `git ls-tree 2e29c62... <review paths>` | Confirmed both prior-review blob IDs are unchanged. |
| `git show a8cbd26...:<first review>` | Read the original seven-finding baseline. |
| `git show a2ff393...:<second review>` | Read the controlling residual F-03/F-05 findings and minimum revisions. |
| `git show 2e29c62...:<contract>` | Reviewed the exact candidate contract, not working-tree content. |
| `git show 2e29c62...:<packet_index>` | Verified the exact candidate status/non-approval boundary. |
| `git diff a2ff393... 2e29c62... -- <contract/index>` | Reviewed the exact second revision. |
| `git diff --check a2ff393... 2e29c62...` | No whitespace errors. |
| `rg`/`Select-String` over `git show` output | Located formal states, permissions, symbols, defer terms, and prohibited behaviors. |
| `git status --short --branch` and `git diff --cached --name-status` | Identified and preserved unrelated worktree changes; initial index was empty. |

These were text-only checks. No prohibited execution or evidence-producing
operation was performed.
