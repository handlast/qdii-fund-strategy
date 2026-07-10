# Direct Adjusted NAV Route Decision

## Decision

This docs-only record fixes the direct-source route decision for the current
adjusted NAV investigation. It is not a live query, endpoint probe, fetch,
backfill, transform, validation, source approval, or gate review.

| Route | Direct adjusted NAV decision | Coverage decision |
| --- | --- | --- |
| Eastmoney through AkShare | reject as direct adjusted NAV source | not established |
| Tushare `fund_nav` | reject as sole direct total-return basis | remains blocked |
| Official NAV plus corporate-action transform | next candidate only; not approved | not established |

The project remains `BACKTEST_ELIGIBILITY_BLOCKED` and
`BACKTEST_CREDIBILITY_BLOCKED`. `adjusted_nav_complete_count=0`,
`adjusted_nav_complete_codes=[]`, `factor_mining_allowed=false`,
`optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false`.

## Scope And Evidence Boundary

This decision records the investigation conclusion and the local evidence
boundary available in this round. No interface query, probe, fetch, backfill,
test, checker, transform, or data/result write was performed for this record.
In particular, no credential value is recorded here.

The governing requirements remain:

- `docs/adjusted_nav_source_contract.md`
- `docs/akshare_adjusted_nav_evidence_packet_spec.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/evidence_gap_log.md`

`unit_nav`, `acc_nav`, accumulated NAV, cumulative NAV, and legacy `nav`
remain distinct from `adjusted_nav`. A field label, library adapter, or route
name cannot promote any one of them to adjusted NAV.

## Eastmoney / AkShare Route

### Recorded Upstream And Field Semantics

- AkShare `fund_open_fund_info_em` is upstreamed from Eastmoney
  `pingzhongdata`.
- In that upstream payload, `Data_netWorthTrend` is unit NAV.
- `Data_ACWorthTrend` is accumulated NAV, not adjusted NAV.
- The inspected route evidence for both `012922` and `021842` does not provide
  `adjusted_nav`, `publication_datetime`, or `visible_date`.
- AkShare `fund_fh_em` and `fund_cf_em` are retained only as unproven event
  candidates for a future self-built transform. They are not direct adjusted
  NAV and do not prove complete dividend, reinvestment, split, conversion,
  historical-revision, or timing treatment.
- qstock `FundMNHisNetList` is Eastmoney-sourced as well. It is not an
  independent verification source.

### Result

The Eastmoney/AkShare route is **rejected as a direct adjusted NAV source**.
Its observed NAV fields establish neither direct adjusted NAV semantics nor the
QDII availability fields required by the source contract. The retained
`fund_fh_em` and `fund_cf_em` event leads are evidence gaps for a separate
official-data transform candidate; they do not soften this direct-source
rejection.

## Tushare Route

### Official References

- [fund_nav](https://tushare.pro/document/2?doc_id=119)
- [fund_div](https://tushare.pro/document/2?doc_id=120)
- [fund_basic](https://tushare.pro/document/2?doc_id=19)
- [fund_share](https://tushare.pro/document/2?doc_id=207)
- [permission table](https://tushare.pro/document/1?doc_id=290)
- [service agreement](https://tushare.pro/document/1?doc_id=405)

### Semantic And Timing Findings

- The official `fund_nav` documentation defines `adj_nav` only as
  "复权单位净值" (adjusted unit NAV).
- The public documentation does not disclose the adjustment formula. It does
  not establish cash-distribution reinvestment, share split/conversion
  treatment, adjustment base, or historical-revision policy.
- `ann_date` and `nav_date` are dates only. They cannot establish the QDII
  `publication_datetime` or `visible_date` required to prevent lookahead.
- Therefore `adj_nav` cannot be accepted as the sole direct total-return basis
  under the current source contract, even if it is obtainable for a fund.

### Access And Coverage Boundary

- Earlier local environment evidence recorded `token_configured=true`, but the
  attempted query outcome was `permission_or_api_error`. This record does not
  retry that query and does not record, expose, or infer the token.
- Coverage for `012922.OF` and `021842.OF` is unverified.
- The other six in-scope missing codes were not queried in this investigation.
- Thus Tushare coverage remains blocked, separately from its semantic and
  timing gaps.

### Result

Tushare is **rejected as the sole direct total-return basis**. Purchasing or
upgrading Tushare permission is not recommended for this main line because
permission can address access only; it cannot close the unresolved formula,
corporate-action, historical-revision, or QDII visible-date semantics.

## Current Route Policy

- Do not spend further investigation effort scanning OpenBB, Baostock,
  yfinance, or similar libraries without a direct domestic-public-fund NAV
  route.
- The next candidate route is: official unit NAV plus official dividend events
  plus official split/conversion events plus a documented, reproducible
  total-return transform.
- That route is not approved. It is only the next candidate and must satisfy
  the source contract, packet specification, event completeness, transform
  semantics, coverage, checksum, and independent review requirements.
- QDII `visible_date` mapping remains a separate required solution. `nav_date`
  must not be substituted for `visible_date`.

## Gate And Approval Boundary

No source is approved by this record, no Gate is unlocked, and no allowed flag
changes. The direct-source rejections above leave the active evidence gaps
open: direct adjusted NAV semantics, corporate-action transform evidence, QDII
publication/visibility timing, frozen-universe coverage, checksums, and
read-only reproducibility.

This record does not create CSVs, manifests, sample files, data artifacts, or
result artifacts. It does not authorize a transform, backfill, factor mining,
optimization, shadow mode, production, or production-grade return claims.
