# Official Source Terms, Schema, And Document Content Review

## 1. Review Status And Authorization Boundary

```text
authorization_id: AA-20260711-OFFICIAL-CONTENT-REVIEW-01
scope: official_source_terms_schema_document_content_review_only
review_observation_datetime: 2026-07-11T22:05:54+08:00
review_execution_status: access_blocked_before_external_navigation
```

This was a bounded, docs-only review attempt under the stated authorization.
The required browser runtime could not initialize in the supplied restricted
environment because required sandbox metadata was absent. No external official
page, document page, PDF body, schema/help page, terms page, or data interface
was opened. No fallback network tool, download, screenshot, print, save, API,
curl, script, crawler, automated pagination, login, or technical-limit bypass
was attempted.

The result is a fail-closed access outcome, not a finding about source content.
Existing discovery metadata was used only to enumerate fixed intended targets;
it is not treated as evidence of unread document text. No R-01 through R-15
requirement is passed, closed, approved, or marked review-eligible here.

## 2. Exact Sources Visited

No official URL was visited. The browser failure happened before external
navigation. The following fixed metadata-registered targets were not visited:

| Intended source title | Official URL | Intended material | Status | Limitations |
| --- | --- | --- | --- | --- |
| 012922 fund detail | https://www.efunds.com.cn/fund/012922.shtml | official identity/detail page | access_blocked | browser unavailable before navigation |
| E Fund disclosure directory | https://www.efunds.com.cn/lm/xxpl/?innercode=006169000001000003 | terms/help/document discovery page | access_blocked | browser unavailable before navigation |
| 012922 current fund contract | https://www.efunds.com.cn/c/799/799583.shtml | official page and directly linked PDF | access_blocked | browser unavailable before navigation |
| 012922 updated prospectus | https://www.efunds.com.cn/c/804/804846.shtml | official page and directly linked PDF | access_blocked | browser unavailable before navigation |
| 012922 C RMB product summary | https://www.efunds.com.cn/c/804/804318.shtml | official page and directly linked PDF | access_blocked | browser unavailable before navigation |
| 012922 custody agreement | https://www.efunds.com.cn/c/692/692532.shtml | official page and directly linked PDF | access_blocked | browser unavailable before navigation |
| 021842 fund detail | https://www.ftsfund.com/qxjj/jjxq/021842 | official identity/detail page | access_blocked | browser unavailable before navigation |
| 021842 disclosure page 9 | https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9 | C-class amendment, initial summary, custody-agreement links | access_blocked | browser unavailable before navigation |
| 021842 disclosure page 4 | https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=4 | current C-class summary link | access_blocked | browser unavailable before navigation |
| 021842 disclosure page 1 | https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1 | current contract and prospectus links | access_blocked | browser unavailable before navigation |
| 021842 disclosure page 2 | https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=2 | 2026 QDII holiday-notice link | access_blocked | browser unavailable before navigation |
| CSRC disclosure directory | http://eid.csrc.gov.cn/fund/disclose/index.html | official terms/schema/disclosure platform | access_blocked | browser unavailable before navigation |
| 006373 CSRC parent detail | http://eid.csrc.gov.cn/fund/disclose/fund_detail.do?fundId=5717 | parent/share-class mapping page | access_blocked | browser unavailable before navigation |

Direct PDF targets listed in the two metadata files were also not opened. No
PDF URL, body text, or PDF reader failure was observed because the browser
never navigated externally.

## 3. Access And Retention Rights Matrix

Observation time for every row: `2026-07-11T22:05:54+08:00`.

| Question | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Public human browser access | no official terms page visited | not available | none | all fixed sources | not_established | browser access failed before any terms page could be read |
| Automated reading | no official terms page visited | not available | none | proposed method | not_established | public visibility may not be inferred as automation permission |
| Necessary short quotation | no official terms page visited | not available | none | proposed report method | not_established | no license/copyright text was read |
| Content processing | no official terms page visited | not available | none | proposed review method | not_established | no explicit permission observed |
| Local evidence retention | no official terms page visited | not available | none | proposed retention method | not_established | no explicit permission observed; no retention occurred |
| Redistribution restriction | no official terms page visited | not available | none | all fixed sources | not_established | no terms/copyright text was read |
| Method, version, effective date, scope | no official terms page visited | not available | none | all fixed sources | not_established | no versioned official terms were available |

## 4. Official Schema And Source-Behavior Matrix

Observation time for every row: `2026-07-11T22:05:54+08:00`.

| Required behavior | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Unit NAV identity, currency, and share class | no official schema/help page visited | not available | none | 012922 and 021842 | not_established | NAV interfaces were not called; no official dictionary read |
| Field type, unit, timezone, and null semantics | no official schema/help page visited | not available | none | NAV/event component | not_established | source schema unavailable |
| Sort, de-duplication, pagination, termination | no official schema/help page visited | not available | none | disclosure/list component | not_established | no manual/automated pagination performed |
| Error distinguished from no data | no official schema/help page visited | not available | none | any component | not_established | no official behavior documentation read |
| Revision, correction, withdrawal, replacement, archive | no official schema/help page visited | not available | none | NAV, notices, legal documents | not_established | no official semantics read |
| Historical `first_visible` or equivalent | no official archive/visibility material visited | not available | none | historical content | not_established | current observation cannot reconstruct past visibility |
| Complete coverage and authoritative no-event | no official coverage/no-event material visited | not available | none | fixed share classes/events | not_established | page counts, current state, and metadata are not proof |

## 5. 012922 Document Content Matrix

Observation time for every row: `2026-07-11T22:05:54+08:00`.

| Document | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Current fund contract | 易方达全球成长精选混合型证券投资基金（QDII）基金合同; https://www.efunds.com.cn/c/799/799583.shtml; metadata date 2026-04-30 | not read | none | parent fund by metadata title | not_established | official page/PDF not opened; no clause supports any content finding |
| Current updated prospectus | 易方达全球成长精选混合型证券投资基金（QDII）更新的招募说明书; https://www.efunds.com.cn/c/804/804846.shtml; metadata date 2026-06-26 | not read | none | parent fund by metadata title | not_established | official page/PDF not opened |
| Current C RMB product summary | 易方达全球成长精选混合型证券投资基金（QDII）（易方达全球成长精选混合（QDII）C(人民币份额)）基金产品资料概要更新; https://www.efunds.com.cn/c/804/804318.shtml; metadata date 2026-06-18 | not read | none | 012922 C RMB share class by metadata title | not_established | official page/PDF not opened |
| Custody agreement | 易方达全球成长精选混合型证券投资基金（QDII）托管协议; https://www.efunds.com.cn/c/692/692532.shtml; metadata date 2023-07-08 | not read | none | parent fund by metadata title | not_established | official page/PDF not opened |

The existing metadata establishes a current C RMB identity and a parent-fund
name only. It does not establish a parent-fund code for `012922`, which remains
`not_established` because no official body text was read in this review.

## 6. 021842/006373 Document Content Matrix

Observation time for every row: `2026-07-11T22:05:54+08:00`.

| Document | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| C-class amendment notice | 国海富兰克林基金管理有限公司关于旗下富兰克林国海全球科技互联混合型证券投资基金（QDII）增设C类基金份额并修改法律文件的公告; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9; metadata date 2024-07-19 | not read | none | 021842 and stated parent by metadata title | not_established | official listing/PDF not opened; effective terms unread |
| Initial C-class product summary | 富兰克林国海全球科技互联混合型证券投资基金（QDII）（国富全球科技互联混合（QDII）人民币C类份额）基金产品资料概要更新; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=8; metadata date 2024-07-19 | not visited | none | 021842 C RMB by metadata title | not_established | fixed metadata target unavailable before navigation |
| Current C-class product summary | same title; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=4; metadata date 2025-09-17 | not read | none | 021842 C RMB by metadata title | not_established | official listing/PDF not opened |
| Current parent-fund contract | 富兰克林国海全球科技互联混合型证券投资基金（QDII）基金合同; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1; metadata date 2026-06-26 | not read | none | 006373 parent fund by metadata title | not_established | official listing/PDF not opened |
| Current updated prospectus | 富兰克林国海全球科技互联混合型证券投资基金（QDII）更新招募说明书（2026年1号）; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1; metadata date 2026-06-30 | not read | none | 006373 parent fund by metadata title | not_established | official listing/PDF not opened |
| Custody agreement at C establishment | 富兰克林国海全球科技互联混合型证券投资基金（QDII）托管协议; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9; metadata date 2024-07-19 | not read | none | 006373 parent fund by metadata title | not_established | official listing/PDF not opened |
| 2026 QDII holiday notice | 国海富兰克林基金管理有限公司关于旗下部分基金于2026年境外主要市场节假日暂停基金交易业务的公告; https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=2; metadata date 2026-01-15 | not read | none | listed funds/year only if body confirms | not_established | official listing/PDF not opened; 021842 inclusion cannot be inferred |

Pre-existing metadata establishes `021842 -> 006373 -> 2030-1040` for
identity mapping. This review does not extend that mapping to unread
substantive terms on NAV, distribution, conversion, FX, or revision.

## 7. Historical Visibility, Revision And As-Of Findings

No official historical archive, version history, correction notice, withdrawal
policy, first-visible timestamp, or source behavior specification was read.

| Finding | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Historical `first_visible_datetime` | none visited | not available | none | all fixed objects | not_established | metadata dates, path dates, current pages, and observation time cannot establish it |
| Revision/correction/withdrawal/supersession semantics | none visited | not available | none | NAV and legal documents | not_established | no official version behavior was read |
| Historical as-of selection | none visited | not available | none | all historical records | not_established | no historical visibility basis exists |

## 8. Completeness And Authoritative No-Event Findings

No official document defining full historical coverage, authoritative empty
results, pagination completion, migration, archive boundaries, or no-event
meaning was read. No NAV, distribution, or corporate-action interface was
visited.

| Finding | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Inception-to-cutoff completeness | none visited | not available | none | 012922 and 021842 components | not_established | no coverage declaration/reconciliation read |
| Authoritative no-event semantics | none visited | not available | none | distributions, splits, conversions, revisions | not_established | current empty lists and old counts cannot prove no event |
| Pagination/termination completeness | none visited | not available | none | disclosure components | not_established | no behavior document read and no pagination performed |

## 9. QDII Currency And FX Findings

No official document body identifying native currency, RMB-share-class FX
treatment, embedded FX, conversion timing, pair/direction, or anti-double-count
rule was read.

| Finding | Source title / official URL / displayed date | Section/page/heading | Necessary short quotation | Exact applicability | Status | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| 012922 RMB-share FX route | none visited | not available | none | 012922 C RMB | not_established | cannot infer embedded FX or add a conversion |
| 021842 RMB-share FX route | none visited | not available | none | 021842 RMB C | not_established | cannot infer embedded FX or add a conversion |
| QDII valuation/trading holidays and stale NAV | none visited | not available | none | fixed QDII funds | not_established | legal documents/annual notice were not read |

## 10. Contract-Prerequisite Mapping

These are documentary-prerequisite statuses only, not R-row decisions.

| Contract prerequisite | Documentary result | Status | Limitations |
| --- | --- | --- | --- |
| R-01 source identity | existing metadata identifies some official pages and `021842 -> 006373 -> 2030-1040`; no source-body/terms/version review occurred | partial | no retained evidence, schema binding, or official content reading |
| R-02 method-specific license | no official terms read | not_established | browser block before navigation |
| R-03 schema and field parsing | no official schema read | not_established | no NAV/event component accessed |
| R-07 QDII chronology | no official timing/calendar document body read | not_established | no economic/publication/visibility order basis |
| R-08 FX | no official FX treatment read | not_established | no embedded-versus-conversion basis |
| R-09 completeness/no-event | no official coverage/no-event semantics read | not_established | no archive/completeness proof |
| R-10 revisions/as-of | no official revision/visibility semantics read | not_established | no historical as-of basis |
| R-12 deterministic event order | no official event ID, timestamp, version, or precedence rule read | not_established | no total-order inputs |

## 11. Remaining Hard Blockers

1. Browser runtime access must be restored before any permitted public-browser
   reading can occur. No alternative network route is authorized for this task.
2. Explicit official permission for the actual automation, excerpting,
   processing, retention, and redistribution methods.
3. Official, versioned NAV/event schema and behavior documentation.
4. Historical first-visible and revision/supersession semantics.
5. Official inception-to-cutoff completeness and authoritative no-event basis.
6. Official QDII currency/FX and anti-double-count treatment.
7. Fixed-document clauses for valuation, publication, holidays, distributions,
   conversions, amendments, and exact applicability.
8. Any later frozen provenance/evidence-packet work needs a new authorization.

## 12. Fail-Closed Conclusion

The authorized review attempt could not access the required browser. No
official content was visited or read, so all required terms, schema, and
document-content conclusions remain `not_established`, except pre-existing
metadata identity mapping reported as `partial` in section 10. This report is
not frozen evidence and changes neither evidence receipt nor approval, packet,
source, adjusted-NAV, backtest, or Gate status.

## 13. Preserved Formal State

```text
evidence_received: no
evidence_complete: no
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false
source_approval_status: not_approved
adjusted_nav_source_approved: false
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
```

(End of official content review report)
