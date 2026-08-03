# Personal Daily Strategy Stage 3 Confirmed-Buy Cash-Pool Anti-Double-Spend Design 03d2

- `execution_unit`: `personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d2_cash_pool_anti_double_spend`
- `status`: `DESIGN_FINALIZED_PENDING_INDEPENDENT_REVIEW`
- `accepted`: `false`
- `scope`: targeted repair of the unaccepted 03d1 confirmed-buy cash-pool snapshot reuse gap
- `current_runtime_authorization`: `none`
- `current_code_ready`: `false`
- `current_nonzero_daily_amount_allowed`: `false`

## 1. Purpose, Status, And Replacement Scope

This document defines a fail-closed, one-time-consumption protocol for the
user-confirmed cash snapshot required by the future explicit confirmed-buy
entry. It is a targeted design repair for the unaccepted
[03d1 write-path design](personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d1.md).
It does not alter 03d1, the frozen
[02d contract](personal_daily_strategy_contract_frozen_candidate_02d.md),
runtime code, tests, database, ledger, `project_memory`, a Gate, or deployment
state.

For any future implementation, this document replaces only the 03d1
cash-pool-debit schema and persist semantics where they concern snapshot
identity, snapshot content, duplicate handling, and successor confirmations.
All other 03d1 requirements remain cumulative, including the single execution
NAV authority, receipt-bound shares, P/F/C projection, candidate registry,
pure write gate, atomic three-row write, migration constraints, and legacy-path
prohibitions. This repair does not make 03d1 accepted and is not writer,
migration, ledger-write, nonzero-amount, scheduler-acceptance, or Gate-unlock
authorization.

The current runtime remains fail closed. `code_ready=false` and
`nonzero_daily_amount_allowed=false`; therefore every new real confirmation
remains a zero-write `REJECTED` result even if it supplies a syntactically valid
cash snapshot. This does not change the required zero-write exact replay result
for an already committed event.

## 2. Immutable Cash Snapshot Identity And Trust Boundary

### 2.1 Identity

Every submitted cash-pool debit has exactly one immutable identity:

```text
cash_snapshot_identity = (cash_authority, cash_pool_snapshot_reference)
```

`cash_authority` is the exact stable identifier of the authority already
accepted by the future contract-owned cash gate. It is resolved only from a
closed authority registry; an ad hoc display name, account nickname, CSV
column, or caller-selected string is not an authority.

`cash_pool_snapshot_reference` is an opaque identifier issued by that authority
for one concrete cash-pool snapshot or statement record. It must be unique in
that authority's namespace and must identify the applicable pool/account scope
and currency. A reference is admissible only when the registered authority
verifier can prove that the authority issued it and returns the corresponding
immutable snapshot facts. A free-text description, manually invented token,
reformatted identifier, filename, hash supplied by the caller, or an unverified
screen transcription is not a reference and is rejected.

The persistence type is `TEXT` only to carry an opaque authority identifier. It
does not mean arbitrary text is accepted. If an authority cannot provide a
verifiable immutable reference and facts through its approved verifier, this
protocol has no fallback and the request is `REJECTED`.

### 2.2 Verified Snapshot Content And Digest

The authority verifier, not the caller, constructs the normalized confirmed
cash-debit snapshot. Its exact canonical JSON object is:

```json
{
  "protocol_version": "pds-confirmed-buy-cash-snapshot-v1",
  "cash_authority": "<registered authority id>",
  "cash_pool_snapshot_reference": "<authority-issued opaque reference>",
  "cash_pool_scope_reference": "<authority-issued pool/account scope reference>",
  "currency": "<authority-proven currency>",
  "cash_as_of": "<timezone-aware ISO 8601 datetime>",
  "authority_observed_at": "<timezone-aware ISO 8601 datetime>",
  "authority_snapshot_evidence_sha256": "<SHA-256 of verifier-bound authority evidence>",
  "available_cash_before_decimal": "<canonical finite Decimal>",
  "actual_cash_outflow_decimal": "<canonical finite Decimal>",
  "available_cash_after_decimal": "<canonical finite Decimal>",
  "receipt_reference": "<opaque receipt/order reference>",
  "receipt_observed_at": "<timezone-aware ISO 8601 datetime>",
  "cash_confirmed_at": "<timezone-aware explicit user-confirmation datetime>"
}
```

`cash_snapshot_content_sha256` is `SHA-256` of the UTF-8 bytes of that exact
canonical JSON. Canonicalization sorts object keys, emits no insignificant
whitespace, uses canonical non-exponent `Decimal` strings, and serializes every
datetime as a timezone-aware ISO 8601 value with an explicit offset. The
authority verifier must normalize its returned facts before hashing; a caller
cannot nominate either the normalized object or its digest as trusted. The
writer recomputes the digest from verifier-returned facts and rejects any
submitted claim that differs.

The normalized content is deliberately tied to the pool scope, authority
evidence, balances, actual cash debit, receipt, and explicit user confirmation,
but never to `event_id`, candidate id, recommendation amount, a ledger row, or
a derived balance. Thus a second event that repeats the same immutable snapshot
has the same snapshot digest, while a changed representation under the same
identity has a different digest and is detectable as an identity conflict.

### 2.3 Acceptance Conditions

For a new event, the verified snapshot is usable only when all of the following
are true:

- The authority is registered, matches the cash authority that satisfied the
  candidate's cash gate, and its verifier proves the reference, scope, currency,
  and immutable authority evidence.
- The snapshot has a non-empty authority-issued identity and a verifier-derived
  `cash_snapshot_content_sha256`.
- `cash_as_of`, `authority_observed_at`, `receipt_observed_at`, and
  `cash_confirmed_at` are timezone-aware, valid, and satisfy the frozen
  contract's cash freshness and visibility rules. No local default age, process
  time, or assumed refresh cadence may make a snapshot fresh.
- The user explicitly confirms this exact identity and digest after observing
  the authority facts and receipt. `cash_confirmed_at` cannot be copied from a
  prior event or filled with process time.
- `available_cash_before_decimal`, `actual_cash_outflow_decimal`, and
  `available_cash_after_decimal` are finite `Decimal` values; the first two are
  nonnegative and the cash outflow is positive.
- The receipt-bound value is exactly the already-required `C`, and the exact
  arithmetic identity holds without rounding or tolerance:

```text
available_cash_before_decimal - C == available_cash_after_decimal
available_cash_before_decimal >= C
```

All existing 03d1 P/F/C, receipt, candidate, and single-NAV-authority checks
remain required. A snapshot is an additional execution fact, not a substitute
for `evaluate_ledger_write_allowed()` or for the frozen contract's
`cash_fresh_and_sufficient` gate.

## 3. One-Time Consumption Invariants

1. A snapshot is unconsumed exactly when no committed
   `confirmed_buy_cash_pool_debits` row has its
   `cash_snapshot_identity`. A successful new event consumes the identity in
   the same transaction that inserts its trade, event, and debit rows.
2. A consumed identity cannot finance any distinct `event_id`, even when all
   balances, receipt facts, and digest are byte-for-byte identical. A failed or
   rolled-back transaction consumes nothing.
3. The same identity must always resolve to the same normalized snapshot digest.
   A different digest is an authority/content inconsistency, not a new cash
   snapshot, and fails closed as `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`.
4. `request_sha256` must cover the canonical event, execution, cash-pool debit,
   `cash_authority`, `cash_pool_snapshot_reference`, and the verifier-derived
   `cash_snapshot_content_sha256`. It retains the existing 03d1 coverage of
   receipt, P/F/C, candidate/evidence references, and the sole `nav_basis`.
5. Exact `event_id` replay is idempotent only through the existing event hash
   rule. It does not consume a second snapshot or reopen the committed one.
6. No read of a previous debit's `available_cash_after_decimal`, a legacy
   ledger/trade row, CSV, position snapshot, candidate, recommendation, model
   result, or default can create, replenish, transform, or attest a cash
   snapshot identity, reference, balance, digest, or user confirmation.

This protocol intentionally consumes a complete authority snapshot after one
accepted debit, even when its post-debit balance would cover another purchase.
The conservative cost is required to prevent two confirmations from treating a
single observed balance as independently spendable.

## 4. Future Schema Design

The future migration described by 03d1 must use the following replacement DDL
for the cash-pool journal. This is design text only; no migration is authorized
or performed by this document.

```sql
CREATE TABLE confirmed_buy_cash_pool_debits (
    event_id TEXT PRIMARY KEY,
    ledger_trade_id INTEGER NOT NULL UNIQUE,
    cash_authority TEXT NOT NULL,
    cash_pool_snapshot_reference TEXT NOT NULL,
    cash_snapshot_content_sha256 TEXT NOT NULL
        CHECK (length(cash_snapshot_content_sha256) = 64),
    cash_snapshot_protocol_version TEXT NOT NULL
        CHECK (cash_snapshot_protocol_version =
            'pds-confirmed-buy-cash-snapshot-v1'),
    cash_pool_scope_reference TEXT NOT NULL,
    currency TEXT NOT NULL,
    cash_as_of TEXT NOT NULL,
    authority_observed_at TEXT NOT NULL,
    authority_snapshot_evidence_sha256 TEXT NOT NULL
        CHECK (length(authority_snapshot_evidence_sha256) = 64),
    cash_confirmed_at TEXT NOT NULL,
    available_cash_before_decimal TEXT NOT NULL,
    subscription_principal_decimal TEXT NOT NULL,
    cash_fee_decimal TEXT NOT NULL,
    actual_cash_outflow_decimal TEXT NOT NULL,
    available_cash_after_decimal TEXT NOT NULL,
    fee_cash_semantics TEXT NOT NULL CHECK (fee_cash_semantics IN (
        'additional_cash_outflow', 'included_in_buy_amount', 'included_in_nav',
        'none', 'no_fee'
    )),
    receipt_reference TEXT NOT NULL,
    persisted_at TEXT NOT NULL,
    writer_version TEXT NOT NULL,
    CONSTRAINT uq_confirmed_buy_cash_pool_debits_snapshot_identity
        UNIQUE (cash_authority, cash_pool_snapshot_reference),
    FOREIGN KEY (event_id) REFERENCES confirmed_buy_events(event_id),
    FOREIGN KEY (ledger_trade_id) REFERENCES trades(id)
);
```

The named composite uniqueness constraint is the durable concurrency guard for
`cash_snapshot_identity`. Both columns are `NOT NULL`, so SQLite cannot admit
multiple null variants. It is not replaced by an index on reference alone,
`event_id`, an amount, a date, a receipt, or a digest.

`cash_snapshot_content_sha256` is persisted with the debit and is included in
the request hash. The schema cannot by itself distinguish the two semantic
duplicate outcomes; the transaction below reads the existing row under the
same write lock before insertion. The uniqueness constraint remains the
fail-closed last line of defense against an implementation regression or a
concurrent writer.

The future migration must retain every other 03d1 migration requirement:
one tested schema transaction, no legacy confirmation backfill, `trades` natural
unique-key removal only as described there, foreign keys enabled on every writer
connection, and integrity checks before migration commit.

## 5. Single-Transaction Persist Protocol

The future writer uses one SQLite connection, enables `PRAGMA foreign_keys=ON`,
uses a bounded SQLite busy wait sufficient for normal writer serialization, and
uses exactly one `BEGIN IMMEDIATE` transaction for one request. It must not use
an UPSERT, split the debit check from the inserts, call legacy helpers with
their own connections, or reserve a snapshot outside this transaction.

Before opening the transaction, the writer may only parse required fields,
canonicalize the submitted request, and prepare a locally verifiable authority
snapshot assertion. It performs no durable write. The authority assertion must
be locally verifiable by the registered verifier; an authority needing an
unverified free-text claim or an implicit network lookup cannot be used. Parsing
failure is `REJECTED` with no writes.

Inside the one transaction, the ordered behavior is exactly:

```text
BEGIN IMMEDIATE
  select confirmed_buy_events by exact event_id
  if existing request_sha256 == incoming request_sha256:
      COMMIT
      return ALREADY_PERSISTED(existing ledger_trade_id), zero new writes
  if event_id exists with a different request_sha256:
      ROLLBACK
      return EVENT_ID_CONFLICT, zero new writes

  select confirmed_buy_cash_pool_debits by
      (cash_authority, cash_pool_snapshot_reference)
  if an existing debit has a different cash_snapshot_content_sha256:
      ROLLBACK
      return CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT, zero new writes
  if an existing debit has the same cash_snapshot_content_sha256:
      ROLLBACK
      return CASH_POOL_SNAPSHOT_ALREADY_CONSUMED, zero new writes

  resolve the trusted immutable candidate and evaluate the existing pure gate
  verify the authority-issued snapshot assertion and recompute its digest
  validate snapshot freshness, exact user confirmation, and before - C == after
  validate all existing 03d1 P/F/C, receipt, shares, and one-NAV-basis rules
  if any validation fails:
      ROLLBACK
      return REJECTED(reasons), zero new writes

  insert one trades row from explicit P/F/NAV/shares values
  insert one confirmed_buy_events row with the incoming request_sha256
  insert one confirmed_buy_cash_pool_debits row with the identity and digest
COMMIT
return PERSISTED(ledger_trade_id)
```

The event-id branches take precedence. Consequently, a changed request using an
existing `event_id` is always `EVENT_ID_CONFLICT`, even if its changed snapshot
would also conflict with an existing cash identity. For different event ids,
the snapshot-digest comparison takes precedence over ordinary consumption:

| Existing cash identity state | Incoming event id | Incoming digest | Required result | Durable change |
| --- | --- | --- | --- | --- |
| No row | New | Verifier-derived digest | Continue to all gates; only a fully valid request can be `PERSISTED`. | On success, exactly one trade, event, and debit. |
| Row exists | Different | Same | `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` | None; original rows remain unchanged. |
| Row exists | Different | Different | `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT` | None; original rows remain unchanged. |
| Event row exists | Same | Same canonical request hash | `ALREADY_PERSISTED` | None; return the original trade id. |
| Event row exists | Same | Different request hash | `EVENT_ID_CONFLICT` | None. |

`BEGIN IMMEDIATE` serializes competing writers before either can decide that an
identity is absent. The second normally waits for the first to commit, then
observes the committed debit and returns the corresponding consumed/conflict
result. If the configured SQLite busy wait itself expires, that caller returns
`WRITE_FAILED` with no rows from that caller; it must never retry only the debit
insert or bypass the identity lookup. Any foreign-key error, uniqueness error,
or insert exception likewise rolls back all tentative rows and returns
`WRITE_FAILED`.

## 6. Successor Confirmation Rule

A later legitimate confirmation requires all of the following, independently of
the first confirmation:

- A new `cash_snapshot_identity`, with a new authority-issued
  `cash_pool_snapshot_reference` under a registered authority.
- New verifier-returned normalized content and a new
  `cash_snapshot_content_sha256`.
- A new explicit user confirmation bound to that identity and digest, with its
  own valid `cash_confirmed_at` and current freshness proof.
- Its own receipt-bound `C`, exact before/after reconciliation, and every
  existing 03d1 and frozen-contract gate.

The new authority snapshot may independently report a `before` value that is
numerically equal to the first debit's recorded `after` value. That coincidence
does not establish lineage and grants no shortcut: the successor is valid only
when the authority verifier independently proves its new reference and content.
The writer must not read the prior debit to seed or check the successor beyond
the one-time identity lookup. It must not derive the successor from the prior
`after`, legacy ledger/trade data, any CSV, a position snapshot, a candidate,
or a recommendation.

## 7. Required Future Fixture Matrix

All future tests use a temporary SQLite file under `tmp_path`, not an in-memory
database, so separate writer connections exercise SQLite locking. They use only
test-local authority-verifier fixtures and test-only executable candidates. They
must not run wrappers, daily strategy, backtests, network clients, or write
repository `data/` or `results/`. The test-only inputs do not change current
`code_ready=false` or `nonzero_daily_amount_allowed=false` runtime facts.

Unless stated otherwise, each named valid snapshot is authority-verified,
fresh, explicitly user-confirmed, receipt-bound, and reconciles exactly. Let
`S1 = (authority-A, snapshot-001, H1)` with `before=100`, `C=17.17`, and
`after=82.83`; let `S2 = (authority-A, snapshot-002, H2)` with a separately
verified reference. All counts below refer respectively to `trades`,
`confirmed_buy_events`, and `confirmed_buy_cash_pool_debits`.

| ID | Setup and action | Exact expected result |
| --- | --- | --- |
| AS-01 | Submit valid `event-A` using `S1`; after it commits, submit otherwise valid distinct `event-B` reusing exactly `S1`. | First result is `PERSISTED`. Second result is `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`. Final counts are `(1, 1, 1)`; `event-B` has no row and every original value is unchanged. |
| AS-02 | After valid `event-A` consumes `(authority-A, snapshot-001)`, submit distinct `event-B` with the same identity but a verifier result whose normalized content changes, producing `H1-mutated`. | `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`; final counts remain `(1, 1, 1)`. The test must mutate a canonical snapshot field such as `after`, evidence digest, receipt reference, or `C`, not merely JSON formatting. |
| AS-03 | Start two separate connections concurrently, each with a different event id and the same valid `S1`. Coordinate them so both contend for `BEGIN IMMEDIATE`, with a busy timeout longer than the first transaction's controlled hold. | The unordered result pair is exactly `{PERSISTED, CASH_POOL_SNAPSHOT_ALREADY_CONSUMED}`. Final counts are exactly `(1, 1, 1)`, exactly one row has identity `(authority-A, snapshot-001)`, and no `SQLITE_BUSY`, duplicate trade, duplicate event, or duplicate debit is accepted. |
| AS-04 | Persist valid `event-A` with `S1`. Then supply valid `event-B` with independently authority-verified, fresh `S2`, a distinct user confirmation, its own receipt/P/F/C, and its own exact balance equation. A spy fails the test if the writer reads the first debit's `after`, a legacy ledger, CSV, position snapshot, candidate amount, or recommendation to construct `S2`. | Both calls return `PERSISTED`; final counts are `(2, 2, 2)` and the two debit rows have distinct identities and digests. `S2` may happen to report `before=82.83`, but the fixture must obtain that fact only from the independent authority verifier. |
| AS-05 | Submit valid `event-A` with `S1`, then resubmit its canonical-equivalent complete request with the same `event_id` and request hash. | First result is `PERSISTED`; replay is `ALREADY_PERSISTED` with the original `ledger_trade_id`; final counts stay `(1, 1, 1)` and no new identity is consumed. |
| AS-06 | After AS-05's first call, submit the same `event_id` with any changed canonical field or hash, including a changed cash identity, digest, receipt, P/F/C, or confirmation time. | `EVENT_ID_CONFLICT`; final counts stay `(1, 1, 1)` and the original event/debit/trade are unchanged. This confirms event-id precedence over snapshot-conflict classification. |
| AS-07 | Use a new identity but make the authority proof absent/unverifiable, snapshot stale under the frozen cash rule, user confirmation absent/reused, `before < C`, or `before - C != after`. | `REJECTED`; in a fresh database final counts are `(0, 0, 0)`. No fallback may read a previous `after`, ledger, CSV, position snapshot, or recommendation. |
| AS-08 | Directly exercise the replacement DDL with two debit insert attempts bearing the same `(cash_authority, cash_pool_snapshot_reference)`. | The composite `UNIQUE` constraint rejects the second insert. The writer-level tests above remain required to map preexisting same-digest and different-digest identities to their distinct fail-closed results before insertion. |

The existing 03d1 B/X/F/I/R fixture requirements remain cumulative. In
particular, B-01 must still reject the actual current runtime before any of
these valid fixture-only paths can be used outside temporary tests.

## 8. Boundary And Self-Check

- There is no automatic write from recompute, wrapper, pipeline, legacy
  `record-dca`, existing `--execute`, dashboard acceptance path, CSV, or a
  recommendation.
- This protocol never treats a previous `after` balance as a reusable cash pool
  or a successor snapshot. It requires a newly authority-issued and newly
  user-confirmed identity for every later accepted event.
- The composite uniqueness constraint and `BEGIN IMMEDIATE` protect the same
  identity under sequential and concurrent different-event attempts.
- Exact event replay remains idempotent; altered event replay and altered
  same-identity snapshot content fail closed with distinct results and zero new
  writes.
- Current real operations remain blocked by `code_ready=false` and
  `nonzero_daily_amount_allowed=false`.
- This document is a design artifact only. It does not authorize a writer,
  database migration, account/ledger write, data collection, daily strategy,
  backtest, network access, scheduler acceptance, commit, or push.
