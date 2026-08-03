# Personal Daily Strategy Stage 3 Confirmed-Buy Write Path Design 03d1

- `execution_unit`: `personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d1`
- `status`: `DESIGN_FINALIZED_PENDING_INDEPENDENT_REVIEW`
- `accepted`: `false`
- `scope`: future explicit human-confirmed buy persistence only
- `current_runtime_authorization`: `none`
- `current_code_ready`: `false`
- `current_nonzero_daily_amount_allowed`: `false`

## 1. Purpose And Non-Authorization

This document defines the smallest future implementation boundary for recording a
buy that a user has explicitly confirmed as manually placed. It is a design only.
It does not modify the frozen contract, Gate, runtime code, database, wrappers,
dashboard, or `project_memory`, and does not authorize a buy, a nonzero
recommendation, a deployment, or a Gate unlock.

The source semantics are the frozen [02d contract](personal_daily_strategy_contract_frozen_candidate_02d.md), the [03a implementation/test design](personal_daily_strategy_stage3_implementation_test_design_03a.md), and the existing pure boundary in
`strategies/personal_daily_contract.py`:

```text
ledger_write_allowed =
    eligible
    and confirmation_status == "已确认"
    and confirmed_amount is finite and positive
    and confirmed_at exists and is timezone-aware
    and user_declared_manual_order_success is true
```

In the current state, a real candidate cannot satisfy this formula: `code_ready`
is false and `nonzero_daily_amount_allowed` is false. A future writer must call
`evaluate_ledger_write_allowed()` and reject every current real request before
opening a ledger-write transaction.

## 2. Non-Negotiable Boundary

The future implementation creates one new, explicit service entry. It must not
reuse, re-enable, wrap, or emulate any legacy write path.

```text
explicit user "已买入" action
  -> resolve contract-owned candidate snapshot by candidate_id_or_checksum
  -> evaluate_ledger_write_allowed(candidate, event)
  -> validate actual execution facts
  -> persist_confirmed_buy(...), or return a zero-write rejection
```

The following are prohibited inputs or authorization sources:

- `recommendation_amount`, `diagnostic_model_amount`, `model_amount`, score,
  pause amount, wrapper amount, configuration budget, or any model result.
- `*_today_buy_amount.csv`, `latest_recommendation.csv`, any legacy CSV, or a
  result-file fallback.
- An old `trades` row, a ledger CSV, position history, position snapshot, or an
  inferred cash balance.
- A missing fee represented as `0`, a default `fee_rate`, an amount computed
  from NAV, or shares computed from amount/NAV.
- `acc_nav_research_only` (or a renamed/implicit adjusted NAV) as execution NAV.

Only `ConfirmedBuyEvent.confirmed_amount` supplies `trades.amount`. Candidate
amounts can be inspected only by the existing candidate-schema gate and retained
in the immutable audit snapshot; they must never be copied, capped, rounded,
substituted, or used as a fallback for the recorded amount. It is valid for an
otherwise valid test event's confirmed amount to differ from its recommendation
amount.

`record_dca_from_csv()` remains a permanent fail-closed legacy rejection. The
future entry must not add a `record-dca` alias, alter the existing
`position_tracker.py --execute` T-trading path, change dashboard
`/api/accept`/`api_accept_daily`, or turn an existing dashboard action into this
confirmation flow. A separately authorized human-confirmation surface may call
the new service; it must have a distinct name and route/CLI contract.

## 3. Future Interface

The public confirmation surface submits only an event and actual execution facts.
It must not accept a serialized `DailyRecommendationRow` from a browser, CSV, or
command line. The service obtains the matching immutable contract-owned candidate
snapshot from a scoped candidate registry/repository using the event reference.
A missing, expired, non-contract, or mismatched snapshot is a zero-write
rejection.

```python
def persist_confirmed_buy(
    event: ConfirmedBuyEvent,
    execution: ConfirmedBuyExecution,
    *,
    candidate_repository: ContractCandidateRepository,
    connection_factory: Callable[[], sqlite3.Connection],
) -> ConfirmedBuyPersistResult:
    ...
```

`ConfirmedBuyEvent` keeps exactly the contract field names already implemented:

| Field | Required future validation |
| --- | --- |
| `event_id` | Non-empty explicit opaque id. Never synthesize it from date, amount, CSV, or ledger data. |
| `fund_code` | Exactly `012922` or `021842`, and equal to the resolved candidate. |
| `decision_date` | Valid date equal to the candidate date. |
| `confirmation_status` | Exactly `已确认`. |
| `confirmed_amount` | User-entered finite decimal greater than zero; the sole recorded buy amount. |
| `confirmed_at` | Parseable timezone-aware user confirmation time; never use process time or CSV date as a default. |
| `user_declared_manual_order_success` | Literal boolean `true`, from the explicit successful-order action. |
| `channel` | Non-empty exact candidate channel. |
| `nav_basis` | Exact candidate execution basis and never `acc_nav_research_only`. |
| `candidate_id_or_checksum` | Non-empty exact reference to the resolved immutable candidate. |
| `evidence_reference` | Non-empty exact candidate evidence reference. |

The future writer additionally requires `ConfirmedBuyExecution`; these are
actual post-order facts, not values inferred from a recommendation:

| Field | Required future validation |
| --- | --- |
| `trade_date` | Explicit actual trade/confirmation calendar date in `YYYY-MM-DD` form. It must be a valid date and cannot be substituted from `decision_date`; a date is not a datetime and has no timezone or "naive" state. |
| `execution_nav` | Explicit finite positive decimal. Its receipt evidence must identify the sole `event.nav_basis`; research-only NAV is forbidden. |
| `execution_shares` | Explicit finite positive decimal, exactly bound to the receipt/evidence. The writer never derives or defaults it from amount, NAV, or any calculator. |
| `receipt_principal_amount` | Explicit finite positive receipt amount for the subscribed principal. It must exactly equal canonical `event.confirmed_amount`; a gross total minus a fee is not an acceptable substitute unless the receipt explicitly identifies the principal. |
| `confirmed_fee` | Explicit finite nonnegative separately cash-debited purchase fee. Zero is valid only when receipt/evidence explicitly says zero and the candidate has `fee_known=true`; it is never a default and never represents a NAV-embedded expense. |
| `confirmed_fee_rate` | Explicit finite nonnegative cash-fee rate, with receipt/evidence binding and the same zero rule as the fee. The writer does not compute a fee from this rate. |
| `actual_cash_outflow` | Explicit finite positive cash debit shown by the receipt. It must satisfy the semantic projection in section 3.2; it is not derived from candidate values. |
| `fee_cash_semantics` | Exact evidenced cash-semantics enum from the candidate: `additional_cash_outflow`, `included_in_buy_amount`, `included_in_nav`, `none`, or `no_fee`. Unknown, mismatched, or potentially double-counted values reject. |
| `cash_pool_debit` | A structured, user-confirmed cash-pool debit: non-empty cash-pool snapshot/reference and authority, timezone-aware `as_of` and confirmation times, and explicit finite `available_before` and `available_after`. It must bind the actual receipt cash debit to the funds pool as specified in section 4. |
| `receipt_reference` | Non-empty opaque receipt/order confirmation reference, retained for audit without copying receipt contents. |
| `receipt_observed_at` | Parseable timezone-aware time at which the receipt facts were observed. |

All monetary values are parsed as `Decimal` before validation. The canonical
decimal strings are retained in the audit table. The compatibility `trades`
projection is populated from those validated values only; the writer must not
call the current `record_trade()` or `insert_trade()` helpers because they have
no event id, own their transaction, and expose default-fee/natural-key behavior
that is unsuitable for this entry.

### 3.1 Single execution NAV authority

`ConfirmedBuyEvent.nav_basis` is the sole execution NAV-basis authority. It
must equal the resolved candidate's execution `nav_basis` and must not be
`acc_nav_research_only`. `execution_nav` is accepted only when the receipt
evidence identifies that same basis. There is no
second execution NAV-basis input, no independent execution-basis default, and
no second audit or request-hash authority. A submitted extra execution-basis
field is an unknown-field rejection even when its text happens to match.

The event journal persists exactly one `nav_basis` value. `request_sha256`
includes the canonical event `nav_basis` and the receipt/evidence binding for
`execution_nav`; it does not create an unbound duplicate basis field. Thus the
validation chain is exactly:

```text
candidate.nav_basis == event.nav_basis == receipt-evidenced basis for execution_nav
```

### 3.2 Cash, fee, and compatible-ledger projection

For every accepted event, define the following canonical receipt facts:

```text
P = event.confirmed_amount = execution.receipt_principal_amount
F = execution.confirmed_fee               # separately cash-debited purchase fee
C = execution.actual_cash_outflow          # actual receipt cash debit
T_amount = trades.amount
T_fee = trades.fee
```

The only compatible projection is `T_amount = P`, `T_fee = F`, and `C = P + F`.
This follows the current `calc_position` buy rule, which adds `amount + fee` to
cost. `confirmed_fee_rate` is copied to `trades.fee_rate` only after its
receipt/evidence validation; it is never used to calculate `F`. A receipt
component that is not represented by `P` or a separately cash-debited `F` is
not silently folded into either value and causes rejection.

| `fee_cash_semantics` | Receipt facts required before projection | Required values and `trades` projection |
| --- | --- | --- |
| `additional_cash_outflow` | Receipt explicitly identifies subscribed principal `P`, a separately charged cash fee `F`, and total cash debit `C`. | `C = P + F`; write `trades.amount=P`, `trades.fee=F`. |
| `included_in_buy_amount` | Even if the channel displays one all-in order amount, the receipt/evidence must explicitly identify both net subscribed principal `P` and cash fee `F`, plus total debit `C`. A gross total alone is insufficient. | `C = P + F`; write `trades.amount=P`, `trades.fee=F`. Writing the gross total to `amount` as well as `F` is prohibited. |
| `included_in_nav` | Receipt/evidence explicitly says the relevant expense is reflected in NAV and shows no separately debited purchase fee; it must show cash debit `C` and subscribed principal `P`. | `F = 0`, `C = P`; write `trades.amount=P`, `trades.fee=0`. A disclosed NAV-embedded expense is not a cash fee and must not be copied into `trades.fee`. |
| `none` | Receipt/evidence explicitly establishes that this order has no cash subscription fee and identifies `P` and `C`. | `F = 0`, `C = P`; write `trades.amount=P`, `trades.fee=0`. |
| `no_fee` | Receipt/evidence explicitly establishes a zero/waived cash subscription fee and identifies `P` and `C`. | `F = 0`, `C = P`; write `trades.amount=P`, `trades.fee=0`. |

The semantic labels may differ in their channel meaning, but each row has one
deterministic projection. If a receipt provides only a total debit, only a rate,
or an amount from which `P` or `F` would need to be guessed or algebraically
derived, the request is `REJECTED`. The writer validates the stated equalities;
it does not manufacture a split, a fee, a fee rate, or a cash amount.

## 4. Candidate And Gate Handling

The candidate repository returns only a typed, immutable
`DailyRecommendationRow` produced by the contract recompute path. The writer
must reject when any of these are true:

- Candidate lookup fails, candidate id/hash differs, or candidate is not from
  the contract-owned registry.
- `evaluate_ledger_write_allowed(candidate, event).allowed` is false.
- The candidate is not an executable row: `eligible` is not literal true,
  `allowed_manual_execution` is not `是`, its recommendation amount is not a
  finite positive number, or `nonzero_daily_amount_allowed` is not literal true.
- The candidate has a research-only NAV basis, `event.nav_basis` does not
  exactly equal the candidate's basis, the receipt evidence does not bind
  `execution_nav` to that same basis, its channel/evidence reference is
  inconsistent, it lacks contract identity, or it has no immutable snapshot
  hash.
- Any execution fact is absent, malformed, non-finite, evidence-inconsistent,
  or fails the explicit fee/NAV/shares/cash-projection rules above.
- The submitted cash-pool debit lacks a trusted user-confirmed cash snapshot,
  authority, timezone-aware as-of/confirmation times, or exact reconciliation
  of `available_before - actual_cash_outflow = available_after`; or the before
  balance is smaller than the actual cash outflow.

The candidate's recommendation amount is a precondition required by the current
pure checker, not a financial input to the write. `P` may differ from the
candidate recommendation amount only because it is an explicit,
receipt-bound user confirmation. The immutable candidate's recommendation,
`candidate_cash_flow`, and `known_cash_fee` are never rewritten to make the
difference disappear.

For every accepted event, the writer atomically records one user-confirmed
cash-pool debit with the actual `C`, `P`, `F`, semantic label, receipt
reference, trusted cash snapshot/reference, authority, as-of/confirmation
times, and both balances. This is the only treatment of a difference between
`confirmed_amount` and the candidate amount: the actual cash outflow is
explicitly charged to the user-confirmed funds-pool record, rather than being
silently left in, added to, or subtracted from an inferred balance. If that
record is unavailable or does not reconcile exactly, the difference is
`REJECTED`; a trade/event row alone must never be persisted.

The compatible ledger projection is exactly `trades.amount=P`,
`trades.fee=F`, `trades.fee_rate=confirmed_fee_rate`,
`trades.nav=execution_nav`, and `trades.shares=execution_shares`. The cash-pool
debit is `C=P+F`; no all-in amount is double-written into `amount` and `fee`.

## 5. Database Schema And Migration

### 5.1 New audit/event and cash-pool journals

The minimum future schema has two write-once journals: an event journal and its
one-to-one user-confirmed cash-pool debit. They store the confirmation, the
immutable candidate binding, and the actual cash movement without overloading
legacy ledger readers. The shown SQL is a schema design, not a command to run in
this execution unit.

```sql
CREATE TABLE confirmed_buy_events (
    event_id TEXT PRIMARY KEY,
    request_sha256 TEXT NOT NULL,
    ledger_trade_id INTEGER NOT NULL UNIQUE,
    fund_code TEXT NOT NULL CHECK (fund_code IN ('012922', '021842')),
    decision_date TEXT NOT NULL,
    confirmation_status TEXT NOT NULL CHECK (confirmation_status = '已确认'),
    confirmed_amount_decimal TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    user_declared_manual_order_success INTEGER NOT NULL
        CHECK (user_declared_manual_order_success = 1),
    channel TEXT NOT NULL,
    nav_basis TEXT NOT NULL CHECK (nav_basis <> 'acc_nav_research_only'),
    candidate_id_or_checksum TEXT NOT NULL,
    candidate_snapshot_sha256 TEXT NOT NULL,
    candidate_snapshot_json TEXT NOT NULL,
    evidence_reference TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    execution_nav_decimal TEXT NOT NULL,
    execution_shares_decimal TEXT NOT NULL,
    receipt_principal_amount_decimal TEXT NOT NULL,
    confirmed_fee_decimal TEXT NOT NULL,
    confirmed_fee_rate_decimal TEXT NOT NULL,
    actual_cash_outflow_decimal TEXT NOT NULL,
    fee_cash_semantics TEXT NOT NULL CHECK (fee_cash_semantics IN (
        'additional_cash_outflow', 'included_in_buy_amount', 'included_in_nav',
        'none', 'no_fee'
    )),
    receipt_reference TEXT NOT NULL,
    receipt_observed_at TEXT NOT NULL,
    contract_id TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    contract_sha256 TEXT NOT NULL,
    persisted_at TEXT NOT NULL,
    writer_version TEXT NOT NULL,
    FOREIGN KEY (ledger_trade_id) REFERENCES trades(id)
);

CREATE INDEX idx_confirmed_buy_events_fund_date
    ON confirmed_buy_events(fund_code, decision_date);

CREATE TABLE confirmed_buy_cash_pool_debits (
    event_id TEXT PRIMARY KEY,
    ledger_trade_id INTEGER NOT NULL UNIQUE,
    cash_pool_snapshot_reference TEXT NOT NULL,
    cash_authority TEXT NOT NULL,
    cash_as_of TEXT NOT NULL,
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
    FOREIGN KEY (event_id) REFERENCES confirmed_buy_events(event_id),
    FOREIGN KEY (ledger_trade_id) REFERENCES trades(id)
);

CREATE INDEX idx_confirmed_buy_cash_pool_debits_snapshot
    ON confirmed_buy_cash_pool_debits(cash_pool_snapshot_reference);
```

`candidate_snapshot_json` is a canonical, immutable audit copy of the resolved
typed candidate, and `candidate_snapshot_sha256` is the digest of that exact
copy. `nav_basis` is the only persisted execution NAV-basis column. The
`request_sha256` digest covers every submitted event field, every execution
field, and every nested `cash_pool_debit` field, including the event's
`nav_basis`, candidate/evidence references, receipt binding, `P`, `F`, and `C`.
It deliberately excludes the resolved snapshot digest so an exact replay can be
recognized after the original candidate has expired or is no longer current.
Canonicalization must sort keys, use canonical decimal strings, serialize all
datetime values as timezone-aware ISO 8601 values, and serialize `trade_date` as
the validated date string. Hashes do not make an untrusted candidate trusted;
the registry resolution rule in section 4 does.

### 5.2 Required `trades` migration

The current `trades` DDL has `UNIQUE(fund_code, trade_date, action, amount)`.
That is not valid idempotency for explicit confirmation events: two different
manual purchases can legitimately have the same fund, date, action, and amount.
The event id, not a financial coincidence, must be the uniqueness key.

SQLite cannot remove that table constraint with `ALTER TABLE`. A future migration
must therefore, in one tested schema transaction:

1. Create `trades_v2` with the existing columns and ids, but without the old
   natural unique constraint; preserve existing `id`, `created_at`, and all
   historical row values exactly.
2. Copy every existing `trades` row byte-for-value at the application value
   level, verify source and target count plus stable ordered row comparison,
   replace `trades`, and recreate `idx_trades_fund_date`.
3. Create `confirmed_buy_events` and `confirmed_buy_cash_pool_debits`, enable
   `PRAGMA foreign_keys=ON` for every future writer connection, and run
   foreign-key/integrity checks before commit.
4. Do not insert event rows, populate event ids, populate confirmation fields,
   or change notes for historical rows. A legacy trade remains legacy because it
   has no related event or cash-pool debit row.

No new default values are added for fee, confirmation time, channel, NAV basis,
event id, evidence, receipt principal, actual cash outflow, or cash-pool
balances. The existing `trades` columns remain the compatible
position-calculation projection. The event and cash-pool journals are the
authoritative audit record for explicit confirmations and their actual cash
effects.

## 6. Atomic Persist And Duplicate Semantics

The writer uses one SQLite connection with foreign keys enabled and a single
`BEGIN IMMEDIATE` transaction. It must never compose this transaction out of the
current helpers, since those helpers open and close independent connections.

```text
parse event/execution and calculate request_sha256 without I/O
if parsing fails: return REJECTED with reasons; write none of the three tables

BEGIN IMMEDIATE
  select confirmed_buy_events by exact event_id
  if found and request_sha256 is identical:
      COMMIT; return ALREADY_PERSISTED(existing ledger_trade_id), no new rows
  if found and request_sha256 differs:
      ROLLBACK; return EVENT_ID_CONFLICT, no new rows

  resolve trusted immutable candidate; evaluate pure write gate
  validate receipt-bound NAV/shares, P/F/C projection, and cash-pool debit
  if validation fails: ROLLBACK; return REJECTED with reasons, no rows
  insert one trades row using only explicit P/F/NAV/shares values
  insert one confirmed_buy_events row pointing at that trades.id
  insert one confirmed_buy_cash_pool_debits row for that event/trade and C
COMMIT
return PERSISTED(ledger_trade_id)
```

An exception, foreign-key failure, unexpected uniqueness failure, or failure of
any insert rolls back the complete transaction. It returns `WRITE_FAILED` with
no durable trade, event, or cash-pool debit. Rejected and conflict requests are
not stored as a substitute ledger/audit event, because every malformed or forged
confirmation fixture must demonstrate zero database writes.

| Result | Meaning | Durable row change |
| --- | --- | --- |
| `PERSISTED` | New valid event committed. | Exactly one `trades` row, one event row, and one matching cash-pool debit row. |
| `ALREADY_PERSISTED` | Same `event_id` and exact canonical request hash replayed. | None; return original `ledger_trade_id`. |
| `EVENT_ID_CONFLICT` | Same event id with any altered field/hash. | None. |
| `REJECTED` | Gate, binding, schema, execution-fact, or source rule failed. | None. |
| `WRITE_FAILED` | Transactional persistence failed and rolled back. | None. |

An exact replay remains `ALREADY_PERSISTED` even if a later recompute becomes
blocked; it reports the earlier immutable committed event and never creates a
second trade or cash-pool debit. An altered duplicate must not be silently
treated as a replay.

## 7. Required Fixture Test Matrix

All future tests use `tmp_path` and a temporary SQLite database. They must not
run wrappers, `daily_strategy`, pipeline, backtests, network clients, or write
under repository `data/` or `results/`. Each rejection asserts
`COUNT(trades) == 0`, `COUNT(confirmed_buy_events) == 0`, and
`COUNT(confirmed_buy_cash_pool_debits) == 0` from an empty temporary database,
plus the specified result/reason. Only the explicitly named valid fixtures are
allowed to create rows.

### 7.1 Baseline and current-state fail closed

| ID | Fixture | Expected result |
| --- | --- | --- |
| B-01 | Actual current runtime snapshot: `code_ready=false`, `nonzero_daily_amount_allowed=false`, otherwise well-formed event. | `REJECTED`; all three counts zero. |
| B-02 | Test-only fully executable typed candidate, all event/execution fields valid, fund `012922`. | `PERSISTED`; one trade, one event, and one cash-pool debit. |
| B-03 | Same as B-02 for `021842`. | `PERSISTED` in an isolated DB with one row in each of the three tables and correct fund binding. |
| B-04 | Candidate `eligible=false`. | `REJECTED`; all three counts zero. |
| B-05 | Candidate recommendation amount zero/non-finite, manual execution not `是`, or nonzero switch false. | `REJECTED`; all three counts zero for each mutation. |

The executable candidates in B-02/B-03 are fixture-only inputs. They do not
change current runtime state and cannot be generated from a real current
recompute.

### 7.2 Every `ConfirmedBuyEvent` field

For every row below, start with B-02 and mutate one field at a time. Each case
must return `REJECTED` and leave all three table counts at zero unless the
duplicate semantics explicitly say otherwise.

| Field | Missing/forged fixture values |
| --- | --- |
| `event_id` | `None`, empty, whitespace, non-string, generated from legacy CSV/date/amount, or a duplicate id with changed request content. The changed duplicate is `EVENT_ID_CONFLICT` with no new rows. |
| `fund_code` | Missing, empty, `017641`, any other code, or the other allowed fund while candidate is unchanged. |
| `decision_date` | Missing, unparsable, or any date different from the candidate. |
| `confirmation_status` | Missing, `未确认`, `拒绝`, `过期`, unknown text, boolean, or numeric value. |
| `confirmed_amount` | Missing, empty, zero, negative, `NaN`, positive/negative infinity, non-numeric text, or model/recommendation/CSV-sourced substitution. |
| `confirmed_at` | Missing, invalid, date-only, naive datetime, process-time default, or CSV-date substitution. |
| `user_declared_manual_order_success` | Missing, false, `1`, `"true"`, or any non-literal-boolean true value. |
| `channel` | Missing, empty, whitespace, or a different candidate channel. |
| `nav_basis` | Missing, empty, `acc_nav_research_only`, `adjusted_nav`, or a different candidate basis. |
| `candidate_id_or_checksum` | Missing, empty, different value, or a reference absent from the contract-owned registry. |
| `evidence_reference` | Missing, empty, different value, or an unbound receipt/model reference. |

### 7.3 Actual execution, source boundary, and cash-pool fixtures

| ID | Fixture mutation | Expected result |
| --- | --- | --- |
| X-01 | `trade_date` is missing, not `YYYY-MM-DD`, or not a real calendar date. A valid date-only value is otherwise accepted. | Invalid values are `REJECTED`; no timezone/"naive" condition is applied to a valid date. |
| X-02 | `receipt_observed_at` is missing, invalid, date-only, or a timezone-less datetime. | `REJECTED`; all three counts zero. |
| X-03 | `execution_nav` is missing, zero, negative, non-finite, research-only, or its receipt-evidenced basis differs from `event.nav_basis` or the candidate basis. | `REJECTED`; all three counts zero. |
| X-04 | Submission contains an additional execution-NAV-basis field, even one textually equal to `event.nav_basis`. | `REJECTED`; the event basis is the only authority. |
| X-05 | `execution_shares` is missing, zero, negative, non-finite, or is not exactly bound to receipt/evidence. | `REJECTED`; all three counts zero. |
| X-06 | Explicit receipt-bound `execution_shares` happens numerically to equal `P / execution_nav`. | `PERSISTED`; numerical equality alone is never a provenance failure. |
| X-07 | A spy raises if the writer calls `calc_position`, a share calculator, a default-value provider, or a division-based share fallback. Provide an explicit, receipt-bound share value. | Valid fixture still `PERSISTED`; no calculation/default dependency is called. |
| X-08 | `receipt_principal_amount`, `confirmed_fee`, `confirmed_fee_rate`, or `actual_cash_outflow` is absent, non-finite, negative where prohibited, defaulted, or fails the section 3.2 equalities. | `REJECTED`; all three counts zero. |
| X-09 | `fee_cash_semantics` is unknown, mismatched to the candidate, potentially double-counted, or has a zero fee without explicit receipt/evidence. | `REJECTED`; all three counts zero. |
| X-10 | `receipt_reference` is blank or conflicts with event evidence binding. | `REJECTED`; all three counts zero. |
| X-11 | Candidate amount is `18`; receipt binds `P=17`, `F=0.17`, `C=17.17`; the user-confirmed cash-pool debit binds the same `C`, `before=100`, and `after=82.83`. | `PERSISTED`; `trades.amount=17`, `trades.fee=0.17`, event `actual_cash_outflow=17.17`, and one reconciled cash-pool debit are stored. The immutable candidate remains `18`. |
| X-12 | Candidate/confirmed amount differs but the cash-pool debit is missing, has a different `C`, fails `before-C=after`, or has insufficient `before`. | `REJECTED`; all three counts zero; no unexplained balance behavior. |
| X-13 | Spy/stub raises if writer reads a legacy CSV, old ledger, position snapshot, recommendation/model amount, or default fee. | Valid fixture still persists using only typed event/execution/candidate/cash-pool facts; no forbidden reader is called. |
| X-14 | `acc_nav_research_only` is supplied as `event.nav_basis`, an execution NAV, or receipt evidence. | `REJECTED`; all three counts zero. |

### 7.4 Fee-semantics projection fixtures

Each fixture supplies receipt-bound `P`, `F`, `C`, and a cash-pool debit whose
before/after values reconcile. The listed `trades` values are assertions on the
writer's projection, not extra caller inputs.

| ID | Exact fee fixture | Required persisted projection |
| --- | --- | --- |
| F-01 | `additional_cash_outflow`; receipt explicitly shows `P=100`, separately charged `F=1`, `C=101`, and a receipt-bound 1% cash-fee rate. | `confirmed_amount=100`; `trades.amount=100`, `trades.fee=1`, `trades.fee_rate=0.01`; cash-pool debit is `101`. |
| F-02 | `included_in_buy_amount`; receipt displays all-in `101` and also explicitly identifies net principal `P=100`, fee `F=1`, and `C=101`. | `confirmed_amount=100`; `trades.amount=100`, `trades.fee=1`; cash-pool debit is `101`, never `102`. |
| F-03 | `included_in_nav`; evidence states the expense is NAV-included and receipt explicitly shows `P=100`, no cash fee `F=0`, and `C=100`. | `confirmed_amount=100`; `trades.amount=100`, `trades.fee=0`, `trades.fee_rate=0`; cash-pool debit is `100`. |
| F-04 | `none`; receipt/evidence explicitly establishes no cash subscription fee with `P=100`, `F=0`, and `C=100`. | `confirmed_amount=100`; `trades.amount=100`, `trades.fee=0`, `trades.fee_rate=0`; cash-pool debit is `100`. |
| F-05 | `no_fee`; receipt/evidence explicitly establishes a zero/waived fee with `P=100`, `F=0`, and `C=100`. | `confirmed_amount=100`; `trades.amount=100`, `trades.fee=0`, `trades.fee_rate=0`; cash-pool debit is `100`. |
| F-06 | `included_in_buy_amount` receipt shows only gross `C=101` and/or a rate but does not explicitly identify both `P` and `F`. | `REJECTED`; no inference by subtraction and all three counts remain zero. |
| F-07 | Execute F-02 and inspect the persisted compatibility row. | It must be exactly `trades.amount=100`, `trades.fee=1`; any all-in `amount=101` plus `fee=1` is a failing fixture and cannot be accepted. |

### 7.5 Idempotency, atomicity, and migration fixtures

| ID | Fixture/action | Expected result |
| --- | --- | --- |
| I-01 | Submit B-02 twice with byte-for-byte canonical-equivalent inputs. | First `PERSISTED`; second `ALREADY_PERSISTED`; one trade, one event, and one cash-pool debit total, with the same trade id. |
| I-02 | Submit an existing event id with one changed confirmation, execution, cash-pool, or candidate-binding field. | `EVENT_ID_CONFLICT`; no additional rows and original rows unchanged. |
| I-03 | Simulate concurrent same-id writes against the temporary DB. | At most one commit; other result is `ALREADY_PERSISTED`, never duplicate trades, events, or cash-pool debits. |
| I-04 | Make the event or cash-pool-debit insert fail after a successful tentative trade insert. | `WRITE_FAILED`; transaction rollback leaves all three counts zero. |
| I-05 | Make the trade insert fail before later inserts. | `WRITE_FAILED`; all three counts zero. |
| I-06 | Seed two distinct valid event ids with same fund/date/action/amount. | Both persist with two matching sets of rows; proves removal of the legacy natural uniqueness constraint. |
| I-07 | Seed legacy `trades` rows, execute migration, do not submit an event. | Rows identical before/after; both new journals empty; no historical row becomes confirmed or gains a cash-pool debit. |
| I-08 | Try to attach, backfill, update, or infer confirmation/cash-pool entries for a seeded legacy row. | Migration/writer refuses; no journal row and no historical-row mutation. |
| I-09 | Seed old CSV and historical DB rows but submit no new confirmation event. | `REJECTED`; no new rows in any table. |

### 7.6 Existing-boundary regression fixtures

| ID | Check | Expected result |
| --- | --- | --- |
| R-01 | Static source/CLI test for `record_dca_from_csv` and all valid `record-dca` forms. | Existing fail-closed behavior remains; no writer call. |
| R-02 | Static source test for wrappers. | They still contain no `record-dca` or automatic confirmation call. |
| R-03 | Invoke existing `position_tracker --execute` fixture path. | Its T-trading behavior is unchanged and does not invoke `persist_confirmed_buy`. |
| R-04 | Invoke dashboard `api_accept_daily` fixture path. | Existing T-trading behavior is unchanged and does not invoke the new writer or consume a daily recommendation. |
| R-05 | Recompute/diagnostic fixture with valid-looking candidate and no explicit event. | No ledger, event, or cash-pool-journal writes. |

## 8. Future Implementation Constraints

The future implementation may add the dedicated service, candidate registry,
migration, and focused tests only after separate authorization. It must not:

- Change the frozen 02d contract, its Gate values, or `project_memory`.
- Treat an implementation test fixture as current `code_ready` evidence.
- Re-enable nonzero amounts while the current kill switch is false.
- Backfill historical data or infer confirmations from existing rows.
- Add automatic writes to recompute, wrapper, pipeline, `--execute`, or the
  dashboard's existing accept path.

The only future behavioral expansion described here is a new explicit human
confirmation entry that fails closed before all required fields and evidence are
present. Until independent authorization, there is no callable implementation
and every real write remains rejected.

## 9. Design Self-Check

- The interface reuses the exact `ConfirmedBuyEvent` field names and the existing
  `evaluate_ledger_write_allowed()` boundary.
- `event.nav_basis` is the sole execution basis in the interface, audit journal,
  request hash, validation chain, and fixtures; research-only NAV and a second
  basis authority are rejected.
- In accordance with frozen-contract section 3.5, `confirmed_amount` is the
  receipt-confirmed subscribed principal and is distinct from actual cash
  outflow. The five evidenced fee semantics each project exactly to
  `trades.amount`, `trades.fee`, and a cash-pool debit without double-counting.
- In accordance with frozen-contract section 6.3, the existing pure write gate
  remains the authorization boundary; the new receipt, projection, and
  cash-pool checks are additional fail-closed execution facts, not a substitute
  authorization or a new Gate value.
- The schema gives `event_id` durable idempotency, preserves the single NAV
  basis and all receipt/cash facts, and explicitly prevents the old natural
  unique key from deduplicating distinct confirmations.
- The fixture matrix requires zero durable writes in all three tables for every
  malformed/forged confirmation field, verifies explicit receipt-bound shares
  without calculation/default dependencies, and isolates valid writes to a
  temporary database.
- A candidate/confirmed amount difference is either atomically reconciled by an
  explicit user-confirmed cash-pool debit or rejected; it cannot leave an
  implicit balance adjustment.
- `trade_date` is only a valid calendar date, while `confirmed_at`, receipt
  observation, and cash-pool times are the fields requiring timezone-aware
  datetimes.
- Legacy `record-dca`, existing `--execute`, and dashboard paths remain outside
  this entry and are protected by regression fixtures.
