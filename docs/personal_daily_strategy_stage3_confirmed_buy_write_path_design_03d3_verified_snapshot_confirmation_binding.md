# Personal Daily Strategy Stage 3 Confirmed-Buy Verified Snapshot Confirmation Binding Design 03d3

- `execution_unit`: `personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding`
- `status`: `DESIGN_FINALIZED_PENDING_INDEPENDENT_REVIEW`
- `accepted`: `false`
- `scope`: replacement design for unaccepted 03d2 trust-order and confirmation-binding defects
- `current_runtime_authorization`: `none`
- `current_code_ready`: `false`
- `current_nonzero_daily_amount_allowed`: `false`

## 1. Purpose, Status, And Replacement Scope

This docs-only, fail-closed specification replaces the affected cash-snapshot
rules in the unaccepted [03d2 anti-double-spend design](personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d2_cash_pool_anti_double_spend.md).
It corrects two defects: an unverified snapshot claim must never receive a
consumed/conflict result, and immutable authority snapshot facts must not be
conflated with event-specific human confirmation.

For a future implementation, 03d3 replaces only 03d2's authority snapshot
content, identity canonicalization, confirmation handling, relevant schema, and
persist ordering. It replaces the corresponding 03d1 cash-pool details only
when they conflict with this document. All other requirements in the unaccepted
[03d1 write-path design](personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d1.md)
remain cumulative, including its single NAV authority, receipt-bound shares,
P/F/C projection, immutable candidate handling, legacy-path prohibition, exact
event idempotency, and atomic compatible-ledger/event/cash-debit write.

The frozen [02d contract](personal_daily_strategy_contract_frozen_candidate_02d.md)
remains unchanged. This document does not modify 03d1, 03d2, the frozen contract,
runtime code, tests, a database, a ledger, `project_memory`, a Gate, deployment
state, or any data. It does not authorize a writer, migration, account or ledger
write, Stage 4 evidence work, daily execution, network work, commit, push, or
scheduler acceptance.

The current runtime remains fail closed: `code_ready=false` and
`nonzero_daily_amount_allowed=false`. No new real confirmation can become
`PERSISTED`. Under section 5's required order, a fully verifier-valid new
request may receive the zero-write consumed/conflict classification before the
current pure gate; an otherwise fresh request reaches that gate and is
zero-write `REJECTED`. Exact replay remains zero-write `ALREADY_PERSISTED`.

## 2. Separate Evidence Domains

The future entry has two non-substitutable evidence domains:

| Domain | Establishes | Does not establish |
| --- | --- | --- |
| Authority snapshot assertion | A registered authority observed one real cash pool at one time with one pre-debit available balance. | A user confirmed this buy, a receipt is genuine, P/F/C are valid, or a post-debit balance exists. |
| User confirmation artifact | A registered confirmation authority attested one explicit human "already bought" action for one exact event, verified snapshot, receipt, cash debit, time, and frozen contract identity. | The authority snapshot itself, authority alias equivalence, cash freshness, candidate eligibility, or P/F/C arithmetic. |

Neither a caller-provided hash nor a bare timestamp is proof in either domain.
The caller may transport opaque assertions and artifacts, but registered
verifiers derive every trusted identity and digest.

### 2.1 Authority Snapshot Assertion And Digest

An `authority_snapshot_assertion` is a locally verifiable proof issued by a
registered cash authority. Its verifier validates the issuer, key or proof id,
signature or equivalent authority-native proof, scope, evidence binding, and all
timestamp/decimal syntax without a network lookup or mutable external read while
the write transaction is open. An authority without locally verifiable proof is
unusable by this entry.

The verifier, not the caller, constructs this canonical authority content before
hashing:

```json
{
  "authority_issuer_id": "<registered immutable authority id>",
  "authority_snapshot_reference": "<authority-issued normalized snapshot record id>",
  "authority_scope_reference": "<authority-issued normalized scope record id>",
  "currency": "<authority-proven currency>",
  "cash_as_of": "<timezone-aware ISO 8601 datetime>",
  "authority_observed_at": "<timezone-aware ISO 8601 datetime>",
  "available_cash_before_decimal": "<canonical finite nonnegative Decimal>"
}
```

`authority_snapshot_content_sha256` is SHA-256 of the UTF-8 bytes of that
canonical object. Canonicalization sorts keys, emits no insignificant whitespace,
uses non-exponent canonical Decimal strings, and writes every datetime with an
explicit UTC offset. The digest covers only authority-verifiable immutable
snapshot facts. The authority registry fixes this canonicalization as
`pds-authority-cash-snapshot-v1`; an unsupported canonicalization version is a
verification failure, not content hashed as a snapshot fact.

`cash_as_of` and `authority_observed_at` in this object are authority-issued
timestamps fixed in the signed snapshot record, never verifier process times or
caller values. They are therefore immutable snapshot facts rather than mutable
retrieval metadata.

It MUST NOT cover `event_id`, candidate data, a recommendation, a receipt,
`P`, `F`, `C`, `actual_cash_outflow_decimal`,
`available_cash_after_decimal`, `cash_confirmed_at`, a user confirmation,
`user_confirmation_artifact`, a ledger/trade id, or a value inferred from any
of them. The authority snapshot attests pre-debit balance only; post-debit
balance is an event-specific execution fact.

The verification key/proof id, proof bytes, and any verifier-bound evidence
digest are proof-envelope metadata, not snapshot content. They are independently
verified and persisted, but a key rotation or equivalent immutable evidence copy
must not change `authority_snapshot_content_sha256` for the same snapshot facts.

The authority assertion proof and canonical content digest are separate. The
proof establishes issuance; the digest is a stable check of immutable content.
A caller cannot choose a digest, canonical object, authority, scope, balance, or
proof outcome.

The proof envelope must itself bind the verifier-observed `authority_alias` and
`authority_scope_alias`, the key/proof id, and authority evidence reference.
Those envelope fields are validated and persisted separately for audit and
canonicalization. They do not enter the authority content digest: an equivalent
issuer proof, key rotation, or alias spelling cannot manufacture a new snapshot
digest or a new consumable identity.

### 2.2 Canonical Real-Cash-Pool Identity And Alias Rules

The authority registry owns an opaque stable `canonical_cash_pool_id` for each
real cash pool. A caller cannot create, select, rename, or infer it. Registry and
authority verifier must perform the stages below, each to exactly one result:

```text
(authority_issuer_id, authority_alias, authority_scope_alias,
 authority_scope_reference)
    -> canonical_cash_pool_id

(canonical_cash_pool_id, authority_snapshot_reference)
    -> canonical_snapshot_reference

canonical_snapshot_identity =
    (canonical_cash_pool_id, canonical_snapshot_reference)
```

`authority_alias`, `authority_scope_alias`, and raw source references are
verifier-observed proof-envelope identifiers, never caller labels.
`authority_scope_reference` and `authority_snapshot_reference` are
authority-issued immutable record identities extracted and validated by the
authority verifier from the signed assertion. `canonical_snapshot_reference` is
the registry-derived opaque identity. A normalized authority reference may equal
its raw source reference only where the verifier proves that safe for the
authority namespace. Raw `(cash_authority, cash_pool_snapshot_reference)`
remains audit context only and is never the one-time-consumption identity.

The authority verifier, not registry mapping alone, must translate raw scope and
raw snapshot references to one authority-invariant `authority_scope_reference`
and `authority_snapshot_reference` inside the signed assertion. Raw references
remain in the proof envelope and are persisted separately for audit. If either
translation fails, the assertion is `REJECTED`. This makes two approved aliases
of the same snapshot produce the same authority content digest rather than a
spurious conflict.

The normalized `authority_scope_reference` and
`authority_snapshot_reference` are admissible content facts only when their
source values are bound by the authority proof and the verifier derives them
deterministically under pinned registry evidence. A registry-only relabeling or
caller-supplied alias is never an authority snapshot fact.

The registry retains explicit effective-dated evidence for each accepted
alias/scope-to-pool and authority-reference-to-canonical-snapshot mapping. Each
mapping must resolve to exactly one result. It is `REJECTED` when any mapping is
missing, stale, unsupported by registered evidence, or resolves to zero or more
than one result.

Multiple aliases are admitted only when the registry proves they are aliases of
the same real pool and maps every representation of the same authority snapshot
to the same `canonical_snapshot_identity`. If two aliases can represent the same
balance but equivalence or unique snapshot normalization is not proven, the
assertion is ambiguous and is `REJECTED`. It cannot be treated as two
independently spendable pools or two fresh snapshots.

One submitted assertion carries exactly one verifier-observed authority alias
and one verifier-observed scope alias. If its proof or registry resolution offers
multiple aliases as alternative representations of the same asserted balance,
the assertion is `REJECTED`; a writer must not select one. Multiple historical
source aliases are safe only after the registry has independently normalized each
one to the same one real pool and same one authority snapshot record.

For aliases to normalize to the same canonical snapshot, the authority verifier
must also prove that they yield the same immutable authority content, including
one authority-invariant snapshot record reference. If aliases can only be made
to share a canonical identity by ignoring a different authority reference or
different authority content, the assertion is `REJECTED`, not normalized. This
keeps a valid alias replay on the same digest while making real content changes
an explicit identity conflict.

### 2.3 Authority Assertion Acceptance

For a new event, authority assertion validation succeeds only before any
cash-consumption query and only if all conditions below hold:

- The issuer/proof appears in the closed authority registry and verifies the
  canonical authority content exactly.
- Alias and scope canonicalization return exactly one
  `canonical_snapshot_identity`; the canonical pool is the real pool authorized
  by the candidate's cash gate and has required currency.
- `cash_as_of` and `authority_observed_at` are timezone-aware, parseable, and
  pass frozen-contract cash freshness, visibility, and authority rules. No
  process time, assumed refresh interval, prior debit, CSV, local DB, position
  snapshot, or recommendation can make the assertion fresh.
- `available_cash_before_decimal` is finite/nonnegative, and the verifier
  independently recomputes `authority_snapshot_content_sha256`.

Any failure here returns `REJECTED` with zero new writes. The writer must not
query a debit row using raw or partly normalized authority values after failure,
and must not return `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` or
`CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`.

## 3. Trusted One-Time User Confirmation Artifact

### 3.1 Artifact Payload And Proof

`user_confirmation_artifact` is the sole trusted proof of explicit human
"already bought" confirmation for a new event. A closed, registered
confirmation authority issues it after the human action. It has an
issuer-assigned opaque `confirmation_artifact_id`, a registered key or proof id,
an immutable canonical payload, and a signature or equivalent verifiable proof
over that payload. A timestamp, checkbox, JSON field, UI log, or caller UUID
without registered proof is not an artifact.

The confirmation verifier canonicalizes and verifies at least this signed
payload:

```json
{
  "protocol_version": "pds-user-confirmation-artifact-v1",
  "confirmation_issuer_id": "<registered confirmation authority id>",
  "confirmation_key_or_proof_id": "<registered verification key or proof id>",
  "confirmation_artifact_id": "<issuer-issued opaque one-time id>",
  "event_id": "<exact ConfirmedBuyEvent.event_id>",
  "canonical_cash_pool_id": "<verified canonical pool id>",
  "canonical_snapshot_reference": "<verified canonical snapshot reference>",
  "authority_snapshot_content_sha256": "<verified authority content digest>",
  "receipt_reference": "<exact receipt/order reference>",
  "actual_cash_outflow_decimal": "<exact canonical C>",
  "available_cash_after_decimal": "<exact asserted post-debit balance>",
  "cash_confirmed_at": "<timezone-aware explicit confirmation datetime>",
  "user_declared_manual_order_success": true,
  "contract_id": "PDS_PERSONAL_DAILY_BUY_AMOUNT_MANUAL_CONFIRMATION",
  "contract_version": "02d",
  "contract_sha256": "3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3",
  "issued_at": "<timezone-aware issuer timestamp>"
}
```

`user_confirmation_artifact_sha256` is SHA-256 of the canonical payload. The
proof is persisted separately from the payload digest. `cash_confirmed_at` is
trusted only because it is inside this issuer-verified, event-bound artifact;
it is never accepted as a bare timestamp.

The artifact binds `event_id`, verified canonical snapshot identity and authority
digest, exact receipt reference, exact `C`, post-debit balance, confirmation
time, explicit manual-order-success declaration, and frozen contract identity.
It does not replace validation of P/F/C, receipt provenance, candidate
eligibility, NAV basis, or exact balance equation.

### 3.2 Artifact Verifier And One-Time Rules

The future `UserConfirmationArtifactVerifier` must, inside the same transaction
after authority assertion validation:

1. Resolve issuer and proof/key id only from a closed confirmation-authority
   registry and verify signature or equivalent proof over canonical payload.
2. Recompute `user_confirmation_artifact_sha256` and require every payload
   field to equal submitted event/execution facts and verified canonical snapshot
   identity/digest exactly. Its signed `cash_confirmed_at` must exactly equal
   `event.confirmed_at` and the debit's persisted `cash_confirmed_at`.
3. Require literal boolean `user_declared_manual_order_success=true`, valid
   timezone-aware `cash_confirmed_at` and `issued_at`, and exact frozen contract
   id/version/SHA-256. The artifact must never derive from a legacy ledger, CSV,
   position snapshot, candidate, recommendation, model result, or default.
4. Treat issuer-assigned artifact id as one-time. In addition to issuer's signed
   uniqueness claim, the local event journal consumes it with durable uniqueness
   in the same commit as event and debit. A rejected or rolled-back request
   consumes neither the artifact nor the snapshot; it may only retry the same
   event with the same still-valid artifact and facts.

An artifact copied to a different event fails step 2 because signed `event_id`
differs; it returns generic `REJECTED` before snapshot-consumed lookup. An altered
artifact, forged signature, unknown issuer/key, mismatched contract, receipt,
`C`, snapshot identity/digest, or confirmation time also returns `REJECTED` with
zero new rows and no snapshot-consumption classification.

For defense in depth, a new event whose otherwise verified artifact id already
exists under the same confirmation issuer is generic `REJECTED`. Exact same-event
replay does not reach this rule: existing `event_id` returns `ALREADY_PERSISTED`.
A changed same-event request returns `EVENT_ID_CONFLICT` before either verifier,
as required by durable event idempotency.

## 4. Future Schema Design

This is future schema design only. No migration is authorized or performed here.
The 03d1 future `confirmed_buy_events` definition retains existing fields and
adds confirmation-artifact persistence and uniqueness:

```sql
user_confirmation_issuer_id TEXT NOT NULL,
user_confirmation_key_or_proof_id TEXT NOT NULL,
user_confirmation_artifact_id TEXT NOT NULL,
user_confirmation_artifact_sha256 TEXT NOT NULL
    CHECK (length(user_confirmation_artifact_sha256) = 64),
user_confirmation_artifact_payload_json TEXT NOT NULL,
user_confirmation_artifact_proof TEXT NOT NULL,
user_confirmation_artifact_proof_sha256 TEXT NOT NULL
    CHECK (length(user_confirmation_artifact_proof_sha256) = 64),
user_confirmation_artifact_verified_at TEXT NOT NULL,
user_confirmation_artifact_confirmed_at TEXT NOT NULL,
CONSTRAINT uq_confirmed_buy_events_user_confirmation_artifact
    UNIQUE (user_confirmation_issuer_id, user_confirmation_artifact_id)
```

`user_confirmation_artifact_payload_json` is the exact canonical signed payload
above, and its digest is recomputed before persistence. The proof is retained as
opaque signed proof; its SHA-256 prevents a changed proof being silently treated
as the same request. The one-to-one event row consumes the artifact, so no fourth
journal is introduced: the atomic write remains one trade, one event, one debit.

03d2 raw snapshot uniqueness is replaced by normalized debit fields and
constraint below. Raw identifiers remain audit-only; canonical identity is the
sole anti-double-spend key:

```sql
authority_issuer_id TEXT NOT NULL,
authority_key_or_proof_id TEXT NOT NULL,
authority_alias TEXT NOT NULL,
authority_scope_alias TEXT NOT NULL,
authority_scope_source_reference TEXT NOT NULL,
authority_scope_reference TEXT NOT NULL,
authority_snapshot_source_reference TEXT NOT NULL,
authority_snapshot_reference TEXT NOT NULL,
canonical_cash_pool_id TEXT NOT NULL,
canonical_snapshot_reference TEXT NOT NULL,
authority_snapshot_content_sha256 TEXT NOT NULL
    CHECK (length(authority_snapshot_content_sha256) = 64),
authority_snapshot_content_json TEXT NOT NULL,
authority_snapshot_proof TEXT NOT NULL,
authority_snapshot_proof_sha256 TEXT NOT NULL
    CHECK (length(authority_snapshot_proof_sha256) = 64),
authority_snapshot_evidence_sha256 TEXT NOT NULL
    CHECK (length(authority_snapshot_evidence_sha256) = 64),
authority_snapshot_verified_at TEXT NOT NULL,
CONSTRAINT uq_confirmed_buy_cash_pool_debits_canonical_snapshot
    UNIQUE (canonical_cash_pool_id, canonical_snapshot_reference)
```

The debit retains 03d1's separate `available_cash_before_decimal`,
`actual_cash_outflow_decimal`, `available_cash_after_decimal`, P/F/C, receipt,
and fee-semantics fields. It must never put after-balance, receipt, P/F/C, or a
confirmation fact into `authority_snapshot_content_json` or its digest. The
03d1 debit `cash_confirmed_at` and the event artifact-confirmed field are both
populated only from the verified artifact's signed `cash_confirmed_at`; no
separate caller timestamp or default is accepted.

`request_sha256` covers every canonical submitted event/execution field, the
submitted authority-assertion envelope and proof, and the submitted confirmation
artifact payload and proof. It deliberately excludes verifier-derived canonical
identity and authority digest, because exact existing `event_id` replay/conflict
must be decidable before either verifier runs. Those derived values are persisted
separately only after first-write verification. Thus the event-id branch compares
the same canonical submitted envelope, while a new event can never nominate a
trusted canonical identity or digest.

The future migration retains all 03d1 requirements: one tested schema
transaction, `trades` natural-key removal only as specified there, foreign keys
on every writer connection, integrity checks before commit, no historical
confirmation/cash-debit backfill, and no legacy-row mutation.

## 5. Single-Transaction Verified Persist Protocol

The future writer uses one SQLite connection with `PRAGMA foreign_keys=ON` and
one `BEGIN IMMEDIATE` transaction. Registered verifiers are local and
deterministic over submitted proof plus pinned registry material; they must not
make a network request, consult an implicit live balance, or write independent
state while this transaction is open. It must not use UPSERT, a separate
reservation transaction, or legacy helpers that open independent connections.

For this replacement protocol, the 03d1 pre-transaction gate ordering is
narrowly superseded. A lock-only transaction preserves exact event idempotency
and prevents classification of unverified snapshots. No ledger/event/debit insert
is attempted until existing pure gate and all execution checks pass.

```text
parse event, execution, authority assertion, and confirmation artifact
canonicalize untrusted request and calculate request_sha256 without I/O
if syntax/canonicalization fails: return REJECTED, zero writes

BEGIN IMMEDIATE
  select confirmed_buy_events by exact event_id
  if found and stored request_sha256 == incoming request_sha256:
      COMMIT
      return ALREADY_PERSISTED(existing ledger_trade_id), zero new writes
  if found and stored request_sha256 != incoming request_sha256:
      ROLLBACK
      return EVENT_ID_CONFLICT, zero new writes

  verify authority_snapshot_assertion against registered authority registry
  derive canonical_snapshot_identity and authority_snapshot_content_sha256
  if authority verification or canonicalization fails:
      ROLLBACK
      return REJECTED, zero new writes

  verify user_confirmation_artifact against confirmation registry
  require exact event_id, verified identity/digest, receipt, C, confirmation
      time, explicit success declaration, and contract-identity bindings
  if artifact verification or binding fails:
      ROLLBACK
      return REJECTED, zero new writes

  select confirmed_buy_events by (user_confirmation_issuer_id,
      user_confirmation_artifact_id)
  if any row exists (necessarily a different event after the event-id check):
      ROLLBACK
      return REJECTED, zero new writes

  select confirmed_buy_cash_pool_debits by canonical_snapshot_identity
  if row exists and authority_snapshot_content_sha256 is equal:
      ROLLBACK
      return CASH_POOL_SNAPSHOT_ALREADY_CONSUMED, zero new writes
  if row exists and authority_snapshot_content_sha256 differs:
      ROLLBACK
      return CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT, zero new writes

  resolve trusted immutable candidate and evaluate existing pure gate
  validate receipt provenance, single NAV basis, receipt-bound shares, P/F/C,
      available_before - C == available_after, and available_before >= C
  if any gate or execution validation fails:
      ROLLBACK
      return REJECTED, zero new writes

  insert one trades row from explicit validated P/F/NAV/shares facts
  insert one confirmed_buy_events row including consumed confirmation artifact
  insert one confirmed_buy_cash_pool_debits row including verified authority facts
      and canonical snapshot identity
COMMIT
return PERSISTED(ledger_trade_id)
```

Only exact existing `event_id` replay/conflict may occur before authority and
artifact verification. For every new event, no raw snapshot reference, raw
authority alias, claimed digest, or bare confirmation time may be used for an
artifact lookup or cash-snapshot lookup. Therefore invalid authority assertion
or confirmation artifact cannot probe whether a snapshot is consumed or whether
an identity/content conflict exists.

Artifact uniqueness is checked only after verifier success and before snapshot
lookup. Its failure is deliberately generic `REJECTED`. Snapshot lookup is only
after both evidence domains validate, with exactly these outcomes:

| Verified canonical identity state | Verified authority digest | Result | Durable change |
| --- | --- | --- | --- |
| No debit row | Any verifier-derived digest | Continue to existing gate/execution validation. | Only a fully valid request can insert three rows. |
| Debit row exists | Equal | `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` | None. |
| Debit row exists | Different | `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT` | None. |

`BEGIN IMMEDIATE` serializes competing writers before either decides that a
verified canonical identity is absent. Composite canonical-snapshot and
confirmation-artifact uniqueness constraints are fail-closed final defenses. A
busy-timeout failure, foreign-key failure, uniqueness failure, or insert
exception rolls back all tentative rows and returns `WRITE_FAILED`; no retry may
insert only a debit, artifact, event, or trade.

## 6. Result And Replay Semantics

| Result | Required condition | Durable row change |
| --- | --- | --- |
| `PERSISTED` | New event passes authority verification, alias canonicalization, artifact verification, no prior artifact/snapshot consumption, all 03d1 gates, and all execution facts. | Exactly one trade, one event with one artifact, and one matching debit. |
| `ALREADY_PERSISTED` | Same `event_id` and exact canonical `request_sha256`. | None; return original trade id. |
| `EVENT_ID_CONFLICT` | Same `event_id` with any different canonical request hash. | None; no verifier is consulted. |
| `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` | New event has valid authority and artifact proofs, then resolves to existing canonical identity with equal authority digest. | None. |
| `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT` | New event has valid authority and artifact proofs, then resolves to existing canonical identity with different authority digest. | None. |
| `REJECTED` | Parsing, authority, alias, artifact, artifact-replay, gate, receipt, P/F/C, balance, source, or schema rule fails. | None. |
| `WRITE_FAILED` | Transactional SQLite or insertion failure occurs after tentative write begins. | None after rollback. |

Exact replay is recognized before verifier calls and never consumes another
artifact or snapshot. A changed same-event request is not replay even when it
contains a valid new artifact. A different event carrying first event's artifact
is `REJECTED` due to signed event binding, not a cash-snapshot result.

## 7. Independent Successor Confirmation

A later valid confirmation requires a new independently authority-verified
`canonical_snapshot_identity`, a new `authority_snapshot_content_sha256`, and a
new one-time `user_confirmation_artifact` bound to its own event, receipt, `C`,
confirmation time, and frozen contract identity. A distinct raw alias is not a
new identity unless registry canonicalization proves a distinct real pool
snapshot.

The new authority snapshot may report a pre-debit balance numerically equal to
an earlier debit's `available_cash_after_decimal`. That coincidence proves
nothing. The future writer must not read old debit data, a legacy ledger/trade,
CSV, position snapshot, candidate, recommendation, model output, or default to
construct, validate, refresh, or confirm new snapshot facts, alias mapping,
digest, receipt, `C`, post-debit balance, or confirmation artifact.

## 8. Required Future Fixture Matrix

All future fixtures use a temporary SQLite file under `tmp_path` so separate
connections exercise SQLite locking. They use test-local registered authority
and confirmation verifiers plus test-only executable candidates. They must not
run wrappers, daily strategy, backtests, network clients, or write repository
`data/` or `results/`. Fixture-only candidates do not change current
`code_ready=false` or `nonzero_daily_amount_allowed=false`.

Let verified `S1` resolve to canonical identity `(pool-01, snapshot-001)` and
authority digest `H1`, with `before=100`. Let `A1` be valid one-time artifact
bound to `event-1`, `S1`, receipt `R1`, `C=17.17`, `after=82.83`, and frozen 02d
contract. Counts are respectively `trades`, `confirmed_buy_events`, and
`confirmed_buy_cash_pool_debits`.

| ID | Setup and action | Exact expected result |
| --- | --- | --- |
| VCB-01 | Persist valid `event-1` using `S1` and `A1`. Submit distinct `event-2` with fully verified same `S1`/`H1`, but valid distinct artifact `A2` bound to `event-2`, its own receipt, `C`, and confirmation time. | First `PERSISTED`; second `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`; final counts `(1, 1, 1)`. Different valid per-event artifact does not turn consumed immutable snapshot into conflict. |
| VCB-02 | After VCB-01, submit `event-2` using raw alias/reference resembling `S1` but forged signature, unknown key, invalid scope proof, missing alias mapping, or inability to derive one canonical identity/digest. | `REJECTED`; counts remain `(1, 1, 1)`. Response is neither consumed nor identity-conflict. Spy proves no debit lookup occurs. |
| VCB-03 | Persist `event-1` using `A1`; submit distinct `event-2` carrying exact copied `A1` and otherwise valid independent snapshot/execution facts. | `REJECTED` because signed artifact binds `event-1`, not `event-2`; counts remain `(1, 1, 1)`. Spy proves no cash-snapshot lookup after artifact binding fails. |
| VCB-04 | Present authority assertion whose aliases/scopes map to zero canonical pools, multiple pools, multiple possible canonical snapshot references, or two aliases that can show one balance without registry-proven equivalence. | `REJECTED`; fresh database counts `(0, 0, 0)`; no raw-alias debit lookup occurs. |
| VCB-05 | Use two connections concurrently with distinct event ids and distinct valid artifacts, both bound to same valid `S1`/`H1`; coordinate attempts to contend for `BEGIN IMMEDIATE`. | Result multiset exactly `{PERSISTED, CASH_POOL_SNAPSHOT_ALREADY_CONSUMED}`; final counts `(1, 1, 1)`. Exactly one canonical debit identity and one persisted artifact exist; no duplicate or accepted `SQLITE_BUSY`. |
| VCB-06 | Persist valid `event-1` with `S1`/`A1`. Submit valid `event-2` with independent new canonical identity `(pool-01, snapshot-002)`, new authority digest `H2`, and new artifact `A2`. Spy fails if writer reads first debit after-balance, ledger, CSV, position snapshot, candidate amount, or recommendation to construct successor. | Both calls `PERSISTED`; final counts `(2, 2, 2)`. `S2` may independently report `before=82.83`, but only authority proof establishes it. |
| VCB-07 | Persist valid `event-1`; resubmit canonical-equivalent full request, then submit same event id with one changed request field or artifact. | Exact replay `ALREADY_PERSISTED` with original trade id and counts `(1, 1, 1)`. Changed request `EVENT_ID_CONFLICT`, no verifier call, no new rows, originals unchanged. |
| VCB-08 | Persist valid `event-1` using `(pool-01, snapshot-001, H1)`. Submit another event with valid authority/artifact proof resolving to same identity but authority digest `H1-mutated`. | `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`; counts remain `(1, 1, 1)`. Mutation changes canonical authority content, not JSON whitespace or confirmation fields. |
| VCB-09 | Supply verifier-valid new-event artifact whose issuer/artifact id is already recorded for another event, or force event-artifact unique constraint after tentative inserts. | First case generic `REJECTED` before snapshot classification. Second `WRITE_FAILED`; rollback leaves fresh database counts `(0, 0, 0)`. |

Existing 03d1 baseline, execution, fee, idempotency, migration, and legacy-path
fixtures remain cumulative unless replaced here. In particular, actual current
runtime remains `REJECTED` with zero writes before any fixture-only executable
path could be used outside a temporary database.

## 9. Boundary And Self-Check

- Authority snapshot content is immutable and authority-verifiable only; it
  excludes event-specific receipt, P/F/C, after-balance, and confirmation facts.
- Confirmation artifact is separate signed, one-time, event-bound proof; a
  timestamp alone is never confirmation evidence.
- Every alias and scope normalizes to one actual cash pool and one snapshot
  identity before consumption can be classified. Unknown or overlapping alias
  semantics fail closed.
- New events validate authority proof and confirmation proof before any
  snapshot-consumed or identity-conflict query. Invalid claims receive only
  `REJECTED` and no such classification.
- Exactly one successful event consumes one verified canonical snapshot. A
  genuine successor needs newly verified identity and new artifact.
- No automatic write arises from recompute, wrapper, pipeline, legacy
  `record-dca`, existing `--execute`, dashboard acceptance, CSV, or a
  recommendation.
- Current real operations remain blocked by `code_ready=false` and
  `nonzero_daily_amount_allowed=false`.
- This design awaits independent review. It does not claim scheduler acceptance
  or authorize implementation, migration, writing, data collection, daily
  strategy execution, backtesting, network work, commit, or push.
