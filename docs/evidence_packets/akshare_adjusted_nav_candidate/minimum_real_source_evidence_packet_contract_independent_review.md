# Minimum Real-Source Evidence Packet Contract Independent Review

## 1. Fixed Review Commit And Scope

This is an independent, static, adversarial contract-design review by Sol.
The fixed review object is:

| Item | Fixed value |
| --- | --- |
| Commit | `4bcb6179ef2b2a797940f6574004db5e96e3ee6e` |
| Title | `docs: define minimum real-source evidence contract` |
| Parent | `77462146ba756d54dc7f160ba8f36d4d5c6a31a4` |
| Contract blob | `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_contract.md` |
| Index blob | `docs/evidence_packets/akshare_adjusted_nav_candidate/packet_index.md` |

All line references below refer to the contract blob in the fixed commit, not
to a working-tree copy. Uncommitted changes, including `README.md`,
`docs/project_memory.md`, code, data, and results, are outside review scope.
No current real-source response or local data artifact was treated as evidence.

## 2. Final Conclusion

**PASS_WITH_REQUIRED_CHANGES**

The contract has a sound overall direction and strong non-approval boundaries.
It separates wrappers from authoritative publishers, isolates NAV identities,
requires historical visibility evidence, covers the major corporate-action and
QDII concepts, and keeps source approval, transform approval, adjusted NAV,
backtests, production, and Gate state outside a probe result.

It is not yet sufficient to authorize or design the future probe. Seven
required changes remain: five High and two Medium. All seven block future probe
eligibility because they affect deterministic interpretation, fail-closed data
quality, reproducibility, state transition authority, or objective admission.
This is not a systemic rejection of the contract architecture, so the result is
not `FAIL`; it is also not `PASS` because the changes are mandatory.

## 3. Itemized Acceptance Matrix

`Partial` means the direction is present but a blocking, objectively testable
condition is absent. Downstream permission in every row is the maximum granted
by this review, not an approval.

| # | Requirement | Required evidence or contract behavior | Pass condition | Rejection condition | Unknown behavior | Result | Downstream permission |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Source identity and authority | Legal provider/owner/publisher, exact endpoint or file, terms, version, schema, retrieval metadata, and wrapper-to-upstream mapping | Every claim maps to an admissible evidence ID and terms cover the exact method | Wrapper identity substitutes for publisher, or identity/terms/version/schema is absent or incompatible | Fail closed through packet incomplete/review failed | Pass | Packet drafting only after contract remediation and pass |
| 2 | NAV identity isolation | Exact official `unit_nav` identity and separate `acc_nav`, adjusted NAV, estimate, market price, and derived total-return identities | Basis, class, currency, field semantics, and output label are explicit | Generic `nav`, accumulated NAV, wrapper value, or derived series is relabeled as official adjusted NAV | Fail closed | Pass | No source, transform, NAV, strategy, or production approval |
| 3 | Distributions and reinvestment | Declaration/notice, record, ex/recognition, payment, publication, visibility, execution, cash/reinvestment path, fees/tax/rounding, and complete event coverage | Official semantics and complete enumeration/no-event proof exist; event application is deterministic | Missing path/price/currency/fee/tax/rounding/order or post-visible information enters an earlier as-of view | Fail closed, but same-instant tie behavior is underspecified | Partial: F-04 | No probe |
| 4 | Splits, conversions, and share classes | Split/consolidation/merge/conversion/class/code continuity, status, ratio, consideration, ordering, corrections, and before/after continuity | Exact class mapping plus an authoritative and reconcilable unit/NAV continuity bridge exists | Ambiguous direction/class/order or unexplained wealth discontinuity | Fail closed in general; continuity evidence is not expressly required | Partial: F-04, F-05 | No probe |
| 5 | QDII and no look-ahead | Separate economic, publication, first-visible, observation, decision, and execution times with calendars and actual-valuation/staleness rules | `economic <= publication <= visible <= observation`; strategy version visible by its cutoff; no synthetic holiday NAV | Date-only inference, observation substituted for visibility, stale/holiday point creation, or latest snapshot used historically | Fail closed | Pass | Documentary packet review only; no strategy eligibility |
| 6 | FX | Native/ledger currencies, mutually exclusive embedded-FX or conversion route, pair/direction/fixing/timezone/calendar/version/rounding, and one conversion journal | No second overlay; every rate is authoritative and visible by cutoff | Missing, stale, revised-late, substituted, or double-counted FX | Contract requests a rule but does not mandate reject/defer for all stale or missing cases | Partial: F-07 | No probe |
| 7 | Completeness and no-event proof | Exact inception/common cutoff, full enumerability or authoritative no-event semantics, gap/migration reconciliation, and hard value/date quality rules | Full period can be enumerated; all observed values/dates meet explicit hard checks; no silent fill/substitution | Partial sample, missing period/event, duplicate, non-monotonic or non-positive value, fill/interpolation, or date substitution | Coverage unknown fails, but several row-quality outcomes are not defined | Partial: F-01 | No probe |
| 8 | Revisions and reproducibility | Immutable raw input, response/source identity, request/retrieval metadata, checksum/manifest, version lineage, before/after revisions, and row/event provenance | A frozen artifact can reproduce the observation and trace each normalized/candidate fact to raw bytes and evidence IDs | Destructive overwrite, current snapshot used as historical as-of, untracked normalization, or unverifiable response | Artifact authorization and storage behavior are underspecified | Partial: F-02 | No probe and no persistent evidence artifact |
| 9 | Future read-only probe boundary | Frozen endpoints, pilots/windows/call and byte caps, stop conditions, no mutation, no data/results/manifest/allowlist/NAV writes, separate network authorization, and no promotion | Exact envelope and separate execution authorization exist; only declared output/persistence occurs | Out-of-envelope request, source-side mutation, prohibited flow/write, hidden cache/log/temp persistence, or automatic promotion | Unknown request/schema/terms fail, but local persistence lifecycle is incomplete | Partial: F-02 | No probe; `read_only_evidence_probe_eligible=false` |
| 10 | State machine | Review-ready, not-submitted, incomplete, review-ready, failed, eligible, and approval states with actor, evidence, transitions, invalidation, and no bypass | Only named independent decisions move state; ambiguity fails closed; revisions revoke stale eligibility | Author self-approval, skipped review, undocumented transition, or implicit Gate unlock | General fail-closed intent exists; transition actor/evidence/revalidation is incomplete | Partial: F-06 | States remain blocked and unapproved |
| 11 | Acceptance matrix | For every requirement: evidence, pass, rejection, unknown behavior, decision actor, and minimum downstream permission | Every cell is objective, falsifiable, reproducible, and maps to evidence IDs | Open-text sufficiency judgment or missing unknown/downstream rule | Unknown must reject | Partial: F-03 | No packet admission or probe |

## 4. Findings

### F-01 - Row-Level Data Quality Is Not A Complete Hard-Rejection Contract

- **Severity:** High
- **Location:** contract lines 118-120, 146-149, 253-256, 299-307,
  327-332, and 384-406
- **Failure scenario:** A bounded response contains a zero or negative unit NAV,
  duplicate valuation dates, non-monotonic rows, a null inside the declared
  interval, or an adapter-interpolated/date-shifted row. The design says to
  inspect duplicates and rejects incomplete inception coverage, but does not
  make every listed condition a hard rejection. A reviewer could therefore
  record an observation and continue under an undocumented cleanup policy.
- **Violated contract goal:** Fail-closed inception-to-cutoff integrity and a
  probe that tests facts without filling contract gaps.
- **Minimum required revision:** Add explicit hard rejection for null/missing
  required fields, duplicate business keys or valuation dates unless an
  authoritative version rule resolves them, non-strictly-monotonic dates,
  non-finite or non-positive NAV/rate/ratio values where positivity applies,
  and any silent forward-fill, backfill, interpolation, nearest-date/date
  replacement, or row dropping. Define exact uniqueness and ordering keys.
- **Blocks future probe:** Yes.

### F-02 - Frozen Artifact, Provenance, And Undeclared Persistence Boundaries Are Incomplete

- **Severity:** High
- **Location:** contract lines 55-58, 81-101, 116-120, 148-149, 205-217,
  and 314-336
- **Failure scenario:** The separately authorized probe emits stdout while an
  HTTP client, wrapper, shell, notebook, or logger leaves raw payloads in a
  cache, temp directory, command history, or log. Conversely, ephemeral-only
  output disappears and cannot satisfy the contract's exact-response snapshot
  and later independent reproducibility requirements. If a later prompt allows
  a frozen artifact, the contract does not define mandatory raw bytes and
  headers, request identity, checksum/manifest, raw-versus-normalized layers,
  row/event lineage, or candidate/unverified labels.
- **Violated contract goal:** Immutable reproducibility, auditable provenance,
  bounded no-write execution, and prevention of candidate evidence being used
  as production evidence.
- **Minimum required revision:** Require the proposed design to declare every
  local output channel and persistence location, including cache/temp/log and
  cleanup behavior, with fail-closed detection of undeclared writes. Define two
  explicit modes: ephemeral inspection with no recoverable persistence, or a
  separately authorized frozen raw-evidence artifact at a named path. For the
  latter, require raw immutable bytes, response/request metadata, source and
  version identity, retrieval/observation time, checksum and manifest, and
  row/event provenance. Keep raw, normalized, and candidate outputs separated;
  prohibit normalization/derived output when it is outside the probe scope;
  label all probe evidence candidate/unverified and non-production.
- **Blocks future probe:** Yes.

### F-03 - The Contract Has No Normative Requirement-Level Admission Matrix

- **Severity:** High
- **Location:** contract lines 81-101, 339-377, and 379-406
- **Failure scenario:** Two independent packet reviewers agree that all section
  headings have material but disagree whether a document is "known" or a
  claim is sufficiently authoritative. The prose inventory and global hard
  rejection list do not map each atomic requirement to required evidence,
  objective pass, rejection, unknown behavior, decision actor, and exactly one
  minimal downstream permission. The packet could be admitted through a
  subjective completeness assertion that cannot be reproduced.
- **Violated contract goal:** Objective, falsifiable, reproducible independent
  admission with least-privilege progression.
- **Minimum required revision:** Add a normative acceptance matrix for every
  atomic requirement in sections 4-13. Each row must contain requirement ID,
  admissible evidence and evidence-ID mapping, objective pass condition,
  rejection condition, explicit unknown/missing/ambiguous result, decision
  actor, recorded decision evidence, and the sole downstream permission. Ban
  discretionary terms such as reasonable, sufficient, or as necessary unless
  accompanied by a measurable threshold.
- **Blocks future probe:** Yes.

### F-04 - Same-Instant Multi-Event Ordering Is Not Fully Deterministic

- **Severity:** High
- **Location:** contract lines 163-180, 184-196, 327-329, and 390-393
- **Failure scenario:** Two distributions, or a distribution, conversion, NAV
  valuation, and correction, share the same date or timestamp. The source does
  not supply intraday ordering. The contract asks for event ordering and split
  ordering relative to NAV/distributions, but does not require a total order
  across all event legs or a stable tie-break key. Wrapper row order can then
  alter entitlement, reinvestment units, or the selected version.
- **Violated contract goal:** Deterministic economic semantics, reproducibility,
  and no look-ahead.
- **Minimum required revision:** Require an evidence-backed total order for all
  same-instant NAV, distribution, reinvestment, split, conversion, correction,
  withdrawal, and supersession legs. Freeze precedence and a stable tie-break
  key. Reject the route when authoritative time/precedence cannot resolve an
  economically material tie; source or wrapper row order must never decide it.
- **Blocks future probe:** Yes.

### F-05 - Split/Conversion Evidence Does Not Require A Before/After Unit-NAV Continuity Bridge

- **Severity:** High
- **Location:** contract lines 184-201 and 290-297
- **Failure scenario:** An official notice identifies a reverse split ratio and
  class mapping, but the before/after unit quantities, compatible NAV basis,
  cash compensation, and effective valuation boundary do not reconcile. The
  listed evidence fields can be present while a cross-class splice creates an
  unexplained wealth jump.
- **Violated contract goal:** Share-class isolation and evidence-backed
  continuity across unit-count discontinuities.
- **Minimum required revision:** Require authoritative before/after unit and
  share-class identities, compatible pre/post NAV or pricing bases, effective
  boundary, ratio direction, all cash/fraction/fee/tax legs, and a deterministic
  reconciliation of the unit-NAV wealth bridge. Any unexplained residual,
  missing compatible valuation, or cross-class continuity gap must reject
  admission rather than be inferred by the probe.
- **Blocks future probe:** Yes.

### F-06 - State Transitions, Decision Records, And Revalidation Are Underspecified

- **Severity:** Medium
- **Location:** contract lines 339-377 and 430-459
- **Failure scenario:** A packet moves from not submitted to review ready, or a
  previously eligible source is corrected, its terms expire, or its endpoint
  version changes. The status vocabulary gives meanings and names some actors,
  but does not define the complete transition table, who records each
  transition, the required decision artifact, which transitions are illegal,
  or how eligibility is revoked and re-reviewed. `PASS_WITH_REQUIRED_CHANGES`
  also has no explicit operational mapping. The four allowed flags are asserted
  collectively rather than named in the current-state block.
- **Violated contract goal:** No skipped independent review, no implicit
  approval, deterministic fail-closed state, and no Gate unlock path.
- **Minimum required revision:** Add a transition table covering contract
  review-ready/failed/approved and packet not-submitted/incomplete/review-ready/
  failed/eligible states. For each edge, name the actor, prerequisite evidence,
  decision record, allowed next permission, and invalidating events. Map
  `PASS_WITH_REQUIRED_CHANGES` to a non-eligible blocking state until revision
  and independent re-review. Name and freeze
  `factor_mining_allowed=false`, `optimization_allowed=false`,
  `shadow_allowed=false`, and `production_allowed=false` throughout this stage.
- **Blocks future probe:** Yes.

### F-07 - Missing, Stale, And Revised FX Do Not Always Default To Reject Or Defer

- **Severity:** Medium
- **Location:** contract lines 264-278 and 397-398
- **Failure scenario:** A documented FX route specifies a stale-rate policy or
  lacks a fixing on a cross-market holiday. Because the contract requires a
  missing/stale rule but expressly rejects only undocumented or double-counted
  FX, the packet may admit carry-forward FX without a bounded staleness and
  as-of rule. A later revision may also overwrite the strategy's historical FX
  view.
- **Violated contract goal:** Fail-closed FX handling, no repeated/substituted
  conversion, and historical as-of integrity.
- **Minimum required revision:** State that missing, stale, non-positive,
  timezone-ambiguous, calendar-misaligned, or cutoff-invisible FX rejects or
  deterministically defers the affected observation by default. Permit an
  exception only when authoritative rules define the exact fixing, maximum
  staleness, cross-market calendar treatment, and as-of version selection.
  Preserve original and revised FX versions; prohibit forward-fill, nearest
  date, or latest-revision backfill into an earlier cutoff.
- **Blocks future probe:** Yes.

## 5. State Machine And Permission Boundary Recheck

The fixed commit correctly establishes that
`REAL_SOURCE_CONTRACT_REVIEW_READY` means only design-review readiness and that
`REAL_SOURCE_PACKET_NOT_SUBMITTED` means no actual source evidence exists. It
also requires an independent contract review, a later independent packet
admission review, and a separate bounded execution authorization. Packet
authors cannot self-assign probe eligibility, and probe success is not source
or Gate approval.

Because this review is `PASS_WITH_REQUIRED_CHANGES`, it does not satisfy the
contract's required independent `PASS`. Operationally, the seven required
changes must be treated as blocking: no actual packet admission, no probe
design or authorization, and no `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` transition
may occur until a revised contract receives a new independent `PASS`.
Under the fixed contract's own status definition at line 348, a completed
independent design review with blocking contract defects records
`REAL_SOURCE_CONTRACT_REVIEW_FAILED`. This status does not change the review
conclusion to `FAIL`; it records that this revision cannot advance and must be
revised and independently reviewed again.

Current permission state after this review is:

```text
real_source_contract_status: REAL_SOURCE_CONTRACT_REVIEW_FAILED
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

The contract's fail-closed intent for unknown, missing, ambiguous,
contradictory, or inadmissible packet evidence is accepted. F-06 remains
required because the complete actor/evidence/transition/revalidation table is
not normative.

## 6. Explicit Non-Approval Statement

This review does not approve AkShare, Eastmoney, Tushare, a fund manager route,
an endpoint, a file, a license interpretation, a source, a distribution or
conversion feed, FX, adjusted NAV, a total-return transform, a strategy input,
a real backtest, shadow mode, production use, or any Gate change.

`PASS_WITH_REQUIRED_CHANGES` does not authorize evidence intake, networking,
API access, scraping, endpoint probing, sample capture, package validation,
artifact persistence, transform execution, testing, backfill, or backtesting.
A successful future transport response would not promote any approval or Gate
state.

## 7. Allowed Validation Commands And Results

Only read-only Git/text checks were used for the fixed review. No checker,
pytest, pipeline, transform, third-party import, network request, probe, fetch,
or backtest was run.

| Command | Result |
| --- | --- |
| `git show --no-patch --format=fuller 4bcb6179ef2b2a797940f6574004db5e96e3ee6e` | Commit identity and title matched the fixed review object. |
| `git rev-parse 4bcb6179ef2b2a797940f6574004db5e96e3ee6e^` | Returned `77462146ba756d54dc7f160ba8f36d4d5c6a31a4`. |
| `git diff-tree --no-commit-id --name-status -r 4bcb6179ef2b2a797940f6574004db5e96e3ee6e` | Exactly the contract was added and `packet_index.md` was modified. |
| `git diff-tree --no-commit-id --check -r 4bcb6179ef2b2a797940f6574004db5e96e3ee6e` | Passed with no output. |
| `git show 4bcb6179ef2b2a797940f6574004db5e96e3ee6e:<path>` | Read both fixed commit blobs; working-tree copies were not used as the review baseline. |
| `git blame -n 4bcb6179ef2b2a797940f6574004db5e96e3ee6e -- <contract-path>` | Established fixed-blob line numbers used by findings. |
| `git grep -n <terms> 4bcb6179ef2b2a797940f6574004db5e96e3ee6e -- <fixed paths>` | Confirmed relevant fixed-commit terminology; no live source or data was searched. |

No file under `data/**` or `results/**` was created or modified by this review.
No manifest, allowlist, pilot NAV, sample, or real-source artifact was created.
