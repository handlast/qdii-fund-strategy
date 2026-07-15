# Official Source Terms, Schema, And Document Content Review

## 0. 2026-07-12 Resume Execution Addendum

```text
authorization_id: AA-20260711-OFFICIAL-CONTENT-REVIEW-01
scope: official_source_terms_schema_document_content_review_only
review_observation_datetime: 2026-07-12T11:05:41+08:00
review_execution_status: browser_and_bounded_pdf_skill_review_completed
pdf_review_status: official_pdf_body_read_via_bounded_in_memory_pdf_skill
```

This addendum records the separately resumed, bounded docs-only review. It
supersedes the 2026-07-11 access-blocked conclusion only for browser
reachability and the official HTML pages listed below. The historical failed
attempt remains below as an audit record.

### 0.1 Sources reached through the permitted browser boundary

| Source | URL | Observation | Applicability |
| --- | --- | --- | --- |
| E Fund `012922` detail | https://www.efunds.com.cn/fund/012922.shtml | Current page identified `012922`, C RMB, inception `2022-01-11`; displayed unit NAV, cumulative NAV, NAV date, distribution and announcement sections. | `012922` share class and parent identity |
| E Fund disclosure directory | https://www.efunds.com.cn/lm/xxpl/?innercode=006169000001000003 | Browser resolved to the generic disclosure directory and exposed legal-document categories; no fund-specific completeness semantics were established. | E Fund company-level discovery |
| E Fund article pages | https://www.efunds.com.cn/c/799/799583.shtml; https://www.efunds.com.cn/c/804/804846.shtml; https://www.efunds.com.cn/c/804/804318.shtml; https://www.efunds.com.cn/c/692/692532.shtml | Official titles and displayed dates were visible for the current contract (`2026-04-30`), updated prospectus (`2026-06-26`), C RMB summary (`2026-06-18`), and custody agreement (`2023-07-08`). | `012922` parent/share-class document metadata |
| Franklin Templeton Sealand `021842` detail | https://www.ftsfund.com/qxjj/jjxq/021842 | Current page identified `021842` RMB C, QDII, inception `2024-07-25`; displayed NAV, cumulative NAV, historical NAV, disclosure and distribution sections. | `021842` share class |
| Franklin Templeton Sealand disclosure pages | https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1; `page=2`; `page=4`; `page=9` | Pages displayed `1/9`, `2/9`, `4/9`, and `9/9`; official titles, dates, and direct PDF links were visible for the current contract/prospectus, C-class amendment, product summaries, and 2026 holiday notice. | `021842` share class and `006373` parent |
| CSRC public-fund landing page | http://eid.csrc.gov.cn/fund/disclose/index.html | Public-fund sections for NAV, announcements, subject information, XBRL announcements and XBRL classification standards were visible. | Regulator-level discovery |
| CSRC `006373` detail | http://eid.csrc.gov.cn/fund/disclose/fund_detail.do?fundId=5717 | Page displayed parent `006373`, fund name, QDII category, contract effective date, NAV field labels, and a `021842` RMB C NAV section. | `021842 -> 006373` identity mapping |
| CSRC legal declaration | https://www.csrc.gov.cn/csrc/c100227/c1362477/content.shtml | Official legal declaration dated `2008-11-28` was read. It states: `未经中国证监会许可，不得更改、销售或租赁本网站信息。` | CSRC website information only |

No source file, webpage copy, PDF bytes, screenshot, hash, evidence ID, or
packet artifact was saved. No NAV/event interface, API, crawler, automated
pagination, download, or fallback network method was used.

### 0.2 Findings established by the resumed review

- Public human-browser reachability was established at the observation time
  for the fixed E Fund, Franklin Templeton Sealand, and CSRC pages above.
- The official pages expose field labels including `单位净值`, `累计净值`,
  `估值日期`, `基金资产净值`, `备注`, `基金净值日期`, and `涨跌幅`. They do
  not establish field types, units, timezone, null semantics, revision rules,
  or an authoritative API/data dictionary.
- The `021842` disclosure directory visibly supports `page=N` navigation and
  showed nine pages at observation time. This is directory metadata only; it
  is not proof of termination, historical completeness, or no-event semantics.
- The E Fund `012922` detail page visibly states that its contract,
  prospectus, and product summary are disclosed through the CSRC fund
  disclosure site and the E Fund site. This establishes a disclosure location,
  not permission to automate, process, retain, or redistribute the content.
- The CSRC legal declaration establishes a restriction on modifying, selling,
  or renting CSRC site information without permission. It does not establish
  permission for the proposed automated reading, excerpting, processing,
  local retention, or redistribution method.
- The browser PDF plugin exposed no text layer, but the approved `pdf:pdf`
  skill successfully read the fixed official PDF URLs as bounded in-memory
  streams with `pypdf`. Parsed materials included the `012922` contract (119
  pages), `012922` prospectus, product summary and custody agreement, the
  `021842` contract (91 pages), prospectus, C-RMB product summary, C-class
  amendment notice, and 2026 overseas-holiday notice.
- No PDF was written to the repository or retained as an artifact. The report
  records only necessary short excerpts and PDF page numbers; no full body
  text, screenshot, hash, or evidence ID was created.

### 0.2a Official document clauses read

| Object / document | PDF page | Necessary short excerpt | Finding |
| --- | ---: | --- | --- |
| `012922` contract | 9 | `C类人民币基金份额的基金份额净值指以估值日C类基金份额的基金资产净值除以估值日C类基金份额余额`; C-dollar NAV is based on C-RMB NAV and the valuation FX rate. | C-RMB NAV identity and the parent-fund C-dollar conversion relationship established. |
| `012922` contract | 12 | Each class separately calculates/discloses NAV and cumulative NAV; RMB/USD classes jointly invest and share FX-conversion costs; classes may not convert unless later opened by announcement. | Share-class separation, shared investment, FX-cost sharing, and conversion restriction established. |
| `012922` contract | 16-17 | Open day requires Shanghai, Shenzhen, and main overseas markets to be simultaneously open; a non-HK-Stock-Connect day is not open. | Contract-level QDII open-day rule established; historical holiday calendar is not. |
| `012922` contract | 75 | Cash distribution or reinvestment; RMB cash distributions in RMB and USD cash distributions in USD; USD distribution is converted from the RMB amount by FX. | Distribution currency and FX relationship established; event timing/history is not. |
| `012922` contract | 78-80 | NAV and cumulative NAV are disclosed no later than the second working day after an open day through prescribed sites/media. | Publication deadline established; historical first visibility is not. |
| `012922` prospectus | 85 | Major changes require update within three working days; other information at least annually. | Document update cadence established; source-record correction/withdrawal semantics are not. |
| `021842` C-class amendment notice | 1-2, 4 | C-RMB code `021842`; C class added from `2024-07-25`; revised documents effective that date. | Share-class identity, effective date, and legal-document amendment established. |
| `021842` contract | 9, 12 | RMB and USD class NAVs use their respective valuation-date asset NAV and share count; classes separately disclose NAV/cumulative NAV and may not convert unless later enabled. | Currency-specific NAV basis and conversion rule established for `021842`/`006373`. |
| `021842` contract | 20-24 | T-day NAV is calculated within T+1 and announced within T+2; overseas exchange/FX-market closure can prevent calculation; delayed/paused redemption rules apply. | Contract-level valuation/publication timing and market-closure handling established. |
| `021842` contract | 65-68 | Valuation date is an open day or a legally required non-trading disclosure day; T valuation completes within T+1 and is disclosed within T+2. | Valuation process and timing established; machine-readable source semantics are not. |
| `021842` contract | 75 | RMB/USD distributions follow the corresponding class currency; USD distribution is converted from the RMB amount by FX. | Distribution/FX relationship established; event coverage/timing is not. |
| `021842` contract | 116 | NAV and cumulative NAV are disclosed by the second working day after each open day. | Publication deadline established; historical first visibility is not. |
| `021842` prospectus | 75, 84 | Valuation errors are corrected; specified error thresholds trigger reporting/announcement; major document changes update within three working days and other changes annually. | Error-correction and document-update rules established; historical revision/as-of semantics are not. |
| `021842` prospectus | 77 | Cash distribution or reinvestment uses the corresponding class/currency; default is cash distribution. | Distribution mechanics established. |
| `021842` holiday notice | 1-3 | `021842` is listed; 2026 overseas holidays suspend subscription/redemption/定投 and resume on the first open day after the holiday. | Dated 2026 holiday applicability established; this is not an inception-to-cutoff calendar. |

### 0.2b Remaining document and source gaps

The documents do not define an official machine-readable NAV/event schema,
field types/nulls/pagination/error responses, historical
`first_visible_datetime`, complete inception-to-cutoff coverage, authoritative
empty/no-event semantics, or a source-interface revision/withdrawal/archive
protocol. Contract publication deadlines are not historical visibility
timestamps. The FX clauses establish the economic RMB/USD relationship, but do
not alone close the later total-return transform's anti-double-counting rule.

### 0.3 Updated documentary status

| Requirement | Status | Reason |
| --- | --- | --- |
| R-01 source identity | partial | Official pages establish both share-class identities and the existing `021842 -> 006373` mapping; `012922` parent code remains unestablished. |
| R-02 method-specific license | not_established | Official content was read, but no explicit permission for the proposed automated reading, excerpting, processing, retention, or redistribution method was established; the CSRC declaration contains a restriction. |
| R-03 schema and field parsing | partial | Contract and pages establish NAV identity, currency relationships, rounding/publication concepts, and visible field labels, but not the official machine-readable field/type/unit/timezone/null/order/error schema. |
| R-07 QDII chronology | partial | Contracts establish open-day, overseas-market closure, valuation, publication, and dated holiday rules; historical first-visible and complete event chronology remain unestablished. |
| R-08 FX | partial | Both contract families establish RMB/USD class relationships, valuation FX conversion, distribution currency conversion, and shared FX-conversion costs; source field basis and anti-double-counting are not computationally closed. |
| R-09 completeness/no-event | not_established | Page counts, current listings, and visible empty/current sections are not authoritative proof. |
| R-10 revisions/as-of | partial | `021842` C-class amendment effective date, document update cadence, and valuation-error correction are established; historical source revision/withdrawal/as-of visibility semantics are not. |
| R-12 deterministic event order | partial | Contracts establish some timing/publication deadlines and the `2024-07-25` C-class effective date; they do not supply a complete event ID/version/precedence order. |

### 0.4 Resume conclusion

Browser access and bounded in-memory PDF reading are now sufficient for the
authorized documentary review. The review is still not a source-approval or
evidence-packet result. Method-specific rights, versioned schema behavior,
historical first-visible semantics, completeness/no-event proof, and
computationally closed QDII FX/anti-double-counting treatment remain hard
blockers. The fail-closed formal state is unchanged.

### 0.5 Historical browser PDF-plugin cutpoint

The official `012922` contract PDF was opened in the browser's native PDF
viewer. Standard PDF page-fragment navigation did not expose a usable text
layer, and the browser automation screenshot channel timed out on a second
page-positioning attempt. A direct internal viewer URL was rejected by the
browser safety policy. No alternate browser surface, raw CDP route, download,
network fetch, local PDF parser, or third-party conversion was used in that
browser-only attempt. This historical plugin limitation was resolved for the
documentary review by the separately user-requested `pdf:pdf` skill path.

### 0.6 Browser-native PDF observation limit (not a documentary-review failure)

The current Desktop executable reports Chromium version `150.0.7871.101`, the
installed WebView2 executable reports `150.0.4078.65`, the caller CLI reports
`codex-cli 0.143.0`, and the active browser exposes only `visibility` and
`viewport` browser capabilities. A fresh browser PDF tab reproduced an empty
DOM; its page-asset inventory contained zero observable assets, and a fresh
screenshot attempt timed out. This confirms a **browser-native PDF observation
limit only**, not an incomplete documentary review. The authorized documentary
review was completed through the separately approved `pdf:pdf` skill path
(section 0.2 and 0.5). No process kill, software installation, configuration
mutation, download, or alternate browser surface was used.

## 1. Historical 2026-07-11 Access-Blocked Attempt

Sections 1 through 13 below preserve the original access-blocked attempt for
audit history. They are superseded by section 0 for the current review result;
their `not_established` statements describe only what was known before browser
access and bounded PDF-skill reading were restored.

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

## 11. Historical Remaining Hard Blockers (2026-07-11 Access-Blocked Attempt Only)

This section is historical. It records blockers as understood on 2026-07-11
when the browser runtime could not initialize. It is **not** the current
blocker list. For current residual blockers after the resumed review, use
section 0.3 and 0.4.

1. Browser runtime access must be restored before any permitted public-browser
   reading can occur. No alternative network route is authorized for this task.
   *(Historical 2026-07-11; superseded by section 0 browser reachability and
   `pdf:pdf` documentary completion.)*
2. Explicit official permission for the actual automation, excerpting,
   processing, retention, and redistribution methods.
3. Official, versioned NAV/event schema and behavior documentation.
4. Historical first-visible and revision/supersession semantics.
5. Official inception-to-cutoff completeness and authoritative no-event basis.
6. Official QDII currency/FX and anti-double-count treatment.
7. Fixed-document clauses for valuation, publication, holidays, distributions,
   conversions, amendments, and exact applicability.
8. Any later frozen provenance/evidence-packet work needs a new authorization.

## 12. Historical Fail-Closed Conclusion

The original 2026-07-11 attempt could not access the required browser. At that
time, all required terms, schema, and document-content conclusions were
`not_established`, except pre-existing metadata identity mapping reported as
`partial` in section 10. This historical result is superseded by section 0 for
current documentary findings. Neither result is frozen evidence and neither
changes evidence receipt or approval, packet, source, adjusted-NAV, backtest,
or Gate status.

## 13. Preserved Formal State (as-of 2026-07-11 Access-Blocked Attempt)

Historical snapshot only. For current eligibility/credibility wording after
the 2026-07-12 resume, see section 0 (and packet `README.md` /
`packet_index.md`): research-only `RESEARCH_BACKTEST_ELIGIBLE` for explicitly
labeled local inputs, `eligible_for_production_backtest=false`, and
`BACKTEST_CREDIBILITY_BLOCKED`. The values below describe the 2026-07-11
as-of formal state recorded with the access-blocked attempt.

```text
as_of: 2026-07-11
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
