# Minimum Real-Source Evidence Packet Assembly Plan

## Document Control

| Field | Value |
| --- | --- |
| Document class | docs-only assembly plan |
| Governing contract | `minimum_real_source_evidence_packet_contract.md` |
| Normative contract baseline | `e2e11a126210d84d47ffd8efd72955e9b68a9167` |
| Fourth independent review PASS | `d3c6966812cf269fae4c985082ca17b6f6d14d20` |
| Formal contract closeout | `ff24762ee35f81c4702eba4d2a27ca5021066c5b` |
| Formal contract status | `REAL_SOURCE_CONTRACT_APPROVED` |
| Prior assembly-plan commit | `1cc0617e8c1d0cbe83fe151378b4ca98171427c4` |
| Prior independent design review | `462966e1103f4be7af65bcf05d1ae67aa8a932f4` (`PASS_WITH_REQUIRED_CHANGES`) |
| Assembly plan status | `ASSEMBLY_PLAN_REVIEW_READY` |
| Assembly plan approved | false |
| Packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED` |
| Probe eligibility | `read_only_evidence_probe_eligible=false` |
| This revision class | `REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW` |

This plan is subordinate to the exact approved contract revision. If any
statement here is weaker or broader than that contract, the contract controls.
This plan does not assemble, collect, probe, transform, approve, or admit any
real evidence. Authoring or expanding this plan does not approve it. This
revision is a candidate only; it does not close review findings by itself and
does not self-assign `PASS`, `CLOSED`, or `APPROVED`.

### Frozen Non-Promotion State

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

This design must not automatically set probe eligibility and must not raise any
Gate or allowed flag. Contract approval is not source approval, packet
admission, probe authorization, transform approval, adjusted NAV approval,
backtest permission, or Gate unlock.

### Explicit Non-Actions

This plan does not call APIs or websites; execute probes, scrapes, downloads,
backfills, or import validation; create real samples, manifests, allowlists,
NAV files, or data products; run tests, checkers, pipelines, transforms, models,
or backtests; write under `data/**` or `results/**`; modify code, config, or
contract normative text; or treat contract approval as any operational approval.

### Pilot Scope Freeze

| Field | Frozen value |
| --- | --- |
| Pilot share classes | `012922`, `021842` |
| Coverage interval | verified inception/effective timestamp through one common declared cutoff |
| Route class | official unit NAV plus official corporate-action events |
| Rejected direct routes | Eastmoney through AkShare as direct adjusted NAV; Tushare `fund_nav` as sole total-return basis |

Any change to pilot codes, cutoff, route class, or rejected-route decision
invalidates this plan and any later packet that depended on it.

---

## 1. Purpose And Decision Boundary

### 1.1 Purpose

Define the minimum assembly method that a future, separately authorized packet
author must follow to produce an immutable real-source evidence packet that can
later enter independent packet admission review under contract sections 4
through 15 and requirements R-01 through R-15.

### 1.2 What Later Assembly Authorization May Allow

Only after this plan independently receives design-review `PASS`, a separate
formal plan closeout sets `ASSEMBLY_PLAN_APPROVED`, and a later explicit
assembly authorization exists may a packet author:

1. collect offline immutable documentary evidence already permitted by terms;
2. inventory every item with stable `evidence_id` bindings;
3. bind raw artifacts, checksums, provenance, and claim mappings; and
4. submit a frozen packet for independent admission review.

### 1.3 What Remains Forbidden Even After Assembly Authorization

- execute a live probe unless a still later separate probe execution
  authorization exists;
- create production NAV series, adjusted NAV, total-return indexes, or strategy
  inputs;
- run transforms, checkers, backtests, factor mining, optimization, shadow, or
  production flows;
- write to `data/**` or `results/**`;
- self-assign packet admission PASS or probe eligibility;
- silent correction, automatic fill, default-zero fees, look-ahead visibility,
  or double-counted FX.

### 1.4 Only Next Step After This Document

Independent Sol design review of the fixed commit that contains this revision
candidate. That review may return exactly one of `PASS`,
`PASS_WITH_REQUIRED_CHANGES`, or `FAIL`. No assembly, probe, or Gate action
follows from authoring. Authoring does not set any review outcome or approval
state.

---

## 2. Role And Permission Matrix

| Actor | May do | May not do | May set these states |
| --- | --- | --- | --- |
| Assembly-plan author | Draft/freeze this plan for design review; produce revision candidates after failed or required-change outcomes. | Approve plan; assemble real packet; set eligibility; clear hard reject; self-record design-review PASS or formal closeout. | `assembly_plan_draft` -> `ASSEMBLY_PLAN_REVIEW_READY` only. |
| Independent Sol design reviewer | Review exact plan revision; record exactly one of `PASS`, `PASS_WITH_REQUIRED_CHANGES`, or `FAIL`; later perform formal closeout only after `PASS` and only as a separate action. | Assemble evidence; probe; transform; Gate change; treat `PASS_WITH_REQUIRED_CHANGES` as approval; self-assemble and self-approve the same revision. | Outcome-mapped plan states in section 3.2 only; never Gate/probe flags. |
| Packet author | After separate assembly authorization, assemble and inventory evidence; self-classify draft materials against R-01..R-13; self-flag hard reject conditions found before review. | Self-pass any R-row; self-assign probe eligibility; invent missing semantics; promote packet to review-ready while any inventory row is `hard_rejected`; clear independent hard reject. | Draft materials only: `candidate_unverified` content and author intake statuses, not formal packet approval. |
| Packet custodian | Receipt-record submissions; verify decision-record fields exist; refuse promotion while any inventory row is `hard_rejected` or any open defer exists; move complete draft to `REAL_SOURCE_PACKET_REVIEW_READY` only when section 3.3 entry conditions hold. | Author-pass matrix rows; grant execution authority; invent evidence; clear hard reject without replacement inventory; treat `REVIEW_READY` as requirement passed. | `REAL_SOURCE_PACKET_NOT_SUBMITTED` receipt log; `REAL_SOURCE_PACKET_INCOMPLETE`; `REAL_SOURCE_PACKET_REVIEW_READY` only under section 3.3. |
| Independent Sol packet reviewer | Decide each R-01..R-15 row; set packet lifecycle under contract 15.1; expire open defers into hard reject when deadlines pass. | Author the packet; execute probe without separate execution authorization; raise Gate flags; auto-aggregate row pass into Gate. | `requirement_passed` / `requirement_rejected` / `requirement_deferred`; `REAL_SOURCE_PACKET_REVIEW_FAILED`; `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` only after R-15 PASS. |
| Probe operator | Only after packet admission PASS and separate bounded execution authorization, run frozen probe envelope. | Discover missing semantics; persist undeclared artifacts; promote outputs. | Observation labels only; never packet or Gate states. |
| Human execution authorizer | Issue separate bounded probe execution authorization naming operator, window, envelope. | Bypass packet admission; enlarge envelope silently; set Gate flags; approve assembly plan. | Authorization record only; does not set packet status. |
| Automatic process / tooling | Compute checksums, render templates, emit non-decision diagnostics. | Set any review outcome, formal state, eligibility, or Gate flag; clear hard reject; enlarge epsilon; substitute timestamps. | None of the formal states in section 3. |

No actor may skip a state, assign an unlisted state, reuse an earlier approval
for a changed revision, or treat `REVIEW_READY` as review passed, approved, or
execution eligible.

---

## 3. State Machines

Four layers are exclusive and non-interchangeable. Same English words must never
cross layers as automatic promotion.

| Layer | Formal states live here | May not auto-promote |
| --- | --- | --- |
| Plan | assembly-plan machine (section 3.2) | Packet, probe, Gate |
| Requirement | row result statuses (section 6 and each R-row) | Packet, probe, Gate |
| Packet | packet lifecycle machine (section 3.3) | Probe execution, Gate |
| Probe | eligibility and later execution authorization (sections 3.3, 10, 12) | Gate / allowed flags |

### 3.1 Contract-Design Machine

| State | Meaning | Entered by | Only next transition |
| --- | --- | --- | --- |
| `REAL_SOURCE_CONTRACT_REVIEW_READY` | Contract revision ready for independent design review. | Contract author with revision record. | Approved or failed by independent Sol. |
| `REAL_SOURCE_CONTRACT_REVIEW_FAILED` | Blocking contract defect. | Independent Sol. | Revise contract; return to review-ready. |
| `REAL_SOURCE_CONTRACT_APPROVED` | Exact revision passed independent design review and separate formal closeout. | Independent Sol PASS plus separate closeout only. | No packet or probe automatic transition. |

Current value: `REAL_SOURCE_CONTRACT_APPROVED` for baseline
`e2e11a126210d84d47ffd8efd72955e9b68a9167`.

### 3.2 Assembly-Plan Machine

| State | Meaning | Entered by | Fixed evidence | Preconditions | Invalidation | Only next transition |
| --- | --- | --- | --- | --- | --- | --- |
| `assembly_plan_draft` | Authoring in progress. | Assembly-plan author. | Working tree draft. | None. | N/A. | Freeze for design review. |
| `ASSEMBLY_PLAN_REVIEW_READY` | Exact revision ready for independent design review only. Does **not** mean review passed, approved, assembly-eligible, or probe-eligible. | Assembly-plan author via immutable commit. | Immutable plan commit hash. | Docs-only revision frozen. | Plan text change before review decision. | Independent Sol design review only. |
| `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` | Independent design review recorded `PASS` for the exact commit. Not approval. Not assembly-eligible. | Independent Sol design reviewer only. | Review document naming exact commit and `PASS`. | Plan was `ASSEMBLY_PLAN_REVIEW_READY`; no required findings open. | Plan text change; review withdrawal; superseding non-PASS review. | Separate formal closeout action only. |
| `ASSEMBLY_PLAN_REVISION_REQUIRED` | Independent design review recorded `PASS_WITH_REQUIRED_CHANGES`. Explicitly **not approved**, **needs revision**, and **not executable**. | Independent Sol design reviewer only. | Review document naming exact commit, outcome, and open required findings. | Plan was `ASSEMBLY_PLAN_REVIEW_READY`. | N/A while findings remain open. | Author revises plan to a new immutable commit and returns only to `ASSEMBLY_PLAN_REVIEW_READY` for a new independent review. Forbidden successors: `ASSEMBLY_PLAN_APPROVED`, `assembly_authorized`, any probe/packet execution state. |
| `ASSEMBLY_PLAN_REVIEW_FAILED` | Independent design review recorded `FAIL`, or a later revalidation hard-fails the plan design. Explicitly not approved and not executable. | Independent Sol design reviewer only. | Failed review record with finding IDs. | Plan was under design review. | N/A until replaced. | Author revises plan; return only to `ASSEMBLY_PLAN_REVIEW_READY` for new independent review. Forbidden successors: approval, assembly, probe. |
| `ASSEMBLY_PLAN_APPROVED` | Formal closeout after independent design-review `PASS` for the exact plan revision. | Independent Sol design reviewer performing a **separate** formal closeout action; never the same act as recording design-review PASS; never plan author, packet author, collector, or automatic process. | Closeout record naming exact plan commit, prior `PASS` review commit, and approval statement. | State was `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; no open required findings; plan bytes unchanged. | Any plan text change returns to `ASSEMBLY_PLAN_REVIEW_READY`. | Later separate assembly authorization may be requested; no packet yet. |
| `assembly_authorized` | Explicit later prompt authorizes assembly under approved plan. | Human authorization record, not this document. | Authorization naming approved plan commit and scope. | `ASSEMBLY_PLAN_APPROVED` still valid. | Authorization expiry/withdrawal; plan invalidation. | Packet author may assemble offline evidence only. |

#### 3.2.1 Exclusive Design-Review Outcome Mapping (F-01)

Exactly one review outcome is recorded per immutable plan commit. Outcomes and
landing states are unique and mutually exclusive:

| Design-review outcome | Immediate formal landing state | Approval? | Assembly eligible? | Probe eligible? | Who may set landing | Forbidden interpretations |
| --- | --- | --- | --- | --- | --- | --- |
| `PASS` | `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` | No | No | No | Independent Sol design reviewer | Not approval; not closeout; not assembly authorization |
| `PASS_WITH_REQUIRED_CHANGES` | `ASSEMBLY_PLAN_REVISION_REQUIRED` | No | No | No | Independent Sol design reviewer | Not soft PASS; not temporary approval; not stay-as-REVIEW_READY-as-if-passed |
| `FAIL` | `ASSEMBLY_PLAN_REVIEW_FAILED` | No | No | No | Independent Sol design reviewer | Not incomplete-but-usable; not probe path |

Rules:

1. Required findings not fully closed => plan must remain in
   `ASSEMBLY_PLAN_REVISION_REQUIRED` or return to that state after a non-PASS
   re-review. It must not enter `ASSEMBLY_PLAN_APPROVED`, probe eligibility, or
   any execution state.
2. Independent design-review `PASS` and formal closeout to
   `ASSEMBLY_PLAN_APPROVED` are two independent actions by an independent Sol
   design reviewer. Recording `PASS` never auto-sets approval.
3. Plan author, design-review author of the same revision when acting as author,
   packet collector, and automatic processes must not formally approve the plan.
4. `ASSEMBLY_PLAN_REVIEW_READY` means only that materials are submitted for
   review. It must never be used to express review passed, approved, or
   execution eligible.

Current value: `ASSEMBLY_PLAN_REVIEW_READY` for this revision candidate. This
document does not enter `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`,
`ASSEMBLY_PLAN_APPROVED`, or `assembly_authorized`. The prior review of
`1cc0617e8c1d0cbe83fe151378b4ca98171427c4` remains historical
`PASS_WITH_REQUIRED_CHANGES` evidence; this revision is a new candidate awaiting
a new independent review.

### 3.3 Packet Lifecycle Machine

| Lifecycle | Packet status | Entered by | Required record | Only next | Invalidation fallback |
| --- | --- | --- | --- | --- | --- |
| `evidence_not_received` | `REAL_SOURCE_PACKET_NOT_SUBMITTED` | Packet custodian. | Receipt log stating no packet. | `evidence_incomplete` after submission receipt. | None. |
| `evidence_incomplete` | `REAL_SOURCE_PACKET_INCOMPLETE` | Custodian, author self-flag, or independent Sol. | Missing/ambiguous/contradictory/`hard_rejected`/open-defer item list keyed to R-01..R-13. | `candidate_unverified` only after author **replaces** every listed incomplete or hard-rejected item with new fixed evidence IDs. | New unresolved defect stays incomplete. |
| `candidate_unverified` | No approval status; draft only. | Packet author. | Complete draft manifest, provenance chains, self-classification R-01..R-13; **zero** inventory rows with `hard_rejected`; no open formal defer. | `review_eligible` only after custodian verifies decision-record fields **and** confirms no `hard_rejected` rows and no open defer. | Any `hard_rejected`, missing record/provenance, or open defer -> incomplete. |
| `review_eligible` | `REAL_SOURCE_PACKET_REVIEW_READY` | Packet custodian, not author alone. | Immutable packet ID, matrix templates, approved contract revision, inventory free of `hard_rejected`, no open R-06/R-08 defer. | `approved` on independent PASS; `rejected` on independent fail. | Packet/contract change before decision -> unverified; any pre-decision hard_rejected discovery -> incomplete. |
| `approved` | `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` | Independent Sol packet reviewer only. | Independent PASS for R-01..R-15 and approved contract revision. | No automatic operational transition. Separate bounded execution request only. | Any source/schema/terms/endpoint/data/event/FX/transform/checker/config/commit/provenance change -> `candidate_unverified`. |
| `rejected` | `REAL_SOURCE_PACKET_REVIEW_FAILED` | Independent Sol packet reviewer only. | Failed decision record with requirement and evidence IDs. | `evidence_incomplete` after replacement inventory. | Remains rejected until resubmission receipt-recorded. |

Current value: `evidence_not_received` / `REAL_SOURCE_PACKET_NOT_SUBMITTED`.

#### 3.3.1 Four-Layer Status Separation (F-07)

| Layer | Status namespace | Meaning of "ready/pass" words | Auto-promotion forbidden to |
| --- | --- | --- | --- |
| Plan | `ASSEMBLY_PLAN_*` | `REVIEW_READY` = materials reviewable only | Packet, probe, Gate |
| Requirement | `requirement_passed` / `requirement_rejected` / `requirement_deferred` / intake statuses | Row pass is row-only | Packet approval, probe, Gate |
| Packet | `REAL_SOURCE_PACKET_*` | `REVIEW_READY` = packet reviewable only, not passed | Probe execution, Gate |
| Probe | `read_only_evidence_probe_eligible` and later execution auth | Eligibility is not execution | Gate / allowed flags |

`hard_rejected` is an **intake / requirement-layer** status. Mapping:

| Intake / decision status | Who may set | Immediate packet effect | May enter or remain `REAL_SOURCE_PACKET_REVIEW_READY`? | Independent requirement result | Formal packet status after independent decision |
| --- | --- | --- | --- | --- | --- |
| `hard_rejected` (author or custodian self-flag before independent decision) | Author or custodian | Packet must be or remain `REAL_SOURCE_PACKET_INCOMPLETE` until the row is replaced with new fixed evidence | **No** | Not yet a formal independent decision | Incomplete until replacement and re-inventory |
| `hard_rejected` discovered during independent review | Independent Sol | Blocks `matrix_complete` and eligibility | **No**; if already review-ready, independent Sol must move packet to failed or incomplete path per section 9 | Must become `requirement_rejected` | `REAL_SOURCE_PACKET_REVIEW_FAILED` when independent Sol rejects; never stay review-ready |
| `requirement_rejected` | Independent Sol only | Packet review failed path | No | Formal reject | `REAL_SOURCE_PACKET_REVIEW_FAILED` |
| `requirement_passed` | Independent Sol only | Row-level only | Does not alone create packet approval | Row pass | No automatic packet promotion |
| `requirement_deferred` | Independent Sol only for named defers | `REAL_SOURCE_PACKET_INCOMPLETE` | No | Formal defer | Incomplete; no permission |

Rules:

1. `hard_rejected` uniquely blocks requirement/packet review success. It must
   never be interpreted as soft pass, continue-as-ready, or review formality.
2. After any `hard_rejected` or `requirement_rejected`, the packet must not
   enter or remain in a state that can be read as passed.
3. `REVIEW_READY` (plan or packet) means only that materials may be submitted
   for independent review. It never means requirement passed, plan approved,
   packet admitted, or probe eligible.
4. Row-level pass must not auto-aggregate into packet approval, probe
   eligibility, or Gate unlock.
5. Author, collector, and automatic processes must not clear hard reject. Only
   replacement with new fixed evidence IDs plus custodian re-inventory, then a
   new independent review, may re-enter review-ready.

### 3.4 Gate And Allowed-Flag Machine

Outside this plan entirely. At every lifecycle and contract-design state:

```text
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

No packet, plan, probe, or R-row result may change these values.

### 3.5 Why No Automatic Promotion

| Step | Why it cannot auto-promote the next state |
| --- | --- |
| Contract PASS | Approves design only; no packet exists. |
| Assembly-plan design-review PASS | Records method review only; separate closeout still required for `ASSEMBLY_PLAN_APPROVED`. |
| `PASS_WITH_REQUIRED_CHANGES` | Lands only in `ASSEMBLY_PLAN_REVISION_REQUIRED`; never approval or assembly. |
| Assembly plan formal APPROVED | Approves assembly method only; no evidence collected. |
| Assembly authorization | Allows offline assembly only; not admission. |
| Packet submission | Author assertion only; independent review required. |
| Row-level R-01..R-14 PASS | Matrix incomplete until all of R-01..R-15 pass; still not execution authority. |
| R-15 PASS / probe eligible | Eligibility only; separate execution authorization still required. |
| Probe transport success | Observation only; not source approval or Gate unlock. |
| Checksum present | Integrity binding only; not authority, permission, or admission. |

### 3.6 Complete Transition Table (Plan / Requirement / Packet / Probe)

| Source state | Trigger | Actor | Required evidence | Target state | Audit record | Forbidden successor |
| --- | --- | --- | --- | --- | --- | --- |
| `assembly_plan_draft` | Freeze immutable commit | Plan author | Commit hash | `ASSEMBLY_PLAN_REVIEW_READY` | Commit + packet_index note | Approval, assembly, probe |
| `ASSEMBLY_PLAN_REVIEW_READY` | Design review `PASS` | Independent Sol design reviewer | Review doc + commit | `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` | Review verdict | Auto-approval, assembly |
| `ASSEMBLY_PLAN_REVIEW_READY` | Design review `PASS_WITH_REQUIRED_CHANGES` | Independent Sol design reviewer | Review doc + open findings | `ASSEMBLY_PLAN_REVISION_REQUIRED` | Finding register | Approval, assembly, probe, treat-as-PASS |
| `ASSEMBLY_PLAN_REVIEW_READY` | Design review `FAIL` | Independent Sol design reviewer | Failed review | `ASSEMBLY_PLAN_REVIEW_FAILED` | Failure record | Approval, assembly, probe |
| `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` | Separate formal closeout | Independent Sol design reviewer | Closeout naming PASS review + exact commit | `ASSEMBLY_PLAN_APPROVED` | Closeout record | Auto-assembly, probe, Gate |
| `ASSEMBLY_PLAN_REVISION_REQUIRED` or `ASSEMBLY_PLAN_REVIEW_FAILED` | New revision commit | Plan author | New commit addressing open findings as a revision candidate | `ASSEMBLY_PLAN_REVIEW_READY` | Revision crosswalk | Skip re-review; self-approve; self-mark findings CLOSED/PASS |
| `ASSEMBLY_PLAN_APPROVED` | Explicit assembly auth | Human authorizer | Auth record | `assembly_authorized` | Authorization | Probe, Gate |
| Inventory item incomplete / hard-rejected | Author or custodian flag | Author / custodian | Item list | `REAL_SOURCE_PACKET_INCOMPLETE` | Intake status | Review-ready while hard_rejected remains |
| Draft complete, zero hard_rejected, zero open defer | Custodian field check | Packet custodian | Manifest + templates | `REAL_SOURCE_PACKET_REVIEW_READY` | Custodian check | Author-only promotion; promotion with hard_rejected |
| Packet review-ready | Independent requirement pass all R-01..R-15 | Independent Sol packet reviewer | Decision records | `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` | R-15 PASS | Gate unlock; auto-execution |
| Packet review-ready | Independent requirement reject | Independent Sol packet reviewer | Failed row IDs | `REAL_SOURCE_PACKET_REVIEW_FAILED` | Reject record | Remain review-ready; author clear |
| Open named defer | Deadline passes without admissible evidence | Independent Sol packet reviewer | Defer record + clock evidence | `requirement_rejected` + packet incomplete/failed path per section 6.1 | Expiry audit | Silent pass; reset clock; return review-ready without new evidence |
| Probe eligible | Separate execution auth | Human authorizer + operator | Envelope auth | Execution observation only | Auth + observation class | Frozen raw auto-create; Gate |

---

## 4. Authority Hierarchy

| Tier | Admissible authority | May prove alone | Cannot prove alone |
| --- | --- | --- | --- |
| 1 | Fund manager, fund legal document, regulator, exchange, official disclosure archive, legal data publisher. | Identity, economics, timing, completeness, permission when the document itself grants it. | N/A for Tier-1 when complete. |
| 2 | Official vendor contract, schema, or manual naming upstream authority and supplied semantics. | Schema and transport semantics when upstream is identified. | Legal ownership, economic meaning, first visibility without Tier-1. |
| 3 | Transport library documentation or source code. | Transport and field mapping to already identified Tier-1/2 authority. | Economic semantics, completeness, permission, first visibility. |

Inadmissible: search snippets, unattributed mirrors, community posts, inferred
behavior, screenshots without source/version identity, successful HTTP alone,
wrapper label alone, multi-library agreement alone.

If AkShare or another library appears, the packet must separately identify legal
publisher, upstream endpoint, library role, library/package version, mapping
code/version, and any normalization. The library is transport or adapter, never
source owner.

---

## 5. Complete Artifact Inventory And Directory Layout

### 5.1 Design-Only Layout

Creating these directories or files is forbidden until a later assembly
authorization exists. They must not be created under `data/**` or `results/**`.

```text
docs/evidence_packets/akshare_adjusted_nav_candidate/
  packets/
    <packet_id>/
      PACKET_MANIFEST.md
      PACKET_MANIFEST.sha256
      inventory/
        evidence_inventory.csv
        evidence_inventory.sha256
        claim_to_evidence_map.md
        claim_to_evidence_map.sha256
      raw/
        <evidence_id>/
          meta.json
          payload.<original_ext|bin>
          payload.sha256
          request_identity.json
          request_identity.sha256
      normalized/                         # only if separately authorized
        <artifact_id>/
          meta.json
          payload.*
          payload.sha256
          parent_links.json
          parent_links.sha256
      candidate/                          # only if separately authorized
        <artifact_id>/
          meta.json
          payload.*
          payload.sha256
          parent_links.json
          parent_links.sha256
      coverage/
        reconciliation_table.csv
        reconciliation_table.sha256
        no_event_proof_index.md
      chronology/
        total_order_key_spec.md
        event_kind_precedence.md
      fx/
        currency_route_statement.md
        fx_observation_inventory.csv
      continuity/
        bridge_records.csv
        component_inventory.csv
        entitlement_inventory.csv
      matrix/
        R-01_decision_record.md
        R-02_decision_record.md
        R-03_decision_record.md
        R-04_decision_record.md
        R-05_decision_record.md
        R-06_decision_record.md
        R-07_decision_record.md
        R-08_decision_record.md
        R-09_decision_record.md
        R-10_decision_record.md
        R-11_decision_record.md
        R-12_decision_record.md
        R-13_decision_record.md
        R-14_decision_record.md
        R-15_decision_record.md
      provenance/
        row_event_provenance.csv
        row_event_provenance.sha256
        supersession_graph.csv
        supersession_graph.sha256
      probe_design/
        probe_envelope.md
        output_channel_declaration.md
        cleanup_procedure.md
      receipt/
        submission_receipt.md
        custodian_field_check.md
```

### 5.2 Naming Conventions

| Object | Rule |
| --- | --- |
| `packet_id` | `rsp_<pilot_scope>_<cutoff_yyyymmdd>_<utc_timestamp>_<short_hash>` |
| `evidence_id` | `ev_<component>_<publisher_slug>_<seq>`; stable for packet life |
| `artifact_id` | `art_<layer>_<seq>` for normalized/candidate children |
| Raw payload filename | Preserve original extension when known; else `.bin` |
| Checksum files | Adjacent `*.sha256` with one lowercase hex digest and basename |
| Decision records | Exactly `R-XX_decision_record.md` |

### 5.3 Artifact Layer Inventory

Contract 4.1 names three promotable content layers plus temporary probe. This
plan uses `documentary` only as a **label/subtype under immutable offline raw
copies**, never as a fourth promotable evidence class (A-01).

| Layer | Content | Retention | Required binding | Submitted packet alone? |
| --- | --- | --- | --- | --- |
| `temporary_probe` | Future read-only probe process state; transient raw response bytes while separately authorized process runs. | Only named OS temp dir, e.g. `%TEMP%\\real_source_probe\\<authorization_id>`. Removed before authorization closes. Never repository, `data/**`, `results/**`, undeclared cache, notebook/shell history, log, or undeclared temp. | Authorization ID and declared channel; no packet evidence ID. | No. |
| `frozen_raw_evidence` | Original immutable bytes, request identity, raw response headers/metadata under separate persistent-evidence authorization; **includes** offline legal/docs copies. Inventory may label a raw offline legal copy as `documentary` subtype, but the artifact remains raw immutable bytes under this layer. | Named immutable storage root outside temp; recorded in manifest; packet path `raw/`. | SHA-256, source identity, request identity or offline reference, retrieval/observation time, source/schema version, parent `evidence_id`. | Only as raw layer of later submitted packet; never alone. |
| `normalized_input` | Deterministic representation derived from frozen raw. | Separately authorized immutable root distinct from raw. | Child SHA-256, every parent raw SHA-256, transform/checker/config/commit, row/event locator, source event ID, source version. | Only with complete raw parent chain; not production data. |
| `candidate_output` | Unverified candidate observation or series. | Separately authorized immutable root distinct from raw and normalized. | Full parent chain. | Never without later independent admission decision; not production data. |

Boundary rules for the `documentary` label:

1. Documentary offline copies are stored and checksummed as
   `frozen_raw_evidence` (or design-time inventory references before assembly
   authorization). They are not a bypass around immutable raw evidence.
2. Documentary labels cannot promote content into `normalized_input` or
   `candidate_output` without separate authorization and parent raw chains.
3. Documentary copies cannot invent NAV, FX, event economics, or historical
   first-visible timestamps.
4. There is no documentary-only intermediate channel that can satisfy R-04..R-12
   without the required raw/event provenance fields.

### 5.4 Evidence Inventory Field Dictionary

Every inventory row must include:

| Field | Type / rule | Required |
| --- | --- | --- |
| `evidence_id` | Stable unique packet ID | yes |
| `source_component` | `unit_nav` \| `distribution` \| `split_conversion` \| `revision` \| `timing` \| `fx` \| `coverage` \| `terms` \| `probe_design` | yes |
| `publisher` | Legal or official publisher identity | yes |
| `title_or_dataset` | Document, endpoint, archive, file, or dataset name | yes |
| `official_reference` | Stable URL, endpoint identity, document number, or offline reference | yes |
| `version_identity` | Version, effective date, release ID, or explicit `not_versioned` explanation | yes |
| `published_at` | Publication datetime + timezone when supplied by authority; else, **only for non-event documentary artifacts**, `not_supplied_by_authority` (A-03). Forbidden for R-04..R-08, R-10, R-12 event/NAV/FX rows. | yes |
| `retrieved_at` | Retrieval datetime + timezone | yes |
| `scope` | Fund/share class, fields, event category, time period | yes |
| `local_artifact` | Offline packet path or `none` | yes |
| `sha256` | Lowercase hex for offline artifact; else `not_applicable` | yes |
| `claim_supported` | Narrow statement proved | yes |
| `limitations` | Missing periods/fields/classes/timestamps/revision/legal limits | yes |
| `intake_status` | See section 6 | yes |
| `layer` | `frozen_raw_evidence` \| `normalized_input` \| `candidate_output` (optional subtype label `documentary` only under raw) | yes |
| `authority_tier` | `1` \| `2` \| `3` | yes |
| `parent_evidence_id` | Parent evidence ID or `root` | yes for children |
| `parent_sha256` | Parent checksum or `root` | yes for children |
| `supersedes` | Prior evidence ID or `none` | yes |
| `superseded_by` | Later evidence ID or `none` | yes |

`published_at` must never be copied into `first_visible_datetime`, and must never
be used to derive historical first visibility unless a separate Tier-1 authority
evidence ID independently proves first visibility (A-03 / F-02).

### 5.5 PACKET_MANIFEST Field Dictionary

| Field | Requirement |
| --- | --- |
| `packet_id` | Stable immutable ID |
| `contract_baseline_commit` | Must equal `e2e11a126210d84d47ffd8efd72955e9b68a9167` unless contract re-approved |
| `assembly_plan_commit` | Exact plan commit used |
| `pilot_share_classes` | `012922`, `021842` |
| `common_cutoff` | Timezone-aware instant |
| `created_at` | Submission timestamp + timezone |
| `created_by` | Packet author identity |
| `received_at` | Custodian receipt timestamp |
| `received_by` | Packet custodian identity |
| `inventory_sha256` | Checksum of evidence inventory |
| `artifact_set_sha256` | Aggregate checksum of declared artifact set |
| `layer_summary` | Counts by layer; no raw values |
| `claim_map_sha256` | Checksum of claim map |
| `matrix_record_paths` | Paths to R-01..R-15 decision records |
| `packet_status` | Formal packet status only |
| `non_promotion_statement` | Explicit false flags for probe/Gate/allowed flags |

### 5.6 Row-Level / Event-Level Provenance Field Dictionary

| Field | Requirement |
| --- | --- |
| `row_or_event_id` | Stable locator within artifact |
| `business_key` | Component-specific business key |
| `source_event_id` | Authority-issued immutable ID |
| `source_identity` | Legal source identity |
| `source_version` | Immutable version key |
| `raw_sha256` | Parent raw artifact checksum |
| `byte_or_row_locator` | Byte offset, row number, or authority record pointer |
| `fund_legal_identity` | Legal fund identity |
| `share_class_identity` | Share-class identity |
| `field_identity` | Exact field name/basis |
| `numeric_value` | Parsed value or `not_numeric` |
| `numeric_scale` | Scale/decimal rule |
| `currency` | ISO or authority currency code |
| `economic_timestamp` | Timezone-aware; economic/valuation instant |
| `publication_timestamp` | Timezone-aware; authority publication instant |
| `visible_timestamp` | `first_visible_datetime`, timezone-aware; normative acceptance field; never auto-copied from publication, retrieval, file mtime, or current page content |
| `observation_timestamp` | Probe or retrieval observation time if applicable; never substitutes for first visibility |
| `event_kind` | One of total-order kinds |
| `event_kind_precedence` | Numeric precedence used |
| `total_order_key` | Full 6-tuple serialization |
| `supersedes` | Prior source event ID or `none` |
| `superseded_by` | Later source event ID or `none` |
| `transform_version` | For normalized/candidate only; else `not_applicable` |
| `checker_version` | For normalized/candidate only; else `not_applicable` |
| `config_version` | For normalized/candidate only; else `not_applicable` |
| `commit_version` | Repo commit for derived layer; else `not_applicable` |
| `parent_sha256_chain` | Ordered parent checksums to raw |
| `intake_or_decision_status` | Current status for this row/event |

### 5.7 Temporary Probe Versus Persistable Frozen Boundary

| Concern | Temporary probe product | Persistable frozen product |
| --- | --- | --- |
| Authorization | Separate bounded probe execution authorization | Separate persistent-evidence or normalization authorization |
| Location | Named OS temp only | Named immutable storage root in manifest |
| Lifetime | Deleted before authorization closes | Write-once retention for review/audit |
| Packet evidence ID | None | Required |
| Repository docs packet tree | No | Only under later assembly/persistent-evidence authorization; never `data/**` or `results/**` |
| Production input | No | No at this stage |
| Checksum meaning | Observation integrity only; still `candidate_unverified` | Provenance binding only; still not admission |

Automatic promotion is prohibited between temporary probe, frozen raw,
normalized input, candidate output, admission, and Gate.

### 5.8 First-Visible Evidence By Component (F-02)

`first_visible_datetime` is a **normative acceptance field** for every applicable
event/NAV/FX/revision record, not a strategy-only suggestion.

Normative chronology for every applicable record:

```text
economic_datetime <= publication_datetime <= first_visible_datetime <= observation_datetime
```

| Component | What first-visible must prove | Acceptable evidence class | Fail-closed when |
| --- | --- | --- | --- |
| Unit NAV | Earliest instant the exact NAV version was publicly visible to the market/consumer class claimed | Tier-1 archive/disclosure timestamp, authority visibility log, or pre-existing immutable snapshot regime bound to that version | Missing, unprovable, ambiguous source, timezone missing/ambiguous, or chronology break |
| Corporate-action / distribution / split / conversion | Earliest instant the exact notice/event version was publicly visible | Tier-1 notice archive publication+visibility proof for that version | Same as above; publication alone insufficient |
| FX observation | Earliest instant the exact fixing version was visible | Tier-1 FX publisher visibility or fixing release proof | Same; retrieval_at is not first-visible |
| Revision / correction | Earliest instant the correcting version was visible | Tier-1 correction notice visibility | Same; cannot inherit original visibility |
| Withdrawal | Earliest instant the withdrawal was visible | Tier-1 withdrawal notice visibility | Same |
| Superseding / replacement record | Earliest instant the replacement version was visible | Tier-1 replacement notice visibility | Same; cannot use superseded record's visibility for the new version |

Absolute bans:

1. `publication_datetime` must not automatically substitute for
   `first_visible_datetime`.
2. `retrieved_at`, file modification time, crawler time, and current page content
   must not manufacture historical first-visible.
3. Domestic holiday, overseas holiday, weekend, QDII delayed publication, and
   valuation lag must not relax the chronology inequalities.
4. Missing, unprovable, source-ambiguous, timezone-unclear, or order-conflicting
   first-visible is hard reject for the requirement row (R-07 and consuming
   R-04/R-05/R-06/R-08/R-10/R-12 as applicable). It is not a performance-only
   partial pass.
5. Strategy as-of remains separately ineligible without first-visible, but that
   series-label restriction does not allow R-07/R-10 to pass for
   `performance_economic_series` when historical first-visible is absent.
6. Deterministic defer for missing first-visible is **not permitted**. Only the
   named R-06 residual/fee and R-08 stale_fx defers exist in this plan; neither
   invents visibility.

---

## 6. Intake Status Catalog

| Status | Meaning | Packet effect | Who may set |
| --- | --- | --- | --- |
| `not_received` | Item absent | Incomplete | Custodian / author inventory |
| `received_incomplete` | Partial material; required bindings missing | Incomplete | Author / custodian |
| `received_candidate` | Author asserts completeness for that item | Still unverified | Packet author |
| `hard_rejected` | Objective hard-reject condition found before or during intake | Row cannot pass; packet **must** be `REAL_SOURCE_PACKET_INCOMPLETE` until the row is replaced; **blocks** custodian promotion to `REAL_SOURCE_PACKET_REVIEW_READY` | Author self-flag or custodian intake flag; independent Sol converts to `requirement_rejected` if still present at review |
| `defer_pending_named_evidence` | Only R-06 residual/fee defer or R-08 stale_fx, with complete defer record in section 6.1 | `REAL_SOURCE_PACKET_INCOMPLETE`; no eligibility; blocks review-ready and matrix_complete | Independent Sol only for formal defer |
| `accepted_for_review` | Custodian receipt-recorded with complete decision-record fields and zero hard_rejected / open defer | Reviewable; not passed | Packet custodian |
| `requirement_passed` | Independent Sol decision only | Row-level only; not packet approval | Independent Sol |
| `requirement_rejected` | Independent Sol decision only | `REAL_SOURCE_PACKET_REVIEW_FAILED` path | Independent Sol |
| `requirement_deferred` | Independent Sol decision only for named defer rows | Incomplete; no permission; subject to post-deadline hard reject | Independent Sol |

### 6.1 Allowed Deterministic Defer Only, With Mandatory Expiry (F-03)

| Defer code | Applies to | Condition | Result | Permission granted |
| --- | --- | --- | --- | --- |
| `continuity_deferred_pending_settlement` | R-06 only | `UNSETTLED_RESIDUAL` or fully evidenced unsettled holder fee/tax with fixed authoritative settlement identity/time/terms | `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE` | None |
| `fx_deferred_pending_authoritative_fixing` | R-08 only | `stale_fx` under exact authority-defined fixing, maximum staleness, calendar, and as-of rule | `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE` | None |

All other unknown/missing/ambiguous conditions are hard reject. Infinite defer,
silent extension, cyclic re-defer of the same facts, clock reset, and return to
review-ready without new fixed evidence are prohibited.

#### 6.1.1 Mandatory Defer Record Fields

Every formal defer decision record must include all of:

| Field | Rule |
| --- | --- |
| `reason_code` | Exactly one of the two codes above |
| `entered_at` | Timezone-aware instant when independent Sol entered the defer |
| `authoritative_basis` | Evidence IDs proving the named future settlement/fixing authority rule |
| `expected_resolution_event` | Named settlement event or named authoritative fixing identity |
| `deadline_or_expiry` | Timezone-aware instant or authority session boundary after which the named evidence must exist |
| `owner` | Named human owner for collecting the named evidence; owner cannot self-pass the row |
| `review_condition` | Exact condition independent Sol will re-evaluate |
| `source_version` | Source/version keys frozen at defer entry |

Missing any field => the defer itself is invalid and the row is hard rejected.

#### 6.1.2 Post-Deadline Deterministic Fallback

| Event | Actor | Deterministic outcome | Audit | Re-entry |
| --- | --- | --- | --- | --- |
| `deadline_or_expiry` passes and named admissible evidence is still absent | Independent Sol packet reviewer must record the transition; author/custodian/automation may only surface the clock fact, never close the defer as pass | Convert to `requirement_rejected` with reason `defer_expired_without_admissible_evidence`; packet becomes or remains non-eligible; if under independent review, set `REAL_SOURCE_PACKET_REVIEW_FAILED` or keep/return `REAL_SOURCE_PACKET_INCOMPLETE` with the reject row blocking matrix_complete | Expiry audit naming defer record, deadline, evidence still missing | Full re-inventory with **new** fixed evidence IDs and a **new** independent review; prior defer clock does not restart |
| Authoritative basis withdrawn/invalidated before deadline | Independent Sol | Immediate hard reject; do not wait for deadline | Withdrawal audit | Same re-entry as above |
| Expected resolution event cancelled or no longer applicable | Independent Sol | Immediate hard reject | Cancellation audit | Same re-entry |
| Named evidence arrives before deadline | Independent Sol re-evaluates only the deferred row and dependents | Pass or hard reject under ordinary row rules; never silent zero/nearest substitution | Re-evaluation decision record | If pass, other blocked rows may proceed; no auto eligibility |

During any open defer:

- no requirement, packet, probe, or Gate may pass on the deferred economics;
- residual must not be treated as zero;
- FX must not be nearest/interpolated/carried forward;
- packet cannot be `matrix_complete` or probe eligible.

---

## 7. Shared Scenario Catalog Legend

For each R-row, the following scenario codes are evaluated:

| Code | Meaning |
| --- | --- |
| N | Normal complete admissible evidence |
| M | Missing required evidence |
| A | Ambiguous identity/semantics/time/currency |
| C | Conflicting values under same key/version |
| R | Revision/correction with lineage |
| W | Withdrawal of prior record |
| S | Stale observation relative to cutoff or authority max age |
| D | Double counting or repeated economic inclusion |

If a scenario is not applicable to a row, the row states why.

---

## 8. Exhaustive R-01 Through R-15 Assembly Matrix

Common decision-record fields required for every row:

```text
requirement_id
evidence_ids_reviewed
reviewer_identity
review_timestamp_timezone
result: requirement_passed | requirement_rejected | requirement_deferred
cited_objective_condition
resulting_formal_state
contract_baseline_commit
packet_id_or_not_submitted
```

Terms such as "reasonable", "sufficient", "adequate", "normally", or "as
necessary" have no decision effect unless an authority evidence ID supplies a
numeric threshold used in the row.

---

### R-01 Source Identity

#### Contract mapping

Contract sections 3-5, 4.1; matrix R-01.

#### Input evidence required

- Legal publisher, data owner, publisher, source authority for each component.
- Relationship among fund manager, official disclosure platform, vendor,
  AkShare/other wrapper, and proposed endpoint.
- Exact endpoint/page/file/table/archive identifier, host, method, parameters,
  code/share-class format, pagination/export rules, response format.
- Source/API/schema/document version and method to bind each later response.
- Retrieval binding: retrieved_at, local artifact path or official reference,
  SHA-256 when offline.
- Wrapper mapping only as Tier-3 transport to already identified authority.

#### Authority source requirement

Tier-1 for ownership/publisher. Tier-2 allowed for schema only when upstream
named. Tier-3 never substitutes for authority.

#### Frozen products

| Product | Layer |
| --- | --- |
| Source identity dossier per component | raw (documentary subtype allowed) |
| Endpoint binding record | raw (documentary subtype allowed) |
| Wrapper mapping record if any | raw (documentary subtype allowed) |
| Inventory rows with authority_tier | inventory |

#### Checksum / provenance

Every offline identity document has `sha256`, `retrieved_at`, `version_identity`,
`publisher`, and inventory `evidence_id`. Claims must map to those IDs.

#### Objective pass

Every claimed source component has all bindings in contract sections 3-5 and
4.1.

#### Hard reject

- Wrapper substitutes for authority.
- Any identity/version/schema binding absent.
- Unknown legal publisher, upstream authority, endpoint/file identity, or source
  version.
- Secrets embedded in evidence.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

| Result | Formal state |
| --- | --- |
| pass | `requirement_passed`; lifecycle remains review-eligible/review-ready; no packet-status promotion |
| reject | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED` |
| defer | none |

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation conditions

Endpoint, host, method, publisher, version, wrapper mapping, or identity dossier
change; checksum mismatch; withdrawn authority document.

#### Re-review conditions

Replace affected evidence IDs; new independent R-01 decision. Unchanged
components may retain prior decisions only if their evidence IDs and claims are
unchanged and do not depend on changed artifacts.

#### Only next step by result

- Pass: evaluate R-02 only.
- Reject: packet author may only replace R-01 evidence through
  `evidence_incomplete`.
- Defer: none.

#### Scenario table

| Scenario | Assembly treatment |
| --- | --- |
| N Normal | Tier-1 publisher + exact endpoint + version + retrieval binding present. |
| M Missing | Missing publisher/endpoint/version/retrieval -> hard reject. |
| A Ambiguous | Two possible publishers or unclear wrapper-vs-authority role -> hard reject. |
| C Conflict | Same evidence_id claims two publishers or two endpoints -> hard reject. |
| R Revision | New source version creates new evidence_id/version key; supersedes prior; re-evaluate R-01. |
| W Withdrawal | Withdrawn identity document hard-rejects claims that depended on it. |
| S Stale | Not applicable as market-staleness; expired identity/version document is treated as missing/expired under R-02 if terms, else hard reject under R-01 if version no longer binds. |
| D Double count | Not economic double count; duplicate inventory rows for same claim without supersession -> hard reject as identity conflict. |

---

### R-02 License / Terms

#### Contract mapping

Contract section 5; matrix R-02.

#### Input evidence required

- Terms or license version and effective date.
- Permitted research access.
- Permitted local evidence retention.
- Redistribution/quotation limits.
- Attribution rules.
- Credential requirement and scope description only (no secret values).
- Rate limits, payment limits, automation rules.
- Explicit coverage of the exact proposed read-only method.

#### Authority source requirement

Tier-1 legal publisher terms, or Tier-2 official vendor contract that names
upstream and method scope.

#### Frozen products

Terms snapshot, effective-date record, method-permission matrix mapping each
proposed action to a terms clause evidence ID.

#### Checksum / provenance

Offline terms copy SHA-256; clause locators in claim map.

#### Objective pass

Terms explicitly permit the declared read-only method and declared retention.

#### Hard reject

Terms prohibit, expire, contradict, or omit the declared method; general website
access offered as proof of automated API/scrape/bulk pagination; secrets in
packet.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass: non-promoting `requirement_passed`. Reject:
`REAL_SOURCE_PACKET_REVIEW_FAILED`. Defer: none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Terms version change, expiry, method change, retention scope change.

#### Re-review

Submit current terms covering exact method; new R-02 decision.

#### Only next step

Pass -> R-03 only. Reject -> replace R-02 evidence via incomplete path.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Versioned terms explicitly allow read-only research access and local retention of evidence copies. |
| M Missing | No terms / no effective date / no method clause -> hard reject. |
| A Ambiguous | Terms silent on automation or retention -> hard reject (omit equals fail). |
| C Conflict | One clause allows research, another forbids bulk/API used by envelope -> hard reject. |
| R Revision | New terms version supersedes old; re-bind method matrix; re-evaluate R-02. |
| W Withdrawal | Terms withdrawn or account terminated -> hard reject until replacement terms. |
| S Stale | Expired terms -> hard reject. |
| D Double count | Not applicable to license economics; N/A for FX/NAV double count. Duplicate contradictory terms without precedence -> conflict hard reject. |

---

### R-03 Schema And Field Parsing

#### Contract mapping

Contract sections 5, 6.1; matrix R-03.

#### Input evidence required

Official field dictionary for every inspected field: name, type, unit, currency,
timezone, null markers, duplicate behavior, ordering, pagination termination,
error/no-data semantics.

#### Authority source requirement

Tier-1 or Tier-2 official dictionary. Tier-3 library docs only to map transport
fields to already documented official fields.

#### Frozen products

Field dictionary snapshot; parseability matrix; null/error semantic table.

#### Checksum / provenance

Dictionary artifact SHA-256; per-field claim map to evidence IDs.

#### Objective pass

Each required field parses exactly into its documented type/unit/timezone.

#### Hard reject

Missing required field; unparseable date/time/timezone/currency/number; schema
drift; silent coercion; guessed timezone/currency.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Schema version change, field rename/type change, null/error semantic change.

#### Re-review

New dictionary evidence; re-evaluate R-03 and dependent R-04..R-12 rows that
consume changed fields.

#### Only next step

Pass -> R-04 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Every required field has type/unit/timezone/null/error semantics and parses losslessly. |
| M Missing | Required field absent from dictionary or payload schema -> hard reject. |
| A Ambiguous | Date-only field used where datetime required; timezone omitted -> hard reject. |
| C Conflict | Same field name documented with two types/units -> hard reject. |
| R Revision | Schema revision creates new source_version; preserve old dictionary; re-parse under new version only for records bound to it. |
| W Withdrawal | Field retired without mapping -> hard reject for any claim still needing it. |
| S Stale | Using obsolete schema for new responses -> hard reject as version mismatch. |
| D Double count | Two fields representing same economic quantity both ingested without exclusivity rule -> hard reject under consuming row (R-04/R-05/R-08) and schema conflict here. |

---

### R-04 NAV Basis And Identity

#### Contract mapping

Contract section 6, 6.1; matrix R-04.

#### Input evidence required

- Exact fund code, legal fund name, share-class identity, class currency,
  inception/effective date, code/class changes.
- Proof the exact source field is official unit NAV, not legacy `nav`,
  accumulated NAV, cumulative NAV, adjusted NAV, estimated NAV, intraday
  estimate, market price, or wrapper-created value.
- Value unit, decimal/rounding, valuation date/economic datetime, valuation
  currency.
- Whether published RMB-class NAV already embeds portfolio FX effects.
- Publication and correction mechanism; which record establishes publication and
  first visibility.
- Endpoint range/pagination/max window/duplicate/no-data semantics.
- Immutable version key or snapshot method.

Business key exactly:

```text
(source_identity, source_version, fund_legal_identity, share_class_identity,
 valuation_datetime, nav_field_identity, currency)
```

Required fields: fund/share-class identity, field identity, numeric value,
numeric scale, currency, valuation/economic datetime with timezone, publication
datetime with timezone, first-visible datetime with timezone, source version,
source event ID. `unit_nav` strictly greater than zero when present.

#### 4.4.1 NAV Monotonicity Axis (F-04)

For one NAV identity
`(source_identity, fund_legal_identity, share_class_identity, nav_field_identity, currency)`
the normative monotonicity axis is:

| Axis element | Definition |
| --- | --- |
| Primary sort field | `valuation_datetime` / economic datetime of the NAV point |
| Data type | Timezone-aware datetime instant, not date-only when intraday order matters |
| Timezone | Explicit IANA or authority offset; missing timezone hard rejects |
| Market calendar | Named China A-share calendar plus any overseas calendars required for the QDII class; calendars are evidence IDs, not implied |
| Sort key within same valuation instant | Total event order from R-12 / contract 9.1: `(economic_timestamp, publication_timestamp, visible_timestamp, source_revision_or_version, event_kind_precedence, stable_source_event_id)` |
| Monotonicity rule | Across successive **distinct valuation economic points** for one NAV identity, `valuation_datetime` must be **strictly increasing**. Within one valuation economic point, multiple versions are ordered by the total event order and supersession graph; they are not additional points on the valuation axis |
| Non-decreasing exception | None for distinct valuation points. Equal `valuation_datetime` values are allowed only as multiple versions of the same economic point with comparable version keys and exclusive supersession; otherwise hard reject |

Field separation (must not mix):

| Field | Role on monotonicity |
| --- | --- |
| economic / valuation datetime | Defines the NAV point on the axis |
| publication time | Version visibility/order only; not a substitute valuation axis |
| first-visible time | As-of and chronology only; not a substitute valuation axis |
| observation time | Probe/retrieval only; never a valuation axis |

Same valuation date, multi-version rules:

1. Preserve all versions; no destructive overwrite.
2. Version order uses total event order and supersession edges.
3. Conflicting same-key same-version values hard reject.
4. Non-comparable version labels hard reject.

Holiday / suspension / no actual valuation:

1. Domestic or overseas holiday with no actual valuation creates **no** NAV
   point.
2. Suspension with no valuation creates no NAV point.
3. Fabricating a carry-forward or holiday NAV to keep the axis continuous is hard
   reject.
4. QDII cross-market calendars: a valuation point exists only when the authority
   valuation rule says a valuation occurred; missing calendar mapping hard
   rejects rather than inventing points.

Hard reject when: axis field missing; times not comparable; duplicate business
keys with conflicting content; non-strictly-increasing distinct valuation
datetimes; version relation unclear; holiday/suspension synthetic points.

#### Authority source requirement

Tier-1 official unit NAV publisher or authoritative route traceable to it.

#### Frozen products

Unit NAV identity block per pilot class; field-basis attestation; embedded-FX
statement; row business-key spec; monotonicity axis declaration.

#### Checksum / provenance

Identity docs and dictionary SHA-256; later rows bind raw SHA-256 and source
event ID.

#### Objective pass

The field is official unit NAV for exactly one legal share class/currency/basis,
and the NAV identity's valuation/economic datetimes are strictly increasing under
the total event order for distinct valuation points.

#### Hard reject

Generic/accumulated/adjusted/estimated/market value used as unit NAV; identity
unclear; null/blank/invalid/non-finite; value outside documented scale; duplicate
business keys; duplicate valuation datetimes for identity without versioned
supersession; non-monotonic / non-strictly-increasing valuation/economic
datetimes under the total event order for one NAV identity; duplicate source
event IDs; conflicting same-key values; silent drop/fill/interpolation/timezone
assumption/guessed currency/preferred-value selection; date-only
publication/first visibility substituted from `nav_date` or `ann_date` alone;
`published_at` or observation time used as first-visible; synthetic holiday or
suspension NAV points.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Field identity change, class currency change, embedded-FX status change, code
change without continuity, schema change, calendar mapping change.

#### Re-review

New R-04 and dependent R-06/R-07/R-08/R-09/R-10/R-12 as affected.

#### Only next step

Pass -> R-05 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Official unit NAV field for one class/currency/basis with full timestamps, event IDs, and strictly increasing valuation axis. |
| M Missing | Missing class, currency, basis, timestamps, event ID, embedded-FX statement, or monotonicity axis field -> hard reject. |
| A Ambiguous | Field labeled only `nav`; class A/C unclear; RMB embedding unclear; timezone missing -> hard reject. |
| C Conflict | Two different unit NAV values same business key/version; or reverse valuation order without supersession -> hard reject. |
| R Revision | Authority correction with new source_version and supersedes; both values preserved; as-of uses visibility; version order uses total event order, not a second valuation point. |
| W Withdrawal | NAV record withdrawn; preserve withdrawn marker; cannot silently delete; strategy as-of excludes after withdrawal visibility only per authority rule; missing rule -> hard reject. |
| S Stale | Not FX-stale; using current table as historical first visibility -> hard reject under R-07/R-10. |
| D Double count | Using unit NAV plus a second adjusted/estimated NAV in same ledger slot -> hard reject. |

#### Worked monotonicity cases

| Case | Expected outcome |
| --- | --- |
| Normal consecutive valuation days with increasing economic datetimes | Pass axis check |
| Duplicate business key, identical content, same version | Hard reject as duplicate key |
| Same valuation datetime, two versions with supersedes | Ordered by total event order; one current head |
| Valuation datetime reverse order for same identity | Hard reject non-monotonic axis |
| Revision inserts corrected value for prior date with new version | Preserve both; do not reorder other dates off axis |
| Holiday with no valuation | No point; silence is not a NAV |
| QDII overseas holiday, delayed domestic publication of prior valuation | Existing valuation point keeps its economic datetime; delayed publication/visibility must still satisfy chronology; no synthetic holiday point |

---

### R-05 Distributions And Reinvestment

#### Contract mapping

Contract section 7; matrix R-05; total order section 9.1.

#### Input evidence required

Official announcement source and structured endpoint/file if different;
enumerability from inception through cutoff; distinction of empty vs
authoritative no-event.

Per event:

- fund/share class and notice identity;
- event type and status;
- announcement, correction, withdrawal, supersession identity;
- record/entitlement date and time;
- ex-dividend or receivable-recognition date and time;
- amount per unit, entitled-unit rule, native currency, rounding;
- payment date/time and cash path;
- reinvestment availability, allocation date/time, price or price formula,
  currency, FX, fee, tax, fractional-unit, rounding rules;
- publication datetime, first-visible evidence, execution availability where
  relevant.

Path distinctions required: cash payment, cash retained, automatic
reinvestment, optional reinvestment, direct receivable-to-unit.

#### Authority source requirement

Tier-1 fund manager notices / official disclosure archive; structured feed only
if authority-mapped.

#### Frozen products

Distribution taxonomy; path matrix; per-event required field checklist; no-event
semantic proof for distributions component.

#### Checksum / provenance

Notice PDFs/pages and structured extracts as raw artifacts; event IDs; supersession
graph.

#### Objective pass

Every required distribution leg maps to evidence and section 9.1 order.

#### Hard reject

Missing path, price/formula, currency, fee/tax/rounding, event ID, visibility,
or ordering; assuming reinvestment from dividend existence; inferring
reinvestment price from adjacent NAV; missing total-order key fields; missing
historical first-visible for the event version.

#### Deterministic defer

`DEFER_NOT_PERMITTED` at R-05. Unsettled residual economics belong to R-06 if
they are split/conversion residuals, not ordinary distribution defer.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Taxonomy change, path rule change, notice withdrawal, currency path change.

#### Re-review

New R-05 and R-09/R-10/R-12 as affected.

#### Only next step

Pass -> R-06 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Full cash or reinvestment path with amount, currency, times, fees/taxes, event IDs. |
| M Missing | Missing ex-date, payment path, reinvestment price/formula, or visibility -> hard reject. |
| A Ambiguous | Optional vs automatic reinvestment unclear; cash retained vs paid unclear -> hard reject. |
| C Conflict | Two amounts or two paths for same notice version -> hard reject. |
| R Revision | Correction notice with supersedes; preserve original; as-of by first visibility. |
| W Withdrawal | Distribution cancelled; status=withdrawn with timestamps; cannot treat as paid. |
| S Stale | Using post-cutoff-visible correction for earlier strategy cutoff -> hard reject under R-10. |
| D Double count | Counting cash payment and reinvestment units for same entitlement, or receivable and cash both as settled wealth without exclusivity -> hard reject. |

---

### R-06 Splits, Conversions, Classes, Continuity Bridge

#### Contract mapping

Contract section 8, 8.1, 8.1.1-8.1.4; matrix R-06.

#### Input evidence required

Official source enumerating splits, consolidations, mergers, fund conversions,
share-class conversions, code changes, other unit-count discontinuities from
inception through cutoff.

For every supported event type:

- before/after fund and share-class identities;
- event status, effective economic datetime, publication datetime, first
  visibility;
- ratio direction and pricing basis;
- cash or other consideration;
- fractional-unit, compensation, fee, tax, rounding rules;
- ordering relative to NAV valuation and distributions;
- correction, withdrawal, supersession behavior.

#### Continuity bridge symbols (F-05, F-06)

Single-event single-source-event-ID record. Every symbol has name, economic
meaning, sign, unit, currency, time point, source, and provenance.

| Symbol | Economic meaning | Sign | Unit | Currency | Time point | Source / provenance |
| --- | --- | --- | --- | --- | --- | --- |
| `L` | Declared single ledger/valuation currency | n/a | currency code | L | Bridge scope | Tier-1 ledger declaration |
| `T_bridge` | Authority-defined common valuation boundary | n/a | timezone-aware instant | n/a | Bridge boundary | Tier-1 event/NAV boundary |
| `Q_pre` | Entitled holding before event | `>= 0` | pre-event fund shares | n/a | Immediately before event | Entitlement authority |
| `NAV_pre` | Official pre-event unit NAV | `> 0` | L / pre-event share | L | Pre-event valuation at/before `T_bridge` | Official unit NAV |
| `Q_post_retained` | Actual fund shares retained after event | `>= 0` | post-event fund shares | n/a | Immediately after event | Settlement authority |
| `NAV_post` | Official post-event unit NAV | `> 0` | L / post-event share | L | Post-event valuation at/after `T_bridge` | Official unit NAV |
| `r` | Directed ratio = **new/post-event shares per one old/pre-event share** (`new/old`) | `> 0` | post-event shares / pre-event share | n/a | Event effective | Authority ratio; reverse `old/new` without explicit rewrite is hard reject |
| `C_regular` | Gross ordinary cash consideration excluding cash-in-lieu | `>= 0` | money | L | Settlement / `T_bridge` mapping | Authority cash schedule |
| `C_cash_in_lieu` | Gross cash solely instead of fractional share | `>= 0` | money | L | Settlement | Authority cash-in-lieu only; nowhere else |
| `V_non_cash` | Gross fair value of non-cash consideration other than retained fund shares | `>= 0` | money | L | Settlement / `T_bridge` | Authority instrument + fair-value method |
| `V_residual` | Fair value of unsettled residual | `>= 0` | money | L | Open until settled | Authority residual; never in a passing bridge |
| `F_event` | Total holder-borne event fee/tax cost | `>= 0` | money | L | Event economics | Fee/tax components; applied once |
| `FX_x` | Authority rate L/native for component x | `> 0` | L per native unit | pair | `T_bridge` fixing | R-08 authority; convert once |
| `Q_settled_cash_in_lieu` | Post-event **share-equivalent quantity** settled as cash-in-lieu rather than retained shares | `>= 0` | post-event share-equivalent | n/a | Settlement | Derived only from authority settlement facts for the exclusive `SETTLED_AS_CASH_IN_LIEU` disposition; **not** inventable from cash and NAV alone |
| `Q_settled_other_non_cash` | Post-event **share-equivalent quantity** settled as other non-cash consideration rather than retained fund shares | `>= 0` | post-event share-equivalent | n/a | Settlement | Derived only from authority settlement facts for the exclusive `SETTLED_AS_OTHER_NON_CASH_CONSIDERATION` disposition; **not** inventable from `V_non_cash` and NAV alone |
| `Q_unsettled_residual` | Post-event share-equivalent still unsettled | `>= 0` | post-event share-equivalent | n/a | Open | Authority residual quantity; bridge cannot pass while > 0 without defer path |
| `epsilon` | Non-negative bridge tolerance in L | `>= 0` | money in L | L | Pre-frozen before review | Section 6.6 construction only |

Share bridge (dimensionally consistent in post-event share units):

```text
Q_theoretical_post = Q_pre * r
Q_theoretical_post = Q_post_retained
                   + Q_settled_cash_in_lieu
                   + Q_settled_other_non_cash
                   + Q_unsettled_residual
```

Value bridge (dimensionally consistent in L money units):

```text
V_pre_gross = Q_pre * NAV_pre
V_pre_net = V_pre_gross - F_event
V_post_consideration = Q_post_retained * NAV_post
                     + C_regular
                     + C_cash_in_lieu
                     + V_non_cash
continuity_error = abs(V_pre_net - V_post_consideration)
```

Equivalent: `continuity_error = abs(V_pre_gross - (V_post_consideration + F_event))`.

Direction and unit rules:

1. `r` is always **new/old** (post-event shares per one pre-event share). Implicit
   old/new interpretation is hard reject.
2. Share units: `Q_*` and share-equivalent quantities are not money.
3. Value units: all value terms and `epsilon` are in unified ledger currency `L`
   at `T_bridge`.
4. Cash-in-lieu money lives only in `C_cash_in_lieu`; its share-equivalent lives
   only in `Q_settled_cash_in_lieu`. Both must be present when that disposition
   is claimed; inventing either from the other via NAV alone is hard reject.
5. Non-cash money lives only in `V_non_cash`; share-equivalent only in
   `Q_settled_other_non_cash`. Same ban on inventing either from the other alone.
6. Fractional shares, cash-in-lieu, non-cash rights, and residual disposition are
   exclusive (table below). Double counting any component is hard reject.
7. Undefined symbol, unknown ratio direction, unit conflict, or dual counting is
   hard reject.

Entitlement dispositions exclusive:

| Disposition | Share-equivalent bucket | Value bucket |
| --- | --- | --- |
| `RETAINED_AS_FRACTIONAL_SHARES` | only `Q_post_retained` | only `Q_post_retained * NAV_post` |
| `SETTLED_AS_CASH_IN_LIEU` | only `Q_settled_cash_in_lieu` | only `C_cash_in_lieu` |
| `SETTLED_AS_OTHER_NON_CASH_CONSIDERATION` | only `Q_settled_other_non_cash` | only `V_non_cash` |
| `UNSETTLED_RESIDUAL` | only `Q_unsettled_residual` | only `V_residual`; bridge cannot pass |

#### 6.6 Epsilon Construction (F-06)

`epsilon` must be pre-fixed before packet review, reproducible, unit-bearing in
`L`, and provenance-bound. It must not be chosen or enlarged to absorb a
continuity residual that is not pure rounding.

Normative construction (contract 8.1.1):

```text
For each independently rounded cash or NAV multiplication leg i declared in the
pre-frozen precision contract or authority rounding rule:
  q_i = authority-declared quantum / minimum rounding unit of leg i in L
  contribution_i = 0.5 * q_i
epsilon = sum_i contribution_i
```

| Parameter | Rule |
| --- | --- |
| Absolute tolerance | The `epsilon` money amount in L from the sum above |
| Relative tolerance | Not a substitute for the absolute construction unless the authority precision contract explicitly defines a relative form that is algebraically rewritten into an absolute L amount before review; missing rewrite hard rejects |
| Currency minimum unit | Each leg's quantum must be the authority minimum unit after conversion into L |
| Rounding mode | Exactly the authority mode (e.g. half-up, banker's); missing mode hard rejects |
| Calculation precision | Intermediate products use the declared decimal scale; no silent float widening to pass |
| Comparison currency | Unified ledger currency `L` |
| Comparison time | `T_bridge` |
| FX vs rounding order | Convert native -> L with the single authority FX at `T_bridge` **before** applying that leg's L quantum rounding contribution, unless the authority rule explicitly defines native-side rounding then conversion; the chosen order must be frozen and consistent. Missing order hard rejects |
| Provenance | Evidence IDs for each q_i, rounding mode, order, and precision contract commit/version |

Forbidden:

1. Choosing or enlarging epsilon per event to make the bridge pass.
2. Using candidate residual magnitude to set epsilon.
3. Using epsilon to mask missing fees, FX, cash, non-cash consideration, or share
   components.
4. Missing construction parameters, units, rounding rule, or basis.

Hard reject when construction parameters, units, rounding rules, order, or
authority/pre-frozen source are missing; when `continuity_error > epsilon`; or
when epsilon is used as a residual sink for non-rounding gaps.

Epsilon cases:

| Case | Treatment |
| --- | --- |
| Zero-value consideration legs | Those legs contribute 0 to epsilon if not independently rounded; missing still cannot be filled by epsilon |
| Small-scale NAV * quantity | Quantum from authority scale; 0.5 * q still applies |
| Large-scale holdings | Same formula; no materiality waiver |
| Cross-currency leg | Convert then round per frozen order; quantum measured in L |
| Rounding boundary exactly at 0.5 * q | Pass only if `continuity_error <= epsilon` under declared mode |

#### Authority source requirement

Tier-1 event authority for ratio, class mapping, consideration, fees, NAV
boundaries. FX components follow R-08 authority rules.

#### Frozen products

Event taxonomy; bridge records; component inventory; entitlement inventory;
epsilon source binding and construction worksheet; class mapping proof.

#### Checksum / provenance

Each component_id and entitlement_id bound to source event ID, valuation source,
timestamp, currency, checksum/provenance. `Q_settled_*` bound to the same
exclusive disposition evidence as their value counterparts.

#### Objective pass

Directed share bridge and gross-to-net value bridge both close within `epsilon`;
`F_event >= 0` deducted once only from `V_pre_gross`; every disposition
exclusive; class identity exact; all symbols defined and unit-consistent.

#### Hard reject catalog for R-06

- cash-in-lieu also in `C_regular`;
- fractional share both retained and cash-settled;
- non-cash consideration also represented in post-event fund holdings;
- unsettled residual treated as settled value;
- ratio direction absent, reversed, or implicitly old/new;
- pre/post share classes not authoritatively mapped;
- values in different currencies; FX applied more than once; FX lacks
  source/timestamp/direction;
- `continuity_error > epsilon`, or epsilon lacks authority/pre-frozen source or
  fails section 6.6 construction;
- positive fee/tax deducted from post side; `F_event < 0`; refund/rebate encoded
  as negative fee;
- same fee in both `F_event` and cash/non-cash consideration; net consideration
  combined with full `F_event` without gross-to-net bridge;
- missing fee bearer/amount/currency/FX/T_bridge mapping/source/checksum/event
  ID/fee type;
- duplicated component_id or fee reference; fund-borne fee deducted without
  holder-level evidence; unknown fee assumed zero;
- missing bridge input/provenance; incompatible valuation basis; missing or
  ambiguous `T_bridge`; adjacent-date splice; smoothing; inferred splice;
- undefined `Q_settled_cash_in_lieu` or `Q_settled_other_non_cash` when the
  corresponding disposition is claimed;
- inventing share-equivalent quantities from cash/NAV or value/NAV alone;
- unit conflict between share and money terms.

#### Deterministic defer

Only:

1. `UNSETTLED_RESIDUAL` with fixed authoritative future settlement event,
   identity, time, terms; or
2. fully evidenced unsettled holder fee/tax with the same fixed settlement facts.

Result:

```text
requirement_deferred
REAL_SOURCE_PACKET_INCOMPLETE
reason: continuity_deferred_pending_settlement
```

The defer record must satisfy section 6.1 fully, including
`deadline_or_expiry`. Post-deadline silence is hard reject under section 6.1.2,
not zero residual and not settled value. No probe/source/transform/NAV/backtest/
Gate permission during defer. Without fixed settlement evidence, hard reject.
`F_event = 0` only when authority explicitly proves holder bears no event fee or
tax.

#### Result states

Pass non-promoting. Reject review failed. Defer incomplete as above with expiry.

#### Decision actor

Independent Sol packet reviewer. Only that reviewer re-evaluates R-06 after
settlement evidence or defer expiry.

#### Invalidation

Any bridge input, class mapping, fee, FX, ratio, NAV basis, or epsilon source
change; expiry of open defer.

#### Re-review

New R-06; dependent R-08/R-09/R-11/R-12 as affected. Resubmission after reject or
expired defer requires new fixed evidence IDs and new independent review.

#### Only next step

Pass -> R-07 only. Reject -> replace R-06 evidence. Defer -> submit only named
settlement evidence before deadline; no other permission.

#### Boundary enumeration for R-06

| Boundary | Required treatment |
| --- | --- |
| Cash-in-lieu | Gross in `C_cash_in_lieu` only; share-equivalent in `Q_settled_cash_in_lieu` only; exits `Q_post_retained`; not in `C_regular`. |
| Non-cash consideration | Instrument/right identity + fair-value method; money only `V_non_cash`; share-equivalent only `Q_settled_other_non_cash`; not also in retained shares. |
| Fees | Positive holder-borne components summed to `F_event`; deducted once via `V_pre_net`; never negative fee. |
| Taxes | Same as fees if holder-borne; separate component types remain traceable before sum. |
| Fractional shares | Exactly one disposition; retained fractional only in `Q_post_retained`. |
| Unsettled residual | `V_residual` / `Q_unsettled_residual` only; cannot pass; defer only with fixed settlement facts and deadline. |
| Ratio inversion | Prohibited; missing direction hard reject; `r` is new/old only. |
| Cross-class mapping | Authority proof only; code/name similarity insufficient. |
| Zero fee | Allowed only with explicit no-holder-fee evidence; else hard reject or defer if unsettled with fixed facts. |
| Refunds/rebates | Positive consideration components, not negative fees. |

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Bridge closes; exclusive buckets; F_event correct side; epsilon constructed per 6.6. |
| M Missing | Missing ratio direction, T_bridge, class map, fee bearer, Q_settled_*, or component provenance -> hard reject. |
| A Ambiguous | Class map by ticker similarity; gross vs net unclear; FX direction unclear; ratio old/new unclear -> hard reject. |
| C Conflict | Two ratios or two NAV_pre for same event version -> hard reject. |
| R Revision | Corrected ratio/consideration with new version and supersedes; both preserved; as-of by visibility. |
| W Withdrawal | Event withdrawn; bridge not applied after withdrawal visibility; cannot delete history. |
| S Stale | Using FX older than authority max without stale_fx rule -> hard reject via R-08; if rule exists, R-08 defer with deadline, bridge cannot pass on deferred FX. |
| D Double count | Fee in F_event and cash; cash-in-lieu in C_regular; FX converted twice; non-cash also in Q_post_retained; Q_settled_* double-counted with Q_post_retained -> hard reject. |

#### Worked bridge cases

| Case | Expected outcome |
| --- | --- |
| Pass: 2-for-1 split, r=2 new/old, no cash/fee, bridges close within epsilon | Pass |
| Adversarial: ratio presented as old/new without rewrite | Hard reject |
| Adversarial: conversion with cash-in-lieu also in C_regular | Hard reject |
| Adversarial: fractional share retained and cash-settled | Hard reject |
| Adversarial: non-cash right also counted in Q_post_retained | Hard reject |
| Adversarial: residual unsettled without fixed settlement facts | Hard reject |
| Adversarial: residual deferred, deadline passes, silence treated as zero | Hard reject on expiry; never pass |

---

### R-07 QDII Chronology

#### Contract mapping

Contract section 10; matrix R-07.

#### Input evidence required

For each QDII share class, official rules/fields establishing timezone-aware:

- `economic_datetime` or valuation date plus proven valuation cutoff;
- `publication_datetime`;
- `first_visible_datetime`;
- probe `observation_datetime`;
- trade/order decision cutoff;
- execution availability and confirmation/settlement timing;
- China and relevant overseas market calendars and timezones;
- domestic holiday, overseas holiday, weekend, delayed publication,
  valuation lag, suspension, stale-NAV treatment;
- maximum staleness rule or explicit defer-until-actual-valuation rule.

Required chronology:

```text
economic_datetime <= publication_datetime
publication_datetime <= first_visible_datetime
first_visible_datetime <= observation_datetime
```

#### Authority source requirement

Tier-1 fund legal docs / official disclosure rules / exchange calendars as
applicable.

#### Frozen products

Chronology field map; calendar set; holiday/lag/stale rules; first-visible
acceptance field declaration (normative, not strategy-only).

#### Checksum / provenance

Rule documents and calendar sources SHA-256; per-record timestamp provenance.

#### Objective pass

Every applicable record has a proved historical `first_visible_datetime` and
satisfies `economic <= publication <= visible <= observation` with
timezone-aware instants. Missing historical first visibility is not an
objective pass for any series label.

#### Hard reject

Date-only inference where intraday order matters; synthetic holiday NAV;
cutoff-invisible record used for strategy; forward-fill; inferred same-day
availability; observation time substituted for first visibility;
`publication_datetime`, `retrieved_at`, file mtime, or current page content
substituted for historical first visibility; holiday/stale classification
creating a NAV point; missing, unprovable, source-ambiguous, timezone-unclear,
or order-conflicting first visibility for any applicable record (hard reject of
the R-07 requirement row / packet review failed path; not a performance-only
escape).

#### Deterministic defer

`DEFER_NOT_PERMITTED` at R-07. Missing historical first visibility is hard
reject for R-07. Separately, `strategy_as_of_series` remains ineligible without
first visibility, but that series-label rule does not authorize R-07 to pass for
`performance_economic_series` when first visibility is absent. No defer invents
visibility.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Calendar change, publication rule change, lag rule change, timezone rule change.

#### Re-review

New R-07 and R-10/R-12 as affected.

#### Only next step

Pass -> R-08 only.

#### Boundary enumeration for R-07

| Boundary | Treatment |
| --- | --- |
| Domestic holiday, no valuation | No NAV point created; chronology still required for any published delayed value; holidays do not relax inequalities. |
| Overseas holiday, no valuation | Same; no synthetic point; no chronology relaxation. |
| Both markets holiday | No valuation; silence is not a NAV. |
| Delayed publication after holiday | economic <= publication <= visible <= observation still required. |
| Valuation lag T+N | Economic date is valuation date/cutoff; visibility rules still apply; lag does not authorize look-ahead. |
| Suspension | No fabricated NAV; authority suspension status required. |
| First visibility unknown historically | R-07 hard reject (`requirement_rejected` / packet review failed or incomplete path). Also ineligible for strategy_as_of_series. Cannot cure by probe observation time, publication time, retrieval time, or current page content. |
| Same-instant timestamps | Allowed only if inequality holds as `<=`; ordering among event kinds then uses R-12 precedence. |
| published_at present, first_visible absent | Hard reject; publication does not substitute. |

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Full timezone-aware chain and calendars with proved first_visible. |
| M Missing | Missing first_visible or calendar -> hard reject of R-07. |
| A Ambiguous | Date-only ann_date used as publication datetime where intraday matters; first_visible source ambiguous -> hard reject. |
| C Conflict | Two different first_visible for same source event version; chronology order conflict -> hard reject. |
| R Revision | Corrected timestamps with version lineage; as-of uses visible time of each version; each version needs its own first_visible. |
| W Withdrawal | Withdrawn NAV not strategy-eligible after withdrawal visibility; withdrawal itself needs first_visible. |
| S Stale | Stale NAV classification does not create point; if used beyond authority rule -> hard reject. |
| D Double count | Counting both estimated intraday and official unit NAV for same decision -> hard reject (also R-04). |

---

### R-08 FX

#### Contract mapping

Contract section 11, 11.1; matrix R-08.

#### Input evidence required

Native/ledger currency of unit NAV, each distribution, cash, receivable,
reinvestment, conversion. Exactly one of:

1. Official RMB share-class NAV already incorporates portfolio FX and all ledger
   items remain in that class currency, with no added FX return; or
2. Conversion economically required, with official FX source, pair, quote
   direction, rate type, fixing/economic datetime, publication and first
   visibility, timezone, calendar, missing/stale rule, version/revision rule,
   rounding, and the one ledger journal where conversion occurs.

Each required FX observation must have: authority-issued source event ID;
positive finite rate; unambiguous base/quote and direction; fixing/economic,
publication, first-visible timestamps with timezone; source version; calendar
classification; exactly one ledger conversion journal.

#### Authority source requirement

Tier-1 official FX publisher or authority-specified fixing source for route 2;
Tier-1 fund docs for embedded-FX route 1.

#### Frozen products

Currency route statement; FX observation inventory; journal exclusivity map;
stale rule binding; revision lineage graph; defer records when used.

#### Checksum / provenance

FX source docs and each observation raw SHA-256; supersedes links for revised_fx.

#### Objective pass

Exactly one route applies; all mandatory section 11.1 fields exist; rate
positive/finite; historical first-visible proved for each required observation.

#### Hard reject

Missing FX when conversion required; pair/base/quote or direction ambiguous;
non-positive/non-finite rate; ambiguous fixing time/timezone; multiple
conflicting fixings for one valuation; ambiguous NAV embedded-FX status;
double conversion; rate not visible by strategy cutoff; undocumented
cross-market calendar mapping; missing revision lineage for revised_fx;
forward-fill; carry-forward; nearest rate; interpolation; automatic pair
inversion; using latest revision for earlier cutoff; assuming no conversion
when required; adding FX when NAV already includes it; missing first-visible;
publication/retrieval substituted for first-visible; open stale_fx defer past
deadline without admissible fixing.

#### Deterministic defer

Only `stale_fx` when authority defines exact fixing identity, maximum staleness
in named market-calendar sessions, cross-market holiday treatment, and as-of
version selection:

```text
requirement_deferred
REAL_SOURCE_PACKET_INCOMPLETE
reason: fx_deferred_pending_authoritative_fixing
```

The defer record must satisfy section 6.1 fully, including deadline/expiry.
Even under such rule, admit only when age <= maximum and first-visible <=
cutoff; else hard reject. Post-deadline silence is hard reject under section
6.1.2; never nearest FX.

#### Result states

Pass non-promoting. Reject review failed. Defer incomplete as above with expiry.

#### Decision actor

Independent Sol packet reviewer only for re-evaluation after FX evidence or
defer expiry.

#### Invalidation

Route change, pair change, source change, stale rule change, revision policy
change; defer expiry.

#### Re-review

New R-08; R-06 bridges using FX; R-09 coverage; R-10 as-of. Expired defer
requires new fixed evidence and new independent review.

#### Only next step

Pass -> R-09 only. Defer -> submit only named FX evidence before deadline.

#### Boundary enumeration for R-08

| Boundary | Treatment |
| --- | --- |
| Embedded RMB NAV | Route 1 only; second FX overlay hard reject. |
| Required conversion | Route 2 only; missing rate hard reject. |
| FX revision | Preserve original and revised; as-of by visibility; bridge invalidation when rate used in R-06 changes. |
| Stale FX | Defer only under explicit authority rule with deadline; never substitute nearest; expiry -> hard reject. |
| Same amount converted twice | Hard reject double count. |
| Amount already in L | Do not apply FX_x again. |
| Automatic inversion | Hard reject without authority direction. |
| Cross-market holiday | Must be documented; else hard reject; holidays do not invent rates. |

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Single route; complete fields; positive finite rate; one journal; proved first_visible. |
| M Missing | Missing pair/direction/fixing/visible/journal -> hard reject. |
| A Ambiguous | Embedded-FX status unclear; quote direction unclear -> hard reject. |
| C Conflict | Two fixings for same valuation without authority precedence -> hard reject. |
| R Revision | revised_fx with lineage; as-of selects visible version only. |
| W Withdrawal | Withdrawn rate cannot be used after withdrawal visibility. |
| S Stale | stale_fx defer if rule exists and facts fit, with deadline; else hard reject; post-deadline silence hard rejects. |
| D Double count | FX overlay on already FX-inclusive NAV, or repeat conversion -> hard reject. |

---

### R-09 Completeness And No-Event Proof

#### Contract mapping

Contract section 12; matrix R-09.

#### Input evidence required

Exact pilot classes `012922` and `021842`; verified inception/effective dates;
one common cutoff. For each pilot and component:

| Component | Required completeness evidence |
| --- | --- |
| unit NAV | Inception, range-query/pagination, coverage bounds, no-data/error distinction, revision/archive behavior |
| distributions | Complete event-category definition, query/archive rules, statuses, authoritative empty/no-event semantics |
| splits/conversions | Supported event taxonomy, archive/query rules, class/code continuity, authoritative empty/no-event semantics |
| revisions | Original and superseding version availability or immutable snapshot/archive regime |
| timing | Economic/publication/first-visible/observation identities across full period |
| FX | Currency route full period; if conversion required, rate-source coverage and calendar/version rules for every required event |

Reconciliation table fields: `fund_share_class`, `component`, `coverage_start`,
`coverage_end`, `documented_gaps`, `source_migrations`,
`no_event_proof_evidence_id`, `claim_supporting_evidence_id`.

No-event claim requires: authority-issued complete taxonomy; declared
query/archive scope; documented empty-result semantics; immutable result or
official archive reference covering exact interval and share class.

#### Authority source requirement

Tier-1 archive/query semantics; migrations with Tier-1 continuity.

#### Frozen products

Reconciliation table; no-event proof index; migration continuity proofs;
partial_sample_noncoverage labels where applicable.

#### Checksum / provenance

Each coverage claim evidence_id and archive SHA-256; no row counts assumed
pre-probe.

#### Objective pass

Every component covers the full interval or has exact authoritative no-event
proof.

#### Hard reject

Missing interval; partial sample asserted complete; undocumented empty result;
gap; unbridged migration; silence treated as completeness; unknown event
coverage; undocumented pagination caps; missing inception periods; destructive
historical overwrite without archive.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Cutoff change, inception correction, archive semantic change, migration discovery.

#### Re-review

New R-09; dependent completeness-sensitive rows.

#### Only next step

Pass -> R-10 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Full-interval enumerability or authoritative no-event proof per component. |
| M Missing | Missing inception, cutoff, archive rule, or no-event semantic -> hard reject. |
| A Ambiguous | Empty response meaning undocumented -> hard reject. |
| C Conflict | Two different coverage_end claims for same component -> hard reject. |
| R Revision | Coverage docs revised; re-bind reconciliation; re-evaluate. |
| W Withdrawal | Archive withdrawn for a period without replacement -> hard reject for that period. |
| S Stale | Using partial recent sample as full history -> hard reject; label partial_sample_noncoverage only if honestly partial. |
| D Double count | Counting same interval under two overlapping migrations without exclusivity -> hard reject. |

---

### R-10 Revisions And As-Of

#### Contract mapping

Contract section 9, 9.1; matrix R-10.

#### Input evidence required

For all unit NAV and event routes:

- stable business key and immutable source-version key;
- original publication datetime and first_visible_datetime;
- correction/withdrawal publication datetime and first visibility;
- status and supersedes/superseded_by;
- original and revised values without destructive overwrite;
- deterministic as-of selection for arbitrary historical cutoff.

If source overwrites history: authoritative archive or pre-existing immutable
snapshot regime. Future probe cannot manufacture past visibility by observing
today. `published_at` alone cannot manufacture first_visible.

Output labels separate:

| Label | Rule |
| --- | --- |
| `performance_economic_series` | Latest valid versions for retrospective measurement only; still requires each retained version to have admissible provenance, including historical first_visible when the route claims visibility-aware chronology under R-07. Missing first_visible hard-rejects R-07/R-10 rather than allowing a performance-only escape. |
| `strategy_as_of_series(cutoff)` | Only versions with first_visible_datetime <= cutoff |

#### Authority source requirement

Tier-1 revision policy/archive; snapshot regime must be pre-existing, not probe
created.

#### Frozen products

Version key spec; supersession graph; as-of selection algorithm statement bound
to evidence; series label separation statement.

#### Checksum / provenance

Before/after values preserved; each version raw SHA-256; supersession edges.

#### Objective pass

Historical as-of selection uses only records visible by cutoff, preserves all
versions, and every applicable version has proved first_visible chronology.

#### Hard reject

Destructive overwrite; missing lineage; later revision used before visibility;
observation time substituted for historical first visibility; publication time
substituted for historical first visibility; performance series fed into
strategy path; missing version key or missing first_visible history for
applicable records.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Revision policy change, archive loss, supersession graph break.

#### Re-review

New R-10 and R-12/R-07 as affected.

#### Only next step

Pass -> R-11 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Full lineage; as-of deterministic; both series labels separated; first_visible present. |
| M Missing | No version key or no first_visible history -> hard reject for R-10 (and R-07). Strategy remains ineligible, but that is not a performance-only pass path. |
| A Ambiguous | Status unclear whether correction or new event -> hard reject. |
| C Conflict | Two current heads without supersedes relation -> hard reject. |
| R Revision | Explicit supersedes; preserve both; order by own publication/visible times. |
| W Withdrawal | Withdrawal event with timestamps; does not rewrite pre-withdrawal as-of. |
| S Stale | Using post-cutoff revision for earlier cutoff -> hard reject look-ahead. |
| D Double count | Applying both old and new values in same series without version selection rule -> hard reject. |

---

### R-11 Checksum And Provenance

#### Contract mapping

Contract section 4.1; matrix R-11.

#### Input evidence required

Section 4.1 artifact manifest with all raw/normalized/candidate SHA-256 parent
links and row/event locators; source identity; request identity; retrieval and
observation time; source/schema version; transform/checker/config/commit for
derived layers.

#### Authority source requirement

Bindings must reach Tier-1/2 raw authority through parent chain. Documentary
subtype labels remain raw. Checksum alone is not authority.

#### Frozen products

PACKET_MANIFEST; inventory; adjacent sha256 files; row_event_provenance;
parent_links for children.

#### Checksum / provenance

Every local artifact has sha256; every child names parent sha256 and parent
evidence_id; every row/event names raw sha256, locator, source event ID, source
version, tool versions.

#### Objective pass

Every child reaches immutable raw evidence and all required
identity/version/tool bindings exist.

#### Hard reject

Missing checksum, parent, locator, source/version, transform/checker/config/
commit binding, or undeclared persistence; temporary probe reclassified as
evidence; destructive overwrite of raw bytes; documentary label used to skip raw
parent chain.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Any artifact byte change, parent link break, undeclared write, cleanup failure
for temp that was promoted.

#### Re-review

Rebuild provenance for affected artifacts; new R-11 and dependent rows.

#### Only next step

Pass -> R-12 only.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Complete parent chains and row locators. |
| M Missing | Missing sha256 or parent -> hard reject. |
| A Ambiguous | Locator points to multiple rows -> hard reject. |
| C Conflict | Two sha256 values claimed for same path -> hard reject. |
| R Revision | New artifact version with new sha256; supersedes prior artifact ID. |
| W Withdrawal | Artifact withdrawn from packet; claims depending on it hard-reject until replaced. |
| S Stale | Reusing temp probe checksum as frozen raw without persistent authorization -> hard reject. |
| D Double count | Same raw bytes registered under two evidence_ids as independent authorities without declared duplicate relation -> hard reject. |

---

### R-12 Deterministic Event Order

#### Contract mapping

Contract section 9.1; matrix R-12; also sections 7 and 8 ordering requirements.

#### Input evidence required

All section 9.1 key fields for every event; authority precedence evidence when
alternative precedence used; stable source event IDs.

Total key ascending:

```text
(economic_timestamp, publication_timestamp, visible_timestamp,
 source_revision_or_version, event_kind_precedence, stable_source_event_id)
```

Default precedence after preceding fields equal:

| Kind | Precedence |
| --- | --- |
| withdrawal | 10 |
| supersession | 20 |
| correction | 30 |
| split_or_consolidation | 40 |
| merger_or_conversion | 50 |
| distribution_entitlement | 60 |
| distribution_payment | 70 |
| reinvestment | 80 |
| fx_fixing | 90 |
| nav_publication | 100 |

Alternative precedence only if one authoritative source documents it for every
affected event type and packet uses it consistently.

#### Authority source requirement

Timestamps and event IDs from Tier-1/2 sources already admitted under component
rows; precedence default or Tier-1 alternative.

#### Frozen products

total_order_key_spec; event_kind_precedence declaration; proof that file/API/
wrapper order is never used.

#### Checksum / provenance

Each event's total_order_key in row_event_provenance; source event ID UTF-8 byte
comparison rule stated.

#### Objective pass

Every event has a unique total key and identical inputs yield identical order.

#### Hard reject

File/API/wrapper/pagination/insertion/hash order used; missing key field;
non-comparable version; duplicate total keys; unresolved economically material
same-instant tie; lexical version label without authority ordering; missing
first_visible key component.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation

Precedence change, timestamp field semantic change, event ID scheme change.

#### Re-review

New R-12; any consumer of order (R-05/R-06/R-07/R-08/R-10).

#### Only next step

Pass -> R-13 only.

#### Boundary enumeration for same-instant and cross-event order

| Boundary | Treatment |
| --- | --- |
| Same economic, publication, visible timestamps | Compare source_revision_or_version, then precedence, then source_event_id bytes. |
| Same-instant distribution entitlement and NAV | Default: entitlement 60 before NAV 100 if earlier key fields equal. |
| Same-instant split and distribution | split_or_consolidation 40 before distribution_entitlement 60. |
| Correction vs original | Correction ordered by its own publication/visible times; never rewrites earlier as-of. |
| Withdrawal vs supersession | withdrawal 10 before supersession 20 when earlier fields equal. |
| FX fixing vs NAV | fx_fixing 90 before nav_publication 100 when earlier fields equal. |
| Material tie unresolved by authority | Hard reject; do not pick arbitrary order. |
| Wrapper return order differs from total key | Ignore wrapper order; total key controls. |

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | All keys present; unique total keys; stable sort. |
| M Missing | Missing any timestamp or event ID -> hard reject. |
| A Ambiguous | Version label non-comparable -> hard reject. |
| C Conflict | Duplicate total keys -> hard reject. |
| R Revision | Later revision ordered by its own times; does not reorder past as-of. |
| W Withdrawal | Withdrawal leg included with own key; not deleted. |
| S Stale | Not directly applicable; using later-visible correction in earlier cutoff is R-10 hard reject. |
| D Double count | Emitting same source_event_id twice as two events without version distinction -> hard reject. |

---

### R-13 Probe Boundary

#### Contract mapping

Contract sections 4.1, 13; matrix R-13.

#### Input evidence required

Proposed probe specification (design only until later execution authorization):

- named endpoints/files and allowed read methods;
- two pilot share classes, common cutoff, exact date windows, pagination limits,
  maximum calls/bytes, timeout, retry, stop conditions;
- expected fields and evidence-ID-backed semantics for every inspected field;
- source/API/library versions and request parameters;
- credential handling that neither prints nor persists secrets;
- no source-side mutation; no login/account/config changes;
- no backfill/transform/adjusted-NAV/backtest/checker/pytest/pipeline/factor
  mining/optimization/shadow/production/market-news-LLM/Gate re-evaluation;
- no `data/**`, `results/**`, manifest, allowlist, or pilot-NAV write under probe
  authorization alone;
- all output channels declared: stdout, stderr, HTTP cache, library cache, temp
  directory, logs, command/notebook history, any file path;
- temp directory only `%TEMP%\\real_source_probe\\<authorization_id>` or exact
  named equivalent;
- cleanup proof requirement;
- non-content stdout summary only;
- fail-closed behavior on redirects to unknown hosts, schema drift, terms or
  version mismatch, credentials/rate-limit errors, excessive volume, or any
  request outside frozen envelope.

Design budget ceilings for a later authorization request (not permission to run):

```text
max_share_classes: 2
max_components_per_class: unit_nav, distribution, split_conversion, revision_or_archive, fx_if_required
max_requests_total: <= 40
max_bytes_total: <= 25 MiB
max_wall_clock: <= 30 minutes
max_retries_per_request: <= 2
allowed_hosts: only hosts bound in admitted packet evidence IDs
```

Later authorization may only tighten, never silently enlarge.

Stdout non-content summary only:

```text
authorization_id
declared_endpoint_id
request_count
response_status_class
declared_field_names
record_count
declared_date_bounds
sha256_values_when_separately_authorized
```

#### Authority source requirement

Probe design must reference admitted evidence IDs from R-01..R-12; it may not
discover missing semantics.

#### Frozen products

probe_envelope.md; output_channel_declaration.md; cleanup_procedure.md.

#### Checksum / provenance

Envelope document SHA-256; binding to inventory endpoint evidence IDs.

#### Objective pass

A design names every channel and permits only section 4.1 temporary behavior.

#### Hard reject

Out-of-envelope flow; undeclared persistence; absent cleanup; prohibited write;
automatic promotion; probe proposed to discover field meaning/permissions/
timing/completeness; unbounded query; full-universe query.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

Pass non-promoting. Reject review failed. Defer none.

#### Decision actor

Independent Sol packet reviewer for design admission. Execution still requires
separate human authorization after R-15.

#### Invalidation

Endpoint change, budget enlargement, channel addition, host change, method
change.

#### Re-review

New R-13; if endpoints changed, also R-01/R-02.

#### Only next step

Pass -> R-14 only (for packet matrix sequencing). This plan's own next step
remains independent design review of the plan, not probe execution.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Fully declared envelope, budgets, cleanup, no-write controls. |
| M Missing | Missing temp path, channel list, or stop conditions -> hard reject. |
| A Ambiguous | "Temporary storage" without named path -> hard reject. |
| C Conflict | Envelope allows results/** write while no-write section forbids -> hard reject. |
| R Revision | New envelope version; supersedes prior design; re-evaluate R-13. |
| W Withdrawal | Authorization withdrawn; any running probe must stop; products not evidence. |
| S Stale | Using old envelope after endpoint/terms change -> hard reject. |
| D Double count | Not economic; dual undeclared caches both retaining raw bytes -> persistence violation hard reject. |

#### Expected observation classes only (never approvals)

```text
transport_ok_schema_matches
transport_ok_schema_drift
transport_error
empty_result_semantics_observed
pagination_termination_observed
duplicate_or_revision_signal_observed
temporary_probe_persistence_violation
envelope_violation
```

---

### R-14 Contract Design Review

#### Contract mapping

Contract section 14 R-14; section 15 contract-design statuses; section 18.

#### Input evidence required

- Revised contract text at exact commit.
- Independent review record.
- Status record / closeout.

For the current baseline these already exist:

| Item | Commit / value |
| --- | --- |
| Normative contract baseline | `e2e11a126210d84d47ffd8efd72955e9b68a9167` |
| Fourth independent review PASS | `d3c6966812cf269fae4c985082ca17b6f6d14d20` |
| Formal closeout | `ff24762ee35f81c4702eba4d2a27ca5021066c5b` |
| Formal status | `REAL_SOURCE_CONTRACT_APPROVED` |

#### Authority source requirement

Independent Sol reviewer decision only; author self-approval inadmissible.

#### Frozen products

Contract file at baseline commit; review document; closeout document.

#### Checksum / provenance

Git commit hashes bind exact bytes; packet must cite exact baseline commit.

#### Objective pass

An independent Sol reviewer records `PASS` for this exact contract revision, and
formal closeout is a separate recorded action.

#### Hard reject

Author self-approval; skipped review; `PASS_WITH_REQUIRED_CHANGES` treated as
approval; wrong commit reviewed.

#### Deterministic defer

`DEFER_NOT_PERMITTED`.

#### Result states

| Result | Formal state |
| --- | --- |
| pass | Only independent PASS plus separate closeout may set `REAL_SOURCE_CONTRACT_APPROVED`; packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED` until later submitted |
| reject / PASS_WITH_REQUIRED_CHANGES | Blocking non-approval; contract remains not approved / review failed path |
| defer | none |

#### Decision actor

Independent Sol reviewer (contract design).

#### Invalidation

Any contract source/schema/terms/endpoint/historical-data/event-record/FX-
source/transform/checker/config/commit/provenance normative change returns
contract to `REAL_SOURCE_CONTRACT_REVIEW_READY`.

#### Re-review

New independent review of exact new contract revision.

#### Only next step

Pass: evaluate R-15 only after a later actual packet is submitted; no probe or
source permission. Reject: only revise contract and return to review-ready.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | Independent PASS on exact baseline; formal closeout recorded. Current baseline satisfies R-14 for contract design. |
| M Missing | No independent review record -> hard reject / not approved. |
| A Ambiguous | Review does not name commit hash -> hard reject. |
| C Conflict | Two reviews disagree without superseding later independent decision on same commit -> do not approve. |
| R Revision | Contract text change invalidates prior approval; new review required. |
| W Withdrawal | Review withdrawn or found erroneous -> status cannot remain approved. |
| S Stale | Citing old PASS after contract bytes changed -> hard reject. |
| D Double count | Not applicable economically; claiming both PASS_WITH_REQUIRED_CHANGES and APPROVED for same defect set -> hard reject. |

#### Current status under this plan

R-14 is satisfied for contract design only by the existing independent PASS on
`e2e11a126210d84d47ffd8efd72955e9b68a9167`. This assembly plan does not reopen
or re-approve the contract. Packet remains not submitted.

---

### R-15 Packet Admission Review

#### Contract mapping

Contract section 14 R-15; section 14.1; section 15.1.

#### Input evidence required

- Complete immutable packet.
- All prior matrix decision records R-01 through R-14.
- Approved exact contract revision binding.
- Custodian receipt and field-complete decision-record templates.
- No open hard rejects; no open R-06/R-08 defers; no expired unresolved defers.

#### Authority source requirement

Independent Sol packet reviewer only. Packet author cannot enter approved state.

#### Frozen products

Full packet tree; all decision records; submission receipt; matrix completeness
predicate record.

#### Checksum / provenance

Packet manifest sha256; inventory sha256; artifact set sha256; each decision
record path bound.

#### Objective pass

Independent Sol reviewer records PASS for R-01 through R-14 on that immutable
packet and exact approved contract.

#### Hard reject

Any failed/hard-rejected row; author decision used as pass; missing record;
unapproved or changed contract; open deterministic defer; expired defer not
converted; matrix incomplete; row-pass auto-promoted without independent R-15.

#### Deterministic defer

`DEFER_NOT_PERMITTED` at R-15. Open R-06/R-08 defers prevent matrix_complete and
prevent eligibility until resolved and re-evaluated at those rows. Expired defers
are hard rejects, not continued defer.

#### Result states

| Result | Formal state |
| --- | --- |
| pass | Matrix complete; only independent Sol may set `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` under section 15.1 |
| reject | `REAL_SOURCE_PACKET_REVIEW_FAILED` |
| defer | none at R-15 |

#### Decision actor

Independent Sol packet reviewer.

#### Invalidation after eligibility

Any source version, schema, terms, endpoint, historical data, event record, FX
source, transform, checker, config, commit, provenance, or evidence artifact
change immediately invalidates eligibility and returns lifecycle to
`candidate_unverified`. Revalidate all affected R-01 through R-13; new
independent PASS required.

#### Re-review

Entire packet admission after resubmission when rejected or invalidated.

#### Only next step

Pass: no operational action; a separately authorized bounded execution request
is the only later possible step. Reject: author may only replace evidence through
`evidence_incomplete`. Defer: none at R-15.

#### Scenario table

| Scenario | Treatment |
| --- | --- |
| N Normal | All R-01..R-14 passed on immutable packet; independent R-15 PASS; eligibility may be set; still no execution. |
| M Missing | Missing any decision record or packet artifact -> hard reject. |
| A Ambiguous | Packet ID or contract baseline not bound -> hard reject. |
| C Conflict | Decision records pass while inventory shows hard_rejected item -> hard reject. |
| R Revision | Any packet byte change after review invalidates; new admission required. |
| W Withdrawal | Evidence withdrawn post-admission invalidates eligibility immediately. |
| S Stale | Admission based on expired terms, obsolete schema, or expired defer -> invalid; hard reject on re-review. |
| D Double count | Counting synthetic fixture PASS or contract PASS as packet PASS -> hard reject. |

#### Current status under this plan

R-15 not started. `REAL_SOURCE_PACKET_NOT_SUBMITTED`.

---

## 9. Matrix Aggregation Rule

`matrix_complete` is a decision-record predicate, not a packet state and not an
approval. True only when:

- every mandatory R-01 through R-15 record is `requirement_passed`;
- every mandatory evidence item is complete;
- exact contract and packet revisions remain bound to provenance records;
- no open hard reject and no inventory `hard_rejected` row;
- no open R-06 or R-08 deterministic defer;
- no expired unresolved defer.

Effects:

- Any hard-rejected row prevents `matrix_complete` and prevents
  `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY` success path and
  `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`.
- Any R-06 or R-08 defer prevents `matrix_complete` and eligibility until named
  evidence supplied and independently re-evaluated before deadline; post-deadline
  unresolved defer is hard reject, not continued incompleteness-as-pass.
- Row-level pass is not packet approval, source approval, probe eligibility,
  transform approval, adjusted NAV approval, backtest permission, or Gate unlock.
- `matrix_complete` is not source approval and not "continue review as if
  passed". It can yield only the section 15.1 packet state transition by the
  designated independent Sol reviewer; it cannot grant execution authority.
- No actor may automatically promote a state.
- Language such as "continue review" means only that remaining rows may still be
  evaluated after a non-blocking administrative note; it never means requirement
  passed, matrix_complete, or approval (A-02).

### Current Matrix Snapshot

| Requirement | Current status |
| --- | --- |
| R-01 | Not evaluable; no packet submitted |
| R-02 | Not evaluable; no packet submitted |
| R-03 | Not evaluable; no packet submitted |
| R-04 | Not evaluable; no packet submitted |
| R-05 | Not evaluable; no packet submitted |
| R-06 | Not evaluable; no packet submitted |
| R-07 | Not evaluable; no packet submitted |
| R-08 | Not evaluable; no packet submitted |
| R-09 | Not evaluable; no packet submitted |
| R-10 | Not evaluable; no packet submitted |
| R-11 | Not evaluable; no packet submitted |
| R-12 | Not evaluable; no packet submitted |
| R-13 | Not evaluable; no packet submitted |
| R-14 | Satisfied for contract design only on baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`; not packet admission |
| R-15 | Not started; `REAL_SOURCE_PACKET_NOT_SUBMITTED` |

---

## 10. State Promotion Control Table

| Possible promotion | Who may set | Fixed evidence required | Auto-fallback triggers | Why prior step cannot auto-promote |
| --- | --- | --- | --- | --- |
| `ASSEMBLY_PLAN_REVIEW_READY` -> `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` | Independent Sol design reviewer | Exact plan commit design-review `PASS` only | Plan text change; review withdrawal | Authoring is not review; PASS is not closeout |
| `ASSEMBLY_PLAN_REVIEW_READY` -> `ASSEMBLY_PLAN_REVISION_REQUIRED` | Independent Sol design reviewer | Exact plan commit design-review `PASS_WITH_REQUIRED_CHANGES` + open findings | N/A while findings open | Non-PASS is never approval |
| `ASSEMBLY_PLAN_REVIEW_READY` -> `ASSEMBLY_PLAN_REVIEW_FAILED` | Independent Sol design reviewer | Exact plan commit design-review `FAIL` | N/A until replaced | Fail is not incomplete-usable |
| `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` -> `ASSEMBLY_PLAN_APPROVED` | Independent Sol design reviewer via **separate** formal closeout | Closeout naming PASS review commit + exact plan commit | Plan text change | Design-review PASS is not formal approval |
| `ASSEMBLY_PLAN_APPROVED` -> `assembly_authorized` | Human authorization record | Explicit assembly authorization naming scope | Authorization expiry/withdrawal | Plan approval is design only |
| no packet -> `REAL_SOURCE_PACKET_INCOMPLETE` / draft | Custodian / author | Receipt + inventory | Missing items / hard_rejected remain incomplete | Submission is not admission |
| draft -> `REAL_SOURCE_PACKET_REVIEW_READY` | Packet custodian | Immutable packet ID, complete decision-record fields, approved contract bind, **zero hard_rejected**, no open defer | Any hard_rejected, open defer, or packet/contract change before decision | Author self-class is not custodian verification; hard_rejected blocks review-ready |
| review-ready -> `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` | Independent Sol packet reviewer | R-01..R-15 PASS on immutable packet + approved contract | Any source/schema/terms/endpoint/data/event/FX/transform/checker/config/commit/provenance change | Row passes and matrix_complete are not eligibility without R-15 actor |
| eligibility -> probe execution | Human execution authorizer + probe operator | Separate bounded execution authorization | Envelope violation, budget exhaustion, auth expiry | Eligibility is not execution authority |
| probe observation -> frozen raw | Separate persistent-evidence authorization only | Named storage root + scope | Temp persistence violation | Probe success is transport observation only |
| frozen raw -> normalized/candidate | Separate normalization authorization | Parent chains + tool versions | Missing parent/tool binding | Raw existence is not derived admission |
| any of above -> Gate/allowed flags true | Nobody under this plan | Out of scope; always false here | N/A | Explicitly forbidden; credibility/eligibility contracts control Gate |

---

## 11. Change, Expiry, Withdrawal, Revalidation

| Invalidated object | Fallback state | Recovery |
| --- | --- | --- |
| Assembly plan | `ASSEMBLY_PLAN_REVIEW_READY` for revised plan (or `ASSEMBLY_PLAN_REVISION_REQUIRED` / `ASSEMBLY_PLAN_REVIEW_FAILED` until revised) | New independent Sol design review of exact new commit; formal closeout only after PASS |
| Contract design | `REAL_SOURCE_CONTRACT_REVIEW_READY` | New independent Sol contract review |
| Submitted packet | `candidate_unverified` or `evidence_incomplete` | Replace affected evidence IDs; new independent packet review |
| Probe eligibility | Clear eligibility; return unverified/incomplete path | Revalidate affected R-01..R-13; new independent PASS; separate execution auth still later required |
| Expired terms | R-02 hard reject until current terms | New terms evidence; re-evaluate R-02 and dependents |
| Withdrawn authority docs | Hard reject dependent claims | Replacement Tier-1 evidence; re-evaluate affected rows |
| Open R-06/R-08 defer past deadline | `requirement_rejected` with `defer_expired_without_admissible_evidence`; packet incomplete/failed path | New fixed evidence IDs; new independent review; no clock reset |

Partial revalidation allowed only for rows whose evidence IDs are unchanged and
whose claims do not depend on changed artifacts. No reuse of earlier approval for
a changed revision.

---

## 12. Future Limited Read-Only Probe Authorization Boundary

Not authorized by this document. Prerequisites:

1. this assembly plan independently receives design-review `PASS` and separate
   formal closeout to `ASSEMBLY_PLAN_APPROVED`;
2. later assembly authorization exists and actual packet is submitted;
3. independent packet admission records PASS for R-01 through R-15; and
4. still later explicit bounded execution authorization names operator, window,
   and envelope.

Stop immediately and fail closed on: redirect to unknown host; schema drift;
terms/version mismatch; credential or rate-limit error; request/byte/wall-clock
budget exhaustion; request outside envelope; undeclared write path; missing
cleanup capability.

Prohibited probe actions: backfill; transform; adjusted-NAV calculation;
backtest; checker; pytest; pipeline; factor mining; optimization; shadow;
production; market/news/LLM; Gate re-evaluation; writing `data/**` or
`results/**` under probe auth alone; discovering field meaning/permissions/
timing/completeness; normalizing raw bytes or creating candidate output under
probe auth alone; treating transport success as source approval.

---

## 13. Self-Adversarial Review: Bypass And Failure Paths

This section actively searches for paths that could bypass hard reject,
silently correct data, default zeros, look ahead, double count, or escalate
authority. Each path is closed by an explicit control.

### 13.1 Hard-Reject Bypass Attempts

| Attack path | Why it might seem open | Closure |
| --- | --- | --- |
| Treat empty API body as no-event | Convenience | R-09 requires authoritative empty semantics + taxonomy + archive scope; silence hard rejects. |
| Use wrapper field names as unit NAV | Label similarity | R-04 requires official unit NAV field identity; generic `nav` hard rejects. |
| Author self-checks all rows and marks PASS | Speed | Only independent Sol may set requirement_passed; author self-class is not decision. |
| PASS_WITH_REQUIRED_CHANGES treated as plan/contract PASS | Soft language | Section 3.2.1 maps it only to `ASSEMBLY_PLAN_REVISION_REQUIRED`; never approval. |
| Open R-06 residual ignored because small | Materiality language | Residual never in passing bridge; without fixed settlement, hard reject; with settlement, defer incomplete with deadline, not pass. |
| Open stale FX ignored because near cutoff | Approximation | Only authority stale rule may defer with deadline; else hard reject; defer still blocks matrix_complete; expiry hard rejects. |
| Partial sample extrapolated to full history | Statistics | partial_sample_noncoverage cannot prove omitted interval; asserted complete coverage hard rejects. |
| Probe discovers missing first visibility | Live observation | R-07/R-10 forbid manufacturing historical visibility from today's observation; missing first_visible hard rejects R-07. |
| hard_rejected inventory still promoted to review-ready | Template completeness only | Section 3.3/6: hard_rejected forces incomplete and blocks review-ready. |
| Infinite defer parking | Process memory | Section 6.1.2 post-deadline hard reject. |

### 13.2 Automatic Fill / Silent Correction Paths

| Attack path | Closure |
| --- | --- |
| Forward-fill missing NAV or FX | Explicitly prohibited in R-04/R-07/R-08; hard reject. |
| Interpolate missing rates | R-08 hard reject. |
| Nearest-date FX or NAV | R-08/R-04 hard reject. |
| Timezone assumption when absent | R-03/R-04 hard reject. |
| Guess currency | R-03/R-04/R-08 hard reject. |
| Preferred-value selection among conflicts | R-04/R-06/R-08/R-12 hard reject; conflicts never auto-resolved. |
| Silent row drop of bad rows to make series clean | R-04/R-11 hard reject; no data-quality defer for submitted packet. |
| Auto-invert FX pair | R-08 hard reject without authority direction. |
| Auto-invert split ratio to close bridge | R-06 hard reject; ratio inversion prohibited; r is new/old only. |
| Smooth continuity residual into epsilon | epsilon only from section 6.6 sum(0.5*q); reviewer may not enlarge. |

### 13.3 Default-Zero Paths

| Attack path | Closure |
| --- | --- |
| Assume F_event = 0 when fees unknown | R-06 hard reject; zero only with explicit no-holder-fee proof. |
| Assume no distributions because empty response | R-05/R-09 hard reject without authoritative no-event proof. |
| Assume no splits because endpoint returned empty | Same R-09 closure. |
| Assume no FX conversion needed | Only if route 1 embedded-FX proved; ambiguity hard rejects under R-08. |
| Assume unsettled residual value zero | Residual cannot pass; unknown amount hard rejects; post-deadline silence hard rejects; not default zero. |

### 13.4 Look-Ahead Paths

| Attack path | Closure |
| --- | --- |
| Use performance_economic_series as strategy input | Series separation R-10; mixed strategy input rejected. |
| Use revision visible after cutoff for earlier decision | R-10/R-12; later revision cannot rewrite earlier as-of. |
| Use probe observation_datetime as first_visible_datetime | R-07 hard reject. |
| Use publication_datetime as first_visible_datetime | R-07/R-10 hard reject; publication does not substitute. |
| Use date-only ann_date as intraday visibility | R-04/R-07 hard reject where intraday order matters. |
| Use latest FX for historical cutoff | R-08 revised_fx and as-of rules; hard reject. |
| Holiday synthetic NAV to keep calendar continuous | R-07/R-04 hard reject; holiday creates no point. |

### 13.5 Double-Counting Paths

| Attack path | Closure |
| --- | --- |
| FX overlay on FX-inclusive RMB NAV | R-08 route mutual exclusion; hard reject. |
| Convert same cash leg twice across journals | Exactly one conversion journal required; hard reject. |
| Cash-in-lieu also in C_regular | R-06 exclusive buckets; hard reject. |
| Fractional share retained and cash-settled | Exclusive disposition; hard reject. |
| Non-cash consideration also counted as retained shares | Exclusive buckets; hard reject. |
| Fee in F_event and also netted from cash without gross bridge | R-06 fee double-count hard reject. |
| Count dividend cash and reinvestment units for same entitlement | R-05 path exclusivity; hard reject. |
| Count estimated NAV and official unit NAV | R-04 identity; hard reject. |
| Q_settled_* invent from cash/NAV and still keep Q_post_retained | R-06 exclusivity and source-binding; hard reject. |

### 13.6 Authority Escalation Paths

| Attack path | Closure |
| --- | --- |
| Contract approval => packet admission | Separate state machines; R-15 not started. |
| Assembly plan commit => probe eligible | Plan status review-ready only; probe false. |
| Design-review PASS => plan approved | Separate closeout required (F-01). |
| PASS_WITH_REQUIRED_CHANGES => approved/assembly | Lands only in REVISION_REQUIRED (F-01). |
| Assembly authorization => live probe | Probe needs R-15 PASS + separate execution auth. |
| R-01..R-13 all pass => eligibility | Need R-14 (contract) and R-15 (packet) with independent actor. |
| R-15 PASS => execute probe | Eligibility only; execution authorization separate. |
| Probe transport_ok => source approved | Observation class only; source approval later separate stage. |
| Checksum present => admitted evidence | Checksum is integrity binding only. |
| Synthetic fixture PASS => real packet PASS | Explicitly non-substitutable. |
| Multi-library agreement => authority | Tier-3 cannot prove economics/permission/visibility. |
| Temp probe bytes moved into docs packet tree without persistent auth | temporary_probe_persistence_violation; cannot reclassify as evidence. |
| Write to data/** or results/** as "evidence staging" | Forbidden; hard reject under R-11/R-13 and non-promotion boundary. |
| Raise Gate flags after any PASS | Gate machine always false here; credibility contracts control Gate. |
| Author or automation clears hard_rejected into review-ready | Section 3.3.1 / 6 forbid; only replacement + re-review. |

### 13.7 Residual Risks Explicitly Accepted As Blockers, Not Workarounds

- If historical first visibility cannot be proved, R-07 hard rejects and
  strategy_as_of is blocked; no workaround via probe time, publication time, or
  performance-only partial pass.
- If source destructively overwrites history and no pre-existing archive exists,
  R-10 fails; future snapshots cannot recreate past unseen states.
- If authority never documents empty-result semantics, no-event claims are
  impossible; route cannot pass R-09 by silence.
- If holder fees are unknown and no fixed settlement facts exist, R-06 fails;
  default zero is forbidden.
- If FX is required and stale without authority rule, R-08 fails; nearest-rate
  is forbidden.
- If a named defer expires without admissible evidence, the row hard rejects;
  silence is not settlement or nearest FX.

### 13.8 Self-Adversarial Conclusion

No path reviewed above legitimately converts missing, ambiguous, conflicting,
withdrawn, stale-without-rule, or double-counted evidence into a pass. The only
deterministic defers are R-06 settlement residual/fee and R-08 stale_fx, both of
which force `REAL_SOURCE_PACKET_INCOMPLETE`, grant no permission, require full
defer records, and hard-reject on deadline expiry. No path sets
`read_only_evidence_probe_eligible=true` without independent R-15 PASS, and even
that path does not execute a probe or raise Gate flags.

---

## 14. Future Assembly Work Order After Separate Authorization

Not authorized now. Sequence only:

1. Bind pilot identities, common cutoff, rejected-route boundary.
2. Assemble Tier-1/2 documentary evidence for unit NAV identity, terms, field
   dictionary as raw immutable copies.
3. Assemble distribution and reinvestment category/archive evidence.
4. Assemble split/conversion/share-class taxonomy and bridge-input evidence.
5. Assemble revision/as-of and archive or snapshot-regime evidence.
6. Assemble QDII chronology and calendar evidence, including first-visible proofs.
7. Assemble FX route evidence and anti-double-count statement.
8. Assemble inception-to-cutoff completeness and no-event proof evidence.
9. Build inventory, checksums, claim map, and provenance graph without creating
   production series.
10. Draft probe envelope against admitted evidence IDs only.
11. Packet custodian receipt-records the immutable packet only if zero
    hard_rejected and no open defer.
12. Independent Sol packet reviewer evaluates R-01 through R-15.
13. Only after R-15 PASS may a separate bounded probe execution authorization be
    requested.

---

## 15. Relationship To Existing Documents

| Document | Relationship |
| --- | --- |
| `minimum_real_source_evidence_packet_contract.md` | Normative admission contract; this plan is subordinate assembly design |
| `total_return_transform_proof_contract.md` | Later ledger/event/FX/timing mechanics; not authorized by this plan |
| Offline request/intake/checklist/rubric/decision templates | Later organization aids only; not substitutes for evidence |
| Synthetic fixture reviews | Synthetic mechanics only; cannot substitute for real packet review |
| Credibility/eligibility contracts | Sole Gate boundary; unchanged by this plan |
| `minimum_real_source_evidence_packet_assembly_plan_independent_review.md` | Prior independent design review of `1cc0617...`: `PASS_WITH_REQUIRED_CHANGES`; this document is the revision candidate responding to F-01..F-07 |

If requirements conflict, the stricter identity, timing, completeness,
non-lookahead, or non-promotion rule controls.

---

## 16. F-01 Through F-07 Revision Crosswalk

All statuses below are `REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW`. This
window does not mark findings CLOSED, PASS, or APPROVED.

| Finding | Severity | Original problem | Revised sections | New or modified deterministic rules | Adversarial cases covered | Regression protection | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F-01 | High | `PASS_WITH_REQUIRED_CHANGES` lacked a non-approval landing state | 1.2, 1.4, 2, 3.2, 3.2.1, 3.5, 3.6, 10, 13.1, 13.6, 16, 17 | Exclusive mapping: PASS -> `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; PASS_WITH_REQUIRED_CHANGES -> `ASSEMBLY_PLAN_REVISION_REQUIRED`; FAIL -> `ASSEMBLY_PLAN_REVIEW_FAILED`; formal APPROVED only by separate closeout | Operator maps non-FAIL to approved; stay in REVIEW_READY as if passed; author self-closeout | R-14/R-15 non-promotion; prior CLOSED rows unchanged | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-02 | High | Missing historical first-visible softened to strategy-only | 5.6, 5.8, R-04, R-05, R-07, R-08, R-10, 13.4, 13.7 | first_visible is normative acceptance; chronology economic<=publication<=visible<=observation; publication/retrieval/mtime/current page banned as substitutes; holidays/QDII lag do not relax; missing => hard reject, not performance-only pass | Current page visible but historical first-visible unprovable; published_at escape; performance-only partial pass | R-07/R-10 objective pass and hard-reject texts agree; strategy ineligibility restated without escape | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-03 | High | Deterministic defer lacked post-deadline hard-reject fallback | 6, 6.1, 6.1.1, 6.1.2, R-06 defer, R-08 defer, 9, 11, 13.1, 13.7 | Mandatory defer fields; deadline expiry -> requirement_rejected; no infinite/silent/cyclic defer; authority basis failure immediate hard reject; re-entry needs new fixed evidence + new independent review | Settlement datetime passes with silence; nearest FX under pressure; clock reset | R-06/R-08 only named defers remain; matrix_complete blocked while open or expired-unresolved | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-04 | Medium | NAV monotonicity axis undefined | R-04 section 4.4.1, hard reject, scenarios, worked cases | Strictly increasing valuation/economic datetime axis; field/timezone/calendar/sort key defined; multi-version rules; holiday/suspension no synthetic points; QDII calendar rule | Out-of-order valuation times without duplicate keys; holiday fill; unclear version order | Contract 6.1 monotonicity restored in R-04; R-12 total order reused | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-05 | Medium | Share-bridge Q_settled_* symbols undefined | R-06 symbol table, share bridge, exclusivity, boundaries, worked cases | Full symbol definitions; r=new/old; Q_settled_cash_in_lieu and Q_settled_other_non_cash as post-event share-equivalents from authority settlement only; unit-consistent bridges | Invent quantities from cash/NAV; dual count cash-in-lieu; residual uncounted | Four exclusive dispositions preserved; fee side and continuity equation unchanged | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-06 | Medium | Epsilon construction incomplete | R-06 section 6.6, hard reject, 13.2 | epsilon = sum(0.5*q_i) over independently rounded legs; absolute L units; FX vs rounding order frozen; no per-event enlargement | Enlarge epsilon to absorb non-rounding residual; missing quanta | Matches contract 8.1.1; fee continuity formula unchanged | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |
| F-07 | Medium | hard_rejected vs review-ready mapping unclear | 3.3, 3.3.1, 3.6, 6, 9, 10, 13.1, 13.6 | hard_rejected -> incomplete and blocks review-ready; independent reject -> REVIEW_FAILED; four-layer status separation; no row-pass auto-aggregation | Author hard_rejected then custodian promotes to review-ready; automation clears hard reject | Contract 14.1 review_eligible prevention restored | REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW |

### 16.1 Advisory Handling

| Advisory | Handling | Location | Why compliance is preserved |
| --- | --- | --- | --- |
| A-01 documentary layer boundary | Adopted | 5.3 | Documentary is only a subtype/label under `frozen_raw_evidence`; not a fourth promotable class; cannot bypass raw provenance |
| A-02 matrix wording | Adopted | 3.5, 9 | Matrix completeness consistently requires R-01..R-15; "continue review" cannot mean pass |
| A-03 published_at escape | Adopted | 5.4, 5.6, 5.8, R-07, R-10 | `not_supplied_by_authority` restricted to non-event documentary inventory rows; forbidden for event/NAV/FX rows; publication cannot derive first_visible |

---

## 17. Final Status And Only Next Step

```text
document_class: docs_only_assembly_plan
revision_class: REVISION_CANDIDATE_PENDING_INDEPENDENT_REVIEW
assembly_plan_status: ASSEMBLY_PLAN_REVIEW_READY
assembly_plan_approved: false
prior_design_review_of_1cc0617: PASS_WITH_REQUIRED_CHANGES
real_source_contract_status: REAL_SOURCE_CONTRACT_APPROVED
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

This design must not automatically set probe eligibility and must not raise any
Gate or allowed flag. This revision candidate does not approve itself and does
not close F-01..F-07 without a new independent review.

The only next step is an independent Sol design review of the fixed commit that
contains this revision candidate. That review may not assemble evidence,
execute a probe, modify the contract, or unlock any gate. Until that independent
review records `PASS` for this exact plan revision **and** a separate formal
closeout sets `ASSEMBLY_PLAN_APPROVED`, assembly remains unauthorized and the
packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`.
