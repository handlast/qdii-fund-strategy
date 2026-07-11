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
include one authoritative before/after continuity bridge. The bridge is a
single-event, single-source-event-ID record. It must identify the official
event, version, pre/post fund and share-class identities, effective,
publication, and first-visible timestamps, the official valuation boundary
`T_bridge`, and row/event provenance. A cross-class mapping must be proved by
the authority; a code/name similarity is not a mapping.

All value terms below must be expressed in one declared ledger/valuation
currency `L` and at the same declared `T_bridge`. `NAV_pre` is the official
NAV immediately before the event and `NAV_post` is the official NAV immediately
after the event, each on the authority-documented valuation basis applicable at
that boundary. The bridge must reject an incompatible valuation basis or a
missing/ambiguous `T_bridge`; it may not use an adjacent-date value, smoothing,
or an inferred splice.

#### 8.1.1 Symbols, Units, And FX

The bridge record must define every symbol and retain its source evidence ID:

| Symbol | Meaning and unit |
| --- | --- |
| `L` | Declared single ledger/valuation currency for this bridge. |
| `T_bridge` | Authority-defined common valuation boundary, as a timezone-aware instant. |
| `Q_pre` | Actual entitled holding immediately before the event, in `pre-event shares`. |
| `NAV_pre` | Official pre-event NAV, in `L / pre-event share`. |
| `Q_post_retained` | Actual fund shares retained after the event, including only a retained fractional share, in `post-event shares`. |
| `NAV_post` | Official post-event NAV, in `L / post-event share`. |
| `r` | Official directed ratio, exactly `post-event shares / pre-event share`; numerator is post-event shares and denominator is pre-event shares. |
| `C_regular` | Gross ordinary cash consideration excluding cash-in-lieu, in `L`. |
| `C_cash_in_lieu` | Gross cash paid solely instead of a fractional share entitlement, in `L`; it is recorded nowhere else. |
| `V_non_cash` | Gross fair value in `L` of all non-cash consideration other than actual retained fund shares. |
| `V_residual` | Fair value in `L` of an unsettled residual entitlement. It is never included in a passing bridge. |
| `F_event` | Total holder-borne event fee and tax cost, in `L`, at `T_bridge`, with `F_event >= 0`. It is the sum of separately evidenced positive fee components and is applied exactly once to derive `V_pre_net`. An event may set `F_event = 0` only when authoritative evidence explicitly proves that the holder bears no event fee or tax. |
| `FX_x` | For native-currency component `x`, authority-issued rate in `L / native_currency_x`, fixed at the authority-specified time for `T_bridge`; it identifies pair direction, fixing/economic, publication, first-visible time, source event ID, version, and section 11.1 source. |
| `epsilon` | Non-negative bridge tolerance in `L`, derived only from an authority rounding rule or a precision contract frozen before packet review. |
| `V_pre_gross` | Pre-event gross economic value, in `L`, before holder-borne event fees and taxes. |
| `V_pre_net` | Pre-event net economic value, in `L`, after the one permitted `F_event` deduction. |
| `V_post_consideration` | Fully accounted gross post-event retained holdings and consideration, in `L`; it excludes `V_residual` and does not deduct `F_event`. |
| `continuity_error` | Absolute bridge difference, in `L`. |

`FX_x` converts a native amount exactly once: `amount_L = amount_native * FX_x`.
It must not be applied to a value already in `L`, or reapplied to an amount
already converted to `L`. Missing, stale outside section 11.1's explicit defer
rule, ambiguous, inferred, or repeat FX is a hard rejection. The bridge must
state its complete `L` conversion ledger and the authoritative source and
timestamp for every `FX_x`.

The packet must state the authority's rounding increment `q` in `L` for every
independently rounded cash or NAV multiplication. `epsilon` is the sum of the
declared `0.5 * q` allowances for exactly those legs, unless a stricter
authority rule applies. A precision contract may supply an allowance only when
its identity, version, authority, and frozen-before-review timestamp are bound
to the bridge. A reviewer may not choose or enlarge `epsilon` per event. A
missing authority/pre-frozen source for `epsilon` is a hard rejection.

#### 8.1.2 Ratio And Share Bridge

The bridge must record the ratio's official numerator, denominator, direction,
source event ID, and source version. It must calculate, before any rounding:

```text
Q_theoretical_post = Q_pre * r

Q_theoretical_post = Q_post_retained
                   + Q_settled_cash_in_lieu
                   + Q_settled_other_non_cash
                   + Q_unsettled_residual
```

All quantities on the second line are `post-event shares`. Apply `r` to the
full-precision `Q_pre` first. Then apply rounding only at the official,
documented holding-allocation or settlement step, retaining the rounding
increment and each allocation quantity. `Q_post_retained` decomposes into
officially recorded whole shares plus any `RETAINED_AS_FRACTIONAL_SHARES`
quantity. A cash-in-lieu or other-consideration settlement must record its
corresponding post-event-share-equivalent quantity; it must not remain in
`Q_post_retained`. A share-class conversion must bind the official pre-class
identity to the official post-class identity before this equation is evaluated.
Ratio direction, ratio/share arithmetic, rounding location, or class identity
that cannot be proved is a hard rejection; ratio inversion is prohibited.

#### 8.1.3 Consideration Components And Exclusive Entitlements

Each ordinary-cash, cash-in-lieu, non-cash, fee, tax, and residual component
must have a unique `component_id`, `type`, `amount` or `quantity`, `unit`,
valuation source, valuation timestamp, currency, checksum/provenance, and the
source event ID to which it belongs. A non-cash component additionally records
its instrument/right identity and fair-value method. A fee/tax component must
also identify the holder as the bearer, its component currency and `T_bridge`
mapping, and whether it is a tax, transaction fee, cash-in-lieu fee, or
conversion fee. Each of those fee types must remain separately traceable before
their positive amounts are summed into `F_event`.

`C_regular`, `C_cash_in_lieu`, and `V_non_cash` always store gross amounts;
fees are recorded only in their own positive `F_event` components and are
deducted only through `V_pre_net`. If an authority supplies only a net amount,
the packet must also supply a verifiable gross-to-net bridge that identifies
every deduction and component ID; otherwise it is a hard rejection. A fee
already deducted from a cash or non-cash component must not enter `F_event`, and
a fee in `F_event` must not enter any consideration component. A fee borne by
the fund rather than the holder is not in `F_event` and must not be deducted
from this holder bridge unless authoritative NAV or event evidence explicitly
states its holder-level effect.

Refunds, rebates, and other positive compensation are not negative fees. They
must be independently identified positive consideration components in the
applicable existing bucket (`C_regular`, `C_cash_in_lieu`, or `V_non_cash`),
with their own `component_id` and provenance. The bridge must cite every
component once only; a missing required field, unclear valuation basis, a
repeated `component_id`, or a repeated component reference is a hard rejection.

Every fractional or residual entitlement must have a unique `entitlement_id`
and exactly one of these dispositions:

| Disposition | Required and exclusive accounting bucket |
| --- | --- |
| `RETAINED_AS_FRACTIONAL_SHARES` | Its quantity enters only `Q_post_retained`. |
| `SETTLED_AS_CASH_IN_LIEU` | Its cash value enters only `C_cash_in_lieu`. |
| `SETTLED_AS_OTHER_NON_CASH_CONSIDERATION` | Its fair value enters only `V_non_cash`. |
| `UNSETTLED_RESIDUAL` | Its fair value enters only `V_residual`; the bridge cannot pass while it remains unsettled. |

`C_regular` must exclude every cash-in-lieu component. `V_non_cash` must
exclude actual post-event fund shares already represented by
`Q_post_retained * NAV_post`; it may contain multiple independently identified
securities or rights. The same entitlement may not occupy two buckets, and the
share-allocation equation above must close. A duplicate classification, missing
`entitlement_id`, omitted disposition, or non-closing bucket total is a hard
rejection.

For `UNSETTLED_RESIDUAL`, the authority must provide a fixed future settlement
event, identity, time, and terms. When those facts are present, the only result
is `requirement_deferred` with packet lifecycle state `evidence_incomplete`
and packet status `REAL_SOURCE_PACKET_INCOMPLETE`, tagged
`continuity_deferred_pending_settlement`; the independent Sol reviewer may
re-evaluate R-06 only after the final authoritative settlement component is
submitted. No probe, source approval, transform, adjusted NAV, backtest, or
Gate permission exists during defer. Without that fixed authoritative
settlement evidence, `UNSETTLED_RESIDUAL` is a hard rejection. `V_residual`
must never be inserted into the value equation to make it close.

#### 8.1.4 General Value Continuity Test

After the directed share bridge and exclusive component classification pass,
the authoritative value bridge is:

```text
V_pre_gross = Q_pre * NAV_pre

V_pre_net = V_pre_gross - F_event

V_post_consideration = Q_post_retained * NAV_post
                     + C_regular
                     + C_cash_in_lieu
                     + V_non_cash

continuity_error = abs(V_pre_net - V_post_consideration)
```

The equivalent form is:

```text
continuity_error = abs(V_pre_gross - (V_post_consideration + F_event))
```

The bridge passes only when `continuity_error <= epsilon`, every value is in
`L` at `T_bridge`, no `V_residual` is present, and every component and
entitlement is exclusively and completely classified. `F_event` is a
non-negative holder cost and appears once only in `V_pre_net`; it must not also
reduce `C_regular`, `C_cash_in_lieu`, or `V_non_cash`. A separate negative fee
adjustment is not permitted. Putting a negative fee on the post side is
prohibited because it would incorrectly require post-event wealth to exceed
pre-event wealth by the fee amount. For example, `V_pre_gross = 100 L`,
`F_event = 1 L`, and `V_post_consideration = 99 L` produce
`V_pre_net = 99 L` and `continuity_error = 0 L`.

An event with authoritative evidence that the holder bears no event fee or tax
may set `F_event = 0` and proceed to the continuity check. Any other zero,
including a zero inferred from incomplete, unknown, or unsettled fee evidence,
is a hard rejection unless the deterministic defer below applies.

An unsettled holder fee or tax may never be assumed to be zero or inserted into
a passing bridge. It may use the existing R-06 deterministic defer path only
when the authority supplies the same fixed future settlement event, identity,
time, terms, positive amount, bearer, currency, and provenance required for
`UNSETTLED_RESIDUAL`; it remains a fee component, not `V_residual`. Otherwise,
including when its amount is unknown, it is a hard rejection. That defer keeps
the bridge from passing and grants no permission.

The following are deterministic R-06 hard-rejection scenarios:

- cash-in-lieu also appears in `C_regular`;
- a fractional share is both retained and cash-settled;
- non-cash consideration is also represented in post-event fund holdings;
- an unsettled residual is treated as settled value;
- ratio direction is absent or reversed;
- pre/post share classes cannot be authoritatively mapped;
- values remain in different currencies, FX is applied more than once, or FX
  lacks the required source/timestamp/direction;
- `continuity_error > epsilon`, or `epsilon` lacks an authority or frozen
  precision-contract source;
- a positive fee or tax is deducted from the post side, `F_event < 0`, or a
  refund, rebate, or positive compensation is encoded as a negative fee;
- the same fee component enters both `F_event` and a cash/non-cash
  consideration component, a net consideration is combined with the full
  `F_event`, or gross/net treatment lacks a verifiable bridge;
- a fee bearer, amount, currency, FX conversion, `T_bridge` mapping, source,
  checksum/provenance, source event ID, or fee type is missing or ambiguous;
- a fee `component_id` or fee component reference is duplicated, a fund-borne
  fee is deducted without authoritative holder-level evidence, or an unknown
  fee is assumed to be zero; or
- a `component_id` is duplicated.

Except for the explicitly defined `UNSETTLED_RESIDUAL` defer above, each case
results in `requirement_rejected` and
`REAL_SOURCE_PACKET_REVIEW_FAILED` when found by the independent Sol reviewer.
No smoothing, inferred splice, imputed consideration, automatic ratio
inversion, silent correction, or unapproved state promotion is allowed.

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
the required decision evidence. `requirement_passed`,
`requirement_rejected`, and `requirement_deferred` are mutually exclusive
decision-record results for one row; they are not packet or contract states.
The specified packet and contract states below are the only state results. A
hard reject found in the independent decision is always
`REAL_SOURCE_PACKET_REVIEW_FAILED`, except R-14 which is a contract-design
decision and therefore results in `REAL_SOURCE_CONTRACT_REVIEW_FAILED`.
`unknown`, `missing`, and `ambiguous` evidence can never pass or defer unless a
row names one deterministic defer condition. No row grants a probe, source,
transform, NAV, backtest, Gate, shadow, production, optimization, or
factor-mining permission.

| Requirement ID | Required evidence | Objective pass condition | Hard rejection condition | Unknown/missing/ambiguous behavior | Decision actor and record | Pass result | Reject result | Defer result | Next permission by result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| R-01 source identity | Manifest evidence IDs for legal publisher, owner, endpoint/file, wrapper mapping, source/schema version, and retrieval binding. | Every claimed source component has all bindings in sections 3-5 and 4.1. | Wrapper substitutes for authority; any identity/version/schema binding absent. | Hard reject. | Independent Sol reviewer; R-01 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-02 only. Reject: packet author may only replace R-01 evidence through `evidence_incomplete`. Defer: none. |
| R-02 license | Terms evidence ID with version/effective date and exact access/retention method. | Terms explicitly permit the declared read-only method and declared retention. | Terms prohibit, expire, contradict, or omit the declared method. | Hard reject. | Independent Sol reviewer; R-02 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-03 only. Reject: packet author may only replace R-02 evidence through `evidence_incomplete`. Defer: none. |
| R-03 schema and field parsing | Official dictionary evidence ID for every inspected field/type/unit/null/order/error semantic. | Each required field parses exactly into its documented type/unit/timezone. | Missing required field; unparseable date/time/timezone/currency/number; schema drift. | Hard reject. | Independent Sol reviewer; R-03 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-04 only. Reject: packet author may only replace R-03 evidence through `evidence_incomplete`. Defer: none. |
| R-04 NAV basis and identity | Official `unit_nav` field evidence ID, share-class/currency/basis identity, and embedded-FX statement. | The field is official unit NAV for exactly one legal share class/currency/basis. | Generic/accumulated/adjusted/estimated/market value used as unit NAV; identity unclear. | Hard reject. | Independent Sol reviewer; R-04 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-05 only. Reject: packet author may only replace R-04 evidence through `evidence_incomplete`. Defer: none. |
| R-05 distributions and reinvestment | Evidence IDs for complete category scope, notice/event IDs, entitlement/ex/payment/reinvestment path, amount/currency/fee/tax/rounding, and visibility. | Every required distribution leg maps to evidence and section 9.1 order. | Missing path, price/formula, currency, fee/tax/rounding, event ID, visibility, or ordering. | Hard reject. | Independent Sol reviewer; R-05 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-06 only. Reject: packet author may only replace R-05 evidence through `evidence_incomplete`. Defer: none. |
| R-06 splits, conversions, classes | Evidence IDs for taxonomy, class mapping, directed ratio, every gross consideration component, every holder-borne positive fee/tax component, bearer, currency/FX, timestamps, and the section 8.1 bridge. | The directed share bridge and the gross-to-net value bridge both close within `epsilon`; `F_event >= 0` is deducted once only from `V_pre_gross`; every disposition is exclusive; and class identity is exact. | Any section 8.1.4 hard-rejection scenario, missing bridge input/provenance, incompatible basis, ambiguous class, ratio inversion, fee double count, unknown gross/net basis, or `F_event < 0`. | Hard reject except the explicit fixed-authority `UNSETTLED_RESIDUAL` defer in section 8.1.3, which section 8.1.4 extends to an otherwise fully evidenced unsettled holder fee/tax and never permits a passing bridge. | Independent Sol reviewer; R-06 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | Only `UNSETTLED_RESIDUAL`, or the section 8.1.4 fully evidenced unsettled-holder-fee/tax extension, with fixed authoritative settlement identity/time/terms: `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`, reason `continuity_deferred_pending_settlement`; resubmission needs the final settlement component; only the independent Sol reviewer re-evaluates R-06. | Pass: evaluate R-07 only. Reject: packet author may only replace R-06 evidence through `evidence_incomplete`. Defer: submit only the named settlement evidence; no other permission. |
| R-07 QDII chronology | Evidence IDs for economic/publication/visible/observation timestamps and named market calendars. | Every record satisfies `economic <= publication <= visible <= observation` with timezone-aware instants. | Date-only inference where intraday order matters; synthetic holiday NAV; cutoff-invisible record. | Hard reject. | Independent Sol reviewer; R-07 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-08 only. Reject: packet author may only replace R-07 evidence through `evidence_incomplete`. Defer: none. |
| R-08 FX | Evidence IDs for native/ledger currency, embedded-or-conversion route, pair/direction/fixing/version/calendar, and journal. | Exactly one route applies; all mandatory section 11.1 fields exist and rate is positive/finite. | Any section 11.1 hard-rejection condition or double conversion. | Only `stale_fx` may defer under section 11.1; every other unknown is hard reject. | Independent Sol reviewer; R-08 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | Only `stale_fx` with the exact authority-defined fixing, maximum staleness, calendar, and as-of rule: `requirement_deferred`; `REAL_SOURCE_PACKET_INCOMPLETE`, reason `fx_deferred_pending_authoritative_fixing`; resubmission needs that authoritative FX evidence; only the independent Sol reviewer re-evaluates R-08. | Pass: evaluate R-09 only. Reject: packet author may only replace R-08 evidence through `evidence_incomplete`. Defer: submit only the named FX evidence; no other permission. |
| R-09 completeness and no-event proof | Inception/cutoff, pagination/archive, coverage reconciliation, migration, and authoritative no-event evidence IDs. | Every component covers the full interval or has exact authoritative no-event proof. | Missing interval, partial sample asserted complete, undocumented empty result, gap, or unbridged migration. | Hard reject. | Independent Sol reviewer; R-09 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-10 only. Reject: packet author may only replace R-09 evidence through `evidence_incomplete`. Defer: none. |
| R-10 revisions and as-of | Version keys, original/revised values, timestamps, supersedes links, frozen lineage evidence IDs. | Historical as-of selection uses only records visible by cutoff and preserves all versions. | Destructive overwrite, missing lineage, or later revision used before visibility. | Hard reject. | Independent Sol reviewer; R-10 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-11 only. Reject: packet author may only replace R-10 evidence through `evidence_incomplete`. Defer: none. |
| R-11 checksum and provenance | Section 4.1 artifact manifest with all raw/normalized/candidate SHA-256 parent links and row/event locators. | Every child reaches immutable raw evidence and all required identity/version/tool bindings exist. | Missing checksum, parent, locator, source/version, transform/checker/config/commit binding, or undeclared persistence. | Hard reject. | Independent Sol reviewer; R-11 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-12 only. Reject: packet author may only replace R-11 evidence through `evidence_incomplete`. Defer: none. |
| R-12 deterministic event order | All section 9.1 key fields, authority precedence evidence when applicable, and source event IDs. | Every event has a unique total key and identical inputs yield identical order. | File/API/wrapper order used; missing key; non-comparable version; unresolved material tie. | Hard reject. | Independent Sol reviewer; R-12 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-13 only. Reject: packet author may only replace R-12 evidence through `evidence_incomplete`. Defer: none. |
| R-13 probe boundary | Frozen envelope, endpoint/method/window/call/byte cap, all output channels, temp cleanup, and no-write controls. | A design names every channel and permits only section 4.1 temporary behavior. | Out-of-envelope flow, undeclared persistence, absent cleanup, prohibited write, or automatic promotion. | Hard reject. | Independent Sol reviewer; R-13 decision record. | `requirement_passed`; lifecycle remains `review_eligible` / `REAL_SOURCE_PACKET_REVIEW_READY`, with no packet-status promotion. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-14 only. Reject: packet author may only replace R-13 evidence through `evidence_incomplete`. Defer: none. |
| R-14 contract design review | Revised contract, independent review record, and status record. | An independent Sol reviewer records `PASS` for this exact contract revision. | Author self-approval, skipped review, or `PASS_WITH_REQUIRED_CHANGES`. | Hard reject; `PASS_WITH_REQUIRED_CHANGES` is blocking. | Independent Sol reviewer; R-14 decision record. | `requirement_passed`; only the independent `PASS` record may set `REAL_SOURCE_CONTRACT_APPROVED`; the packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED` until later submitted. | `requirement_rejected`; `REAL_SOURCE_CONTRACT_REVIEW_FAILED`; packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: evaluate R-15 only after a later actual packet is submitted; no probe or source permission. Reject: only revise the contract and return it to `REAL_SOURCE_CONTRACT_REVIEW_READY`. Defer: none. |
| R-15 packet admission review | Complete packet, all prior matrix decision records, and approved exact contract revision. | The independent Sol reviewer records `PASS` for R-01 through R-14 on that immutable packet and exact approved contract. | Any failed/hard-rejected row, author decision, missing record, or unapproved/changed contract. | Hard reject. | Independent Sol reviewer; R-15 decision record. | `requirement_passed`; the matrix is complete and only the independent Sol reviewer may set `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` under section 15.1. | `requirement_rejected`; `REAL_SOURCE_PACKET_REVIEW_FAILED`. | `DEFER_NOT_PERMITTED`; use the stated reject result. | Pass: no operational action; a separately authorized bounded execution request is the only later possible step. Reject: packet author may only replace evidence through `evidence_incomplete`. Defer: none. |

The decision record for each row must include its requirement ID, the exact
evidence IDs reviewed, reviewer identity, timestamp, one pass/reject/defer
result, cited objective condition, and resulting formal state. Terms such as
"reasonable", "sufficient", "adequate", "normally", or "as necessary" have
no decision effect unless an authority evidence ID supplies a numeric threshold
used in the row.

#### 14.1 Matrix Aggregation Rule

`matrix_complete` is a decision-record predicate, not a packet state. It is
true only when every mandatory R-01 through R-15 record is
`requirement_passed`, every mandatory evidence item is complete, and the exact
contract and packet revisions remain bound to their provenance records.

- Any hard-rejected row prevents `matrix_complete` and prevents entry to
  `review_eligible` or `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE`.
- Any R-06 or R-08 deterministic defer prevents `matrix_complete` and prevents
  entry to `review_eligible` or `READ_ONLY_EVIDENCE_PROBE_ELIGIBLE` until the
  named evidence is supplied and independently re-evaluated.
- A row-level pass is not packet approval, source approval, probe eligibility,
  transform approval, adjusted NAV approval, backtest permission, or Gate
  unlock. Before all mandatory rows pass, the packet remains
  `candidate_unverified` or `evidence_incomplete`, as applicable.
- `matrix_complete` is not source approval. It can yield only the existing
  packet state transition specified in section 15.1, executed and recorded by
  its designated independent Sol reviewer; it cannot grant execution authority.
- No actor may automatically promote a state. Contract and packet state changes
  require the existing designated actor, immutable decision record, and the
  revalidation rules in section 15.1.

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
For the current approved instance, the formal contract-design status is
`REAL_SOURCE_CONTRACT_APPROVED` after the independent Sol review recorded
`PASS` for normative baseline
`e2e11a126210d84d47ffd8efd72955e9b68a9167` in review decision
`d3c6966812cf269fae4c985082ca17b6f6d14d20`. That formal status closeout is
documented in section 18 and does not admit a packet or make a probe eligible.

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
  cash-in-lieu/fractional/fee/tax treatment, non-gross or unknown gross/net
  consideration, a duplicated or negative holder fee, an unknown fee assumed
  zero, or ambiguous class mapping;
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

Status basis for this formal closeout:

- normative contract baseline:
  `e2e11a126210d84d47ffd8efd72955e9b68a9167`
- independent review decision:
  `d3c6966812cf269fae4c985082ca17b6f6d14d20`
- N-01 and F-01 through F-07: `CLOSED`
- new required findings: `0`

`REAL_SOURCE_CONTRACT_APPROVED` means only that the contract design for the
exact reviewed baseline passed independent design review and that this
documentation closeout records that result. It does not mean that a real
evidence packet has been submitted. It does not mean packet admission `PASS`.
It does not set `read_only_evidence_probe_eligible=true`. It does not authorize
a probe. It does not approve a real source, transform, adjusted NAV series,
real backtest, strategy input, Gate change, shadow mode, or production use.
All allowed flags remain false, and both backtest states remain blocked.

The only next step is to design and freeze the assembly scope and authorization
boundary for a real-source evidence packet under this approved contract design.
After that design is frozen, an actual source packet must still be submitted,
then independently pass sections 4-15. Only a later packet admission `PASS` may
establish probe eligibility. Probe eligibility still requires a separate,
bounded, explicit execution authorization before any probe may run.
