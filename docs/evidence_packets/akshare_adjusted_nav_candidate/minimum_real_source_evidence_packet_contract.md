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

The inventory is also the provenance root. A claim is admissible only when its
`evidence_id` maps to one immutable artifact or official reference and, for a
local artifact, the declared SHA-256, source identity, retrieval time, source
version, and schema version. A reviewer must reject a claim that names an
artifact but omits any of those bindings.

### 4.1 Artifact Layers, Retention, And Provenance

This contract distinguishes three artifact layers. They are not interchangeable.

| Layer | Content | Retention and location | Required binding | May constitute a submitted evidence packet? |
| --- | --- | --- | --- | --- |
| `temporary_probe` | Future read-only probe process state only. It may contain transient raw response bytes while the separately authorized process is running. | Only the named operating-system temporary directory in that future execution authorization, for example `%TEMP%\\real_source_probe\\<authorization_id>`. It must be removed before the authorization closes. It must never be written to this repository, `data/**`, `results/**`, a cache outside that named directory, notebook history, shell history, a log, or an undeclared temporary directory. | Authorization ID and declared channel; it has no packet evidence ID. | No. |
| `frozen_raw_evidence` | Original immutable bytes, request identity, and raw response headers/metadata collected under a separate persistent-evidence authorization. | Only the named immutable storage root in that separate authorization. The path must be outside the temporary-probe directory and be recorded in the packet manifest. | SHA-256, source identity, request identity, retrieval and observation time, source/schema version, and parent `evidence_id`. | Only as the raw layer of a later submitted packet; never by itself. |
| `normalized_input` or `candidate_output` | A deterministic representation derived from frozen raw evidence, or an unverified candidate observation/series. | Only a separately authorized immutable storage root, distinct from the raw layer. | Its SHA-256 and every parent raw/normalized SHA-256, transform/checker/config/commit version, row/event locator, source event ID, and source version. | `normalized_input` only with its complete raw parent chain; `candidate_output` never without a later independent admission decision. Neither is production data. |

Every future probe specification must declare every local output channel before
execution: stdout, stderr, HTTP cache, library cache, temporary directory,
logs, command/notebook history, and any file path. An undeclared write or a
failure to remove the named `temporary_probe` directory invalidates that probe
observation. It must be reported as `temporary_probe_persistence_violation`;
it cannot be reclassified as evidence.

Only this non-content summary may be printed to stdout by a future probe:
authorization ID, declared endpoint ID, request count, response status class,
declared field names, record count, declared date bounds, and SHA-256 values
when separately authorized. Stdout and stderr must not contain raw bytes,
individual NAV/FX/event values, headers, credentials, cookies, query values,
URLs containing identifiers, or a normalized/candidate record.

For a separately authorized frozen packet, its manifest must record raw,
normalized, and candidate layers separately. Every child artifact must name
its parent SHA-256 and parent `evidence_id`; every row and event must name the
raw SHA-256, byte/row locator, source event ID, source version, and the
transform/checker/config/commit versions that produced it. A revision must
preserve both before and after values and record `supersedes` and
`superseded_by`; destructive overwrite is prohibited. A checksum alone does
not establish source identity, authority, permission, or admission.

A temporary probe must not automatically create a frozen artifact or a real
evidence packet. Persistent evidence collection requires a later, explicit,
separate authorization that names the storage root and scope. Probe output
remains `candidate_unverified` and non-production even when it includes a
checksum.

A future read-only probe may not normalize raw bytes or create a derived
candidate output. Those operations are outside probe scope unless a later,
separate authorization explicitly permits the named frozen layers and records
their parent-child provenance.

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

### 6.1 Deterministic Row Quality And Identity

For a unit NAV row, the business key is exactly:
`(source_identity, source_version, fund_legal_identity, share_class_identity,
valuation_datetime, nav_field_identity, currency)`. The source event ID is
the authority-issued immutable event or record identifier; it must be unique
within `(source_identity, source_version)`. The required ordering key is the
total event order in section 9.1, not a file line number or API return order.

Each required field must be present and parse without loss of identity:
fund/share-class identity, field identity, numeric value, numeric scale,
currency, valuation/economic datetime with timezone, publication datetime with
timezone, first-visible datetime with timezone, source version, and source
event ID. A null, blank, invalid date/time/timezone/currency/number, non-finite
number, ambiguous basis/class/currency/source identity, or omitted required
field is a hard rejection. `unit_nav`, an FX rate, a split/conversion ratio, or
an entitled share quantity must be strictly greater than zero whenever that
field is present. A value outside the authority's documented scale, decimal,
or range is a hard rejection.

Valuation/economic datetimes must be strictly increasing under the total event
order for a single NAV identity. Duplicate business keys, duplicate valuation
datetimes for that identity, duplicate source event IDs, and conflicting values
under the same business key/source version are hard rejections. The only
exception is an authority-documented versioned correction: it must use a
distinct immutable source-version key, an explicit `supersedes` relationship,
and section 9.1 order. It is never resolved by choosing a preferred value.

Silent row dropping, forward-fill, backfill, interpolation, nearest-date or
date replacement, timezone assumption, coercion, guessed currency, automatic
correction, or selecting a value from conflicting rows is prohibited. There is
no data-quality defer for a submitted packet: any listed condition is a hard
rejection of the affected packet.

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

Every distribution, payment, receivable, cash retention, and reinvestment leg
must use the section 9.1 total event order. Missing a required ordering field,
stable source event ID, or authoritative precedence for an economically
material same-instant tie is a hard rejection.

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

### 8.1 Split And Conversion Continuity Bridge

Every split, consolidation, merger, conversion, or share-class transition must
include an authoritative before/after continuity bridge with all of these
inputs: pre-event NAV and entitled shares, event ratio with direction,
post-event NAV and shares, pre/post currency, pre/post share-class identities,
effective/publication/first-visible timestamps, every fee, tax, cash-in-lieu,
and residual fractional-share leg, source event ID, source version, and
row/event provenance. Pre/post NAV must have compatible official valuation
bases; a cross-class transition must prove the identity mapping rather than
infer it from a code or name.

The bridge must reconcile in the stated ledger currency using the authority's
documented rounding rule and fixed tolerance. The packet must state the
authority's rounding increment `q` in that ledger currency. The only allowed
tolerance is `0.5 * q` per independently rounded cash or NAV multiplication;
the aggregate tolerance is the sum of those stated per-leg tolerances. The
bridge equation is:

```text
post_shares + cashed_fractional_shares
= pre_entitled_shares * conversion_or_split_ratio

pre_nav * pre_entitled_shares - fees - tax
= post_nav * post_shares + cash_in_lieu + residual_fraction_value
```

All terms must be converted exactly once under the approved FX route, when one
is required. A missing input, incompatible basis, unexplained residual, error
above the aggregate tolerance, ambiguous class identity, missing provenance,
or incomplete bridge is a hard rejection. No smoothing, inferred splice,
imputed cash leg, or automatic ratio inversion is allowed.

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

### 9.1 Cross-Event Deterministic Total Order

All NAV publications, distributions, payments, reinvestments, splits,
consolidations, mergers, conversions, FX fixings, corrections, withdrawals,
and supersession legs must be sorted by this ascending total key:

```text
(economic_timestamp, publication_timestamp, visible_timestamp,
 source_revision_or_version, event_kind_precedence, stable_source_event_id)
```

Each timestamp is a timezone-aware instant. `source_revision_or_version` is
the authority's immutable comparable revision/version sequence; a lexical
version label is not comparable unless the authority documents its ordering.
`stable_source_event_id` is the authority-issued immutable ID and is compared
as its exact UTF-8 byte sequence. For a correction/withdrawal/supersession,
the authority-documented relationship also must be present; it cannot be
inferred from matching values.

`event_kind_precedence` is fixed only after all preceding key fields are equal:
`withdrawal=10`, `supersession=20`, `correction=30`, `split_or_consolidation=40`,
`merger_or_conversion=50`, `distribution_entitlement=60`,
`distribution_payment=70`, `reinvestment=80`, `fx_fixing=90`, and
`nav_publication=100`. A route may use an alternative precedence only if one
authoritative source explicitly documents the alternative for every affected
event type; that documented precedence replaces the listed numbers in the
packet manifest and must be used consistently for the entire packet.

The same declared input must yield the same order in every run. File row order,
API return order, pagination order, insertion order, hash/dictionary order,
or wrapper order must never decide an event order. Missing any key field,
non-comparable source version, duplicate total keys, or an economically
material tie that authority evidence does not resolve is a hard rejection.
Later revisions are ordered by their own publication/visible timestamps and
may never rewrite a historical `strategy_as_of_series(cutoff)` for a cutoff
before that revision became visible.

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

### 11.1 FX Failure Closure

Each required FX observation must have an authority-issued source event ID,
positive finite rate, unambiguous base and quote currencies, quote direction,
fixing/economic timestamp with timezone, publication timestamp, first-visible
timestamp, source version, calendar classification, and exactly one ledger
conversion journal. The affected observation is a hard rejection when FX is
missing; pair/base/quote or direction is ambiguous; the rate is non-positive or
non-finite; fixing time/timezone is ambiguous; multiple conflicting fixings map
to one valuation; the NAV's embedded-FX status is ambiguous; conversion would
double count FX; the rate was not visible by the strategy cutoff; or the
cross-market calendar mapping is undocumented.

`stale_fx` is deterministic defer, not substitution: the affected observation
is excluded from `strategy_as_of_series(cutoff)` and remains
`fx_deferred_pending_authoritative_fixing`. It cannot be admitted unless an
authority defines the exact fixing identity, maximum staleness measured in
named market-calendar sessions, cross-market holiday treatment, and as-of
version selection. Even under such a rule, the observation is admitted only
when its age is less than or equal to the authority's stated maximum and its
first-visible timestamp is on or before the cutoff; otherwise it is a hard
rejection.

`revised_fx` preserves the original and revised rate, version, publication,
visibility, and supersedes relation. An as-of series selects only the version
visible by its cutoff; a performance series may select the later version only
under the revision policy. Missing revision lineage is a hard rejection.
Forward-fill, carry-forward, nearest available rate, interpolation, automatic
currency-pair inversion, using the current/latest revision for an earlier
cutoff, assuming no conversion is required, and adding FX when the NAV already
includes it are prohibited.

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

For a future submitted packet, every required component must independently
prove coverage from the verified inception/effective timestamp through the
common cutoff, inclusive at the authority's documented valuation/event
boundary. A partial sample is not coverage evidence and must be labelled
`partial_sample_noncoverage`; it cannot be aggregated, extrapolated, or used
as proof that the omitted interval has no event. A no-event claim is admissible
only with an authority-issued complete taxonomy, declared query/archive scope,
documented empty-result semantics, and an immutable result or official archive
reference that covers that exact interval and share class. Any missing period,
gap, unbridged migration, partial sample presented as complete coverage, or
missing authoritative no-event proof is a hard rejection.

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
  separately authorizes a frozen evidence artifact and its location, subject to
  section 4.1; the probe must declare its temporary directory, all cache/log/
  history channels, cleanup proof, and the permitted non-content stdout
  summary;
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

## 14. Normative Requirement Acceptance Matrix

Every row below is mandatory. `author` may assemble or classify evidence but
may not pass, approve, or advance a state. `independent Sol reviewer` records
the required decision evidence. `hard reject` means the packet enters
`REAL_SOURCE_PACKET_INCOMPLETE` before review or `REAL_SOURCE_PACKET_REVIEW_FAILED`
when found by independent review. `defer` has only the explicit meaning stated
in the row. No row grants a probe, source, transform, NAV, backtest, Gate,
shadow, production, optimization, or factor-mining permission.

| Requirement ID | Required evidence | Objective pass condition | Hard rejection condition | Unknown/missing/ambiguous behavior | Decision actor and record | Resulting state | Downstream permission |
| --- | --- | --- | --- | --- | --- | --- | --- |
| R-01 source identity | Manifest evidence IDs for legal publisher, owner, endpoint/file, wrapper mapping, source/schema version, and retrieval binding. | Every claimed source component has all bindings in sections 3-5 and 4.1. | Wrapper substitutes for authority; any identity/version/schema binding absent. | Hard reject. | Independent Sol reviewer; R-01 decision record. | Packet incomplete/review failed. | None. |
| R-02 license | Terms evidence ID with version/effective date and exact access/retention method. | Terms explicitly permit the declared read-only method and declared retention. | Terms prohibit, expire, contradict, or omit the declared method. | Hard reject. | Independent Sol reviewer; R-02 decision record. | Packet incomplete/review failed. | None. |
| R-03 schema and field parsing | Official dictionary evidence ID for every inspected field/type/unit/null/order/error semantic. | Each required field parses exactly into its documented type/unit/timezone. | Missing required field; unparseable date/time/timezone/currency/number; schema drift. | Hard reject. | Independent Sol reviewer; R-03 decision record. | Packet incomplete/review failed. | None. |
| R-04 NAV basis and identity | Official `unit_nav` field evidence ID, share-class/currency/basis identity, and embedded-FX statement. | The field is official unit NAV for exactly one legal share class/currency/basis. | Generic/accumulated/adjusted/estimated/market value used as unit NAV; identity unclear. | Hard reject. | Independent Sol reviewer; R-04 decision record. | Packet incomplete/review failed. | None. |
| R-05 distributions and reinvestment | Evidence IDs for complete category scope, notice/event IDs, entitlement/ex/payment/reinvestment path, amount/currency/fee/tax/rounding, and visibility. | Every required distribution leg maps to evidence and section 9.1 order. | Missing path, price/formula, currency, fee/tax/rounding, event ID, visibility, or ordering. | Hard reject. | Independent Sol reviewer; R-05 decision record. | Packet incomplete/review failed. | None. |
| R-06 splits, conversions, classes | Evidence IDs for taxonomy, class mapping, ratio direction, all consideration, timestamps, and section 8.1 bridge. | The bridge equation closes within its fixed aggregate tolerance and class identity is exact. | Missing bridge input/provenance, incompatible basis, residual above tolerance, ambiguous class, or ratio inversion. | Hard reject. | Independent Sol reviewer; R-06 decision record. | Packet incomplete/review failed. | None. |
| R-07 QDII chronology | Evidence IDs for economic/publication/visible/observation timestamps and named market calendars. | Every record satisfies `economic <= publication <= visible <= observation` with timezone-aware instants. | Date-only inference where intraday order matters; synthetic holiday NAV; cutoff-invisible record. | Hard reject. | Independent Sol reviewer; R-07 decision record. | Packet incomplete/review failed. | None. |
| R-08 FX | Evidence IDs for native/ledger currency, embedded-or-conversion route, pair/direction/fixing/version/calendar, and journal. | Exactly one route applies; all mandatory section 11.1 fields exist and rate is positive/finite. | Any section 11.1 hard-rejection condition or double conversion. | `stale_fx` only: deterministic defer under section 11.1; every other unknown is hard reject. | Independent Sol reviewer; R-08 decision record. | Deferred observation or packet incomplete/review failed. | None. |
| R-09 completeness and no-event proof | Inception/cutoff, pagination/archive, coverage reconciliation, migration, and authoritative no-event evidence IDs. | Every component covers the full interval or has exact authoritative no-event proof. | Missing interval, partial sample asserted complete, undocumented empty result, gap, or unbridged migration. | Hard reject. | Independent Sol reviewer; R-09 decision record. | Packet incomplete/review failed. | None. |
| R-10 revisions and as-of | Version keys, original/revised values, timestamps, supersedes links, frozen lineage evidence IDs. | Historical as-of selection uses only records visible by cutoff and preserves all versions. | Destructive overwrite, missing lineage, or later revision used before visibility. | Hard reject. | Independent Sol reviewer; R-10 decision record. | Packet incomplete/review failed. | None. |
| R-11 checksum and provenance | Section 4.1 artifact manifest with all raw/normalized/candidate SHA-256 parent links and row/event locators. | Every child reaches immutable raw evidence and all required identity/version/tool bindings exist. | Missing checksum, parent, locator, source/version, transform/checker/config/commit binding, or undeclared persistence. | Hard reject. | Independent Sol reviewer; R-11 decision record. | Packet incomplete/review failed. | None. |
| R-12 deterministic event order | All section 9.1 key fields, authority precedence evidence when applicable, and source event IDs. | Every event has a unique total key and identical inputs yield identical order. | File/API/wrapper order used; missing key; non-comparable version; unresolved material tie. | Hard reject. | Independent Sol reviewer; R-12 decision record. | Packet incomplete/review failed. | None. |
| R-13 probe boundary | Frozen envelope, endpoint/method/window/call/byte cap, all output channels, temp cleanup, and no-write controls. | A design names every channel and permits only section 4.1 temporary behavior. | Out-of-envelope flow, undeclared persistence, absent cleanup, prohibited write, or automatic promotion. | Hard reject. | Independent Sol reviewer; R-13 decision record. | Contract review failed or packet incomplete/review failed. | None. |
| R-14 contract design review | Revised contract, independent review record, and status record. | An independent Sol reviewer records `PASS` for this exact contract revision. | Author self-approval, skipped review, or `PASS_WITH_REQUIRED_CHANGES`. | `PASS_WITH_REQUIRED_CHANGES` is blocking. | Independent Sol reviewer; R-14 decision record. | Contract review ready or failed; not approved. | Packet assembly only after independent PASS. |
| R-15 packet admission review | Complete packet, matrix decision record, and approved contract revision. | Independent Sol reviewer records `PASS` on every R-01 through R-13. | Any failed/hard-rejected row, author decision, or missing record. | Hard reject. | Independent Sol reviewer; R-15 decision record. | Packet review failed/incomplete. | `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` only after the pass; separate execution authorization still required. |

The decision record for each row must include its requirement ID, the exact
evidence IDs reviewed, the reviewer identity, timestamp, pass/reject/defer
result, and the cited objective condition. Terms such as "reasonable",
"sufficient", "adequate", "normally", or "as necessary" have no decision
effect unless an authority evidence ID supplies a numeric threshold used in the
row.

## 15. Admission Decision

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

### 15.1 State Transitions, Actors, And Revalidation

Contract-design state and actual-evidence state are separate state machines.
Neither status substitutes for the other: a contract state never proves that a
real packet exists, and a packet state never approves the contract, source,
transform, adjusted NAV, backtest, or Gate. `PASS_WITH_REQUIRED_CHANGES` maps
to a blocking contract-review result, never `REAL_SOURCE_CONTRACT_APPROVED`.
For the current revised candidate, the only valid contract-design status is
`REAL_SOURCE_CONTRACT_REVIEW_READY` until a new independent review records an
outcome.

The evidence lifecycle labels below map to the packet statuses in the prior
table. `candidate_unverified` can describe a probe observation but does not
turn that observation into a packet or admit it for production use.

| Lifecycle state | Packet status mapping | Entered by | Required evidence/decision record | Independent review requirement | Only permitted next transition | Invalidation and fallback | Re-review condition |
| --- | --- | --- | --- | --- | --- | --- |
| `evidence_not_received` | `REAL_SOURCE_PACKET_NOT_SUBMITTED` | Packet custodian records no submitted packet. | Receipt log stating no packet; no evidence IDs. | None; no review may be requested. | `evidence_incomplete` after a submission is receipt-recorded. | None. | A newly submitted packet starts at `evidence_incomplete`. |
| `evidence_incomplete` | `REAL_SOURCE_PACKET_INCOMPLETE` | Packet custodian or independent Sol reviewer. | Missing/ambiguous/contradictory item list keyed to R-01 through R-13. | Independent review is prohibited until all listed items are replaced. | `candidate_unverified` after the packet author records replacements for every listed item. | New or unresolved defect remains `evidence_incomplete`. | The author must resubmit the changed evidence-ID inventory. |
| `candidate_unverified` | No approval status; draft materials only. | Packet author. | Complete draft manifest, provenance chains, and a row-level self-classification against R-01 through R-13. | No independent pass has occurred. | `review_eligible` after the packet custodian verifies the required decision-record fields exist. | Any missing record or invalid provenance returns to `evidence_incomplete`. | A new independent packet review is required after re-entry. |
| `review_eligible` | `REAL_SOURCE_PACKET_REVIEW_READY` | Packet custodian, not the packet author alone. | Immutable submitted packet ID, matrix decision-record template, and an approved contract revision. | An independent Sol reviewer must review every matrix row. | `approved` only on an independent `PASS`; `rejected` only on an independent failed review record. | Any packet or contract change before decision returns to `candidate_unverified`. | Review the exact immutable packet and exact approved contract revision. |
| `approved` | `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` | Independent Sol reviewer. | Independent `PASS` decision record for R-01 through R-15 and approved contract revision. | Required; packet author cannot enter this state. | No automatic operational transition. A separately authorized bounded execution request is the only possible follow-on and does not change this status. | Any source version, schema, terms, endpoint, historical data, event record, FX source, transform, checker, config, commit, provenance, or evidence artifact change immediately invalidates this state and returns it to `candidate_unverified`. | Revalidate all affected R-01 through R-13 rows; an independent Sol reviewer must record a new `PASS`. |
| `rejected` | `REAL_SOURCE_PACKET_REVIEW_FAILED` | Independent Sol reviewer. | Failed decision record with requirement IDs and evidence IDs. | Required. | `evidence_incomplete` after the packet author submits a replacement inventory. | It remains rejected until that resubmission is receipt-recorded. | A new independent review is required after the lifecycle reaches `review_eligible` again. |

Contract-design transitions are equally fail-closed: a contract author may move
a revision only to `REAL_SOURCE_CONTRACT_REVIEW_READY` with a revision record;
an independent Sol reviewer may move that exact revision only to
`REAL_SOURCE_CONTRACT_APPROVED` on `PASS` or
`REAL_SOURCE_CONTRACT_REVIEW_FAILED` on any blocking result. A contract source,
schema, terms, endpoint, historical-data, event-record, FX-source, transform,
checker, config, commit, or provenance change invalidates any contract approval
and returns the revised document to `REAL_SOURCE_CONTRACT_REVIEW_READY` for a
new independent review. No actor may skip a state, assign an unlisted state, or
reuse an earlier approval for a changed revision.

At every lifecycle and contract-design state in this document:

```text
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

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

## 16. Hard Rejection Conditions

Any one of the following requires `REAL_SOURCE_PACKET_INCOMPLETE` or
`REAL_SOURCE_PACKET_REVIEW_FAILED`; no listed condition permits silent cleanup,
substitution, or selection:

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
- missing, non-positive, non-finite, stale outside its explicit deterministic
  defer rule, revised without lineage, cutoff-invisible, timezone-ambiguous,
  pair/direction-ambiguous, calendar-misaligned, or conflicting FX fixing;
- incomplete inception-to-cutoff enumerability, undocumented pagination, or
  empty response treated as no-event evidence, partial sample asserted as full
  coverage, or missing authoritative no-event proof;
- missing required field; unparseable date, time, timezone, currency, or
  numeric value; value outside authority-documented domain; missing basis,
  share class, currency, or source identity; duplicate valuation date,
  business key, source event ID, or total event key; non-monotonic time axis;
  conflicting same-identity/version values; or a prohibited fill, backfill,
  interpolation, date substitution, row drop, guessing, automatic correction,
  or preferred-value selection;
- missing event-chain link, source event ID, checksum, version, provenance
  parent, row/event locator, transform/checker/config/commit version, or
  revision/supersedes relation;
- missing total-order key, use of file/API/wrapper order, non-comparable source
  version, or unresolved economically material same-instant tie;
- missing or nonclosing split/conversion bridge, incompatible NAV basis,
  unexplained continuity residual, error beyond fixed tolerance, missing
  cash-in-lieu/fractional/fee/tax treatment, or ambiguous class mapping;
- temporary-probe raw persistence outside its declared directory, undeclared
  cache/temp/log/history write, missing cleanup proof, automatic frozen
  artifact creation, or treating a checksum-bearing probe output as an
  approved source artifact;
- a probe proposed to discover field meaning, permissions, timing semantics,
  or completeness rules;
- an unbounded query, full-universe query, backfill, transform, adjusted-NAV
  calculation, real backtest, persistent data/result write, or Gate action; or
- any claim that packet admission or probe success approves a source,
  transform, adjusted NAV, return result, strategy use, or production use.

## 17. Relationship To Existing Contracts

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

## 18. Current Decision And Only Next Step

Current status is:

```text
synthetic_contract_mechanics: complete
real_source_contract_status: REAL_SOURCE_CONTRACT_REVIEW_READY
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

`REAL_SOURCE_CONTRACT_REVIEW_READY` means this is a revised candidate prepared
for a new independent design review. It is not `PASS`, not approved, and does
not close the earlier `PASS_WITH_REQUIRED_CHANGES` result. No actual source
packet has been submitted. The only next step is a new independent Sol review
of this revised contract. Until that review records `PASS`, no actual packet
may enter admission review and no Terra execution prompt may authorize a
real-source call, endpoint probe, sample capture, transform, or other
execution.

Even after the contract design passes, an actual source packet must be supplied
and independently pass sections 4-15. Only then may it receive
`READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`, after which a separate prompt must still
authorize the bounded probe. Probe eligibility would not approve a source,
transform, adjusted NAV series, real backtest, strategy input, Gate change,
shadow mode, or production use.
