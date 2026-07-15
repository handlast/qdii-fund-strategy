# AkShare Adjusted NAV Candidate Evidence Packet Index

## 1. Purpose

This document indexes the AkShare adjusted NAV candidate evidence packet. It
lists the existing packet files, their purpose, their known commit provenance,
and their current status as skeleton, template, checklist, rubric, intake, or
review-planning documentation.

This index is docs-only. It is not evidence intake, not evidence review, not
source approval, not adjusted NAV source credibility proof, not validation, not
a real backtest, and not a gate unlock.

## 2. Packet File Inventory

| File | Purpose | Current role | Current approval impact |
| --- | --- | --- | --- |
| `README.md` | Packet overview and local evidence packet skeleton entry point. | skeleton docs | none |
| `source_identity.md` | Candidate route/source identity placeholder and known identity gaps. | skeleton docs | none |
| `evidence_gap_log.md` | Gap log for missing source, semantics, timing, coverage, checksum, and approval evidence. | gap log | none |
| `route_feasibility_review.md` | Docs-only route feasibility review for AkShare / Tiantian / Eastmoney / local-library route boundaries. | feasibility review | none |
| `local_library_cross_route_evidence_matrix.md` | Local-library / route / tooling / transport / adapter evidence matrix covering AkShare, Tiantian, Eastmoney, local libraries, adapters, transport, pandas, and multiple-library consistency. It records that pandas is a processing/tooling layer, not an adjusted NAV source, and that multi-library consistency can only support consistency review, not source approval. | evidence-boundary matrix | none |
| `direct_adjusted_nav_route_decision.md` | Direct-source route decision for Eastmoney/AkShare and Tushare, plus the next candidate transform route. | decision record; rejects the named direct routes | none |
| `total_return_transform_proof_contract.md` | Revised static proof contract for the candidate official unit NAV plus official corporate-action event route. It defines versioned input identity, units/cash/receivable wealth accounting, event timing, QDII, FX, rejection, future toy-fixture invariants, and the separation of retrospective performance-economic output from strategy as-of output. | revised candidate proof contract; current static-review stage complete; not transform approval | none |
| `total_return_transform_contract_static_review.md` | Independent static review of the total-return transform proof contract. It records required changes for dividend receivables, event accounting, timing, versioning, FX, and fixture coverage. | review result: `PASS_WITH_REQUIRED_CHANGES`; contract revision and re-review required | none |
| `total_return_transform_contract_second_static_review.md` | Second independent static review of the revised proof contract. It rechecks all eleven first-review changes and the required consistency boundaries. | review result: `PASS_WITH_REQUIRED_CHANGES`; all eleven first-review changes closed, but it required the now-recorded no-look-ahead series/consumer separation revision and a third independent static review; toy fixture prohibited | none |
| `total_return_transform_contract_third_static_review.md` | Third independent static review of the series-separation revision. It verifies the performance-only/as-of consumer boundary, version visibility rules, T0-T4 future fixture invariant, and prior accounting/timing controls. | review result: `PASS`; current static-review stage complete; a tiny synthetic fixture requires separate authorization | none |
| `offline_evidence_request_template.md` | Template for requesting future offline evidence categories. | request template | none |
| `offline_evidence_review_checklist.md` | Checklist for future human completeness review of submitted offline evidence. | checklist | none |
| `source_approval_review_rubric.md` | Rubric for a future source approval review after evidence completeness. | rubric | none |
| `source_approval_decision_record_template.md` | Template for a future independent source approval decision record. | decision-record template | none |
| `offline_evidence_intake_packet_template.md` | Template for future intake inventory and receipt status of human-submitted offline evidence. | intake template | none |
| `total_return_transform_toy_code_review.md` | First independent code review of the separately authorized synthetic total-return fixture. | review result: `PASS_WITH_REQUIRED_CHANGES`; superseded as the current fixture review by the second review | none |
| `total_return_transform_toy_second_code_review.md` | Second independent code review of hardened synthetic fixture commit `b40321b`. | review result: `PASS_WITH_REQUIRED_CHANGES`; seven required changes remain; no real-data evidence work | none |
| `total_return_transform_toy_third_code_review.md` | Third independent convergence review of synthetic fixture commit `abc69e4`. | review result: `PASS_WITH_REQUIRED_CHANGES`; one QDII no-valuation chronology required change remains; no real-data evidence work | none |
| `total_return_transform_toy_final_code_review.md` | Final independent code review of synthetic fixture commit `be4a9e8`. | review result: `PASS`; completes only the synthetic contract-mechanics stage; no real-data evidence work, source approval, transform approval, adjusted NAV approval, backtest, or Gate unlock | none |
| `minimum_real_source_evidence_packet_contract.md` | Pre-probe admission contract for official unit NAV, official distributions, splits/conversions, revisions, QDII publication/visibility timing, FX, and inception-to-cutoff completeness. | Fourth independent review of fixed baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`: `PASS`; N-01 and F-01 through F-07 `CLOSED`; 0 new required findings; formal contract status `REAL_SOURCE_CONTRACT_APPROVED`; `REAL_SOURCE_PACKET_NOT_SUBMITTED`; probe false | contract design fourth independent review passed and formal status closed as approved; no packet, probe, source, transform, adjusted NAV, backtest, or Gate approval |
| `minimum_real_source_evidence_packet_contract_independent_review.md` | Independent static review of the minimum real-source contract at `4bcb6179ef2b2a797940f6574004db5e96e3ee6e`. | `PASS_WITH_REQUIRED_CHANGES`; seven required changes: data quality, artifact provenance/persistence, acceptance matrix, event ordering, split/conversion continuity, state transitions, and FX fail-closure; read-only probe remains ineligible | none; Gate remains blocked |
| `minimum_real_source_evidence_packet_contract_second_independent_review.md` | Second independent static review of revised contract baseline `b8757749dcd275b13e06ebd435fc0c74687c5956`. | `PASS_WITH_REQUIRED_CHANGES`; F-01/F-02/F-04/F-06/F-07 `CLOSED`; F-03/F-05: 修订候选等待第三轮独立复审; 0 new required findings; real packet not submitted; probe eligibility remains false | only next step: new independent Sol third-round review; all allowed flags remain false and Gate remains blocked |
| `minimum_real_source_evidence_packet_contract_third_independent_review.md` | Third independent static review of fixed baseline `2e29c62127d70bf873ed0deacdcc776e92d4dcba`. | `PASS_WITH_REQUIRED_CHANGES`; F-01/F-02/F-03/F-04/F-06/F-07 `CLOSED`; F-05 `PARTIALLY_CLOSED`; N-01 has a minimal revision candidate; `REAL_SOURCE_PACKET_NOT_SUBMITTED`; probe eligibility false | only next step: new independent Sol fourth-round review; all allowed flags false; both backtest states and Gate blocked |
| `minimum_real_source_evidence_packet_contract_fourth_independent_review.md` | Fourth independent static review of fixed baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`. | `PASS`; N-01 and F-01 through F-07 `CLOSED`; 0 new required findings; formal contract status closed as `REAL_SOURCE_CONTRACT_APPROVED`; `REAL_SOURCE_PACKET_NOT_SUBMITTED`; `read_only_evidence_probe_eligible=false` | contract design fourth independent review passed and formal status closed; no probe, packet, source, transform, adjusted NAV, backtest, or Gate approval |
| `minimum_real_source_evidence_packet_assembly_plan.md` | Docs-only exhaustive assembly plan for a future real-source evidence packet under the approved contract. It expands R-01 through R-15 one requirement at a time with input evidence, authority, frozen products, checksum/provenance, pass/reject/defer, actors, invalidation, re-review, scenario catalogs, artifact inventory, field dictionaries, state machines, promotion controls, and self-adversarial bypass closure. | Fixed revision `6f6c24af4478809dbbf71c88c5461e0da8ffe688`; second independent Sol review `b117b176e250b952aee0add4e97f2ba72ba8cc8c`: `PASS`; F-01..F-07 `CLOSED`; 0 new required findings; formal status `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true` | assembly method approved; active authorization is separately recorded and limited to `official_source_metadata_discovery_only`; no evidence received, packet, probe, source, transform, adjusted NAV, backtest, or Gate approval |
| `minimum_real_source_evidence_packet_assembly_plan_independent_review.md` | Independent Sol design review of fixed assembly-plan commit `1cc0617e8c1d0cbe83fe151378b4ca98171427c4`. | `PASS_WITH_REQUIRED_CHANGES`; 7 required findings OPEN at that historical baseline (F-01 High PASS_WITH mapping; F-02 High first-visibility strategy-only softening; F-03 High defer post-deadline fallback; F-04 Medium NAV monotonicity; F-05 Medium share-bridge symbols; F-06 Medium epsilon construction; F-07 Medium hard_rejected intake mapping); 3 advisory; historical record only | historical design review of `1cc0617`; superseded for current plan status by second re-review of `6f6c24a` |
| `minimum_real_source_evidence_packet_assembly_plan_second_independent_review.md` | Second independent Sol design re-review of fixed assembly-plan commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688`. | `PASS`; F-01..F-07 `CLOSED`; 0 new required findings; landing `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; `assembly_plan_approved=false`; packet not submitted; probe false | design re-review only; does not set `ASSEMBLY_PLAN_APPROVED`, assembly authorization, probe eligibility, or Gate/allowed flags |
| `minimum_real_source_evidence_packet_assembly_plan_formal_closeout.md` | Independent formal closeout binding the exact fixed plan, second-review PASS, contract baseline and approval, and review-memory commit. | transition `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED` -> `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true`; `assembly_authorized=false`; packet not submitted; probe false | approves assembly method only; real evidence assembly still requires a separate explicit bounded authorization; Gate and all allowed flags remain blocked/false |
| `minimum_real_source_evidence_packet_assembly_authorization.md` | Historical human-owner authorization record `AA-20260711-OFFLINE-INTAKE-01`. | withdrawn; superseded by the recorded official-source discovery authorization | grants no current permission |
| `minimum_real_source_evidence_packet_assembly_authorization_withdrawal.md` | Formal withdrawal record for `AA-20260711-OFFLINE-INTAKE-01`. | `status: withdrawn`; no evidence received or read; no packet created | preserves `ASSEMBLY_PLAN_APPROVED` and `assembly_plan_approved=true`; no operational approval |
| `minimum_real_source_evidence_packet_official_source_discovery_authorization.md` | Human-owner authorization record `AA-20260711-OFFICIAL-DISCOVERY-01`. | active; `assembly_authorized=true` only for `official_source_metadata_discovery_only`; fixed pilots `012922`, `021842`, and parent `006373` for `021842`; no evidence received | permits only docs-only official-source metadata discovery and evidence-layer reporting; packet, artifact, NAV, source approval, backtest, and Gate actions remain unauthorized |
| `minimum_real_source_evidence_packet_official_content_review_authorization.md` | Human-owner authorization record `AA-20260711-OFFICIAL-CONTENT-REVIEW-01`. | active; scope `official_source_terms_schema_document_content_review_only`; fixed pilots `012922`, `021842`, and confirmed `021842` parent `006373`; `012922` parent code remains official-content-only | permits a separately invoked public-browser, temporary official-content review and a docs-only report only; no source-content retention, data interface, packet, source approval, backtest, or Gate action |
| `official_source_terms_schema_document_content_review.md` | Bounded terms/schema/document-content review under `AA-20260711-OFFICIAL-CONTENT-REVIEW-01`. | Resumed browser review and bounded in-memory PDF review completed; current documentary status is R-01/R-03/R-07/R-08/R-10/R-12 `partial`, R-02/R-09 `not_established` | docs-only report; no source content retained, evidence received, packet created, source approved, or Gate changed |
| `official_source_metadata_012922.md` | Official-page metadata directory for pilot share class `012922`. | Records verified E Fund and CSRC page titles, displayed dates, official URLs, linked PDF URLs, applicability levels, and gaps; parent-fund code/classification remain `not_established` | metadata discovery only; no content retained, evidence received, source approval, packet, or Gate impact |
| `official_source_metadata_021842.md` | Official-page metadata directory for pilot share class `021842`. | Records the official `021842 -> 006373 -> fundId 5717 -> classification 2030-1040` mapping, selected official link metadata, evidence layers, and gaps | metadata discovery only; observed directory counts are not completeness or NAV evidence; no source approval, packet, or Gate impact |
| `official_source_shared_evidence_layers.md` | Scalable shared-reference model and two-pilot minimum metadata matrix. | Separates data-source, fund-company, parent-fund, share-class, and event metadata; defines reusable versus fund-specific facts and fail-closed scale-out prerequisites | docs-only discovery result; metadata references are not `evidence_id`; no download, intake, packet, source approval, or Gate impact |
| `official_source_agent_discovery_workflow.md` | Repeatable workflow distilled from the three-agent two-pilot discovery. | Defines bounded inputs, two parallel fund agents, one shared-governance agent, output schema, reuse/deduplication, cross-checks, stop conditions, and later script transition rules | process documentation only; does not authorize browsing, downloading, interfaces, packet creation, source approval, or Gate action |

No file in this packet currently approves AkShare, local libraries, or any
adjusted NAV source. No file in this packet currently unlocks any gate.

### Minimum Real-Source Contract Required-Change Register

The fourth independent Sol review of fixed baseline
`e2e11a126210d84d47ffd8efd72955e9b68a9167` records `PASS`. N-01 and F-01
through F-07 are `CLOSED`; there are 0 new required findings. Formal contract
status is now `REAL_SOURCE_CONTRACT_APPROVED`. This approves only the contract
design. It neither authorizes nor executes a probe, and it does not submit or
approve a real evidence packet.

| Finding | Severity | Category | Revised contract section(s) | Finding status |
| --- | --- | --- | --- | --- |
| N-01 | High | holder fee sign and continuity-equation side | 8.1, 14 R-06, 16 | CLOSED |
| F-01 | High | row-level data quality and full coverage | 6.1, 12, 16 | CLOSED |
| F-02 | High | frozen artifacts, provenance, and persistence boundary | 4.1, 13, 14 R-11/R-13, 16 | CLOSED |
| F-03 | High | normative requirement acceptance matrix | 14 | CLOSED |
| F-04 | High | same-instant cross-event total order | 7, 9.1, 14 R-12, 16 | CLOSED |
| F-05 | High | split/conversion unit-NAV continuity bridge | 8.1, 14 R-06, 16 | CLOSED |
| F-06 | Medium | state transitions, decision records, and revalidation | 15.1 | CLOSED |
| F-07 | Medium | FX fail-closed rejection/defer rules | 11.1, 14 R-08, 16 | CLOSED |

N-01 and all seven original findings are `CLOSED`; new required findings are
0. The real evidence packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`; probe
eligibility remains false and no probe has been authorized or executed.
`factor_mining_allowed`, `optimization_allowed`, `shadow_allowed`, and
`production_allowed` remain false. The Gate remains blocked.

### Synthetic Fixture Status

The separately authorized `tests/test_total_return_transform_toy.py` fixture
has tested synthetic ledger, conservation, visibility, FX, and consumer-boundary
mechanics. Earlier reviews returned `PASS_WITH_REQUIRED_CHANGES`; the third
review left one QDII no-valuation chronology change. The final independent
review in `total_return_transform_toy_final_code_review.md` of `be4a9e8`
returns `PASS`: `49 passed`, `45 subtests passed`, 4,000 positive property
cases, and 1,250 negative property cases. It confirms the common chronology
rule `economic <= publication <= visible <= observation` is enforced before
condition dispatch, including domestic and overseas holiday states with no
actual valuation.

This completes only the synthetic contract-mechanics stage. The fixture is not
complete proof-contract coverage and may not proceed to real-data evidence
collection. It does not approve a real source, production transform, adjusted
NAV, real backtest, or Gate unlock.

## 3. Commit Map

| Commit | Packet file(s) | Scope |
| --- | --- | --- |
| `8bc8f56` | `README.md`, `source_identity.md`, `evidence_gap_log.md` | skeleton docs |
| `5d343e0` | `route_feasibility_review.md` | route feasibility review |
| `cc9d4ab` | `offline_evidence_request_template.md` | offline evidence request template |
| `90c9bcb` | `offline_evidence_review_checklist.md` | offline evidence review checklist |
| `2b2406f` | `source_approval_review_rubric.md` | source approval review rubric |
| `9426f0b` | `source_approval_decision_record_template.md` | source approval decision record template |
| `eadf2c8` | `offline_evidence_intake_packet_template.md` | offline evidence intake packet template |
| `91a5ffb` | `local_library_cross_route_evidence_matrix.md` | local library cross-route evidence matrix |
| `fb3b64b` | `direct_adjusted_nav_route_decision.md` | direct adjusted NAV route decision |
| pending this documentation series | `total_return_transform_proof_contract.md` | total-return transform proof contract |
| `eee41a1` | `total_return_transform_contract_static_review.md` | independent static review: `PASS_WITH_REQUIRED_CHANGES` |
| `ffac043` | `total_return_transform_proof_contract.md` | revised contract addressing static-review required changes; independent re-review pending |
| `d82be67` | `total_return_transform_contract_second_static_review.md` | second independent static review: `PASS_WITH_REQUIRED_CHANGES`; only next step is contract revision for performance-economic versus strategy-as-of series separation, then re-review |
| `506fc8e` | `total_return_transform_proof_contract.md` | series-separation revision defining performance-only and strategy-as-of outputs; third independent static review pending |
| `64c0d5e` | `total_return_transform_contract_third_static_review.md` | third independent static review: `PASS`; static-review stage complete, no fixture authorization |
| `b5f335b` | `tests/test_total_return_transform_toy.py` | separately authorized synthetic fixture mechanics tested; no source or transform approval |
| `48176ae` | `total_return_transform_toy_code_review.md` | independent fixture code review: `PASS_WITH_REQUIRED_CHANGES`; 11 required changes remain open; no real-data evidence collection |
| pending this documentation series | `total_return_transform_toy_second_code_review.md` | second independent fixture code review: `PASS_WITH_REQUIRED_CHANGES`; seven required changes remain; no real-data evidence collection |
| `bf49a5d` | `total_return_transform_toy_third_code_review.md` | third independent fixture convergence review: `PASS_WITH_REQUIRED_CHANGES`; one QDII no-valuation chronology required change remains; no real-data evidence collection |
| `44a1a4b` | `total_return_transform_toy_final_code_review.md` | final independent fixture code review: `PASS`; `49 passed`, `45 subtests passed`, 4,000 positive and 1,250 negative property cases; synthetic contract-mechanics stage only |
| `4bcb6179` | `minimum_real_source_evidence_packet_contract.md`, `packet_index.md` | minimum real-source pre-probe admission contract fixed for independent review |
| pending this review commit | `minimum_real_source_evidence_packet_contract_independent_review.md` | independent review of fixed contract commit `4bcb6179ef2b2a797940f6574004db5e96e3ee6e`: `PASS_WITH_REQUIRED_CHANGES`; seven required changes; probe ineligible; Gate blocked |
| `b8757749` | `minimum_real_source_evidence_packet_contract.md`, `packet_index.md` | revised candidate addressing F-01 through F-07; superseded by the current F-03/F-05: 修订候选等待第三轮独立复审; probe remained unqualified and unauthorized; Gate blocked |
| `a2ff393` | `minimum_real_source_evidence_packet_contract_second_independent_review.md`, `packet_index.md` | second independent review of baseline `b8757749dcd275b13e06ebd435fc0c74687c5956`: `PASS_WITH_REQUIRED_CHANGES`; F-01/F-02/F-04/F-06/F-07 closed; F-03/F-05: 修订候选等待第三轮独立复审; 0 new required findings; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| `2e29c621` | `minimum_real_source_evidence_packet_contract.md`, `packet_index.md` | F-03/F-05 second revision candidate fixed as the third-review baseline; probe remained ineligible and unauthorized; Gate blocked |
| `e2e11a12` | `minimum_real_source_evidence_packet_contract.md`, `packet_index.md` | N-01 fee-continuity revision candidate fixed as the fourth-review baseline; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this review commit | `minimum_real_source_evidence_packet_contract_fourth_independent_review.md`, `packet_index.md` | fourth independent review of `e2e11a126210d84d47ffd8efd72955e9b68a9167`: `PASS`; N-01 and F-01 through F-07 `CLOSED`; 0 new required findings; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this assembly-plan commit | `minimum_real_source_evidence_packet_assembly_plan.md`, `packet_index.md` | docs-only assembly plan under approved contract baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`; status `ASSEMBLY_PLAN_REVIEW_READY`; packet remains `REAL_SOURCE_PACKET_NOT_SUBMITTED`; probe false; Gate and all allowed flags blocked/false |
| pending this exhaustive assembly-plan expansion | `minimum_real_source_evidence_packet_assembly_plan.md`, `packet_index.md` | exhaustive R-01 through R-15 assembly-plan expansion with scenario catalogs, artifact/provenance dictionaries, state machines, promotion controls, and self-adversarial bypass closure; status remains `ASSEMBLY_PLAN_REVIEW_READY`; not approved; packet not submitted; probe false; Gate blocked |
| pending this assembly-plan independent review | `minimum_real_source_evidence_packet_assembly_plan_independent_review.md`, `packet_index.md` | independent Sol design review of fixed assembly-plan commit `1cc0617e8c1d0cbe83fe151378b4ca98171427c4`: `PASS_WITH_REQUIRED_CHANGES`; 7 required findings OPEN; plan not approved; remains `ASSEMBLY_PLAN_REVIEW_READY`; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this F-01..F-07 revision candidate | `minimum_real_source_evidence_packet_assembly_plan.md`, `packet_index.md` | F-01..F-07 revision candidate formed under prior review `462966e1103f4be7af65bcf05d1ae67aa8a932f4` of `1cc0617e8c1d0cbe83fe151378b4ca98171427c4`; fixed as `6f6c24af4478809dbbf71c88c5461e0da8ffe688`; packet not submitted; probe false; Gate blocked |
| pending this assembly-plan second independent review | `minimum_real_source_evidence_packet_assembly_plan_second_independent_review.md`, `packet_index.md` | second independent Sol design re-review of fixed plan commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688`: `PASS`; F-01..F-07 `CLOSED`; 0 new required findings; landing `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`; `assembly_plan_approved=false`; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this assembly-plan formal closeout | `minimum_real_source_evidence_packet_assembly_plan_formal_closeout.md`, `packet_index.md`, `README.md` | formal closeout binds plan `6f6c24af4478809dbbf71c88c5461e0da8ffe688` and PASS review `b117b176e250b952aee0add4e97f2ba72ba8cc8c`; status `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true`; `assembly_authorized=false`; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this authorization withdrawal | `minimum_real_source_evidence_packet_assembly_authorization_withdrawal.md`, `packet_index.md`, `README.md` | authorization `AA-20260711-OFFLINE-INTAKE-01` withdrawn; no evidence received/read and no packet created; `ASSEMBLY_PLAN_APPROVED` and `assembly_plan_approved=true` preserved |
| pending this official discovery authorization | `minimum_real_source_evidence_packet_official_source_discovery_authorization.md`, `packet_index.md`, `README.md` | authorization `AA-20260711-OFFICIAL-DISCOVERY-01`; `assembly_authorized=true` only for `official_source_metadata_discovery_only`; fixed pilots `012922`, `021842`, and parent `006373` for `021842`; no evidence received; packet not submitted; probe false; Gate and all allowed flags blocked/false |
| pending this official metadata discovery closeout | `official_source_metadata_012922.md`, `official_source_metadata_021842.md`, `official_source_shared_evidence_layers.md`, `packet_index.md`, `README.md` | two-pilot official-page metadata directories and scalable shared-layer report; no source content retained, NAV collected, evidence received, packet created, source approved, or Gate changed |
| pending this agent-workflow commit | `official_source_agent_discovery_workflow.md`, `packet_index.md`, `README.md` | records that the first run used three agents rather than a collector script and freezes an efficient future workflow based on parallel fund discovery plus shared-layer governance and delta-only reuse |
| official content-review authorization | `minimum_real_source_evidence_packet_official_content_review_authorization.md`, `packet_index.md`, `README.md` | authorization `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` remains limited to terms/schema/document-content review and docs-only reporting for the fixed pilots; it does not authorize retention, interfaces, packet work, source approval, backtest, or Gate action |
| official content-review report | `official_source_terms_schema_document_content_review.md`, `packet_index.md`, `README.md` | resumed browser and bounded in-memory PDF review completed; report records the documentary findings and remaining fail-closed gaps; no source content retained, evidence received, packet created, source approved, or Gate changed |

## 4. Workflow Order

Current intended workflow:

1. Use packet skeleton files to identify the candidate route and known evidence
   gaps.
2. Use `local_library_cross_route_evidence_matrix.md` only to record
   local-library, route, tooling, transport, adapter, pandas, and
   multiple-library consistency boundaries. This can support route feasibility
   and consistency planning only; it cannot substitute for source approval.
3. Use `direct_adjusted_nav_route_decision.md` as the current rejection record
   for Eastmoney/AkShare as a direct adjusted NAV source and Tushare as a sole
   direct total-return basis. Its next transform route is a candidate only.
4. Use `total_return_transform_proof_contract.md` only for static review of
   the candidate official unit NAV plus official corporate-action route. It
   does not permit real-data evidence intake, a transform, or a fixture.
5. The proof contract received a second independent static review in
   `total_return_transform_contract_second_static_review.md`. It closes all
   eleven first-review changes but returns `PASS_WITH_REQUIRED_CHANGES` for one
   remaining no-look-ahead series/consumer separation rule. The contract now
   records that revision, separating `performance_economic_series` from
   `strategy_as_of_series(cutoff)` and rejecting performance-only or mixed
   strategy input. The third independent static review in
   `total_return_transform_contract_third_static_review.md` passes the revised
   contract and completes the current static-review stage.
6. A separately authorized tiny synthetic fixture has tested mechanics in
   `tests/test_total_return_transform_toy.py`. The final independent review in
   `total_return_transform_toy_final_code_review.md` returns `PASS` with `49
   passed`, `45 subtests passed`, 4,000 positive property cases, and 1,250
   negative property cases. It confirms the common chronology rule
   `economic <= publication <= visible <= observation` before QDII condition
   dispatch, including domestic and overseas no-actual-valuation holiday
   states. This completes only the synthetic contract-mechanics stage. The
   fixture does not provide complete proof-contract coverage and cannot enter
   real-data evidence collection or approve a real source, production transform,
   adjusted NAV, real backtest, or Gate unlock.
7. The independent Sol review of fixed contract commit
   `4bcb6179ef2b2a797940f6574004db5e96e3ee6e` records
   `PASS_WITH_REQUIRED_CHANGES`: seven blocking findings cover data quality,
   artifact provenance/persistence, the acceptance matrix, event ordering,
   split/conversion continuity, state transitions, and FX fail-closure. The
   third independent review of fixed baseline
   `2e29c62127d70bf873ed0deacdcc776e92d4dcba` is
   `PASS_WITH_REQUIRED_CHANGES`: F-01/F-02/F-03/F-04/F-06/F-07 are `CLOSED`,
   while F-05 and N-01 required the fee-continuity correction. The fourth
   independent review of fixed baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`
    records `PASS`: N-01 and F-01 through F-07 are `CLOSED`, with 0 new required
    findings. Formal contract status is now `REAL_SOURCE_CONTRACT_APPROVED`.
     This is contract-design approval only. Independent Sol design review of
     fixed assembly-plan commit `1cc0617e8c1d0cbe83fe151378b4ca98171427c4` for
     `minimum_real_source_evidence_packet_assembly_plan.md` recorded
     `PASS_WITH_REQUIRED_CHANGES`. The F-01..F-07 revision was frozen as
     `6f6c24af4478809dbbf71c88c5461e0da8ffe688`. Second independent Sol design
     re-review of that exact commit records `PASS`: F-01 through F-07 are
     `CLOSED`, with 0 new required findings. Landing state is
     `ASSEMBLY_PLAN_DESIGN_REVIEW_PASS_RECORDED`. A separate independent formal
     closeout now binds that fixed plan and review and sets
     `ASSEMBLY_PLAN_APPROVED`; `assembly_plan_approved=true`. Bounded
     authorization `AA-20260711-OFFLINE-INTAKE-01` is withdrawn. Active
     authorization `AA-20260711-OFFICIAL-DISCOVERY-01` sets
     `assembly_authorized=true` only for
     `official_source_metadata_discovery_only`: two-pilot official-page
     metadata, official mapping, evidence-layer, and gap reporting. It cannot
     download or retain materials, call NAV/event interfaces, create packets or
     artifacts, run any transform/checker/pipeline/test/backtest, approve a
     source, or change a Gate or allowed flag. The read-only probe remains
     unqualified and unauthorized, and the Gate remains blocked.
8. The authorized two-pilot official-source metadata directories and shared
   evidence-layer report are complete. They establish selected official link
   metadata and the `021842 -> 006373 -> 2030-1040` mapping, while leaving the
   `012922` parent/classification mapping unestablished. No material was
   downloaded and no NAV was collected.
9. The separately invoked review under
   `AA-20260711-OFFICIAL-CONTENT-REVIEW-01` is recorded in
   `official_source_terms_schema_document_content_review.md`. Browser access
   reached the fixed official pages, and the approved bounded in-memory PDF
   review read the listed official documents. The report records partial
   findings for identity, schema, QDII chronology, FX, revisions, and event
   order, while method-specific rights, historical first visibility,
   completeness/no-event semantics, and computationally closed FX treatment
   remain fail-closed. Content retention, NAV/event collection, packet
   creation, and all execution actions remain unauthorized.

Templates, checklists, rubrics, intake records, evidence-boundary matrices, and
feasibility notes cannot substitute for actual offline evidence.

## 5. Current Status Matrix

| Status item | Current value |
| --- | --- |
| `evidence_received` | no |
| `evidence_complete` | no |
| `real_source_contract_status` | `REAL_SOURCE_CONTRACT_APPROVED`; fourth independent review of `e2e11a126210d84d47ffd8efd72955e9b68a9167` is `PASS`; N-01 and F-01 through F-07 `CLOSED`; 0 new required findings; formal status closeout complete; packet and probe remain blocked |
| `real_source_assembly_plan_status` | `ASSEMBLY_PLAN_APPROVED` for fixed plan commit `6f6c24af4478809dbbf71c88c5461e0da8ffe688` after second independent Sol review commit `b117b176e250b952aee0add4e97f2ba72ba8cc8c` returned `PASS`; F-01..F-07 `CLOSED`; 0 new required findings; method approval only |
| `assembly_plan_approved` | true |
| `assembly_authorized` | true; only for `official_source_metadata_discovery_only` under authorization `AA-20260711-OFFICIAL-DISCOVERY-01`; the former `AA-20260711-OFFLINE-INTAKE-01` is withdrawn |
| `assembly_authorization_scope` | `official_source_metadata_discovery_only` |
| `official_content_review_authorization` | active; `AA-20260711-OFFICIAL-CONTENT-REVIEW-01`, scope `official_source_terms_schema_document_content_review_only`; the separately invoked review completed with a docs-only report; no source content was retained |
| `real_source_packet_status` | `REAL_SOURCE_PACKET_NOT_SUBMITTED` |
| `read_only_evidence_probe_eligible` | false; unqualified and unauthorized |
| `source_approval_review_eligible` | no |
| `source_approval_status` | not_approved |
| AkShare route approved source | no |
| Eastmoney/AkShare direct adjusted NAV route | rejected |
| Tushare sole direct total-return route | rejected |
| Tushare coverage | blocked |
| Official NAV plus corporate-action transform | next candidate only; not approved |
| Total-return transform proof contract | revised candidate only; current static-review stage complete; not transform approval |
| Total-return transform static review | first review `PASS_WITH_REQUIRED_CHANGES`; second review `PASS_WITH_REQUIRED_CHANGES`; third review `PASS`; all required changes closed; tiny synthetic fixture requires separate authorization |
| Total-return synthetic fixture code review | final independent review `PASS`; `49 passed`, `45 subtests passed`, 4,000 positive and 1,250 negative property cases; common chronology is `economic <= publication <= visible <= observation`, including domestic and overseas no-actual-valuation holidays; synthetic contract-mechanics stage only, not complete proof-contract coverage |
| Minimum real-source evidence packet contract | fourth independent review of fixed baseline `e2e11a126210d84d47ffd8efd72955e9b68a9167`: `PASS`; N-01 and F-01 through F-07 `CLOSED`; 0 new required findings; formal status `REAL_SOURCE_CONTRACT_APPROVED`; no probe eligibility |
| Minimum real-source evidence packet assembly plan | `ASSEMBLY_PLAN_APPROVED` for `6f6c24af4478809dbbf71c88c5461e0da8ffe688` after independent PASS review `b117b176e250b952aee0add4e97f2ba72ba8cc8c`; F-01..F-07 `CLOSED`; 0 new required findings; `assembly_plan_approved=true`; `AA-20260711-OFFLINE-INTAKE-01` is withdrawn and `AA-20260711-OFFICIAL-DISCOVERY-01` is limited to `official_source_metadata_discovery_only`; no evidence received, packet submission, or probe eligibility |
| Actual real-source evidence packet | `REAL_SOURCE_PACKET_NOT_SUBMITTED` |
| Read-only real-source evidence probe | not eligible; not authorized |
| Total-return transform approval | no |
| local libraries approved source | no |
| `adjusted_nav_source_approved` | false |
| real backtest credibility | still blocked |
| `factor_mining_allowed` | false |
| `optimization_allowed` | false |
| `shadow_allowed` | false |
| `production_allowed` | false |
| `gate_unlock` | false |
| research-only eligibility state | `RESEARCH_BACKTEST_ELIGIBLE` for explicitly labeled local inputs only |
| credibility state | `BACKTEST_CREDIBILITY_BLOCKED` |

## 6. Explicit Non-Approval Boundary

This packet index does not approve AkShare as a source.
It does not approve local libraries as sources.
It does not approve any adjusted NAV source.
It does not prove adjusted NAV source credibility.
It does not prove real backtest credibility.
It does not collect evidence.
It does not review evidence.
It does not run validation.
It does not unlock any gate.

The local-library cross-route evidence matrix does not approve AkShare. It does
not approve local libraries. It does not approve any adjusted NAV source. It
does not unlock any gate. Pandas remains a processing/tooling layer, not an
adjusted NAV source. Multiple-library consistency remains consistency support
only and cannot replace source identity, field semantics, license, coverage,
checksum, timing proof, or independent source approval.

The eligibility checker may return `RESEARCH_BACKTEST_ELIGIBLE` for a bounded
calculation over already-present, explicitly labeled local inputs. This is an
execution-scope result only. It does not approve a source, establish R-02
rights, clear `BACKTEST_CREDIBILITY_BLOCKED`, permit a credible or production
backtest, or authorize network collection, retention, redistribution, or new
`data/**` / `results/**` writes.

`direct_adjusted_nav_route_decision.md` rejects named direct routes only. It
does not close the packet gaps, approve a self-built transform, approve an
official source, or make Tushare coverage available.

`total_return_transform_proof_contract.md` remains a candidate proof contract
only and does not approve a data source, event source, formula, transform
output, adjusted NAV, or real-data sample. The third independent static review
passes the series/consumer separation revision and completes the current
static-review stage. The separately authorized tiny synthetic fixture's final
independent review is `PASS`: `49 passed`, `45 subtests passed`, 4,000 positive
property cases, and 1,250 negative property cases. It confirms the common
chronology `economic <= publication <= visible <= observation`, including
domestic and overseas no-actual-valuation holiday states. This completes only
the synthetic contract-mechanics stage. It is not complete proof-contract
coverage and must remain test-only: no real-data evidence collection, real
source approval, production transform, adjusted NAV, real backtest, or Gate
action follows from this review.

`minimum_real_source_evidence_packet_contract.md` is a pre-probe admission
contract only. It requires official identity, endpoint/file, terms, version,
unit NAV, corporate-action, revision, QDII visibility, FX, and
inception-to-cutoff completeness evidence before a probe may be considered.
Contract-design approval does not mean that a filled evidence packet exists.
The fourth independent review of fixed baseline
`e2e11a126210d84d47ffd8efd72955e9b68a9167` is `PASS`: N-01 and F-01 through
F-07 are `CLOSED`, with 0 new required findings. Formal contract status is
`REAL_SOURCE_CONTRACT_APPROVED`. This approves the contract design only. The
read-only probe remains unqualified and unauthorized, and the Gate remains
blocked. An actual packet submission, independent packet admission `PASS`,
and separate bounded execution authorization would still be required before
any probe execution.

`minimum_real_source_evidence_packet_assembly_plan.md` is a docs-only assembly
plan. Fixed revision `6f6c24af4478809dbbf71c88c5461e0da8ffe688` received a second
independent Sol design re-review in
`b117b176e250b952aee0add4e97f2ba72ba8cc8c`: `PASS`, F-01 through F-07
`CLOSED`, and 0 new required findings. A separate formal closeout now sets
`ASSEMBLY_PLAN_APPROVED` and `assembly_plan_approved=true` for those exact
objects. Authorization `AA-20260711-OFFLINE-INTAKE-01` is withdrawn.
`AA-20260711-OFFICIAL-DISCOVERY-01` separately sets
`assembly_authorized=true` only for `official_source_metadata_discovery_only`.
It does not set probe eligibility or any Gate or allowed flag. The exhaustive
expansion freezes R-01 through R-15 one
requirement at a time, including input evidence, authority, frozen products,
checksum/provenance, pass/reject/defer, actors, invalidation, re-review,
scenario catalogs, artifact inventory, field dictionaries, state machines,
promotion controls, and self-adversarial bypass closure. It does not submit a
real packet, does not set `read_only_evidence_probe_eligible=true`, and does not
raise any Gate or allowed flag.

The two-pilot official-source metadata directories and shared evidence-layer
report under `AA-20260711-OFFICIAL-DISCOVERY-01` are complete. They establish
metadata references only, not packet `evidence_id` values.
`AA-20260711-OFFICIAL-CONTENT-REVIEW-01` separately permitted the recorded
docs-only official-content review. The resumed browser and bounded
`pdf:pdf` review completed; current documentary status is R-01 / R-03 /
R-07 / R-08 / R-10 / R-12 `partial` and R-02 / R-09 `not_established`. No
source content was retained, no NAV/event interface was called, no
packet/artifact was created, no source was approved, and no Gate was
unlocked.

Current state remains:

```text
evidence_received: no
evidence_complete: no
real_source_contract_status: REAL_SOURCE_CONTRACT_APPROVED (fourth independent review of e2e11a126210d84d47ffd8efd72955e9b68a9167 PASS; N-01 and F-01 through F-07 CLOSED; 0 new required findings; formal status closeout complete)
real_source_assembly_plan_status: ASSEMBLY_PLAN_APPROVED (fixed plan 6f6c24af4478809dbbf71c88c5461e0da8ffe688; independent PASS review b117b176e250b952aee0add4e97f2ba72ba8cc8c; F-01..F-07 CLOSED; 0 new required findings; method approval only)
assembly_plan_approved: true
assembly_authorized: true
assembly_authorization_scope: official_source_metadata_discovery_only
real_source_packet_status: REAL_SOURCE_PACKET_NOT_SUBMITTED
read_only_evidence_probe_eligible: false (unqualified; not authorized)
source_approval_review_eligible: no
source_approval_status: not_approved
AkShare route approved source: no
Eastmoney/AkShare direct adjusted NAV route: rejected
Tushare sole direct total-return route: rejected
Tushare coverage: blocked
Official NAV plus corporate-action transform: next candidate only; not approved
Total-return transform proof contract: revised candidate only; current static-review stage complete; not transform approval
Total-return transform static review: first and second reviews PASS_WITH_REQUIRED_CHANGES; third review PASS; all required changes closed; tiny synthetic fixture requires separate authorization
Total-return synthetic fixture code review: final independent review PASS; 49 passed; 45 subtests passed; 4,000 positive property cases; 1,250 negative property cases; common chronology economic <= publication <= visible <= observation, including domestic and overseas no-actual-valuation holidays; synthetic contract-mechanics stage only; not complete proof-contract coverage; real-data evidence collection prohibited
Minimum real-source evidence packet contract: fourth independent review of baseline e2e11a126210d84d47ffd8efd72955e9b68a9167 is PASS; N-01 and F-01 through F-07 CLOSED; 0 new required findings; formal status REAL_SOURCE_CONTRACT_APPROVED; no packet admission; no probe eligibility
Minimum real-source evidence packet assembly plan: ASSEMBLY_PLAN_APPROVED for 6f6c24af4478809dbbf71c88c5461e0da8ffe688 after independent PASS review b117b176e250b952aee0add4e97f2ba72ba8cc8c; F-01..F-07 CLOSED; 0 new required findings; assembly_plan_approved=true; AA-20260711-OFFLINE-INTAKE-01 withdrawn; assembly_authorized=true only for official_source_metadata_discovery_only under AA-20260711-OFFICIAL-DISCOVERY-01; no evidence received; no packet admission; no probe eligibility
Actual real-source evidence packet: REAL_SOURCE_PACKET_NOT_SUBMITTED
Read-only real-source evidence probe: unqualified; not authorized
Total-return transform approval: no
local libraries approved source: no
adjusted NAV source approved: no
real backtest credibility: still blocked
factor_mining_allowed: false
optimization_allowed: false
shadow_allowed: false
production_allowed: false
gate_unlock: false
research_only_eligibility: RESEARCH_BACKTEST_ELIGIBLE (bounded local inputs only; no Gate effect)
production_backtest_eligibility: false
credibility_gate: BACKTEST_CREDIBILITY_BLOCKED
```

## 7. Forbidden Next Actions

The packet index does not authorize any of the following:

- data fetch.
- backfill.
- endpoint probe.
- third-party import validation.
- credible or production backtest.
- research-only calculation without an explicit checker result, fund/date
  scope, NAV/return basis, missing-data handling, and `research_only=true`.
- pipeline, market/news/LLM, factor mining, optimization, shadow, or
  production flow.
- CSV creation.
- manifest creation.
- allowlist creation or modification.
- pilot NAV creation.
- `data/**` writes.
- `results/**` writes.
- processing `docs/backtest_result_artifact_manifest_schema.md`.
- source approval.
- gate unlock.
- real-data transform evidence intake or transform execution.
- tiny synthetic fixture without separate authorization, including after the
  third static-review pass.
