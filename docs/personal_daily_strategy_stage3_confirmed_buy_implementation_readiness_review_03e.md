# Personal Daily Strategy Stage 3 Confirmed-Buy Implementation Readiness Review 03e

- `execution_unit`: `personal_daily_strategy_stage3_confirmed_buy_implementation_readiness_review_03e`
- `scope`: docs-only, read-only implementation-readiness audit
- `verdict`: `REJECTED` / implementation not ready
- `current_runtime_state`: `code_ready=false`, `nonzero_daily_amount_allowed=false`, zero real confirmed-buy writes
- `authorization`: none for implementation, migration, writer activation, Gate change, data/ledger write, commit, or push

This document does not claim implementation ready, `code_ready=true`, or
acceptance. It records the missing proof and the boundaries that must remain
fail closed.

## 1. Evidence Basis And Status

The audit uses the following sources as the requested baseline:

| Source | Use in this audit | Boundary |
| --- | --- | --- |
| `docs/personal_daily_strategy_contract_frozen_candidate_02d.md` | Frozen contract identity, two-layer gates, actual-cash and confirmation semantics, and nonzero kill switch. | It does not authorize a writer or replace missing external evidence. |
| `docs/personal_daily_strategy_stage3_implementation_test_design_03a.md` | Current call-chain ownership, minimum future file boundaries, schemas, and fixture requirements. | It is a future design/test boundary, not implementation evidence. |
| 03b1 and 03c1 acceptance records in `docs/project_memory.md` | 03b1 downstream contract-source cutover and 03c1 legacy CSV autowrite cutoff. | No standalone 03b1/03c1 Markdown file is present in the current worktree; this audit does not recreate or promote one. |
| `docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding.md` | The accepted design input for verifier-first authority, event-bound confirmation, canonical identity, schema, transaction order, and concurrency fixtures. | 03d3 is design-only and explicitly grants no current runtime authorization. |

The current project snapshot records the 03b1/03c1 boundaries and the 03d3
design-only acceptance state (`docs/project_memory.md:83-114, 433-515`). The
03d3 document itself also states that no writer, migration, ledger write, Gate
change, or nonzero amount is authorized
(`docs/personal_daily_strategy_stage3_confirmed_buy_write_path_design_03d3_verified_snapshot_confirmation_binding.md:28-40`). Those records
are inherited evidence; they are not a readiness decision by this execution
unit.

The frozen contract requires the following current outcome until all later
implementation and evidence gates pass
(`docs/personal_daily_strategy_contract_frozen_candidate_02d.md:301-317`):

```text
建议买入金额_元 = 0
允许人工执行 = 否
ledger_write_allowed = false
```

## 2. Future Minimum Interfaces And Missing Evidence

The interfaces below are the smallest future contracts implied by 03d3. They
are not existing APIs. A future implementation must reject unknown, ambiguous,
unverifiable, or caller-selected trusted values.

### 2.1 Verified authority snapshot verifier

Minimum interface:

```text
verify_authority_snapshot_assertion(
    assertion,
    authority_registry,
    canonical_alias_registry,
    candidate_cash_scope,
) -> VerifiedAuthoritySnapshot | REJECTED
```

The input is an untrusted assertion plus opaque proof. The verifier must be
local and deterministic over a closed, pinned registry; it must not make a
network request, read a mutable live balance, use process time, or write
independent state while the writer transaction is open.

The successful result must contain, at minimum:

- verified issuer/key-or-proof identity, proof and evidence references, and the
  verifier-observed raw authority and scope aliases;
- authority-bound `authority_scope_reference` and
  `authority_snapshot_reference`, currency, timezone-aware `cash_as_of`,
  timezone-aware `authority_observed_at`, and finite nonnegative
  `available_cash_before_decimal`;
- registry-derived `canonical_cash_pool_id`,
  `canonical_snapshot_reference`, and the pair
  `canonical_snapshot_identity`;
- verifier-derived canonical content JSON and
  `authority_snapshot_content_sha256`, plus separately retained proof/evidence
  digests and verification time.

The content digest covers immutable authority facts only. It must not contain
`event_id`, candidate/recommendation data, receipt, `P`, `F`, `C`,
`available_cash_after_decimal`, `cash_confirmed_at`, holdings, ledger ids, or a
user confirmation (`03d3:55-114, 186-205`).

Missing evidence and implementation:

1. No authority snapshot verifier, closed authority registry, registered
   issuer/key/proof material, or executable canonicalization version is present
   in the current runtime. The current pure contract only validates a text
   field named `cash.authority` (`strategies/personal_daily_contract.py:1058-1059`);
   that is not proof verification.
2. No locally verifiable authority assertion packet proves the real cash pool,
   scope, currency, point-in-time balance, `cash_as_of`, observation time,
   visibility, freshness, and evidence binding for the fixed-fund workflow.
3. No pinned, effective-dated alias/scope mapping or authority-reference
   normalization evidence proves one real pool and one snapshot record. A
   caller-provided digest, alias, or balance is therefore not trusted.
4. No future schema exists to retain the verified envelope, canonical content,
   derived digest, proof, and canonical identity. The current schema has no
   authority fields or debit journal (`core/db.py:15-34, 217-259`).
5. The required ambiguous/unknown/forged proof cases and the “no debit lookup
   before verification” spy have no current implementation fixture.

### 2.2 Confirmation artifact verifier

Minimum interface:

```text
verify_user_confirmation_artifact(
    artifact,
    confirmed_buy_event,
    verified_authority_snapshot,
    confirmed_execution,
    frozen_contract_identity,
    confirmation_registry,
) -> VerifiedConfirmationArtifact | REJECTED
```

The verifier must resolve the issuer and proof key only from a closed
confirmation registry, canonicalize and verify the signed payload, recompute
the payload digest, and return the issuer/key, one-time artifact id, payload
JSON/digest, opaque proof/proof digest, verification time, and signed
`cash_confirmed_at`. It must require exact binding to:

- `event_id` and the verified canonical snapshot identity/digest;
- exact receipt reference, principal/cash `C`, post-debit balance, and
  confirmation time;
- literal `user_declared_manual_order_success=true`; and
- frozen contract id/version/SHA-256.

The artifact is the only trusted “already bought” proof. A timestamp, checkbox,
UI log, caller UUID, or ordinary JSON field is not an artifact
(`03d3:208-287`). The verifier does not itself prove the authority snapshot,
candidate eligibility, NAV basis, receipt provenance, or P/F/C arithmetic; the
writer must validate those separately.

Missing evidence and implementation:

1. No confirmation authority, key/proof registry, signed artifact issuer, real
   artifact packet, one-time issuer semantics, or artifact revocation/expiry
   evidence is present.
2. `ConfirmedBuyEvent` currently contains only the basic event/status/amount/
   time/binding fields (`strategies/personal_daily_contract.py:166-198`). It
   has no artifact issuer, artifact id, signed payload, proof, or proof digest.
3. `evaluate_ledger_write_allowed()` checks the frozen five-term formula and
    basic event bindings (`strategies/personal_daily_contract.py:1728-1830`), but it
   does not verify a signed artifact, receipt, post-debit balance, or one-time
   consumption. It is a pure decision function, not a writer.
4. No event journal with durable `(issuer, artifact_id)` uniqueness exists;
   03d3 requires that uniqueness to be consumed atomically with the event and
   debit (`03d3:289-315`).

### 2.3 Canonical alias registry

Minimum interface:

```text
resolve_canonical_cash_pool(
    verified_issuer,
    authority_alias,
    authority_scope_alias,
    authority_scope_reference,
) -> exactly one canonical_cash_pool_id | REJECTED

resolve_canonical_snapshot(
    canonical_cash_pool_id,
    authority_snapshot_reference,
) -> exactly one canonical_snapshot_reference | REJECTED
```

The registry must be pinned, versioned, effective-dated, and backed by
independent evidence references. It may accept multiple raw aliases only when
the evidence proves that they denote the same real pool and the same immutable
authority snapshot. Zero matches, multiple matches, stale/unsupported
mappings, unresolved scope, or aliases that merely show the same numeric
balance must all reject (`03d3:116-184`). Raw aliases and raw source references
remain audit context, never one-time-consumption keys.

Missing evidence and implementation:

1. No registry storage, resolver, version, effective-date model, or mapping
   evidence is present. The fixed fund code is not a cash-pool identity, and
   `cash.authority` is not an alias registry.
2. No collision/ambiguity fixture proves zero-or-multiple resolution is
   rejected without selecting a caller-preferred alias.
3. No proof binds normalized scope and snapshot references to the signed
   authority assertion. A registry-only relabel or caller-supplied canonical
   id cannot establish trust.
4. No evidence proves that a future successor snapshot is genuinely new; a
   new spelling or a balance equal to a prior after-balance is insufficient.

## 3. Current Ownership And Isolation Boundary

The current code has useful fail-closed boundaries, but none of them is the
future confirmed-buy implementation.

| Surface | Actual current owner and behavior | Isolation that currently exists | Readiness gap |
| --- | --- | --- | --- |
| Pure contract core | `strategies/personal_daily_contract.py:1-7, 125-249, 1728-1854` owns in-memory input schema, gate evaluation, recommendation row, and basic confirmed-event decision. | It does not read files/DB/network and `evaluate_daily_recompute()` documents that it never creates a ledger event (`strategies/personal_daily_contract.py:1634-1706`). | No authority verifier, artifact verifier, alias registry, candidate repository, or persistence boundary. |
| Current ledger adapter | `strategies/ledger.py:98-117` owns generic `record_trade()`; it calls `core.db.insert_trade()`. `record_dca_from_csv()` now raises before CSV/ledger work (`strategies/ledger.py:145-156`). | 03c1 and `tests/test_legacy_dca_autowrite_cutoff.py:23-159` prove legacy CSV autowrite is blocked, including pre-import CLI rejection. | Generic `record_trade()` has no event/artifact/canonical snapshot fields and must not be reused by the future writer. |
| SQLite schema/connection | `core/db.py:15-34` owns the current `trades` natural key; `daily_snapshots` and `daily_factors` are separate diagnostic/position tables (`core/db.py:36-97`). `get_connection()` enables WAL only (`core/db.py:217-221`); `insert_trade()` opens its own connection (`core/db.py:262-285`). | Existing tables are not the new event/debit journals. Current CLI initialization also calls `init_db()` and `migrate_csv_to_db()` for enabled non-legacy paths (`strategies/position_tracker.py:191-211`). | No `confirmed_buy_events`, no `confirmed_buy_cash_pool_debits`, no artifact/canonical uniqueness, no per-writer foreign-key setup, and no verified single-transaction protocol. |
| Legacy CSV migration | `core/db.py:333-354` reads `data/positions/*_ledger.csv` and inserts generic trades. | 03c1 prevents the disabled `record-dca` path from reaching it. | This migration cannot backfill confirmation, authority, artifact, or cash debit facts and must not be used as proof or as the new migration. |
| Daily strategy/wrappers | `strategies/daily_strategy.py:1328-1657` calculates model/pause amounts and writes `*_daily_suggestion.csv`, `*_latest_recommendation.csv`, and `*_today_buy_amount.csv`. The two wrappers now only run daily strategy; 03c1 removed their post-success `record-dca` call (`project_memory.md:441-469`). | 03b1/03c1 make these outputs non-authoritative for downstream action and disable the old automatic write. | There is no typed `*_{fund_code}_contract_recommendation.csv` writer with the required contract-owned candidate and evidence snapshot. |
| Portfolio/API downstream | `portfolio.py:85-246` and `api/server.py:641-729` locate only an explicit contract source or contract-named CSV, validate fields, and fail closed. `api/server.py:3802-3835` exposes legacy daily files as zeroed diagnostics. | 03b1 blocks `detail_file`, `latest_file`, `*_latest_recommendation.csv`, and legacy `*_today_buy_amount.csv` from being action sources. | The contract CSV is string-valued; no authorized typed adapter/writer exists, and neither surface verifies authority/artifact/canonical identity. |
| Dashboard and existing acceptance | `tools/dashboard.py:338-371` runs the existing T-trading dry-run; `api_accept_daily()` calls `run_t_strategy(..., dry_run=False)` (`tools/dashboard.py:374-403`). The UI labels this as DB acceptance (`tools/dashboard.py:819-832`). | 03d3/03d1 explicitly keep this T-trading/dashboard path outside the new confirmed-buy entry. | It remains a separate existing write path, not evidence of manual confirmed-buy semantics and not a route to adapt or wrap. |
| Tests | Pure contract tests, downstream fail-closed tests, legacy cutoff tests, and T-trading tests cover their respective boundaries. The accepted 03b1/03c1 records report their scheduler suites, but this review did not rerun them. | Current tests prove zero/unavailable behavior and legacy cutoff; they do not prove verifier-first persistence. | No VCB-01..VCB-09 matrix, no three-journal atomic writer tests, no real registry/verifier fixtures, and no concurrent distinct-event same-snapshot fixture. |

The isolation conclusion is therefore narrow: recomputation and the old CSV
autowrite are isolated from the legacy ledger, and downstream display no longer
uses the legacy amount as an action source. The future confirmed-buy authority,
confirmation, alias, migration, and writer ownership is still absent.

## 4. Preconditions For Any Future Migration, Writer, Or Concurrency Fixture

No item below is authorized by 03e. These are entry conditions for a separately
authorized future implementation unit.

### 4.1 Migration preconditions

1. Freeze the 02d contract identity and candidate schema, including the exact
   contract id/version/SHA-256 and the `unit_nav`/non-research-only execution
   basis rule. Keep `acc_nav_research_only` research-only.
2. Provide the closed authority registry, confirmation registry, canonical alias
   registry, pinned canonicalization versions, key/proof material, effective
   dates, and verifiable evidence packets before schema activation.
3. Add the 03d3 event-artifact columns and the normalized authority/canonical
   debit columns, including:
   `confirmed_buy_events`, artifact uniqueness on
   `(user_confirmation_issuer_id, user_confirmation_artifact_id)`, and debit
   uniqueness on `(canonical_cash_pool_id, canonical_snapshot_reference)`
   (`03d3:289-343`).
4. Apply the compatible `trades` change only as specified by 03d1/03d3; use one
   tested migration transaction, enable `PRAGMA foreign_keys=ON` on every future
   writer connection, check integrity before commit, and preserve all legacy
   rows unchanged (`03d3:362-365`).
5. Seed legacy rows in a temporary database and prove that migration neither
   creates event/artifact/debit rows nor upgrades, mutates, or annotates a
   historical trade. The existing `migrate_csv_to_db()` is not a confirmation
   backfill mechanism.

### 4.2 Writer preconditions

1. Add a distinct, explicitly authorized confirmed-buy service/CLI surface. It
   must receive a typed event and typed execution facts, not a serialized
   recommendation row from a browser, CSV, or legacy CLI. It must resolve an
   immutable contract candidate by `candidate_id_or_checksum`.
2. Obtain independently verified authority and confirmation results before
   classifying a snapshot as consumed or conflicted. A failed verifier must
   return generic `REJECTED` with zero new rows and must not probe the debit
   table using raw aliases, raw references, or caller digests.
3. Validate the existing pure gate and all receipt-bound execution facts:
   explicit trade date, one execution `nav_basis`, positive execution NAV,
   explicit receipt-bound shares, principal `P`, fee `F`, actual cash outflow
   `C`, fee semantics, receipt reference, and
   `available_before - C = available_after`. Never derive shares, fee, cash,
   or amount from a recommendation or NAV calculator.
4. Use one SQLite connection, `PRAGMA foreign_keys=ON`, and one
   `BEGIN IMMEDIATE` transaction. The required order is: canonicalize the
   request; handle exact event-id replay/conflict; verify authority; verify the
   artifact; check artifact uniqueness; check canonical snapshot consumption;
   evaluate the candidate/execution gates; insert exactly one trade, event, and
   debit; commit. Any failure rolls back all three.
5. Do not call `record_trade()`, `insert_trade()`, `record-dca`, existing
   `--execute`, dashboard acceptance, or any independent-connection helper.
   These current paths have different ownership and transaction semantics.

### 4.3 Concurrency fixture preconditions

Fixtures must use a temporary SQLite file under `tmp_path`, two independent
connections, test-local deterministic registries/verifiers, and test-only
executable candidates. They must not run wrappers, the daily strategy,
backtests, network clients, or write repository `data/` or `results/`
(`03d3:494-507`).

At minimum the future suite must cover:

- two distinct valid events resolving to the same canonical snapshot: exactly
  one `PERSISTED` and one `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`, with final
  counts `(trades, events, debits) = (1, 1, 1)`;
- invalid/ambiguous authority proof: generic `REJECTED`, no consumed/conflict
  classification, and a spy proving no raw-alias debit lookup;
- copied artifact bound to a different event: `REJECTED` before snapshot
  lookup;
- two connections contending on `BEGIN IMMEDIATE`: the exact result multiset,
  no duplicate rows, no accepted `SQLITE_BUSY`, and rollback on any constraint
  or insert error;
- an independently verified successor identity and new artifact, even when its
  new before-balance numerically equals an earlier after-balance; and
- exact event replay versus changed same-event request, artifact-id reuse, and
  authority-content digest mutation (`03d3:509-519`).

Fixture-only candidates and test-local verifiers are not current
`code_ready=true` evidence and cannot change the current kill switch.

## 5. Conditions That Must Continue To Return `REJECTED`

For a new event, any one of the following is sufficient for zero-write
`REJECTED`:

| Missing or invalid condition | Required result |
| --- | --- |
| Authority issuer/key/proof is unknown, unverifiable, expired, altered, or not locally verifiable. | `REJECTED`; do not classify snapshot consumption/conflict. |
| Authority content, currency, timestamps, visibility/freshness, nonnegative before-balance, or derived digest is absent or invalid. | `REJECTED`; no debit lookup or row. |
| Alias/scope maps to zero, multiple, stale, unsupported, or ambiguous pools/snapshots. | `REJECTED`; never choose a caller-preferred mapping. |
| Caller supplies a canonical id, claimed digest, raw alias, or balance without verifier derivation. | `REJECTED`; caller data is untrusted. |
| Confirmation issuer/key/proof, signed payload, artifact id, payload digest, or one-time uniqueness is absent/invalid/reused. | `REJECTED`; no snapshot classification and no partial event/artifact row. |
| Artifact is copied to another event, or its event, canonical identity/digest, receipt, `C`, after-balance, confirmation time, success declaration, or frozen contract identity differs. | `REJECTED`; copied/altered confirmation is not a new event. |
| Candidate is missing, mutable, expired, outside the two fixed funds, mismatched by id/hash/date/channel/NAV basis, or fails `evaluate_ledger_write_allowed()`. | `REJECTED`; no trade/event/debit row. |
| Current runtime still has `code_ready=false` or `nonzero_daily_amount_allowed=false`. | `REJECTED`/zero-write current real path; no fixture can promote runtime readiness. |
| Receipt-bound NAV, shares, principal, fee, actual cash outflow, fee semantics, receipt reference, or exact balance equation is missing/unknown/invalid. | `REJECTED`; no calculation or default substitution. |
| Schema constraints, foreign keys, single-connection transaction, event/artifact/snapshot uniqueness, or rollback proof is missing. | `REJECTED` until the migration and writer contract are verified. |
| Any path reaches the event writer through legacy CSV, old `record-dca`, existing T-trading `--execute`, dashboard acceptance, or a recommendation fallback. | `REJECTED`; preserve the existing path boundary. |

Once both verifiers and the registry have succeeded, only the exact verified
states may be classified: same canonical identity and equal verified authority
digest is `CASH_POOL_SNAPSHOT_ALREADY_CONSUMED`; same identity with different
verified authority content is `CASH_POOL_SNAPSHOT_IDENTITY_CONFLICT`; exact
same-event request replay is `ALREADY_PERSISTED`. These are future writer
results, not current runtime readiness evidence (`03d3:437-476`).

## 6. Non-Substitution Rules

The following values may be displayed as history or diagnostics only. None can
establish authority, confirmation, canonical identity, a new cash snapshot, or
the actual confirmed amount:

| Forbidden substitution | Why it is not evidence |
| --- | --- |
| `*_today_buy_amount.csv`, `*_latest_recommendation.csv`, legacy result files | They contain model/diagnostic outputs. 03b1 makes them non-action sources; presence or a positive number is not a user event. |
| Historical `trades`, ledger CSV, or `migrate_csv_to_db()` output | They describe prior rows and have no signed confirmation, authority proof, canonical identity, or current cash freshness. |
| `available_cash_after_decimal` from an earlier debit | It is an event-specific post-debit fact. It cannot construct or refresh a later authority snapshot or prove a new before-balance. |
| Holdings, cost, `daily_snapshots`, position CSV, or position history | They are position-aware display/diagnostic state, not cash authority, receipt evidence, or “already bought” proof. |
| Recommendation amount, model amount, score, pause state, wrapper/config budget, or `cash_budget` | They cannot supply `ConfirmedBuyEvent.confirmed_amount`, confirmation, receipt facts, or a contract-owned candidate. |
| Bare timestamp, checkbox, UI click/log, caller UUID, or ordinary JSON | None is the registered, signed, one-time confirmation artifact. |
| `acc_nav_research_only` or an implied/renamed adjusted NAV | It cannot become execution NAV or receipt evidence under 02d. |

In particular, a successor event whose independently reported before-balance
happens to equal an old after-balance is valid only if a newly verified
authority assertion proves it. The writer must not read the old ledger, CSV,
position snapshot, candidate, recommendation, model output, or default to fill
any successor fact (`03d3:478-492`).

## 7. Final Readiness Decision

The implementation-readiness decision remains `REJECTED`. The current state has
the 03b1 downstream source cutoff and 03c1 legacy CSV autowrite cutoff, but it
does not have the three future trust interfaces, their evidence registries, the
new schema, a typed contract writer, an atomic verified persist protocol, or the
required concurrency fixtures. No missing condition may be relaxed by a legacy
artifact, historical ledger, after-balance, holding, or recommendation.

This execution unit changed only this document. It did not run a strategy,
wrapper, pipeline, test suite, database operation, migration, Gate action,
network/data collection, commit, or push. Independent review is still required;
this document does not report implementation acceptance.
