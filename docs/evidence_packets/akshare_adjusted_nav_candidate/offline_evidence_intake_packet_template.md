# Offline Evidence Intake Packet Template

## 1. Purpose And Non-Approval Boundary

This file is an evidence intake template for future human-submitted offline
materials related to the AkShare / Tiantian / Eastmoney / local-library route.
It provides a uniform way to list submitted materials and record intake status.

This is evidence intake only. It is not evidence review, not source approval,
not adjusted NAV source credibility proof, not validation, not a real backtest,
and not a gate unlock.

Default status:

```text
evidence_received: no
evidence_complete: no
source_approval_review_eligible: no
source_approved: no
gate_unlock: no
```

The project remains:

```text
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```

Any future progress still requires the separate
`offline_evidence_review_checklist.md`, `source_approval_review_rubric.md`, and
an independent source approval decision record.

## 2. Intake Metadata

```text
Intake packet id:
Intake date:
Submitted by:
Received by:
Submission channel:
Evidence packet scope:
Candidate route:
Related request template:
Related checklist:
Related rubric:
Related decision record, if any:
Intake status:
```

Default intake status:

```text
Intake status: no evidence received / no approval / blocked
```

## 3. Candidate Route Identity

```text
Route name: AkShare / Tiantian / Eastmoney / local-library route
AkShare role:
Tiantian role:
Eastmoney role:
Local-library role:
Underlying source owner or publisher:
Candidate endpoint/file/table/API:
Candidate adjusted NAV field or transform:
Target fund universe:
Target date range:
Known exclusions:
Open identity questions:
```

AkShare, local libraries, adapters, wrappers, and package versions are route or
tool materials only unless the underlying source evidence is later reviewed and
approved through a separate source approval decision record.

## 4. Submitted Evidence Inventory

List every submitted material. Do not put generated CSV files, manifests,
allowlists, pilot NAV files, `data/**`, or `results/**` artifacts here unless a
future task separately authorizes them.

| Item id | Material name | Category | Format | Location/reference | Date received | Checksum, if supplied | Intake status | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TBD | TBD | TBD | TBD | TBD | TBD | TBD | not received | TBD |

## 5. Source / Provider Identity Materials

```text
Provider/source identity material received: no
Legal provider/source name:
Source owner or publisher:
Source authority for NAV-like values:
Relationship to AkShare:
Relationship to Tiantian/Eastmoney:
Submitted material references:
Missing items:
Intake notes:
```

## 6. Endpoint / File Identity Materials

```text
Endpoint/file identity material received: no
Endpoint, page, file, table, export, API route, or dataset:
Stable source URL or offline reference:
Required parameters:
Fund code convention:
Date range behavior:
Pagination/export behavior:
Submitted material references:
Missing items:
Intake notes:
```

## 7. License / Terms Materials

```text
License/terms material received: no
Terms or license reference:
Research/backtest use addressed:
Local storage addressed:
Redistribution addressed:
Attribution addressed:
Access constraints addressed:
Submitted material references:
Missing items:
Intake notes:
```

## 8. Retrieval Method Description

```text
Retrieval method description received: no
Manual export / API / vendor export / other:
Network required for retrieval:
Offline replay possible:
Side effects:
Required credentials or paid access:
Submitted material references:
Missing items:
Intake notes:
```

This section records the submitted description only. It does not authorize live
fetch, endpoint probe, backfill, or third-party import validation.

## 9. Source Version / Publication Date Materials

```text
Source version/publication material received: no
Source/API/page/package version:
Publication or export date:
Publication or export time:
Timezone:
Historical revision policy:
Submitted material references:
Missing items:
Intake notes:
```

## 10. Field Dictionary Materials

```text
Field dictionary material received: no
Original field names:
Normalized field names:
Data types:
Units and currency:
Date and timezone conventions:
Null/missing behavior:
Duplicate/revision behavior:
NAV-like field mappings:
Submitted material references:
Missing items:
Intake notes:
```

## 11. Adjusted NAV Semantics Materials

```text
Adjusted NAV semantics material received: no
Target adjusted NAV field or transform:
Evidence distinguishing from unit NAV:
Evidence distinguishing from accumulated/cumulative NAV:
Evidence distinguishing from legacy nav:
Adjustment convention:
Base or indexing rules:
Embedded fees, costs, distributions, splits, FX, or currency conversion:
Submitted material references:
Missing items:
Intake notes:
```

Intake of semantics materials does not prove adjusted NAV credibility. Review
and approval require later checklist, rubric, and decision-record steps.

## 12. Dividend / Reinvestment Materials

```text
Dividend/reinvestment material received: no
Cash distribution handling:
Reinvestment assumption:
Reinvestment price or formula:
Ex-dividend date treatment:
Record date treatment:
Payment date treatment:
Publication timing:
Retroactive adjustment behavior:
Submitted material references:
Missing items:
Intake notes:
```

## 13. Split / Share-Class Materials

```text
Split/share-class material received: no
Split treatment:
Merger/conversion treatment:
Share-class treatment:
Fund code/class mapping:
Fund-share change treatment:
Retroactive adjustment behavior:
Submitted material references:
Missing items:
Intake notes:
```

## 14. FX / Currency Materials

```text
FX/currency material received: no
Source currency:
RMB class basis:
Embedded FX status:
FX source, if transformed:
FX timestamp, if transformed:
FX reference date, if transformed:
Cross-market valuation basis:
Submitted material references:
Missing items:
Intake notes:
```

## 15. QDII Timing Materials

```text
QDII timing material received: no
valuation_date definition:
publication_datetime definition:
visible_date definition:
trade_date definition:
Execution availability:
Publication lag:
China holiday handling:
Overseas holiday handling:
Stale NAV handling:
Submitted material references:
Missing items:
Intake notes:
```

No intake entry may assume same-day visibility or execution availability. Those
questions require later review.

## 16. Frozen-Universe Coverage Materials

```text
Frozen-universe coverage material received: no
Frozen universe definition:
Covered codes:
Missing codes:
Coverage start/end by code:
NAV basis by code:
Missing-data policy:
Status for 026207:
Status for 026247:
Status for 026292:
Status for 026439:
Status for 026647:
Status for 026704:
Submitted material references:
Missing items:
Intake notes:
```

## 17. Sample Rows / Checksums Materials

```text
Sample/checksum material received: no
Sample artifact name:
Sample purpose:
Row count:
Byte size:
Checksum algorithm:
Checksum value:
Encoding:
Column order:
Storage location/reference:
Submitted material references:
Missing items:
Intake notes:
```

Samples and checksums, if later submitted, are intake materials only. Their
presence does not approve the source and does not authorize `data/**` or
`results/**` writes.

## 18. Read-Only Validation Design Materials

```text
Read-only validation design material received: no
Validation goal:
Frozen input list:
No-network guarantee:
No-write guarantee:
Planned source identity checks:
Planned schema checks:
Planned semantics checks:
Planned timing checks:
Planned coverage checks:
Planned checksum checks:
Expected output:
Explicit no-gate-impact statement:
Submitted material references:
Missing items:
Intake notes:
```

This section records a future design only. It does not run validation, checker,
pytest, pipeline, probe, fetch, backfill, or backtest actions.

## 19. Missing Evidence Log

| Missing item | Category | Required by | Blocking effect | Follow-up owner | Notes |
| --- | --- | --- | --- | --- | --- |
| Source/provider identity materials | source identity | checklist/rubric | blocks evidence completeness | TBD | no evidence received |
| Endpoint/file identity materials | endpoint identity | checklist/rubric | blocks evidence completeness | TBD | no evidence received |
| License/terms materials | license/terms | checklist/rubric | blocks source approval review | TBD | no evidence received |
| Field dictionary materials | field semantics | checklist/rubric | blocks adjusted NAV semantics review | TBD | no evidence received |
| Adjusted NAV semantics materials | adjusted NAV | checklist/rubric | blocks source approval review | TBD | no evidence received |
| QDII timing materials | timing | checklist/rubric | blocks credible backtest timing | TBD | no evidence received |
| Frozen-universe coverage materials | coverage | checklist/rubric | blocks evidence completeness | TBD | no evidence received |
| Sample rows/checksums | samples | checklist/rubric | blocks manual evidence review | TBD | no evidence received |
| Read-only validation design | validation design | checklist/rubric | blocks review planning | TBD | no evidence received |

## 20. Intake Status

Current template status:

```text
evidence_received: no
evidence_complete: no
source_approval_review_eligible: no
source_approved: no
gate_unlock: no
```

Allowed future intake statuses:

- no evidence received.
- evidence received, not completeness reviewed.
- evidence intake incomplete.
- evidence intake complete, pending offline evidence review.

This template cannot assign:

- evidence complete.
- source approval review eligible.
- source approved.
- gate unlocked.

## 21. Explicit Non-Approval Statement

This intake packet template does not collect live data.
It does not fetch data.
It does not backfill data.
It does not probe endpoints.
It does not import third-party libraries for validation.
It does not run a real backtest.
It does not run checker, pytest, or pipeline.
It does not create CSV files, manifests, allowlists, or pilot NAV files.
It does not write `data/**` or `results/**`.
It does not process `docs/backtest_result_artifact_manifest_schema.md`.
It does not approve AkShare as a source.
It does not approve local libraries as sources.
It does not approve any adjusted NAV source.
It does not prove adjusted NAV source credibility.
It does not prove real backtest credibility.
It does not unlock any gate.

Current state remains:

```text
AkShare route approved source: no
local libraries approved source: no
adjusted NAV source approved: no
real backtest credibility: still blocked
gate unlock: no
BACKTEST_ELIGIBILITY_BLOCKED
BACKTEST_CREDIBILITY_BLOCKED
```
