# Minimum Real-Source Evidence Packet Official Content Review Authorization

## 1. Authorization Record

```text
authorization_id: AA-20260711-OFFICIAL-CONTENT-REVIEW-01
status: active
scope: official_source_terms_schema_document_content_review_only
authority_basis: 本轮用户明确授权指令

content_review_authorized: true
packet_creation_authorized: false
frozen_evidence_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
source_approval_authorized: false
adjusted_nav_source_approval_authorized: false
transform_authorized: false
backtest_authorized: false
gate_unlock_authorized: false
```

This is a separate, bounded authorization for a future separately invoked
content-review task. It does not alter the prior discovery authorization or
extend its `assembly_authorized` scope. It permits no evidence-packet assembly
and no operational action.

## 2. Fixed Object Scope

| Object | Authorized review scope |
| --- | --- |
| `012922` | 易方达全球成长精选混合(QDII)人民币C |
| `021842` | 国富全球科技互联混合(QDII)人民币C |
| `006373` | Confirmed parent fund for `021842` only. |
| Parent code for `012922` | Record only where allowed official content explicitly supports it; do not infer. |

No other fund, share class, parent fund, fund company, or batch/full-fund
processing is authorized. A fact applicable to one object may not be extended
to another object without explicit official-content support for that exact
applicability.

## 3. Allowed Source Boundary

The future review may use only:

1. 中国证监会资本市场统一信息披露平台.
2. 易方达基金官方网站.
3. 国海富兰克林基金官方网站.
4. A lawful publisher page directly referenced by one of the preceding
   official pages.

Search-engine results, aggregators, mirrors, third-party data providers,
AkShare, Tushare, and local third-party libraries are not evidence sources
under this authorization. A search result may not be cited or used to expand
the source boundary.

## 4. Future Authorized Content Review

A separately invoked future task may temporarily read, through public browser
pages only, official HTML, terms, help, copyright notices, field descriptions,
and the body text of PDFs directly linked by an allowed official page. The
future task may only:

- determine whether official terms explicitly permit the proposed access,
  automated reading, excerpting, processing, and local evidence-retention
  method;
- inspect official field names, types, units, currencies, timezones, nulls,
  ordering, pagination, error/no-data behavior, revisions, withdrawals, and
  archive semantics;
- inspect explicit document statements in fund contracts, prospectuses,
  product summaries, custody agreements, and formal announcements concerning
  NAV, QDII valuation dates, publication time, holidays, distributions,
  share conversions, FX, and applicability;
- assess only the documentary prerequisites relevant to R-01 through R-03,
  R-07 through R-10, and R-12 of
  `minimum_real_source_evidence_packet_contract.md`; and
- write a docs-only review report containing necessary short quotations,
  section or page references, official URLs, displayed page dates, observation
  times, and the exact applicability scope.

The future task must classify each conclusion as `established`, `partial`, or
`not_established`. An absent, ambiguous, indirect, expired, or
method-incompatible official statement is `not_established`; it must never be
inferred, defaulted, or promoted to a positive conclusion.

## 5. Required Future Docs-Only Report

The future review may produce only a docs-only report. At minimum, it must
include:

1. an access-and-retention-rights matrix;
2. an official schema, field, pagination, error, and revision-semantics
   matrix;
3. a two-pilot document-content and applicability matrix;
4. the official basis, if any, for historical `first_visible`;
5. the official basis, if any, for completeness and authoritative no-event
   semantics;
6. QDII FX and anti-double-counting rules; and
7. per-conclusion `established` / `partial` / `not_established` status,
   remaining hard blockers, and a fail-closed conclusion.

The report may describe a clause or field but is not an evidence packet,
frozen evidence, `evidence_id`, packet admission, source approval, adjusted
NAV approval, transform approval, backtest authorization, or Gate decision.

## 6. Relationship To Contract Requirements

This authorization permits documentary review only. It does not mark any
contract row as passed, deferred, rejected, complete, or review-eligible.

| Contract requirement | Limited documentary question permitted in future review |
| --- | --- |
| R-01 source identity | Whether official content identifies publisher, component, scope, version, and official relationship. |
| R-02 license | Whether official terms explicitly permit the proposed method, including access, automation, excerpting, processing, and retention. |
| R-03 schema and field parsing | Whether official content explicitly defines required field/type/unit/currency/timezone/null/order/error semantics. |
| R-07 QDII chronology | Whether official content defines economic, publication, first-visible, observation, calendar, holiday, and stale-NAV facts needed for chronology. |
| R-08 FX | Whether official content defines native/ledger currency, embedded-FX or one-conversion route, timing, and anti-double-counting rules. |
| R-09 completeness and no-event proof | Whether official content defines coverage, pagination/archive/migration, and authoritative no-event semantics for an exact interval. |
| R-10 revisions and as-of | Whether official content defines version, correction, withdrawal, supersession, and historical as-of visibility semantics. |
| R-12 deterministic event order | Whether official content supplies time/version/event-ID facts or authoritative precedence needed to determine a total event order. |

No review finding can substitute for packet evidence required by those rows.
Historical `first_visible` cannot be inferred from publication date, PDF path,
current page state, observation time, or a future browser visit. A current
empty listing cannot establish authoritative no-event status or completeness.

## 7. Prohibited Operations

This authorization continues to prohibit all of the following:

- saving or submitting a PDF, webpage copy, screenshot, complete body text, or
  any other source file;
- creating frozen evidence, SHA-256 values, packet `evidence_id` values, or an
  original-evidence repository;
- calling NAV, distribution, corporate-action, historical-data, or other data
  interfaces;
- using an API, curl, crawler, batch downloader, or automated pagination to
  collect data;
- logging in, using credentials, bypassing a CAPTCHA, access control, or any
  technical restriction;
- creating a packet, manifest, CSV, raw, normalized, candidate, or pilot-NAV
  artifact;
- writing under `data/**` or `results/**`;
- running a transform, checker, pytest, pipeline, or backtest;
- approving a data source, adjusted NAV, transform, backtest, or any Gate; or
- modifying `execution_score`, `buy_amount`, or any allowed flag.

Public browser access does not prove permission for an automated method,
retention, processing, redistribution, or later evidence assembly. If terms do
not explicitly support the proposed method, the future report must record the
gap and stop at `not_established`.

## 8. Preserved Formal State

```text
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

This authorization record performs no online content review. It does not
receive evidence, retain source content, create packet artifacts, alter a
formal status, or authorize any later action beyond the bounded future
docs-only review stated above.

## 9. Only Next Step

Only a separately invoked task operating under
`AA-20260711-OFFICIAL-CONTENT-REVIEW-01` may perform the bounded public-browser
content review described here. It must stop after its docs-only report and may
not progress to evidence retention, packet assembly, a probe, source approval,
or any Gate action without a later explicit authorization.

(End of authorization record)
