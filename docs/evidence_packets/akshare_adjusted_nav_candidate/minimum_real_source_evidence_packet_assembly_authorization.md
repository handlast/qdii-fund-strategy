# Minimum Real-Source Evidence Packet Bounded Offline Intake Authorization

## 1. Authorization Record

```text
authorization_id: AA-20260711-OFFLINE-INTAKE-01
authorizer: human workspace owner; personal identity not supplied
authority_basis: 本轮用户明确授权指令
approved_plan_commit: 6f6c24af4478809dbbf71c88c5461e0da8ffe688
approved_plan_blob: e6844901dcd9100459a2daf2861e76ca2d7c2840
independent_pass_review_commit: b117b176e250b952aee0add4e97f2ba72ba8cc8c
formal_closeout_commit: 1aca06767cbe4426ae1ebf56f578dd0af10ccf65
scope: offline_intake_only
pilot_share_classes: 012922, 021842
input_root: D:\tmp\real_source_evidence_inbox\AA-20260711-OFFLINE-INTAKE-01
effective_after: authorization record commit
expires_at: 2026-07-18T23:59:59+08:00

assembly_authorized: true
packet_creation_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
```

This record authorizes a future, separately invoked bounded offline intake
task only. It does not execute that task. `assembly_authorized=true` has no
meaning outside `scope: offline_intake_only` and grants no general assembly,
packet, normalization, candidate-output, probe, source, transform, backtest, or
Gate authority.

## 2. Authority And Effective Window

The human workspace owner supplied the explicit authorization instruction for
this record; no personal identity was supplied. The authorization becomes
effective only after the commit containing this authorization record exists.
It expires at `2026-07-18T23:59:59+08:00` unless invalidated earlier.

No intake may begin merely because the record exists in an uncommitted working
tree. Every future intake task must identify this authorization ID, verify the
effective commit and expiry, and revalidate all boundaries before reading any
material.

## 3. Authorized Future Operations

Subject to all limits in this record, a later separately instructed task may:

- read only offline materials that the user manually placed under the exact
  `input_root`;
- calculate SHA-256 for those already supplied materials;
- record source, received time, scope, limitations, and intake status;
- use only intake-status values allowed by the approved plan;
- record missing materials as `not_received` without creating substitutes.

These permissions are limited to pilot share classes `012922` and `021842`.
They do not authorize expanding the pilot set, route, root, evidence type, or
processing scope.

## 4. Current-Turn Non-Execution Boundary

This authorization-record task must not and did not:

- create the `input_root`;
- test, enumerate, inspect, read, hash, copy, or ingest anything under it;
- create `packets/<packet_id>`;
- create or copy raw, normalized, or candidate artifacts;
- create a real packet, manifest, CSV, allowlist, sample, or NAV file;
- use a network, API, endpoint probe, fetch, backfill, scrape, download, or
  third-party import validation;
- use repository `data/**` or `results/**` as evidence;
- generate evidence from code, remembered web content, inference, or a model;
- submit a packet or enter `REAL_SOURCE_PACKET_REVIEW_READY`;
- run normalization, a candidate transform, checker, test, pipeline, or real
  backtest;
- change `execution_score`, `buy_amount`, any Gate, or any allowed flag.

## 5. Output And Promotion Prohibitions

```text
packet_creation_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
```

Offline intake means receipt accounting only. It does not authorize packet
assembly products, normalized data, candidate adjusted NAV, admission review,
probe eligibility, or promotion. No intake row, SHA-256, or receipt record may
be interpreted as evidence completeness, evidence truth, source approval, or a
Gate result.

## 6. Invalidation Conditions

The authorization immediately becomes invalid upon any of the following:

1. The expiry time is reached.
2. The user withdraws the authorization.
3. Any byte of the approved plan body changes.
4. The independent PASS or formal closeout becomes invalid, withdrawn, or
   superseded by an incompatible decision.
5. An operation exceeds `offline_intake_only`.
6. A pilot, route, input root, or authorization scope changes without explicit
   approval.

After invalidation, no new file may be read or hashed under this authorization.
Invalidation cannot be cured by silently changing a field or extending the
deadline; a new explicit authorization record is required.

## 7. Preserved Formal State

```text
real_source_assembly_plan_status: ASSEMBLY_PLAN_APPROVED
assembly_plan_approved: true
assembly_authorized: true
assembly_authorization_scope: offline_intake_only
evidence_received: no
evidence_complete: no
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
adjusted_nav_source_approved: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
```

## 8. Only Next Step

Wait for the user to manually provide offline materials under the exact input
root. After materials exist, a separate restricted-intake instruction must be
issued before any material is inspected or read. If no material is provided,
the only permitted action is to wait; nothing may be fetched, inferred, or
manufactured. This record does not allow intake to begin during this task.

(End of authorization record)
