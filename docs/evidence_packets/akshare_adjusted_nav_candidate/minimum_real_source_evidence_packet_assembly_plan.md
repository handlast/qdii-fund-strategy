# Minimum Real-Source Evidence Packet Assembly Plan

## 0. Document Class, Baseline, And Non-Promotion Boundary

This document is a docs-only assembly plan. It freezes how a future packet
author would assemble a real-source evidence packet under the already approved
contract design. It does not assemble, collect, probe, transform, approve, or
admit any real evidence.

### 0.1 Fixed Baseline

| Item | Fixed value |
| --- | --- |
| Working tree HEAD / `origin/master` at plan authoring | `71f844d8f396bd3006660ce1d9c64c5156a24b31` |
| Normative contract baseline | `e2e11a126210d84d47ffd8efd72955e9b68a9167` |
| Fourth independent review PASS | `d3c6966812cf269fae4c985082ca17b6f6d14d20` |
| Formal contract-status closeout | `ff24762ee35f81c4702eba4d2a27ca5021066c5b` |
| Formal contract status | `REAL_SOURCE_CONTRACT_APPROVED` |
| Governing contract file | `minimum_real_source_evidence_packet_contract.md` |

This plan is subordinate to the exact approved contract revision above. If any
statement here is weaker or broader than that contract, the contract controls.
If this plan itself changes after independent design review, it must return to
design review and cannot reuse an earlier review decision.

### 0.2 Current State That This Plan Must Not Change

This plan does not set, imply, or auto-promote any of the following. All remain
exactly as stated:

```text
REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible=false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed=false
optimization_allowed=false
shadow_allowed=false
production_allowed=false
gate_unlock=false
```

Contract approval is not source approval, packet admission, probe eligibility,
transform approval, adjusted NAV approval, backtest permission, or Gate unlock.

### 0.3 Plan Status

```text
assembly_plan_status: ASSEMBLY_PLAN_REVIEW_READY
assembly_plan_approved: false
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
```

The only next step after this document is committed is an independent Sol
design review of the fixed commit that contains this plan. That review may
return `PASS`, `PASS_WITH_REQUIRED_CHANGES`, or `FAIL`. This plan is not
approved by authoring it.

### 0.4 Explicit Non-Actions Of This Plan

This plan does not:

- call any API, website, endpoint, or third-party service;
- execute a probe, scrape, download, backfill, or import validation;
- create real samples, manifests, allowlists, NAV files, or data products;
- run tests, checkers, pipelines, transforms, models, or backtests;
- write under `data/**` or `results/**`;
- modify code, config, or the contract normative text;
- interpret contract approval as source, packet, transform, or backtest approval;
- set `read_only_evidence_probe_eligible=true`; or
- raise any Gate or allowed flag.

---

## 1. Assembly Purpose And Decision Boundary

### 1.1 Purpose

Define the minimum assembly method that a future, separately authorized packet
author must follow to produce an immutable real-source evidence packet that can
later enter independent packet admission review under sections 4 through 15 of
the approved contract.

### 1.2 What Assembly May Produce Later

Only after a later explicit assembly authorization may a packet author:

1. collect offline immutable documentary evidence already permitted by terms;
2. inventory every item with stable `evidence_id` bindings;
3. bind raw artifacts, checksums, provenance, and claim mappings; and
4. submit a frozen packet for independent admission review.

### 1.3 What Assembly Still May Not Do

Even after a later assembly authorization, assembly still may not:

- execute a live probe unless a still later, separate probe execution
  authorization exists;
- create production NAV series, adjusted NAV, total-return indexes, or strategy
  inputs;
- run transforms, checkers, backtests, factor mining, optimization, shadow, or
  production flows;
- write to `data/**` or `results/**`; or
- self-assign packet admission PASS or probe eligibility.

### 1.4 Pilot Scope Freeze

Review scope only, not fund or source approval:

| Field | Frozen value |
| --- | --- |
| Pilot share classes | `012922`, `021842` |
| Coverage interval | verified inception/effective timestamp through one common declared cutoff |
| Route class | official unit NAV plus official corporate-action events |
| Rejected direct routes | Eastmoney through AkShare as direct adjusted NAV; Tushare `fund_nav` as sole total-return basis |

Any change to pilot codes, cutoff, route class, or rejected-route decision
invalidates this plan and requires re-review of the plan and any later packet.

---

## 2. Roles, Actors, And State Ownership

### 2.1 Actors

| Actor | May do | May not do |
| --- | --- | --- |
| Assembly-plan author | Draft and freeze this plan for independent design review. | Approve this plan; assemble a real packet; set any eligibility flag. |
| Independent Sol design reviewer | Review this exact plan revision; record PASS / PASS_WITH_REQUIRED_CHANGES / FAIL. | Execute assembly, probe, transform, or Gate changes. |
| Packet author | After separate assembly authorization, assemble and inventory evidence; self-classify draft materials. | Self-pass R-01 through R-15; self-assign probe eligibility. |
| Packet custodian | Receipt-record submissions; verify decision-record fields exist; move draft materials to `REAL_SOURCE_PACKET_REVIEW_READY` only when records are complete. | Author-pass matrix rows; grant execution authority. |
| Independent Sol packet reviewer | Decide each R-01 through R-15 row; set packet lifecycle states under contract section 15.1. | Author the packet; execute a probe without separate execution authorization. |
| Probe operator | Only after packet admission PASS and a separate bounded execution authorization, run the frozen probe envelope. | Discover missing semantics; persist undeclared artifacts; promote outputs. |

### 2.2 State Machines That Remain Separate

| Machine | Current value | Who may change it later |
| --- | --- | --- |
| Contract-design status | `REAL_SOURCE_CONTRACT_APPROVED` | Independent Sol only, and only after a contract revision re-enters design review. |
| Assembly-plan status | `ASSEMBLY_PLAN_REVIEW_READY` | Independent Sol design reviewer for this plan. |
| Packet status | `REAL_SOURCE_PACKET_NOT_SUBMITTED` | Packet custodian / independent Sol packet reviewer under contract section 15.1. |
| Probe eligibility | `false` | Independent Sol packet reviewer only after R-15 PASS; still requires separate execution authorization. |
| Gate / allowed flags | all blocked / false | Outside this plan entirely; unchanged by assembly, packet admission, or probe. |

### 2.3 Assembly Lifecycle Under This Plan

| Plan lifecycle | Meaning | Entered by | Next permitted step |
| --- | --- | --- | --- |
| `assembly_plan_draft` | Authoring in progress. | Assembly-plan author. | Freeze for design review. |
| `ASSEMBLY_PLAN_REVIEW_READY` | Exact revision ready for independent design review. | Assembly-plan author via immutable commit. | Independent Sol design review only. |
| `ASSEMBLY_PLAN_REVIEW_FAILED` | Blocking design defect. | Independent Sol design reviewer. | Revise plan; return to review-ready. |
| `ASSEMBLY_PLAN_APPROVED` | Design review PASS for this exact plan revision. | Independent Sol design reviewer only. | Later separate assembly authorization may be requested; no packet yet. |
| `assembly_authorized` | Explicit later prompt authorizes assembly work under this approved plan. | Human authorization record, not this document. | Packet author may assemble offline evidence only. |
| `packet_submitted` | Immutable packet receipt-recorded. | Packet custodian. | Independent packet admission review under R-01 through R-15. |

This document stops at `ASSEMBLY_PLAN_REVIEW_READY`. It does not enter
`ASSEMBLY_PLAN_APPROVED`, `assembly_authorized`, or `packet_submitted`.

---

## 3. Evidence Authority Hierarchy For Assembly

Every claim must cite immutable offline copies or stable official references
with title, publisher, URL or dataset ID, section/field location,
publication/effective date, retrieval date, and SHA-256 where an offline copy
exists.

| Tier | Admissible authority | May prove alone |
| --- | --- | --- |
| 1 | Fund manager, fund legal document, regulator, exchange, official disclosure archive, or legal data publisher. | Identity, economics, timing, completeness, permission when the document itself grants it. |
| 2 | Official vendor contract, schema, or manual that names its upstream authority and supplied semantics. | Schema and transport semantics only when upstream authority is identified. |
| 3 | Transport library documentation or source code. | Transport and field mapping only to an already identified Tier-1/2 authority. |

Tier 3 cannot alone prove economic semantics, completeness, permission, or
first visibility. Search snippets, unattributed mirrors, community posts,
inferred behavior, and screenshots without source/version identity are
inadmissible.

If AkShare or another library appears in a future packet, the packet must
separately identify legal publisher, upstream endpoint, library role,
library/package version, mapping code/version, and any normalization. The
library is transport or adapter, never source owner.

---

## 4. Official Unit NAV Source Identity Assembly

### 4.1 Required Identity Block

For each pilot share class, the future packet must assemble one identity block
containing:

| Element | Assembly requirement |
| --- | --- |
| Legal provider / data owner / publisher | Tier-1 identity; not a wrapper label. |
| Fund legal name and code | Exact code and legal name; record any historical code change. |
| Share-class identity | Class code, class name, class currency, inception/effective date. |
| Endpoint / page / file / archive | Exact host, method, parameters, code format, pagination/export rules, response format. |
| Field identity | Official unit NAV field only; reject `nav`, `acc_nav`, cumulative, adjusted, estimated, intraday, or market price used as unit NAV. |
| Units and basis | Decimal/rounding, valuation date/economic datetime, valuation currency, whether RMB-class NAV already embeds portfolio FX. |
| Version identity | API/schema/document version, effective date, release ID, or explicit `not_versioned` with snapshot method. |
| Terms / license | Version, effective date, permitted research access, retention, redistribution, attribution, credentials scope, rate limits, automation rules. |
| Authority tier | Ranked under section 3 of this plan and contract sections 3-5. |

### 4.2 Endpoint Or File Binding

Each unit-NAV source binding must freeze:

```text
source_component: unit_nav
publisher:
title_or_dataset:
official_reference:
host_or_archive:
method:
required_parameters:
share_class_code_format:
pagination_or_export_rules:
response_format:
version_identity:
terms_evidence_id:
field_dictionary_evidence_id:
```

Permission must cover the actual proposed method. Website browsing permission
does not prove automated API use, scraping, bulk pagination, local retention, or
redistribution.

### 4.3 Unit NAV Row Identity For Later Frozen Layers

Business key exactly:

```text
(source_identity, source_version, fund_legal_identity, share_class_identity,
 valuation_datetime, nav_field_identity, currency)
```

Required parseable fields: fund/share-class identity, field identity, numeric
value, numeric scale, currency, valuation/economic datetime with timezone,
publication datetime with timezone, first-visible datetime with timezone,
source version, and source event ID. `unit_nav` must be strictly greater than
zero when present.

Hard reject on null/blank/invalid/non-finite values, ambiguous identity,
duplicate business keys, duplicate valuation datetimes for that identity,
duplicate source event IDs, conflicting same-key values, silent drop, fill,
interpolation, timezone assumption, guessed currency, or preferred-value
selection. Versioned corrections require a distinct immutable source-version
key and explicit `supersedes` relation.

### 4.4 Intake Status For Unit NAV Evidence

| Intake status | Meaning |
| --- | --- |
| `not_received` | No unit-NAV documentary evidence submitted. |
| `received_incomplete` | Some identity or field evidence present; required bindings missing. |
| `received_candidate` | Author asserts complete unit-NAV identity/schema/terms bindings. |
| `hard_rejected` | Any section 4 / contract section 6 hard-reject condition. |
| `accepted_for_review` | Custodian receipt-recorded; not yet independently passed. |

No unit-NAV intake status grants probe eligibility.

---

## 5. Distribution, Reinvestment, Split, Conversion, And Share-Class Events

### 5.1 Distribution Assembly Requirements

The future packet must identify the official announcement source and any
distinct structured endpoint/file, and must prove ability to enumerate every
distribution from inception through cutoff.

Required semantics per event:

- fund/share class and notice identity;
- event type and status;
- announcement, correction, withdrawal, and supersession identity;
- record/entitlement date and time;
- ex-dividend or receivable-recognition date and time;
- amount per unit, entitled-unit rule, native currency, rounding;
- payment date/time and cash path;
- reinvestment availability, allocation date/time, price or price formula,
  currency, FX, fee, tax, fractional-unit, and rounding rules; and
- publication datetime, first-visible evidence, and execution availability
  where relevant.

The source must distinguish:

| Path | Assembly rule |
| --- | --- |
| Cash payment | Cash path and payment timestamp required. |
| Cash retained | Retention must be authority-documented; not inferred. |
| Automatic reinvestment | Price/formula and allocation time required. |
| Optional reinvestment | Optionality and default path required. |
| Direct receivable-to-unit | Receivable recognition and unit allocation required. |

Assembly may not assume reinvestment from dividend existence or infer
reinvestment price from adjacent NAV rows. Every distribution leg must use the
section 9 total event order.

### 5.2 Split, Conversion, And Share-Class Assembly Requirements

The packet must identify an official source capable of enumerating splits, unit
consolidations, mergers, fund conversions, share-class conversions, code
changes, and other unit-count discontinuities from inception through cutoff.

For every supported event type, documentation must define:

- before/after fund and share-class identities;
- event status, effective economic datetime, publication datetime, first
  visibility;
- ratio direction and pricing basis;
- cash or other consideration;
- fractional-unit, compensation, fee, tax, and rounding rules;
- ordering relative to NAV valuation and distributions; and
- correction, withdrawal, and supersession behavior.

An endpoint with only a split ratio and no direction, effective time, class
mapping, fractional treatment, or version identity is insufficient.

### 5.3 Continuity Bridge Assembly Checklist

Every split/conversion/share-class transition must later carry one
single-event, single-source-event-ID continuity bridge with:

| Bridge element | Assembly requirement |
| --- | --- |
| Pre/post class identities | Authority-proved mapping only; no code/name similarity. |
| `T_bridge` | Authority-defined common valuation boundary, timezone-aware. |
| `Q_pre`, `NAV_pre`, `Q_post_retained`, `NAV_post` | Official values at the same `T_bridge` and ledger currency `L`. |
| Directed ratio `r` | Exactly post-event shares / pre-event share. |
| `C_regular`, `C_cash_in_lieu`, `V_non_cash` | Gross amounts; exclusive component IDs. |
| `F_event` | Non-negative holder-borne fee/tax sum; applied once only. |
| Entitlement dispositions | Exactly one of retained fractional, cash-in-lieu, other non-cash, or unsettled residual. |
| `epsilon` | Authority rounding rule or pre-frozen precision contract only. |
| FX components | Section 7 rules; convert once only into `L`. |

Value bridge that must close later:

```text
V_pre_gross = Q_pre * NAV_pre
V_pre_net = V_pre_gross - F_event
V_post_consideration = Q_post_retained * NAV_post
                     + C_regular
                     + C_cash_in_lieu
                     + V_non_cash
continuity_error = abs(V_pre_net - V_post_consideration)
```

Pass only when `continuity_error <= epsilon`, no `V_residual` is present, and
every component/entitlement is exclusive and complete.

### 5.4 Only Deterministic Defer For Continuity

`UNSETTLED_RESIDUAL`, or a fully evidenced unsettled holder fee/tax with fixed
authoritative future settlement identity/time/terms, may produce:

```text
requirement_deferred
REAL_SOURCE_PACKET_INCOMPLETE
reason: continuity_deferred_pending_settlement
```

No probe, source approval, transform, adjusted NAV, backtest, or Gate permission
exists during defer. Without fixed settlement evidence, unsettled residual or
unknown fee is a hard reject. Zero fee is allowed only when authority explicitly
proves the holder bears no event fee or tax.

---

## 6. Revision, Withdrawal, Supersession, And Historical As-Of Visibility

### 6.1 Required Version Fields

All unit NAV and event routes must expose or permit preservation of:

- stable business key and immutable source-version key;
- original publication datetime and `first_visible_datetime`;
- correction/withdrawal publication datetime and first visibility;
- status and `supersedes` / `superseded_by` relationship;
- original and revised values without destructive overwrite; and
- deterministic as-of selection for an arbitrary historical cutoff.

If a source overwrites history, the packet must provide an authoritative archive
or a pre-existing immutable snapshot regime. A future probe cannot manufacture
past visibility by observing an endpoint today.

### 6.2 Output Labels That Must Remain Separate

| Label | Assembly rule |
| --- | --- |
| `performance_economic_series` | May later use latest valid versions for retrospective measurement only. |
| `strategy_as_of_series(cutoff)` | May select only versions with `first_visible_datetime <= cutoff`. |

Absence of as-of evidence blocks any strategy-use probe. A retrospective label
does not cure missing historical visibility.

### 6.3 Cross-Event Total Order Assembly

All NAV publications, distributions, payments, reinvestments, splits,
consolidations, mergers, conversions, FX fixings, corrections, withdrawals, and
supersession legs must sort by:

```text
(economic_timestamp, publication_timestamp, visible_timestamp,
 source_revision_or_version, event_kind_precedence, stable_source_event_id)
```

Default `event_kind_precedence` after all preceding fields are equal:

| Kind | Precedence |
| --- | --- |
| withdrawal | 10 |
| supersession | 20 |
| correction | 30 |
| split_or_consolidation | 40 |
| merger_or_conversion | 50 |
| distribution_entitlement | 60 |
| distribution_payment | 70 |
| reinvestment | 80 |
| fx_fixing | 90 |
| nav_publication | 100 |

An alternative precedence is allowed only if one authoritative source documents
it for every affected event type and the packet uses it consistently. File row
order, API return order, pagination order, insertion order, hash order, or
wrapper order must never decide event order.

Hard reject on missing key fields, non-comparable versions, duplicate total
keys, or unresolved economically material same-instant ties.

---

## 7. QDII Economic, Publication, First-Visible, And Observation Chronology

For each QDII share class, the future packet must cite official rules and fields
that establish timezone-aware values for:

- `economic_datetime` or valuation date plus proven valuation cutoff;
- `publication_datetime`;
- `first_visible_datetime`;
- probe `observation_datetime`;
- trade/order decision cutoff;
- execution availability and confirmation/settlement timing;
- China and relevant overseas market calendars and timezones;
- domestic holiday, overseas holiday, weekend, delayed publication,
  valuation lag, suspension, and stale-NAV treatment; and
- maximum staleness rule or explicit defer-until-actual-valuation rule.

Required chronology:

```text
economic_datetime <= publication_datetime
publication_datetime <= first_visible_datetime
first_visible_datetime <= observation_datetime
```

Assembly prohibitions:

- no valuation is strategy-eligible before first visibility;
- holiday or stale classification does not create a NAV point;
- no forward-fill;
- no inferred same-day availability;
- no substitution of observation time for first visibility;
- no date-only ordering where intraday order matters.

If official evidence cannot establish historical first visibility, the route is
ineligible for `strategy_as_of_series`. A later probe may not cure that defect
by recording only its own observation time.

---

## 8. FX Source, Currency Mapping, Staleness, Revision, And Anti-Double-Count

### 8.1 Mutually Exclusive Currency Routes

The packet must state native/ledger currency of unit NAV, each distribution,
cash, receivable, reinvestment, and conversion, and prove exactly one of:

1. Official RMB share-class NAV already incorporates portfolio FX and all
   ledger items remain in that class currency, with no added FX return; or
2. Conversion is economically required, with an official FX source, pair, quote
   direction, rate type, fixing/economic datetime, publication and first
   visibility, timezone, calendar, missing/stale rule, version/revision rule,
   rounding, and the one ledger journal where conversion occurs.

### 8.2 Required FX Observation Fields

Each required FX observation must have:

- authority-issued source event ID;
- positive finite rate;
- unambiguous base and quote currencies and quote direction;
- fixing/economic, publication, and first-visible timestamps with timezone;
- source version;
- calendar classification; and
- exactly one ledger conversion journal.

### 8.3 Hard Reject And Only Deterministic Defer

Hard reject when FX is missing; pair/base/quote or direction is ambiguous; rate
is non-positive or non-finite; fixing time/timezone is ambiguous; multiple
conflicting fixings map to one valuation; NAV embedded-FX status is ambiguous;
conversion would double count FX; rate was not visible by strategy cutoff; or
cross-market calendar mapping is undocumented.

`stale_fx` is deterministic defer, not substitution:

```text
requirement_deferred
REAL_SOURCE_PACKET_INCOMPLETE
reason: fx_deferred_pending_authoritative_fixing
```

Defer is allowed only when authority defines exact fixing identity, maximum
staleness in named market-calendar sessions, cross-market holiday treatment, and
as-of version selection. Even then, admit only when age is within the stated
maximum and first-visible timestamp is on or before cutoff; otherwise hard
reject.

`revised_fx` must preserve original and revised rate, version, publication,
visibility, and supersedes relation. As-of series selects only the version
visible by cutoff. Missing revision lineage is a hard reject.

Prohibited: forward-fill, carry-forward, nearest available rate, interpolation,
automatic pair inversion, using current/latest revision for an earlier cutoff,
assuming no conversion is required, and adding FX when NAV already includes it.

---

## 9. Inception-To-Cutoff Completeness And Authoritative No-Event Proof

### 9.1 Declared Interval

Before admission, the packet must declare:

- exact pilot fund/share classes `012922` and `021842`;
- verified inception/effective dates for each; and
- one common cutoff.

This names review scope only and does not approve either fund or source.

### 9.2 Completeness Evidence By Component

| Component | Required pre-probe completeness evidence |
| --- | --- |
| unit NAV | Inception date, range-query/pagination rules, coverage bounds, no-data/error distinction, revision/archive behavior. |
| distributions | Complete event-category definition, inception-to-cutoff query/archive rules, event statuses, authoritative empty/no-event semantics. |
| splits/conversions | Complete supported event taxonomy, archive/query rules, class/code continuity, authoritative empty/no-event semantics. |
| revisions | Original and superseding version availability or documented immutable snapshot/archive regime. |
| timing | Availability of economic, publication, first-visible, and observation identities across the full period. |
| FX | Currency route for the full period; when conversion is required, rate-source coverage and calendar/version rules for every required event. |

### 9.3 Reconciliation Table Template

The future packet must include a reconciliation table keyed by fund/share class
and component:

| Field | Requirement |
| --- | --- |
| `fund_share_class` | Pilot legal identity. |
| `component` | One of unit_nav, distribution, split_conversion, revision, timing, fx. |
| `coverage_start` | Verified inception/effective timestamp. |
| `coverage_end` | Common cutoff. |
| `documented_gaps` | Known gaps with evidence IDs, or `none`. |
| `source_migrations` | Migrations with continuity bridge evidence IDs, or `none`. |
| `no_event_proof_evidence_id` | Required when claiming no events in an interval. |
| `claim_supporting_evidence_id` | Evidence ID for coverage claim. |

Actual row counts and gap results are probe outputs, not pre-probe assumptions.

### 9.4 No-Event And Partial-Sample Rules

A no-event claim is admissible only with:

- authority-issued complete taxonomy;
- declared query/archive scope;
- documented empty-result semantics; and
- an immutable result or official archive reference covering that exact
  interval and share class.

A partial sample is not coverage evidence and must be labelled
`partial_sample_noncoverage`. It cannot be aggregated, extrapolated, or used as
proof that an omitted interval has no event. Missing period, gap, unbridged
migration, partial sample presented as complete coverage, or missing
authoritative no-event proof is a hard reject. A probe may not interpret silence
as completeness.

---

## 10. Artifact Layers: Raw Evidence, Normalized Input, Candidate Output

### 10.1 Strict Layer Separation

| Layer | Content | Retention | Required binding | May be a submitted packet alone? |
| --- | --- | --- | --- | --- |
| `temporary_probe` | Future read-only probe process state only; transient raw response bytes while a separately authorized process runs. | Only named OS temporary directory for that authorization, e.g. `%TEMP%\\real_source_probe\\<authorization_id>`. Must be removed before authorization closes. Never write to this repository, `data/**`, `results/**`, undeclared cache, notebook/shell history, log, or undeclared temp path. | Authorization ID and declared channel; no packet evidence ID. | No. |
| `frozen_raw_evidence` | Original immutable bytes, request identity, raw response headers/metadata collected under a separate persistent-evidence authorization. | Named immutable storage root outside the temporary-probe directory; recorded in packet manifest. | SHA-256, source identity, request identity, retrieval/observation time, source/schema version, parent `evidence_id`. | Only as raw layer of a later submitted packet; never alone. |
| `normalized_input` | Deterministic representation derived from frozen raw evidence. | Separately authorized immutable root distinct from raw. | Its SHA-256 and every parent raw SHA-256, transform/checker/config/commit version, row/event locator, source event ID, source version. | Only with complete raw parent chain; not production data. |
| `candidate_output` | Unverified candidate observation or series. | Separately authorized immutable root distinct from raw and normalized. | Full parent chain as above. | Never without a later independent admission decision; not production data. |

### 10.2 Layer Transition Rules

- Temporary probe must not automatically create a frozen artifact or real
  evidence packet.
- Persistent evidence collection requires a later explicit separate
  authorization that names storage root and scope.
- A future read-only probe may not normalize raw bytes or create derived
  candidate output unless a later separate authorization explicitly permits the
  named frozen layers and records parent-child provenance.
- Probe output remains `candidate_unverified` and non-production even when it
  includes a checksum.
- Checksum alone does not establish source identity, authority, permission, or
  admission.

### 10.3 Stdout Constraint For Any Future Probe

Only this non-content summary may later be printed to stdout:

```text
authorization_id
declared_endpoint_id
request_count
response_status_class
declared_field_names
record_count
declared_date_bounds
sha256_values_when_separately_authorized
```

Stdout and stderr must not contain raw bytes, individual NAV/FX/event values,
headers, credentials, cookies, query values, URLs containing identifiers, or a
normalized/candidate record.

---

## 11. File Naming, Directory Layout, Immutable Artifacts, Checksum, Manifest, Provenance

### 11.1 Future Packet Root Layout

This layout is a design freeze only. Creating these directories or files is
forbidden until a later assembly authorization exists. They must not be created
under `data/**` or `results/**`.

```text
docs/evidence_packets/akshare_adjusted_nav_candidate/
  packets/
    <packet_id>/
      PACKET_MANIFEST.md
      PACKET_MANIFEST.sha256
      inventory/
        evidence_inventory.csv
        evidence_inventory.sha256
      raw/
        <evidence_id>/
          meta.json
          payload.bin_or_original_extension
          payload.sha256
          request_identity.json
      normalized/                  # only if separately authorized
        <artifact_id>/
          meta.json
          payload.*
          payload.sha256
          parent_links.json
      candidate/                   # only if separately authorized
        <artifact_id>/
          meta.json
          payload.*
          payload.sha256
          parent_links.json
      claims/
        claim_to_evidence_map.md
      matrix/
        R-01_decision_record.md
        ...
        R-15_decision_record.md
      provenance/
        row_event_provenance.csv
        supersession_graph.csv
```

### 11.2 Naming Conventions

| Object | Naming rule |
| --- | --- |
| `packet_id` | `rsp_<pilot_scope>_<cutoff_yyyymmdd>_<utc_timestamp>_<short_hash>` |
| `evidence_id` | `ev_<component>_<publisher_slug>_<seq>` stable for the packet life. |
| Raw payload filename | Preserve original extension when known; otherwise `.bin`. |
| Checksum files | Adjacent `*.sha256` containing one lowercase hex digest and the basename. |
| Decision records | Exactly `R-XX_decision_record.md` for matrix rows. |

### 11.3 Inventory Row Schema

Every inventory row must include:

| Field | Requirement |
| --- | --- |
| `evidence_id` | Unique stable packet identifier. |
| `source_component` | `unit_nav`, `distribution`, `split_conversion`, `revision`, `timing`, `fx`, `coverage`, `terms`, or `probe_design`. |
| `publisher` | Legal or official publisher identity. |
| `title_or_dataset` | Document, endpoint, archive, file, or dataset name. |
| `official_reference` | Stable URL, endpoint identity, document number, or offline reference. |
| `version_identity` | Version, effective date, release ID, or explicit `not_versioned` explanation. |
| `published_at` | Publication date/time and timezone when supplied by authority. |
| `retrieved_at` | Retrieval date/time and timezone. |
| `scope` | Fund/share class, fields, event category, and time period. |
| `local_artifact` | Offline packet path if immutable copy submitted; otherwise `none`. |
| `sha256` | Required for each offline artifact; otherwise `not_applicable`. |
| `claim_supported` | Narrow statement this item proves. |
| `limitations` | Missing periods, fields, classes, timestamps, revision history, or legal limits. |
| `intake_status` | One of the statuses in section 12. |
| `layer` | `documentary`, `frozen_raw_evidence`, `normalized_input`, or `candidate_output`. |

### 11.4 Row-Level And Event-Level Provenance

Every child artifact must name parent SHA-256 and parent `evidence_id`. Every
row and event must name:

- raw SHA-256;
- byte/row locator;
- source event ID;
- source version; and
- transform/checker/config/commit versions that produced a normalized or
  candidate child.

A revision must preserve both before and after values and record `supersedes`
and `superseded_by`. Destructive overwrite is prohibited.

### 11.5 Immutable Artifact Rules

- Raw payloads are write-once.
- Any correction creates a new evidence ID or a new source-versioned artifact;
  it never mutates prior bytes.
- Manifest checksum covers the inventory and the declared artifact set.
- A claim is admissible only when its `evidence_id` maps to one immutable
  artifact or official reference and, for a local artifact, the declared
  SHA-256, source identity, retrieval time, source version, and schema version.

---

## 12. Intake Status, Acceptance Conditions, Hard Reject, And Deterministic Defer

### 12.1 Common Intake Statuses

| Status | Meaning | Packet effect |
| --- | --- | --- |
| `not_received` | Item absent. | Packet remains incomplete. |
| `received_incomplete` | Partial material; required bindings missing. | Packet remains incomplete. |
| `received_candidate` | Author asserts completeness for that item. | Still unverified. |
| `hard_rejected` | Objective hard-reject condition found. | Row cannot pass; packet fails or returns incomplete. |
| `defer_pending_named_evidence` | Only R-06 residual/fee defer or R-08 stale_fx defer. | `REAL_SOURCE_PACKET_INCOMPLETE`; no eligibility. |
| `accepted_for_review` | Custodian receipt-recorded with complete decision-record fields. | Reviewable; not passed. |
| `requirement_passed` | Independent Sol decision only. | Row-level only; not packet approval. |
| `requirement_rejected` | Independent Sol decision only. | Packet review failed or incomplete path. |
| `requirement_deferred` | Independent Sol decision only for named defer rows. | Incomplete; no permission. |

### 12.2 Acceptance Conditions Before Independent Review

A packet may be marked `REAL_SOURCE_PACKET_REVIEW_READY` only when the custodian
verifies:

- every section 4-13 contract item is present and mapped to admissible evidence
  IDs;
- inventory, checksums, and parent links are complete for all local artifacts;
- no critical claim relies only on wrapper behavior, field-name inference,
  current observation, or undocumented source behavior;
- terms permit the exact proposed later probe method;
- source identity, economics, timing, versions, and completeness are known
  before any probe;
- the probe envelope is deterministic, bounded, read-only, no-write, and
  fail-closed; and
- the exact approved contract revision
  `e2e11a126210d84d47ffd8efd72955e9b68a9167` is bound in the packet.

Author self-classification never equals independent PASS.

### 12.3 Hard Reject Catalog For Assembly

Any one of the following requires `REAL_SOURCE_PACKET_INCOMPLETE` or
`REAL_SOURCE_PACKET_REVIEW_FAILED`; silent cleanup, substitution, or preferred
selection is prohibited:

- unknown legal publisher, upstream authority, endpoint/file identity, terms,
  access method, or source version;
- terms that prohibit or do not cover the proposed automated/read-only method;
- secrets embedded in evidence or commands;
- unit NAV inferred from generic `nav` or confused with `acc_nav`, cumulative,
  adjusted, estimate, or market price;
- missing official dividend, split/conversion, share-class, or no-event
  semantics;
- missing reinvestment price/path, ratio direction, currency, fee/tax,
  fractional treatment, or event ordering;
- current-state overwrite without historical versions or immutable snapshots;
- `nav_date`, date-only `ann_date`, or probe observation time substituted for
  historical publication/first visibility;
- missing QDII holiday, lag, stale, calendar, or execution-availability rules;
- undocumented or double-counted FX;
- missing, non-positive, non-finite, stale outside explicit defer rule, revised
  without lineage, cutoff-invisible, timezone-ambiguous, pair/direction-
  ambiguous, calendar-misaligned, or conflicting FX fixing;
- incomplete inception-to-cutoff enumerability, undocumented pagination, empty
  response treated as no-event, partial sample asserted as full coverage, or
  missing authoritative no-event proof;
- missing required field; unparseable date/time/timezone/currency/number; value
  outside documented domain; missing basis/class/currency/source identity;
  duplicate valuation date, business key, source event ID, or total event key;
  non-monotonic time axis; conflicting same-identity/version values; or
  prohibited fill/backfill/interpolation/date substitution/row drop/guessing/
  automatic correction/preferred-value selection;
- missing event-chain link, source event ID, checksum, version, provenance
  parent, row/event locator, transform/checker/config/commit version, or
  revision/supersedes relation;
- missing total-order key, use of file/API/wrapper order, non-comparable source
  version, or unresolved economically material same-instant tie;
- missing or nonclosing split/conversion bridge, incompatible NAV basis,
  unexplained residual, error beyond fixed tolerance, missing
  cash-in-lieu/fractional/fee/tax treatment, non-gross or unknown gross/net
  consideration, duplicated or negative holder fee, unknown fee assumed zero,
  or ambiguous class mapping;
- temporary-probe raw persistence outside declared directory, undeclared
  cache/temp/log/history write, missing cleanup proof, automatic frozen
  artifact creation, or treating checksum-bearing probe output as approved
  source artifact;
- a probe proposed to discover field meaning, permissions, timing semantics, or
  completeness rules;
- unbounded query, full-universe query, backfill, transform, adjusted-NAV
  calculation, real backtest, persistent data/result write, or Gate action; or
- any claim that packet admission or probe success approves a source, transform,
  adjusted NAV, return result, strategy use, or production use.

### 12.4 Allowed Deterministic Defer Only

| Defer code | Condition | Result | Permission granted |
| --- | --- | --- | --- |
| `continuity_deferred_pending_settlement` | R-06 only: `UNSETTLED_RESIDUAL` or fully evidenced unsettled holder fee/tax with fixed authoritative settlement identity/time/terms. | `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`. | None. |
| `fx_deferred_pending_authoritative_fixing` | R-08 only: `stale_fx` under exact authority-defined fixing, maximum staleness, calendar, and as-of rule. | `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`. | None. |

All other unknown/missing/ambiguous conditions are hard reject. Defer never
sets probe eligibility or raises any flag.

---

## 13. Temporary Probe Products Versus Persistable Frozen Products

### 13.1 Boundary Table

| Concern | Temporary probe product | Persistable frozen product |
| --- | --- | --- |
| Authorization | Separate bounded probe execution authorization. | Separate persistent-evidence or normalization authorization. |
| Location | Named OS temp directory only. | Named immutable storage root recorded in manifest. |
| Lifetime | Deleted before authorization closes. | Write-once retention for review and audit. |
| Packet evidence ID | None. | Required. |
| May enter repository docs packet tree | No. | Only under later assembly/persistent-evidence authorization and never under `data/**` or `results/**`. |
| May become production input | No. | No, not from this stage. |
| Checksum meaning | Observation integrity only, still `candidate_unverified`. | Provenance binding only; still not admission. |

### 13.2 Automatic Promotion Prohibitions

- Temporary probe success does not create frozen raw evidence.
- Frozen raw evidence does not create normalized input.
- Normalized input does not create admitted candidate output.
- Candidate output does not create source approval, adjusted NAV approval,
  backtest permission, or Gate unlock.
- No checksum, manifest row, or green transport status auto-sets
  `read_only_evidence_probe_eligible=true`.

### 13.3 Cleanup And Violation Handling

Any undeclared write or failure to remove the named temporary-probe directory
invalidates that probe observation and must be reported as
`temporary_probe_persistence_violation`. It cannot be reclassified as evidence.

---

## 14. Change, Expiry, Withdrawal, And Revalidation

### 14.1 Invalidation Triggers

Any of the following immediately invalidates an assembly-plan approval, a
packet admission, or a probe-eligibility state that depended on the changed
object:

- source version, schema, terms, endpoint, host, or method change;
- historical data, event record, FX source, or archive change;
- transform, checker, config, or commit change affecting derived layers;
- provenance break, checksum mismatch, or missing parent link;
- evidence artifact replacement, withdrawal, or supersession;
- pilot scope, cutoff, or route-class change; or
- contract normative text change.

### 14.2 Fallback States

| Invalidated object | Fallback state | Required recovery |
| --- | --- | --- |
| Assembly plan | Return to `ASSEMBLY_PLAN_REVIEW_READY` for the revised plan. | New independent Sol design review. |
| Contract design | `REAL_SOURCE_CONTRACT_REVIEW_READY` for the revised contract. | New independent Sol contract review. |
| Submitted packet | `candidate_unverified` or `evidence_incomplete` as applicable. | Replace affected evidence IDs; new independent packet review. |
| Probe eligibility | Clear eligibility; return packet to unverified/incomplete path. | Revalidate affected R-01 through R-13; new independent PASS; separate execution authorization still required later. |

### 14.3 Revalidation Rules

- No actor may reuse an earlier approval for a changed revision.
- Revalidation must bind the exact new immutable artifact hashes and evidence
  IDs.
- Partial revalidation is allowed only for rows whose evidence IDs are unchanged
  and whose claims do not depend on changed artifacts; all affected rows require
  new independent decisions.
- Expired terms hard-reject R-02 until current terms covering the exact method
  are submitted.
- Withdrawn authority documents hard-reject any claim that depended on them.

---

## 15. Future Limited Read-Only Probe: Minimum Authorization Boundary

This section designs a future probe envelope only. It does not authorize a
probe. A probe remains ineligible until:

1. this assembly plan independently passes design review;
2. a later assembly authorization exists and an actual packet is submitted;
3. independent packet admission records PASS for R-01 through R-15; and
4. a still later explicit bounded execution authorization names the operator,
   window, and envelope.

### 15.1 Minimum Authorization Envelope

| Control | Frozen requirement |
| --- | --- |
| Endpoints/files | Only those named in the admitted packet inventory. |
| Method | Read-only; no source-side mutation; no login/account/config changes. |
| Pilots | Only `012922` and `021842`. |
| Date windows | Exact requested windows frozen in the execution authorization. |
| Pagination | Declared page size and maximum pages; stop on documented termination. |
| Max calls | Declared non-zero integer cap; stop when reached. |
| Max bytes | Declared byte cap; stop when reached. |
| Timeout | Declared per-request and wall-clock limits. |
| Retry | Declared finite retry only for transport class failures; no semantic retry. |
| Credentials | Requirement/scope description only; never print or persist secrets. |
| Output channels | All of stdout, stderr, HTTP cache, library cache, temp directory, logs, command/notebook history, and any file path must be declared in advance. |
| Temp directory | Only `%TEMP%\\real_source_probe\\<authorization_id>` or the exact named equivalent in the authorization. |
| Cleanup | Mandatory removal before authorization closes; cleanup proof required. |
| Stdout content | Non-content summary only, per section 10.3. |

### 15.2 Budget Defaults For A Future Authorization Request

These are design ceilings for a later authorization request, not permission to
run:

```text
max_share_classes: 2
max_components_per_class: unit_nav, distribution, split_conversion, revision_or_archive, fx_if_required
max_requests_total: <= 40
max_bytes_total: <= 25 MiB
max_wall_clock: <= 30 minutes
max_retries_per_request: <= 2
allowed_hosts: only hosts bound in admitted packet evidence IDs
```

A later authorization may only tighten these ceilings, never silently enlarge
them without a new authorization record.

### 15.3 Stop Conditions

Stop immediately and fail closed on:

- redirect to an unknown host;
- schema drift versus admitted field dictionary;
- terms or version mismatch versus admitted evidence;
- credential or rate-limit error;
- request, byte, or wall-clock budget exhaustion;
- any request outside the frozen envelope;
- undeclared write path detection; or
- missing cleanup capability.

### 15.4 Prohibited Probe Actions

- backfill, transform execution, adjusted-NAV calculation, backtest, checker,
  pytest, pipeline, factor mining, optimization, shadow, production,
  market/news/LLM flow, or Gate re-evaluation;
- writing `data/**`, `results/**`, manifest, allowlist, or pilot-NAV artifacts
  unless a still separate persistent-evidence authorization exists and names
  the exact path outside those trees as required by the contract;
- discovering field meaning, permissions, timing semantics, or completeness
  rules;
- normalizing raw bytes or creating candidate output under probe authorization
  alone; and
- treating transport success as source approval.

### 15.5 Expected Probe Outcomes As Observations Only

A successful response proves transport only until identity, schema, semantics,
timing, completeness, and immutable snapshot are independently reviewed.
Expected observation classes:

```text
transport_ok_schema_matches
transport_ok_schema_drift
transport_error
empty_result_semantics_observed
pagination_termination_observed
duplicate_or_revision_signal_observed
temporary_probe_persistence_violation
envelope_violation
```

None of these observation classes sets probe eligibility, packet admission, or
Gate state.

---

## 16. Auditable Acceptance Matrix Mapping R-01 Through R-15

This matrix maps assembly deliverables to the approved contract requirements.
Decision actors and result states remain exactly those in contract section 14.
This plan does not decide any row.

| Requirement | Assembly deliverable | Objective pass condition | Hard rejection | Deterministic defer | Decision actor | Pass result | Reject result | Defer result | Next permission by result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R-01 source identity | Inventory evidence IDs for legal publisher, owner, endpoint/file, wrapper mapping, source/schema version, retrieval binding. | Every claimed source component has all bindings in contract sections 3-5 and 4.1. | Wrapper substitutes for authority; any identity/version/schema binding absent. | Not permitted. | Independent Sol reviewer. | `requirement_passed`; lifecycle remains review-eligible/review-ready; no promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | None. | Pass: evaluate R-02 only. Reject: replace R-01 evidence via incomplete path. |
| R-02 license | Terms evidence ID with version/effective date and exact access/retention method. | Terms explicitly permit declared read-only method and declared retention. | Terms prohibit, expire, contradict, or omit declared method. | Not permitted. | Independent Sol reviewer. | Same non-promoting pass result. | `REAL_SOURCE_PACKET_REVIEW_FAILED`. | None. | Pass: R-03 only. |
| R-03 schema and field parsing | Official dictionary evidence ID for every inspected field/type/unit/null/order/error semantic. | Each required field parses exactly into documented type/unit/timezone. | Missing required field; unparseable date/time/timezone/currency/number; schema drift. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-04 only. |
| R-04 NAV basis and identity | Official `unit_nav` field evidence ID, share-class/currency/basis identity, embedded-FX statement. | Field is official unit NAV for exactly one legal share class/currency/basis. | Generic/accumulated/adjusted/estimated/market value used as unit NAV; identity unclear. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-05 only. |
| R-05 distributions and reinvestment | Evidence IDs for category scope, notice/event IDs, entitlement/ex/payment/reinvestment path, amount/currency/fee/tax/rounding, visibility. | Every required distribution leg maps to evidence and section 9.1 order. | Missing path, price/formula, currency, fee/tax/rounding, event ID, visibility, or ordering. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-06 only. |
| R-06 splits, conversions, classes | Evidence IDs for taxonomy, class mapping, directed ratio, gross consideration, holder-borne positive fee/tax, bearer, currency/FX, timestamps, section 8.1 bridge. | Directed share bridge and gross-to-net value bridge both close within `epsilon`; `F_event >= 0` deducted once from `V_pre_gross`; exclusive dispositions; exact class identity. | Any section 8.1.4 hard-reject scenario; missing bridge input/provenance; incompatible basis; ambiguous class; ratio inversion; fee double count; unknown gross/net; `F_event < 0`. | Only fixed-authority unsettled residual or fully evidenced unsettled holder fee/tax. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | `REAL_SOURCE_PACKET_INCOMPLETE` reason `continuity_deferred_pending_settlement`. | Pass: R-07 only. Defer: submit only named settlement evidence. |
| R-07 QDII chronology | Evidence IDs for economic/publication/visible/observation timestamps and named market calendars. | Every record satisfies `economic <= publication <= visible <= observation` with timezone-aware instants. | Date-only inference where intraday order matters; synthetic holiday NAV; cutoff-invisible record. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-08 only. |
| R-08 FX | Evidence IDs for native/ledger currency, embedded-or-conversion route, pair/direction/fixing/version/calendar, and journal. | Exactly one route applies; all mandatory section 11.1 fields exist; rate positive/finite. | Any section 11.1 hard-reject condition or double conversion. | Only `stale_fx` under section 11.1. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | `REAL_SOURCE_PACKET_INCOMPLETE` reason `fx_deferred_pending_authoritative_fixing`. | Pass: R-09 only. Defer: submit only named FX evidence. |
| R-09 completeness and no-event proof | Inception/cutoff, pagination/archive, coverage reconciliation, migration, and authoritative no-event evidence IDs. | Every component covers the full interval or has exact authoritative no-event proof. | Missing interval, partial sample asserted complete, undocumented empty result, gap, or unbridged migration. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-10 only. |
| R-10 revisions and as-of | Version keys, original/revised values, timestamps, supersedes links, frozen lineage evidence IDs. | Historical as-of selection uses only records visible by cutoff and preserves all versions. | Destructive overwrite, missing lineage, or later revision used before visibility. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-11 only. |
| R-11 checksum and provenance | Section 4.1 artifact manifest with all raw/normalized/candidate SHA-256 parent links and row/event locators. | Every child reaches immutable raw evidence and all required identity/version/tool bindings exist. | Missing checksum, parent, locator, source/version, transform/checker/config/commit binding, or undeclared persistence. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-12 only. |
| R-12 deterministic event order | All section 9.1 key fields, authority precedence evidence when applicable, and source event IDs. | Every event has a unique total key and identical inputs yield identical order. | File/API/wrapper order used; missing key; non-comparable version; unresolved material tie. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-13 only. |
| R-13 probe boundary | Frozen envelope, endpoint/method/window/call/byte cap, all output channels, temp cleanup, and no-write controls. | Design names every channel and permits only section 4.1 temporary behavior. | Out-of-envelope flow, undeclared persistence, absent cleanup, prohibited write, or automatic promotion. | Not permitted. | Independent Sol reviewer. | Non-promoting pass. | Review failed. | None. | Pass: R-14 only. |
| R-14 contract design review | Revised contract, independent review record, and status record. | Independent Sol reviewer records `PASS` for exact contract revision. | Author self-approval, skipped review, or `PASS_WITH_REQUIRED_CHANGES`. | Not permitted. | Independent Sol reviewer. | Only independent PASS may set `REAL_SOURCE_CONTRACT_APPROVED`; packet remains not submitted until later. | `REAL_SOURCE_CONTRACT_REVIEW_FAILED`. | None. | Pass: evaluate R-15 only after a later actual packet is submitted; no probe or source permission. |
| R-15 packet admission review | Complete packet, all prior matrix decision records, and approved exact contract revision. | Independent Sol reviewer records PASS for R-01 through R-14 on that immutable packet and exact approved contract. | Any failed/hard-rejected row, author decision, missing record, or unapproved/changed contract. | Not permitted. | Independent Sol reviewer. | Matrix complete; only independent Sol may set `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` under section 15.1. | `REAL_SOURCE_PACKET_REVIEW_FAILED`. | None. | Pass: no operational action; separately authorized bounded execution request is the only later possible step. |

### 16.1 Matrix Aggregation Under This Plan

`matrix_complete` is a decision-record predicate, not a packet state. It is true
only when every mandatory R-01 through R-15 record is `requirement_passed`,
every mandatory evidence item is complete, and the exact contract and packet
revisions remain bound to their provenance records.

- Any hard-rejected row prevents `matrix_complete` and prevents entry to
  `review_eligible` or `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`.
- Any R-06 or R-08 deterministic defer prevents `matrix_complete` and prevents
  eligibility until named evidence is supplied and independently re-evaluated.
- A row-level pass is not packet approval, source approval, probe eligibility,
  transform approval, adjusted NAV approval, backtest permission, or Gate
  unlock.
- No actor may automatically promote a state.

### 16.2 Current Matrix Status Under This Plan

| Requirement | Current status under this plan |
| --- | --- |
| R-01 through R-13 | Not evaluable: no real packet submitted. |
| R-14 | Satisfied for contract design only by existing independent PASS on `e2e11a126210d84d47ffd8efd72955e9b68a9167`; not re-opened by this assembly plan. |
| R-15 | Not started: `REAL_SOURCE_PACKET_NOT_SUBMITTED`. |

This assembly plan does not evaluate, pass, defer, or reject any matrix row.

---

## 17. Assembly Work Breakdown For A Later Authorization

This is a future work order only. None of it is authorized by this document.

1. Bind pilot identities, common cutoff, and rejected-route boundary.
2. Assemble Tier-1/2 documentary evidence for unit NAV identity, terms, and
   field dictionary.
3. Assemble distribution and reinvestment category/archive evidence.
4. Assemble split/conversion/share-class taxonomy and bridge-input evidence.
5. Assemble revision/as-of and archive or snapshot-regime evidence.
6. Assemble QDII chronology and calendar evidence.
7. Assemble FX route evidence and anti-double-count statement.
8. Assemble inception-to-cutoff completeness and no-event proof evidence.
9. Build inventory, checksums, claim map, and provenance graph without creating
   production series.
10. Draft probe envelope against admitted evidence IDs only.
11. Packet custodian receipt-records the immutable packet.
12. Independent Sol packet reviewer evaluates R-01 through R-15.
13. Only after R-15 PASS may a separate bounded probe execution authorization be
    requested.

---

## 18. Relationship To Existing Packet Documents

| Document | Relationship |
| --- | --- |
| `minimum_real_source_evidence_packet_contract.md` | Normative admission contract; this plan is subordinate assembly design. |
| `total_return_transform_proof_contract.md` | Governs later ledger/event/FX/timing mechanics; not authorized by this plan. |
| `offline_evidence_request_template.md` | May be used later to request materials; not a substitute for evidence. |
| `offline_evidence_intake_packet_template.md` | May record future intake receipts; not admission. |
| `offline_evidence_review_checklist.md` | Later completeness aid only. |
| `source_approval_review_rubric.md` | Later source-approval stage only; after packet and other gates. |
| `source_approval_decision_record_template.md` | Later independent source-approval record only. |
| Synthetic fixture reviews | Synthetic mechanics only; cannot substitute for real packet review. |

If requirements conflict, the stricter identity, timing, completeness,
non-lookahead, or non-promotion rule controls.

---

## 19. Final Status And Only Next Step

### 19.1 Final Status Of This Document

```text
document_class: docs_only_assembly_plan
assembly_plan_status: ASSEMBLY_PLAN_REVIEW_READY
assembly_plan_approved: false
real_source_contract_status: REAL_SOURCE_CONTRACT_APPROVED
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
transform_approval_status: not_approved
adjusted_nav_source_approved: false
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

### 19.2 Non-Promotion Affirmation

This design must not automatically set probe eligibility. It must not raise any
Gate or allowed flag. Authoring, committing, or indexing this plan changes none
of the blocked states listed above.

### 19.3 Only Next Step

The only next step is an independent Sol design review of the fixed commit that
contains this assembly plan. That review may not assemble evidence, execute a
probe, modify the contract, or unlock any gate. Until that independent review
records PASS for this exact plan revision, assembly remains unauthorized and
the packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`.
