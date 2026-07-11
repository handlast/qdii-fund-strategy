# Minimum Real-Source Evidence Packet Contract

## 1. Purpose And Decision Boundary

This contract defines the minimum documentary evidence that a real-source
route must provide before a later, separately authorized read-only evidence
probe may be considered. It applies to the candidate route that would combine
official unit NAV with official distributions, splits/conversions, source
revisions, QDII timing, and any required FX evidence to construct a
performance-only total-return series.

This is a pre-probe admission contract. It is not evidence intake, a probe
authorization, a source approval, a transform approval, adjusted NAV approval,
a backtest, or a Gate unlock. Passing this contract means only that a bounded
probe can be specified without asking live data to supply missing legal,
economic, identity, or timing semantics.

The current direct-route decisions remain unchanged:

- Eastmoney through AkShare is rejected as a direct adjusted NAV source.
- Tushare `fund_nav` is rejected as the sole direct total-return basis.
- Official unit NAV plus official corporate-action events remains a candidate
  route only.

Current state remains `BACKTEST_ELIGIBILITY_BLOCKED` and
`BACKTEST_CREDIBILITY_BLOCKED`. Every allowed flag remains false.

## 2. Governing Principle

A probe may test whether a documented source behaves as documented. It may not
discover or invent the meaning of a field, the legal permission to access it,
the identity of its publisher, the economic treatment of an event, the first
time a value was visible, or whether an incomplete event response means that
no event occurred.

Therefore the pre-probe packet must establish, from official or otherwise
authoritative documentary evidence:

1. who publishes and owns each source component;
2. exactly which endpoint, page, file, notice archive, or dataset will be read;
3. why the proposed access and limited evidence use are permitted;
4. what every required field and time means;
5. how source versions, corrections, withdrawals, and supersession work;
6. how completeness from fund/share-class inception through the declared
   cut-off can be demonstrated; and
7. a bounded, no-mutation probe envelope that tests facts rather than filling
   contract gaps.

A library, adapter, web page label, screenshot, field name, successful HTTP
response, agreement between multiple wrappers, or current-state CSV cannot
replace this evidence.

## 3. Source Authority And Evidence Quality

Each submitted claim must cite an immutable offline copy or a stable official
reference with document title, publisher, URL or dataset identifier, section or
field location, publication/effective date, retrieval date, and checksum where
an offline copy exists.

Evidence authority is ranked as follows:

1. fund manager, fund legal document, regulator, exchange, official disclosure
   archive, or the legal data publisher;
2. an official vendor contract, schema, or manual that identifies its upstream
   authority and supplied semantics;
3. a transport library's documentation or source code, only to prove transport
   and field mapping to an already identified authoritative upstream source.

Tier 3 evidence cannot prove economic semantics, completeness, permission, or
first visibility by itself. Search snippets, unattributed mirrors, community
posts, inferred behavior, and screenshots without source/version identity are
inadmissible.

If AkShare or another library is proposed, the packet must separately identify
the legal publisher, upstream endpoint, library role, library/package version,
mapping code/version, and any normalization performed. The library is a
transport or adapter, not the source owner.

## 4. Required Packet Manifest

The packet must contain a single inventory that assigns a stable evidence ID
to every submitted item. Each inventory row must include:

| Field | Requirement |
| --- | --- |
| `evidence_id` | Unique, stable packet identifier. |
| `source_component` | `unit_nav`, `distribution`, `split_conversion`, `revision`, `timing`, `fx`, `coverage`, `terms`, or `probe_design`. |
| `publisher` | Legal or official publisher identity. |
| `title_or_dataset` | Document, endpoint, archive, file, or dataset name. |
| `official_reference` | Stable URL, endpoint identity, document number, or offline reference. |
| `version_identity` | API/schema/package/document version, effective date, release ID, or explicit `not_versioned` explanation. |
| `published_at` | Publication date/time and timezone when supplied by the authority. |
| `retrieved_at` | Evidence retrieval date/time and timezone. |
| `scope` | Fund/share class, fields, event category, and time period supported by the item. |
| `local_artifact` | Offline packet path if an immutable copy is submitted; otherwise `none`. |
| `sha256` | Required for each submitted offline artifact; otherwise `not_applicable`. |
| `claim_supported` | Narrow statement this item proves. |
| `limitations` | Missing periods, fields, classes, timestamps, revision history, or legal limits. |

Every claim in the source-component sections below must point to one or more
inventory evidence IDs. A URL list without claim mapping is incomplete.

## 5. Common Source Identity Contract

For every source component, the packet must provide:

- legal provider, data owner, publisher, and source authority;
- relationship among the fund manager, official disclosure platform, vendor,
  AkShare or other wrapper, and the proposed endpoint;
- exact endpoint/page/file/table/archive identifier, host, documented method,
  required parameters, code/share-class format, pagination or export rules,
  and response format;
- applicable terms or license version and effective date, permitted research
  access, permitted local evidence retention, redistribution/quotation limits,
  attribution, credentials, rate limits, payment limits, and automation rules;
- source/API/schema/document version, historical revision policy, and a method
  to bind each later response to that version or retrieval snapshot; and
- original field dictionary, types, units, currency, timezone, null markers,
  duplicate behavior, ordering, pagination termination, and error/no-data
  semantics.

Permission must cover the actual proposed method. General website access does
not prove permission for automated API use, scraping, bulk pagination, local
retention, or redistribution. Missing, contradictory, expired, or method-
incompatible terms reject pre-probe admission.

Credentials may be described by requirement and scope only. Tokens, cookies,
passwords, account IDs, and secret values must not enter the packet, command,
stdout, logs, screenshots, or review record.

## 6. Official Unit NAV Evidence

The unit NAV component must be first-party official evidence or an
authoritative route traceable to it. Before a probe, the packet must prove:

- exact fund code, legal fund name, share-class identity, class currency,
  inception/effective date, and code/class changes;
- the exact source field is official unit NAV, not legacy `nav`, accumulated
  NAV, cumulative NAV, adjusted NAV, estimated NAV, intraday estimate, market
  price, or a wrapper-created value;
- value unit, decimal/rounding rules, valuation date/economic datetime,
  valuation currency, and whether the published RMB-class NAV already embeds
  portfolio FX effects;
- publication and correction mechanism, including which source record or
  notice establishes publication and first visibility;
- endpoint range, pagination, maximum window, duplicate/no-data semantics, and
  how the full inception-to-cutoff interval can be enumerated; and
- a documented immutable version key or a snapshot method that preserves the
  response exactly as observed.

An endpoint exposing only `nav_date` or a date-only `ann_date` does not prove
publication datetime or `first_visible_datetime`. A current historical table
without revision history cannot by itself prove what a strategy could see at a
past decision cutoff.

## 7. Official Distribution Evidence

The distribution component must identify the official announcement source and
the structured endpoint/file, if different. It must establish the ability to
enumerate every distribution from inception through cut-off and distinguish an
empty response from an authoritative no-event result.

Required semantics are:

- fund/share class and notice identity;
- event type and status;
- announcement, correction, withdrawal, and supersession identity;
- record/entitlement date and time;
- ex-dividend or receivable-recognition date and time;
- amount per unit, entitled-unit rule, native currency, and rounding;
- payment date/time and cash path;
- reinvestment availability, allocation date/time, price or price formula,
  currency, FX, fee, tax, fractional-unit, and rounding rules; and
- publication datetime, first-visible evidence, and execution availability
  where relevant.

The source must distinguish cash payment, cash retained, automatic
reinvestment, optional reinvestment, and direct receivable-to-unit paths. The
packet may not assume reinvestment from the existence of a dividend or infer a
reinvestment price from adjacent NAV rows.

## 8. Official Split, Conversion, And Share-Class Evidence

The packet must identify an official source capable of enumerating splits,
unit consolidations, mergers, fund conversions, share-class conversions, code
changes, and other unit-count discontinuities from inception through cut-off.
For every supported event type, its documentation must define:

- before/after fund and share-class identities;
- event status, effective economic datetime, publication datetime, and first
  visibility;
- ratio direction and pricing basis;
- cash or other consideration;
- fractional-unit, compensation, fee, tax, and rounding rules;
- ordering relative to NAV valuation and distributions; and
- correction, withdrawal, and supersession behavior.

An endpoint containing only a split ratio without direction, effective time,
class mapping, fractional treatment, or version identity is insufficient.
Silence or an empty response is not no-event proof unless the authority
documents complete category coverage and empty-response semantics.

## 9. Revision And As-Of History Evidence

All unit NAV and event routes must expose or permit preservation of:

- a stable business key and an immutable source-version key;
- original publication datetime and `first_visible_datetime`;
- correction/withdrawal publication datetime and first visibility;
- status and `supersedes`/`superseded_by` relationship;
- the original and revised values without destructive overwrite; and
- deterministic as-of selection for an arbitrary historical cutoff.

If a source overwrites history, the packet must provide an authoritative
archive or a pre-existing immutable snapshot regime that can reconstruct what
was visible at each decision cutoff. A future probe cannot manufacture past
visibility by observing the endpoint today.

The proposed route must label outputs separately:

- `performance_economic_series`: may use the latest valid versions for
  retrospective performance measurement only; and
- `strategy_as_of_series(cutoff)`: may select only versions with
  `first_visible_datetime <= cutoff` for that specific historical decision.

Absence of as-of evidence blocks any strategy-use probe. It does not become
acceptable through a retrospective series label.

## 10. QDII Publication And Visibility Evidence

For each QDII share class, the packet must cite official rules and fields that
can establish, with timezone-aware values:

- `economic_datetime` or valuation date plus a proven valuation cutoff;
- `publication_datetime`;
- `first_visible_datetime`;
- probe `observation_datetime`;
- trade/order decision cutoff;
- execution availability and applicable confirmation/settlement timing;
- China and relevant overseas market calendars and timezones;
- domestic holiday, overseas holiday, weekend, delayed-publication,
  valuation-lag, suspension, and stale-NAV treatment; and
- any maximum staleness rule or an explicit defer-until-actual-valuation rule.

The required chronology is:

```text
economic_datetime <= publication_datetime
publication_datetime <= first_visible_datetime
first_visible_datetime <= observation_datetime
```

No valuation may be strategy-eligible before its first visibility. A holiday
or stale classification does not create a NAV point. Forward-fill, inferred
same-day availability, observation time substituted for first visibility, and
date-only ordering where intraday order matters are prohibited.

If official evidence cannot establish first visibility historically, the
route is ineligible for `strategy_as_of_series`. A later probe may not cure
that defect by recording only its own observation time.

## 11. Currency And FX Evidence

The packet must state the native/ledger currency of unit NAV, each distribution,
cash, receivable, reinvestment, and conversion. It must prove one of these
mutually exclusive routes:

1. the official RMB share-class NAV already incorporates portfolio FX and all
   ledger items remain in that class currency, with no added FX return; or
2. a conversion is economically required, with an official FX source, pair,
   quote direction, rate type, fixing/economic datetime, publication and first
   visibility, timezone, calendar, missing/stale rule, version/revision rule,
   rounding, and the one ledger journal where conversion occurs.

The packet must explicitly prohibit double counting. An RMB-class NAV that is
already FX-inclusive cannot receive a second FX overlay. Spot-close convenience,
nearest-date substitution, repeated conversion of the same economic amount,
and FX rates first visible after a strategy cutoff are inadmissible.

## 12. Inception-To-Cutoff Completeness Contract

Before admission, the packet must declare the exact pilot fund/share classes,
their verified inception/effective dates, and one common cut-off. The minimum
pilot identifiers are `012922` and `021842`; this names review scope only and
does not approve either fund or source.

For each pilot and for each component below, official documentation must prove
either full enumerability or authoritative no-event semantics:

| Component | Required pre-probe completeness evidence |
| --- | --- |
| unit NAV | Inception date, range-query/pagination rules, coverage bounds, no-data/error distinction, and revision/archive behavior. |
| distributions | Complete event-category definition, inception-to-cutoff query/archive rules, event statuses, and authoritative empty/no-event semantics. |
| splits/conversions | Complete supported event taxonomy, archive/query rules, class/code continuity, and authoritative empty/no-event semantics. |
| revisions | Original and superseding version availability or a documented immutable snapshot/archive regime. |
| timing | Availability of economic, publication, first-visible, and observation identities across the full period. |
| FX | Currency route for the full period; when conversion is required, rate-source coverage and calendar/version rules for every required event. |

The packet must include a proposed reconciliation table keyed by fund/share
class and component with `coverage_start`, `coverage_end`, documented gaps,
known source migrations, and the evidence ID supporting each claim. Actual
row counts and gap results are probe outputs, not pre-probe assumptions.

Unknown event coverage, undocumented pagination caps, unclassified empty
responses, missing inception periods, source migrations without continuity,
or destructive historical overwrite reject admission. A probe is not allowed
to interpret silence as completeness.

## 13. Minimum Read-Only Probe Design

The packet must include a proposed probe specification, but this contract does
not authorize it. The design must freeze:

- named endpoints/files and allowed read methods;
- the two pilot share classes, common cutoff, exact requested date windows,
  pagination limits, maximum calls/bytes, timeout, retry, and stop conditions;
- expected fields and evidence-ID-backed semantics for every field inspected;
- source/API/library versions and request parameters;
- credential handling that neither prints nor persists secrets;
- no source-side mutation and no login/account/config changes;
- no backfill, transform execution, adjusted-NAV calculation, backtest,
  checker, pytest, pipeline, factor mining, optimization, shadow, production,
  market/news/LLM flow, or Gate re-evaluation;
- no `data/**`, `results/**`, manifest, allowlist, or pilot-NAV write;
- allowed output limited to ephemeral inspection/stdout unless a later prompt
  separately authorizes a frozen evidence artifact and its location;
- checks for status, schema, identity, date bounds, pagination termination,
  duplicates, revisions, event coverage, timestamp ordering, and empty/error
  semantics; and
- fail-closed behavior on redirects to unknown hosts, schema drift, terms or
  version mismatch, credentials/rate-limit errors, excessive volume, or any
  request outside the frozen envelope.

The design must state expected probe outcomes as observations, not approvals.
A successful response proves transport only until its identity, schema,
semantics, timing, completeness, and immutable snapshot are independently
reviewed.

## 14. Admission Decision

Use exactly one of these statuses:

Contract-design statuses:

| Status | Meaning |
| --- | --- |
| `REAL_SOURCE_CONTRACT_REVIEW_READY` | This minimum contract is ready for independent design review. It says nothing about an actual source packet. |
| `REAL_SOURCE_CONTRACT_REVIEW_FAILED` | Independent design review found a blocking contract defect. No packet admission or probe may occur. |
| `REAL_SOURCE_CONTRACT_APPROVED` | Independent design review passed. An actual source packet may then be assembled and reviewed; no probe is yet eligible. |

Actual source-packet statuses:

| Status | Meaning |
| --- | --- |
| `REAL_SOURCE_PACKET_NOT_SUBMITTED` | No actual source evidence packet has been submitted under an approved contract. No probe may occur. |
| `REAL_SOURCE_PACKET_INCOMPLETE` | One or more required claims or evidence items are absent, ambiguous, contradictory, or inadmissible. No probe may occur. |
| `REAL_SOURCE_PACKET_REVIEW_READY` | Packet author asserts completeness; no probe may occur pending independent review. |
| `REAL_SOURCE_PACKET_REVIEW_FAILED` | Independent review found a blocking defect. No probe may occur. |
| `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` | The contract is approved and a later independent admission review passed the actual source packet against it. A separate bounded execution authorization is still required. |

Admission requires all of the following:

- every section 4-13 item is present and mapped to admissible evidence;
- no critical claim relies only on wrapper behavior, field-name inference,
  current observation, or undocumented source behavior;
- terms permit the exact proposed probe method;
- source identity, economics, timing, versions, and completeness are known
  before the probe;
- the probe envelope is deterministic, bounded, read-only, no-write, and
  fail-closed; and
- an independent Sol review first records `PASS` for the contract design; and
- a later independent admission review records `PASS` for the actual packet
  against the approved contract.

The packet author cannot self-assign `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`.
Templates, checklists, synthetic tests, and the synthetic final review cannot
substitute for the independent real-source packet review.

## 15. Hard Rejection Conditions

Any one of the following requires `REAL_SOURCE_PACKET_INCOMPLETE` or
`REAL_SOURCE_PACKET_REVIEW_FAILED`:

- unknown legal publisher, upstream authority, endpoint/file identity, terms,
  access method, or source version;
- terms that prohibit or do not cover the proposed automated/read-only method;
- secrets embedded in evidence or commands;
- unit NAV inferred from a generic `nav` label or confused with `acc_nav`,
  cumulative NAV, adjusted NAV, estimate, or market price;
- missing official dividend, split/conversion, share-class, or no-event
  semantics;
- missing reinvestment price/path, ratio direction, currency, fee/tax,
  fractional treatment, or event ordering;
- current-state overwrite without historical versions or immutable snapshots;
- `nav_date`, date-only `ann_date`, or probe observation time substituted for
  historical publication/first visibility;
- missing QDII holiday, lag, stale, calendar, or execution-availability rules;
- undocumented or double-counted FX;
- incomplete inception-to-cutoff enumerability, undocumented pagination, or
  empty response treated as no-event evidence;
- a probe proposed to discover field meaning, permissions, timing semantics,
  or completeness rules;
- an unbounded query, full-universe query, backfill, transform, adjusted-NAV
  calculation, real backtest, persistent data/result write, or Gate action; or
- any claim that packet admission or probe success approves a source,
  transform, adjusted NAV, return result, strategy use, or production use.

## 16. Relationship To Existing Contracts

This contract narrows the transition between the completed synthetic
contract-mechanics stage and a possible future real-source probe:

- `total_return_transform_proof_contract.md` governs ledger, event, FX,
  timing, version-selection, and consumer mechanics.
- `total_return_transform_toy_final_code_review.md` proves only that the
  reviewed synthetic fixture mechanics passed their bounded review.
- `adjusted_nav_source_contract.md` governs later candidate-source proof and
  cannot be passed by this pre-probe packet alone.
- `akshare_adjusted_nav_evidence_packet_spec.md` and the offline request,
  intake, checklist, rubric, and decision templates govern later evidence
  organization and approval stages.
- the credibility and eligibility contracts remain the only Gate boundary;
  this document changes none of their inputs, statuses, or permissions.

If requirements conflict, the stricter identity, timing, completeness,
non-lookahead, or non-promotion rule controls. `unit_nav`, `acc_nav`,
`adjusted_nav`, and a derived `total_return_index` remain separate identities.
The performance index is never an executable NAV or trade price.

## 17. Current Decision And Only Next Step

Current status is:

```text
synthetic_contract_mechanics: complete
real_source_contract_status: REAL_SOURCE_CONTRACT_REVIEW_READY
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
transform_approval_status: not_approved
adjusted_nav_source_approved: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

`REAL_SOURCE_CONTRACT_REVIEW_READY` describes this contract design only. No
actual source packet has been submitted. The only next step is a separate
independent Sol review of this contract. Until that review records `PASS`, no
actual packet may enter admission review and no Terra execution prompt may
authorize a real-source call, endpoint probe, sample capture, transform, or
other execution.

Even after the contract design passes, an actual source packet must be supplied
and independently pass sections 4-15. Only then may it receive
`READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`, after which a separate prompt must still
authorize the bounded probe. Probe eligibility would not approve a source,
transform, adjusted NAV series, real backtest, strategy input, Gate change,
shadow mode, or production use.
