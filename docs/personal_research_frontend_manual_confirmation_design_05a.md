# Personal Research Frontend Manual Confirmation Design 05a

- `execution_unit`: `personal_research_frontend_manual_confirmation_05a_contract_design`
- `document_phase`: `DESIGN_ONLY`
- `mainline_target`: `personal_research_frontend_manual_confirmation`
- `purpose`: the user's own research and manual investment record only
- `external_broker_connection`: `false`
- `automatic_order_allowed`: `false`
- `production_use`: `false`
- `implementation_authorization`: none in this execution unit
- `current_project_state`: 04e remains `ACCEPTED` as the isolated CLI only
- `04f`: not restarted; its prior user-aborted design is outside this unit
- `financial_state_change`: none

This document freezes a future integration contract only. It does not create
an API, UI, adapter, store, record, recommendation snapshot, test, database
row, CSV, manifest, Gate change, broker connection, or production behavior.

The proposed mainline is deliberately narrower than an execution workflow:
the application may show a research candidate and record the user's own
manual statement after the user has acted elsewhere, but it must never place,
authorize, verify, or imply a trade.

## 1. Authority And Non-Authorization

The design is bounded by these current artifacts:

- [Current Snapshot](project_memory.md#current-snapshot) in
  [docs/project_memory.md](project_memory.md);
- [Project Memory Protocol](memory_protocol.md);
- [04a personal-log contract](personal_daily_strategy_self_attested_personal_log_contract_04a.md);
- [04d CLI handoff design](personal_daily_strategy_self_attested_personal_log_design_04d.md);
- [04b validator](../strategies/self_attested_personal_log.py);
- [04c local JSON store](../strategies/self_attested_personal_log_store.py); and
- [04e isolated CLI](../strategies/self_attested_personal_log_cli.py).

The Current Snapshot remains authoritative:

- active implementation mainline: `04e_ACCEPTED_isolated_cli_only`;
- 04b/04c provide personal user-attestation and local logical consistency
  only;
- 04e has no UI, scheduler, recommendation, ledger, database, Gate, or
  confirmed-buy caller;
- the high-assurance confirmed-buy path remains blocked;
- the current global financial state remains `code_ready=false`,
  `nonzero_daily_amount_allowed=false`, `gate_unlock=false`, and zero real
  confirmed-buy writes; and
- no claim in this document changes those facts.

The user's authorization in this unit covers a docs-only read-only boundary
audit and this contract design. A later implementation requires a separate
scope-limited authorization. It must not be inferred from this document.

## 2. Current Boundary Audit

### 2.1 Existing research and recommendation surfaces

The current frontend is a monolithic page pair:

| Area | Existing artifact and observed surface | 05a interpretation |
| --- | --- | --- |
| Page markup | `api/index.html` | Existing daily-signal controls and tables are not the new manual-confirmation boundary. |
| Browser behavior | `api/static/app.js` | `loadDailyResult()` calls `/api/daily_signal/simple` and `/api/daily_signals`; `drawDailySimpleSignal()` renders buy-style actions and amounts. |
| Recommendation projection | `portfolio.py` `evaluate_contract_recommendation_row()` | Validates the old contract fields including `recommendation_amount`, `allowed_manual_execution`, `code_ready`, and `nonzero_daily_amount_allowed`. It has execution-like semantics and is not a 05a snapshot API. |
| Source selection | `portfolio.py` `find_contract_recommendation_file()` | Reads explicit or `*_contract_recommendation.csv` sources and deliberately excludes legacy latest-recommendation files. It is not an immutable recommendation registry. |
| Read-only daily API | `api/server.py` `_simple_fund_signal()`, `/api/daily_signal/simple`, `/api/daily_signals` | The current response exposes `buy_amount`, `action`, `available`, and legacy diagnostic fields. It does not expose the 05a immutable snapshot contract. |
| Task controls | `api/index.html` `dailyRunBtn`, `api/static/app.js` `dailyRun()` and task WebSocket paths | These start restricted strategy work. 05a must not call or repurpose them. |

The existing daily-signal UI can display strings such as `按计划执行` and
`买入 N 元`. Those labels are unsafe for the 05a boundary even when the
underlying data is research-only. The new UI must use an isolated research
candidate vocabulary and must not reuse the old `action`, `buy_amount`,
`execute`, `dailyRun`, `daily_signal`, or `daily_pipeline` execution paths as
its state machine.

The existing `portfolio.py` contract row also requires
`allowed_manual_execution == "是"` and
`nonzero_daily_amount_allowed == true` before it becomes actionable. 05a
must never set, consume, or reinterpret those fields. Its separate candidate
amount is informational research input only.

### 2.2 Existing personal-log surfaces

The audited public functions and fields are:

| Contract | Existing symbol | Actual behavior relevant to 05a |
| --- | --- | --- |
| 04b | `evaluate_self_attested_submission(submission, existing_records=())` | Pure in-memory validation; no persistence side effect. |
| 04b | `INPUT_FIELDS` | `event_id`, `fund_code`, `confirmed_at`, `actual_cash_flow_c`, `user_receipt_reference`, `balance_before`, `balance_after`, `user_attestation_statement`. |
| 04b | `REQUIRED_FIELDS` | `event_id`, `fund_code`, `confirmed_at`, `actual_cash_flow_c`, `user_attestation_statement`. |
| 04b | `ALLOWED_STATUSES` | Exactly `SELF_ATTESTED`, `CONSISTENCY_CHECKED`, `REJECTED`, `ALREADY_RECORDED`. |
| 04b | `SelfAttestedValidationResult` | Returns status, reason(s), missing fields, and an optional candidate record. |
| 04c | `append_self_attested_submission(store_path, submission)` | Validates and atomically appends to an explicit local JSON path, or returns a rejected result with no append. |
| 04c | `SelfAttestedStoreAppendResult` | Returns the 04b validation result plus `appended: bool`. |
| 04c | `FORMAT_ID`, `FORMAT_VERSION`, `STORE_NAMESPACE` | Frozen local JSON envelope identity: `PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE`, version `1`, namespace `USER_SELF_ATTESTED_PERSONAL_LOG`. |
| 04e | `main()` / `append` command | Explicit CLI adapter for `--store` and user-supplied fields; its output is not an HTTP response and its isolated acceptance is unchanged. |

The current 04b input contract has the optional `user_receipt_reference` and
the optional, all-or-none `balance_before` / `balance_after` pair. 05a must
pass only the exact current field set to 04b/04c and must not silently add,
drop, or reinterpret record fields.

## 3. Trust And State Vocabulary

05a uses three separate vocabularies. They must not be collapsed into the 04b
record-status set.

### 3.1 Research candidate flags

Every future 05a response and every candidate snapshot must carry the
following hard flags:

```json
{
  "research_candidate_allowed": true,
  "execution_allowed": false,
  "automatic_order_allowed": false,
  "gate_unlock": false
}
```

`research_candidate_allowed=true` means only that the candidate may be shown
as a personal research candidate after the snapshot completeness checks pass.
It does not mean that the candidate is valid for execution, that the amount is
wise, or that any source is authoritative. A non-zero `candidate_amount` is
permitted inside this research-only contract, but it is never a
`recommendation_amount`, a confirmed-buy amount, a cash debit, or a permission
flag.

The application must render the candidate as a `研究候选方案` or equivalent
wording. It must not use `最优`, `保证`, `应买入`, `可执行`, `按计划执行`, or
any wording that presents a model result as objective or guaranteed optimal.

### 3.2 Research decision states

These are UI/API workflow states, not financial records:

| State | Meaning | Durable personal-log effect |
| --- | --- | --- |
| `CANDIDATE_AVAILABLE` | Complete immutable candidate is available for display. | None. |
| `CANDIDATE_FROZEN` | The frontend copied the exact candidate body and digest into its local view state. | None. |
| `ADOPTING` | A research-decision request is in flight. | None. |
| `ADOPTED` | The user confirmed adoption of the research plan only. | None; 04c is not called. |
| `ALREADY_ADOPTED` | The same frozen candidate was confirmed again. | None; no duplicate decision and no 04c call. |
| `EXPIRED` | Freshness or source policy no longer permits adoption. | None. |
| `SOURCE_UNAVAILABLE` | Candidate source is absent, malformed, incomplete, or unverifiable. | None. |
| `CONFIRMATION_CONFLICT` | Same ID was paired with different content or an incompatible concurrent request. | None. |
| `MANUAL_ENTRY` | The user is entering actual post-platform information. | None until submit. |
| `SELF_ATTESTED` / `CONSISTENCY_CHECKED` | 04c accepted a new personal-log record. | Exactly one local 04c append. |
| `ALREADY_RECORDED` | 04c recognized an exact replay. | Zero new writes. |
| `REJECTED` | 04b/04c rejected the input or local store. | Zero new writes. |

### 3.3 Required user-facing distinction

The UI must display these as separate actions with separate confirmation
copy:

1. **确认采用方案**: confirms only the user's research decision to adopt the
   displayed snapshot. It does not state that a buy occurred, does not call
   04c, and does not fill any actual amount or date.
2. **记录已买入**: is enabled only after the user has actually acted on an
   external platform and has manually entered the actual event facts. It
   calls the personal-log boundary only after 04b validation inputs are
   complete.

The first action must never create a `USER_SELF_ATTESTED` record. The second
action must never be offered as a shortcut from a mere adoption click.

## 4. Immutable Recommendation Snapshot

### 4.1 Minimum snapshot schema

The following fields are required in the future 05a snapshot. The listed
fields are the minimum content bound by `recommendation_id`.

| Field | Type and rule |
| --- | --- |
| `recommendation_id` | Non-empty immutable ID derived from the canonical snapshot body; never a broker ID, order ID, receipt ID, authority snapshot ID, or high-assurance evidence reference. |
| `fund_code` | Non-empty user-facing fund identifier supplied by the candidate producer; never inferred from a filename at the frontend boundary. |
| `fund_name` | Required display name for the selected candidate. If unavailable, the candidate is not adoptable; do not silently look up a different name. |
| `share_class` | Required explicit fund share-class label such as `A`, `C`, or an explicitly stated local label. It is a share class, not a transaction quantity, and remains snapshot-only rather than a 04b input. Unknown is a missing field, not an inferred class. |
| `candidate_amount` | Canonical non-negative decimal string. It may be non-zero as a research candidate. It must never be copied into the actual cash-flow field. |
| `generated_at` | Producer-generated ISO-8601 timestamp with an explicit timezone. It is the candidate generation fact, not the trade date. |
| `data_as_of` | Explicit effective date/time or date range for the data used by the candidate. It must not be replaced by request time. |
| `source_summary` | Structured or string summary of the actual research inputs and their limitations. It is not authority provenance or a licensed source claim. |
| `freshness` | Structured freshness result containing at least a stable status (`fresh`, `stale`, or `unknown`) and the policy result used for adoption. |
| `missing_fields` | Stable ordered list of missing or unavailable candidate inputs. It must be empty for an adoptable candidate. |
| `reasons` | Stable ordered list of research reasons and caveats. These are explanatory research reasons, not Gate approvals. |
| `producer` | Non-empty producer identifier. |
| `producer_version` | Non-empty producer version. A version change changes the snapshot identity. |

The response may include `snapshot_schema`, `snapshot_digest`, and the four
hard flags from Section 3.1. These are contract metadata and do not relax the
minimum fields above.

`source_summary`, `freshness`, `missing_fields`, and `reasons` must be
serializable with a frozen type and field order before implementation. A
missing source, unknown freshness, missing share class, or missing data date
must remain visible and must prevent adoption. The frontend must not fill a
missing value from `fund_names.json`, an old CSV, a model result, a holding,
or the process clock unless that lookup is part of the frozen producer
contract and appears in the snapshot content.

### 4.2 Recommendation ID binding

The future implementation must compute the ID from an explicit canonical body,
not accept an unverified client-generated ID. The proposed canonicalization is:

```text
canonical_body = UTF-8 JSON of the complete snapshot content except recommendation_id
                 with frozen key order, exact decimal strings, explicit nulls,
                 stable list order, and no whitespace ambiguity
recommendation_id = "rps_" + SHA-256(
    "PDS_RESEARCH_RECOMMENDATION_V1\0" + canonical_body
)
```

The body must include every visible research decision field, including
`candidate_amount`, `source_summary`, `freshness`, `missing_fields`, `reasons`,
`producer`, `producer_version`, `share_class`, `data_as_of`, and the hard
flags. If any one of them changes, the ID changes. The ID may be displayed as
a compact identifier, but the frontend must retain the full digest for API
binding.

This ID proves only that the local application is referring to one immutable
research snapshot body. It is not:

- a broker credential or order reference;
- a receipt or settlement reference;
- an authoritative transaction snapshot;
- a 03d3 confirmation binding;
- a 03f authority, verifier, or registry packet; or
- evidence that the candidate was optimal, suitable, or profitable.

No endpoint may mutate a snapshot in place. A changed candidate must be a new
snapshot with a new ID. The frontend must not edit `candidate_amount`, source,
freshness, reasons, or producer metadata after freezing.

## 5. Minimum Integration Boundary

### 5.1 Producer to frontend

The intended flow is:

```text
research scripts
  -> candidate provider with explicit 05a snapshot schema
  -> API read response
  -> frontend aggregation and exact snapshot freeze
  -> user confirms adoption of the research plan
  -> user buys manually on an external platform
  -> user enters actual facts
  -> 04b pure validation
  -> 04c atomic append to explicit local JSON path
  -> USER_SELF_ATTESTED local record
```

Research scripts produce candidate plans, not execution decisions. The
frontend aggregates only complete candidate snapshots and does not rerun a
strategy, change amounts, or convert a score into an amount. The current
`portfolio.py` CSV projection and the current daily-signal APIs are observed
inputs for the boundary audit, not an approved 05a provider. A future adapter
must not treat a legacy `buy_amount`, `action=buy`, or a positive old CSV row as
a 05a candidate without producing all required snapshot fields and the four
hard flags.

If all candidate sources are missing, malformed, stale under policy, or have
unknown freshness, the API may return an empty candidate list with explicit
warnings, but it must not use old raw amounts or a legacy latest-recommendation
file as a fallback.

### 5.2 Frontend freeze and adoption

The frontend must keep these separate state values:

- `candidateSnapshot`: the exact immutable body received from the API;
- `candidateDigest`: the server-validated digest;
- `frozenRecommendationId`: the ID selected by the user;
- `adoptionState`: a research-decision state from Section 3.2; and
- `manualEntryDraft`: independently entered actual facts, with an empty
  actual amount until the user types it.

The freeze operation copies values and binds the digest. It does not infer a
fund, share class, date, amount, or actual transaction. Choosing a different
candidate requires an explicit unfreeze/reselect action; the old frozen body
must not be overwritten by a late response.

Adoption is a local research decision. The minimal future implementation may
keep adoption state in the local API process and the current browser session;
it must not write it into the 04c personal-log store. A browser refresh may
therefore require the user to fetch and adopt again. Durable adoption history,
cross-browser synchronization, or multi-user state is outside 05a and needs a
separate contract.

### 5.3 External manual purchase

After adoption, the UI shows a clear next step: the user may use an external
platform manually. The application must not open a broker integration, send an
order, poll an order, import a receipt, or claim that a platform accepted or
settled anything.

The adoption screen must keep `candidate_amount` in a read-only research
section. It must never prefill the actual amount field. The actual amount
input starts empty and is accepted only as a user-entered positive decimal.

## 6. API Contract

These are proposed future endpoints. None exists as a result of this document.

### 6.1 Read candidate snapshots

`GET /api/research/manual-confirmation/recommendations`

The endpoint is read-only and must not start a task, write a file, read a
broker, or unlock a Gate.

Response shape:

```json
{
  "schema": "PDS_PERSONAL_RESEARCH_MANUAL_CONFIRMATION_V1",
  "research_only": true,
  "research_candidate_allowed": true,
  "execution_allowed": false,
  "automatic_order_allowed": false,
  "gate_unlock": false,
  "items": [
    {
      "recommendation_id": "rps_<sha256>",
      "fund_code": "012922",
      "fund_name": "example",
      "share_class": "A",
      "candidate_amount": "100.00",
      "generated_at": "2026-07-25T09:00:00+08:00",
      "data_as_of": "2026-07-24",
      "source_summary": {"label": "research-only", "basis": "..."},
      "freshness": {"status": "fresh", "policy_result": "adoptable"},
      "missing_fields": [],
      "reasons": ["研究候选方案，不构成客观结论或交易指令"],
      "producer": "research_candidate_provider",
      "producer_version": "v1",
      "research_candidate_allowed": true,
      "execution_allowed": false,
      "automatic_order_allowed": false,
      "gate_unlock": false
    }
  ],
  "warnings": []
}
```

The example amount is schema illustration only and is not a current project
recommendation. A response with no usable candidates must keep `items=[]` and
explain the fail-closed reason in `warnings`.

### 6.2 Confirm adoption of a research plan

`POST /api/research/manual-confirmation/adoptions`

Request:

```json
{
  "confirmation_request_id": "client-retry-token",
  "recommendation_id": "rps_<sha256>",
  "snapshot_digest": "<sha256>",
  "snapshot": {"<exact frozen snapshot body>": "..."}
}
```

`confirmation_request_id` is a transport idempotency value only. It is not an
event ID, transaction ID, user identity, or evidence field. The server must
recompute the snapshot digest and recommendation ID, compare them with its
immutable candidate registry for the current local session, and verify the
freshness/source policy again. The client ID alone is never trusted.

Success response:

```json
{
  "schema": "PDS_PERSONAL_RESEARCH_MANUAL_CONFIRMATION_V1",
  "action": "RESEARCH_PLAN_ADOPTION",
  "status": "ADOPTED",
  "recommendation_id": "rps_<sha256>",
  "snapshot_digest": "<sha256>",
  "external_purchase": false,
  "execution_allowed": false,
  "automatic_order_allowed": false,
  "gate_unlock": false,
  "financial_effect": "NONE"
}
```

An exact repeated request returns `status: "ALREADY_ADOPTED"`, with no new
decision and no 04c call. Adoption does not return `appended`, a personal-log
status, a fill, an order result, or a confirmation of execution.

### 6.3 Record a manually completed purchase statement

`POST /api/research/manual-confirmation/personal-records`

The request is allowed only after a successful local adoption state for the
same immutable recommendation and after the user has completed an external
manual purchase. Adoption alone is insufficient. The recommendation is
context and binding; its amount is never a source for the actual fields.

Request envelope:

```json
{
  "recommendation_id": "rps_<sha256>",
  "snapshot_digest": "<sha256>",
  "adoption_token": "local-session-token",
  "manual_purchase": {
    "event_id": "user-entered-event-id",
    "fund_code": "012922",
    "confirmed_at": "2026-07-25T15:30:00+08:00",
    "actual_cash_flow_c": "83.20",
    "user_receipt_reference": null,
    "balance_before": null,
    "balance_after": null,
    "user_attestation_statement": "用户本人声明这是我的手工买入记录。"
  }
}
```

The UI label for `confirmed_at` must be **实际买入日期/时间**. It is a
user-supplied event fact with an explicit timezone, not process time. The API
must require the user to enter `actual_cash_flow_c`; an empty field, a missing
field, or a non-positive/non-finite value fails closed. It must never copy
`candidate_amount` into this field.

The adapter may verify that the submitted `fund_code` equals the selected
snapshot's `fund_code`, but it must not replace the user's field with the
snapshot value. It must not derive `event_id` from `recommendation_id`,
timestamp, browser ID, or a generated UUID.

Response envelope for a successful new local record:

```json
{
  "schema": "PDS_PERSONAL_RESEARCH_MANUAL_CONFIRMATION_V1",
  "action": "USER_SELF_ATTESTED_PERSONAL_RECORD",
  "recommendation_id": "rps_<sha256>",
  "status": "SELF_ATTESTED",
  "appended": true,
  "external_verification": false,
  "financial_effect": "NONE",
  "reasons": [],
  "missing_fields": []
}
```

`CONSISTENCY_CHECKED`, `ALREADY_RECORDED`, and `REJECTED` are returned using the
04b/04c outcome and reason semantics. `recommendation_id` is response context only; it
must not be inserted as an unknown field into the 04b submission or persisted
as a hidden foreign key in the 04c record. The `manual_purchase` object must
contain exactly the current 04b `INPUT_FIELDS`: `event_id`, `fund_code`,
`confirmed_at`, `actual_cash_flow_c`, `user_receipt_reference`,
`balance_before`, `balance_after`, and `user_attestation_statement`. The
required subset remains the current 04b `REQUIRED_FIELDS`:
`event_id`, `fund_code`, `confirmed_at`, `actual_cash_flow_c`, and
`user_attestation_statement`.

### 6.4 Error code contract

The future API must return a stable JSON error envelope with at least
`schema`, `error_code`, `message`, `retryable`, and the four hard flags. The
following mapping is frozen for design purposes:

| Error code | HTTP | Meaning and fail-closed behavior |
| --- | ---: | --- |
| `RECOMMENDATION_NOT_FOUND` | 404 | ID is not in the current immutable candidate registry; no adoption. |
| `RECOMMENDATION_ID_CONTENT_MISMATCH` | 409 | ID, digest, or frozen body differs; no mutation and no adoption. |
| `RECOMMENDATION_SOURCE_MISSING` | 409 | Required research source is absent; no fallback to old outputs. |
| `RECOMMENDATION_SOURCE_INVALID` | 422 | Source exists but cannot produce the complete schema; no candidate adoption. |
| `RECOMMENDATION_FRESHNESS_UNKNOWN` | 409 | Freshness cannot be established; no adoption. |
| `RECOMMENDATION_EXPIRED` | 409 | Freshness policy rejects the candidate; no adoption. |
| `RESEARCH_CANDIDATE_DISABLED` | 403 | Candidate is not permitted even for research display. |
| `RESEARCH_CONFIRMATION_IN_PROGRESS` | 409 | Same candidate is already being adopted; no second winner is invented. |
| `RESEARCH_CONFIRMATION_CONFLICT` | 409 | Same candidate ID is paired with incompatible content or request state. |
| `LOCAL_CONFIRMATION_STATE_UNAVAILABLE` | 503 | Local state/lock cannot provide the required single-process semantics. |
| `MANUAL_ADOPTION_REQUIRED` | 409 | Record request is not bound to a locally adopted snapshot. |
| `MANUAL_RECORD_FUND_MISMATCH` | 422 | User-entered fund code does not match the selected snapshot. |
| `MANUAL_RECORD_AMOUNT_REQUIRED` | 422 | Actual amount is missing; candidate amount is never substituted. |
| `MANUAL_RECORD_INPUT_INVALID` | 422 | 04b-required input is malformed or missing. |
| `STORE_PATH_UNAVAILABLE` | 503 | No explicit approved local self-attested store path is configured. |
| `STORE_LOCKED` | 409 | 04c found the store lock; no write and no automatic blind retry. |
| `STORE_EVENT_ID_CONFLICT` | 409 | 04c found the same event ID with changed content; no write. |
| `STORE_RECEIPT_REFERENCE_CONFLICT` | 409 | 04c found a conflicting receipt reference; no write. |
| `STORE_INTEGRITY_INVALID` | 409 | API-level grouping for any 04c integrity rejection; preserve bytes and stop. The nested `reasons` array must retain the exact 04c reason such as `STORE_JSON_INVALID`, `STORE_DUPLICATE_KEY`, `STORE_ROOT_FIELDS_INVALID`, `STORE_RECORD_FIELDS_INVALID`, or another `STORE_*` integrity reason. |
| `STORE_WRITE_FAILED` | 503 | 04c did not report a successful append; no automatic retry or claim of success. |
| `INTEGRATION_DISABLED` | 403 | An attempted path would touch broker, task, ledger, database, Gate, or production behavior. |

The exact 04c reason codes must remain visible in a nested `reasons` array
when applicable. For an invalid new submission, 04c returns
`STORE_SUBMISSION_INVALID` with `missing_fields`; an adapter may use the prior
04b validation result for a field-specific API response but must not call 04c
for that rejected input. The API must not translate a rejected 04c result into
a success-like frontend state.

## 7. Frontend Contract

### 7.1 Display requirements

The dedicated 05a section must show, for every selected candidate:

- fund code and fund name;
- share-class label;
- research candidate amount, clearly labelled as a candidate and not an
  actual transaction amount;
- generation time;
- data effective date/time;
- source summary;
- freshness status and policy result;
- missing fields;
- research reasons and caveats; and
- a persistent warning: **仅供个人研究、未经外部成交验证**.

The section must also display the hard state: `execution_allowed=false`,
`automatic_order_allowed=false`, and `gate_unlock=false`. It must not show an
execution button, broker action, order status, or wording equivalent to a
guaranteed optimal decision.

### 7.2 Manual form requirements

The actual-record form must visibly separate the read-only snapshot panel from
the user-entry panel. The following fields are user-entered:

| UI field | 04b mapping and rule |
| --- | --- |
| Actual purchase date/time | `confirmed_at`; explicit timezone required; process time cannot fill it. |
| Actual cash amount | `actual_cash_flow_c`; required positive exact decimal; never prefilled from `candidate_amount`. |
| Event ID | `event_id`; required and actively supplied by the user; never generated from recommendation data. |
| Fund code | `fund_code`; required user input and checked against the selected snapshot without silent replacement. |
| User attestation | `user_attestation_statement`; required non-empty user statement. |
| User receipt reference | `user_receipt_reference`; optional opaque user value, not receipt verification. |
| Balance before / after | Optional pair; either both are supplied or neither is supplied. Exact `balance_before - actual_cash_flow_c == balance_after`. |

The form must clear or reject an actual amount that is not explicitly entered.
It must not infer actual date, amount, receipt, balance, event ID, or
attestation from the snapshot, old records, a click, the browser, a model, or
the external platform.

### 7.3 Duplicate and concurrency behavior

- Clicking **确认采用方案** twice for the same exact snapshot returns
  `ALREADY_ADOPTED` or a single equivalent idempotent response and never calls
  04c.
- Clicking adoption for the same `recommendation_id` with changed content is
  `RECOMMENDATION_ID_CONTENT_MISMATCH`; the frontend retains the first frozen
  body and does not overwrite it.
- A per-recommendation single-flight guard must serialize concurrent adoption
  requests. A second incompatible in-flight request returns
  `RESEARCH_CONFIRMATION_IN_PROGRESS` or `RESEARCH_CONFIRMATION_CONFLICT` and
  does not invent a winner.
- The adapter must operate in one explicitly local process/session. If a
  multi-worker deployment cannot provide the same lock and registry, it must
  return `LOCAL_CONFIRMATION_STATE_UNAVAILABLE` rather than claim idempotency.
- A repeated **记录已买入** request with the same exact user payload is handled
  by 04c as `ALREADY_RECORDED` with zero new writes. Changed content with the
  same event ID is `STORE_EVENT_ID_CONFLICT` with zero writes.

### 7.4 Expiry and missing source

The frontend may keep an expired frozen snapshot visible as historical session
context, but it must disable new adoption and show `EXPIRED`. It must never
silently refresh the amount or source while retaining the old ID. If the
candidate source disappears or becomes incomplete, the candidate becomes
`SOURCE_UNAVAILABLE`; no old `results/**` file, legacy latest file, raw amount,
or current process time may complete it.

An adoption that already succeeded is not a transaction and does not become a
buy merely because it was fresh at adoption time. The user must still act
externally and complete the manual form. The application may not backfill a
record from an adoption state.

## 8. 04b/04c Reuse And Local-Only Rules

### 8.1 Public API reuse

The future API adapter must import and call these public functions directly:

```python
from strategies.self_attested_personal_log import (
    evaluate_self_attested_submission,
)
from strategies.self_attested_personal_log_store import (
    append_self_attested_submission,
)
```

The pure validation call may be used for an early response preview, but the
authoritative write path must call 04c once with the exact explicit submission
mapping. The adapter must not call private helpers, duplicate decimal rules,
reimplement conflict detection, or invoke the CLI through a subprocess.

The mapping must contain only the current 04b `INPUT_FIELDS`. The adapter must
forward the optional values deliberately: a non-empty receipt is distinct from
an absent or `null` receipt, and the balance fields are either both non-null or
both absent/`null`. 04b normalizes absent and `null` optional values to the same
semantic value; the adapter must not invent a different value. Serialized API
text must be converted to the existing 04b-compatible value types before the
public functions are called, without duplicating their validation rules.

### 8.2 Replay and conflict preservation

The adapter must preserve these exact meanings:

- exact event payload replay: `ALREADY_RECORDED`, `appended=false`;
- same `event_id` with any changed canonical field value:
  `STORE_EVENT_ID_CONFLICT`, zero writes;
- same receipt reference across different events:
  `STORE_RECEIPT_REFERENCE_CONFLICT`, zero writes;
- invalid explicit user input: no 04c call after a 04b rejection, or
  `STORE_SUBMISSION_INVALID` from 04c when the authoritative append receives
  the invalid submission, with zero writes.

No duplicate record is repaired, merged, updated, or overwritten. The
recommendation ID is not used as an event ID and is not used to bypass these
rules.

### 8.3 Integrity and write failure preservation

04c already validates the JSON envelope, namespace, format version, record
fields, decimal strings, times, duplicate event IDs, and duplicate receipt
references before append. It uses a lock directory and atomic replacement.

The future adapter must:

- show `STORE_INTEGRITY_INVALID` for any corrupt or inconsistent local store;
- preserve the original bytes and stop, without repair or migration;
- show `STORE_LOCKED` for an existing lock and not remove an unowned lock;
- show `STORE_WRITE_FAILED` without claiming the record was saved;
- avoid an automatic blind retry after an uncertain write result; and
- never write a second store, database, ledger, CSV, results file, or Gate
  artifact as a fallback.

The UI may offer a manual retry only after the user understands that the
previous 04c result was not a reported success. A retry uses the same explicit
user payload so 04c can return `ALREADY_RECORDED` if the first append actually
completed.

### 8.4 First-version record-field boundary

首版明确排除 `nav_or_price`、NAV/price、`shares`、成交份额数量及其他未列入
当前 04b `INPUT_FIELDS` 的字段：它们不是首版 UI 输入、API 字段、持久化字段或
测试要求。任何未来纳入都必须另行授权，并以独立版本化的 04b/04c 兼容契约和
测试单元处理；不得原地改变当前 `USER_SELF_ATTESTED_PERSONAL_LOG` 记录的
含义。

`balance_before` and `balance_after` may be collected and passed to 04b exactly
as the current contract requires. If one is supplied without the other, 04b
rejects with `BALANCE_PAIR_INCOMPLETE`. If both are supplied, 04b performs the
exact decimal equation and may return `CONSISTENCY_CHECKED`.

### 8.5 Explicit local store path

The browser must not choose an arbitrary server filesystem path. A future
local-only adapter may use one operator-supplied explicit path configured for
the local process, and it must pass that exact path to
`append_self_attested_submission`. There is no default path, parent creation,
data-directory fallback, results-directory fallback, database fallback, or
network path.

The path must be present and valid before the write action is offered. An
unset, inaccessible, symlinked, directory, missing-parent, or otherwise
invalid path returns `STORE_PATH_UNAVAILABLE` or the exact 04c path reason and
does not create a file. The process must be local-only, for example bound to
the local machine, and this design does not authorize exposing the endpoint
to a network or external service.

## 9. Failure-State Matrix

| Situation | API outcome | Frontend state | Writes / financial effect |
| --- | --- | --- | --- |
| Complete fresh candidate | 200 with item | `CANDIDATE_AVAILABLE` | None. |
| Candidate has non-zero amount | 200 only if research schema is complete | `CANDIDATE_AVAILABLE` with research-only label | No execution permission; all hard flags false. |
| Missing source or required field | 409/422 with source error | `SOURCE_UNAVAILABLE` | No fallback, no write. |
| Unknown or stale freshness | 409 | `EXPIRED` or `SOURCE_UNAVAILABLE` | No adoption. |
| Candidate ID/body mismatch | 409 | `CONFIRMATION_CONFLICT` | No mutation or write. |
| First adoption | 200 `ADOPTED` | `ADOPTED` | No 04c call; no transaction claim. |
| Exact repeated adoption | 200 `ALREADY_ADOPTED` | `ALREADY_ADOPTED` | No 04c call. |
| Concurrent adoption | 409 or 503 | `CONFIRMATION_CONFLICT` | No second winner; no write. |
| User opens record form without adoption | 409 | `MANUAL_ENTRY` blocked | No write. |
| User leaves actual amount blank | 422 | `MANUAL_ENTRY` with field error | Candidate amount is not copied; no write. |
| User supplies invalid 04b fields | 422 with 04b reasons | `REJECTED` | Zero new writes. |
| New valid record without balances | 200 `SELF_ATTESTED` | `SELF_ATTESTED` | One 04c local append; financial effect `NONE`. |
| New valid record with exact balances | 200 `CONSISTENCY_CHECKED` | `CONSISTENCY_CHECKED` | One 04c local append; still user-attested only. |
| Exact record replay | 200 `ALREADY_RECORDED` | `ALREADY_RECORDED` | Zero new writes. |
| Same event ID changed | 409 conflict | `REJECTED` | Zero new writes; bytes unchanged. |
| Corrupt local store | 409 integrity error | `REJECTED` / `INTEGRITY_BLOCKED` | Preserve bytes; no repair or write. |
| Store lock exists | 409 `STORE_LOCKED` | `REJECTED` / retry blocked | Do not remove lock; no write. |
| Atomic write failure | 503 `STORE_WRITE_FAILED` | `WRITE_FAILED` | Do not claim success or blindly retry. |
| Broker/task/Gate/production route attempted | 403 `INTEGRATION_DISABLED` | `BLOCKED` | No external call, no financial effect. |

## 10. Explicit Non-Connections

The future implementation must have no caller or import edge from 05a to:

- broker or fund-platform APIs;
- automatic order, `--execute`, `record-dca`, or ledger write paths;
- `strategies/ledger.py`, `strategies/position_tracker.py`, trading databases,
  `trades` tables, or position snapshots;
- `api/tasks.py` task start, WebSocket task launch, `dailyRun()`,
  `dailyFetchRun()`, or `POST /api/daily_fetch/start`;
- Gate evaluation as a permission to display or record a personal log;
- high-assurance 03d3/03f evidence, authority, registry, confirmation, or
  cash-pool paths;
- legacy CSV migration, `results/**`, `data/**`, or automatic backfill; or
- any external service, deployment, or production host.

The only write permitted by the future 05a personal-record action is the
explicit local 04c self-attested JSON append. That append does not alter
recommendations, amounts, permissions, positions, Gate state, or production
state.

## 11. Future Implementation File Whitelist

This document recommends the following narrow future file set. A later unit
must obtain a new implementation authorization and must not expand this list
without a new review.

| File | Allowed future scope |
| --- | --- |
| `strategies/personal_research_frontend_manual_confirmation.py` | New pure snapshot canonicalization, adoption state machine, request mapping, hard-flag enforcement, and direct 04b/04c adapter. No broker, task, ledger, database, or legacy-file import. |
| `api/server.py` | Register only the three 05a endpoints from Section 6 and map the new adapter's outcomes to HTTP JSON. Do not modify existing Gate or daily-signal semantics. |
| `api/index.html` | Add one dedicated personal-research/manual-confirmation section and forms. Do not relabel existing daily-signal execution UI. |
| `api/static/app.js` | Add isolated 05a fetch, render, freeze, adoption, manual-entry, and failure-state handlers. Do not route through `dailyRun`, `daily_pipeline`, or existing buy-style action state. |
| `tests/test_personal_research_frontend_manual_confirmation.py` | Focused contract, API, UI-state fixture, and side-effect tests from Section 12. |

The following files are explicitly outside the recommended whitelist for the
first implementation: `portfolio.py`, `api/tasks.py`,
`strategies/ledger.py`, `strategies/position_tracker.py`,
`strategies/self_attested_personal_log.py`,
`strategies/self_attested_personal_log_store.py`,
`strategies/self_attested_personal_log_cli.py`, `docs/project_memory.md`,
all `data/**`, all `results/**`, databases, CSV/manifest outputs, Gate
configuration, deployment files, and existing unrelated worktree changes.

The 04b/04c/04e files are reused as accepted public boundaries; they are not
modified by the proposed first integration. Any future request to extend the
record field contract would require a separately authorized design and
implementation review outside this whitelist.

## 12. Focused Future Test Matrix

This execution unit creates no tests and runs no tests. A separately
authorized implementation must at least cover:

| ID | Test | Required result |
| --- | --- | --- |
| 05A-S01 | Complete snapshot with all minimum fields and a non-zero candidate amount | Candidate is displayable as research-only; all hard flags remain false. |
| 05A-S02 | Change each ID-bound field one at a time | New digest and new `recommendation_id`; no in-place mutation. |
| 05A-S03 | Missing share class, data date, source, freshness, or producer version | Candidate unavailable or non-adoptable with explicit missing/reason data. |
| 05A-S04 | Legacy `buy_amount`, `action=buy`, or old latest CSV without 05a fields | No candidate adoption; no fallback. |
| 05A-S05 | Frontend renders fund, share class, amount, generated/data dates, source, freshness, missing fields, reasons, and warning | All required fields visible and escaped; no optimal/execution wording. |
| 05A-S06 | Freeze a candidate then mutate the source response or select a second candidate | Frozen body/digest remains unchanged until explicit reselect. |
| 05A-S07 | First adoption | `ADOPTED`; zero 04c calls and zero local-record writes. |
| 05A-S08 | Exact adoption replay | `ALREADY_ADOPTED`; zero 04c calls and zero writes. |
| 05A-S09 | Same ID with changed body/digest | `RECOMMENDATION_ID_CONTENT_MISMATCH`; no overwrite. |
| 05A-S10 | Two concurrent adoption requests | One idempotent winner or explicit in-progress/conflict response; never two winners. |
| 05A-S11 | Expired, unknown-freshness, or missing-source candidate | Adoption rejected fail-closed. |
| 05A-S12 | Record click without adoption | `MANUAL_ADOPTION_REQUIRED`; no 04b/04c call. |
| 05A-S13 | Actual amount empty while candidate amount is non-zero | Amount-required rejection; candidate amount not copied. |
| 05A-S14 | User supplies explicit date/time, actual amount, event ID, fund code, and attestation | Exact 04b mapping; no derived event fact. |
| 05A-S15 | One balance field only | 04b `BALANCE_PAIR_INCOMPLETE`; zero writes. |
| 05A-S16 | Exact balance arithmetic and mismatch | `CONSISTENCY_CHECKED` only for exact equality; mismatch rejected without repair. |
| 05A-S17 | Valid no-balance submission | 04c returns `SELF_ATTESTED`, `appended=true`, `financial_effect=NONE`. |
| 05A-S18 | Valid balance submission | 04c returns `CONSISTENCY_CHECKED`, `appended=true`, still no external verification. |
| 05A-S19 | Exact record replay | 04c returns `ALREADY_RECORDED`, `appended=false`, bytes unchanged. |
| 05A-S20 | Same event ID changed canonical field value | Store conflict, zero writes, bytes unchanged; absent and `null` optional values follow the 04b normalization semantics. |
| 05A-S21 | Conflicting receipt reference | Store receipt conflict, zero writes, bytes unchanged. |
| 05A-S22 | Every 04c corrupt-store reason and invalid path class | Stable error mapping, no repair, no new files, original bytes unchanged. |
| 05A-S23 | Existing lock and injected atomic write failure | Fail closed; no lock removal, no blind retry, no success claim. |
| 05A-S24 | API or UI attempts broker/task/ledger/database/Gate path | Explicit `INTEGRATION_DISABLED`; no side effect. |
| 05A-S25 | Snapshot, adoption, and record route imports | No calls to broker, network client, task start, legacy CSV fallback, database, or Gate unlock. |
| 05A-S26 | Existing daily-signal API regression fixture | Existing current route behavior remains unchanged; 05a does not reinterpret it. |
| 05A-S27 | Side-effect snapshot around `data/**`, `results/**`, databases, and ledger | No changes during candidate display, adoption, or rejection. |

The focused suite must be run only in a separately authorized implementation
unit. This design unit intentionally does not run `pytest`, a pipeline,
backtest, data fetch, browser automation, or any write-path check.

## 13. Requirement Reconciliation

This design freezes all requested distinctions and controls:

- The full research-candidate, adoption, external manual-buy, actual-entry,
  and `USER_SELF_ATTESTED` flow is specified in Sections 5 and 6.
- Research adoption and actual-buy record creation are separate actions and
  state machines in Sections 3 and 7.
- The required recommendation fields and immutable ID semantics are in
  Section 4.
- A non-zero research candidate is permitted only with execution, automatic
  order, and Gate flags false in Section 3.1.
- The frontend display requirements and personal-research warning are frozen
  in Section 7.1.
- Actual date and actual amount are manually supplied; the candidate amount is
  never substituted. The current 04b support for the optional balance pair is
  handled in Section 8.4, and all other record fields remain excluded by the
  first-version boundary.
- 04b/04c replay, conflict detection, integrity validation, atomic append, and
  local-only storage are reused and preserved in Section 8.
- API requests, responses, errors, frontend states, duplicate confirmation,
  concurrency, expiry, missing sources, corrupt storage, and write failure
  behavior are specified in Sections 6, 7, and 9.
- A future implementation whitelist and focused test matrix are provided in
  Sections 11 and 12.
- No current 04e isolation boundary, financial Gate, high-assurance path, or
  04f user-aborted state is changed.

## 14. Handoff

`05a` is a docs-only design handoff, not an implementation-ready permission.
The next execution unit should be:

`personal_research_frontend_manual_confirmation_05b_contract_review`

That unit should independently review this document against the current
source references and decide whether a later implementation unit may begin.
It must not implement code,
write records, relax the current 04e isolation, enable non-zero execution, or
change `docs/project_memory.md` without separate authorization.
