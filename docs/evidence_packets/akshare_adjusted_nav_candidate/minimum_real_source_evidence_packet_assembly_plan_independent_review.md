# Minimum Real-Source Evidence Packet Assembly Plan Independent Review

## 1. Final Verdict

**PASS_WITH_REQUIRED_CHANGES**

Required findings: **7** (3 High, 4 Medium). Advisory observations: **3** (Low).

This is an independent Sol design review of the exact assembly-plan commit
below. It does **not** approve the assembly plan, does **not** set
`ASSEMBLY_PLAN_APPROVED`, does **not** authorize assembly or probe execution,
does **not** submit a packet, and does **not** change any Gate or allowed flag.

```text
assembly_plan_status: ASSEMBLY_PLAN_REVIEW_READY
assembly_plan_approved: false
real_source_contract_status: REAL_SOURCE_CONTRACT_APPROVED
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
```

Formal plan approval, if ever granted, requires a later independent closeout
after every required finding is closed by a revised plan revision and a new
independent review of that exact revision.

## 2. Fixed Review Object

| Item | Fixed value |
| --- | --- |
| Assembly plan commit | `1cc0617e8c1d0cbe83fe151378b4ca98171427c4` |
| Title | `docs: expand real-source assembly plan audit matrix` |
| Parent | `5d6061b23d16ef15a4525d6071b3eee1aeec749b` |
| Reviewed file | `docs/evidence_packets/akshare_adjusted_nav_candidate/minimum_real_source_evidence_packet_assembly_plan.md` |
| Normative contract baseline | `e2e11a126210d84d47ffd8efd72955e9b68a9167` |
| Fourth independent contract review PASS | `d3c6966812cf269fae4c985082ca17b6f6d14d20` |
| Formal contract closeout | `ff24762ee35f81c4702eba4d2a27ca5021066c5b` |
| Memory closeout | `71f844d8f396bd3006660ce1d9c64c5156a24b31` |

Method:

1. Read the complete assembly plan from the fixed commit via `git show`, not
   the working tree.
2. Read the complete approved contract at the fixed baseline via `git show`.
3. Bidirectionally traced contract R-01 through R-15 to plan sections and back.
4. Independently recomputed state transitions; plan self-declarations were not
   accepted as proof.
5. Constructed and walked the required red-team failure paths.

No API, network, probe, scrape, download, sample, manifest, allowlist, NAV,
test, checker, pipeline, transform, model, or backtest was executed. No
`data/**` or `results/**` write. No contract, plan body, README, or memory edit.

## 3. R-01 Through R-15 Closure Matrix

Status meanings for this design review:

- `CLOSED`: plan fully and auditably lands the contract requirement for later
  assembly under this design.
- `PARTIALLY_CLOSED`: core controls present, but at least one required finding
  leaves an incomplete or weaker path.
- `OPEN`: plan does not land the requirement.

| Requirement | Design status | Trace (contract -> plan) | Trace (plan -> contract) | Residual |
| --- | --- | --- | --- | --- |
| R-01 source identity | CLOSED | Contract 3-5 / 4.1 / matrix R-01 -> plan R-01 L479-575 | Identity dossier, endpoint binding, Tier-1/2/3, hard reject, no defer | None required |
| R-02 license / terms | CLOSED | Contract 5 / matrix R-02 -> plan R-02 L578-655 | Method-permission matrix, omit=fail, secrets ban | None required |
| R-03 schema / parsing | CLOSED | Contract 5, 6.1 / matrix R-03 -> plan R-03 L659-729 | Field dictionary, lossless parse, no silent coercion | None required |
| R-04 NAV basis / identity | PARTIALLY_CLOSED | Contract 6, 6.1 / matrix R-04 -> plan R-04 L733-829 | Official unit NAV, business key, timestamps, event IDs | F-04: missing strictly-increasing valuation axis |
| R-05 distributions / reinvestment | CLOSED | Contract 7 / matrix R-05 -> plan R-05 L833-923 | Path exclusivity, no inferred reinvestment price, total-order fields | None required |
| R-06 splits / conversions / bridge | PARTIALLY_CLOSED | Contract 8.1 / matrix R-06 -> plan R-06 L927-1114 | Symbols, exclusive buckets, fee side, only residual/fee defer | F-05, F-06 |
| R-07 QDII chronology | PARTIALLY_CLOSED | Contract 10 / matrix R-07 -> plan R-07 L1118-1223 | Chronology inequalities, multi-calendar, no synthetic holiday NAV | F-02 |
| R-08 FX | PARTIALLY_CLOSED | Contract 11, 11.1 / matrix R-08 -> plan R-08 L1227-1340 | Mutual exclusive routes, stale_fx only defer, anti-double-count | F-03 |
| R-09 completeness / no-event | CLOSED | Contract 12 / matrix R-09 -> plan R-09 L1344-1433 | Full-interval or authoritative no-event; partial_sample_noncoverage | None required |
| R-10 revisions / as-of | PARTIALLY_CLOSED | Contract 9 / matrix R-10 -> plan R-10 L1437-1525 | Supersession, series separation, no manufactured visibility | F-02 language bleed at L1519 |
| R-11 checksum / provenance | CLOSED | Contract 4.1 / matrix R-11 -> plan R-11 L1529-1605 | Parent chains, locators, checksum not authority | None required |
| R-12 deterministic event order | CLOSED | Contract 9.1 / matrix R-12 -> plan R-12 L1609-1718 | 6-tuple key, precedence, non-comparable version fail-closed | None required |
| R-13 probe boundary | CLOSED | Contract 4.1, 13 / matrix R-13 -> plan R-13 L1722-1854 | Envelope, channels, cleanup, budgets, observation-only classes | None required |
| R-14 contract design review | CLOSED | Contract 14 R-14 / 15 / 18 -> plan R-14 L1858-1948 | Existing PASS on baseline cited; no packet admission claim | Assembly-plan PASS_WITH mapping is separate (F-01) |
| R-15 packet admission review | CLOSED | Contract 14 R-15 / 14.1 / 15.1 -> plan R-15 L1952-2040 | Independent only; open defer blocks; no execution authority | None required |

Aggregation / promotion design: **PARTIALLY_CLOSED** due to F-01 and F-03.

## 4. Required Findings

Findings are ordered by severity. All finding statuses are **OPEN**. This review
window does not close them.

### F-01 — High — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-01 |
| Severity | High |
| Required / advisory | required |
| Contract clauses | Contract 14 R-14; 15.1 (`PASS_WITH_REQUIRED_CHANGES` maps to blocking failure, never approval); plan subordination L19-20 |
| Plan lines | L100; L110; L141-142; L2094 |
| Evidence | L100 and L110 admit review outcomes `PASS`, `PASS_WITH_REQUIRED_CHANGES`, or `FAIL`. L110 allows the design reviewer to set only `ASSEMBLY_PLAN_APPROVED` or `ASSEMBLY_PLAN_REVIEW_FAILED`. There is no state or transition for `PASS_WITH_REQUIRED_CHANGES`. L141-142 map only "blocking design defect" to `ASSEMBLY_PLAN_REVIEW_FAILED` and "PASS" to `ASSEMBLY_PLAN_APPROVED`. L2094 requires "Exact plan commit review PASS" for approval, which conflicts with listing `PASS_WITH_REQUIRED_CHANGES` as a first-class review result without a non-approval landing state. |
| Failure scenario | An independent design review returns `PASS_WITH_REQUIRED_CHANGES`. An operator maps the non-`FAIL` outcome to `ASSEMBLY_PLAN_APPROVED`, or leaves the plan in an undefined intermediate state while treating it as approved for assembly authorization. |
| Impact | Automatic or informal promotion of a non-PASS design result into plan approval; later assembly authorization could proceed on a defective method. |
| Minimal revision | Explicitly map: `PASS` -> may enter `ASSEMBLY_PLAN_APPROVED` only by independent closeout; `PASS_WITH_REQUIRED_CHANGES` and `FAIL` -> `ASSEMBLY_PLAN_REVIEW_FAILED` (or a named non-approved state that is not assembly-eligible); forbid treating `PASS_WITH_REQUIRED_CHANGES` as approval. Align L100, L110, L141-142, and L2094. |
| Re-review condition | Revised plan commit shows exclusive, fail-closed mapping for all three review outcomes and no path from `PASS_WITH_REQUIRED_CHANGES` to approval or assembly authorization. |

### F-02 — High — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-02 |
| Severity | High |
| Required / advisory | required |
| Contract clauses | Contract 10; 14 R-07 objective pass and unknown/missing/ambiguous hard reject; 14 R-10 |
| Plan lines | L1163-1164; L1175-1177; L1209; L1519; L2234-2235 |
| Evidence | Objective pass at L1163 requires every record to satisfy `economic <= publication <= visible <= observation`. Deterministic-defer text at L1175-1177 softens missing historical first visibility to "hard reject for strategy claims" and "ineligible for `strategy_as_of_series`". L1209 and L1519 repeat strategy-only framing. Contract R-07 treats missing/ambiguous first visibility as hard reject of the requirement row, not as a performance-only partial pass. |
| Failure scenario | Page content is currently visible, but historical first-visible cannot be proved. Assembler marks R-07/R-10 "pass for performance_economic_series" and only blocks strategy_as_of, then later reuses the same packet admission for mixed consumers. |
| Impact | Residual look-ahead / manufactured-visibility path; weaker than contract objective pass; audit ambiguity between row reject and series-label restriction. |
| Minimal revision | State that missing historical `first_visible_datetime` is R-07 hard reject (`requirement_rejected` / packet review failed or incomplete path). Separately restate that strategy_as_of remains ineligible; do not imply R-07 can pass for performance-only when first visibility is absent. Align R-10 L1519 the same way. |
| Re-review condition | R-07/R-10 pass, reject, and scenario tables no longer contain a performance-only escape for missing first visibility; objective pass and hard-reject texts agree. |

### F-03 — High — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-03 |
| Severity | High |
| Required / advisory | required |
| Contract clauses | Contract 8.1.3 residual/fee defer; 11.1 stale_fx defer; 14 R-06/R-08 defer results; 14.1 matrix aggregation |
| Plan lines | L427-433; L1046-1062; L1280-1293; L1991-1993; L2055-2060; L2106-2115 |
| Evidence | Both deterministic defers require fixed future settlement/fixing facts and force `REAL_SOURCE_PACKET_INCOMPLETE` with no permission. Plan and contract both omit a deterministic post-deadline fallback: when the named settlement time or authoritative fixing window has passed and the named evidence is still absent, the defer has no automatic transition to hard reject or permanent incomplete with closed re-entry rules. L2106-2115 covers expiry of terms/plan/contract/eligibility, not expiry of an open R-06/R-08 defer condition. |
| Failure scenario | Defer is opened with a fixed settlement datetime. That datetime passes with no settlement evidence. Packet remains incomplete indefinitely, or an operator reinterprets silence as settlement failure of zero residual / nearest FX. |
| Impact | Indefinite defer parking; residual path to silent zero/nearest substitution under operational pressure; matrix_complete remains blocked only by process memory, not by an auditable time-triggered rule. |
| Minimal revision | For each defer code, add: if named settlement/fixing deadline passes without admissible evidence, independent Sol must record hard reject (or a single named permanent incomplete reason that still grants no permission and requires full re-inventory). Forbid interpreting post-deadline silence as zero residual, settled value, or nearest FX. |
| Re-review condition | R-06 and R-08 defer sections and section 11 revalidation table include deterministic post-deadline outcomes and forbid silent closure. |

### F-04 — Medium — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-04 |
| Severity | Medium |
| Required / advisory | required |
| Contract clauses | Contract 6.1 (valuation/economic datetimes strictly increasing under total event order for a single NAV identity); 16 hard rejections (non-monotonic time axis) |
| Plan lines | L754-759; L785-791; L821-829 |
| Evidence | R-04 hard reject catalogs nulls, duplicates, conflicts, silent fill, and date-only visibility substitution, but never requires a strictly increasing / non-monotonic valuation-time axis for a single NAV identity. |
| Failure scenario | NAV rows for one class arrive with valuation times out of total-order monotonicity but without exact business-key duplicates. Assembler accepts them because only duplicates are listed. |
| Impact | Non-monotonic NAV axis can pass R-04 under the plan text even though contract 6.1 hard rejects it. |
| Minimal revision | Add hard reject: non-monotonic / non-strictly-increasing valuation/economic datetimes under the total event order for one NAV identity. |
| Re-review condition | R-04 hard-reject catalog and scenario C/M rows explicitly include the contract 6.1 monotonicity rule. |

### F-05 — Medium — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-05 |
| Severity | Medium |
| Required / advisory | required |
| Contract clauses | Contract 8.1.2 share bridge (`Q_settled_cash_in_lieu`, `Q_settled_other_non_cash`, post-event share-equivalent quantities) |
| Plan lines | L952-977; L1092-1096 |
| Evidence | Share-bridge equation uses `Q_settled_cash_in_lieu` and `Q_settled_other_non_cash`, but the symbol table defines only cash/value terms `C_cash_in_lieu` and `V_non_cash`. Boundary text L1092 requires a corresponding post-share-equivalent quantity for cash-in-lieu, yet the symbols themselves are undefined, untyped, and not bound to entitlement dispositions. |
| Failure scenario | Assembler treats share-equivalent quantities as optional, invents them from cash/NAV, or omits them while still claiming the share bridge closes. |
| Impact | Share-bridge audit gap; cash-in-lieu / non-cash exclusivity harder to verify objectively. |
| Minimal revision | Define both symbols as post-event share-equivalent quantities derived only from authority settlement facts; bind them to exclusive dispositions; forbid inventing them from cash and NAV alone. |
| Re-review condition | R-06 symbol table and share bridge name, unit, source binding, and exclusivity for both quantities. |

### F-06 — Medium — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-06 |
| Severity | Medium |
| Required / advisory | required |
| Contract clauses | Contract 8.1.1 epsilon definition (`sum of 0.5 * q` over independently rounded legs; reviewer may not choose or enlarge) |
| Plan lines | L967; L1019; L1033; L2179 |
| Evidence | Plan states epsilon comes from authority rounding or a pre-frozen precision contract and that reviewers may not enlarge it (L2179), but omits the normative construction `sum(0.5 * q)` over declared independently rounded cash/NAV legs and the ban on per-event reviewer choice of q. |
| Failure scenario | Assembler or reviewer picks a convenient epsilon large enough to absorb a continuity residual that is not pure rounding. |
| Impact | Continuity residual can be smoothed into tolerance despite self-adversarial L2179 intent; weaker than contract 8.1.1. |
| Minimal revision | Restate contract epsilon construction and the no-per-event-enlargement rule inside R-06 frozen products and hard-reject catalog. |
| Re-review condition | R-06 epsilon text matches contract 8.1.1 construction and rejection conditions. |

### F-07 — Medium — Required — OPEN

| Field | Value |
| --- | --- |
| ID | F-07 |
| Severity | Medium |
| Required / advisory | required |
| Contract clauses | Contract 14 hard reject / incomplete distinction; 14.1 (hard-rejected row prevents `review_eligible`); 15.1 lifecycle |
| Plan lines | L150-157; L415-425; L2057-2058 |
| Evidence | Intake status `hard_rejected` (L420) says "Row cannot pass; packet fails or incomplete" without a deterministic choice between `REAL_SOURCE_PACKET_INCOMPLETE` and `REAL_SOURCE_PACKET_REVIEW_FAILED`, or a rule that author/custodian-visible hard_rejected items block custodian promotion to `REAL_SOURCE_PACKET_REVIEW_READY`. L2057-2058 restates that hard-rejected rows prevent `review_eligible`, but section 3.3 entry to review-ready (L155) only checks decision-record field completeness. |
| Failure scenario | Author self-flags hard_rejected evidence, custodian still moves the packet to review-ready because templates exist, and independent review is treated as a formality rather than blocked intake. |
| Impact | Hard-reject intake can be bypassed into review-ready; conflicts with contract 14.1 prevention of `review_eligible`. |
| Minimal revision | Map author/custodian `hard_rejected` to `REAL_SOURCE_PACKET_INCOMPLETE` until replaced; forbid custodian promotion to review-ready while any inventory row is `hard_rejected`; reserve `REAL_SOURCE_PACKET_REVIEW_FAILED` for independent Sol reject decisions. |
| Re-review condition | Intake catalog, lifecycle table, and aggregation rule share one exclusive mapping for hard_rejected vs independent requirement_rejected. |

## 5. Advisory Observations

### A-01 — Low — Advisory — OPEN

| Field | Value |
| --- | --- |
| ID | A-01 |
| Severity | Low |
| Required / advisory | advisory |
| Plan lines | L309-336; L335 |
| Observation | Plan introduces a `documentary` layer not named as a separate layer in contract 4.1. Parent-chain and authority rules appear sound, but future implementers may confuse documentary offline copies with `frozen_raw_evidence`. |
| Minimal revision | Explicitly state documentary is a subtype/label under raw/offline immutable copies and never a fourth promotable evidence class. |
| Re-review condition | Optional; not blocking alone. |

### A-02 — Low — Advisory — OPEN

| Field | Value |
| --- | --- |
| ID | A-02 |
| Severity | Low |
| Required / advisory | advisory |
| Plan lines | L185-186; L2046-2065 |
| Observation | Row-level R-01..R-14 PASS language is non-promoting and matrix_complete is correctly non-operational, but L185 says "Matrix incomplete until all rows pass" while matrix_complete also requires R-15. Harmless if read with L2049, but slightly easy to mis-skim. |
| Minimal revision | Say "R-01..R-15" consistently wherever matrix completeness is described. |
| Re-review condition | Optional. |

### A-03 — Low — Advisory — OPEN

| Field | Value |
| --- | --- |
| ID | A-03 |
| Severity | Low |
| Required / advisory | advisory |
| Plan lines | L327; L380-383 |
| Observation | Inventory `published_at` may be `not_supplied_by_authority` for documentary rows, while row/event provenance requires timezone-aware publication timestamps. The distinction is probably intended, but should be stated to avoid applying the inventory escape to NAV/event rows. |
| Minimal revision | Restrict `not_supplied_by_authority` to non-event documentary artifacts; forbid it for R-04..R-08/R-10/R-12 event rows. |
| Re-review condition | Optional. |

## 6. Red-Team Path Results

| Adversarial case | Deterministic plan outcome | Residual defect |
| --- | --- | --- |
| Two official versions, same publication time, different content | R-04/R-08/R-12 hard reject on conflict or non-comparable version / duplicate total key | None beyond ordinary evidence quality |
| Current page visible; historical first-visible unprovable | Intended hard reject / strategy ineligible | F-02 softens to strategy-claims language |
| Full NAV date sequence; holiday misread as missing | R-07: holiday creates no NAV point; missing vs holiday requires calendar evidence | Closed if calendars present; otherwise R-07 hard reject |
| QDII NAV, events, FX on three market calendars | R-07/R-08 require named calendars and cross-market mapping | Closed when evidence exists; undocumented mapping hard rejects |
| FX later revised changes historical bridge | R-08/R-10 revised_fx lineage; as-of by visibility; bridge invalidation | Closed |
| Cash-in-lieu in cash and residual | R-06 exclusive buckets hard reject | Closed; share-equivalent symbols still under-specified (F-05) |
| Non-cash both in holdings and V_non_cash | R-06 hard reject | Closed |
| Fee netted and also full F_event | R-06 hard reject | Closed |
| Authority "no event" but coverage gap | R-09 hard reject | Closed |
| Checksum same; source identity/license/retrieval incomplete | R-01/R-02/R-11 hard reject; checksum not authority | Closed |
| Defer condition expires without fallback | Incomplete only; no time-triggered hard reject | F-03 open |
| Single-row pass aggregated to packet/probe/Gate approval | Sections 3.5, 9, 10, 13.6 block auto-promotion | Closed for Gate/probe; F-01 residual on plan-review PASS_WITH |

## 7. State Recomputation

Independent recomputation from fixed commits and this review:

| State / flag | Required current value | Observed in plan commit | This review sets? |
| --- | --- | --- | --- |
| Assembly plan status | `ASSEMBLY_PLAN_REVIEW_READY` until formal closeout after PASS | `ASSEMBLY_PLAN_REVIEW_READY` | No; remains review-ready / not approved |
| Assembly plan approved | false | false | No; stays false under PASS_WITH_REQUIRED_CHANGES |
| Contract status | `REAL_SOURCE_CONTRACT_APPROVED` | Approved baseline cited | No change |
| Packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED` | Not submitted | No change |
| `read_only_evidence_probe_eligible` | false | false | No change |
| Backtest eligibility / credibility | blocked | blocked | No change |
| All allowed flags / `gate_unlock` | false | false | No change |

No automatic promotion from this review to `ASSEMBLY_PLAN_APPROVED`,
`assembly_authorized`, packet submission, probe eligibility, or Gate unlock is
valid.

## 8. Counts And Remaining Blockers

| Item | Count / value |
| --- | --- |
| Required findings | 7 OPEN |
| High required | 3 (F-01, F-02, F-03) |
| Medium required | 4 (F-04, F-05, F-06, F-07) |
| Advisory observations | 3 OPEN (A-01..A-03) |
| Assembly plan approved | false |
| Remaining blockers before assembly authorization | Close F-01..F-07 on a revised plan commit; new independent design review PASS; later separate assembly authorization |
| Remaining blockers before probe eligibility | Approved plan + assembly auth + submitted packet + independent R-01..R-15 PASS + no open defer |
| Remaining blockers before probe execution | Eligibility + separate bounded execution authorization |
| Gate / allowed flags | Remain false; out of scope |

## 9. Preserved Permission State

```text
ASSEMBLY_PLAN_REVIEW_READY
assembly_plan_approved: false
REAL_SOURCE_CONTRACT_APPROVED
REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible=false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed=false
optimization_allowed=false
shadow_allowed=false
production_allowed=false
gate_unlock=false
```

## 10. Only Next Step

Revise the assembly plan to close F-01 through F-07, freeze a new immutable
commit, and request a new independent Sol design review of that exact revision.
Do not assemble evidence, do not authorize a probe, and do not treat this
`PASS_WITH_REQUIRED_CHANGES` as plan approval.

## 11. Explicit Non-Actions

This review did not:

- call APIs or websites; probe, scrape, download, or import-validate;
- create samples, manifests, allowlists, or NAV products;
- run tests, checkers, pipelines, transforms, models, or backtests;
- write under `data/**` or `results/**`;
- modify the assembly-plan body, approved contract, contract reviews, README,
  or `docs/project_memory.md`;
- set `ASSEMBLY_PLAN_APPROVED`, probe eligibility, or any Gate/allowed flag.

## 12. Read-Only Checks Run

| Check | Result |
| --- | --- |
| `git show 1cc0617...:minimum_real_source_evidence_packet_assembly_plan.md` | Full plan reviewed (2322 lines) |
| `git show e2e11a1...:minimum_real_source_evidence_packet_contract.md` | Full contract reviewed |
| Parent of `1cc0617...` | `5d6061b23d16ef15a4525d6071b3eee1aeec749b` |
| Bidirectional R-01..R-15 trace | Completed; see section 3 |
| State recomputation | Completed; see section 7 |
| Red-team paths | Completed; see section 6 |

Post-edit hygiene for this review commit is recorded in the delivery note after
staging.

(End of report)
