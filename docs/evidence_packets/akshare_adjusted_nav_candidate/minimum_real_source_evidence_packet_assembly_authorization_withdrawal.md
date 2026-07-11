# Minimum Real-Source Evidence Packet Assembly Authorization Withdrawal

## 1. Withdrawal Record

```text
authorization_id: AA-20260711-OFFLINE-INTAKE-01
status: withdrawn
withdrawal_reason: 手工逐基金投递不可扩展，改为官方来源分层发现
evidence_received: no
evidence_read: no
packet_created: no
```

This record withdraws the bounded offline-intake authorization recorded in
`minimum_real_source_evidence_packet_assembly_authorization.md`. It supersedes
that authorization for all future operations. The former offline input root,
expiry, and manual-delivery workflow grant no remaining permission.

## 2. Preserved Plan Approval

The withdrawal changes no assembly-method design decision:

```text
real_source_assembly_plan_status: ASSEMBLY_PLAN_APPROVED
ASSEMBLY_PLAN_APPROVED
assembly_plan_approved: true
```

The approval remains bound to plan commit
`6f6c24af4478809dbbf71c88c5461e0da8ffe688`, plan blob
`e6844901dcd9100459a2daf2861e76ca2d7c2840`, independent PASS review commit
`b117b176e250b952aee0add4e97f2ba72ba8cc8c`, and formal closeout commit
`1aca06767cbe4426ae1ebf56f578dd0af10ccf65`.

## 3. Non-Promotion Boundary

This withdrawal does not receive, read, hash, copy, assemble, normalize, or
create evidence. It creates no packet, manifest, CSV, raw, normalized, or
candidate artifact; writes nothing under `data/**` or `results/**`; and does
not approve a source, adjusted NAV, transform, backtest, or Gate action.

```text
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

(End of withdrawal record)
