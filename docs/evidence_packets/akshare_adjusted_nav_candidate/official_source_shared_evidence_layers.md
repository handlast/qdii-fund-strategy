# Official-Source Shared Evidence Layers

## 1. Purpose And Governing Boundary

This document defines a scalable metadata-layer model for the two fixed pilots
under authorization `AA-20260711-OFFICIAL-DISCOVERY-01`. It is subordinate to
the approved assembly plan at commit
`6f6c24af4478809dbbf71c88c5461e0da8ffe688` and does not modify that plan.

The model separates facts that may be shared across many funds from facts that
must remain bound to one parent fund, share class, or event. It is a docs-only
metadata discovery report. It is not an evidence packet, evidence intake,
manifest, source approval, adjusted NAV approval, probe result, or Gate action.

The current discovery records are:

- [`official_source_metadata_012922.md`](official_source_metadata_012922.md)
- [`official_source_metadata_021842.md`](official_source_metadata_021842.md)

No webpage or PDF content has been downloaded or retained. No checksum exists
for a source document, and no historical NAV or corporate-action interface has
been called. Therefore every reference in this document is a metadata reference
only, not an admitted `evidence_id`.

## 2. Metadata Reference Versus Evidence Identity

During the active discovery scope, use `metadata_reference_id`, not
`evidence_id`.

| Field | Discovery-stage rule |
| --- | --- |
| `metadata_reference_id` | Stable identifier for one discovered official page or document-link record. |
| `level` | `data_source`, `fund_company`, `parent_fund`, `share_class`, or `event`. |
| `publisher` | Official publisher named by the allowed source page; unsupported identity remains `not_established`. |
| `official_url` | Exact allowed official public page URL. |
| `linked_pdf_url` | Link exposed by an allowed official page, or `none`; it is not downloaded. |
| `title` | Exact displayed page or document title. |
| `publication_date` | Displayed date, or an explicit missing/not-applicable value. It is not automatically `first_visible_datetime`. |
| `applicability_key` | Exact company, parent fund, share class, event, year, or listed-fund scope supported by the official metadata. |
| `version_identity` | Displayed publication/effective version when established; otherwise a gap. |
| `discovery_authorization_id` | `AA-20260711-OFFICIAL-DISCOVERY-01`. |
| `content_retained` | Always `false` under the current authorization. |
| `sha256` | `not_available_not_downloaded`. |
| `limitations` | Unsupported scope, missing content, rights, timing, completeness, or version facts. |

Promotion from a metadata reference to an actual packet `evidence_id` would
require a later explicit authorization, permitted retention method, frozen
content or otherwise admissible stable-reference binding, provenance, and the
approved plan's inventory fields. This document performs none of those steps.

## 3. Five Evidence-Metadata Layers

### 3.1 Data-Source Level

**Identity key**

```text
(legal_publisher, official_platform_or_dataset, source_component,
 source_or_schema_version, effective_interval)
```

This level contains facts that are reusable across every fund actually covered
by the same official source and version:

- legal publisher and official platform identity;
- exact page, directory, dataset, endpoint, or archive identity;
- source-component scope such as unit NAV, disclosure notices, timing, or
  classification;
- stated access, license, retention, attribution, and redistribution terms;
- official schema and field dictionary;
- pagination, error, no-data, revision, withdrawal, and archive semantics;
- timestamp definitions, including any official historical visibility record;
- source-wide event taxonomy and authoritative empty-result semantics; and
- source version, effective interval, and invalidation trigger.

The 中国证监会资本市场统一信息披露平台 is currently registered only as a
common official discovery entry:

`http://eid.csrc.gov.cn/fund/disclose/index.html`

The entry does not establish automated retention rights, field semantics,
historical visibility, completeness, or source approval.

### 3.2 Fund-Company Level

**Identity key**

```text
(fund_manager_legal_identity, rule_or_directory_identity,
 version_or_publication_date, explicit_applicability_scope)
```

This level may be reused by multiple funds managed by the same company only
when the official metadata or later verified content explicitly covers them:

- company identity and official disclosure directory;
- company-wide document classification and discovery paths;
- company-wide QDII valuation, publication, holiday, or stale-NAV rules;
- company-wide distribution/reinvestment or share-class-change rules;
- company-wide correction, withdrawal, and archive practices;
- company-wide RMB-class FX policy, if explicitly stated; and
- annual notices, limited to their named year and listed funds.

Current verified discovery entries include:

- 易方达基金详情和披露 directory:
  `https://www.efunds.com.cn/lm/xxpl/?innercode=006169000001000003`
- 国海富兰克林 `021842` disclosure directory:
  `https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=1`

A directory structure is not completeness proof. A company-wide notice must
not be applied to an unlisted fund, another year, or another share class by
similarity.

### 3.3 Parent-Fund Level

**Identity key**

```text
(parent_fund_legal_name, parent_fund_code_when_officially_established,
 document_or_rule_identity, version_or_publication_date)
```

This level is shared by all share classes of the same legal parent fund when
the official title or content supports that scope:

- parent-fund contract, prospectus, custody agreement, and amendments;
- parent-fund valuation, distribution, FX, disclosure, and corporate-action
  rules that are not share-class-specific;
- parent-fund inception and legal identity; and
- parent-fund-level event or amendment notices.

Verified metadata currently establishes:

| Pilot | Parent-fund metadata | Current result |
| --- | --- | --- |
| `012922` | 易方达全球成长精选混合型证券投资基金（QDII） | Parent-fund name established by official titles; parent-fund code and classification code remain `not_established`. |
| `021842` | 富兰克林国海全球科技互联混合型证券投资基金（QDII） (`006373`) | Official mapping establishes parent code `006373`, CSRC `fundId=5717`, and share classification `2030-1040` for `021842`. |

Selected official parent-fund document pages are recorded in the two pilot
metadata reports. Their PDF contents have not been read, so a title such as
"基金合同" or "招募说明书" does not prove any specific valuation, FX,
distribution, timing, or retention clause.

### 3.4 Share-Class Level

**Identity key**

```text
(parent_fund_identity, exact_share_class_code, share_class_currency,
 share_class_effective_date, official_classification_when_established)
```

This level must remain specific to one share class:

- exact code, official name, currency, class label, and effective date;
- official `share_class_code -> parent_fund_code -> classification_code`
  mapping when every link is established;
- share-class product summary and class-establishment amendment;
- class-specific fee, distribution, conversion, currency, or FX exception;
- exact source query parameter and coverage interval for the class; and
- class-specific source migration or termination.

Current official identity pages are:

- `012922`: `https://www.efunds.com.cn/fund/012922.shtml`
- `021842`: `https://www.ftsfund.com/qxjj/jjxq/021842`

The official discovery metadata records `012922` as the C RMB share class with
inception date `2022-01-11`, but does not establish its parent-fund code or
classification code. It records `021842` as the RMB C share class with
inception date `2024-07-25` and establishes its mapping through parent code
`006373` to classification `2030-1040`.

### 3.5 Event Level

**Identity key**

```text
(parent_fund_or_share_class_identity, event_kind, stable_official_event_id,
 event_version, economic_datetime, publication_datetime,
 first_visible_datetime)
```

This level is never reusable merely because two funds share a manager or a
document template. It contains the actual event-specific facts:

- share-class establishment, distribution, reinvestment, split,
  consolidation, merger, conversion, code/class change, correction,
  withdrawal, or supersession;
- exact affected fund/share classes and event status;
- economic, publication, and independently proved historical first-visible
  timestamps;
- amount, ratio direction, currency, fees, taxes, rounding, consideration,
  and settlement facts as applicable; and
- version and supersession lineage.

For `021842`, official link metadata records the `2024-07-19` C-class
establishment and legal-document amendment notice at:

`https://www.ftsfund.com/qxjj/jjxq/xxplload?fundCode=021842&page=9`

The linked PDF was not read, so event economics and effective terms remain
unverified. No specific event has been registered for `012922` under the
current metadata record. The absence of a registered event is not a no-event
finding.

## 4. Scalable Shared-Reference Principles

1. **One official object, one canonical metadata reference.** Do not register
   the same parent-fund contract separately for every share class.
2. **Reuse is claim-scoped, not name-scoped.** A reference may support only
   the exact company, parent fund, share class, event, year, component, and
   effective period established by official metadata or later verified
   content.
3. **Parent facts and share-class facts remain separate.** A parent contract
   can be shared; a C-class product summary, inception date, fee, or mapping
   cannot be silently applied to A, USD, or another class.
4. **Company rules require explicit applicability.** Same manager, similar
   title, or common webpage template is not evidence that one rule covers all
   funds.
5. **Event facts never inherit from taxonomy alone.** Shared taxonomy explains
   event categories; each actual event still needs its own versioned reference.
6. **No-event has two required layers.** A reusable authoritative taxonomy and
   empty-result semantic must be combined with an exact fund/share-class,
   component, interval, and immutable result or official archive reference.
7. **Publication date is not first visibility.** Article date, PDF path date,
   current page, discovery time, and observation time must not be copied into
   `first_visible_datetime`.
8. **Versions supersede; they do not overwrite.** New contracts, prospectuses,
   policies, or event notices receive new reference identities and explicit
   supersession links.
9. **Rights are method-specific.** Public visibility does not prove automated
   collection, local retention, redistribution, or bulk-use permission.
10. **A URL is not received evidence.** Discovery metadata remains separate
    from future frozen artifacts, checksums, packet inventory, and admission
    decisions.

## 5. Two-Pilot Minimum Metadata Acceptance Matrix

This matrix defines the minimum metadata needed before a later content-intake
or packet request can be designed. It does not decide R-01 through R-15 and
cannot set packet review eligibility.

Status vocabulary:

- `metadata_established`: the allowed official page establishes the named
  metadata fact.
- `metadata_partial`: part of the fact is official, but a required binding is
  missing or content has not been read.
- `not_established`: no admissible positive claim is currently supported.

| ID | Level | Required metadata | `012922` | `021842` | Minimum closure condition |
| --- | --- | --- | --- | --- | --- |
| M-01 | Data source | Allowed official platform and legal publisher identity | `metadata_established` for CSRC and 易方达 discovery entries only | `metadata_established` for CSRC and 国海富兰克林 discovery entries only | Exact component, version, method, and publisher/upstream binding. |
| M-02 | Data source | License, automated access, local retention, processing, and redistribution terms | `not_established` | `not_established`; CSRC copyright notice is restrictive but does not establish the required positive permissions | Explicit terms covering each proposed method; ambiguity remains a gap. |
| M-03 | Data source | Official NAV/event field dictionary, schema version, pagination, error, revision, and withdrawal semantics | `not_established` | `not_established` | Official versioned schema/manual for every inspected component. |
| M-04 | Fund company | Official disclosure directory and reusable classification paths | `metadata_established` for discovery path only | `metadata_established` for discovery path only | Applicability and version scope; no completeness inference from directory structure. |
| M-05 | Fund company | QDII valuation, calendar, publication, stale-NAV, distribution, conversion, and FX rules | `metadata_partial`; relevant document links exist but contents are unread | `metadata_partial`; relevant links, including a 2026 holiday notice, exist but contents and listed-fund scope are unread | Verified content, version, effective interval, and exact listed-fund applicability. |
| M-06 | Parent fund | Legal parent identity and reusable legal-document metadata | Parent name and current document-link metadata established; parent code not established | Parent code `006373`, `fundId=5717`, and current document-link metadata established | Exact version chain and, for `012922`, official parent code/classification mapping. |
| M-07 | Share class | Exact code, official name, currency/class label, and inception/effective date | `metadata_established` for `012922`, C RMB, `2022-01-11` | `metadata_established` for `021842`, RMB C, `2024-07-25` | Preserve official identity and do not generalize to other classes. |
| M-08 | Share class | Official share-class to parent-fund to classification mapping | `metadata_partial`; parent name only, codes not established | `metadata_established`: `021842 -> 006373 -> 2030-1040` | Every mapping edge supported by an allowed official page; no inferred code algorithm. |
| M-09 | Event | Share-class establishment event metadata | `not_established` in current discovery record | `metadata_partial`; 2024-07-19 notice link established, PDF content unread | Official event content, affected classes, effective time, version, and visibility binding. |
| M-10 | Timing | Historical `economic`, `publication`, `first_visible`, and revision identities | `not_established` | `not_established` | Tier-1 historical archive, visibility log, or pre-existing immutable snapshot regime for every applicable version. |
| M-11 | Completeness | Inception-to-common-cutoff NAV and corporate-action enumerability | `not_established` | `not_established`; observed page counts or "暂无数据" are not completeness | Common cutoff, documented full query/archive scope, migrations, pagination, and exact coverage reconciliation. |
| M-12 | No-event | Authoritative no-event taxonomy and exact interval result | `not_established` | `not_established`; current distribution listing state is insufficient | Authority taxonomy + empty semantics + exact class/component/interval immutable result or official archive reference. |
| M-13 | FX | RMB-class embedded-FX or single-conversion route | `not_established` | `not_established` | Official class/fund rule, currency route, source/version, timestamps, and anti-double-count binding. |
| M-14 | Provenance | Frozen content, checksum, retrieval record, and version binding | `not_established`; no content retained | `not_established`; no content retained | Separate authorization and complete provenance; URL metadata alone cannot close this row. |

The matrix establishes that both pilot identities and selected official
document-link metadata are discoverable. It also establishes that the
source-qualification blockers remain rights, schema/semantics, historical
first visibility, full coverage, authoritative no-event proof, FX basis, and
frozen provenance.

## 6. Automation Boundary

### 6.1 Allowed Under The Current Authorization

For the fixed codes and allowed official public pages only, an agent may:

- discover and record page title, displayed publication date, official URL,
  linked PDF URL, classification, and applicability;
- de-duplicate exact URLs and titles into canonical metadata references;
- establish a share-class/parent/classification mapping only when every edge is
  supported by an allowed official page;
- classify references into the five layers above;
- compare pilot metadata and surface missing bindings; and
- generate docs-only tables and gap reports.

### 6.2 Potentially Automatable Only After Separate Authorization

The following may be designed for a later authorization but are not permitted
now:

- download, retain, hash, parse, OCR, or version-diff official documents;
- call NAV, distribution, split/conversion, revision, or classification data
  interfaces;
- enumerate inception-to-cutoff rows or events;
- create content-addressed raw storage, packet inventory, manifest, CSV,
  normalized input, or candidate output;
- validate row positivity, duplicate keys, monotonicity, revisions, chronology,
  coverage, total event order, continuity bridges, or FX journals; and
- run a checker, test, transform, pipeline, or backtest.

### 6.3 Facts That Must Never Be Inferred

- parent-fund or classification code from adjacent codes, fund-name similarity,
  or page layout;
- cross-share-class applicability from the same parent-fund name;
- automated-access, local-retention, processing, or redistribution rights from
  public visibility;
- PDF content from its title, file name, directory date, or document category;
- historical first visibility from publication date, URL date, discovery time,
  current page content, or observation time;
- no event from an empty current list, "暂无数据", missing search result, or
  absent registered metadata;
- inception-to-cutoff completeness from page count, record count, recent
  samples, or a current archive page;
- adjusted NAV, total-return semantics, reinvestment, split treatment, FX
  inclusion, or timing from a generic field or product label; or
- source, packet, transform, adjusted NAV, backtest, or Gate approval from any
  metadata discovery result.

## 7. Preconditions For Expansion Beyond The Two Pilots

Full-fund or batch expansion must not begin until all of the following exist:

1. A source-level identity, terms, schema, version, revision, timestamp, and
   archive bundle for every component to be reused.
2. Explicit rights for the actual discovery, download, retention, processing,
   and query methods proposed at scale.
3. A canonical shared-reference registry with exact applicability and
   supersession rules, plus separately authorized frozen provenance where
   required.
4. Officially supported share-class to parent-fund to classification mappings,
   or a fail-closed per-share mapping workflow; no inferred general algorithm.
5. Fund-company rule modules with effective intervals and exact listed-fund or
   share-class applicability.
6. Parent-fund and share-class exception overlays that override shared rules
   without duplicating unchanged parent documents.
7. Event-level records or authoritative no-event proofs for each exact class,
   component, and interval.
8. Historical first-visible and revision evidence suitable for deterministic
   as-of selection; current pages and future observations cannot reconstruct
   missing history.
9. A frozen universe version, common cutoff, source-migration policy, coverage
   reconciliation design, bounded budgets, and exception queue.
10. A new explicit authorization for any broader metadata search, document
    retention, interface call, packet creation, normalization, or candidate
    output.
11. A separately approved scale-out plan or revised plan before adding funds:
    the current approved plan freezes pilots `012922` and `021842`, and any
    plan-byte or pilot-scope change invalidates the current approval and
    requires a new immutable revision, independent design review, and formal
    closeout.
12. Independent packet admission and later Gate processes remain separate even
    after scale-out design approval.

## 8. Current Authorization And Formal State

```text
authorization_id: AA-20260711-OFFICIAL-DISCOVERY-01
authorization_status: active
assembly_authorized: true
assembly_authorization_scope: official_source_metadata_discovery_only
packet_creation_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
source_approval_authorized: false
gate_unlock_authorized: false

real_source_assembly_plan_status: ASSEMBLY_PLAN_APPROVED
assembly_plan_approved: true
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

The withdrawn authorization `AA-20260711-OFFLINE-INTAKE-01` grants no current
permission. This report does not receive evidence, create a packet, authorize a
probe, approve a source, or alter any Gate or allowed flag.

## 9. Recommended Next Decision

Do not request repeated full legal-document sets for every fund. First resolve
the shared source blockers in this order:

1. access and retention rights;
2. official schema, version, revision, and empty/error semantics;
3. historical first-visible evidence;
4. authoritative inception-to-cutoff and no-event semantics; and
5. currency/FX and corporate-action economics.

If any source cannot document historical first visibility or authoritative
no-event/completeness semantics, stop that route before scaling. If those
source-level blockers can be closed, retain one versioned source/company/parent
reference and add only share-class and event deltas for each new fund. Any
later content intake, interface call, packet assembly, or universe expansion
still requires its own explicit authorization and formal review path.

(End of shared evidence-layer report)
