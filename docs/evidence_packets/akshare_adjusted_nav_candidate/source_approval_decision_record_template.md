# Source Approval Decision Record Template

## Template Purpose

This file is a template for a future source approval decision record for the
AkShare / Tiantian / Eastmoney adjusted NAV candidate route.

This file is not the current approval record. It does not record a real
decision, approve AkShare, approve local libraries, approve any adjusted NAV
source, prove real backtest credibility, run validation, run a backtest, or
unlock any gate.

Default status for this template:

- Decision: no decision.
- Source approval: no approval.
- Gate status: blocked.

## Current Non-Approval Statement

Current status remains:

- AkShare route approved source: no.
- Local libraries approved source: no.
- Adjusted NAV source approved: no.
- Real backtest credibility: still blocked.
- Gate unlock: no.
- Current state remains `BACKTEST_ELIGIBILITY_BLOCKED`.
- Current state remains `BACKTEST_CREDIBILITY_BLOCKED`.
- `adjusted_nav_complete_count=0`.
- `adjusted_nav_complete_codes=[]`.
- `factor_mining_allowed=false`.
- `optimization_allowed=false`.
- `shadow_allowed=false`.
- `production_allowed=false`.

## Decision Metadata

Complete these fields only during a separately authorized future source
approval review.

```text
Decision id:
Decision date:
Reviewer:
Reviewer role:
Review scope:
Evidence packet version or commit:
Decision record status: draft / final / superseded
Supersedes decision id, if any:
```

Default for this template:

```text
Decision id: not assigned
Decision date: not assigned
Reviewer: not assigned
Review scope: template only
Decision record status: template / no decision
```

## Source Candidate Identity

```text
Candidate route name: AkShare / Tiantian / Eastmoney adjusted NAV candidate
Legal provider/source name:
Source owner or publisher:
Source authority for NAV-like values:
AkShare role:
Tiantian/Eastmoney role:
Endpoint/file/table/export/API identity:
Source version or publication date:
Candidate field or transform name:
Intended NAV basis:
Intended fund universe:
Intended date coverage:
```

AkShare, local libraries, adapters, wrappers, and package versions are route or
tool evidence only unless the underlying source evidence is separately approved
under this decision process. Local importability, endpoint names, or wrapper
behavior must not be treated as source approval.

## Referenced Evidence Packet Files

A future completed decision record must reference the exact evidence files
reviewed. Minimum references:

- `docs/evidence_packets/akshare_adjusted_nav_candidate/README.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/source_identity.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/evidence_gap_log.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_request_template.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/offline_evidence_review_checklist.md`
- `docs/evidence_packets/akshare_adjusted_nav_candidate/source_approval_review_rubric.md`
- Future offline evidence files, if separately authorized:
- Future sample/checksum references, if separately authorized:
- Future source contract reference, if separately authorized:

## Prerequisite Checklist

All prerequisite items must be checked and supported by cited evidence before
any approval option can be selected. Any unchecked or unclear item keeps the
decision at defer, reject, or no decision.

| Prerequisite | Status | Evidence reference | Reviewer note |
| --- | --- | --- | --- |
| Evidence complete under offline checklist | unchecked | TBD | TBD |
| Source approval review rubric passed | unchecked | TBD | TBD |
| License/terms acceptable for intended use | unchecked | TBD | TBD |
| QDII valuation/publication/visible-date timing resolved | unchecked | TBD | TBD |
| Frozen-universe coverage resolved | unchecked | TBD | TBD |
| Adjusted NAV semantics proven | unchecked | TBD | TBD |
| Dividend/reinvestment treatment resolved | unchecked | TBD | TBD |
| Split/share-class/fund-share treatment resolved | unchecked | TBD | TBD |
| FX/currency basis resolved | unchecked | TBD | TBD |
| Sample rows and checksums manually reviewed | unchecked | TBD | TBD |
| Read-only reproducibility design reviewed | unchecked | TBD | TBD |

## Decision Options

Select exactly one option in a future decision record. This template selects no
option.

```text
Selected option: no decision
```

Future options:

- Defer decision: evidence is incomplete, ambiguous, or not reviewable.
- Reject candidate source: evidence fails mandatory source approval criteria.
- Approve candidate source: evidence satisfies every prerequisite and the
  reviewer explicitly approves the candidate source within the stated scope.

Approval, if ever selected, is limited to the source scope stated in this
record. It would not automatically run any backtest, create data artifacts,
update allowlists, update manifests, update project memory, or unlock any gate.

## Mandatory Rejection Reasons

A future reviewer must reject or defer the candidate if any item below applies:

- Source owner, provider, publisher, or authority is missing or inferred only
  from library names, endpoint names, screenshots, or interface labels.
- Endpoint, file, table, export, API route, or dataset identity is missing,
  unstable, or not tied to the reviewed evidence.
- License or terms are missing, prohibit the intended use, or leave research
  use, local storage, attribution, access constraints, or redistribution
  materially unclear.
- Field dictionary is incomplete or cannot define every NAV-like field.
- Adjusted NAV semantics are inferred from a field name only.
- `acc_nav`, accumulated NAV, cumulative NAV, unit NAV, or legacy `nav` is
  renamed, inferred, or promoted into `adjusted_nav`.
- Dividend, reinvestment, split, share-class, FX, currency, publication lag, or
  stale NAV treatment is missing or inconsistent.
- `valuation_date`, `publication_datetime`, or `visible_date` is missing,
  ambiguous, or treated as same-day availability without proof.
- Frozen-universe coverage is partial, unlabeled, checksum-free, or missing
  required in-scope QDII codes.
- Sample rows are mutable, checksum-free, not traceable to the source, or not
  manually reviewable.
- Reproducibility depends on live fetch, endpoint probing, backfill, data
  mutation, `data/**` writes, `results/**` writes, real backtests, checker
  runs, pytest, pipeline runs, market/news/LLM flows, factor mining,
  optimization, shadow, or production flows.
- AkShare adapter availability, local library importability, package version,
  or wrapper behavior is used as a substitute for source approval evidence.
- The decision attempts to unlock gates or approve a source without complete
  cited evidence.

## Approval Evidence References Required

If a future reviewer selects "approve candidate source", the decision record
must cite exact evidence for every item below:

```text
Provider/source identity evidence:
Endpoint/file identity evidence:
License/terms evidence:
Field dictionary evidence:
Adjusted NAV semantics evidence:
Dividend/reinvestment evidence:
Split/share-class evidence:
FX/currency basis evidence:
QDII timing evidence:
Frozen-universe coverage evidence:
Sample/checksum evidence:
Read-only reproducibility design evidence:
Known limitations:
Approved scope:
Excluded scope:
```

No approval may rely only on AkShare route availability, local library
availability, package version, wrapper behavior, screenshots, allowlist policy,
`acc_nav`, cumulative NAV, unit NAV, or legacy `nav`.

## Gate And Backtest Boundary

Even if a future source approval decision approves a candidate source, that
approval would not automatically:

- run a backtest.
- prove real backtest credibility.
- write `data/**` or `results/**`.
- create CSV files, manifests, allowlists, or pilot NAV files.
- update `docs/project_memory.md`.
- process `docs/backtest_result_artifact_manifest_schema.md`.
- unlock the eligibility gate or credibility gate.
- permit factor mining, optimization, shadow mode, or production.

Any future gate re-evaluation must be separately authorized after source
approval, and must remain separate from this source decision record.

## Follow-Up Actions If Approved

If a future decision record approves the candidate source, the next actions
must still be separate and explicitly authorized:

- Separate gate review.
- Separate project memory update.
- Separate decision on whether any data artifact may be created.
- Separate decision on whether any checker, validation, or pipeline may run.
- Separate decision on whether any backtest may run.
- Still no automatic data action.
- Still no automatic backtest action.
- Still no automatic gate unlock.

## Reviewer Signoff

```text
Reviewer name:
Reviewer role:
Decision selected:
Decision rationale:
Rejected or deferred reasons, if any:
Approved scope, if any:
Known limitations:
Gate impact: none unless separately authorized
Backtest impact: none unless separately authorized
Signoff date:
Signature or approval marker:
```

## Required Closing Statement

Every future completed decision record based on this template must include the
current final state after the decision. For this template, the state is:

```text
This file is a template only.
No source approval decision has been made.
AkShare route approved source: no.
Local libraries approved source: no.
Adjusted NAV source approved: no.
Real backtest credibility: still blocked.
Gate unlock: no.
The project remains BACKTEST_ELIGIBILITY_BLOCKED.
The project remains BACKTEST_CREDIBILITY_BLOCKED.
```
