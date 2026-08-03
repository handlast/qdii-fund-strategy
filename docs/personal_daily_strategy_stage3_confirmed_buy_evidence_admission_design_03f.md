# Personal Daily Strategy Stage 3 Confirmed-Buy Offline Evidence Admission Design 03f

- `execution_unit`: `personal_daily_strategy_stage3_confirmed_buy_evidence_admission_design_03f`
- `document_state`: `FINALIZED_FOR_SUBMISSION`
- `scope`: future offline evidence packet format, local admission, and rejection rules only
- `normative_design_baseline`: `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding.md`
- `historical_inputs_only`: `03d1`, `03d2`
- `current_verdict`: `REJECTED`
- `current_runtime_state`: `code_ready=false`, `nonzero_daily_amount_allowed=false`
- `current_real_confirmed_buy_writes`: `0`
- `accepted`: `false`
- `implementation_authorization`: `none`

## 1. Purpose And Current Decision

This is a docs-only design for the future offline evidence admission protocol
used by three confirmed-buy trust interfaces:

1. `AuthoritySnapshotVerifier`.
2. `UserConfirmationArtifactVerifier`.
3. An effective-dated canonical cash-pool and snapshot alias registry.

This document defines packet formats, immutable manifests, local verification,
canonical identity derivation, validity and revocation checks, and fail-closed
rejection rules. It does not admit any real evidence that exists today. No
real authority packet, confirmation packet, or registry is present or admitted
by this execution unit. The current conclusion remains `REJECTED`.

The current state is binding and unchanged:

- `code_ready=false`.
- `nonzero_daily_amount_allowed=false`.
- All real confirmed-buy writes remain zero.
- No current path is implementation ready, accepted, or manually executable.
- A future verifier-valid fixture or offline packet can only become an input to
  a separately authorized implementation. It cannot change the current Gate,
  kill switch, contract state, or write permission.

This document does not modify `02d`, `03d1`, `03d2`, `03d3`, `03e`,
`project_memory`, runtime code, tests, schema, database, `data/`, or
`results/`. It does not collect Stage-4 evidence, use a network, run a
strategy, run a backtest, run a migration, unlock a Gate, commit, or push.

## 2. Terms And Admission States

An offline evidence packet is a directory or archive with an immutable
manifest, typed payload, proof material, and locally replayable evidence
references. A packet is an input object, not a trusted fact merely because it
contains a digest or an issuer name.

The future protocol has these conceptual outputs:

| Output | Meaning | Current effect |
| --- | --- | --- |
| `REJECTED` | The packet, proof, registry mapping, binding, or local replay rule failed. | Zero write and no current authorization. |
| `VERIFIED_AUTHORITY_SNAPSHOT` | A future authority verifier returned facts derived from a valid packet and the pinned registry. | Fixture or future implementation input only. |
| `VERIFIED_CONFIRMATION_ARTIFACT` | A future confirmation verifier returned a valid, event-bound artifact that has not yet been atomically consumed by a writer. | Fixture or future implementation input only. |
| `RESOLVED_CANONICAL_SNAPSHOT` | A future registry resolver derived exactly one canonical pool and snapshot identity. | Fixture or future implementation input only. |

The last three names describe future typed results, not current readiness. The
verifier itself does not consume a cash snapshot or a confirmation artifact.
Durable one-time consumption belongs to a future confirmed-buy writer and its
single transaction.

For an invalid new event, the externally meaningful result is always generic
`REJECTED`. A verifier must not expose
`CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` or
`CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT` until the authority proof, alias
resolution, and confirmation proof have all succeeded. Local diagnostics may
retain a reason code for tests and audit, but a reason code is not evidence.

## 3. Closed Trust Root

### 3.1 Pinned registry bundle

All three interfaces use a closed, fixed, versioned registry bundle. The
bundle is selected by a predeclared verifier configuration or deployment
manifest, not by a packet or caller. Its minimum identity is:

```text
registry_bundle_id
registry_bundle_version
registry_bundle_schema_version
registry_bundle_canonicalization_version
registry_bundle_content_sha256
registry_release_proof_id
registry_release_proof_sha256
valid_from
valid_until
revocation_status
```

The verifier accepts only the exact registry bundle id, version, and digest it
already has pinned. A caller-provided registry id or digest is untrusted and
cannot select a different bundle. A registry bundle with an unsupported
schema, unsupported canonicalization, expired validity interval, or revoked
release is unusable.

The closed bundle contains, at minimum:

- Registered authority issuers, proof algorithms, verification keys or native
  proof identities, allowed packet schemas, and validity/revocation records.
- Registered confirmation issuers, proof algorithms, verification keys or
  native proof identities, one-time artifact rules, and validity/revocation
  records.
- Effective-dated alias, scope, authority-reference, and snapshot-reference
  mappings with independent evidence references.
- The exact canonicalization profiles and decimal, datetime, and hash rules.
- The permitted local replay profiles and their versioned rejection rules.

The registry release proof is checked against the verifier's closed trust
anchor before any packet issuer or alias record is trusted. The registry is
not a network-discovered list. No DNS, HTTP, live account read, mutable live
balance, caller-selected key, or unpinned configuration is allowed during
admission.

### 3.2 Source and proof identity

Every packet must identify its source, issuer, key or proof identity, and
evidence references using typed registry identifiers. The manifest declarations
are claims until the verifier matches them to the pinned registry and verifies
the proof. The package cannot make itself an issuer, key, proof authority, or
source of truth.

The registry, not free text, determines:

- Whether an issuer and key or proof id are registered.
- Which proof algorithm and payload scope are allowed.
- Whether the issuer, key, proof, and evidence are valid at the relevant
  observation or issuance time.
- Whether a proof or registry entry is revoked.
- Which schema and canonicalization profile apply.

Free-text labels may be retained as audit context only. They cannot establish
identity, scope, equivalence, validity, revocation, a digest, or a canonical
id.

## 4. Common Immutable Packet Contract

### 4.1 Packet layout

The future packet layout is illustrative schema, not a packet created here:

```text
packet/
  manifest.json
  payload.json
  proof.bin
  evidence/<opaque-file-1>
  evidence/<opaque-file-2>
```

The exact filenames and proof encoding are fixed by the packet schema version.
Paths are relative, normalized, non-empty, and cannot contain traversal,
symlinks, or an alternate representation of the same file. The packet is
read-only after issuance. Any byte change requires a new packet id and a new
proof; a changed file is not a repaired packet.

### 4.2 Required immutable manifest

Each packet manifest must contain these typed fields:

| Manifest field | Admission requirement |
| --- | --- |
| `packet_type` | Exact registered enum: authority snapshot, user confirmation, or registry bundle. |
| `packet_id` | Issuer or registry assigned opaque id; it is not a caller UUID and is not a canonical cash identity. |
| `schema_version` | Exact supported packet schema from the pinned registry. |
| `canonicalization_version` | Exact supported canonicalization profile. |
| `registry_bundle_id` and `registry_bundle_version` | Must match the pinned closed bundle; packet selection cannot change the pinned bundle. |
| `source_id` | Registered source identity; source declarations are checked against registry evidence. |
| `issuer_id` | Registered issuer identity; the proof must verify under the registered key or proof rule. |
| `key_or_proof_id` and `proof_id` | Registered proof identity and exact proof file binding. |
| `issued_at` | Issuer-signed, timezone-aware time checked against issuer validity and revocation. |
| `valid_from` and `valid_until` | Explicit validity interval; missing, inverted, or expired intervals reject. |
| `revocation_status` | A claim to be checked from the closed registry, never trusted from the packet itself. |
| `files[]` | Every payload, proof, and evidence file has a normalized relative path, role, byte length, and raw-byte SHA-256. |
| `evidence_refs[]` | Each reference names a packet file and its expected SHA-256, plus the registered evidence role. |
| `proof_sha256` | SHA-256 of the exact proof bytes, separately checked against the file entry and proof envelope. |
| `local_replay_profile` | Registered deterministic rule set for validating the packet without network or mutable state. |
| `manifest_content_sha256` | SHA-256 of the canonical manifest object with this field omitted, preventing a cyclic self-hash rule. |

The manifest's `files[]` list includes every packet file except the manifest
file itself. The manifest is integrity-checked by recomputing
`manifest_content_sha256` from its canonical bytes; a future registry release
may additionally pin the final manifest byte hash in a signed packet
descriptor. There is no self-referential hash ambiguity. A missing file, extra
file, duplicate normalized path, byte-length mismatch, or SHA-256 mismatch is
`REJECTED`.

All packet files must have a SHA-256. The manifest, canonical payload,
detached proof, and evidence files have separate hash roles and must not be
silently substituted for one another. The payload digest and proof digest are
not interchangeable.

### 4.3 Canonicalization and hash rules

The registry fixes canonicalization. The future default profiles follow the
03d3 baseline unless a separately registered version replaces them:

- Canonical objects use UTF-8 bytes, sorted object keys, no insignificant
  whitespace, and no duplicate keys.
- Hash input is the exact canonical byte sequence, not a parsed object,
  pretty-printed JSON, or a caller-supplied digest.
- Decimal values are finite, nonnegative where the schema requires it, encoded
  as canonical base-10 strings without exponent notation, and never parsed as
  binary floating-point values.
- Datetimes are parseable, timezone-aware ISO 8601 values with an explicit
  UTC offset. Process time is never substituted for an issued or observed
  time.
- SHA-256 values are lowercase 64-character hexadecimal strings computed over
  exact bytes. A free-text digest, a claimed digest, or a digest with a
  different canonicalization version is invalid.
- Opaque ids and references are exact typed values. Their human-readable
  labels, display names, and free-text descriptions do not participate in
  trust decisions.

The verifier always recomputes each relevant digest. It never accepts a
canonical id or digest because it appears in a packet, an API argument, an
event, a UI field, or a caller-selected object.

## 5. Authority Snapshot Packet And Verifier

### 5.1 Required authority facts

An authority snapshot packet represents one issuer-observed, real cash scope
at one point in time. The authority assertion must bind all of these facts:

```text
authority_issuer_id
authority_key_or_proof_id
authority_proof_id
authority_alias                 # proof-bound raw alias, audit context
authority_scope_alias           # proof-bound raw scope alias, audit context
authority_scope_source_reference
authority_scope_reference       # issuer-issued normalized scope reference
authority_snapshot_source_reference
authority_snapshot_reference    # issuer-issued immutable snapshot reference
cash_scope                      # typed real cash scope, not a fund-code guess
currency
cash_as_of
authority_observed_at
available_cash_before_decimal
```

`cash_scope` is a typed, proof-bound real scope definition. It identifies the
authority's actual owner, account or wallet, channel or platform, and covered
fund or portfolio scope using registered references and enumerated fields. It
must state whether the pool is shared by the fixed funds or is fund-specific.
The fixed fund code alone is never a cash-pool identity. A scope described only
by free text, a screenshot name, a model configuration, or a caller-selected
alias is insufficient.

The signed authority content used by the verifier is the 03d3 canonical object:

```json
{
  "authority_issuer_id": "<registered issuer>",
  "authority_snapshot_reference": "<issuer-issued snapshot reference>",
  "authority_scope_reference": "<issuer-issued scope reference>",
  "currency": "<proven currency>",
  "cash_as_of": "<timezone-aware datetime>",
  "authority_observed_at": "<timezone-aware datetime>",
  "available_cash_before_decimal": "<canonical finite nonnegative Decimal>"
}
```

`authority_snapshot_content_sha256` is derived by the verifier from this
canonical object under the pinned authority canonicalization version. It is an
immutable authority digest. The authority content digest must not include an
event id, candidate, recommendation, receipt, principal `P`, fee `F`, actual
cash outflow `C`, after-balance, confirmation time, ledger id, or user
confirmation. These are event-specific facts.

The proof envelope separately binds the raw aliases, typed real cash scope,
source references, proof identity, evidence references, and all payload file
hashes. A key rotation or equivalent proof copy cannot create a different
authority content digest when the immutable snapshot facts are unchanged.

The packet may not nominate `canonical_cash_pool_id`,
`canonical_snapshot_reference`, or `authority_snapshot_content_sha256` as
trusted input. If a caller or packet includes claimed derived values, the
verifier either rejects the schema as containing an untrusted override or
ignores the claims and requires the exact derived values to be recomputed. It
never uses them as lookup keys before derivation.

### 5.2 Authority verifier contract

The future interface is:

```text
verify_authority_snapshot_packet(
    packet,
    pinned_registry_bundle,
    contract_cash_context,
    decision_cutoff,
) -> VerifiedAuthoritySnapshot | REJECTED
```

The verifier performs these local steps in order:

1. Parse the packet without network access. Validate the immutable manifest,
   exact schema and canonicalization versions, normalized paths, all file
   lengths, all file SHA-256 values, the manifest canonical hash, and all
   evidence references.
2. Match the manifest registry identity to the already pinned closed bundle.
   Resolve the issuer, key or proof id, proof algorithm, source identity,
   validity interval, and revocation state from the bundle. Packet-declared
   validity or revocation text is not authoritative.
3. Verify the proof over the canonical authority envelope, payload digest,
   manifest hash, and referenced evidence hashes. Unknown, invalid, expired,
   or revoked proof rejects.
4. Recanonicalize the authority content and recompute
   `authority_snapshot_content_sha256`. Check that issuer, normalized scope,
   authority reference, currency, timestamps, and before-balance are present,
   typed, and proof-bound.
5. Resolve the authority alias, scope alias, source reference, and authority
   references through the effective-dated registry. The resolver must return
   exactly one canonical pool and exactly one canonical snapshot reference.
   The verifier derives the identity; it does not accept a caller-provided
   identity.
6. Check that the real cash scope and currency match the registered contract
   context, that `cash_as_of` and `authority_observed_at` are ordered and
   timezone-aware, and that the authority freshness and visibility profile is
   satisfied at the frozen decision cutoff. Missing or guessed freshness is a
   failure.
7. Return only a typed object containing the proof identity, verified scope,
   raw audit references, derived canonical identity, canonical authority
   content, recomputed immutable digest, proof and evidence digests, and local
   verification time. Verification time is audit metadata, not a replacement
   for `cash_as_of` or `authority_observed_at`.

Any failure returns `REJECTED`. Before step 7 succeeds, the future writer must
not query a debit journal by raw alias, raw reference, caller digest, balance,
or partial identity. An invalid authority packet cannot receive a consumed or
identity-conflict result.

The authority verifier proves authority assertion integrity and local
freshness semantics only. It does not prove candidate eligibility, NAV or
receipt provenance, P/F/C arithmetic, or a confirmed human purchase.

## 6. One-Time User Confirmation Packet And Verifier

### 6.1 Required confirmation facts

The confirmation packet is the only future evidence type that can attest the
user's explicit manual-order-success declaration. It must be signed by a
registered confirmation issuer and carry an issuer-assigned one-time artifact
id. The canonical signed payload is:

```json
{
  "protocol_version": "pds-user-confirmation-artifact-v1",
  "confirmation_issuer_id": "<registered confirmation issuer>",
  "confirmation_key_or_proof_id": "<registered key or proof id>",
  "confirmation_artifact_id": "<issuer-assigned opaque one-time id>",
  "event_id": "<exact confirmed-buy event id>",
  "canonical_cash_pool_id": "<exact verifier-derived pool id>",
  "canonical_snapshot_reference": "<exact verifier-derived snapshot ref>",
  "authority_snapshot_content_sha256": "<exact verifier-derived digest>",
  "receipt_reference": "<exact receipt or order reference>",
  "actual_cash_outflow_decimal": "<exact canonical C>",
  "available_cash_after_decimal": "<exact asserted post-debit balance>",
  "cash_confirmed_at": "<timezone-aware confirmation datetime>",
  "user_declared_manual_order_success": true,
  "contract_id": "PDS_PERSONAL_DAILY_BUY_AMOUNT_MANUAL_CONFIRMATION",
  "contract_version": "02d",
  "contract_sha256": "3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3",
  "issued_at": "<timezone-aware issuer timestamp>"
}
```

The canonical payload digest is
`user_confirmation_artifact_sha256`. The proof bytes and proof SHA-256 are
stored separately. The payload binds, exactly and not approximately:

- `event_id`.
- The already verified canonical cash-pool and snapshot identity.
- The already verified authority snapshot content digest.
- The exact receipt reference.
- Actual cash outflow `C`.
- The asserted after-balance.
- `cash_confirmed_at`.
- Literal `user_declared_manual_order_success=true`.
- The frozen 02d contract id, version, and SHA-256.

The confirmation issuer, key or proof identity, artifact id, proof validity,
revocation state, payload digest, and evidence file hashes are independently
checked through the closed confirmation registry. A timestamp, checkbox, UI
click, UI log, caller UUID, ordinary JSON object, or text saying that an order
succeeded is not a confirmation artifact.

### 6.2 Confirmation verifier contract

The future interface is:

```text
verify_user_confirmation_packet(
    packet,
    confirmed_buy_event,
    verified_authority_snapshot,
    frozen_contract_identity,
    pinned_registry_bundle,
) -> VerifiedConfirmationArtifact | REJECTED
```

The verifier must:

1. Validate the common immutable manifest and all packet file hashes locally.
2. Resolve the confirmation issuer and key or proof only from the closed
   confirmation registry and verify the signature or equivalent native proof.
3. Recanonicalize the signed payload and recompute its digest. Do not trust a
   payload digest, canonical id, or artifact id merely because it is supplied
   by the caller.
4. Require the signed event id to equal the exact submitted event id, and
   require the signed canonical snapshot identity and authority digest to
   equal the output of the successful authority verifier. Equality of balance,
   currency, alias spelling, or timestamp is not sufficient.
5. Require exact receipt reference, exact `C`, exact after-balance,
   timezone-aware `cash_confirmed_at`, literal success `true`, and exact 02d
   contract identity. `cash_confirmed_at` is trusted only inside this verified
   artifact and must equal the event's confirmation time in a future writer.
6. Check issuer validity, artifact validity, revocation status, and the
   issuer's one-time issuance rule from the closed registry. A reused or
   revoked artifact is `REJECTED`.
7. Return the immutable artifact id, issuer/key or proof identity, canonical
   payload bytes and digest, opaque proof and proof digest, evidence hashes,
   verification time, and signed `cash_confirmed_at`.

The verifier does not durably consume the artifact by itself. The future writer
must enforce durable uniqueness on
`(confirmation_issuer_id, confirmation_artifact_id)` in the same transaction
as the event, trade, and cash debit. A rejected or rolled-back request does not
consume the artifact. A copied artifact bound to another event is rejected
before any snapshot-consumption lookup.

The confirmation verifier does not prove the authority snapshot, alias
equivalence, candidate eligibility, NAV basis, receipt provenance, P/F/C
arithmetic, or the balance equation. Those checks remain separate future
writer responsibilities.

## 7. Effective-Dated Canonical Alias And Scope Registry

### 7.1 Registry record format

The future registry bundle contains immutable, signed, effective-dated mapping
records. This is a format design only; no real registry is created here. Each
record contains:

```text
registry_bundle_id
registry_bundle_version
registry_record_id
mapping_type
authority_namespace
authority_issuer_id
raw_alias
raw_scope_alias
scope_source_reference
authority_scope_reference
snapshot_source_reference
authority_snapshot_reference
canonical_cash_pool_id
canonical_snapshot_reference
effective_from
effective_until
record_status
equivalence_evidence_refs[]
equivalence_evidence_sha256[]
record_canonicalization_version
record_sha256
```

`record_status`, effective dates, and revocation are checked against the
registry release and cannot be overridden by a packet. Every equivalence
evidence reference points to an immutable file with a matching SHA-256. The
evidence must establish identity of the real cash scope and the identity of
the immutable authority snapshot record, not merely repeat a label or a
balance.

### 7.2 Two-stage unique resolution

The resolver performs two exact lookups at the applicable effective time:

```text
(authority_issuer_id,
 authority_alias,
 authority_scope_alias,
 authority_scope_reference)
    -> exactly one canonical_cash_pool_id

(canonical_cash_pool_id,
 authority_snapshot_reference,
 authority_snapshot_source_reference)
    -> exactly one canonical_snapshot_reference

canonical_snapshot_identity =
    (canonical_cash_pool_id, canonical_snapshot_reference)
```

The authority verifier must first prove the authority-issued normalized scope
and snapshot references. The registry cannot rescue an unverified or
caller-provided reference. Raw aliases and raw source references remain audit
context; they are never one-time consumption keys.

For a lookup at `cash_as_of` or `authority_observed_at`:

- Zero active matches is `REJECTED`.
- More than one active match is `REJECTED`.
- Any overlapping effective records with conflicting pool, scope, authority
  reference, snapshot reference, or status are `REJECTED`, even if one record
  appears more recent in free text.
- A stale, unsupported, expired, revoked, or future-only mapping is
  `REJECTED`.
- An alias that maps to one pool but leaves snapshot-reference equivalence
  unresolved is `REJECTED`.
- Two aliases are equivalent only when their independent evidence proves the
  same real pool and the same immutable authority snapshot reference. They
  cannot be merged because currency, timestamp, or numeric balance happens to
  be equal.
- Numeric balance equality alone is never a mapping key, an equivalence proof,
  a fresh snapshot proof, or a successor identity.

The resolver returns only registry-derived opaque ids. It must not choose a
caller-preferred match, use a raw alias in a debit uniqueness query, or let a
registry-only relabeling manufacture an authority digest. A real successor
snapshot needs a newly proven authority reference and a newly derived
canonical identity or a separately proven new identity under the fixed
registry rules.

### 7.3 Registry verifier boundary

The future registry verifier checks bundle release proof, bundle hash, schema,
canonicalization, record hashes, effective intervals, revocations, and
equivalence evidence references. It does not issue authority proofs or
confirmation proofs. An alias registry cannot establish a cash balance, a
receipt, a manual purchase, or an event. It only resolves already verified
authority identifiers to one canonical identity.

## 8. Cross-Packet Admission Protocol

This sequence is a future protocol. It is not an implementation and is not
executed by this task.

```text
receive untrusted packet bytes and typed event context
  -> validate common manifest and local file hashes
  -> select the pre-pinned closed registry bundle
  -> verify authority proof and derive canonical pool/snapshot identity/digest
  -> reject before any debit lookup if authority admission fails
  -> verify confirmation proof against the verified authority result
  -> reject before any snapshot lookup if confirmation binding fails
  -> return future typed admission results
  -> future writer separately checks candidate, NAV, receipt, P/F/C, balance,
     event idempotency, artifact uniqueness, snapshot uniqueness, and Gate state
```

For the future writer, an exact existing event replay may be recognized by its
canonical submitted request hash before verifier calls, as specified by 03d3.
For every new event, no raw alias, claimed canonical id, claimed digest,
balance, old after-balance, or timestamp may be used to classify a snapshot
before the authority and confirmation verifiers succeed.

Only after both evidence domains succeed may the future writer compare the
derived canonical snapshot identity and immutable authority digest with its
durable debit journal. A valid equal identity and equal digest may produce the
future result `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`; a valid equal identity and
different verified authority content may produce
`CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`. These are future writer results and
never current readiness results.

## 9. Verifier And Future Writer Responsibility Boundary

| Component | Owns | Does not replace |
| --- | --- | --- |
| `AuthoritySnapshotVerifier` | Local proof verification; authority issuer/key/proof identity; real cash scope; currency; `cash_as_of`; `authority_observed_at`; before-balance; evidence hashes; registry-derived canonical identity; immutable authority digest. | Candidate eligibility; contract Gate; NAV/receipt provenance; P/F/C arithmetic; confirmation; durable consumption. |
| `UserConfirmationArtifactVerifier` | Local registered proof verification; one-time artifact identity; exact event, verified snapshot, receipt, `C`, after-balance, confirmation time, manual-success declaration, and frozen 02d binding. | Authority proof; alias equivalence; candidate eligibility; NAV basis; receipt authenticity; P/F/C calculation; balance equation; durable one-time consumption. |
| Canonical alias/scope registry | Closed, versioned, effective-dated, evidence-backed mapping from verified raw scope/reference values to exactly one canonical pool and snapshot reference. | Issuing proof; proving a balance; proving a receipt; proving a user action; deciding candidate or amount. |
| Future confirmed-buy writer | Candidate lookup by immutable id/checksum; 02d gate and kill switch; NAV/receipt/P/F/C and balance checks; exact event idempotency; one-connection atomic inserts; durable artifact and canonical snapshot uniqueness. | It cannot mint evidence, repair a packet, select a registry, or infer authority from legacy state. |
| Current runtime | Remains fail closed with zero real confirmed-buy writes. | It has no current verifier, registry, packet admission, writer, migration, or Gate unlock. |

Evidence admission therefore does not authorize an amount and does not
substitute for any 03d3 or 02d writer precondition. A future valid packet is
necessary input for the trust interfaces, not sufficient proof that a confirmed
buy may be written.

## 10. Forbidden Substitutions And Non-Construction Rules

The future verifier and writer must reject any attempt to construct a later
authority snapshot, confirmation, canonical identity, or actual cash fact from
these values:

| Forbidden value | Why it cannot be evidence |
| --- | --- |
| An old debit `available_cash_after_decimal` | It is an event-specific post-debit fact, not a new authority-observed before-balance. |
| Historical ledger or `trades` rows | They have no registered authority proof, current scope, immutable snapshot digest, or confirmation binding. |
| Ledger CSV or any CSV migration output | File presence and numeric rows do not prove issuer, validity, scope, receipt, or manual success. |
| Holdings, cost, position snapshots, or position history | They are position-aware diagnostics, not cash authority or confirmed-buy proof. |
| Recommendation files, model amounts, scores, pause states, wrapper budgets, or `cash_budget` | They cannot establish actual `C`, receipt facts, manual success, authority, or a contract-owned candidate. |
| UI click, checkbox, UI log, bare timestamp, or ordinary JSON | None is a registered signed one-time artifact. |
| Caller UUID, caller-selected artifact id, canonical id, alias, scope, or digest | Caller input cannot select the trust root or derive identity. |
| Live balance, mutable API response, network result, or current screen | Admission is offline and must use immutable locally replayable proof. |
| Equal currency, timestamp, amount, or balance | Numeric or field equality alone does not prove real-pool or snapshot equivalence. |
| `acc_nav_research_only` or an implied adjusted NAV | It is not execution NAV or receipt provenance under the frozen 02d contract. |

In particular, a successor whose new authority `before` balance happens to
equal an earlier debit's `after` balance is not admitted without an independent
authority packet, registered proof, valid scope/reference mapping, and a newly
derived snapshot identity. The writer must not read old debit, ledger, CSV,
holdings, recommendation, model, or UI state to fill any missing successor
field.

## 11. Future Rejection And Fixture Matrix

The following is a paper fixture matrix for a future implementation. No fixture,
real registry, real packet, or verifier is created by this document. Unless a
row explicitly says otherwise, the expected result is generic `REJECTED`, zero
new rows, no durable artifact or snapshot consumption, and no consumed/conflict
classification for a new event.

| ID | Future fixture or mutation | Required result |
| --- | --- | --- |
| ADM-01 | Manifest omits packet type, schema version, canonicalization version, source, issuer, proof identity, validity, or evidence references. | `REJECTED`; no typed verified output. |
| ADM-02 | A listed payload, proof, or evidence file is missing, has a different byte length, has a wrong SHA-256, or has a duplicate/path-traversal representation. | `REJECTED`; no proof verification or writer lookup. |
| ADM-03 | Payload, proof, or evidence bytes are changed after the signed manifest was produced. | `REJECTED`; tampering cannot be repaired by recomputing a caller digest. |
| ADM-04 | Issuer, source, key, proof id, proof algorithm, or registry release is unknown to the pinned closed registry. | `REJECTED`; package self-description is not an authority. |
| ADM-05 | Proof is malformed, cryptographically invalid, outside its validity interval, expired, or revoked. | `REJECTED`; no authority or confirmation result. |
| ADM-06 | Registry schema/canonicalization is unsupported, registry digest is not the pinned digest, or registry release is expired/revoked. | `REJECTED`; caller cannot select a replacement trust root. |
| ADM-07 | Authority packet has missing or untyped real cash scope, missing authority scope/reference, missing currency, or a scope/currency mismatch with the verified contract context. | `REJECTED`; no debit lookup. |
| ADM-08 | `cash_as_of` or `authority_observed_at` is missing, timezone-naive, unparsable, inverted, future-inconsistent, or not bound by the authority proof. | `REJECTED`; process time cannot fill the field. |
| ADM-09 | Authority snapshot is outside the fixed freshness/visibility rule, has an unavailable source time, or requires a guessed publication schedule. | `REJECTED`; stale evidence cannot become fresh from a live read or old after-balance. |
| ADM-10 | Alias/scope/reference lookup returns zero active matches. | `REJECTED`; no caller fallback. |
| ADM-11 | Alias/scope/reference lookup returns multiple matches or overlapping active records, including conflicting pool/snapshot mappings. | `REJECTED`; no caller-preferred selection. |
| ADM-12 | Two aliases have equal numeric balance or equal display labels but no independent equivalence proof for the real pool and immutable snapshot reference. | `REJECTED`; numeric equality is not identity. |
| ADM-13 | Packet or caller supplies a free-text `canonical_cash_pool_id`, `canonical_snapshot_reference`, or digest rather than letting the verifier derive it. | `REJECTED`, or schema rejection before lookup; supplied values never become trust keys. |
| ADM-14 | Authority packet lacks a proof-bound authority alias, scope alias, source reference, authority reference, before-balance, or immutable authority content. | `REJECTED`; no derived canonical identity or digest. |
| CONF-01 | Confirmation packet lacks a registered signature/equivalent proof, immutable manifest, artifact id, or payload digest. | `REJECTED`; no snapshot lookup and no event/artifact row. |
| CONF-02 | Confirmation issuer/key/proof is unknown, invalid, expired, or revoked, or artifact id is not valid under the issuer registry. | `REJECTED`; no one-time consumption. |
| CONF-03 | Signed `event_id` differs from the submitted confirmed-buy event. | `REJECTED` before snapshot-consumption lookup; copied artifact is not a new event. |
| CONF-04 | Signed canonical pool, snapshot reference, or authority content digest differs from the already verified authority result. | `REJECTED`; same balance or alias spelling does not repair the binding. |
| CONF-05 | Signed receipt reference differs from the future execution receipt or is absent/untyped. | `REJECTED`; verifier does not invent receipt provenance. |
| CONF-06 | Signed actual cash outflow `C` is missing, non-finite, negative, non-canonical, or differs from the execution fact. | `REJECTED`; no recommendation or model amount substitution. |
| CONF-07 | Signed after-balance is missing, non-finite, negative where prohibited, or differs from the execution fact. | `REJECTED`; it cannot be copied from old debit state. |
| CONF-08 | `cash_confirmed_at` is missing, invalid, outside packet validity, differs from event time, or is replaced by process time; manual-success value is false, absent, or non-boolean. | `REJECTED`; timestamp/UI state is not confirmation. |
| CONF-09 | Contract id, version, or SHA-256 differs from frozen 02d identity. | `REJECTED`; no alternate contract can be selected by the packet. |
| CONF-10 | The same issuer/artifact id is reused for a different event, or the artifact is already durably consumed by a future event journal. | `REJECTED`; no snapshot classification and no partial write. |
| NON-01 | A later packet uses an old debit after-balance, historical ledger, ledger CSV, holdings, recommendation, model output, UI click, timestamp, ordinary JSON, or caller UUID to fabricate a successor. | `REJECTED`; future fields must come from a newly verified authority and confirmation packet. |
| NON-02 | New authority `before` balance numerically equals an earlier `after` balance but the authority proof, scope/reference, or new snapshot identity is missing or ambiguous. | `REJECTED`; equality does not establish succession. |
| WR-01 | Both evidence packets are valid but candidate eligibility, frozen contract identity, NAV basis, receipt provenance, shares, P/F/C, balance equation, or current kill switch is missing or false. | Future writer returns `REJECTED`; evidence admission does not replace the writer gates. |
| WR-02 | A valid packet is sent through legacy CSV, old `record-dca`, existing `--execute`, dashboard acceptance, or recommendation fallback. | `REJECTED` and existing path boundary remains; no confirmed-buy write. |
| POS-01 | Future local fixtures contain a valid authority packet, valid confirmation packet, and valid registry mapping. | A future verifier may return typed verified inputs only; current state remains `REJECTED`, `code_ready=false`, `nonzero_daily_amount_allowed=false`, and real writes remain zero. |
| POS-02 | A valid packet is admitted in a future implementation and then the process rolls back or the writer loses its transaction. | No artifact, event, trade, or debit is consumed; a retry must reverify and remain subject to all gates. |

Future concurrency fixtures must additionally prove that two distinct valid
events resolving to one canonical snapshot yield exactly one persistence and
one `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED` result, with no duplicate artifact
or debit. A same-identity different verified authority digest may yield
`CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT` only after both proofs succeed. These
are future writer tests, not current admission or runtime evidence.

## 12. Minimum Future Independent Acceptance Deliverables

A separately authorized future implementation unit must provide, at minimum:

1. A frozen packet schema, manifest self-hash rule, canonicalization profiles,
   decimal/datetime rules, payload vectors, and independently recomputed
   SHA-256 test vectors for all three packet types.
2. A closed registry bundle implementation with pinned release identity,
   registered authority and confirmation issuers, key/proof validity and
   revocation cases, effective dates, registry record hashes, and explicit
   zero-match, multi-match, overlap, stale, and numeric-equality-only fixtures.
3. A local `AuthoritySnapshotVerifier` that verifies file hashes, proof
   identity, issuer validity, real cash scope, currency, timestamps, before
   balance, evidence references, freshness, and independently derived
   canonical pool/snapshot identity and authority digest without network or
   live-balance reads.
4. A local `UserConfirmationArtifactVerifier` that verifies signed payloads,
   one-time issuer semantics, event/snapshot/digest/receipt/C/after/time
   bindings, literal manual success, and exact frozen 02d identity.
5. A registry resolver test suite proving exactly-one resolution and rejecting
   zero, multiple, overlap, stale, revoked, unsupported, and numeric-only
   equivalence cases.
6. A typed future writer that independently performs candidate eligibility,
   NAV and receipt provenance, P/F/C arithmetic, exact balance validation,
   event idempotency, artifact uniqueness, canonical snapshot uniqueness, one
   `BEGIN IMMEDIATE` transaction, foreign-key checks, and rollback.
7. Temporary-database fixtures for invalid authority and copied confirmation
   proving no debit lookup; distinct-event same-snapshot contention; valid
   successor identity with a numerically equal prior after-balance; artifact
   reuse; digest mutation; exact replay; and same-event conflict.
8. A migration review proving no historical ledger/CSV row is upgraded into an
   event, artifact, authority snapshot, or debit, plus integrity and foreign
   key checks on every future writer connection.
9. A final diff and requirement reconciliation showing that the implementation
   does not use legacy CSV, old ledger after-balance, holdings,
   recommendations, model output, UI state, timestamps, caller UUIDs, or
   caller-selected canonical ids/digests as trust evidence.
10. An explicit status report that keeps current `code_ready=false`,
    `nonzero_daily_amount_allowed=false`, zero real writes, and current Gate
    state unchanged until an independent orchestrator accepts the separately
    authorized implementation and evidence work.

This execution unit delivers none of those real registries, real packets,
verifiers, writer, migration, or tests. It only defines their future admission
contract.

## 13. Self-Review, Verification, And Residual Risk

The final document was self-reviewed against the requested requirements:

- It states that this task designs future evidence admission only, that no real
  evidence is admitted, and that the current verdict is `REJECTED`.
- It requires immutable manifests, schema and canonicalization versions,
  per-file SHA-256 values, source/issuer/key or proof identity, validity and
  revocation checks, evidence references, and local replay rules.
- It makes the closed fixed registry the trust root and rejects network,
  mutable live balance, free-text trust, and caller-provided canonical ids or
  digests.
- It specifies authority proof, real cash scope, currency, `cash_as_of`,
  `authority_observed_at`, before-balance, scope/reference, derived canonical
  identity, and immutable authority digest.
- It specifies registered signed confirmation, one-time artifact semantics,
  exact event/snapshot/receipt/C/after/time/manual-success/02d bindings.
- It specifies effective-dated alias/scope/reference mapping and rejects zero,
  multiple, overlap, stale, unsupported, ambiguous, and numeric-only matches.
- It separates verifier responsibilities from candidate, NAV, receipt, P/F/C,
  balance, event, snapshot, confirmation, writer, and transaction duties.
- It forbids legacy after-balance, ledger, CSV, holdings, recommendation,
  model, UI click, timestamp, ordinary JSON, and caller UUID substitution.
- It contains the required future fixture and rejection matrix, including the
  rule that valid offline packets cannot unlock the current Gate.
- It defines minimum future independent acceptance deliverables without
  creating real registry, packet, or implementation artifacts.

Checks required for this docs-only execution unit are limited to content
review, scope review, ASCII/LF/trailing-whitespace validation, no-index diff
and whitespace checks, and target SHA-256 calculation. No Python test,
strategy, wrapper, pipeline, backtest, database, migration, Gate, network, or
real-evidence check is run because the user explicitly prohibited them and
this file contains no implementation to execute.

Residual risk remains that a future implementation could bypass this protocol
through an old writer, legacy CSV, a mutable live source, a caller-selected
identity, an incomplete registry, or a non-atomic consumption path. Real
authority evidence, real confirmation evidence, registry implementation,
verifiers, migration, typed writer, and concurrency tests remain unimplemented
and require a separately authorized unit and independent acceptance.

This document is finalized for submission only. It does not claim
implementation readiness, `accepted`, Gate unlock, manual executability, or
any nonzero confirmed-buy permission.
