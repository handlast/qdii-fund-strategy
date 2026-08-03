# Personal Daily Strategy Self-Attested Personal Log Contract 04a

- `execution_unit`: `personal_daily_strategy_self_attested_personal_log_contract_04a`
- `contract_id`: `PDS_USER_SELF_ATTESTED_PERSONAL_LOG`
- `contract_version`: `04a`
- `document_phase`: `DESIGN_ONLY`
- `fact_source`: `USER_SELF_ATTESTED`
- `assurance`: `PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY`
- `namespace`: `USER_SELF_ATTESTED_PERSONAL_LOG`
- `allowed_statuses`: `SELF_ATTESTED`, `CONSISTENCY_CHECKED`, `REJECTED`, `ALREADY_RECORDED`
- `confirmed_buy_mainline_state`: `REJECTED` / `blocked`
- `code_ready`: `false`
- `nonzero_daily_amount_allowed`: `false`
- `real_confirmed_buy_writes`: `0`
- `implementation_authorization`: `none`

This document defines a future local path for one user to record a manual
personal transaction from the user's own explicit statement. It is a personal
log, not independent transaction evidence. The path is fully isolated from
the high-assurance confirmed-buy path described by 03d3 and 03f.

This is a docs-only contract. This execution unit creates no code, table,
database row, CLI, UI, migration, evidence packet, verifier, or test.
The document metadata fields above are execution-unit metadata, not record
statuses; the only record statuses in this namespace are the four listed in
Section 2.

## 1. Purpose And Trust Boundary

The path records what the user explicitly says happened for personal review.
Its only assurance is:

1. the user supplied the record fields;
2. the local implementation checked required-field, type, time, uniqueness,
   and other logical rules; and
3. when both optional balance fields are supplied, the implementation checked
   the exact decimal equation defined below.

`USER_SELF_ATTESTED` is the source label for every fact entered through this
path. `PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY` is the complete assurance
label. Neither label is a statement about an external platform, a fund
administrator, a broker, a receipt issuer, a cash account, or a completed
order.

This path must never output or imply any of the following:

- `VERIFIED`;
- `authority-verified`;
- independently confirmed execution;
- authoritative cash proof;
- confirmation that an order settled or that a fund platform accepted an
  order; or
- removal or relaxation of any Gate.

The word `CONSISTENCY_CHECKED` means only that local logical checks passed. It
does not mean that the underlying user statement is true.

## 2. Allowed Statuses

Only the following four statuses are allowed in this namespace. A reason code
may explain `REJECTED`, but a reason code is not an additional status.

| Status | Meaning | What it does not mean |
| --- | --- | --- |
| `SELF_ATTESTED` | Required fields were explicitly supplied by the user, and the record was accepted without a supplied balance pair. | It does not prove a transaction, cash movement, receipt, order, or settlement. |
| `CONSISTENCY_CHECKED` | Required fields were explicitly supplied, both balance fields were supplied, and exact decimal arithmetic passed. | It does not verify the user, the platform, the receipt, the trade, or the external balance. |
| `REJECTED` | The request failed a required-field, format, uniqueness, arithmetic, source, namespace, or local-log integrity rule. | It does not create a record and does not create evidence for another path. |
| `ALREADY_RECORDED` | The request is an exact replay of an existing accepted self-attested record under the same namespace and canonical payload. | It does not confirm an external event and does not write a second row. |

No `PENDING`, `VALID`, `CONFIRMED`, `EXECUTED`, `WRITTEN`, `SETTLED`, or other
operational status may be introduced for this path.

## 3. Personal Use Boundary

The path is limited to one named user on local storage for that user's own
personal review. It must not be:

- distributed outside the user's local environment;
- shared as a multi-user log or used as an identity or permission system;
- presented as investment advice, a performance claim, or a recommendation;
- used for automatic ordering, automatic rebalancing, or any production
  action; or
- used as an audit record for another person, a product, or an institution.

The path is descriptive only. It must not drive, alter, or satisfy any of the
following:

- daily recommendation amount or any nonzero recommendation;
- cash-pool or cash-availability Gate;
- candidate eligibility or candidate selection;
- the existing manual-execution permission field (ASCII-escaped label
  `\u5141\u8bb8\u4eba\u5de5\u6267\u884c`) or any equivalent permission;
- `code_ready` or any implementation-readiness flag;
- `nonzero_daily_amount_allowed`; or
- any confirmed-buy write, debit, artifact consumption, or Gate unlock.

The path must not read from, write to, or become an adapter for any of these
existing surfaces:

- legacy CSV files or CSV migration output;
- the old `ledger` or `trades` table;
- dashboard or T-trading flows;
- `--execute` or `record-dca` flows;
- daily recommendation files or recommendation APIs;
- model scores, model amounts, pause outputs, holdings, position snapshots,
  or backtest results; or
- any UI click, checkbox, browser event, caller UUID, or process timestamp as
  an event fact.

A future UI may collect the explicitly entered fields, but a click only submits
user input. It cannot fill a missing event, receipt, balance, amount, or
attestation and cannot serve as proof.

## 4. Future Minimal Record Model

Each future record belongs to the fixed namespace
`USER_SELF_ATTESTED_PERSONAL_LOG`. The namespace is a storage and type boundary,
not a trust claim. The minimal record contains the following fields.

| Field | Required input and semantics |
| --- | --- |
| `event_id` | Required. A non-empty, stable identifier actively supplied by the user for this local event. The system must not generate a replacement UUID, derive the value from a timestamp, or use a caller UUID to create a new event. Event identity is used for local de-duplication only. |
| `fund_code` | Required. The fund code actively supplied by the user. It is a label for the user's log entry only; it is not a candidate, eligibility, or recommendation input. The implementation must not infer it from a filename, model output, position, or prior row. |
| `confirmed_at` | Required. The time actively supplied by the user for the user's asserted manual action. It must use a parseable ISO-8601 form with an explicit timezone offset or `Z`. A missing, malformed, timezone-naive, or otherwise invalid value is rejected. The process time cannot replace it. |
| `actual_cash_flow_c` | Required. The user's explicit actual cash outflow `C` for this log entry, represented as a finite canonical decimal. For this purchase-log path, `C` must be greater than zero. It must not be derived from a recommendation amount, NAV, shares, fee, balance, or old row. |
| `user_receipt_reference` | Optional. An opaque reference actively entered by the user. It may be used only to detect a likely duplicate in this user's namespace. It is not receipt provenance, issuer verification, order confirmation, or settlement evidence. |
| `balance_before` | Optional, but must be supplied together with `balance_after` if either is supplied. It is the user's explicit local value before the asserted cash flow. It is never an authority snapshot or a verified cash balance. |
| `balance_after` | Optional, but must be supplied together with `balance_before` if either is supplied. It is the user's explicit local value after the asserted cash flow. It is never an authority snapshot or a verified cash balance. |
| `user_attestation_statement` | Required. A non-empty statement actively entered by the user that identifies this as the user's own personal attestation. The statement is a claim made by the user and is not a signed confirmation artifact or independent evidence. |

The implementation may derive only local metadata such as a canonical decimal
representation, a status, a duplicate decision, and, if separately enabled,
hash-chain metadata. It must not derive any required event fact.

The minimum model intentionally has no authority issuer, proof, signed
artifact, candidate id, recommendation amount, NAV, shares, fee, cash-pool id,
debit id, or execution-verification field. Adding such fields would require a
separate contract and must not silently connect this namespace to the
confirmed-buy path.

### 4.1 Canonical Field Rules

- All required values must be present in the user submission. Empty strings,
  null values, non-finite numbers, and implicit defaults are rejected where a
  field is required.
- Decimal parsing must be exact and deterministic. No binary floating-point
  tolerance, display rounding, or inferred scale may make a failed equation
  pass.
- `confirmed_at` is an event fact supplied by the user. A generated write
  timestamp may be retained as local audit metadata only; it cannot become
  `confirmed_at` or create a missing event.
- `event_id` and an optional receipt reference are opaque user values. The
  system must not reinterpret them as authority ids, artifact ids, snapshot
  references, or proof ids.
- Field normalization may canonicalize equivalent formatting only after the
  complete field is present. Normalization must never manufacture a missing
  field or change the user's stated amount or time meaning.

### 4.2 Balance Rule

If the user supplies either balance field, the user must supply both. The
future implementation must check the exact equation:

```text
balance_before - C == balance_after
```

The comparison must use exact canonical decimal arithmetic with no tolerance,
rounding, or repair. A missing pair, non-finite value, invalid decimal, or
arithmetic mismatch is `REJECTED` with zero new writes.

If the user supplies neither balance field, the implementation must not
derive, fill, backfill, or guess either field. The record may be
`SELF_ATTESTED`, but it must not become `CONSISTENCY_CHECKED` by using an old
balance, a current balance, a trade row, a CSV value, a holding, or a model
value.

Even when the equation passes, the two balances remain user-attested local
values. The equation proves only arithmetic consistency among the submitted
values.

### 4.3 Forbidden Event Construction

The following values must never be used to auto-create a self-attested event,
to fill a missing field, or to manufacture a successor event:

| Forbidden source | Required interpretation |
| --- | --- |
| Old `after` balance | An old local value is not a new user assertion. It cannot become a new `balance_before` automatically. |
| Historical `trades` or ledger rows | Existing transaction rows are not fresh user input and are not proof of a new event. |
| Legacy or new CSV files | File presence, row contents, or migration output cannot create or complete a record. |
| Holdings, cost, position snapshots, or position history | Position data cannot supply `C`, a balance, an event id, or an attestation. |
| Recommendations, model amounts, scores, pause states, or results | Model output cannot supply a user event or actual cash flow. |
| UI click, checkbox, browser event, or bare timestamp | An interaction or time value cannot stand in for the required user-entered fields. |
| Caller UUID or generated identifier | A caller or system identifier cannot replace an actively supplied `event_id`. |
| Optional receipt reference | It can guard against a likely local duplicate only; it cannot prove that a transaction occurred. |

If the user wants a historical transaction included, the user must re-enter
each record and actively provide every required field and the attestation. A
historical source may not be copied, migrated, or batch-converted into this
namespace.

## 5. Future Status Determination

The future path must determine status from the explicit submission and local
checks only:

1. If required fields, formats, namespace, and duplicate rules pass and no
   balance pair is supplied, the accepted record status is `SELF_ATTESTED`.
2. If required fields and all local checks pass and both balances are supplied
   with exact `balance_before - C == balance_after`, the accepted record status
   is `CONSISTENCY_CHECKED`.
3. If an input is incomplete, malformed, arithmetically inconsistent, derived
   from a forbidden source, duplicated with conflicting content, or fails local
   log-integrity checks, the result is `REJECTED` and the write count is zero.
4. If an existing accepted record has the same namespace and the same
   canonical payload for the same `event_id`, the result is
   `ALREADY_RECORDED` and the write count is zero.

`SELF_ATTESTED` and `CONSISTENCY_CHECKED` are local record outcomes, not
execution outcomes. No status in this section may be passed to a high-assurance
verifier as evidence.

## 6. Future Write Rules

This section is a future implementation contract only. It is not implemented
by 04a.

### 6.1 Explicit User Submission

- A future write must begin with a complete typed submission made explicitly
  by the user through a dedicated self-attested-log interface.
- The path must not be called by the daily strategy, a recommendation
  consumer, a CSV importer, a legacy ledger adapter, a dashboard action, a
  T-trading action, or an `--execute` path.
- No background task, scheduled run, model result, historical scan, or
  migration may generate a submission.
- Validation must happen before any durable row is inserted. A failed request
  must leave the self-attested log unchanged.

### 6.2 Event Idempotency And Conflicts

`event_id` is the primary local idempotency key inside the fixed self-attested
namespace.

- A new event id with a complete valid payload may be appended once.
- An existing event id with an exactly equal canonical payload is an exact
  replay. Return `ALREADY_RECORDED` and perform zero new writes.
- An existing event id with any changed field, changed optional-field
  presence, changed decimal value, changed time, or changed attestation is an
  event conflict. Return `REJECTED` with reason code `EVENT_ID_CONFLICT` and
  perform zero new writes.
- A duplicate event id is therefore never updated, merged, or overwritten.
  The only non-rejected duplicate result is the exact replay described above.

### 6.3 Optional Receipt Reference Guard

If a non-empty `user_receipt_reference` is supplied, the future local log may
enforce uniqueness within the same user and namespace.

- The exact event replay rule is checked first and remains
  `ALREADY_RECORDED`.
- The same reference attached to a different event, or attached to changed
  content, is `REJECTED` with zero writes and a local duplicate reason code.
- An absent reference does not cause a value to be inferred.
- This guard exists only to reduce accidental repeat entry by the same user.
  It cannot produce a proof of a real receipt, a platform order, a settlement,
  or a completed trade.

### 6.4 Atomic Append And No Backfill

- The future storage must use a distinct self-attested table or equivalent
  type with a distinct namespace. It must not insert into or update
  `confirmed_buy_events`, `confirmed_buy_cash_pool_debits`, the old `trades`
  table, or any legacy ledger.
- A successful append writes only the self-attested log record and its local
  metadata. It must not write recommendations, cash debits, positions,
  dashboard state, or Gate state.
- A rejected request writes no event row, no receipt-reference guard row, and
  no hash-chain successor. Partial writes are not allowed.
- There is no migration or historical backfill. Each historical item must be
  re-attested by the user as a new explicit submission if the user wants it in
  this local log.
- An in-place edit or delete is not an accepted correction model. A future
  implementation may define a separate user-attested amendment event only
  after a separate contract review; it must not mutate an accepted row in
  place.

## 7. Optional Append-Only Hash Chain

An implementation may later add an append-only hash chain to detect accidental
local modification. This is optional and is not created by 04a.

If used, the implementation must freeze a canonicalization version and a
domain-separated hash format before implementation. A minimal shape is:

```text
record_hash = SHA256(domain || canonical_record_bytes || previous_record_hash)
```

The first record uses a fixed documented genesis value. The implementation
derives `previous_record_hash` and `record_hash`; the user and caller cannot
choose them as evidence. A broken, missing, reordered, or mismatched chain
causes `REJECTED`, no append, and zero new writes.

A valid chain proves only that the local stored byte sequence is continuous
under the selected hash rules. It cannot prove that the user entered truthful
values, that an order was placed, that cash moved, that a receipt is genuine,
or that an external platform confirmed anything. Hash-chain metadata must not
be accepted by the 03d3/03f path as authority, confirmation, or artifact
evidence.

## 8. Relationship To The High-Assurance Path

The 03d3 verified-snapshot/confirmation-binding design and the 03f offline
evidence-admission design remain the optional future path for a distinct
`VERIFIED` result. That path still requires real, locally verifiable offline
authority, confirmation, and registry evidence. The current implementation
readiness remains `REJECTED` / blocked, with `code_ready=false`,
`nonzero_daily_amount_allowed=false`, and zero real confirmed-buy writes.

04a does not bypass, weaken, implement, or admit any 03d3 or 03f prerequisite.
In particular:

- a self-attested event is not an authority snapshot;
- a self-attested `balance_before` or `balance_after` is not a verified cash
  snapshot or cash-pool debit fact;
- `actual_cash_flow_c` is not a confirmed-buy cash debit;
- `user_receipt_reference` is not a verified receipt reference or a
  confirmation artifact;
- `user_attestation_statement` is not a signed one-time confirmation
  artifact;
- `confirmed_at` is not `cash_confirmed_at`, `cash_as_of`, or an authority
  observation time; and
- `CONSISTENCY_CHECKED` is not a promotion or evidence-admission result.

The two paths must use different types, tables, and namespaces. A future
self-attested implementation must use names that remain visibly separate,
such as `self_attested_personal_log_events`, and must not reuse names or
foreign-key semantics belonging to confirmed-buy events, cash-pool debits, or
artifact consumption.

The high-assurance writer must ignore self-attested rows for candidate
eligibility, cash authority, snapshot consumption, confirmation binding, and
Gate decisions. The self-attested writer must not import or supplement itself
from high-assurance events, debits, artifacts, or registry results. Equal event
ids, receipt strings, amounts, balances, or timestamps do not create an
equivalence between the paths.

Only a separately authorized future high-assurance submission with its own
real evidence may enter the 03d3/03f path. There is no automatic promotion,
conversion, cross-path lookup, or cross-path evidence completion.

## 9. Future Minimum Test Matrix

The following are future implementation requirements. This execution unit
creates no tests and runs no tests.

| ID | Fixture | Required result |
| --- | --- | --- |
| SAL-01 | Complete explicit user record with no balance pair. | `SELF_ATTESTED`; exactly one self-attested row; no other table or Gate change. |
| SAL-02 | Complete explicit user record with both balances and exact `balance_before - C == balance_after`. | `CONSISTENCY_CHECKED`; exactly one self-attested row; no external-verification claim. |
| SAL-03 | Exact replay of an accepted event with the same canonical payload. | `ALREADY_RECORDED`; zero new rows and no update. |
| SAL-04 | Existing `event_id` with changed amount, time, fund code, attestation, or optional-field content. | `REJECTED` with event-conflict reason; zero writes. |
| SAL-05 | Balance pair is present but the exact decimal equation fails. | `REJECTED`; zero writes and no inferred repair. |
| SAL-06 | Any required field is missing, empty, non-finite, or supplied only by a default. | `REJECTED`; zero writes. |
| SAL-07 | `confirmed_at` is missing, malformed, timezone-naive, or otherwise outside the accepted time format. | `REJECTED`; zero writes and no process-time substitution. |
| SAL-08 | A non-empty manual receipt reference is already attached to another local event. | `REJECTED`; zero writes; the reference is not treated as proof. |
| SAL-09 | An importer or caller tries to forge a successor using an old after-balance, trade row, CSV row, holding, recommendation, timestamp, or caller UUID. | `REJECTED`; zero writes; no successor event is constructed. |
| SAL-10 | An optional append-only hash chain is missing a link, has changed bytes, has been reordered, or has a mismatched hash. | `REJECTED`; zero append and no chain repair from caller data. |

The matrix must also prove that accepted self-attested rows cannot alter the
daily amount, cash Gate, candidate eligibility, the existing manual-execution
permission field (ASCII-escaped label
`\u5141\u8bb8\u4eba\u5de5\u6267\u884c`), code-readiness flags, nonzero permission,
confirmed-buy tables, or existing legacy surfaces.

## 10. Implementation Preconditions And Non-Authorization

Before any future implementation is considered, a separately authorized unit
must provide all of the following:

1. A dedicated self-attested type, table, namespace, and local-user ownership
   boundary with no foreign-key or adapter path to confirmed-buy data.
2. A dedicated explicit-input interface that rejects system-generated events,
   automatic imports, incomplete fields, invalid time values, conflicting ids,
   and forbidden historical derivations before durable writes.
3. Deterministic exact-decimal and timezone-aware time parsing, with no
   fallback values for missing event facts.
4. Atomic append behavior with event-id uniqueness, optional receipt-reference
   duplicate protection, and zero-write rejection behavior.
5. An explicit decision on whether to use an append-only hash chain, including
   frozen canonicalization and negative integrity tests if it is enabled.
6. The complete future test matrix in Section 9, including isolation tests and
   no-read/no-write assertions for legacy, recommendation, dashboard, and
   confirmed-buy surfaces.
7. A separate review of any proposed interaction with the frozen 02d contract;
   this 04a document cannot change that contract or its kill switch.

None of these preconditions is implemented or authorized by this document.
No future implementation may report `code_ready=true`, allow a nonzero daily
amount, unlock a Gate, or write a confirmed-buy event merely because a
self-attested record exists.

## 11. Current Execution-Unit Boundary

The only permitted artifact for this execution unit is this Markdown file:
`docs/personal_daily_strategy_self_attested_personal_log_contract_04a.md`.

The current high-assurance confirmed-buy mainline remains `REJECTED` / blocked
because the required real evidence packet and future implementation are absent.
This personal-log design is not a substitute for 03d3 or 03f. Current states
remain:

```text
code_ready=false
nonzero_daily_amount_allowed=false
real_confirmed_buy_writes=0
```

No strategy, backtest, database, migration, Gate, evidence collection,
network, data write, results write, test creation, commit, or push is part of
this execution unit.
