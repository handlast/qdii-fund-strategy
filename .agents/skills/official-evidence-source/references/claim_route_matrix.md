# Claim-First Route Matrix

Use this matrix before adding a route to an immutable round. A route scope is
only a candidate class; it is never evidence by itself. Select at most one
bounded route for a claim in the first pass, inspect its frozen body, and only
add a follow-up route when it can close a specific remaining claim.

| Claim | Preferred route scopes | Minimum proof | Stop before retrying when | Smallest next action |
| --- | --- | --- | --- | --- |
| `identity` | `fund_detail_candidate`, `fund_catalog_candidate` | One target-bound object contains code, legal name, explicit share class, and manager | The object lacks a target-bound manager/class, or only a homepage/footer binds the manager | Capture one official target-bound object with all four components |
| `field_semantics` | `official_nav_download_candidate`, `official_api_candidate`, `historical_nav_candidate` | For strict readiness, a frozen official header/key explicitly maps to `unit_nav`; `acc_nav` is recorded separately and cannot substitute | Only a URL/filename/API parameter names the fund, only acc NAV is visible, or the endpoint is declared dynamic/POST | Capture one explicit unit-NAV label/key and its locator |
| `as_of` | `official_visibility_calendar_candidate`, `official_publication_candidate`, target-bound detail/history | Publication/first-visible rule, revision policy, and a check against the signal date | Fetch time is the only timestamp, or the needed endpoint is dynamic/POST/login | Capture publication/availability evidence tied to the signal date |
| `coverage` | `historical_nav_candidate`, `official_nav_download_candidate`, `official_calendar_candidate`, `official_event_candidate` | Start/end plus pagination termination, calendar, and event/withdrawal/split boundary evidence | A download, chart, or one event page only gives an observed interval/row count | Capture termination, calendar, and event coverage; retain interval as `UNKNOWN` completeness |
| `license` | `official_license_candidate`, `official_terms_candidate`, `official_legal_candidate` | Official research-use, retention, and redistribution/permission terms | Terms require an account, paid entitlement, or human permission | Stop and request authorization; do not infer permission from public reachability |

## Route decision rules

1. Freeze the target code, expected name/class, manager, allowed hosts, method,
   and authorization before fetching. Do not let a failed route expand the
   domain or target list.
2. Read the claim ledger in this order: identity → field semantics → as-of →
   coverage/events → license. A `PASS` on an earlier claim does not promote a
   later claim.
3. Treat `official_dynamic_endpoint_definition` as a locator for an uncalled
   endpoint. If the page declares POST, login, or form submission, emit
   `DYNAMIC_ENDPOINT_NOT_CALLED`; do not replay it or reconstruct its response
   from the page shell.
4. Treat `CREDENTIAL_REQUIRED`, `LICENSE_REQUIRED`, and
   `BLOCKED_INSUFFICIENT_AUTHORIZATION` as hard stops for that claim. Record
   `CREDENTIAL_OR_LICENSE_REQUIRED`, preserve the route metadata, and request a
   new scoped decision instead of spending more retries.
5. Treat the round as `NO_BROWSER_GET_ONLY`: set `BROWSER_BLOCKED`, do not
   initialize or recover Browser, and do not switch to Chrome. Use only
   already-allowlisted, no-login HTTPS GET routes authorized by the manifest.
   A declared POST/login/form endpoint is record-only metadata and must be
   emitted as `DYNAMIC_ENDPOINT_NOT_CALLED` without a network call.
6. A successful HTTP response, stable hash, chart interval, spreadsheet row
   count, or current empty result is an observation. It cannot close identity,
   completeness, no-event, as-of, adjusted-NAV, or license without the
   corresponding claim proof.

## Structured output

`assemble_official_records.py` writes `claim_gap_assessment` for every target.
Each claim contains `gap_code`, eligible scopes, observed candidate route IDs,
blocking route IDs, `stop_before_retry`, and one `next_action`. This is a
triage aid only: it never changes `claim_status`, admits a source, unlocks a
Gate, or promotes `adjusted_nav`.

Use the following codes consistently:

- `CLAIM_CLOSED` — the existing claim status is `PASS`.
- `TARGET_BINDING_INCOMPLETE` — identity lacks a same-object target binding.
- `FIELD_SEMANTICS_NOT_CAPTURED` — no explicit official field label/key closed
  the semantics claim.
- `UNIT_NAV_FIELD_NOT_DECLARED` — an official NAV field was observed, but no
  explicit unit-NAV field was frozen for strict readiness.
- `PUBLICATION_METADATA_NOT_CAPTURED` — as-of/publication evidence is absent.
- `OBSERVED_INTERVAL_NOT_COMPLETENESS` — dates/rows were observed, but history
  completeness is not proved.
- `COVERAGE_COMPLETENESS_NOT_PROVEN` — no usable coverage boundary is frozen.
- `LICENSE_EVIDENCE_NOT_CAPTURED` — terms/permission are absent.
- `DYNAMIC_ENDPOINT_NOT_CALLED` — the next route is method/interaction-bound.
- `CREDENTIAL_OR_LICENSE_REQUIRED` — human/account/permission scope is needed.
- `BROWSER_BLOCKED` — Browser is unavailable or disabled before interaction.

The bundled manifest/fetch helpers enforce this policy: network-eligible
routes are explicit HTTPS GETs with no session material, while dynamic route
definitions are frozen as no-network observations. Local interfaces such as
AkShare remain comparison-only and cannot close an official claim.

When all authorized routes for a target are exhausted, map the assessment to
the round stop state `PARTIAL_OFFICIAL_EVIDENCE` or
`DISCOVERY_EXHAUSTED_NOT_READY`. Never turn the assessment into source
approval or a Gate change.
