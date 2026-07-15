# Evidence Gap Log

The controlling specification is
`docs/akshare_adjusted_nav_evidence_packet_spec.md`.

The current direct-route decision is
`direct_adjusted_nav_route_decision.md`. A `rejected` route is not a closed
gap: it records that the route cannot provide the stated basis, while the
evidence required for another route remains open. `partially identified` is
also not proven or approved.

| Gap | Status | Blocking reason |
| --- | --- | --- |
| Eastmoney/AkShare direct adjusted NAV route | rejected | `fund_open_fund_info_em` is Eastmoney `pingzhongdata`; `Data_netWorthTrend` is unit NAV and `Data_ACWorthTrend` is accumulated NAV, not adjusted NAV. For `012922` and `021842`, the route has no observed `adjusted_nav`, `publication_datetime`, or `visible_date`. |
| Tushare sole direct total-return route | rejected | Official `fund_nav` defines `adj_nav` only as "复权单位净值". Its public documentation does not prove the formula, cash-distribution reinvestment, split/conversion treatment, adjustment base, historical revisions, or QDII visibility timing. |
| Tushare current coverage | blocked | Local evidence records `token_configured=true` with `permission_or_api_error`; no token is recorded here. `012922.OF` and `021842.OF` coverage are unverified, and the other six in-scope missing codes were not queried. |
| Provider/source identity not proven | partially identified | Eastmoney `pingzhongdata` is identified as the observed AkShare upstream, and qstock `FundMNHisNetList` is Eastmoney-sourced, but no approved provider identity bundle exists for a qualified adjusted NAV or official transform source. |
| Endpoint/file identity not proven | partially identified | The observed AkShare route and field names are recorded, but an auditable source-file/endpoint identity, version, publication basis, and retained evidence package are absent. |
| R-02 method-specific license and retention rights | not_established | The 2026-07-12 bounded review checked the CSRC legal declaration and the public E Fund / Franklin Templeton Sealand home pages. CSRC reserves site-information copyright and requires permission for modification, sale, or rental; the reviewed pages do not explicitly permit the proposed automated reading, processing, local retention, or redistribution method. Public visibility and copyright notices do not establish the required method-specific rights. |
| Field dictionary not provided | partial | `Data_netWorthTrend`, `Data_ACWorthTrend`, and Tushare `adj_nav` labels are recorded, but no qualified full field dictionary exists for a direct adjusted NAV source or reproducible transform inputs. |
| Adjusted_nav semantics not proven | open | The direct Eastmoney/AkShare route is rejected and Tushare is rejected as a sole basis; neither proves qualified adjusted NAV semantics. |
| Dividend/reinvestment treatment not proven | open | AkShare `fund_fh_em` is only a future event candidate. Tushare public documentation does not prove the required cash-distribution reinvestment rule. |
| Split/share-class treatment not proven | open | AkShare `fund_cf_em` is only a future event candidate. No complete split/conversion/share-class treatment is evidenced. |
| FX/currency basis not proven | partial / not computationally closed | Official contract language establishes RMB/USD class relationships and FX conversion concepts, but source field basis and anti-double-counting are not computationally closed; no production FX basis is approved. |
| QDII valuation/publication/visible-date timing not proven | open | Eastmoney/AkShare evidence for `012922` and `021842` has no observed `publication_datetime` or `visible_date`; Tushare `ann_date` and `nav_date` are dates only and cannot replace them. |
| Frozen-universe coverage not proven | blocked | No complete coverage evidence exists. Tushare coverage for `012922.OF` and `021842.OF` is unverified; the other six in-scope missing codes were not queried. |
| Sample checksum not available | missing | No sample artifact or checksum is included. |
| Read-only validation command not designed/run | missing | No read-only validation command exists or has been run. |
| No adjusted_nav_source_contract approval | not approved | No source contract approval is recorded. |
| Gate remains blocked | blocked | Research-only eligibility may be `RESEARCH_BACKTEST_ELIGIBLE` for explicitly labeled local inputs only; `eligible_for_production_backtest=false`; credibility gate remains `BACKTEST_CREDIBILITY_BLOCKED`. |

Until these gaps are closed, no candidate route may enter a credible or
production backtest, optimization, shadow, production, or gate unlock. A
bounded internal research-only calculation may use explicitly labeled local
inputs, but it cannot clear any source or credibility blocker. The next route,
official unit NAV plus official dividend and split/conversion events plus a
documented reproducible total-return transform, remains a candidate only and
is not approved.
