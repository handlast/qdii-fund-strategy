# Official Evidence Record Schema

Use this schema for the offline handoff. It records evidence; it does not
approve a source or promote a NAV field.

## Required per-target official record

```json
{
  "fund_code": "012922",
  "source_type": "official_manager",
  "name": "official legal fund name",
  "share_class": "C",
  "share_class_observed": "C",
  "share_class_observed_labels": ["C类人民币份额"],
  "share_class_evidence_locator": "decoded_body_text_offset=1234; marker='C类人民币份额'",
  "manager": "official management company",
  "official_url": "https://official.example/fund",
  "official_nav_fields": {
    "raw_labels": ["份额净值(元)", "份额累计净值(元)"],
    "unit_nav": "unit_nav",
    "acc_nav": "acc_nav",
    "adjusted_nav": "UNKNOWN"
  },
  "first_visible_datetime": "2024-01-02T18:00:00+08:00",
  "revision_policy": "verbatim official statement or UNKNOWN",
  "inception_date": "YYYY-MM-DD",
  "inception_evidence_locator": "official detail label/value locator",
  "coverage": {
    "start": "YYYY-MM-DD",
    "end": "YYYY-MM-DD",
    "calendar": "explicit statement or UNKNOWN",
    "events": "explicit statement or UNKNOWN",
    "evidence_locator": "page/section/row locator"
  },
  "license_status": "verified",
  "license_evidence_locator": "terms page/section locator",
  "evidence_locator": "page/section/row locator",
  "identity_observation_ids": ["official-target-catalog-json"],
  "identity_artifact_sha256": ["sha256 of exact target-binding body"],
  "identity_evidence_locator": "json_path=$['searchFundKeyDataStr']['[012922]...']",
  "identity_components": {
    "code": "PASS",
    "name": "PASS",
    "share_class": "PASS",
    "manager": "PASS",
    "target_binding": "PASS"
  },
  "claim_status": {
    "identity": "PASS",
    "field_semantics": "PASS",
    "as_of": "UNKNOWN",
    "coverage": "UNKNOWN",
    "license": "UNKNOWN"
  },
  "claim_gap_assessment": {
    "as_of": {
      "status": "UNKNOWN",
      "gap_code": "PUBLICATION_METADATA_NOT_CAPTURED",
      "eligible_scopes": ["official_visibility_calendar_candidate"],
      "observed_candidate_route_ids": [],
      "observed_candidate_scopes": [],
      "untried_scopes": ["official_visibility_calendar_candidate"],
      "progressing_route_ids": [],
      "no_progress_route_ids": [],
      "failed_route_ids": [],
      "route_strategy": "TRY_UNTRIED_SCOPE",
      "next_route_scope": "official_visibility_calendar_candidate",
      "blocking_route_ids": [],
      "stop_before_retry": false,
      "next_action": "Capture official publication/first-visible and revision evidence tied to the signal-date check."
    }
  },
  "manager_observation_ids": ["manager-homepage"],
  "manager_evidence_locator": "footer/section locator",
  "retrieved_at": "2026-08-04T00:00:00Z",
  "artifact_sha256": "sha256 of frozen body or document excerpt"
}
```

Structured API/download observations are kept in a separate
`official_payload_records.json` file. Each record must point to the exact
transport body rather than a rewritten copy:

```json
{
  "route_id": "nffund-history-002400-r10",
  "fund_code": "002400",
  "format": "xls",
  "parse_status": "PASS",
  "final_url": "https://official.example/history?...",
  "raw_body_path": "observations/bodies/example.body",
  "raw_body_sha256": "sha256 of exact response bytes",
  "field_observations": [
    {
      "semantic": "unit_nav",
      "raw_label": "份额净值(元)",
      "locator": "sheet='new sheet'; row=0; column=1"
    }
  ],
  "observed_coverage": {
    "start": "YYYY-MM-DD",
    "end": "YYYY-MM-DD",
    "completeness_status": "UNKNOWN"
  },
  "nav_rows": [
    {
      "date": "YYYY-MM-DD",
      "unit_nav": "raw source cell",
      "acc_nav": "raw source cell",
      "row_locator": "table/sheet/page row locator"
    }
  ],
  "pagination": {
    "total_pages": "explicit N or UNKNOWN",
    "current_page": "observed page or UNKNOWN",
    "page_locator": "request/HTML locator",
    "total_pages_locator": "explicit 共N页 locator",
    "total_pages_source": "html_text/javascript_assignment/UNKNOWN",
    "current_page_assignment_locator": "JavaScript locator or UNKNOWN",
    "termination_status": "UNKNOWN",
    "dynamic_endpoint": {
      "method": "POST",
      "action": "official form action",
      "page_parameter": "pageIndex",
      "status": "DYNAMIC_ENDPOINT_NOT_CALLED",
      "network_called": false
    }
  }
}
```

For `official_event_candidate` and `official_publication_candidate` HTML
responses, the assembler may retain target-local `event_rows` or
`publication_rows` plus their row/link locators. An empty event interface is
recorded as `event_observation_status=NO_EVENT_OBSERVED_IN_INTERFACE` and
`official_no_event_status=UNKNOWN`; it is never a complete no-event claim.

For JSON, retain the decoded raw JSON text plus its decoded-body hash and JSON
key locators. For XLS/XLSX, retain sheet dimensions, header locators, row/date
bounds, and parser status. A payload record can support `field_semantics`, but
strict unit-NAV readiness requires an explicit `unit_nav` observation. An
`acc_nav`-only observation remains recorded but leaves the strict
`field_semantics` claim `UNKNOWN`; it never closes `identity` merely because
the request URL contains the target code.

Allowed `source_type` values for strict identity review are
`official_manager`, `fund_manager`, `manager_official`, `csrc`,
`official_csrc`, and `regulator`. A missing or mismatched code, share class,
manager, URL, or source type remains `UNKNOWN` or `FAIL`. `share_class` is
populated only from the official body; `share_class_expected_from_catalog` is
a scope hint, not evidence. A page that merely lists several classes without
binding the target code to one class remains ambiguous and cannot pass strict
identity.

An official static catalog/search JSON may close the `code`, `name`, and
`share_class` components when one JSON key/value explicitly binds the code to
the observed name/class and its JSON path is retained. A manager footer or
separate homepage is recorded as `manager_evidence_locator`, but does not by
itself make `target_binding=PASS`; strict `identity=PASS` still requires the
manager to be present in the same target-bound object (or a separate official
target record that explicitly maps the manager to that code). A JSON body with
an application error code remains an error observation even when HTTP status is
200.

`claim_gap_assessment` is advisory route-triage metadata emitted for every
target. It must mirror the current `claim_status` and include, for each
claim, the eligible route scopes, observed candidate route IDs and scopes,
progressing/no-progress/failed route IDs, untried scopes, a `route_strategy`,
an optional `next_route_scope`, explicit blocking route IDs, a `gap_code`,
`stop_before_retry`, and one `next_action`. A successful transport response
with an unresolved claim is no claim progress and must not be retried for the
same claim; use the next untried eligible scope in a new immutable round. If
no untried scope remains, stop as not ready. Candidate scopes, URL parameters,
and dynamic-endpoint definitions are not proof. `DYNAMIC_ENDPOINT_NOT_CALLED`,
`CREDENTIAL_OR_LICENSE_REQUIRED`, `BROWSER_BLOCKED`, and
`STOP_NO_UNTRIED_SCOPE` are stop-before-retry signals. `UNIT_NAV_FIELD_NOT_DECLARED`
means an official NAV field was observed but strict unit-NAV semantics remain
open. None of these codes may upgrade a claim or change Gate state.

## As-of record

Keep timing checks in a separate record keyed by `fund_code`:

```json
{
  "fund_code": "012922",
  "checks": [
    {
      "signal_date": "2025-01-10",
      "visible_nav_date": "2025-01-09",
      "evidence_locator": "publication/availability record"
    }
  ]
}
```

Every checked `visible_nav_date` must be strictly earlier than `signal_date`.
Fetch time is not publication time. Missing first-visible or revision evidence
remains `UNKNOWN` even when the inequality checks pass.

The history pre-screen requires both an official `inception_date` and a
non-`UNKNOWN` `inception_evidence_locator`. A date without its detail-page
locator remains `INCEPTION_EVIDENCE_LOCATOR_MISSING` and cannot authorize
historical-page staging.

## Coverage evidence record

The offline truth audit accepts a separate `coverage_records` input. A
coverage record can close the coverage category only when it contains all of
the following explicit official evidence:

- an official calendar status and locator;
- a pagination termination status and locator, with observed pages exactly
  `1..N` (or an explicitly evidenced single page); and
- official start/end bounds with a locator.

Observed rows or an HTML `共 N 页` marker alone remain incomplete. Missing
records are `UNKNOWN`; no weekend, holiday, or missing NAV row may be filled.

## Field discipline

- `DWJZ` / unit NAV → `unit_nav`.
- `LJJZ` / accumulated NAV → `acc_nav`.
- Strict unit-NAV truth review requires at least one explicit `unit_nav`
  field observation; `acc_nav` alone is insufficient.
- `adjusted_nav` or total-return NAV only when official evidence explicitly
  defines the field that way.
- An aggregator field name can be recorded as transport evidence, but cannot
  be upgraded to official semantics without an official source statement.

## Evidence quality

Retain URL, final host, HTTP/document status, retrieval time, exact field or
page locator, and artifact SHA-256. If a claim cannot be supported by a frozen
locator, write `UNKNOWN` and add it to `evidence_gap_log.md`.
