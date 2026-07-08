# AkShare / Tiantian / Eastmoney Adjusted NAV Evidence Packet Spec

## 1. Purpose

This spec defines what evidence must be collected later for the AkShare /
Tiantian / Eastmoney route before it can be considered as a candidate for a
self-built adjusted NAV transform.

This document is only an offline evidence packet specification. It is not:

- adjusted NAV source approval.
- adjusted_nav_source_contract review approval.
- a gate unlock.
- a data fetch, backfill, probe, checker, or production run.

## 2. Current Decision

- route ready for adjusted_nav_source_contract review: no
- feasible_now: no
- feasible_after_evidence_packet: unknown
- recommended next action: collect offline evidence packet for AkShare route

## 3. Current Local Evidence

Current repository evidence is limited to route clues and research-only pilot
artifacts:

- `core/data_fetcher.py`: uses `fund_open_fund_info_em`; normalizes
  `unit_nav`, `daily_return_pct`, and optional `acc_nav`.
- `scripts/backfill_acc_nav.py`: defines the acc_nav boundary and rejects an
  `adjusted_nav` column when validating acc_nav backfill frames.
- `docs/nav_historical_manifest.csv`: records three pilot CSV sha256 values,
  `has_adjusted_nav=false`, and `return_basis=acc_nav_research_only`.
- `docs/qdii_nav_backfill_allowlist.csv`: records missing required QDII codes
  and `production_allowed=false`.
- `docs/reference/akshare_fund_catalog.txt`: lists dividend, split, QDII, and
  estimate candidate endpoints.
- `scripts/probe_qdii_interfaces.py` and `results/interface_probe_meta.csv`:
  contain QDII, JSL, and estimate probe clues.
- `data/historical/nav/012922.csv`, `data/historical/nav/017641.csv`,
  `data/historical/nav/021842.csv`: acc_nav pilot files only.

None of the above approves AkShare, Tiantian, or Eastmoney as an adjusted NAV
source. The current local state does not contain a finished adjusted NAV field
from an approved source.

## 4. Required Evidence Files

Future evidence, if collected, should live under:

`docs/evidence_packets/akshare_adjusted_nav_candidate/`

Required files:

- `source_identity.md`
- `license_terms.md`
- `endpoint_field_dictionary.md`
- `sample_unit_nav.csv`
- `sample_acc_nav.csv`
- `sample_dividend_events.csv`
- `sample_split_events.csv`
- `sample_qdii_timing.csv`
- `transform_formula.md`
- `coverage_manifest.csv`
- `checksum_manifest.csv`
- `validation_report.md`
- `reviewer_notes.md`

The packet must be collected offline as review evidence. The existence of this
packet does not approve the source and does not unlock any gate.

## 5. Required Columns

### sample_unit_nav.csv

- `fund_code`
- `provider_security_id`
- `valuation_date`
- `unit_nav`
- `currency`
- `source_endpoint`
- `source_field`
- `retrieved_at`
- `source_version_or_publication_date`

### sample_acc_nav.csv

- `fund_code`
- `provider_security_id`
- `valuation_date`
- `acc_nav`
- `currency`
- `source_endpoint`
- `source_field`
- `retrieved_at`
- `source_version_or_publication_date`
- `research_only=true`

### sample_dividend_events.csv

- `fund_code`
- `event_date`
- `ex_dividend_date`
- `payment_date`
- `distribution_per_unit`
- `currency`
- `reinvestment_price`
- `reinvestment_rule`
- `source_endpoint`
- `source_field`
- `retrieved_at`

### sample_split_events.csv

- `fund_code`
- `event_date`
- `split_or_conversion_ratio`
- `share_class_before`
- `share_class_after`
- `source_endpoint`
- `source_field`
- `retrieved_at`

### sample_qdii_timing.csv

- `fund_code`
- `valuation_date`
- `nav_report_date`
- `publication_datetime`
- `visible_date`
- `timezone`
- `holiday_policy`
- `stale_nav_flag`
- `source_endpoint`
- `source_field`

### coverage_manifest.csv

- `fund_code`
- `in_frozen_universe`
- `provider_security_id`
- `first_available_date`
- `last_available_date`
- `missing_ranges`
- `has_unit_nav`
- `has_acc_nav`
- `has_dividend_events`
- `has_split_events`
- `has_qdii_timing`
- `has_adjusted_nav_candidate`
- `production_allowed=false`

### checksum_manifest.csv

- `relative_path`
- `sha256`
- `size_bytes`
- `generated_at`
- `retrieval_method`
- `no_network_validation_supported`

## 6. Required Frozen Universe Coverage

The evidence packet must explicitly cover the frozen-universe gaps, especially:

- `026207`
- `026247`
- `026292`
- `026439`
- `026647`
- `026704`

Coverage evidence must show whether each code has unit NAV, acc NAV, dividend
events, split or conversion events, QDII timing evidence, checksum coverage, and
an adjusted NAV candidate derived only under the documented transform rules.

## 7. Reject Conditions

The route must be rejected for adjusted NAV review if any of the following
conditions remain true:

- Only `acc_nav` is available, without dividend, split, and reinvestment rules.
- Only `unit_nav` is available, without complete event tables.
- No license or terms evidence is available.
- No `publication_datetime` or `visible_date` evidence is available.
- QDII timing is not auditable.
- No checksum evidence is available.
- Frozen-universe coverage is missing or incomplete.
- `acc_nav`, `unit_nav`, or legacy `nav` is named or interpreted as
  `adjusted_nav`.
- Any evidence file or manifest contains `production_allowed=true`.

## 8. Future Validation Boundary

A future validator for this packet must be read-only and no-network. It may
only prove packet completeness and transform reproducibility.

The validator cannot automatically approve the source. It cannot unlock any
gate. Any gate re-evaluation must be a separate, explicit human approval step.

The transform review must preserve the following boundary:

- `acc_nav` cannot directly become `adjusted_nav`.
- `unit_nav` plus dividend and split events can only become an adjusted NAV
  transform candidate after formula, event completeness, reinvestment rules,
  FX and currency basis, QDII timing, checksums, and frozen-universe coverage
  are fully evidenced.

## 9. Current Gate State

- BACKTEST_ELIGIBILITY_BLOCKED
- BACKTEST_CREDIBILITY_BLOCKED
- adjusted_nav_complete_count=0
- adjusted_nav_complete_codes=[]
- factor_mining_allowed=false
- optimization_allowed=false
- shadow_allowed=false
- production_allowed=false
