# Total Return Transform Proof Contract

## Status And Scope

This is a candidate proof contract for the route "official unit NAV plus
official corporate-action events." It defines evidence and accounting conditions
that a future transform would have to prove. It is not transform approval,
source approval, adjusted NAV approval, formula approval, data collection
authority, or a gate review.

No real fund, source, event feed, formula, or adjusted NAV is approved.
BACKTEST_ELIGIBILITY_BLOCKED and BACKTEST_CREDIBILITY_BLOCKED remain active.
All allowed flags remain false:

~~~text
factor_mining_allowed=false
optimization_allowed=false
shadow_allowed=false
production_allowed=false
~~~

This contract is docs-only. It does not authorize an interface call, real-data
sample, fetch, backfill, CSV, manifest, data/** write, results/** write,
checker, test, backtest, factor mining, optimization, shadow flow, or
production flow.

## 1. Input Identity Proof

Every input is identified at fund-code and share-class level. A transform is
blocked unless each input has an official evidence bundle containing:

- legal publisher or fund-manager identity;
- exact notice, filing, statement, table, or file identity;
- applicable terms or authoritative publication basis;
- field definition, unit, currency, date convention, and version or
  publication reference; and
- coverage and publication-time evidence required by this contract.

### 1.1 Unit NAV

unit_nav may come only from an official source that proves the fund and
share-class identity, terms/publication authority, field definition, currency,
and version or publication evidence. A label such as nav, net_value, or
unit_nav without that bundle is insufficient. unit_nav, acc_nav, legacy nav,
and adjusted_nav remain distinct identities.

### 1.2 Corporate-Action Events

Dividend/distribution events, split/conversion events, and share-class events
must each have their own official source evidence. An event source must identify
the fund/share class, event type, economic dates, amount or ratio, currency,
and any entitlement, settlement, conversion, or reinvestment rule it requires.

Dividend evidence cannot stand in for split/conversion evidence, and neither can
stand in for a share-class merger, exchange, or conversion rule.

An aggregation interface, library adapter, or vendor data feed may transport
official material or cross-check a value. It cannot replace proof from the
official source, field definition, terms, or version/publication evidence.

## 2. Economic Event Model

The future transform must use a dated holdings ledger, not an inferred adjusted
series. Let U be holdings in the identified share class, C be cash in the
declared ledger currency, and P be the official positive unit_nav for that same
share class. Every event record must state its economic_date and official event
identifier.

### 2.1 Cash Dividends And Distributions

Every cash-distribution record must separately state, when applicable:

| Required field | Required meaning |
| --- | --- |
| record_date | Date and rule that determine the entitled holdings. |
| ex_date | Date on which unit NAV is ex-distribution, if defined by the fund. |
| payment_date | Date on which entitled cash is credited or made payable. |
| reinvestment_date | Date cash becomes additional fund units, only if official rules establish automatic or elected reinvestment. |
| reinvestment_price | Official price, pricing convention, currency, and fee/tax treatment used for reinvestment. |
| cash_per_entitled_unit | Positive distribution amount per entitled unit and its currency. |

Evidence must define the entitlement quantity U_entitled, for example holdings
at the official record-time cut-off rather than merely a calendar date. The
ledger records that quantity and the source rule that produced it. The ex-date
records the NAV economic transition; it does not by itself credit cash or
purchase units.

At payment, the cash movement is:

~~~text
Delta_C_payment = U_entitled * cash_per_entitled_unit
U_after_payment = U_before_payment
C_after_payment = C_before_payment + Delta_C_payment
~~~

If official rules establish reinvestment, its separate ledger movement is:

~~~text
Delta_U_reinvestment = cash_allocated_to_reinvestment / reinvestment_price
U_after_reinvestment = U_before_reinvestment + Delta_U_reinvestment
C_after_reinvestment = C_before_reinvestment - cash_allocated_to_reinvestment
~~~

The contract does not assume a distribution is reinvested on the ex-date, or at
that day's NAV. If the reinvestment date, price, allocation, currency, or
rounding rule is unknown, a reinvested-total-return transform is rejected. A
cash-ledger representation may retain officially paid cash only where currency
and timing are proven; it must not relabel that result as automatic reinvestment.

### 2.2 Splits, Conversions, And Share-Class Events

Every split or conversion record must explicitly state its ratio direction. For
this contract, new_units_per_old_unit means how many new units the holder
receives for one old unit:

~~~text
U_after = U_before * new_units_per_old_unit
C_after = C_before
~~~

Any source that instead states old units per new unit, a reduction ratio, or a
percentage must be converted only with an official definition that proves the
direction. The conversion factor must be positive. A transformation must also
identify affected old and new share classes, effective economic date, cash
consideration if any, rounding or fractional-unit rule, fees/taxes, and the
official NAV basis on each side. A share-class event is not assumed to be a
simple split.

### 2.3 Same-Day Event Order

For every date carrying more than one event, official evidence must provide an
unambiguous same_day_sequence with a positive ordinal for each event. The
ledger takes the opening position, takes any dividend-entitlement snapshot at
the official stated cut-off, and then applies each cash, split/conversion, or
share-class movement in that official ordinal order before calculating the
post-event position and wealth.

The transform may not invent a default such as "dividend before split" or
"split before dividend." If the official rule does not establish whether the
dividend entitlement uses pre- or post-conversion units, or does not establish
the order for same-day events, the event set is rejected.

### 2.4 Event-Period Holdings And Cash

The ledger must preserve before-state, source event identifier, movement, and
after-state for U and C at every event. Fund distributions, splits, conversions,
and share-class exchanges are internal wealth movements, not strategy deposits
or withdrawals. Any external investor cash flow, currency conversion, fee, tax,
rounding adjustment, or residual cash balance must have its own proven rule and
ledger entry. It must not be silently absorbed into a NAV return.

acc_nav must never be used to reconstruct, infer, or back-solve a missing
dividend, reinvestment price, conversion factor, event order, or other event.

## 3. Recomputable Wealth Ledger And Symbolic Formula

The following notation is a proof requirement for a future fixture and review.
It is a symbolic accounting model only; it does not claim that any real fund
formula, event convention, or adjusted NAV has been approved.

For one fund/share class, establish at declared baseline economic date t0:

~~~text
U_0 = initial units, with source or fixture identity
C_0 = initial cash in the declared ledger currency
P_0 = positive official unit_nav
V_0 = U_0 * P_0 + C_0
I_0 = declared positive index base, for example 100
~~~

U_0 must be positive, C_0 must be non-negative unless a separately proven
cash-liability rule applies, and V_0 and I_0 must be positive. At each
economic date t, process every validated event in official sequence to obtain
U_t_after_events and C_t_after_events. Given positive official unit_nav P_t for
the same identified share class, calculate:

~~~text
V_t = U_t_after_events * P_t + C_t_after_events
total_return_index_t = I_0 * V_t / V_0
~~~

For an adjacent-date return with no external investor cash flow:

~~~text
ledger_return_t = V_t / V_previous_economic_date - 1
~~~

Every term must be traceable to initial state, NAV input, or explicit event
ledger movement. The index is calculated from post-event units, post-event cash,
and unit_nav; it is not copied from acc_nav or an unproven provider field. A
future implementation must preserve the stepwise audit trail rather than only
the resulting index value.

## 4. Mandatory Rejection Rules

The following conditions block the fund/share class and prevent index output.
They are not candidates for silent filling, carry-forward, deduplication, or
best-effort interpretation.

| Condition | Required result |
| --- | --- |
| Missing source identity, terms, field definition, version/publication evidence, or required event field | reject |
| Missing or non-positive unit_nav, reinvestment_price, V_0, or index base | reject |
| Non-positive initial units, negative cash without a separately proven liability rule, negative cash dividend, or non-positive conversion factor | reject |
| Declared cash dividend with zero amount, unknown entitled quantity, unknown payment timing, or unknown currency | reject |
| Reinvestment claimed with unknown date, price, allocation, fee/tax, or rounding rule | reject |
| Unknown split/conversion ratio direction, old/new share-class identity, or same-day sequence | reject |
| Missing economic date, publication-time proof, currency/FX rule, or required NAV/event coverage | reject |
| Duplicate NAV row, duplicate event identifier, or duplicate canonical event key | reject |
| Conflicting official records, values, currency, dates, ratio, event order, or share-class identity | reject until independently resolved |
| acc_nav used to infer missing inputs or overwrite the ledger result | reject |

A canonical event key must include at least fund code, share class, official
event identifier, event type, and economic date. Two identical-looking rows are
still rejected as duplicates rather than silently collapsed. A conflict must be
recorded and resolved by authoritative evidence before a fixture or transform
can continue.

## 5. Economic Date And Strategy Visibility Date

Every NAV and event must carry two separately proven time concepts:

| Field | Meaning | Allowed use |
| --- | --- | --- |
| economic_date | Date represented by NAV valuation or date on which the event economically occurs. | Constructing the historical wealth/return series. |
| publication_datetime | Timestamp, timezone, and source evidence for first publication of that NAV or event. | Evidence for strategy availability. |
| visible_date | Earliest strategy decision time/date after documented publication processing and availability rules. | Signal eligibility only. |

The return series may be indexed on economic_date. A signal, order rule, or
backtest may use a NAV/event only on or after its proven visible_date. nav_date,
announcement date, download date, file modification time, and a date-only
publication field do not automatically establish visible_date. visible_date must
be independently derived from a proven publication_datetime plus an explicit
availability/calendar rule.

## 6. QDII Requirements

QDII evidence must identify currency and FX treatment for the exact share
class. For an RMB share class, official field definitions must establish whether
its unit_nav already embeds FX. When the official definition says that RMB-class
NAV includes FX, the ledger must not add a second FX return or conversion layer.
When the treatment is unknown, the fund remains blocked.

For each missing or non-current QDII observation, evidence must classify it as
one of the following, with a source rule and dates, rather than treating it as a
generic gap or filling it:

- overseas-market holiday;
- domestic-market holiday;
- valuation lag;
- delayed publication; or
- stale NAV.

The classification must describe effects on economic_date,
publication_datetime, and visible_date. QDII funds with no proven
publication_datetime remain blocked even if NAV, dividend, and conversion values
appear otherwise complete.

## 7. Completeness Proof And Coverage Status

An event interface returning no records does not prove that the fund had no
events. Each fund/share class requires either:

- an official coverage declaration from fund inception through declared sample
  cut-off that covers unit NAV, dividends/distributions, splits, conversions,
  and share-class events; or
- authoritative no-event evidence that identifies the same fund/share class,
  full period, and event category.

The future evidence packet must record separate coverage statuses for every
fund/share class and period:

| Coverage dimension | Minimum status to record |
| --- | --- |
| unit NAV | Official identity, field, currency, economic-date coverage, and publication-time coverage. |
| dividends/distributions | Official coverage or authoritative no-event proof. |
| splits/conversions | Official coverage or authoritative no-event proof. |
| share-class events | Official coverage or authoritative no-event proof. |
| currency and FX basis | Official share-class definition and any conversion evidence. |
| timing | economic_date, publication_datetime, and visible_date coverage. |

012922 and 021842 are future minimum pilot identifiers only. They may be
considered only after this contract passes static review and only in a tiny
synthetic fixture; this document adds no real samples for them. The six missing
funds 026207, 026247, 026292, 026439, 026647, and 026704 remain coverage
blockers. This round neither supplies their data nor narrows their blocking
status.

## 8. Future Toy-Fixture Acceptance Invariants

Only after static review passes may a separately authorized tiny synthetic
fixture be considered. At minimum, that fixture must prove:

- with no events, total_return_index has the same return as unit_nav;
- a cash dividend paired with a unit-NAV drop preserves ledger wealth across
  the economic transition when the official timing rule is represented;
- a split/conversion changes units without creating wealth from nothing;
- a same-day dividend and split/conversion follow the documented sequence;
- a missing event, unknown reinvestment price, or unknown conversion-ratio
  direction rejects input;
- a visible_date later than economic_date cannot be used early for a signal;
- duplicate records, conflicting records, and non-positive NAV reject input.

The fixture would test contract mechanics only. It would not approve a real
source, formula, fund, adjusted NAV, coverage claim, backtest result, or gate
change.

## 9. Current Decision And Only Next Step

This is a candidate proof contract, not transform approval. It approves no data
source, event source, formula, transform output, or adjusted NAV. It does not
release BACKTEST_ELIGIBILITY_BLOCKED or BACKTEST_CREDIBILITY_BLOCKED, and keeps
every allowed flag false.

The only next step is a static review of this contract. Only after that review
passes may a separately authorized tiny synthetic fixture be considered. A
real-data fetch, event query, sample capture, backfill, transform run, coverage
claim, checker/test run, backtest, or gate re-evaluation is not authorized by
this document.
