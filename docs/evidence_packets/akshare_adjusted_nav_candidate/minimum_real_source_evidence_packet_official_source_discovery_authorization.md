# Minimum Real-Source Evidence Packet Official Source Discovery Authorization

## 1. Authorization Record

```text
authorization_id: AA-20260711-OFFICIAL-DISCOVERY-01
status: active
authority_basis: 本轮用户明确授权指令
approved_plan_commit: 6f6c24af4478809dbbf71c88c5461e0da8ffe688
approved_plan_blob: e6844901dcd9100459a2daf2861e76ca2d7c2840
scope: official_source_metadata_discovery_only

assembly_authorized: true
packet_creation_authorized: false
normalization_authorized: false
candidate_output_authorized: false
probe_authorized: false
source_approval_authorized: false
gate_unlock_authorized: false
```

`assembly_authorized=true` applies only to this metadata-discovery scope. It
does not authorize assembly of an evidence packet or any downstream operation.

## 2. Fixed Pilot Scope

| Share class | Official fund name | Parent fund code |
| --- | --- | --- |
| `012922` | 易方达全球成长精选混合(QDII)人民币C | Record only when established by an allowed official source; do not infer. |
| `021842` | 国富全球科技互联混合(QDII)人民币C | `006373` |

The discovery task may query `012922`, `021842`, and their parent-fund codes.
No other pilot or bulk all-fund expansion is authorized.

## 3. Allowed Source Boundary

Only the following public sources may be read:

1. 中国证监会资本市场统一信息披露平台.
2. 易方达基金官方网站.
3. 国海富兰克林基金官方网站.
4. Legal-publisher pages directly referenced by one of the three preceding
   official sources.

No search result, aggregator, mirror, third-party data provider, API, local
library, or page merely asserting an official relationship is within scope.

## 4. Allowed Metadata Discovery

A future separately invoked agent task may read public HTML pages in the
allowed source boundary and only:

- search by `012922`, `021842`, and their parent-fund codes;
- record page title, publication date, official URL, linked PDF URL,
  classification, and applicability scope;
- create the documented mapping `share_class_code -> parent_fund_code ->
  classification_code` only where official-page evidence supports every link;
- distinguish and report data-source-level, fund-company-level,
  parent-fund-level, share-class-level, and event-level evidence;
- record the stated license, retention right, `first_visible` evidence,
  authoritative no-event semantics, and each completeness gap; and
- produce a docs-only official-source metadata directory and shared
  evidence-layer report for the two fixed pilots.

An absent, ambiguous, or unsupported field must be recorded as a gap. It must
not be inferred, defaulted, or promoted to a positive finding.

## 5. Prohibited Operations

This authorization does not permit:

- downloading or retaining a PDF, webpage copy, page snapshot, or other source
  content; PDF URLs may be recorded only as links exposed by allowed public
  pages;
- calling historical NAV, corporate-action, or other data interfaces;
- bulk scraping or full-fund collection;
- writing under `data/**` or `results/**`;
- creating a packet, manifest, CSV, raw, normalized, or candidate artifact;
- running a transform, checker, pipeline, test, or backtest;
- inferring missing license, retention right, `first_visible`, authoritative
  no-event semantics, or completeness;
- approving a data source, adjusted NAV source, transform, backtest, or
  unlocking any Gate; or
- changing `execution_score`, `buy_amount`, any Gate, or any allowed flag.

## 6. Preserved Formal State

```text
real_source_assembly_plan_status: ASSEMBLY_PLAN_APPROVED
assembly_plan_approved: true
assembly_authorized: true
assembly_authorization_scope: official_source_metadata_discovery_only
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

## 7. Only Next Step

Under `AA-20260711-OFFICIAL-DISCOVERY-01`, an agent may automatically build
the two-pilot official-source metadata directory and shared evidence-layer
report. It must not download materials or collect NAV.

(End of authorization record)
