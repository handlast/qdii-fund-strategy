# Total Return Transform Proof Contract

## Status And Scope

This is a revised candidate proof contract for the route "official unit NAV
plus official corporate-action events." It specifies evidence, versioning,
timing, accounting, and rejection conditions that a future transform would
have to prove. It is not transform approval, source approval, adjusted NAV
approval, formula approval, data collection authority, or a gate review.

This revision responds to every required change in
`total_return_transform_contract_static_review.md` and to the one remaining
no-look-ahead series/consumer-separation finding in
`total_return_transform_contract_second_static_review.md`. It does not
replace, approve, or alter either independent review. The revised contract must
receive a third independent static review before any tiny synthetic fixture may
be considered.

No real fund, source, event feed, formula, transform output, or adjusted NAV is
approved. `BACKTEST_ELIGIBILITY_BLOCKED` and `BACKTEST_CREDIBILITY_BLOCKED`
remain active. All allowed flags remain false:

```text
factor_mining_allowed=false
optimization_allowed=false
shadow_allowed=false
production_allowed=false
```

This contract is docs-only. It does not authorize an interface call, real-data
sample, fetch, backfill, CSV, manifest, `data/**` write, `results/**` write,
checker, test, fixture, backtest, factor mining, optimization, shadow flow, or
production flow.

## 1. Input Identity, Coverage, And Versions

Every input is identified at fund-code and share-class level. A transform is
blocked unless every input has an official evidence bundle containing:

- legal publisher or fund-manager identity;
- exact notice, filing, statement, table, or file identity;
- applicable terms or authoritative publication basis;
- field definition, unit, native currency, date/time convention, timezone, and
  immutable source/version identity;
- economic, publication, and visibility timing evidence required by this
  contract; and
- coverage evidence required by section 7.

`unit_nav`, `acc_nav`, legacy `nav`, and `adjusted_nav` remain distinct
identities. `acc_nav` must never reconstruct, infer, or overwrite a ledger
input or result. An aggregation interface, library adapter, or vendor feed may
transport official material or cross-check a value, but cannot replace the
official evidence bundle.

### 1.1 Business Identity And Versioned Records

A business event and a published version are different identities. The
transform must preserve both; it may not silently deduplicate by date or amount.

```text
business_event_key = (
  publisher_id,
  official_notice_id,
  fund_code,
  share_class_id,
  event_type,
  event_leg_id,
  economic_datetime
)

versioned_event_record_key = (
  business_event_key,
  immutable_source_version_id,
  revision_or_correction_id,
  first_publication_datetime,
  first_visible_datetime
)
```

`economic_datetime`, `first_publication_datetime`, and
`first_visible_datetime` must be timezone-aware. `event_leg_id` distinguishes
separately published or separately accounted legs of one notice, such as a
cash payment and a direct reinvestment leg. The official notice identifier may
be a notice, filing, statement, table, or other official identifier, but its
publisher and immutability must be evidenced.

NAV rows follow the same version model:

```text
business_nav_key = (
  publisher_id,
  fund_code,
  share_class_id,
  nav_valuation_economic_datetime,
  valuation_convention
)

versioned_nav_record_key = (
  business_nav_key,
  immutable_source_version_id,
  revision_or_correction_id,
  first_publication_datetime,
  first_visible_datetime
)
```

Every later official correction, withdrawal, or replacement must retain the
earlier version, identify `supersedes`, and preserve both versions' immutable
identities and publication/visibility times. A replacement becomes eligible in
an as-of series only at or after its own `first_visible_datetime`; it must not
rewrite an earlier as-of decision history. A withdrawn record remains in the
audit trail with its withdrawal/supersession relationship and is not silently
deleted. Competing records without an authoritative supersession relationship
are an unresolved conflict and must be rejected.

An exact duplicate `versioned_*_record_key` is rejected. Multiple records with
the same business key are valid only when this version/supersession rule proves
their relationship. Date-only, source-file modification time, download time,
or an unexplained vendor revision is not version proof.

### 1.2 Corporate-Action Evidence

Dividend/distribution events, split/conversion events, and share-class events
must each have their own official evidence. Every event source must identify
the fund/share class, business and versioned keys, event type, required
economic datetimes, amount or ratio, native currency, entitlement, settlement,
conversion, and reinvestment rules that apply.

Dividend evidence cannot stand in for split/conversion evidence, and neither
can stand in for a share-class merger, exchange, or conversion rule. A
share-class conversion is not a simple split unless official evidence proves
that all of its exchange, pricing, consideration, fee, tax, and fractional-unit
rules are identical to a simple split.

## 2. Unified Economic-Time And Ledger Model

The future transform must use a dated holdings ledger, not an inferred adjusted
series. Let:

```text
U = units held in the identified share class
P = positive official unit_nav, expressed in the ledger currency per unit
C = paid cash balance in the declared ledger currency
R = dividend_receivable balance in the declared ledger currency
V = U * P + C + R
```

`R` is a separately recorded asset. It is not paid cash and cannot be used for
a purchase until the official path in section 3 proves the transfer. Every
ledger movement must preserve before-state, after-state, source keys, native
and ledger-currency amounts, time, and applicable FX evidence for `U`, `C`,
and `R`.

### 2.1 Required Economic Datetimes And NAV State

Each of the following must be a timezone-aware economic datetime, or a
timezone-aware datetime derived from an official rule that explicitly states a
market/fund cut-off, timezone, and date convention:

- entitlement cut-off;
- receivable recognition;
- ex-NAV transition;
- payment;
- reinvestment;
- split, conversion, or share-class exchange;
- each NAV valuation.

The transform cannot substitute a calendar `record_date`, `ex_date`,
`payment_date`, `reinvestment_date`, or `nav_date` for its corresponding
economic datetime. In particular,
`receivable_recognition_economic_datetime` must be proven by the official
rule; it is never presumed to equal the record-date cut-off or the ex-NAV
transition.

For every index valuation, `P_t` means the official **post-event** unit NAV at
the proven `nav_valuation_economic_datetime`. The index state at `t` includes
every event whose proven economic datetime is at or before that valuation and
whose ordering is compatible with it. An event whose relation to the NAV
valuation is unknown cannot be paired with that NAV and must be rejected.

The baseline `t0` is the declared **closing state** at a timezone-aware
`baseline_valuation_economic_datetime`. `U_0`, `C_0`, `R_0`, and `P_0` are all
post-event closing values. Events at the baseline boundary belong in `t0` only
when the official time/order proves that they occurred at or before the closing
valuation; otherwise they belong to the next interval. An ambiguous boundary
event is rejected.

### 2.2 Event Ordering And Internal-Event Conservation

For every same-day or same-cut-off event set, official evidence must establish
a total order using economic datetime and, where necessary, an official
positive sequence ordinal. The ledger first takes any entitlement snapshot at
its official cut-off, then processes every event in that proven order, and only
then pairs the resulting state with a compatible post-event NAV valuation.
There is no default order such as dividend-before-split or split-before-
dividend.

For an internal corporate action, define compatible official before and after
event valuation bases `P_e_before` and `P_e_after`. The ledger must prove the
event bridge:

```text
V_e_before = U_before * P_e_before + C_before + R_before
V_e_after  = U_after  * P_e_after  + C_after  + R_after
V_e_before = V_e_after
```

The equality is tested at the event's compatible valuation basis, not across an
unexplained period of market movement. If a separately proven fee, tax, or
cash disbursement leaves the holder's ledger, it must have its own amount,
recipient, rule, and ledger movement, and the reconciliation must explicitly
show it:

```text
V_e_before = V_e_after + documented_external_charge
```

Such a charge is never silently absorbed into NAV return. The corporate-action
portion must still conserve `U * P + C + R`; an unknown charge rejects the
event. Cash consideration or fractional-unit compensation retained by the
holder belongs in `C` or `R` and remains inside `V_e_after`.

An external investor deposit, redemption, or withdrawal is not a corporate
action. It must use a separately identified investor-flow ledger entry with
its own evidence and must never be relabelled as NAV return. The adjacent-date
return formula in section 4 is valid only for intervals without such flows;
an interval containing one is rejected unless a separate, explicitly approved
cash-flow-neutral methodology is supplied outside this candidate contract.

### 2.3 Currency And FX Journal

The ledger currency is declared once for a fund/share-class ledger. Every NAV,
distribution amount, reinvestment price, cash consideration, fee, tax, and
fractional-unit amount must record:

- native currency;
- ledger currency;
- official FX source and immutable/versioned identity when currencies differ;
- FX rate, rate economic datetime, direction, and timezone; and
- the exact conversion journal entry producing the ledger-currency amount.

Let `x_native` be an amount and `fx_native_to_ledger` the evidenced rate at the
stated rate time. Its ledger value is:

```text
x_ledger = x_native * fx_native_to_ledger
```

FX enters a return component exactly once: when an amount or NAV is converted
into ledger currency at its documented source/rate/time. It may not be added as
a second overlay return. If official field definitions state that an RMB share-
class unit NAV already embeds FX, `P` is that RMB NAV and no separate FX return
or conversion layer may be applied to `U * P`. Event cash flows in another
currency may still be converted once under their own official event-FX rule.
Unknown, incompatible, or duplicated FX treatment rejects the affected
fund/share class.

## 3. Corporate-Action Journals

### 3.1 Cash Dividends And Distributions

Every cash-distribution record must separately state, when applicable:

| Required field | Required meaning |
| --- | --- |
| `entitlement_cutoff_economic_datetime` | Official timezone-aware cut-off and rule determining entitled holdings. |
| `receivable_recognition_economic_datetime` | Official timezone-aware time at which the entitlement becomes a receivable; never assumed from record or ex date. |
| `ex_nav_economic_datetime` | Official timezone-aware ex-NAV transition, if defined. |
| `payment_economic_datetime` | Official timezone-aware credit or payable time. |
| `reinvestment_economic_datetime` | Official timezone-aware unit-credit time, only when official rules establish automatic or elected reinvestment. |
| `cash_per_entitled_unit` | Positive distribution amount per entitled unit, native currency, and FX rule. |
| `reinvestment_price` | Official price, pricing convention, currency, FX rule, fee/tax treatment, and valuation compatibility. |

Evidence must define `U_entitled` at the official entitlement cut-off. Let
`D_native = U_entitled * cash_per_entitled_unit` and let `D_ledger` be its
single documented conversion under section 2.3. At the official receivable
recognition time, the journal is:

```text
Delta_R_recognition = +D_ledger
Delta_C_recognition = 0
Delta_U_recognition = 0
```

The compatible ex-NAV transition and this `R+` movement must satisfy the
internal-event conservation bridge in section 2.2. Neither the record-date
cut-off nor the ex-NAV transition alone credits cash or purchases units unless
the official rule also proves receivable recognition at that exact time.

The cash path closes as follows at the official payment time:

```text
Delta_R_payment = -D_ledger
Delta_C_payment = +D_ledger
Delta_U_payment = 0
```

`R- / C+` is an asset transfer, not investment performance. It must preserve
`V = U * P + C + R` absent a separately evidenced NAV movement. A payment
cannot create a return or repair a previously missing ex-date amount.

### 3.2 Automatic Or Elected Reinvestment

Reinvestment must follow one, and only one, officially proven path. The
evidence must state the allocation amount, price, native and ledger currencies,
single FX conversion, fees, taxes, rounding, fractional-unit disposition, and
all economic datetimes. Unknown values reject the claimed reinvested-total-
return transform.

When official rules prove that cash is credited before units are purchased, use
these two distinct journals:

```text
# payment
Delta_R = -D_ledger
Delta_C = +D_ledger

# reinvestment, for allocation A_ledger
Delta_C = -A_ledger
Delta_U = +units_purchased
```

`units_purchased` must be proven from the official reinvestment price and its
currency/FX convention. The reinvestment bridge must show the compatible value
of the acquired units equals `A_ledger`, after separately documented fee, tax,
or fractional-unit cash entries. Any unallocated remainder must follow an
officially proven cash or receivable path; it cannot disappear.

When official rules instead prove a direct conversion from receivable to units,
use:

```text
Delta_R = -A_ledger
Delta_U = +units_purchased
Delta_C = 0
```

The direct path is rejected unless official evidence proves that no intermediate
cash credit is required and proves the allocation, price, FX, fee, tax, and
fractional-unit treatment. Reinvestment is never presumed to occur on the
ex-NAV date or at that day's NAV.

### 3.3 Splits, Conversions, And Share-Class Events

Every split/conversion record must prove its ratio direction. Where the
official definition says `new_units_per_old_unit`, the mechanical unit movement
is:

```text
U_after = U_before * new_units_per_old_unit
```

Any other ratio convention may be transformed only with an official definition
that proves its direction. The factor must be positive. For every split,
conversion, merger, exchange, or share-class event, evidence must also prove:

- before and after share-class identities;
- effective timezone-aware economic datetime and same-time ordering;
- compatible before and after unit NAV or official pricing basis;
- cash consideration, if any, and its `C` or `R` journal;
- fractional-unit disposition and cash compensation, if any;
- fees, taxes, and their separate charge journals; and
- the complete exchange rule for a share-class conversion.

The post-event `U`, `P`, `C`, and `R` state must pass section 2.2's conservation
bridge. A share-class conversion is rejected if it is represented as a simple
unit ratio without the official exchange, consideration, fractional, fee, tax,
and pricing rules. Unknown cash compensation, fractional-unit treatment, fees,
taxes, or conversion rules are rejection conditions, not inferred balances.

## 4. Valuation, Return, And Execution Boundary

### 4.1 Recomputable Wealth And Missing NAV

For the declared baseline closing state:

```text
U_0 = initial units, with source or fixture identity
C_0 = paid cash in the declared ledger currency
R_0 = dividend receivable in the declared ledger currency
P_0 = positive compatible official post-event unit_nav
V_0 = U_0 * P_0 + C_0 + R_0
I_0 = declared positive index base, for example 100
```

`U_0`, `V_0`, and `I_0` must be positive. `C_0` and `R_0` must be non-negative
unless a separately proven liability rule applies. All balances and `P_0` must
be valued at the baseline closing time defined in section 2.1.

At a compatible official NAV valuation time `t`, after all proven prior or
same-time events are processed:

```text
V_t = U_t * P_t + C_t + R_t
total_return_index_t = I_0 * V_t / V_0
```

If a validated event occurs without a compatible official NAV at its event
time, the ledger records its validated before/after state and event journal,
but generates **no index point** for that event date/time. The next index point
may occur only at the next compatible positive official post-event NAV
valuation. It values the then-current `U`, `C`, and `R`; it does not value the
event with a forward-filled or stale NAV.

Let `t_i` be the prior generated index valuation and `t_j` the next generated
compatible valuation. When the interval contains no external investor flow:

```text
ledger_return_(t_i,t_j) = V_tj / V_ti - 1
```

The return interval's endpoints are exactly `t_i` and `t_j`, not an unvalued
event date between them. All validated internal-event journals in `(t_i, t_j]`
are reflected in `V_tj`. Silent carry-forward, generic gap filling, or using a
stale NAV to create an index point is prohibited.

### 4.2 Performance Index Is Not An Execution Price

`total_return_index` is a performance-measurement output only. It is not a
unit NAV, subscription price, redemption price, tradeable price, or execution
input. An implementation, fixture, or consumer that uses it as any of those
must reject the input.

Any future execution model may use only the official `unit_nav` for the exact
share class and separately proven subscription/redemption, order-submission,
confirmation, cutoff, and settlement rules. Its execution availability is
separate from the index's performance measurement and cannot be inferred from
the index level.

## 5. Visibility, Decision Cut-Off, And Separate Data Products

Every NAV and event version must carry these distinct, timezone-aware fields:

| Field | Meaning | Allowed use |
| --- | --- | --- |
| `economic_datetime` | Instant represented by a NAV valuation or at which an event economically occurs. | Historical ledger and performance timing. |
| `first_publication_datetime` | First time the identified version was published by its official source. | Publication evidence only. |
| `first_visible_datetime` | Earliest time the identified version becomes available after documented processing/calendar rules. | Signal and order eligibility only. |
| `execution_availability_datetime` | Earliest time the separately evidenced execution rule can use the official unit NAV. | Execution modelling only. |

The strategy must declare a timezone-aware `decision_cutoff_datetime` rule for
each decision session. A NAV/event version may enter a strategy input only when
its `first_visible_datetime` is at or before that decision cut-off. A value may
enter an execution rule only when its separate
`execution_availability_datetime` also permits it. Date-only publication,
visibility, or availability evidence cannot pass this contract where it leaves
the order relative to a decision cut-off unknown.

The transform has two distinct output data products. They must never be
unlabelled, conflated, or silently substituted for one another.

### 5.1 `performance_economic_series`

`performance_economic_series` is an after-the-fact, economically dated
performance-measurement series. It represents the complete known economic
history at each `economic_datetime`. At construction time it may use confirmed
authoritative latest NAV/event versions and correction records, including a
later correction that restates an earlier economic point.

Every such output must be labelled `series_purpose=performance_only`. It may
be used only for after-the-fact performance measurement, audit, and
reconciliation. It is prohibited as an input to a signal, factor, decision,
order, or execution. Mathematical correctness of a `total_return_index` does
not change that prohibition when it belongs to this data product.

### 5.2 `strategy_as_of_series(cutoff)`

`strategy_as_of_series(cutoff)` is the sole strategy data product. Its `cutoff`
must be a timezone-aware `decision_cutoff_datetime`. For every business NAV or
event identity, it selects only an authoritative version for which
`first_visible_datetime <= cutoff`. The selection must use the authoritative
supersession relationship among only those eligible versions. If a correction
is not yet visible at `cutoff`, the series must retain the predecessor version
that was visible at that cutoff; it must not select the ultimately corrected
history.

A correction enters only `strategy_as_of_series` outputs whose cutoff is at or
after that correction record's own `first_visible_datetime`. Its
`economic_datetime` may still identify a historical NAV valuation or event,
but it does not make the correction visible before that time. Every historical
decision point must be reconstructed using that decision point's own cutoff.
Recomputing early signals from the complete history selected at a final cutoff
is prohibited.

Every `strategy_as_of_series(cutoff)` output must explicitly carry:

- `series_purpose=strategy_as_of`;
- `as_of_cutoff`, equal to the timezone-aware declared cutoff;
- `version_selection_policy`, identifying the authoritative
  visibility-constrained supersession rule; and
- `source_snapshot_identity`, identifying the immutable selected NAV/event
  version keys and source-version snapshot sufficient to reproduce the
  selection.

### 5.3 Strategy Consumer Boundary And Corrections

A strategy consumer may accept only a
`strategy_as_of_series(cutoff)` carrying every label and evidence required by
section 5.2. It must reject an unlabelled series, a mixed series,
`performance_economic_series`, any input without a timezone-aware cutoff, or
any input without version-selection evidence and source snapshot identity. A
`total_return_index` from a performance-only product must be rejected as a
strategy input even when its mathematics is correct. Section 4.2 continues to
require a separately proven official `unit_nav` execution rule; neither series
product supplies an execution price.

`performance_economic_series` may restate past economic points when an
authoritative latest version corrects them. In contrast,
`strategy_as_of_series(cutoff)` must not backfill a correction into any earlier
cutoff. A withdrawal, conflict, or unresolved supersession relationship remains
a rejection condition; it cannot be cured by selecting the final
`performance_economic_series` history. `nav_date`, announcement date, download
time, or file modification time does not establish `economic_datetime`,
`first_visible_datetime`, or any version-selection fact.

## 6. QDII Timing And Staleness Rules

QDII evidence must identify the exact share-class currency and FX treatment.
For an RMB share class whose official unit NAV already embeds FX, section 2.3
prohibits a second FX return or conversion layer on `U * P`.

Every non-current, delayed, or missing QDII observation must be classified by
an official rule under the following table. `max_staleness_duration` is either
an officially stated maximum or an officially proven alternative rule that
requires no new valuation until the next actual valuation. It may not be made
up by the transform.

In this table, an index point is a performance-economic observation and a
signal rule applies only when the observation is selected by the separately
labelled `strategy_as_of_series(cutoff)` under section 5. A delayed observation
is not a strategy input before its own `first_visible_datetime`, even when its
economic datetime is historical.

| Condition | Required economic and publication evidence | Index-point rule | Signal rule | Staleness boundary |
| --- | --- | --- | --- | --- |
| Domestic-market holiday | Official domestic holiday rule and timezone; either an official no-valuation economic state or a proven valuation datetime. Publication and visible datetimes for any published NAV are required. | No point for an official no-valuation day. A point exists only for a compatible actual valuation. | No current-NAV signal from a no-valuation day; any published actual valuation is eligible only after `first_visible_datetime`. | No forward-fill. If the official rule has no maximum, it must require deferral until an actual valuation. |
| Overseas-market holiday | Official relevant overseas-market calendar/rule, timezone, valuation treatment, and publication/visible datetimes. | Only a compatible actual valuation may produce a point; a holiday classification alone cannot. | Eligible only after `first_visible_datetime` and only for an actual compatible valuation. | Must state `max_staleness_duration` or defer until the next actual valuation. |
| Valuation lag | Actual valuation economic datetime plus later official publication and visible datetimes. | One point may be placed at the actual compatible valuation datetime after historical validation; it is not an extra point at publication. | Not eligible before `first_visible_datetime`. | Lag duration and official rule must be proven; otherwise reject. |
| Delayed publication | Actual valuation economic datetime, reason/rule for delayed publication, and publication/visible datetimes. | One point only at the compatible actual valuation datetime; no point at a guessed date. | Not eligible before `first_visible_datetime`; a post-cutoff publication waits for the next eligible decision. | Must state `max_staleness_duration` or an official defer-until-actual-valuation rule. |
| Stale NAV | Original valuation economic datetime, explicit stale status/rule, publication/visible datetimes, and next actual valuation when available. | No new point on the later stale-observation date. The old point remains only at its original valuation time. | Not eligible as a current NAV or current return input; wait for the next compatible actual valuation. | A stated `max_staleness_duration` may only classify/reject; it never authorizes forward-fill. Exceeding it rejects. |

An observation without the required time evidence, a stated official rule, or a
matching table row is rejected. The transform cannot treat a generic gap as a
holiday, valuation lag, delayed publication, or permitted stale NAV.

## 7. Completeness Proof, Coverage, And Rejection Rules

An interface returning no records does not prove that a fund had no events.
Each fund/share class requires either:

- an official coverage declaration from fund inception through declared sample
  cut-off covering unit NAV, dividends/distributions, splits, conversions, and
  share-class events; or
- authoritative no-event evidence identifying the same fund/share class, full
  period, and event category.

The future evidence packet must record separate coverage statuses for every
fund/share class and period:

| Coverage dimension | Minimum status to record |
| --- | --- |
| unit NAV | Official identity, field, native/ledger currency, economic-date/time coverage, version coverage, and publication/visibility coverage. |
| dividends/distributions | Official coverage or authoritative no-event proof, including entitlement, receivable, payment, and reinvestment timing where applicable. |
| splits/conversions | Official coverage or authoritative no-event proof, including exchange, compensation, fractional, fee, tax, and ordering rules. |
| share-class events | Official coverage or authoritative no-event proof with before/after class identity and exchange rules. |
| currency and FX basis | Official share-class definition and each required one-time conversion rule. |
| timing | Economic, publication, visibility, and execution-availability coverage, including QDII classification where applicable. |

The following conditions block the fund/share class and prevent index output.
They are not candidates for silent filling, carry-forward, deduplication, or
best-effort interpretation.

| Condition | Required result |
| --- | --- |
| Missing source identity, terms, field definition, immutable version identity, required event field, or coverage proof | reject |
| Missing timezone-aware required economic, publication, visibility, or execution-availability time; date-only evidence that leaves ordering unknown | reject |
| Missing or non-positive compatible unit NAV, reinvestment price, `V_0`, or index base | reject |
| Non-positive initial units, negative cash/receivable without a separately proven liability rule, negative dividend, or non-positive conversion factor | reject |
| Declared dividend with zero amount, unknown entitled units, recognition time, payment path/time, native currency, FX rule, fee/tax, or fractional treatment | reject |
| Reinvestment with unknown allocation, path, date/time, price, currency, FX, fee, tax, rounding, or fractional-unit rule | reject |
| Unknown relation of an event to its compatible NAV valuation, unknown same-time ordering, or ambiguous `t0` boundary event | reject |
| Missing split/conversion/share-class exchange identity, ratio direction, pricing basis, consideration, fractional-unit, fee, tax, or complete conversion rule | reject |
| Internal-event conservation bridge cannot be computed or fails without a separately proven explicit charge bridge | reject |
| Event without compatible NAV used to create a same-date index point; forward-filled or stale NAV used for valuation | reject |
| Unresolved duplicate, conflict, correction, withdrawal, or supersession relationship | reject |
| Missing native/ledger currency, FX source/rate/time/direction/journal, or repeated FX return/conversion | reject |
| RMB-class NAV documented as FX-inclusive plus an added FX overlay return or conversion | reject |
| QDII timing/staleness observation without a matching section 6 rule and required evidence | reject |
| `total_return_index` used as an executable NAV, subscription/redemption price, or trade price | reject |
| Strategy consumer receives an unlabelled, mixed, or `performance_economic_series` input; or a performance-only `total_return_index` is used for a signal, factor, decision, order, or execution | reject |
| `strategy_as_of_series(cutoff)` lacks `series_purpose=strategy_as_of`, a timezone-aware `as_of_cutoff`, `version_selection_policy`, `source_snapshot_identity`, or evidence that every selected NAV/event version had `first_visible_datetime <= cutoff` | reject |
| A historical strategy decision is rebuilt from a final cutoff rather than its own decision cutoff; or a correction is backfilled before its own `first_visible_datetime` | reject |
| `acc_nav` used to infer missing inputs or overwrite the ledger result | reject |

012922 and 021842 remain future minimum pilot identifiers only. This document
adds no real samples for them. The six missing funds 026207, 026247, 026292,
026439, 026647, and 026704 remain coverage blockers. This revision neither
supplies data nor narrows their blocking status.

## 8. Future Toy-Fixture Acceptance Invariants

Only after the third independent static review passes may a separately
authorized tiny synthetic fixture be considered. It must test contract
mechanics only and cannot approve a real source, formula, fund, adjusted NAV,
coverage claim, backtest result, or gate change. At minimum, it must prove:

- with no events, `total_return_index` has the same return as compatible
  `unit_nav`;
- a multi-day interval from ex-NAV/receivable recognition to payment uses `R`
  and preserves wealth rather than creating a false loss then payment gain;
- a paid cash path uses `R+` followed by `R- / C+` without return creation;
- a payment followed later by reinvestment uses `R- / C+` and then `C- / U+`;
- a directly evidenced receivable-to-unit path uses `R- / U+` and rejects an
  unproven intermediate-cash assumption;
- a split, conversion, and share-class event preserve wealth under compatible
  before/after valuation bases and reject missing compensation, fractional,
  fee, tax, or conversion terms;
- same-day dividend, split/conversion, and NAV valuation follow the documented
  economic-time and sequence order;
- a `t0` boundary event is included only on the proven side of the baseline
  closing valuation and rejects ambiguity;
- a validated event without compatible same-date NAV records the ledger but
  emits no point until the next compatible official NAV, with no forward-fill
  or stale valuation;
- an official announcement correction, withdrawal, and supersession preserve
  historical versions and become usable only at the correcting version's
  `first_visible_datetime`;
- a QDII publication after the strategy decision cut-off cannot enter that
  decision, and each section 6 table boundary is enforced;
- an end-to-end delayed-publication and correction case has original NAV
  `economic_datetime=T0`, first publication/visibility `T1`, strategy decision
  cutoff `T2`, a correction for `T0` first visible at `T3`, and a later cutoff
  `T4`: the final `performance_economic_series` restates `T0` with the `T3`
  correction, `strategy_as_of_series(T2)` retains only the then-visible old
  version, and `strategy_as_of_series(T4)` selects the correction under its
  visibility rule; a delayed publication is likewise invisible before its
  `first_visible_datetime`, and a strategy consumer rejects a
  `performance_economic_series` or mixed series;
- an RMB-class NAV documented as FX-inclusive rejects a second FX return or
  conversion overlay;
- missing event, unknown receivable/reinvestment facts, unknown conversion
  direction, duplicate version key, unresolved conflict, and non-positive NAV
  reject input; and
- a consumer attempting to use `total_return_index` as an execution price
  rejects input.

No fixture is authorized by this revision. The list defines conditions for a
future separately authorized fixture only after the required re-review passes.

## 9. Current Decision And Only Next Step

This is a candidate proof contract, not transform approval. It approves no data
source, event source, formula, transform output, adjusted NAV, real-data
sample, or fixture. It does not release `BACKTEST_ELIGIBILITY_BLOCKED` or
`BACKTEST_CREDIBILITY_BLOCKED`, and keeps every allowed flag false.

The only next step is a third independent static review of this revised
contract. A tiny synthetic fixture is prohibited pending that review, and a
real-data fetch, event query, sample capture, backfill, transform run, coverage
claim, checker/test run, backtest, or gate re-evaluation is not authorized.

## 10. Required-Change Traceability

This table maps each of the eleven findings in
`total_return_transform_contract_static_review.md` to concrete revised contract
sections. It does not itself approve the revision.

| Static-review finding | Revised contract sections | Concrete revision requirement |
| --- | --- | --- |
| 1. Dividend receivable absent from wealth | 2, 3.1, 4.1, 8 | Defines `R`, uses `V = U * P + C + R` throughout, requires source-proven receivable recognition, and requires multi-day receivable testing. |
| 2. Cash and reinvestment journals not closed | 3.1, 3.2, 4.1, 7, 8 | Defines `R+`, `R- / C+`, both reinvestment paths, allocation/price/FX/fee/tax/fractional rejection, and path-specific fixture checks. |
| 3. Event, NAV, and baseline time model ambiguous | 2.1, 2.2, 4.1, 5, 7, 8 | Requires timezone-aware economic times/cut-offs, mandates post-event `P_t`, defines closing `t0`, requires compatible ordering, and tests a boundary event. |
| 4. Internal-event conservation and conversion terms incomplete | 2.2, 3.3, 7, 8 | Requires before/after `U * P + C + R` conservation, explicit charge reconciliation, separate investor flows, complete conversion terms, and rejection of missing fractional/cash/fee/tax facts. |
| 5. Event date without NAV unspecified | 4.1, 6, 7, 8 | Records validated state without an index point, values only at the next compatible NAV, defines interval endpoints, prohibits forward-fill/stale valuation, and requires a fixture. |
| 6. Visible time and historical revisions insufficient | 1.1, 5, 6, 7, 8 | Requires immutable versions, publication/visibility times, supersession, decision cut-off, execution availability, as-of selection, and delayed-publication fixtures. |
| 7. QDII classification lacked accept/defer/reject boundaries | 6, 7, 8 | Supplies domestic holiday, overseas holiday, valuation-lag, delayed-publication, and stale-NAV rules with index, signal, and staleness boundaries. |
| 8. Canonical keys and correction policy incomplete | 1.1, 1.2, 5, 7, 8 | Separates business and versioned keys for events and NAV, requires publisher/notice/leg/revision/visibility fields, retains superseded history, and rejects unresolved conflicts. |
| 9. Currency/FX accounting and single-count rule incomplete | 2.3, 3.1, 3.2, 4.1, 6, 7, 8 | Requires native/ledger currencies and one conversion journal, states the single FX entry point, forbids RMB-NAV overlay FX, and requires rejection coverage. |
| 10. Performance index and executable NAV conflated | 4.2, 5, 7, 8 | Restricts the index to performance measurement, requires separately proven execution rules for official unit NAV, and rejects index-as-price use. |
| 11. Future fixture set incomplete | 8 | Adds multi-day receivable, payment-then-reinvestment, correction/withdrawal/supersession, missing-NAV, same-day sequence, QDII cutoff, FX-overlay, `t0`, and index-as-execution rejection cases. |
| Second review: retrospective performance history can be mistaken for strategy-available history | 4.2, 5.1, 5.2, 5.3, 6, 7, 8 | Defines separately labelled `performance_economic_series` and `strategy_as_of_series(cutoff)` outputs; makes the former performance-only; requires each strategy decision's own visibility-constrained cutoff, version-selection evidence, and source snapshot identity; rejects unlabelled, mixed, performance-only, missing-cutoff, missing-evidence, final-cutoff-rebuilt, and early-correction inputs; and requires the `T0`/`T1`/`T2`/`T3`/`T4` delayed-publication/correction fixture. |
