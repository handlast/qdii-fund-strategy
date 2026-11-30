---
name: official-evidence-source
description: "Project-local, explicit-only, no-browser GET-only workflow for bounded read-only acquisition of official pages, same-origin GET APIs, and JSON/XLS downloads for Chinese public funds and QDII. Use when a frozen fund list needs official identity, NAV field semantics, historical as-of/publication, coverage, event, or license evidence while Browser is unavailable or intentionally disabled. It never approves sources, unlocks Gates, runs backtests, or writes production data."
---

# Official Evidence Source

## Purpose

Acquire and freeze auditable evidence from official fund-manager, CSRC, or
directly linked legal-publisher sources for a fixed fund list. Keep supplier
transport, official evidence, semantic interpretation, and later admission
review as separate layers.

This Skill owns source discovery and evidence capture only. Hand transport
collection to `$nav-source-harvester` when appropriate, and hand packet sealing
or adjusted-NAV review to `$adjusted-nav-evidence`.

## Activation boundary

- Invoke only as `$official-evidence-source`.
- Before any inspection, verify the current directory is the repository root
  or a descendant. If not, stop with
  `SCOPE_MISMATCH`.
- Keep this Skill under the repository's `.agents\skills\` directory. Never
  copy or install it under the global Codex skills directory.
- Read `AGENTS.md` and the `Current Snapshot` in `docs/project_memory.md`
  before planning a round. Preserve unrelated dirty worktree changes.

## Non-negotiable boundaries

1. Require explicit, scoped authorization for target codes, permitted official
   domains, evidence types, retention method, and round limit. If any required
   scope is missing, stop with `BLOCKED_INSUFFICIENT_AUTHORIZATION`.
2. Use a fixed target manifest and bounded route list for each immutable round.
   Do not expand to a site-wide crawler because a route fails.
3. Write discovery artifacts only under a dated `D:\tmp\...` root. Never write
   `data/**`, `results/**`, trading databases, or production source paths.
4. Run this repository in permanent `NO_BROWSER_GET_ONLY` mode. Do not invoke
   the in-app Browser, attempt Browser recovery, switch to Chrome, submit
   forms, send cookies/credentials, inspect cookie stores, or bypass
   WAF/login. Use only already-authorized, allowlisted, no-login HTTPS `GET`
   routes; retain a declared dynamic endpoint only as record-only metadata.
5. Public reachability is not official identity, field semantics, historical
   completeness, license, source approval, or production permission.
6. Keep `unit_nav`, `acc_nav`, and `adjusted_nav` separate. `DWJZ`/unit NAV is
   not `LJJZ`/acc NAV, and adjusted/total-return NAV requires an explicit source
   statement.
7. Treat a query parameter, route name, filename, or API response as transport
   binding only. It does not close identity; API/download routes must not
   promote code, name, or share class without a separate official target-bound
   observation.
8. Record facts with URL/frozen path, retrieval time, final host, status,
   locator, and SHA-256. Unsupported claims remain `UNKNOWN`.
9. Do not approve sources, change Gate state, optimize, shadow, trade, or run a
   real-data backtest.

## Bounded workflow

### No-browser operating mode

Treat Browser as unavailable for the entire round. Set
`browser.status=BROWSER_BLOCKED`, `browser.mode=NO_BROWSER_GET_ONLY`, and do
not spend a startup or recovery attempt. A Browser blocker is not a reason to
search for another browser or broaden domains. The only network actions are
frozen, same-origin, allowlisted HTTPS `GET` requests with no session
material. Local AkShare or other interfaces may be used as comparison data
only; they never become official evidence. A route whose declared method is
`POST`, requires login/form interaction, or is marked dynamic is recorded as
`DYNAMIC_ENDPOINT_NOT_CALLED` without a network call.

### 0. Plan by claim before fetching

Read [`references/claim_route_matrix.md`](references/claim_route_matrix.md) and
make a compact claim ledger for every target before adding routes. Start with
identity, then field semantics, as-of, coverage/events, and license. For each
claim write the eligible route scope, the minimum proof, and the one bounded
next action. A route scope, URL parameter, filename, or dynamic-endpoint
definition is only a candidate locator; it cannot close the claim.

After a frozen response cannot close its claim, do not spend another retry on
the same transport. If the next proof requires POST, login, form submission,
credentials, paid access, or permission, record the relevant gap and stop
that claim before retrying. Continue only independent claims that still have
an authorized no-login route. `BROWSER_BLOCKED` is a round-level operating
constraint, not a prompt to recover or replace Browser.

### 1. Freeze the round

Create a dated temp root and separate scratch root. Record the authorization
ID/date/scope and exclusions, exact target codes and share classes, allowed
official domains and URL candidates, timeout/retry budget,
`NO_BROWSER_GET_ONLY`/`BROWSER_BLOCKED` status, output paths, repository HEAD,
and `git status --short --branch`.

Do not mix outputs from another target list or silently reuse a body from a
different round. The fetch helper may receive `--reuse-from
D:\tmp\<prior-round>` for an efficiency-only immutable reuse pass. It reuses
an observation only when the prior round's observation index hashes its own
manifest correctly, the route definition's canonical JSON is identical, and
the prior observation exists. A successful body must still be inside the prior
round root and pass fresh byte-length and SHA-256 checks before it is copied
into the new round. The copied observation preserves the original
`retrieved_at` and body hash and records explicit reuse provenance. A prior
non-`PASS` observation may be reused as a known failure under the same exact
route match; a missing, malformed, or tampered prior body falls back to a
bounded network GET for that route. The new observation index records
`reused_route_count`, `network_route_count`, and `reused_failure_count`.
The retry budget applies only to transient no-session GET transport failures;
HTTP errors and policy-blocked dynamic/login routes are not retried. The
fetcher treats default GET-only policy metadata as route-identity neutral, so
legacy frozen GET bodies remain reusable after this policy upgrade.

For this repository, prefer the bundled deterministic helpers:

```text
rtk python .agents\skills\official-evidence-source\scripts\build_round_manifest.py \
  --cohort D:\tmp\<screening>\cohort.json \
  --fund-names data\fund_names.json \
  --round-root D:\tmp\<round>
rtk python .agents\skills\official-evidence-source\scripts\fetch_official_routes.py \
  --manifest D:\tmp\<round>\source_round_manifest.json \
  --reuse-from D:\tmp\<prior-round>
rtk python .agents\skills\official-evidence-source\scripts\extract_route_candidates.py \
  --index D:\tmp\<round>\observations\index.json \
  --output D:\tmp\<round>\scratch\route_discovery_candidates.json
rtk python .agents\skills\official-evidence-source\scripts\assemble_official_records.py \
  --manifest D:\tmp\<round>\source_round_manifest.json \
  --index D:\tmp\<round>\observations\index.json \
  --output-dir D:\tmp\<round>\evidence
rtk python .agents\skills\official-evidence-source\scripts\stage_official_nav_history.py \
  --manifest D:\tmp\<round>\source_round_manifest.json \
  --payload-records D:\tmp\<round>\evidence\official_payload_records.json \
  --official-records D:\tmp\<round>\evidence\official_records.json \
  --output-root D:\tmp\<round>\official_nav_stage
```

The candidate extractor is intentionally noisy. Before creating a follow-up
manifest, run `select_target_routes.py` against the prior frozen manifest.
It emits only exact HTTPS same-origin candidates from a successful manager
homepage observation when the URL contains exactly one code from the fixed
cohort, preserves the discovery body SHA, rejects trade/login routes, and
excludes URLs already frozen in the prior manifest. A candidate with a generic
path, a substituted code, a missing discovery hash, or an unresolved template
is not selected by this helper; leave it for manual review or keep it out of
the round. If the homepage visibly exposes a deterministic same-origin detail
template but not the current target code, a separately reviewed template probe
may be added manually to the next manifest with `route_basis` and
`identity_promotion=body_only` metadata. The code in that URL is transport
scope only; a response can promote identity only when its body binds the code,
name, share class, and manager. Pass the emitted JSON to
`build_round_manifest.py` with
`--extra-route-file` so the new routes are frozen in a new immutable round.
The selector never fetches a candidate and does not establish identity.

### Progress-aware route triage

The assembler's `claim_gap_assessment` is also a route triage ledger. For each
claim it records `progressing_route_ids`, `no_progress_route_ids`,
`failed_route_ids`, `untried_scopes`, `route_strategy`, and
`next_route_scope`. A successful HTTP/body hash with an unresolved claim is
`no_progress_route_ids`: keep its provenance, but do not retry that route for
the same claim. Freeze one route in `next_route_scope` in a new immutable
manifest and compare it with the prior round. A route that closes one claim
may still be reused only for a separate, independent claim.

If `route_strategy=STOP_NO_UNTRIED_SCOPE`, stop the claim as
`DISCOVERY_EXHAUSTED_NOT_READY` instead of repeating the same route. If the
strategy is `STOP_AT_BOUNDARY`, preserve the credential, dynamic-endpoint, or
Browser blocker and obtain new scoped authorization or a public GET alternative
before continuing. These fields are advisory and never upgrade a claim or
change a Gate.

### Validated path ladder and scale gate

Use the following bounded ladder, in order, and keep the claim priority
`identity → field semantics → as-of → coverage/events → license`. A later
claim can never promote an earlier one. Do not broaden the target set until the
current step produces reproducible evidence.

1. Reuse and reassemble an immutable response body offline. Count this step
   only when the existing body plus a new, tested parser or assembler fact
   produces a real claim `PASS` or a newly staged target. If no parser/body fact
   changed, do not repeat the same no-progress route.
2. Attempt transport recovery only for `NETWORK_ERROR`. Keep the manifest,
   URL order, parser, timeout, and retry budget fixed; run one no-proxy
   comparison in a fresh process with all case variants of proxy environment
   variables cleared, and record Python, WinHTTP, and Git proxy observations.
   Require an `IMPROVED` transition, a saved body, and its SHA-256 to continue.
   Otherwise record `NO_TRANSPORT_IMPROVEMENT` and stop retrying that route.
3. Run one representative GET per route family before scaling. At minimum,
   test the static official history-script or download family and the HTML
   fragment or paginated-detail family when both are present in the fixed
   cohort (for
   example, the Efunds `003721` and ftsfund `006373` routes). A representative
   route passes this gate only when it produces a target-local claim `PASS`, a
   newly staged target, or an `IMPROVED` route transition with a reproducible
   body hash, complete bounded attempt trail, and status. HTTP 200, row count,
   or field parsing alone is not enough.
4. After a route-family trial passes, use at most the next bounded
   claim-specific GETs for identity, unit-NAV semantics, as-of, and
   coverage/events. Each GET must have a target-local locator and a declared
   remaining claim; dynamic, POST, login, and license/permission boundaries
   stop that claim immediately.
5. Expand to the remaining pre-screened targets only after both representative
   route families have produced real claim or staging gain. Expand to the
   complete fixed cohort only after the same route-family checks remain
   reproducible. If either representative family fails, record that family as
   failed and do not spend its pagination or site-wide retries to manufacture
   progress.

The gain test is strict: the same immutable input must reproduce the same
body/hash and claim or staging status, provenance must not weaken, and the
step must not add an unnecessary request or retry. If every bounded path has
no gain, record `DISCOVERY_EXHAUSTED_NOT_READY` or
`NO_TRANSPORT_IMPROVEMENT`; do not edit the Skill or evidence status to make
the round appear productive.

Validate route families independently. A target's staged history must come
from one independently valid route family with its own target binding, field
locators, body hash, ordering, date bounds, and pagination evidence. Never
splice rows, metadata, identity, as-of, or license facts across script,
download, HTML fragment, aggregator, or manager-homepage families. If more
than one family appears usable, retain each provenance and fail closed until a
single valid family is selected by the existing staging rules.

A paginated HTML response that exposes only page `1` of `N` (for example,
`1/186`) and a small row sample proves at most the local field semantics and
observed rows. It does not close coverage, historical as-of, or staging. Keep
`coverage=UNKNOWN`, retain the page and total-page locators, and stop the
representative route when the frozen page set and its termination evidence are
not available. Do not fetch pages `2..N`, sort pages, fill rows, or combine a
partial family with another family merely to reach a row-count target.

The HTML NAV parser retains raw `date`, `unit_nav`, and `acc_nav` cells,
explicit `共 N 页` totals, current-page locators, and row locators. When a
successful frozen response declares a page total, use
`select_target_routes.py`'s bounded pagination helper to emit only pages
`1..N`; a missing total, page parameter, body hash, or fixed-list code fails
closed. The parser's observed interval and page count remain `UNKNOWN` for
completeness until official calendar, pagination termination, and interval
evidence are supplied.

`stage_official_nav_history.py` is an offline adapter for this evidence layer.
It verifies each retained response body hash, requires an official detail-page
inception date plus a non-`UNKNOWN` detail locator at or before the fixed
cutoff (`2021-08-05` by default), and rejects younger or unproven targets
before staging their rows. Its temporary
CSV has exactly `date,unit_nav,acc_nav`; it preserves source order and never
fills, sorts, repairs, or promotes values. All outputs must be under a new
`D:\tmp` root. Missing official transport, coverage, as-of, or license records
remain explicit `UNKNOWN` diagnostics.

For a follow-up round, selection must happen before the new manifest is
fetched: select from the prior round's frozen homepage observations, pass the
selected JSON to \`build_round_manifest.py --extra-route-file\`, then fetch and
assemble the new round. Never select candidates from an unfetched or mutable
manifest.

After changing structured parsing or claim-gap assembly, run
`rtk python .agents\skills\official-evidence-source\scripts\test_assemble_official_records.py`
and `quick_validate.py` for this Skill before relying on a new round.

The first helper fails closed on a changed or duplicate target list and writes
the exact code/name/manager/domain scope. The second helper is a single
read-only GET runner plus a no-network recorder for dynamic routes: it sends
no cookies or credentials, follows redirects
only to hosts already present in the manifest, omits response-cookie headers
from artifacts, and hashes the exact saved body. Use one immutable manifest per
round; if new routes are discovered, create a new round rather than editing
the old manifest.

### 2. Use the source hierarchy

For each target, check in this order unless authorization is narrower:

1. Official fund-manager pages or same-origin official interfaces.
2. CSRC/public regulatory disclosure pages.
3. Legal publisher pages directly linked by an official source.
4. Aggregators only as labeled transport or comparison evidence, never as
   proof of official semantics or license.

Separate dynamic page shells from their data requests. A header, `暂无数据`,
empty response, or HTTP 200 error body is an interface observation, not
historical completeness or official no-event proof.

When a public official page loads a static JSON catalog, freeze the exact
same-origin GET in a new round. A JSON key/value such as
`searchFundKeyDataStr['[CODE]official name/class'] = 'CODE'` is a usable
target-binding component only when the JSON path, decoded body, URL, and hash
are retained. It can support code/name/share-class components; it does not
silently supply a manager name from the domain or from the frozen catalog
expectation. Keep a separate manager-page locator, and leave strict identity
`UNKNOWN` until the manager is bound in the same target object or a separate
official mapping explicitly maps it to that code.

For a successful \`fund_catalog_candidate\`, the assembler may inspect only a
target-local JSON object (including a code-keyed object), an embedded local
JavaScript object, or one HTML table/list row. Code, observed name, and an
explicit share-class marker must occur in that same local unit. Never combine
fields from different objects, rows, or a page-wide text window. A manager
closes the remaining identity component only when its legal name is in that
same object or row; a numeric manager ID, manager lookup table, homepage
footer, or host name remains \`UNKNOWN\`. The raw catalog stays the source
artifact; only its bounded binding summary belongs in the derived payload
index.

For an official page that explicitly binds a same-origin JSON series to chart
arrays, retain the page body and the JSON body together. In the ChinaAMC
pattern, `ShowData` is the date array, `danweijingzhiName` is the unit-NAV
array, and `leijiJingzhiName` is the cumulative-NAV array; the assembler may
record those exact key locators and the observed interval from `zoust_all.js`.
The `yjzoust_all.js` performance series (`Ljfezzl`/`JiZhunName`) is not NAV,
and shorter range endpoints must not be summed as additional coverage.
An explicit currency label such as `(人民币)` may serve as the observed
share-class label only when it is bound to the target code/name; it does not
replace an expected A/C class or resolve an ambiguous page.

If page JavaScript declares a POST/login/form data request, record the method,
URL, and `DYNAMIC_ENDPOINT_NOT_CALLED` gap. Do not replay POST, infer data
from the static shell, or turn a GET 200 application-error JSON body into a
successful target response. A separately authorized GET observation of that
route may be retained as a transport/application-error observation only.

When an official page exposes a same-origin download `href`, freeze that exact
GET route in a new round. Do not replay a nearby POST endpoint merely because
it appears in the same JavaScript bundle. Preserve the downloaded bytes as the
source artifact. The assembler may perform a read-only structural audit of
official JSON, legacy XLS, or OOXML XLSX downloads, but it must never rewrite,
sort, fill, or promote their rows. For XLS/XLSX, retain sheet, header, raw
field-label, row-count, and observed date-bound locators; these bounds remain
`completeness_status=UNKNOWN` unless pagination, termination, calendar, and
completeness evidence is independently captured.

An official detail page may also declare an exact same-origin `GET` that
returns an HTML NAV fragment rather than JSON or a file. Freeze that exact
URL as a bounded `historical_nav_candidate`, retaining the detail-route ID,
source locator, method, final host, raw body, and SHA-256. For example, when a
frozen 国富 detail body maps `getnavdatalist` to the same-origin
`jjlbload?fundCode=...&fundType=...&page=...` route, the route itself is a
reusable discovery result; do not substitute the declared dynamic `POST`
endpoint. Run a local table parser that requires one table-local header row
containing recognized date, unit-NAV, or cumulative-NAV labels. Record exact
header labels, table/header/column locators, parse status, and date rows only
from that table. Do not use page-wide text or neighboring tables to fill
missing fields. Emit the observed interval as `completeness_status=UNKNOWN`:
a page number and ten parsed rows do not prove pagination termination,
calendar completeness, event coverage, or historical as-of availability.
When a page keeps the header and body in explicitly paired tables (for
example, matching `id`/`id_1` or `table-head`/`table-cont` markers), the local
parser may pair those tables and retain each raw date/NAV cell with both table
locators. If JavaScript exposes literal `totalPage/currentPage` assignments,
retain their assignment locators. If the page form declares POST pagination
such as `pageIndex`, retain the method/action/parameter and mark
`DYNAMIC_ENDPOINT_NOT_CALLED`; do not turn that boundary into a GET route or
claim termination. Event and publication GET pages may be parsed into
target-local rows, but an empty event page remains
`NO_EVENT_OBSERVED_IN_INTERFACE`, never official no-event proof.

In `NO_BROWSER_GET_ONLY` mode, distinguish `BROWSER_BLOCKED` from a failed
official route. A successful home page proves host reachability only. Do not
turn a manager home page, a status-only `HEAD`, a redirect, or a generic
search result into fund identity evidence unless the frozen body contains the
target code/name and the locator is recorded. Classify exhausted HTTP
responses as `HTTP_ERROR` and preserve the final status code/URL; reserve
`TRANSPORT_ERROR` for DNS, TLS, timeout, redirect, or other transport
failures.

Do not initialize Browser. Retain the round-level blocker in
`browser.blocker`, classify it as `BROWSER_BLOCKED`, and do not label an
official route as failed because Browser was not used. Use only the already
allowlisted no-login GET routes permitted by the manifest.

### 3. Capture evidence by claim

Capture the smallest artifact that proves each claim and retain its locator:

- identity: code, legal fund name, explicitly observed share class, manager,
  and official mapping. A catalog suffix is only an expected-class hint;
  require an official class label such as `A类人民币份额`, `C类人民币份额`,
  `人民币A`, or `人民币（A类）` bound to the target code. If a page lists
  multiple classes without a target-code binding, keep identity `UNKNOWN`.
  When a page exposes a target-code DOM selector such as `data-id=<code>`,
  restrict class extraction to that local element and ignore neighboring
  currency classes; do not reduce `C类人民币` and `C类美元` to a single
  page-level `C` claim.
  For a static official code/name catalog, record the components separately;
  do not mark strict identity `PASS` when the manager is only found in a
  homepage footer or inferred from the host.
- field semantics: exact raw HTML label, JSON key, or spreadsheet header and
  its official unit/acc/adjusted meaning. For the strict unit-NAV audit,
  `份额净值(元)`/`单位净值(元)` or an equivalent explicit unit-NAV key is
  required for `field_semantics=PASS`; `份额累计净值(元)` alone is recorded as
  `acc_nav` but remains `UNKNOWN` for strict field readiness. Neither field
  closes identity or completeness;
- as-of: publication/first-visible time, availability rule, revision policy,
  and checks showing visible NAV precedes the decision/signal date;
- coverage: historical start/end, pagination termination, observation calendar,
  event/withdrawal/split coverage, and completeness limits;
- license: retention, research-use, and redistribution terms or permission.

For event or no-event claims, cover the full target interval and pagination
boundary. A sample page or zero rows from one response is only
`NO_EVENT_OBSERVED_IN_INTERFACE`, never `NO_EVENT_OFFICIALLY_ESTABLISHED`.

### 4. Write the offline evidence index

Use [`references/official_record_schema.md`](references/official_record_schema.md).
Write an official record or explicit `UNKNOWN` for every target. Keep supplier
transport separate:

- Never replace `public_aggregator` with `official` in a sidecar.
- Never treat aggregator `Data_netWorthTrend` or `Data_ACWorthTrend` as official
  field proof without an official dictionary or source statement.
- Never use retrieval time as `first_visible_datetime` or publication time.
- Never mark license `PASS` without explicit permission evidence.

Keep only declared handoff files under the evidence root, normally:

```text
D:\tmp\<round>\
  evidence\
    official_records.json
    as_of_records.json
    official_payload_records.json
    evidence_gap_log.md
  source_round_manifest.json
  sha256.txt
```

Keep raw bodies, probes, and helper scripts outside the sealed handoff area
when the receiving packet contract requires it. Never store secrets.

`official_payload_records.json` is a derived index of structured official
responses. It must point back to the exact raw body path and SHA-256, preserve
the decoded JSON text when the response is JSON, and record XLS/XLSX
sheet/header locators and observed row/date bounds when the response is a
spreadsheet. The `official_nav_download_candidate` scope is eligible for this
structural audit. If the XLS/XLSX parser is unavailable or fails, retain the
raw body and leave the structured claims `UNKNOWN`.
Those observed bounds are not a coverage PASS unless pagination, termination,
calendar, and completeness evidence are separately established.

For an incomplete round, still emit one record per target. Use a claim-level
status object such as `identity`, `field_semantics`, `as_of`, `coverage`, and
`license`, each set to `PASS`, `FAIL`, or `UNKNOWN`, and link every
`UNKNOWN` to an observation ID or an explicit blocker. A source-level
`HTTP 200` does not change a target-level claim. The assembler also emits a
`claim_gap_assessment` object with eligible scopes, observed candidate route
IDs, explicit blockers, `stop_before_retry`, and one minimum next action. It is
triage metadata only and must never upgrade `claim_status`.

### 5. Compare and hand off

Before a follow-up round, compare target-level evidence fingerprints, field
locators, final hosts, coverage, and failure reasons. A larger row count is not
an improvement if provenance or as-of proof is weaker.

Hand records to `$adjusted-nav-evidence` for packet validation or to the offline
`scripts/audit_nav_truth.py` flow for research-only truth audit. The handoff is
not source approval; retain `research_only=true`,
`BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
`optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false`.

The offline truth audit accepts an optional `--coverage-records` input. A
coverage `PASS` requires explicit official calendar evidence, exact pagination
termination (`1..N`, or an explicitly evidenced single page), and official
coverage bounds/locator. Without those records, a mechanically clean local
series remains `coverage=UNKNOWN`; weekends, holidays, and missing rows are
never filled or inferred.

## Stop states

Use one explicit state per round:

- `OFFICIAL_EVIDENCE_ROUND_COMPLETE` — artifacts and hashes were captured;
  later review is still required.
- `PARTIAL_OFFICIAL_EVIDENCE` — some target claims remain `UNKNOWN`.
- `BROWSER_OR_TRANSPORT_BLOCKED` — no authorized route produced the needed
  observation.
- `CREDENTIAL_OR_LICENSE_REQUIRED` — the next proof requires a human, account,
  paid entitlement, or permission.
- `DISCOVERY_EXHAUSTED_NOT_READY` — bounded authorized routes did not close the
  required proof.
- `BLOCKED_INSUFFICIENT_AUTHORIZATION` — scope or retention permission is
  missing.

Never convert a stop state into source approval or a Gate change.

## Handoff report

Report temp roots, authorization/scope, target manifest hash, per-target claim
status and `claim_gap_assessment`, selected artifact hashes,
URL/final-host/status/locator fields, browser or transport blockers,
license/credential gaps, round comparison, repository writes (must be none),
and the exact next bounded action.

## Anti-patterns

- Copying or installing the Skill globally or running outside this repository.
- Crawling arbitrary domains or retrying without a fixed budget.
- Mutating an immutable manifest after a new route is discovered.
- Treating an API query code, download filename, or URL path as official
  identity without a target-bound code/name/share-class/manager observation.
- Re-serializing JSON/XLS and calling the normalized copy the source body.
- Treating an observed XLS row range or a single export as complete history.
- Treating an aggregator response, HTTP 200, or stable hash as official proof.
- Treating a current empty page as historical no-event evidence.
- Filling dates, NAV values, source metadata, or license terms.
- Starting or recovering Browser, switching to Chrome, reading
  cookies/credentials, or bypassing browser/login boundaries.
- Calling a research handoff “approved”, “credible alpha”, or
  “production-ready”.
