# Personal Research Unit-NAV Return Contract

Status: `research_only=true`, `gate_unlock=false`,
`optimization_allowed=false`, `shadow_allowed=false`,
`production_allowed=false`, `status=BACKTEST_CREDIBILITY_BLOCKED`

This contract defines the personal research return that can be calculated from
observed fund unit NAVs while an approved adjusted-NAV source is unavailable.
It is a calculation and labeling contract, not a source approval or a Gate
unlock.

## 1. Primary metric

The primary personal metric is:

```text
gross_price_return = sell_unit_nav / buy_unit_nav - 1
```

For a portfolio of independently opened lots, the gross result is the
unit-NAV price movement of the lots over their observed holding windows,
combined according to the explicitly recorded cash-flow convention. It is
named `gross_price_return` and may also be described as gross unit-NAV price
return or observed unit-NAV movement.

This metric:

- does not claim investor net return;
- does not claim total return or dividend-adjusted return;
- does not include an unverified fee, tax, FX, slippage, or cash-flow claim;
- must retain the buy NAV, sell NAV, dates, and availability assumptions for
  every closed lot.

Fee differences of roughly 1--3% may be examined as a sensitivity range, but
fee evidence is secondary to this gross research metric. The sensitivity must
never be silently folded into the primary gross result.

## 2. NAV basis and field discipline

The only accepted basis for this personal path is:

```text
unit_nav_unadjusted_research_only
```

The input field must be the fund's unit NAV (`unit_nav`, or a source field
whose unit-NAV semantics are explicitly proven). The following are rejected:

- `acc_nav`, cumulative NAV, or any accumulated-NAV alias used as adjusted
  NAV;
- `adjusted_nav` or total-return NAV without an independently approved source
  contract;
- a mixture of unit, accumulated, adjusted, legacy, or otherwise unresolved
  bases in one aggregation;
- a missing or inferred field meaning, even when the numeric series looks
  complete.

The basis label is a degraded research label. It does not make the local
source credible and does not change the general return contract's prohibition
on treating unit NAV as adjusted NAV.

## 3. Observation timing and as-of rules

The research execution policy is `next_available_nav`:

1. a signal or personal instruction on date `D` cannot use a NAV first visible
   on `D` unless the source explicitly proves that it was available before the
   decision;
2. the buy and sell observations use the next available valid NAV after their
   respective signal/exit dates;
3. when `available_at` or `publication_at` exists, it is part of the as-of
   check and must be no later than the decision time;
4. when publication timing is absent, the result must retain the explicit
   `next_observation_assumption`/equivalent timing label and must not be
   presented as a point-in-time real execution;
5. missing sell observations are `data_insufficient`; they are not silently
   held forever or converted into a return.

Dates must state their semantics (`valuation_date`, `first_visible_at`, or
  another proven meaning), timezone, and currency. Unknown source identity,
  revision behavior, publication time, FX basis, or license status remains
  `UNKNOWN`; it is not filled from filename, row order, or industry convention.

## 4. Fees, XIRR, and TWR

The absence of a `FeeSchedule` does not block `gross_price_return`. It does
block or make unavailable the metrics that need investor-level cost or
cash-flow evidence:

| Metric | Without an explicit fee schedule | Required label |
| --- | --- | --- |
| `gross_price_return` | Available when NAV/date/basis checks pass | gross unit-NAV research result |
| net return | Not computable as net | `blocked_missing_fee_schedule` |
| net XIRR | Not computable as net | blocked/unavailable |
| net TWR | Not computable as net | blocked/unavailable |
| gross TWR | Only available when the cash-flow-neutral convention and lot observations are complete | otherwise unavailable |

`fee_rate=0` is not evidence that fees were zero. A zero-valued fee scenario
is allowed only as a clearly labeled hypothetical sensitivity, never as the
actual fee schedule. When a fee schedule is present, its source, effective
dates, subscription/redemption scope, minimums, and currency must be
recorded separately from the gross result.

## 5. Distribution and interpretation boundary

Unit NAV can fall after a cash distribution or other distribution event even
when an investor's distribution-inclusive wealth has not fallen by the same
amount. Therefore a unit-NAV price decline must not be described directly as
an actual investor wealth loss. The output should expose the unit-NAV basis
and any known distribution/event gap rather than repair it with `acc_nav` or
an unapproved adjustment.

## 6. Required output flags

Every result from this path must retain all of the following exact boundary
flags:

```json
{
  "return_basis": "unit_nav_unadjusted_research_only",
  "research_only": true,
  "gate_unlock": false,
  "production_allowed": false,
  "status": "BACKTEST_CREDIBILITY_BLOCKED"
}
```

The result should also record `nav_basis_used`, date/availability semantics,
currency, timezone, source identity/version, input file and sidecar hashes,
fee-schedule status, and the reason for every blocked or unavailable metric.
No result from this contract authorizes factor mining, optimization, shadow
execution, automatic trading, deployment, or production use.

## 7. Dual-track cohort boundary

The factor-to-T bridge has two explicit input lanes. The default lane remains
strict and does not inherit any permission from this personal contract:

- `strict` (default): requires the existing source identity/version, field
  semantics, currency, timezone, date semantics, and SHA-256 metadata fields
  to be complete and verified. An unresolved source is rejected.
- `--research-only`: permits a local personal-research cohort when the raw
  file SHA-256 is verified even if source identity or licensing evidence is
  still unresolved. It labels the source `source_credibility=UNVERIFIED` and
  records every missing field as `UNKNOWN`; it never fills those fields from a
  filename or convention.

Both lanes require an in-universe file with the single
`unit_nav_unadjusted_research_only` basis, accepting `unit_nav` or the
compatible legacy `nav` column only. `acc_nav`, `adjusted_nav`, and mixed
bases are rejected. The personal lane additionally requires at least five
years and 1,260 observations per fund, plus at least 50 eligible funds. A
shortfall is a blocked diagnostic, not a reason to lower the threshold.

The personal lane keeps the same frozen walk-forward policy: 252 training
days, 63 test days and step, at least eight out-of-sample windows, and one
untouched final holdout. It reports factor-T, momentum-T, hold, cash, and
exposure-matched cash/hold baselines under zero, base, and stress cost
scenarios. These comparisons are research observations only, not optimization,
shadow execution, a trading signal, or production approval.

Every manifest and result records the cohort lane, basis, timing assumption,
missing source fields, raw input-file SHA-256, canonical frame/hash values, and
the following invariant boundary flags:

```json
{
  "research_only": true,
  "gate_unlock": false,
  "optimization_allowed": false,
  "shadow_allowed": false,
  "production_allowed": false
}
```

Research artifacts are written only below `D:\tmp`. The global credibility
Gate remains `BACKTEST_CREDIBILITY_BLOCKED` in both lanes.

## 8. Replay and source-status boundary

The contract is compatible with a frozen, deterministic local replay. A replay
must use one homogeneous `unit_nav_unadjusted_research_only` cohort, preserve
the raw input and sidecar identities, and compare canonical result hashes on
repeat runs. A cohort short of the configured acceptance threshold is a
blocked diagnostic; the threshold must not be lowered to make it pass.

As of 2026-08-02, no new 50-fund cohort acceptance claim is made by this
document. The local queue still needs source identity, date/availability
semantics, currency/FX, timezone, and license review before it can support a
credible claim. The current status is therefore
`external_research_pending` / `source_review_pending`, with the global
credibility Gate unchanged.

## 9. External practice comparison

`external_research_pending`: no external URL is frozen here as an approved
reference. The planned comparison requires official manager/regulator material
for unit NAV, accumulated NAV, distributions, and publication timing, plus
point-in-time and fee-separation documentation from established open-source
backtest frameworks. Each future entry must include URL, access date, quoted
conclusion, reusable practice, and the difference from this contract. Blogs,
marketing return claims, and unverified field folklore are not source approval
evidence.

Until that research is completed and independently reviewed, this repository
relies only on the local contract and fail-closed labels above.
