# Personal Research Frontend Manual Confirmation Contract Review 05b

- `execution_unit`: `personal_research_frontend_manual_confirmation_05b_contract_review`
- `review_scope`: docs-only contract review and 05a revision
- `status`: `FINALIZED`
- `implementation`: not performed
- `memory_update`: not performed; `docs/project_memory.md` is outside scope

## 1. User Choice Applied

The user's choice 1 is now explicit in 05a: the first version does not collect,
send, persist, or test NAV/price, `nav_or_price`, `shares`, or transaction
quantity fields. Any future addition requires separate authorization and a
versioned 04b/04c-compatible contract. `share_class` remains required in the
research candidate snapshot as a fund share-class label; it is not a
transaction quantity and is not a 04b personal-record field.

The first-version personal record is restricted to the current 04b
`INPUT_FIELDS`:

`event_id`, `fund_code`, `confirmed_at`, `actual_cash_flow_c`,
`user_receipt_reference`, `balance_before`, `balance_after`, and
`user_attestation_statement`.

The required subset is `event_id`, `fund_code`, `confirmed_at`,
`actual_cash_flow_c`, and `user_attestation_statement`. The balance fields are
an optional pair. `candidate_amount` remains a read-only research value, must
not be prefilled, and must never replace `actual_cash_flow_c`.

## 2. Actual 05a Revisions

- Snapshot schema: clarified the meaning of `share_class` and preserved it;
  changed the example reason so it cannot be read as an objective optimum or
  trading instruction.
- Adoption and record flow: made external manual purchase completion a
  prerequisite for the personal-record request; adoption alone remains
  non-recording and never calls 04c.
- Personal-record API: enumerated the exact `INPUT_FIELDS` and
  `REQUIRED_FIELDS`, and kept `recommendation_id` as response context only.
- Error contract: removed the unsupported-field error; documented the API
  grouping for 04c integrity failures while retaining exact nested 04c reason
  codes such as `STORE_JSON_INVALID`, `STORE_DUPLICATE_KEY`, and record-field
  errors.
- 04b/04c reuse: clarified direct use of the two public functions, optional
  value normalization, rejection before append, replay/conflict preservation,
  atomic write failure behavior, and no repair or fallback writes.
- First-version boundary: replaced the former compatibility section with an
  explicit exclusion rule; removed unsupported-field rows from the failure
  matrix and future test matrix; removed the old handoff ambiguity.
- Whitelist and reconciliation: made any future record-field extension a
  separately authorized review rather than an implementation requirement in
  the first version.

## 3. Source Symbol Cross-Check

Reviewed `strategies/self_attested_personal_log.py`:

- `INPUT_FIELDS` matches the eight-field mapping above.
- `REQUIRED_FIELDS` matches the five required fields above.
- `ALLOWED_STATUSES` is exactly `SELF_ATTESTED`, `CONSISTENCY_CHECKED`,
  `REJECTED`, and `ALREADY_RECORDED`.
- `evaluate_self_attested_submission(submission, existing_records=())` is pure
  in-memory validation and preserves required-field, timezone, decimal,
  balance-pair, replay, event-conflict, and receipt-conflict semantics.

Reviewed `strategies/self_attested_personal_log_store.py`:

- `append_self_attested_submission(store_path, submission)` is the public
  atomic append boundary and receives only the 04b field mapping.
- `SelfAttestedStoreAppendResult` exposes the validation result and
  `appended` flag.
- The store validates envelope identity, record fields, decimals, times,
  duplicate keys, event IDs, receipt references, lock state, and atomic write
  outcomes fail closed.

No 04b, 04c, 04e, Python, test, API, UI, configuration, data, result, or
database file was modified.

## 4. Findings Resolved

1. The former Section 8.4 still described unsupported fields as a first-version
   compatibility rule and required rejection behavior. It was replaced by a
   single explicit exclusion/future-authorization rule.
2. Unsupported fields remained in the API error table, failure matrix, and
   test matrix. Those requirements were removed.
3. The adoption-to-record boundary did not state strongly enough that external
   manual purchase completion precedes the record request. The API section now
   states this directly.
4. The API description did not enumerate the exact record mapping. It now
   does, including the required subset and the distinction between snapshot
   context and persisted 04c fields.
5. The 05a example reason used wording that could be read as an objective
   optimum. It now explicitly says the candidate is not an objective
   conclusion or trading instruction.
6. The 04c integrity description used an API-level grouping without preserving
   the concrete store reasons. The revised text requires exact nested reasons
   to remain visible.

## 5. Residual Risk

- 05a remains a design-only document. No endpoint, UI, adapter, or test exists
  as a result of this unit.
- The future API-level `STORE_INTEGRITY_INVALID` grouping still needs a
  separately implemented and tested mapping to every relevant 04c reason.
- The future implementation must enforce the local adoption/session binding,
  immutable snapshot digest, single-flight concurrency, explicit store path,
  and no-side-effect guarantees described in 05a.
- Existing unrelated worktree changes and generated `data/**`/`results/**`
  content predated this unit and were preserved. They were not used as a
  source for this contract and were not modified.

## 6. Recommendation

Recommend that the scheduler accept the 05a design review result and open a
separately authorized next implementation unit, subject to independent
acceptance. The next unit must not modify 04b/04c/04e, add record fields, alter
the current record format, enable execution, update project memory, or widen
the whitelist without new authorization.

This report recommends `finalized`, not `accepted`.
