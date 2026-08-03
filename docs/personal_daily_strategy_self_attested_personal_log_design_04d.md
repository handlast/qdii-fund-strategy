# Personal Daily Strategy Self-Attested Personal Log Design 04d

- execution_unit: personal_daily_strategy_self_attested_personal_log_design_04d_second_remediation
- document_phase: DESIGN_ONLY
- independent_acceptance: ACCEPTED
- implementation_authorization: conditional_user_authorization_received_after_04d_independent_acceptance
- implementation_allowed_now: true_for_04e_only_under_recorded_conditional_authorization
- implementation_ready: true_for_04e_only
- readiness_status: accepted_04d_pending_04e_implementation
- mainline_state: paused_after_accepted_personal_log_design_04d_pending_04e_implementation
- fact_source: USER_SELF_ATTESTED
- assurance: PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY
- record_statuses: SELF_ATTESTED, CONSISTENCY_CHECKED, REJECTED, ALREADY_RECORDED
- code_ready: false
- nonzero_daily_amount_allowed: false
- real_confirmed_buy_writes: 0

This document is the second docs-only remediation of the independently rejected
04d design. It freezes the future CLI contract for independent re-verification.
It does not create a CLI, UI, read API, runtime entry, test, data file, database
row, migration, evidence packet, verifier, recommendation, Gate change, commit,
or push.

The user has given conditional authorization to start the restricted 04e CLI
implementation only after a later independent acceptance reports ACCEPTED for
this repaired 04d. The current remediation executor has no authority to
implement the CLI. The conditional authorization is not confirmed-buy
authorization, Gate authorization, nonzero recommendation authorization, or
financial execution authorization. No implementation is allowed in this unit.

## 1. Authority And Hard Boundary

The authoritative inputs are:

- [Current Snapshot](project_memory.md#current-snapshot) in
  [docs/project_memory.md](project_memory.md);
- [memory protocol](memory_protocol.md);
- [04a contract](personal_daily_strategy_self_attested_personal_log_contract_04a.md);
- [04b validator](../strategies/self_attested_personal_log.py) and its
  [04b tests](../tests/test_self_attested_personal_log.py); and
- [04c store](../strategies/self_attested_personal_log_store.py) and its
  [04c tests](../tests/test_self_attested_personal_log_store.py).

The 2026-07-22 04b/04c acceptance is recorded in
[project memory](project_memory.md#2026-07-22-personal-daily-strategy-self-attested-personal-log-04b04c-independent-acceptance-and-day-end-pause).
The second remediation cutpoint is recorded in
[project memory](project_memory.md#2026-07-23-personal-daily-strategy-self-attested-personal-log-04d-second-remediation-cutpoint).

The following boundaries remain fixed:

| Boundary | Fixed value |
| --- | --- |
| Personal-log mainline | personal_daily_strategy_self_attested_personal_log |
| Namespace | USER_SELF_ATTESTED_PERSONAL_LOG |
| Trust source | USER_SELF_ATTESTED only |
| Assurance | PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY only |
| Record statuses | SELF_ATTESTED, CONSISTENCY_CHECKED, REJECTED, ALREADY_RECORDED only |
| Financial state | code_ready=false; nonzero_daily_amount_allowed=false |
| Confirmed-buy writes | 0 |
| Existing implementation | Reuse accepted 04b and 04c exactly; do not duplicate or alter them |
| Integration | No recommendation, ledger, database, scheduler, Gate, confirmed-buy, evidence, or automatic-action connection |

A positive actual_cash_flow_c is a user-entered descriptive log value. It is
not a recommendation amount, cash-pool debit, execution result, settlement
result, or permission for any financial action.

## 2. Scope, Authorization, And Non-Objectives

04d freezes a future, explicit, manual append boundary and nothing else. The
only possible later implementation entry is the restricted 04e CLI described
in Sections 3 through 9. A later independent reviewer must decide whether
this 04d is ACCEPTED. Until that decision:

- implementation_allowed_now remains false;
- no CLI, UI, list, edit, delete, import, migration, or hash-chain code may be
  written;
- no existing Python code or test may be changed;
- no data, results, database, recommendation, ledger, or Gate surface may be
  touched; and
- no commit or push is authorized.

After and only after independent acceptance reports ACCEPTED, the separately
scoped 04e implementation may begin. That later authorization remains limited
to the frozen personal-log contract. It does not authorize confirmed-buy
writes, financial execution, a nonzero daily recommendation, Gate changes,
code_ready=true, or an automatic caller.

The following are explicitly outside 04d and 04e unless separately designed
and authorized:

- stdin, environment, configuration, default paths, prompts with defaults, and
  implicit process facts as event sources;
- list, view, search, filter, export, edit, delete, amendment, migration,
  import, batch conversion, cross-log merge, or repair;
- recommendation, portfolio, ledger, database, scheduler, dashboard,
  confirmed-buy, receipt verification, cash-pool, settlement, or Gate
  behavior; and
- hash-chain creation, Stage-4 evidence, verifier, registry, network access,
  fetch, backtest, optimization, deployment, commit, or push.

## 3. Only Allowed Future Command And Closed-Input Rules

The only future command shape is:

~~~text
python -m strategies.self_attested_personal_log_cli append \
  --store PATH \
  --event-id VALUE \
  --fund-code VALUE \
  --confirmed-at VALUE \
  --actual-cash-flow-c VALUE \
  --user-attestation-statement VALUE \
  [--user-receipt-reference VALUE] \
  [--balance-before VALUE --balance-after VALUE]
~~~

The command uses one append subcommand and the long options shown above. Every
option is supplied at most once. The store option is required at every
invocation. The two balance options are one optional pair. The pair may be
absent, both options may be present, or one option may be present so that 04b
can reject the incomplete pair.

The parser must fail closed for all of the following:

- stdin input, including piped or redirected transaction data;
- environment variables, configuration files, process time, current working
  directory, or a default store path;
- positional transaction data, unknown options, abbreviated options, or any
  option spelling not shown above;
- a repeated option, including a repeated store option, where the last value
  must never replace the first value;
- JSON or CSV batch import, history conversion, migration, or old-record
  conversion; and
- automatic event_id, timestamp, receipt, balance, fund, amount, attestation,
  recommendation, holding, NAV, or old-record generation.

No command may read a recommendation, balance, position, NAV, receipt, ledger,
database, or old record to complete an invocation. It must not retry a rejected
input with a guessed or altered payload. Unknown, abbreviated, repeated,
extra, or missing arguments are deterministic failures.

An option token with no following value is a parser failure. An empty string
argument is a value and is not the same case. The missing-value case returns
CLI_ARGUMENTS_INVALID, exit 2, does not call 04c, and uses missing_fields=[].
The completely absent required-option case also returns CLI_ARGUMENTS_INVALID
and does not call 04c; its missing_fields list contains the actually absent
canonical field names in the Section 4 order.

For required text fields event_id, fund_code, confirmed_at, and
user_attestation_statement, an empty string or a string containing only ASCII
whitespace remains a present raw value in the submission mapping. The CLI does
not trim it, fill it, or turn it into option absence. The value is passed once
through 04b and 04c, which return STORE_SUBMISSION_INVALID and exit 2. For
event_id, fund_code, and user_attestation_statement, missing_fields is the
field returned by 04b; for confirmed_at, the 04b time reason is returned with
the 04b missing_fields result. An empty receipt is also a present raw value.
It is not silently repaired by the CLI.

The only non-append parser operation is help. The help behavior is fixed in
Section 7 and is not a call to 04b or 04c. No list, edit, delete, import,
migration, or hash-chain subcommand exists in this design.

## 4. Submission Shape, Optional Presence, And JSON Envelope

After command parsing, the adapter constructs the 04b submission mapping using
only the explicit command values. The store path is control input and is not a
submission key. The submission field names and CLI options are:

| CLI option | Submission key | Presence rule |
| --- | --- | --- |
| --event-id | event_id | Required; key is present exactly once |
| --fund-code | fund_code | Required; key is present exactly once |
| --confirmed-at | confirmed_at | Required; original time string is retained |
| --actual-cash-flow-c | actual_cash_flow_c | Required; direct Decimal(raw token) type boundary |
| --user-receipt-reference | user_receipt_reference | Key absent if option absent; key present if option appears |
| --balance-before | balance_before | Key absent if option absent; key present if option appears |
| --balance-after | balance_after | Key absent if option absent; key present if option appears |
| --user-attestation-statement | user_attestation_statement | Required; key is present exactly once |

The canonical output missing_fields identifiers are the submission field names
without leading dashes. The control option is represented as store. They are
ordered as follows when more than one is missing:

~~~text
store, event_id, fund_code, confirmed_at, actual_cash_flow_c,
user_receipt_reference, balance_before, balance_after,
user_attestation_statement
~~~

### 4.1 CLI Submission Mapping

The mapping layer and the persisted JSON layer are separate contracts:

- if user_receipt_reference is absent, its mapping key is absent;
- if user_receipt_reference appears, its original string value is placed in the
  mapping exactly as entered; the CLI does not trim, generate, infer, replace,
  or reinterpret it;
- an empty receipt argument remains a present key with an empty string;
  the tokens null and None remain user-entered strings;
- if both balance options are absent, neither balance key exists in the
  submission mapping;
- if only balance-before appears, only balance_before exists in the mapping and
  04b returns BALANCE_PAIR_INCOMPLETE with balance_after in missing_fields;
- if only balance-after appears, only balance_after exists in the mapping and
  04b returns BALANCE_PAIR_INCOMPLETE with balance_before in missing_fields;
- if both balance options appear, both keys exist in the mapping and both
  original tokens are used; neither value is filled from another source; and
- the CLI never completes a pair, derives a balance, uses an old value, changes
  optional-key presence, trims a text value, or converts an optional value to
  a replacement numeric or text representation.

The only permitted numeric type boundary is Decimal(raw_token) directly from
the original command token because the current 04b public API accepts Decimal
objects. This is not inference, repair, rounding, or autocompletion. A token
that cannot construct Decimal(raw_token) returns CLI_ARGUMENTS_INVALID without
calling 04c. A constructible but non-finite, non-positive, malformed-pair, or
arithmetically inconsistent value is passed once through 04c so the existing
04b/04c result determines the rejection.

### 4.2 04c Persisted JSON Envelope

The 04c fixed _RECORD_FIELDS set always contains user_receipt_reference,
balance_before, and balance_after, whether or not the CLI mapping contained
those keys. After a successful 04c append:

- absent receipt becomes a JSON user_receipt_reference key with JSON null;
- a non-empty receipt becomes that key with its normalized string value;
- an empty receipt mapping key is normalized by 04b to no receipt and is
  persisted as JSON null;
- absent balances become JSON balance_before=null and
  balance_after=null, with both keys present; and
- supplied valid balances become both JSON keys with the persisted plain
  decimal strings.

The two JSON null balance values are not user-entered balances and are not
system-derived balances. JSON null does not constitute balance proof, cash
proof, or external verification. A successful record without a balance pair
is SELF_ATTESTED even though the persisted JSON record contains both balance
keys.

A rejected request creates no new record and leaves the existing store's
original bytes unchanged. An exact replay creates no new record and leaves
the existing store's original bytes unchanged. A failed path, lock, integrity,
or write operation creates no parent, store, lock, or temporary file unless
04c already owned a transient artifact; any owned artifact is cleaned by 04c.

The adapter must reject user fields outside the 04b INPUT_FIELDS contract,
including namespace, status, created_at, written_at, previous_hash,
record_hash, recommendation_amount, cash_debit_id, candidate_id, receipt_proof,
execution_status, or equivalent financial fields.

## 5. Single 04c Call And Local Status Semantics

For an append invocation that passes CLI argument parsing and Section 8 path
preflight, the adapter must call
append_self_attested_submission(original_store_path, submission) exactly once.
It must not call evaluate_self_attested_submission separately. 04c remains the
single persistence entry and invokes the accepted 04b validator while holding
its per-path lock.

The four record statuses have these meanings:

| Situation | Status | Appended | Reason array | Durable effect |
| --- | --- | --- | --- | --- |
| New valid submission without a balance pair | SELF_ATTESTED | true | [] | One personal-log record |
| New valid submission with both balances and exact balance_before - C == balance_after | CONSISTENCY_CHECKED | true | [] | One personal-log record |
| Exact replay under the current 04b canonical payload | ALREADY_RECORDED | false | [] | No file-byte change |
| Any rejected CLI, 04b, or 04c operation | REJECTED | false | One or more fixed reason codes | Zero event writes |

Exact replay is checked before a cross-event receipt conflict. A same-event
different payload returns an event conflict. No conflict is converted to
ALREADY_RECORDED. CONSISTENCY_CHECKED means only that the submitted decimal
relationship is locally consistent; it does not mean a balance or transaction
was externally confirmed.

The current 04c public result exposes the reason code but no origin context.
STORE_EVENT_ID_CONFLICT can mean either a new submission conflicts with an
existing accepted event_id or the existing JSON store already contains a
duplicate event_id. STORE_RECEIPT_REFERENCE_CONFLICT can mean either a new
submission reuses a receipt reference or the existing JSON store already
contains a duplicate or invalid receipt reference. The CLI cannot reliably
distinguish these origins and must not pre-read or guess them. Both codes are
therefore local store conflicts and always exit 3. A future policy that maps a
new-submission conflict alone to exit 2 requires a separate 04c public reason
change, a new design, and a new acceptance; it must not be guessed in the CLI.

The 04c append sequence remains authoritative:

1. Receive the original path string after Section 8 syntax preflight.
2. Validate the existing parent, target type, and symlink conditions.
3. Acquire the sibling directory lock without waiting, retrying, or stealing.
4. Load UTF-8 JSON and reject malformed, duplicate-key, or invalid content.
5. Revalidate stored records and the new submission through 04b.
6. Serialize the complete envelope to a same-directory temporary file.
7. Flush and fsync the temporary file, then atomically replace the target.
8. Remove only the lock and temporary file owned by this attempt.

04c does not add directory fsync, stale-lock recovery, a journal, a hash chain,
or repair behavior. A crash after replacement and before result delivery can
make the caller's result unknown; an exact replay is the only permitted retry
and returns ALREADY_RECORDED if the append was durable.

## 6. Fixed JSON Output Protocol

Every normal CLI result, including argument, path, 04b, 04c, replay, conflict,
help-rejection, and write-failure results, writes exactly one JSON object line
to stdout. The object contains exactly these fields in exactly this order:

1. schema
2. namespace
3. fact_source
4. assurance
5. status
6. appended
7. external_verification
8. financial_effect
9. reasons
10. missing_fields
11. message_zh

The fixed values and types are:

| Field | Fixed value or type |
| --- | --- |
| schema | PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1 |
| namespace | USER_SELF_ATTESTED_PERSONAL_LOG |
| fact_source | USER_SELF_ATTESTED |
| assurance | PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY |
| status | One of SELF_ATTESTED, CONSISTENCY_CHECKED, REJECTED, ALREADY_RECORDED |
| appended | JSON boolean |
| external_verification | JSON boolean false |
| financial_effect | JSON string NONE |
| reasons | JSON string array |
| missing_fields | JSON string array |
| message_zh | Fixed status-specific string below |

No other status is permitted. In particular, VERIFIED, CONFIRMED, EXECUTED,
SETTLED, and PENDING are not output statuses. The result must not contain the
store path, event id, fund code, amount, balance, receipt, time, attestation
text, traceback, exception type, or any other input value.

The implementation must construct fields in the listed order and use:

~~~text
json.dumps(result, ensure_ascii=False, separators=(",", ":"))
~~~

It must not indent, sort, or add fields. stdout is UTF-8 and contains the one
compact JSON object followed by exactly one LF. Normal stderr is empty. The
same logical result with the same explicit input and store state is
byte-identical, including field order, array order, booleans, and final LF.

In this ASCII design document, the following escaped text denotes the exact
Unicode message value. With ensure_ascii=false, the future UTF-8 output uses
the corresponding Unicode characters:

| Status | Exact message_zh value |
| --- | --- |
| SELF_ATTESTED | \u5df2\u4fdd\u5b58\u4f60\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002 |
| CONSISTENCY_CHECKED | \u5df2\u4fdd\u5b58\u4f60\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff0c\u6240\u586b\u91d1\u989d\u5173\u7cfb\u8ba1\u7b97\u4e00\u81f4\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002 |
| ALREADY_RECORDED | \u76f8\u540c\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\u5df2\u5b58\u5728\uff0c\u672c\u6b21\u672a\u91cd\u590d\u5199\u5165\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002 |
| REJECTED | \u672a\u4fdd\u5b58\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff1b\u8bf7\u6839\u636e\u539f\u56e0\u4ee3\u7801\u68c0\u67e5\u8f93\u5165\u6216\u672c\u5730\u5b58\u50a8\uff0c\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002 |

## 7. Fixed Help, Failure Channels, And Exit Codes

HELP_TEXT is the only normal non-JSON output. The following block is the
complete HELP_TEXT. The block itself is notation; its opening and closing
fence lines are not output. Every content line has no leading indentation and
no trailing spaces. The blank lines are part of the contract. The final
content line is followed by exactly one LF, with no second LF.

~~~text
Usage: python -m strategies.self_attested_personal_log_cli append [OPTIONS]
Command: append

Options:
--store PATH
--event-id VALUE
--fund-code VALUE
--confirmed-at VALUE
--actual-cash-flow-c VALUE
--user-attestation-statement VALUE
--user-receipt-reference VALUE
--balance-before VALUE
--balance-after VALUE
--help
-h

Input:
All event values are explicit command arguments.
No stdin, environment, configuration, or default path is used.

Scope:
A personal self-attested record is not transaction verification.
It does not produce investment advice.
It does not execute buys or sells.
It does not change any Gate.
~~~

The future CLI emits the complete HELP_TEXT as UTF-8 bytes. This Markdown file
is ASCII-only. Any Unicode escape notation used anywhere in this design, such
as \uXXXX, denotes the decoded Unicode code point and must not be emitted as
literal backslash text. No future implementer may choose alternate help
wording, line order, spacing, blank lines, encoding, or dynamic text.

The only four help invocations are exactly:

~~~text
python -m strategies.self_attested_personal_log_cli --help
python -m strategies.self_attested_personal_log_cli -h
python -m strategies.self_attested_personal_log_cli append --help
python -m strategies.self_attested_personal_log_cli append -h
~~~

Each of the four invocations exits 0, writes the identical HELP_TEXT UTF-8
bytes to stdout, writes zero bytes to stderr, does not call 04b or 04c, does
not parse or use business arguments, creates no file, parent directory, lock,
or temporary file, and does not output a JSON result envelope. Exact-byte
tests must compare all four stdout byte strings and all four stderr byte
strings.

The following are not help invocations and are rejected:

~~~text
python -m strategies.self_attested_personal_log_cli help
python -m strategies.self_attested_personal_log_cli append help
python -m strategies.self_attested_personal_log_cli --help --store PATH
python -m strategies.self_attested_personal_log_cli append --help --event-id VALUE
~~~

Any other placement of help, any other help spelling, or any help option mixed
with business arguments returns the normal fixed JSON result with
status=REJECTED, appended=false, reasons=["CLI_ARGUMENTS_INVALID"],
missing_fields=[], exit 2, and empty stderr. It does not call 04c and creates
no file, parent directory, lock, or temporary file. The words help and append
help are not accepted aliases.

The exit code contract is:

| Exit | Conditions |
| --- | --- |
| 0 | SELF_ATTESTED, CONSISTENCY_CHECKED, or ALREADY_RECORDED; also each of the four exact help invocations |
| 1 | Unexpected internal exception in the CLI itself |
| 2 | CLI_ARGUMENTS_INVALID, CLI_STORE_PATH_INVALID, STORE_SUBMISSION_INVALID, and other explicit parser or user-input errors |
| 3 | STORE_PATH_INVALID, STORE_PARENT_INVALID, STORE_PATH_SYMLINK, STORE_PATH_DIRECTORY, STORE_LOCKED, STORE_LOCK_FAILED, STORE_JSON_INVALID, STORE_DUPLICATE_KEY, all other store-integrity reasons, STORE_EVENT_ID_CONFLICT, STORE_RECEIPT_REFERENCE_CONFLICT, STORE_WRITE_FAILED, and every other unknown STORE_* reason |

STORE_EVENT_ID_CONFLICT and STORE_RECEIPT_REFERENCE_CONFLICT are always exit
3, including when 04c maps a new submission conflict and when 04c detects
duplicate or invalid content already present in the JSON store. They are
local store conflicts, not CLI input exceptions. STORE_SUBMISSION_INVALID is
the sole 04c submission-invalid result mapped to exit 2. A REJECTED status
never exits 0.

For CLI_ARGUMENTS_INVALID, stdout is the Section 6 fixed JSON object with
reasons=["CLI_ARGUMENTS_INVALID"]. missing_fields contains the actual missing
canonical CLI fields only for completely absent options; it is [] for missing
values, unknown, abbreviated, repeated, extra, malformed, or help-mixed
argument failures. For CLI_STORE_PATH_INVALID, missing_fields is always [] and
reasons is exactly ["CLI_STORE_PATH_INVALID"]. For STORE_SUBMISSION_INVALID,
missing_fields is copied from the 04b/04c result and is never guessed by the
CLI.

For exit 2 and exit 3, the normal fixed JSON result is written to stdout and
stderr is empty. An unexpected internal exception is different: stdout is empty
and stderr contains exactly the following ASCII line, including its final LF,
with no exception detail:

~~~text
SELF_ATTESTED_PERSONAL_LOG_CLI_INTERNAL_ERROR
~~~

The internal-error exit is 1. No traceback, exception class, path, input,
attestation, or sensitive value is written to either channel.

### 7.1 Source-Accurate Reason Mapping

The following 04b codes are extracted from the current
strategies/self_attested_personal_log.py source:

| Source | Actual source reason | 04c result or CLI handling | Exit |
| --- | --- | --- | --- |
| 04b | SUBMISSION_NOT_MAPPING | STORE_SUBMISSION_INVALID when passed through 04c | 2 |
| 04b | UNKNOWN_INPUT_FIELD | STORE_SUBMISSION_INVALID when passed through 04c | 2 |
| 04b | REQUIRED_FIELD_MISSING | STORE_SUBMISSION_INVALID when passed through 04c; parser omissions use CLI_ARGUMENTS_INVALID | 2 |
| 04b | REQUIRED_FIELD_INVALID | STORE_SUBMISSION_INVALID | 2 |
| 04b | CONFIRMED_AT_INVALID | STORE_SUBMISSION_INVALID for a new submission | 2 |
| 04b | CONFIRMED_AT_TIMEZONE_MISSING | STORE_SUBMISSION_INVALID for a new submission | 2 |
| 04b | ACTUAL_CASH_FLOW_C_INVALID | STORE_SUBMISSION_INVALID | 2 |
| 04b | ACTUAL_CASH_FLOW_C_NOT_POSITIVE | STORE_SUBMISSION_INVALID | 2 |
| 04b | RECEIPT_REFERENCE_INVALID | STORE_SUBMISSION_INVALID | 2 |
| 04b | BALANCE_PAIR_INCOMPLETE | STORE_SUBMISSION_INVALID; missing_fields contains the absent pair member | 2 |
| 04b | BALANCE_VALUE_INVALID | STORE_SUBMISSION_INVALID | 2 |
| 04b | BALANCE_ARITHMETIC_MISMATCH | STORE_SUBMISSION_INVALID | 2 |
| 04b | EXISTING_RECORDS_INVALID | STORE_RECORD_INVALID when passed through 04c | 3 |
| 04b | EXISTING_RECORD_INVALID | STORE_RECORD_INVALID when passed through 04c | 3 |
| 04b | EVENT_ID_CONFLICT | STORE_EVENT_ID_CONFLICT | 3 |
| 04b | RECEIPT_REFERENCE_CONFLICT | STORE_RECEIPT_REFERENCE_CONFLICT | 3 |
| 04b | REJECTED fallback | STORE_SUBMISSION_INVALID; this is a source fallback, not a new CLI reason | 2 |

The following STORE_* codes are extracted from the current
strategies/self_attested_personal_log_store.py source:

| Store category | Actual 04c reason codes | Exit |
| --- | --- | --- |
| Path | STORE_PATH_INVALID, STORE_PARENT_INVALID, STORE_PATH_SYMLINK, STORE_PATH_DIRECTORY | 3 |
| Lock | STORE_LOCKED, STORE_LOCK_FAILED | 3 |
| JSON and root | STORE_JSON_INVALID, STORE_DUPLICATE_KEY, STORE_ROOT_FIELDS_INVALID, STORE_FORMAT_ID_INVALID, STORE_FORMAT_VERSION_INVALID, STORE_NAMESPACE_INVALID, STORE_RECORDS_INVALID | 3 |
| Existing record shape | STORE_RECORD_FIELDS_INVALID, STORE_RECORD_NAMESPACE_INVALID, STORE_RECORD_STATUS_INVALID, STORE_RECORD_FIELD_INVALID, STORE_DECIMAL_INVALID, STORE_TIME_INVALID, STORE_RECORD_INVALID | 3 |
| Submission validation | STORE_SUBMISSION_INVALID | 2 |
| Local store conflicts | STORE_EVENT_ID_CONFLICT, STORE_RECEIPT_REFERENCE_CONFLICT | 3 |
| Write | STORE_WRITE_FAILED | 3 |
| Source fallback | STORE_INVALID | 3 |

Every current source reason is represented above. A future STORE_* value not
listed in the table fails closed to exit 3, status REJECTED, appended=false,
reasons containing that exact reason, missing_fields=[], and the fixed rejected
message. The design does not claim any other source reason.
CLI_ARGUMENTS_INVALID and CLI_STORE_PATH_INVALID are future CLI-boundary
reasons, not 04b or 04c source reasons.

## 8. Windows Local Path Preflight And 04c Ownership

The future CLI must require store explicitly and exactly once. Before its
single 04c call, the path value must satisfy all of these syntax predicates:

- it is a non-empty string;
- it is a Windows local-drive absolute path beginning with one ASCII drive
  letter, one colon, and one root separator, such as D:\ or D:/;
- the path has no additional colon after the drive prefix;
- it is not relative, drive-relative, UNC, network-share, URL, or device
  namespace syntax, including \\?\ and \\.\ forms;
- after the root separator, every path component is non-empty and is neither
  . nor ..;
- the final component is exactly
  self_attested_personal_log.json under Windows case-insensitive filename
  comparison; and
- a final component with trailing spaces, trailing dots, an extra extension,
  a changed name, or a similar name is rejected.

Repeated separators create an empty component and are rejected. A colon in a
directory or filename component is rejected to prevent alternate data streams.
The fixed final filename prevents direct selection of positions.db, trading.db,
CSV, or another differently named financial file. This is the complete CLI
syntax policy. It is not a separate known-file or directory whitelist, and no
reserved-path policy is added.

The accepted path examples are:

- D:\personal\self_attested_personal_log.json
- d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON

Both examples are accepted. The second example is accepted solely because the
final filename comparison is case-insensitive; no implementation may label one
of these examples rejected. Distinct rejected examples are:

- D:\personal\self_attested_personal_log.bak
- D:\personal\other.json
- D:personal\self_attested_personal_log.json
- \\server\share\self_attested_personal_log.json

All syntax failures above produce:

~~~text
status=REJECTED
appended=false
reasons=["CLI_STORE_PATH_INVALID"]
missing_fields=[]
exit=2
stdout=one fixed JSON line
stderr=empty
~~~

The rejected path is never echoed. After syntax preflight succeeds, the CLI
passes the original path string byte-for-byte as its path argument to 04c. It
does not call resolve, abspath, normcase, strip, separator repair, or any other
path rewrite.

04c alone remains responsible for:

- existing-parent validation and target type validation;
- target and parent symlink or reparse-point handling available to its platform
  implementation;
- STORE_PATH_INVALID, STORE_PARENT_INVALID, STORE_PATH_SYMLINK, and
  STORE_PATH_DIRECTORY;
- UTF-8 JSON integrity, duplicate keys, envelope and record validation;
- the sibling lock, temporary file, flush, fsync, cleanup, and atomic replace;
  and
- zero-write behavior for rejected, replayed, corrupt, locked, and failed
  operations.

The path failure fixtures have these fixed outcomes:

| Condition | 04c reason | Exit | Parent/store/lock/temp behavior |
| --- | --- | --- | --- |
| Parent directory does not exist | STORE_PATH_INVALID | 3 | No parent directory, store, lock, or temporary file is created |
| Parent path exists but is a regular file or another non-directory | STORE_PARENT_INVALID | 3 | Existing file bytes remain unchanged; no lock or temporary file is created |
| Target is an existing directory | STORE_PATH_DIRECTORY | 3 | Target and unrelated bytes remain unchanged; no write |
| Target is an existing symlink | STORE_PATH_SYMLINK | 3 | Target and unrelated bytes remain unchanged; no write |
| Target exists but is not a regular file | STORE_PATH_INVALID | 3 | Target and unrelated bytes remain unchanged; no write |

Thus a syntactically valid path that 04c rejects is a 04c STORE_* result and
exits 3. The CLI does not create a parent directory or target file. The current
04c directory durability and stale-lock limitations remain documented in
Section 9.

## 9. Financial Isolation And Residual Risk

The future command and the reused modules must remain mechanically isolated:

| Surface | Required 04d boundary |
| --- | --- |
| Recommendation and daily strategy | No import, lookup, output, amount, score, candidate, eligibility, or permission flow |
| Ledger, trades, positions, holdings, database, and CSV | No read, import, conversion, adapter, migration, or write |
| Receipt, authority, cash-pool, and confirmed-buy paths | No shared verifier, registry, artifact, debit, evidence, promotion, or confirmation |
| Scheduler, UI, dashboard, and automatic caller | No existing connection, scheduling, background invocation, or click-as-event behavior |
| Gate and readiness flags | No read-modify-write, unlock, code_ready change, nonzero_daily_amount_allowed change, or permission change |
| Data, results, network, backtest, and optimization | No access, fetch, artifact, calculation, or execution |

The following interpretations are expressly forbidden:

- a personal record does not prove that a real purchase occurred;
- a receipt string is not a verified receipt;
- a balance value is not an authoritative balance;
- a JSON null balance is not a balance proof, cash proof, or external
  verification;
- CONSISTENCY_CHECKED is not external confirmation or platform verification;
- the CLI does not produce a recommendation or investment advice;
- the CLI does not change a cash pool or cash availability;
- the CLI cannot set code_ready=true;
- a positive actual_cash_flow_c remains a user-entered personal-log fact and
  does not allow a nonzero daily recommendation;
- the CLI cannot write a confirmed-buy event, change a Gate, or execute a trade;
  and
- no record or CLI success can authorize an automatic buy, sell, settlement,
  rebalance, or T-trading action.

Residual risks that do not change the financial Gate are:

- the JSON file is a local plaintext personal record;
- no encryption, identity authentication, or multi-user permission model is
  provided;
- host file permissions are the responsibility of the user's environment;
- hash chain is not implemented;
- directory fsync and stale-lock recovery remain known 04c boundaries;
- Windows symlink fixtures can be skipped when host permissions do not allow
  symlink creation; and
- none of these risks raises or lowers any financial Gate, recommendation
  permission, code_ready flag, or confirmed-buy state.

## 10. D04 Future Implementation Test Matrix

The following matrix is a binding implementation checklist. Every row names the
input, whether 04c is called, the optional keys in the submission mapping, the
optional keys in a persisted JSON record, status, appended value, reason, exit,
stdout, stderr, and file side effect. A parameterized row requires one
independent fixture for every listed variant. IDs are unique and there are
exactly D04-01 through D04-50.

| ID | Input | 04c call | Submission mapping optional keys | Persisted JSON optional keys | Status | Appended | Reason | Exit | stdout | stderr | File side effect |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| D04-01 | Minimal valid append with all five required event options, no receipt, no balances, and a syntactically valid existing-parent path | yes, once | receipt absent; balance_before absent; balance_after absent | new record has user_receipt_reference=null, balance_before=null, balance_after=null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | create one valid envelope; no lock or temp remains |
| D04-02 | Valid append with a non-empty receipt and both balances satisfying before - C == after | yes, once | receipt present; balance_before present; balance_after present | new record has receipt string and both plain decimal balance strings | CONSISTENCY_CHECKED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | append one record; no lock or temp remains |
| D04-03 | Exact replay of D04-01 with identical 04b canonical payload | yes, once | receipt absent; balance_before absent; balance_after absent | no new record; existing record retains receipt=null and both balance=null keys | ALREADY_RECORDED | false | [] | 0 | exact Section 6 compact JSON line and one LF | empty | existing file bytes and record count unchanged |
| D04-04 | Same event_id with one changed field in separate fixtures: amount, fund, time, attestation, receipt, or balance | yes, once per fixture | receipt absent for amount/fund/time/attestation/balance fixtures and present for the changed-receipt fixture; both balance keys present only for the changed-balance fixture | no new record; existing JSON optional keys and bytes unchanged | REJECTED | false | ["STORE_EVENT_ID_CONFLICT"] | 3 | exact Section 6 compact JSON line and one LF | empty | no record write and no original-byte change |
| D04-05 | New event_id reusing a non-empty receipt reference already attached to another event | yes, once | receipt present; balance_before absent; balance_after absent | no new record; existing JSON optional keys and bytes unchanged | REJECTED | false | ["STORE_RECEIPT_REFERENCE_CONFLICT"] | 3 | exact Section 6 compact JSON line and one LF | empty | no record write and no original-byte change |
| D04-06 | Required store option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["store"] and one LF | empty | no file, parent, lock, or temp |
| D04-07 | Required event-id option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["event_id"] and one LF | empty | no 04c call and no file change |
| D04-08 | Required fund-code option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["fund_code"] and one LF | empty | no 04c call and no file change |
| D04-09 | Required confirmed-at option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["confirmed_at"] and one LF | empty | no 04c call and no file change |
| D04-10 | Required actual-cash-flow-c option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["actual_cash_flow_c"] and one LF | empty | no 04c call and no file change |
| D04-11 | Required user-attestation-statement option completely absent | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=["user_attestation_statement"] and one LF | empty | no 04c call and no file change |
| D04-12 | Each allowed option repeated once in separate fixtures: store, event-id, fund-code, confirmed-at, actual-cash-flow-c, user-attestation-statement, receipt, balance-before, and balance-after | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | no 04c call; no last-value overwrite; no file change |
| D04-13 | Unknown long option after an otherwise complete invocation | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | no 04c call and no file change |
| D04-14 | Every abbreviated option form, including --sto, --event, --fund, and other unique-prefix forms | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | no 04c call and no file change |
| D04-15 | Extra positional value after a complete named invocation | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | no 04c call and no file change |
| D04-16 | Two isolated new-store fixtures: receipt option absent; receipt option present with a non-empty raw string; no balances in either fixture | yes, once per fixture | absent case: receipt absent, balance_before absent, balance_after absent; present case: receipt present, balance_before absent, balance_after absent | absent case: receipt=null and both balance keys=null; present case: receipt string and both balance keys=null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | one record per fixture; lock and temp absent after return |
| D04-17 | Three isolated new-store fixtures: receipt value is empty string, literal null, or literal None | yes, once per fixture | receipt present with the exact raw value; balance_before absent; balance_after absent | empty string case: receipt=null; literal null case: receipt="null"; literal None case: receipt="None"; both balance keys=null in all cases | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | one record per fixture; no rejection write |
| D04-18 | Both balance options absent on a new valid submission | yes, once | receipt absent; balance_before absent; balance_after absent | persisted JSON contains receipt key with null and both balance keys with null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | one record; lock and temp absent; JSON balance keys are present |
| D04-19 | Only balance-before is supplied with a valid required submission | yes, once | receipt absent; balance_before present; balance_after absent | no new record; no new optional keys; existing bytes unchanged | REJECTED | false | ["STORE_SUBMISSION_INVALID"] with missing_fields=["balance_after"] from 04b | 2 | fixed JSON with the 04b missing field and one LF | empty | zero event writes; original bytes unchanged |
| D04-20 | Only balance-after is supplied with a valid required submission | yes, once | receipt absent; balance_before absent; balance_after present | no new record; no new optional keys; existing bytes unchanged | REJECTED | false | ["STORE_SUBMISSION_INVALID"] with missing_fields=["balance_before"] from 04b | 2 | fixed JSON with the 04b missing field and one LF | empty | zero event writes; original bytes unchanged |
| D04-21 | Both balances are supplied and exact before - C == after | yes, once | receipt absent; balance_before present; balance_after present | new record contains receipt=null and both plain decimal balance strings | CONSISTENCY_CHECKED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | append one record; no lock or temp remains |
| D04-22 | Constructible decimal tokens including scale variants and exponent tokens, with amount-only and exact-balance fixtures | yes, once per constructible fixture | receipt absent; amount-only fixture has both balance keys absent; pair fixture has both balance keys present | amount-only record has receipt=null and both balances=null; pair record has receipt=null and both plain decimal strings | SELF_ATTESTED for amount-only fixtures; CONSISTENCY_CHECKED for exact-pair fixtures | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | no float conversion, rounding, tolerance, or inferred value |
| D04-23 | Decimal token for actual cash flow or a balance that cannot construct Decimal(raw token) | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | no 04c call and no file change |
| D04-24 | Time token with explicit +08:00, Z, or another explicit offset, one isolated new-store fixture per case without balances | yes, once per fixture | receipt absent; balance_before absent; balance_after absent | new record has receipt=null and both balance keys=null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | one record per fixture; original time string reaches 04b |
| D04-25 | Time token without timezone or with malformed ISO text | yes, once | receipt absent; balance_before absent; balance_after absent | no new record; existing JSON optional keys and bytes unchanged | REJECTED | false | ["STORE_SUBMISSION_INVALID"] | 2 | fixed JSON with missing_fields=[] and one LF | empty | zero event writes |
| D04-26 | Required event data is omitted and no stdin, environment, configuration, cwd default, or default store path is supplied as a replacement | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed JSON with missing_fields for the absent explicit options and one LF | empty | no implicit read or write; no file change |
| D04-27 | Minimal valid invocation with a spy on the 04c path argument and an isolated new store | yes, once | receipt absent; balance_before absent; balance_after absent | new record has receipt=null and both balance keys=null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | spy sees the exact original path string; no normalized replacement |
| D04-28 | Empty store value, relative path, and drive-relative paths such as logs\self_attested_personal_log.json and D:logs\self_attested_personal_log.json | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call; no file, lock, or temp |
| D04-29 | UNC and network-share forms such as \\server\share\self_attested_personal_log.json | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-30 | Device forms \\?\D:\... and \\.\D:\... plus URL syntax | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-31 | Missing drive root, wrong drive prefix, or more than one drive colon | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-32 | Extra colon after drive prefix, including an alternate-data-stream form | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-33 | Empty component from repeated separators, component . or component .. | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-34 | Final filename has trailing space, trailing dot, extra extension, similar spelling, or non-json name | no | mapping not constructed | no new JSON record and no optional key write | REJECTED | false | ["CLI_STORE_PATH_INVALID"] | 2 | fixed JSON with rejected path omitted and one LF | empty | no 04c call and no file change |
| D04-35 | Two isolated valid local-drive paths using D:\ and D:/ with the exact case-insensitive final filename from Section 8 | yes, once per fixture | receipt absent; balance_before absent; balance_after absent | each new record has receipt=null and both balance keys=null | SELF_ATTESTED | true | [] | 0 | exact Section 6 compact JSON line and one LF | empty | original path string reaches 04c; owned artifacts are cleaned |
| D04-36 | Syntactically valid path whose parent directory does not exist | yes, once | receipt absent; balance_before absent; balance_after absent | no new JSON record and no optional key write | REJECTED | false | ["STORE_PATH_INVALID"] | 3 | fixed JSON with one LF | empty | no parent creation; no store, lock, or temp |
| D04-37 | Syntactically valid path whose parent path exists as a regular file or other non-directory | yes, once | receipt absent; balance_before absent; balance_after absent | no new JSON record and no optional key write | REJECTED | false | ["STORE_PARENT_INVALID"] | 3 | fixed JSON with one LF | empty | parent file bytes unchanged; no lock or temp |
| D04-38 | Existing target directory, target symlink, or target non-regular file in separate fixtures | yes, once per fixture | receipt absent; balance_before absent; balance_after absent | no new JSON record and no optional key write | REJECTED | false | ["STORE_PATH_DIRECTORY"] for directory; ["STORE_PATH_SYMLINK"] for symlink; ["STORE_PATH_INVALID"] for other non-regular target | 3 | fixed JSON with one LF | empty | target and unrelated bytes unchanged; no write |
| D04-39 | Independent corrupt-store fixtures: malformed JSON; duplicate JSON key; wrong root field; wrong format id; wrong format version; wrong namespace; records not a list; wrong record fields; wrong record namespace; wrong record status; wrong record field type; invalid decimal; invalid stored time; invalid stored record; duplicate stored event_id; duplicate or invalid stored receipt | yes, once per fixture | complete explicit mapping; receipt absent; balance_before absent; balance_after absent | no new record; existing corrupt or conflicting JSON bytes unchanged; no new optional keys | REJECTED | false | malformed JSON=STORE_JSON_INVALID; duplicate JSON key=STORE_DUPLICATE_KEY; wrong root=STORE_ROOT_FIELDS_INVALID; wrong format id=STORE_FORMAT_ID_INVALID; wrong version=STORE_FORMAT_VERSION_INVALID; wrong namespace=STORE_NAMESPACE_INVALID; records not list=STORE_RECORDS_INVALID; wrong record fields=STORE_RECORD_FIELDS_INVALID; wrong record namespace=STORE_RECORD_NAMESPACE_INVALID; wrong record status=STORE_RECORD_STATUS_INVALID; wrong record field=STORE_RECORD_FIELD_INVALID; invalid decimal=STORE_DECIMAL_INVALID; invalid stored time=STORE_TIME_INVALID; invalid stored record=STORE_RECORD_INVALID; duplicate event_id=STORE_EVENT_ID_CONFLICT; duplicate or invalid receipt=STORE_RECEIPT_REFERENCE_CONFLICT | 3 | exact Section 6 compact JSON line and one LF | empty | no record write; original bytes unchanged |
| D04-40 | Existing sibling lock or lock creation failure in separate fixtures | yes, once per fixture | complete explicit mapping; receipt absent; balance_before absent; balance_after absent | no new record; existing JSON optional keys and bytes unchanged | REJECTED | false | ["STORE_LOCKED"] for existing lock; ["STORE_LOCK_FAILED"] for lock creation failure | 3 | exact Section 6 compact JSON line and one LF | empty | pre-existing lock is preserved; no retry or steal; no temp residue |
| D04-41 | Forced temporary-file write or atomic replace failure | yes, once | complete explicit mapping; receipt absent; balance_before absent; balance_after absent | no new record; existing JSON optional keys and bytes unchanged | REJECTED | false | ["STORE_WRITE_FAILED"] | 3 | exact Section 6 compact JSON line and one LF | empty | original valid bytes preserved; owned temp and lock cleaned |
| D04-42 | Four isolated output cases: new record without balances, new record with valid balances, exact replay, and a missing event-id option | yes for append and replay cases; no for the missing event-id parser case | no-balance cases: receipt absent and both balance keys absent; balance case: receipt present and both balance keys present; parser case: mapping not constructed | success without balances has receipt=null and both balance=null; balance success has receipt string and both balance strings; replay and parser rejection have no new record | SELF_ATTESTED, CONSISTENCY_CHECKED, ALREADY_RECORDED, or REJECTED | true for the two new records; false for replay and rejection | [] for the three non-rejected cases; ["CLI_ARGUMENTS_INVALID"] for the missing event-id parser case | 0 for the three non-rejected cases; 2 for the parser case | one compact JSON line with exact Section 6 fields, order, types, reasons, missing_fields, and one LF | empty | only the two successful new-record cases append; replay and parser rejection preserve bytes |
| D04-43 | Four status message cases covering SELF_ATTESTED, CONSISTENCY_CHECKED, ALREADY_RECORDED, and REJECTED | yes for append or replay cases; no for parser rejection | SELF_ATTESTED: receipt absent and both balance keys absent; CONSISTENCY_CHECKED: receipt present and both balance keys present; ALREADY_RECORDED: receipt absent and both balance keys absent; REJECTED parser case: mapping not constructed | SELF_ATTESTED: receipt=null and both balance=null; CONSISTENCY_CHECKED: receipt string and both balance strings; ALREADY_RECORDED: no new record; REJECTED: no new record | each of the four allowed statuses | true only for SELF_ATTESTED and CONSISTENCY_CHECKED | [] for the first three; ["CLI_ARGUMENTS_INVALID"] for the parser rejection | 0 for the first three; 2 for the parser rejection | exact fixed message_zh value from Section 6, one JSON line, one LF | empty | no extra fields or input values; rejection has zero writes |
| D04-44 | Each of the four exact help invocations in Section 7 | no | mapping not constructed | no JSON record and no optional key write | no record status; help is a non-JSON operation | false | no reason | 0 | exact HELP_TEXT bytes; identical across all four invocations; no JSON envelope | empty bytes | no file, parent, lock, or temp |
| D04-45 | Rejected help forms: root help word, append help word, help with store argument, and help with append business argument | no | mapping not constructed | no JSON record and no optional key write | REJECTED | false | ["CLI_ARGUMENTS_INVALID"] | 2 | fixed Section 6 JSON with reasons=["CLI_ARGUMENTS_INVALID"], missing_fields=[], and one LF | empty | no 04c call; no file, parent, lock, or temp |
| D04-46 | Injected unexpected exception at the CLI boundary before any append call | no further 04c call | mapping not constructed | no JSON record and no optional key write | no JSON status; internal failure is not a record status | not emitted | no reason in stdout | 1 | empty bytes | exact SELF_ATTESTED_PERSONAL_LOG_CLI_INTERNAL_ERROR line and one LF | no file effect and no traceback |
| D04-47 | Independent fixtures for --event-id, --fund-code, --confirmed-at, --actual-cash-flow-c, and --user-attestation-statement with no value; each required option completely missing; event-id, fund-code, confirmed-at, and user-attestation-statement as empty strings and ASCII-whitespace strings; and --balance-before or --balance-after with no value | no for missing-value and missing-option fixtures; yes, once for empty or whitespace required-text fixtures | missing-value or missing-option fixture: mapping not constructed; empty or whitespace event_id, fund_code, confirmed_at, or user_attestation_statement: the corresponding key is present with its exact raw value; balance no-value fixture: mapping not constructed | no new record and no optional key write for every rejection fixture | REJECTED | false | missing value or missing option: ["CLI_ARGUMENTS_INVALID"]; empty or whitespace event_id, fund_code, or user_attestation_statement: ["STORE_SUBMISSION_INVALID"] with that field in 04b missing_fields; empty or whitespace confirmed_at: ["STORE_SUBMISSION_INVALID"] with the 04b time reason and 04b missing_fields | 2 | fixed JSON with one LF; missing-field list is [] only for missing-value cases and is source-derived for every 04b rejection | empty | no event write; no silent trim, fill, or conversion of whitespace |
| D04-48 | Every rejection class: CLI_ARGUMENTS_INVALID, CLI_STORE_PATH_INVALID, STORE_SUBMISSION_INVALID, all listed store integrity reasons, both conflict reasons, STORE_WRITE_FAILED, and an unknown STORE_* reason | no for CLI parser/path preflight; yes, once for every 04c result fixture | parser/path fixture: mapping not constructed; 04c fixture: complete explicit mapping with receipt and balance keys present only when supplied by that fixture | no new record for every rejection; existing JSON optional keys and bytes unchanged | REJECTED | false | CLI_ARGUMENTS_INVALID or CLI_STORE_PATH_INVALID exit 2; STORE_SUBMISSION_INVALID exit 2; STORE_EVENT_ID_CONFLICT, STORE_RECEIPT_REFERENCE_CONFLICT, every other listed STORE_* and unknown STORE_* exit 3 | 2 for the two CLI reasons and STORE_SUBMISSION_INVALID; 3 for both conflicts and every other STORE_* reason | exact Section 6 compact JSON line with the exact reason and source-derived missing_fields | empty | zero event writes; no parser/path artifacts; 04c-owned artifacts cleaned |
| D04-49 | Exact replay after a completed append with file bytes captured before replay | yes, once | receipt absent; balance_before absent; balance_after absent | no new record; existing record retains receipt=null and both balance=null keys | ALREADY_RECORDED | false | [] | 0 | byte-identical Section 6 compact JSON line and one LF | empty | replay file bytes unchanged; no new temp or lock remains |
| D04-50 | Success snapshot plus independent parser, syntax-path, submission, event-conflict, receipt-conflict, integrity, and write-failure snapshots | yes for the successful append and 04c failure fixtures; no for parser and syntax-path fixtures | success: receipt absent and both balance keys absent; parser/path: mapping not constructed; 04c failures: complete explicit mapping with receipt and balance keys exactly as supplied | success: new record has receipt=null and both balance=null; every failure: no new record and existing JSON optional keys unchanged | SELF_ATTESTED for success; REJECTED for every failure | true for success; false for every failure | success=[]; parser=CLI_ARGUMENTS_INVALID; syntax path=CLI_STORE_PATH_INVALID; submission=STORE_SUBMISSION_INVALID; event conflict=STORE_EVENT_ID_CONFLICT; receipt conflict=STORE_RECEIPT_REFERENCE_CONFLICT; integrity=STORE_JSON_INVALID; write=STORE_WRITE_FAILED | 0 for success; 2 for parser, syntax path, and submission; 3 for event conflict, receipt conflict, integrity, and write | exact Section 6 JSON line and one LF for append branches | empty | no lock or temp residue after a completed attempt; pre-existing lock and original bytes preserved |

The matrix contains no implementation for list, edit, delete, import, migration,
hash chain, recommendation, ledger, database, scheduler, Gate, confirmed-buy,
Stage-4 evidence, backtest, optimization, deployment, or production behavior.
The future 04e test suite must run these fixtures and the unchanged focused
04b/04c suites within its own separately authorized implementation unit.

## 11. Second Remediation Closure And Readiness

The second independent re-verification findings are closed as follows:

| Finding | Repair in this document |
| --- | --- |
| Same reason from new submission and corrupt store had conflicting exits | Sections 5 and 7 state that the current public 04c API has no origin context; STORE_EVENT_ID_CONFLICT and STORE_RECEIPT_REFERENCE_CONFLICT are local store conflicts and always exit 3. |
| CLI optional mapping was confused with persisted JSON | Section 4 separates the mapping layer from the fixed 04c envelope; absent balance keys in the mapping become two persisted JSON keys with null values; null is not proof. |
| Missing-parent reason was inconsistent with 04c | Section 8 and D04-36 use STORE_PATH_INVALID for a missing parent; D04-37 independently uses STORE_PARENT_INVALID for an existing parent file; both exit 3 with zero creation. |
| Help and parser failure behavior was incomplete | Section 7 freezes one HELP_TEXT, four exact invocations, exact stdout bytes, UTF-8 behavior, no side effects, rejected help forms, and exit-2 missing-value, missing-option, empty-text, and whitespace rules. |

The final readiness result is:

~~~text
document_phase=DESIGN_ONLY
implementation_allowed_now=false
implementation_ready=pending_independent_acceptance
readiness_status=finalized_pending_independent_reacceptance
personal_log_mainline=04d_repaired_second_finalized_pending_independent_reacceptance
04e_start_condition=independent_04d_status_ACCEPTED
~~~

This is finalized for submission to an independent 04d reacceptance review.
It is not ACCEPTED. The current executor must stop at this document and must
not write 04e.

## 12. Reference, Status, And Worktree Audit Contract

Before independent acceptance, the reviewer must verify:

- every relative Markdown link in this file resolves to an existing target;
- every Section reference points to an existing Section 1 through Section 13;
- D04-01 through D04-50 are unique;
- the status set is exactly SELF_ATTESTED, CONSISTENCY_CHECKED, REJECTED,
  ALREADY_RECORDED;
- every reason code claimed as a source reason appears in the 04b or 04c
  source mapping in Section 7.1;
- every reason has one final exit mapping; the two conflict reasons are not
  exit-2 exceptions;
- the two mapping and persisted-envelope layers agree with the current 04c
  _RECORD_FIELDS behavior;
- the four help invocation lines and HELP_TEXT are exact and all other help
  forms are rejected;
- accepted and rejected Windows examples have no duplicate label and the
  case-insensitive filename rule is consistent;
- accepted, implemented, authorized, pending, finalized, and rejected words
  are read in their explicit context and do not promote 04d to ACCEPTED;
- the pre-second-remediation candidate SHA-256 was
  c15fe9c0daf9b3cf929f28d03f3738f5539fe21005c46e737bbb2fc89520f0f3 and the
  repaired file hash differs;
- the following files remain byte-identical to their accepted baselines:
  docs/personal_daily_strategy_self_attested_personal_log_contract_04a.md;
  strategies/self_attested_personal_log.py;
  strategies/self_attested_personal_log_store.py;
  tests/test_self_attested_personal_log.py; and
  tests/test_self_attested_personal_log_store.py; and
- this docs-only execution does not stage, commit, push, write data/results, or
  change a database.

The broad dirty worktree is pre-existing scope. Only this file and
docs/project_memory.md are permitted to change in the remediation unit.

## 13. Explicit Handoff And Non-Authorization

The only next action for this unit is independent re-verification of repaired
04d. The independent reviewer, not this executor, may issue ACCEPTED. Until
then:

~~~text
personal_log_mainline=04d_repaired_second_finalized_pending_independent_reacceptance
confirmed_buy_mainline=blocked
code_ready=false
nonzero_daily_amount_allowed=false
real_confirmed_buy_writes=0
implementation_allowed_now=false
~~~

No self-attested result may be presented as verified, confirmed, executed,
settled, receipt-proven, cash-proven, or investment advice. No personal-log
record may drive a recommendation, amount, permission, Gate, candidate,
confirmed-buy, ledger, trade, database, scheduler, UI, or automatic action.
