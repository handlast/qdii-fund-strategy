# Minimum Real-Source Evidence Packet Contract Second Independent Review

## 1. Fixed Review Commits And Scope

This is a second independent, static, adversarial review by Sol. The review
object is fixed to the following Git objects:

| Item | Fixed value |
| --- | --- |
| First independent review commit | `a8cbd26bbde12e07184fd65b1df311f113cd9d50` |
| First review title | `docs: review real-source evidence contract` |
| Revised candidate commit | `b8757749dcd275b13e06ebd435fc0c74687c5956` |
| Revised candidate title | `docs: revise real-source evidence contract` |
| Revised candidate parent | `a8cbd26bbde12e07184fd65b1df311f113cd9d50` |
| Contract | `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract.md` |
| Index | `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md` |
| First review report | `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract_independent_review.md` |

The original F-01 through F-07 text in the first review report, not a delivery
summary, is the controlling closure baseline. Contract and index content was
read with `git show`; the exact revision was read with `git diff` between the
two fixed commits. Working-tree changes to `README.md`, `docs/project_memory.md`,
code, data, results, and all other files are outside scope.

No real-source probe, API request, network access, fetch, scrape, import check,
checker, pipeline, transform, test, backfill, sample creation, or backtest was
performed. No `data/**` or `results/**` file was written or treated as evidence.

## 2. Commit Fact Verification

| Check | Result |
| --- | --- |
| Parent of `b875774...` | PASS: exactly `a8cbd26bbde12e07184fd65b1df311f113cd9d50`. |
| Files changed by `b875774...` | PASS: exactly the contract and `packet_index.md`. |
| First independent review changed by `b875774...` | No. |
| Revised blob contract status | `REAL_SOURCE_CONTRACT_REVIEW_READY`. |
| Revised blob packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED`. |
| Probe eligibility | `read_only_evidence_probe_eligible: false`. |
| Backtest states | `BACKTEST_ELIGIBILITY_BLOCKED`; `BACKTEST_CREDIBILITY_BLOCKED`. |
| Allowed flags | `factor_mining_allowed=false`; `optimization_allowed=false`; `shadow_allowed=false`; `production_allowed=false`. |
| Gate | `gate_unlock=false`. |
| Meaning of review-ready | Revised candidate is available for independent review only. It is not `PASS`, approval, packet admission, or probe authorization. |

The fixed candidate blob correctly declares `REAL_SOURCE_CONTRACT_REVIEW_READY`.
The result below is a blocking review outcome under section 15.1: the contract
itself says `PASS_WITH_REQUIRED_CHANGES` can never map to
`REAL_SOURCE_CONTRACT_APPROVED`. This report does not rewrite the fixed blob.

## 3. Final Conclusion

**PASS_WITH_REQUIRED_CHANGES**

Five findings are `CLOSED`, two are `PARTIALLY_CLOSED`, and none is `OPEN`.
No new required finding is added. F-03 and F-05 retain blocking residuals, so
the result cannot be `PASS`.

The revision is materially stronger and closes the data-quality, artifact,
event-order, state-revalidation, and FX defects. It is still not sufficient to
govern a future probe design or authorization because:

1. R-01 through R-13 give a rejection state even when each row's objective
   pass condition succeeds, so the normative matrix does not define an
   executable pass outcome; and
2. the split/conversion wealth equation omits general cash or other
   consideration and does not make `cash_in_lieu` and
   `residual_fraction_value` non-overlapping, so some conversion bridges are
   not uniquely or completely testable.

Minimum remediation is limited to those two original findings. After revision,
the exact new contract revision requires another independent review. No probe
design or execution authorization may advance before an independent `PASS`.

## 4. Finding Closure Matrix

| Finding | Severity | Closure | Binds future probe design or authorization? |
| --- | --- | --- | --- |
| F-01 | High | CLOSED | No residual from F-01. |
| F-02 | High | CLOSED | No residual from F-02. |
| F-03 | High | PARTIALLY_CLOSED | Yes. Matrix result semantics remain contradictory. |
| F-04 | High | CLOSED | No residual from F-04. |
| F-05 | High | PARTIALLY_CLOSED | Yes. Mixed-consideration bridge remains incomplete/ambiguous. |
| F-06 | Medium | CLOSED | No residual from F-06. |
| F-07 | Medium | CLOSED | No residual from F-07. |

### F-01 - High - Row-Level Data Quality Is Not A Complete Hard-Rejection Contract

- **Original failure scenario:** A response has zero/negative NAV, duplicate or
  non-monotonic dates, missing required values, or adapter-created fills/date
  shifts, yet an undocumented cleanup lets review continue.
- **Revision location:** Sections 6.1, 12, 14 R-03/R-04/R-09, and 16.
- **New rule:** Required identity and typed fields must be present and parseable;
  NAV, FX, ratios, and entitled shares are positive where applicable; authority
  ranges apply; time is strictly ordered; duplicate dates, business keys, event
  IDs, and same-version conflicts reject. Full inception-to-cutoff coverage or
  authoritative no-event proof is mandatory. Partial samples cannot prove
  coverage. Silent drop, fill, backfill, interpolation, date replacement,
  coercion, guessing, automatic correction, and preferred-value selection are
  expressly prohibited.
- **Falsifiable test:** Submit a packet with one duplicate valuation date, one
  unparsable timezone, and an inception gap hidden behind a partial sample.
  Sections 6.1, 12, and 16 require rejection; none can be cleaned or deferred.
- **Bypass path:** None found. An authority-documented correction must have a
  distinct immutable version and supersession lineage; it is not a cleanup
  exception.
- **Conclusion:** `CLOSED`.
- **Blocks future probe design/authorization:** No residual F-01 blocker.

### F-02 - High - Frozen Artifact, Provenance, And Persistence Boundaries Are Incomplete

- **Original failure scenario:** A nominally ephemeral probe leaves cache/temp/
  log/history artifacts, while an ephemeral-only response cannot later meet
  immutable reproducibility needs; raw, normalized, candidate, and production
  identities could be conflated.
- **Revision location:** Sections 4.1, 13, 14 R-11/R-13, and 16.
- **New rule:** `temporary_probe`, `frozen_raw_evidence`, `normalized_input`,
  and `candidate_output` are distinct. Temporary storage is confined to the
  named OS temporary directory, must be cleaned before authorization closes,
  and can never be packet evidence. Persistent freezing requires separate
  authorization and a named immutable root. Raw bytes, request/response
  metadata, checksums, source/retrieval/schema identities, parent-child hashes,
  tool/config/checker/commit versions, row/event locators, event IDs, revision
  lineage, and supersession are mandatory. Candidate output is unverified and
  non-production; a checksum does not promote it.
- **Falsifiable test:** Let an HTTP library write outside the declared temporary
  root, or submit checksum-only stdout as frozen evidence. Both are explicit
  rejection conditions and cannot become a packet.
- **Bypass path:** None found. Ephemeral inspection and persistent freezing are
  separate authorizations, resolving the prior logical conflict.
- **Conclusion:** `CLOSED`.
- **Blocks future probe design/authorization:** No residual F-02 blocker.

### F-03 - High - No Normative Requirement-Level Admission Matrix

- **Original failure scenario:** Reviewers can disagree about subjective
  completeness because atomic requirements lack evidence, objective pass,
  rejection, unknown behavior, actor, record, and one minimum permission.
- **Revision location:** Section 14 R-01 through R-15 and section 15.1.
- **New rule:** Fifteen mandatory rows now state required evidence, objective
  pass, rejection, unknown behavior, decision actor/record, result, and
  downstream permission. Unknown/missing/ambiguous evidence fails closed.
  R-14 permits packet assembly only after independent contract `PASS`; R-15
  permits only probe eligibility after independent packet `PASS`, still subject
  to separate execution authorization. Discretionary terms have no decision
  effect without an authority-backed numeric threshold.
- **Falsifiable test:** Make R-01 satisfy every objective pass condition. Its
  `Resulting state` cell still says `Packet incomplete/review failed`. The same
  defect exists in R-02 through R-07 and R-09 through R-12; R-08 adds defer but
  still does not name the pass state. Thus a conforming reviewer cannot record
  whether a passing atomic row remains under review or has passed without
  contradicting the row.
- **Bypass path:** Yes. A reviewer may treat the `Resulting state` cell as
  rejection-only commentary, but the heading is unconditional; another may
  apply it to a passing row. R-15's aggregate-pass rule does not repair the
  missing per-row pass result or decision-record state.
- **Conclusion:** `PARTIALLY_CLOSED`.
- **Blocks future probe design/authorization:** Yes.
- **Minimum required revision:** For every R-01 through R-15 row, make the
  result conditional and exhaustive, for example `pass -> <named row/result
  state>; reject -> ...; defer -> ... where allowed`. Keep the only downstream
  permission on aggregate R-15 pass as probe eligibility, with separate
  execution authorization still required. The matrix and section 15.1 must use
  the same named states.

### F-04 - High - Same-Instant Multi-Event Ordering Is Not Fully Deterministic

- **Original failure scenario:** Same-time distributions, conversions, NAV,
  and corrections can be ordered by wrapper/API row order, changing economic
  entitlement, reinvestment, or version selection.
- **Revision location:** Sections 7, 9.1, 14 R-12, and 16.
- **New rule:** Distribution entitlement/payment/reinvestment, split/
  consolidation, merger/conversion, FX fixing, NAV publication, correction,
  withdrawal, and supersession use one six-field ascending key. Timestamps are
  timezone-aware; source versions must be authority-comparable; event-kind
  precedence is fixed; the final event ID is compared as exact UTF-8 bytes.
  Missing keys, duplicate total keys, non-comparable versions, and unresolved
  material ties reject. File, API, pagination, insertion, dictionary, and
  wrapper order are forbidden. Historical as-of versions cannot be rewritten.
- **Falsifiable test:** Give a split, distribution, revision, FX fixing, and NAV
  publication the same normalized timestamps and version. Fixed event-kind
  precedence orders unlike kinds; stable unique event IDs order same kinds. A
  missing/duplicate ID or unresolved material tie rejects.
- **Bypass path:** None found. An alternative precedence is permitted only with
  authoritative evidence covering every affected type and must be frozen for
  the whole packet.
- **Conclusion:** `CLOSED`.
- **Blocks future probe design/authorization:** No residual F-04 blocker.

### F-05 - High - Split/Conversion Continuity Bridge Is Incomplete

- **Original failure scenario:** A notice has a ratio/class mapping but the
  before/after units, compatible NAV bases, cash compensation, and valuation
  boundary do not reconcile, allowing an unexplained wealth jump.
- **Revision location:** Sections 8, 8.1, 14 R-06, and 16.
- **New rule:** Pre/post NAV and shares, directed ratio, currencies, exact class
  identities, effective/publication/visible times, authority rounding increment,
  fixed aggregate tolerance, fees, tax, cash-in-lieu, fractional/residual legs,
  event/version identity, and provenance are mandatory. Incompatible basis,
  missing input, excess residual, ambiguous class, and nonclosing bridge reject;
  smoothing, inferred splice, imputed cash, and ratio inversion are prohibited.
- **Falsifiable test:** Use a merger with pre-event wealth 100, post-event units
  worth 80, and an authoritative general cash consideration of 20 that is not
  cash-in-lieu for a fraction. Section 8 requires `cash or other consideration`,
  but section 8.1's fixed equation has no general consideration term. The bridge
  either falsely rejects an economically closed event or relabels the 20 as
  `cash_in_lieu` without a rule. Separately, a fractional share paid in cash can
  be entered as both `cash_in_lieu` and `residual_fraction_value`, double
  counting the same economic leg because exclusivity is not defined.
- **Bypass path:** Yes. General merger/conversion consideration can be omitted,
  forced into a narrower field, or counted twice across the two fractional
  terms. The matrix's phrase `all consideration` conflicts with the narrower
  normative equation.
- **Conclusion:** `PARTIALLY_CLOSED`.
- **Blocks future probe design/authorization:** Yes.
- **Minimum required revision:** Define a complete, dimensional wealth equation
  for every in-scope split/merger/conversion form. Include separately identified
  general cash and non-cash consideration, or explicitly reject event forms the
  equation cannot represent. Define `cash_in_lieu`, cashed fractional shares,
  and residual fractional value so each economic leg is mutually exclusive and
  counted exactly once. State signs and units for all terms, then align R-06
  with that equation and its fixed tolerance.

### F-06 - Medium - State Transitions, Decision Records, And Revalidation Are Underspecified

- **Original failure scenario:** Packet or contract state can advance without
  a named actor/record, or stale approval can survive source, terms, endpoint,
  schema, history, FX, transform, config, checker, or commit changes.
- **Revision location:** Sections 14 R-14/R-15 and 15.1.
- **New rule:** `evidence_not_received`, `evidence_incomplete`,
  `candidate_unverified`, `review_eligible`, `approved`, and `rejected` each
  define entry actor, evidence/record, independent review, only next transition,
  invalidation/fallback, and re-review. Contract and packet state machines are
  separate. `PASS_WITH_REQUIRED_CHANGES` is blocking. Changes to all named
  source/tool/evidence identities invalidate approval and require independent
  re-review. All four allowed flags and both backtest blocks remain frozen.
- **Falsifiable test:** Change only the FX source or checker commit after packet
  approval. Section 15.1 immediately returns the packet to
  `candidate_unverified`, requires affected-row revalidation, and requires a
  new independent `PASS`; it cannot stay approved.
- **Bypass path:** None found for the original state-transition defect. The
  R-row result-cell issue is separately retained under F-03.
- **Conclusion:** `CLOSED`.
- **Blocks future probe design/authorization:** No residual F-06 blocker.

### F-07 - Medium - FX Missing, Stale, And Revised Values Do Not Fail Closed

- **Original failure scenario:** Missing or holiday-stale FX is carried forward
  without bounded authority rules, or a later revision overwrites the rate a
  historical strategy could see.
- **Revision location:** Sections 11.1, 14 R-08, and 16.
- **New rule:** Missing, non-positive, cutoff-invisible, conflicting,
  pair/direction/timezone/calendar/embedded-status ambiguous FX hard rejects.
  `stale_fx` alone may deterministically defer, and only with an authoritative
  fixing identity, maximum age in named market-calendar sessions, holiday rule,
  and as-of selection. Beyond the limit it rejects. Revised values preserve all
  versions and visibility. Forward/carry fill, nearest rate, interpolation,
  automatic pair inversion, latest-revision backfill, assumed no conversion,
  and double conversion are prohibited.
- **Falsifiable test:** On a cross-market holiday, offer the most recent fixing
  without an authority-stated maximum staleness and calendar rule. It cannot be
  used: the observation remains deferred only under the complete authoritative
  rule; otherwise it hard rejects. A later revised fixing cannot enter an
  earlier cutoff.
- **Bypass path:** None found. Deterministic defer is not a nearest-value fill
  and cannot create a strategy observation before an authoritative fixing is
  eligible.
- **Conclusion:** `CLOSED`.
- **Blocks future probe design/authorization:** No residual F-07 blocker.

## 5. Adversarial Failure Scenarios

| Scenario | Required outcome under revision | Review result |
| --- | --- | --- |
| Missing field, invalid timezone, negative NAV, duplicate event ID | Hard reject; no cleanup/defer. | Deterministic. |
| Partial sample labelled complete or no-event without authority proof | Hard reject. | Deterministic. |
| Probe cache survives outside declared temporary root | Observation invalid; cannot become evidence. | Deterministic. |
| Checksum-only stdout presented as packet | Reject; checksum cannot establish identity/admission. | Deterministic. |
| Same instant/version and same event kind, missing unique event ID | Hard reject; API order cannot break tie. | Deterministic. |
| Timezones differ but normalize to same instant | Remaining key fields decide; unresolved duplicate key rejects. | Deterministic. |
| Passing R-01 row | Matrix still names only incomplete/review-failed result. | Blocking ambiguity, F-03. |
| Conversion has 20 units of ordinary cash consideration | Required by prose, absent from equation. | Blocking incompleteness, F-05. |
| Fractional leg entered as both cash-in-lieu and residual value | Equation does not prohibit double counting. | Blocking ambiguity, F-05. |
| Missing or conflicting FX fixing | Hard reject. | Deterministic. |
| Stale FX without authoritative maximum/calendar rule | Cannot be admitted; reject/defer cannot become fill. | Deterministic. |
| Source/schema/config/checker changes after approval | Approval invalidates to candidate-unverified and requires re-review. | Deterministic. |

## 6. New Findings By Severity

No new required finding is added (`0`). The two blocking issues are residuals
of original F-03 and F-05 and are counted there, not duplicated as new findings.

No advisory finding is recorded.

## 7. Cross-Consistency, State Machine, And Permission Review

- The prose and R-01 through R-15 agree on fail-closed unknown, missing, and
  ambiguous evidence, except for the F-03 result-state contradiction.
- Hard reject and the sole deterministic defer are distinguishable: only
  `stale_fx` can defer, and it cannot become silent carry-forward.
- The lifecycle has no automatic approval, Gate transition, or operational
  execution transition. Contract review `PASS` alone can only permit packet
  assembly, not probe eligibility.
- Packet probe eligibility requires an approved contract plus independent
  aggregate packet `PASS`; even then a separate bounded authorization is
  required. The current result does not satisfy that path.
- Synthetic mechanics `PASS` remains test-only and does not approve a source,
  packet, transform, adjusted NAV, strategy input, or backtest.
- `candidate_output` is explicitly unverified and non-production. It is not
  named or promoted as `adjusted_nav`.
- The revised index at the review baseline says findings await independent
  review; it does not prematurely declare closure.
- No decision-effective use of `reasonable`, `sufficient`, `adequate`,
  `normally`, or `as necessary` was found; section 14 disables those terms
  unless an authority-backed numeric threshold is supplied.

The fixed candidate declares review-ready status only. Because this report is
not `PASS`, the normative operational outcome is blocking and cannot be
`REAL_SOURCE_CONTRACT_APPROVED`. The actual source packet remains not submitted
and probe eligibility remains false.

## 8. Explicit Non-Approval Boundary

This review does not approve or authorize:

- a real-source probe, network request, endpoint call, fetch, scrape, sample, or
  evidence freeze;
- AkShare, Eastmoney, Tushare, a fund manager route, an endpoint, a file, a
  publisher, a license interpretation, FX, or any other real source;
- an actual evidence packet or any candidate/normalized/frozen artifact;
- a transform, total-return output, adjusted NAV, strategy input, real
  backtest, factor mining, optimization, shadow use, or production use; or
- any Gate, eligibility, or credibility unlock.

The following remain fixed:

```text
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
transform_approval_status: not_approved
adjusted_nav_source_approved: false
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

## 9. Read-Only Checks Actually Run And Results

Only Git metadata/diff and text searches were run. Important results were:

| Read-only check | Result |
| --- | --- |
| `git rev-parse b875774...^` | `a8cbd26bbde12e07184fd65b1df311f113cd9d50`. |
| `git show -s --format=%H%n%P%n%s b875774...` | Fixed hash, one specified parent, title `docs: revise real-source evidence contract`. |
| `git diff-tree --no-commit-id --name-status -r b875774...` | Exactly two modified files: contract and index. |
| `git diff --name-status a8cbd26... b875774...` | Same exact two-file result. |
| `git diff a8cbd26... b875774... -- <contract>` | Reviewed exact contract revision: 331 insertions, 13 deletions. |
| `git diff a8cbd26... b875774... -- <index>` | Reviewed revision registration and status text. |
| `git diff --check a8cbd26... b875774... -- <two files>` | No whitespace error output. |
| `git show a8cbd26...:<first-review>` | Read original seven findings and minimum required revisions. |
| `git show b875774...:<contract>` | Read full fixed revised contract. |
| `rg` over the fixed contract blob | Located states, R-01 through R-15, rejection rules, event order, bridge, artifact/provenance, FX, and permission boundaries. |
| `git diff b875774...^ b875774... -- <first-review>` | No output; first review report unchanged by revision. |
| `git status --short --branch` and cached diff check | Existing unrelated dirty/untracked files observed; initial index empty; none treated as review input. |
| `git rev-list --left-right --count origin/master...HEAD` | `0 0` before this review commit. |

No pytest, checker, pipeline, transform, third-party import, source probe,
network call, fetch, scrape, backfill, sample generation, NAV generation, or
backtest command was run.
