---
name: adjusted-nav-evidence
description: "Explicitly invoke as `$adjusted-nav-evidence` for bounded, iterative, fail-closed evidence discovery and strict research-audit handoff for Chinese public funds (especially QDII): identity, field semantics, event coverage, source identity/license, historical as-of, offline packet assembly, and pre-admission verdicts. It does not approve sources, unlock Gate, run backtests, or write production data."
---

# Adjusted NAV Evidence Discovery

## Purpose

This skill is explicit-only and project-local. Load it through
`$adjusted-nav-evidence` only for work rooted at
`.agents\skills\adjusted-nav-evidence` in the current repository; never copy or
install it under the global Codex skills directory. If the current project is
not the finance repository, report the scope mismatch and stop.

Run a **bounded, iterative** discovery / intake workflow that produces a
temp-only offline packet for later source review. “Keep searching” means start
another immutable round after comparing the previous round; it never means an
unbounded crawler or daemon. This skill does **not** approve sources, unlock
Gate, run backtests, mine factors, optimize, shadow, or write production data.

## Hard Rules

1. Read `AGENTS.md`, `docs/project_memory.md` → Current Snapshot, and existing evidence packet docs first when in the finance repo.
2. Preserve worktree: no overwrite/cleanup of unrelated dirty files; no commit/push unless explicitly authorized.
3. Default write target is a dated temp root under `D:\tmp\...`, never `data/**` or `results/**` unless the user explicitly authorizes repo writes.
4. Distinguish fields strictly:
   - `unit_nav` = 单位净值 / 基金净值 / `DWJZ` / `netValue`
   - `acc_nav` = 累计净值 / `LJJZ` / `totalNetValue`
   - `adjusted_nav` = 复权净值 / 复权单位净值 / 总回报净值 / total-return NAV only when **explicitly proven**
   - **Never** rename or treat `acc_nav` as `adjusted_nav`
5. Facts need URL / frozen path / page locus. Inferences → `UNKNOWN`.
6. Public reachability ≠ license to store/redistribute. If terms unclear, freeze discovery copies only and mark license gap.
7. No password/cookie reading; no login bypass. If a terminal requires credentials, stop at login instructions.
8. Do not claim Wind/Choice/iFinD field existence from industry lore. Without a frozen dictionary or export, field = `UNKNOWN`.
9. Verdicts never equal source approval, `ADMISSIBLE_FOR_SOURCE_REVIEW`, Gate unlock, or production authorization.
10. Browser availability is a gate, not an invitation to interact by another means. If the in-app browser is unavailable or returns no usable session, record the blocker and fail closed to read-only `HEAD`/`GET` retrieval of known official URLs only. Do not replace browser inspection with form posts, login automation, cookie jars, credential stores, or login bypass.
11. For the read-only network downgrade, prefer status-only `HEAD` or `GET` with body output and an HTTP status marker. Do not retain or inspect `Set-Cookie` headers; if a redirect response may set a session cookie, exclude that response header from the evidence packet and retain only non-credential page/script content and a status note. Never send `Cookie`, password, token, or credential headers.
12. A public redirect is usable only when the final host is the same vendor or an official/legal operating-entity host that can be identified from the page or official corporate materials. If host ownership or legal-entity continuity is uncertain, keep the path as `UNKNOWN` and do not silently merge it with the brand owner.
13. Record access flags with separate scopes: `HUMAN_APPLICATION_REQUIRED=true` means a person must submit an application, log in, register identity/authentication information, or wait for manual approval; `NO_PUBLIC_ACCESS_PATH.application_entry=false` means a public application/demo entry exists; `NO_PUBLIC_ACCESS_PATH.direct_dictionary_or_data=true` means no no-login field-dictionary or data path was found. Never use the last flag to erase a public application entry.
14. A page saying “apply for trial” is not evidence that the trial is free, has a stated duration, includes a product module, or accepts a particular institution. Mark price, term, entitlement, and unit-proof requirements `UNKNOWN` unless the official page explicitly proves them.
15. Treat a dynamic page's static `暂无数据` shell as a transport/interface observation only. If the page script requires POST, login, or an interactive request that this run is not authorized or able to perform, record `DYNAMIC_ENDPOINT_NOT_CALLED`; never convert the shell into a no-event fact.
16. Treat a public event response with no target row as `NO_EVENT_OBSERVED_IN_INTERFACE`, not as “确实无分红/拆分”. Use `NO_EVENT_OFFICIALLY_ESTABLISHED` only when an official source proves the target's full historical coverage, pagination termination, revision/as-of semantics, and event visibility window.
17. For code-sorted event pages, sparse sampling (`p1`, `p10`, …) is not coverage. Use `pageinfo` plus the first/last code on each page to locate each target code; fetch every missing page needed to cover the target interval, and record adjacent boundaries when the target code is absent. Do not claim coverage from a total-page count alone.
18. Keep supplier fields separate from adjusted NAV. An empty `unitMoney`, equal unit/acc series, an accumulated-NAV curve, or an investment objective containing “总回报” is not an adjusted-NAV formula or proof of event absence.
19. Treat each evidence search as one immutable round with a fixed target
    manifest, route list, timeout, retry budget, and `D:\tmp` output root. Do
    not expand the target set or crawl a domain because the first route failed.
20. After a round, compare evidence fingerprints, target-level coverage, field
    loci, source identity, as-of records, and failure reasons. A higher row
    count is not an improvement if provenance or as-of proof becomes weaker.
21. Prioritize unresolved gaps in this order unless the manifest documents a
    different dependency: target/share-class identity; official field
    semantics; historical publication/available/as-of; event coverage; then
    license/source-review material. Preserve `UNKNOWN` when a claim is not
    proven.
22. For bounded multi-URL transport collection, use the project-local
    `.agents/skills/nav-source-harvester` workflow when available. Keep its
    input manifest, `run_manifest.json`, `fetch_records.json`, and round
    comparison under the current `*_work/` root; treat them as transport
    provenance only. Do not duplicate its retry/crawl logic here, and do not
    promote a harvester `200`, product description, or stable fingerprint into
    adjusted-NAV semantics, historical as-of proof, source approval, or a
    packet verdict.

## When To Load References

- Packet root layout + hash contract → `references/packet_contract.md`
- Per-code official checklist + coverage columns → `references/official_check_checklist.md`
- Verdict definitions + report template → `references/verdicts_and_report.md`
- Repo-local templates (if present) → `docs/evidence_packets/akshare_adjusted_nav_candidate/`

## Workflow

### 0) Scope

Confirm:

- pilot codes and frozen-gap codes
- parent share classes if relevant
- whether this run is **discovery only**, **pre-admission review**, or **source approval** (last requires separate authorization; this skill stops before approval)

If chat has **no** user packet and task is admission-only → report `blocked` / `NOT_READY` and list required files; do not invent placeholders.

### 0a) Transport and dynamic-endpoint triage

Use this sequence before expanding the source search:

1. Attempt the requested browser/session once and record the exact initialization, TLS, login, or discovery outcome. A configuration or unavailable-session error is evidence of a transport blocker, not permission to bypass the browser.
2. If the browser is usable, inspect only the visible/in-scope page state and follow the browser skill's session rules. Do not inspect cookies or credential stores.
3. If the browser is unavailable, downgrade only to no-login `HEAD`/`GET` of already-known, in-scope manager/CSRC/Eastmoney URLs. Preserve body content and status/final-host notes only; do not retain response headers or Cookie values.
4. When a static page exposes a data-loading method, record its HTTP method and endpoint. Do not replace an unavailable POST, login, or interactive request with an improvised form submission. Mark the missing observation explicitly and continue with bounded read-only checks.
5. Put the blocker, downgrade, and residual visual/interactive risk in the final report. Do not silently present fallback transport as equivalent browser evidence.

### 1) Baseline

- `git rev-parse HEAD` and `git status --short --branch`
- Note existing dirty paths; do not clean them
- Create:
  - package root: `D:\tmp\<packet_id>\`
  - work/scratch **outside** package: `D:\tmp\<packet_id>_work\`

### 2) Local licensed terminals (no secrets)

Scan install roots, Start Menu, running processes for Wind / Choice / iFinD / CSMAR / RESSET. Record EXISTS/MISSING only. Do not open credential stores.

### 3) Free official path (required per target code)

For **each** target code, locate at least one **manager official** or **CSRC formal** reference:

1. Identity: code, name, share class, manager
2. Official NAV labels actually shown or returned
3. Whether 复权/总回报/adjusted-like terms appear
4. Whether publish time / first-visible / revision rules appear
5. Access outcome: URL + HTTP status or TLS/login block

Freeze successful public pages/API bodies under `downloads/` with stable names (`official_*`).

If a static HTML detail page is SPA-only, an **official same-origin API** that returns the code + NAV fields is acceptable when recorded as such; mark static-detail gap.

For a dynamic official page, separate the static shell from the data request. A table header or `暂无数据` placeholder is not a result until the data request has been observed. If the request is POST/login/interactive and is out of scope, record `DYNAMIC_ENDPOINT_NOT_CALLED`, its method/URL, and the remaining coverage gap.

**Language discipline:** if any required official check is missing, say
“本轮已审查的免费公开路线未闭合”,
**not** “所有免费官方路线均不能闭合”.

### 3a) Official vendor access-path discovery (read-only)

When the task is to identify a legal low-cost route to a later logged-in field-dictionary check:

1. Freeze only vendor product/home pages, official application/demo pages, same-origin linked scripts needed to explain a dynamic form, and official corporate/legal-operator pages.
2. Record the exact public URL, response status, final host after redirects, and page locus. A JavaScript shell is evidence of a workflow only; its strings are not logged-in data.
3. For each vendor, separate: public application/demo entry, actual human actions, public trial term, public price, unit-proof requirement, `HUMAN_APPLICATION_REQUIRED`, and `NO_PUBLIC_ACCESS_PATH` in both scopes defined above.
4. Rank candidates by the lowest explicitly documented cash cost and lowest human/application threshold. “Free” requires an explicit official statement; do not infer it from “trial”.
5. If a browser is unavailable, use the read-only downgrade in Hard Rules 10-11 and note the missing visual/interactive verification. Do not open the login target merely to test it.

### 4) Aggregator path (secondary only)

Eastmoney/Tiantian search + `lsjz` / `pingzhongdata` may help identity and unit/acc samples. Map:

| Raw | Meaning | Project term | adjusted? |
| --- | --- | --- | --- |
| `FSRQ` | NAV date | valuation_date | no |
| `DWJZ` | unit NAV | unit_nav | no |
| `LJJZ` | accumulated NAV | acc_nav | no |

Do not treat aggregator samples as approved adjusted_nav.

### 4a) Public event-interface audit

When the question includes dividends, splits, or the reason an accumulated series might differ from a unit series:

1. Query the allowed public event interface with an explicit year/date range, sort key, page, and type. Freeze the exact URL template, HTTP status, `pageinfo`, row count, first/last code, and target-code matches.
2. For `rank=BZDM&sort=asc`, locate each target code by code interval. Fetch missing pages until the interval containing the target is fully covered; if the target falls between page boundaries, fetch both adjacent pages and record the last/first returned codes. Do not use a few sampled pages as historical completeness.
3. Parse exact target rows. A zero match in a covered public response yields `NO_EVENT_OBSERVED_IN_INTERFACE`; it does not yield `NO_EVENT_OFFICIALLY_ESTABLISHED`. An HTTP 200 empty/error body yields `INTERFACE_UNAVAILABLE_OR_EMPTY`.
4. Apply the same distinction to `dt=8` dividend and `dt=9` split responses. A manager's current `暂无数据`/`共0页` response is also an interface observation unless the manager proves complete historical coverage and revision semantics.
5. Use `EVENT_ROW_OBSERVED` only when the response contains an exact target row with event fields. Record whether it is a supplier/aggregator observation or an official manager event; do not merge the two.

For supplier NAV scripts, record raw field names and semantics separately: `Data_netWorthTrend` → unit NAV, `Data_ACWorthTrend` → accumulated NAV, `unitMoney` → only the supplier's stated per-share distribution field, and `Data_grandTotal` → performance curves unless an official dictionary proves otherwise. Empty `unitMoney` is an unknown/empty event field, not a no-dividend proof.

### 5) Licensed vendor path

Freeze vendor **public** product/home and application/demo pages only. Rank candidates for the next human login. Field dictionaries behind login stay `UNKNOWN`. A public application page can change the next human entry without proving a source. Provide exact next-step instructions (product, menu keywords like “复权单位净值”, eight codes, terms PDF) while leaving submission, approval, and login to an authorized human.

### 5a) Offline strict truth-audit handoff (research-only)

Use this handoff when a fixed local or harvested `unit_nav` cohort must be
assessed for research readiness. It is separate from adjusted-NAV approval and
does not admit a source, unlock a Gate, or authorize optimization.

1. Keep the target list, NAV CSVs, sidecars, transport records, and evidence
   indexes immutable under a dated `D:\tmp` root. Do not repair CSVs or
   sidecars, fill dates, copy NAV values, lower the five-year/45-day/cohort
   thresholds, or write `data/**` / `results/**`.
   Pass the frozen cohort directly with `--target-list`: the offline audit
   accepts either a list of `{\"fund_code\": \"...\"}` records or the
   repository cohort shape containing `selected_codes`. Do not omit the
   target list when the staging directory contains extra diagnostic files.
2. Reuse `scripts/audit_nav_truth.py` offline with separate
   `--official-records` and `--as-of-records` inputs. Treat transport and hash
   as independent categories: a harvester `200` proves transport only.
3. For every fixed code, require an evidence-backed official record containing:
   - an allowed official source type (`official_manager`, `fund_manager`,
     `manager_official`, `csrc`, `official_csrc`, or `regulator`);
   - matching `fund_code`, official name, share class, manager, and valid
     `official_url`;
   - an explicit raw-field mapping, normally
     `Data_netWorthTrend/DWJZ -> unit_nav` and
     `Data_ACWorthTrend/LJJZ -> acc_nav`; never map `LJJZ` to `adjusted_nav`;
   - `first_visible_datetime` and a documented `revision_policy` with a
     source locator;
   - coverage-boundary/event/availability evidence and a license locator.
4. Supply `as_of` checks as a list of `signal_date` and
   `visible_nav_date`/`nav_date` pairs. Every checked visible date must be
   strictly earlier than the signal date. Retrieval time is not publication or
   as-of evidence.
5. Complete the staging metadata fields
   `source_id`, `source_family`, `source_version`, `currency`, `timezone`, and
   `date_semantics` from evidence. Preserve an actual `public_aggregator` or
   other supplier family when it is the transport source; never relabel it as
   official merely to obtain `PASS`. Keep supplier transport and official
   identity/semantics in separate records.
6. A license is `PASS` only with a permitted/verified/documented-permission
   status and a non-empty evidence URL or locator. Public reachability alone
   remains `UNKNOWN`.

The current audit implementation treats any raw date interval greater than one
calendar day as `coverage=UNKNOWN` (`CALENDAR_GAPS_NOT_EXPLAINED`), even when
the maximum gap is within 45 days. External prose about holidays or publication
calendars does not change that result because the current function does not
consume a calendar evidence record. Do not insert synthetic dates. Either use
an actually gap-free series or make a separately reviewed code/contract change
that consumes an explicit fund observation calendar, with focused tests; never
lower the threshold to force `PASS`.

Run the audit only after the evidence indexes exist, for example:

```text
rtk python scripts/audit_nav_truth.py \
  --nav-dir D:\tmp\<run>\staging \
  --transport-records D:\tmp\<run>\transport_records.json \
  --official-records D:\tmp\<run>\official_records.json \
  --as-of-records D:\tmp\<run>\as_of_records.json \
  --required-cohort-size 50 \
  --output-dir D:\tmp\<run>\truth_audit
```

Accept the research handoff only when every required category
(`transport`, `identity`, `field_semantics`, `as_of`, `coverage`, `hash`, and
`license`) is `PASS` for every target, `ready_count` equals the fixed cohort
size, and the report records its input/result hashes. Any missing proof stays
`UNKNOWN`/`NOT_READY`; even a complete research handoff remains
`research_only=true` and `BACKTEST_CREDIBILITY_BLOCKED`.

### 6) Build package (strict boundary)

Package root may contain **only**:

```text
downloads/
coverage_matrix.csv
evidence_gap_log.md
source_candidates.md
MANIFEST.json
sha256.txt
```

Move probes, `pages/`, helper scripts to `*_work/`.

### 7) Hash contract

See `references/packet_contract.md` for the seal rules.

**Prefer the bundled validator; do not improvise ad-hoc PowerShell hash checks:**

```bash
python scripts/validate_packet.py "<package_root>"
```

When invoking the project-local copy from the repository root, use its local path:

```bash
python ".agents\skills\adjusted-nav-evidence\scripts\validate_packet.py" "D:\tmp\<packet_id>"
```

The script must exit 0. It checks (see `references/packet_contract.md` for the full contract):

- root allowlist
- MANIFEST required fields: `work_scratch_root`, `authorization{date,scope,not_included}`, `target_codes{pilot,parent_reference,frozen_gaps}` (unique codes), `verdict_qualifier`, `field_discipline{unit_nav,acc_nav,adjusted_nav}`, `hash_contract` four keys, `repo_writes`, and `total_verdict` ∈ discovery set
- payload/control disjointness + filesystem closure
- payload bytes + SHA-256; path hygiene (no abs/drive/`\`/`.`/`..`)
- `sha256.txt` format/order/uniqueness (payloads then `MANIFEST.json`, no self-hash)
- `coverage_matrix.csv` required columns; `fund_code` set **exactly equals** target-code union; critical fields non-empty; `aggregator_adjusted_nav` ∈ {yes,no,UNKNOWN}; non-empty `official_artifact` must be a declared `downloads/` payload
- prints `payload/control/total`, `unmanifested`, `missing`, `mismatches`, and the external `MANIFEST.json` hash

Required outcomes:

- `payload_file_count`, `control_file_count`, `total_file_count` consistent
- `unmanifested_count = 0`, `missing_count = 0`, `mismatch_count = 0`
- report external `MANIFEST.json` SHA-256 from the script output

Regression tests (stdlib unittest):

```bash
python -B ".agents\skills\adjusted-nav-evidence\scripts\test_validate_packet.py"
```

### 8) Verdict

Choose exactly one:

| Verdict | Meaning |
| --- | --- |
| `CANDIDATE_PACKET_ASSEMBLED` | Frozen packet ready for a later pre-admission/source review; still not approved |
| `CREDENTIAL_OR_LICENSE_REQUIRED` | Source path identified; needs account/purchase/login to obtain adjusted field proof |
| `DISCOVERY_EXHAUSTED_NOT_READY` | Reasonable free official routes for this scope exhausted; critical proof still missing |
| `NOT_READY` / `blocked` | Intake materials missing or review cannot start |

Admission review outputs item PASS/FAIL/UNKNOWN and either `ADMISSIBLE_FOR_SOURCE_REVIEW` or `NOT_READY` — never silent upgrade to approved source.

### 9) Report and status

Report:

- temp roots
- per-code official checks
- coverage matrix summary
- payload/control/total/unmanifested/mismatches
- MANIFEST external hash
- worktree before/after (HEAD + no `data/**` `results/**` writes)
- public-path flags: application entry, direct no-login dictionary/data path, human application, unit-proof requirement
- browser availability and any read-only network downgrade / redirect-host decision
- transport repair trail: browser error or success, dynamic endpoint method/status, fallback boundaries, and any `DYNAMIC_ENDPOINT_NOT_CALLED` or `INTERFACE_UNAVAILABLE_OR_EMPTY` label
- per-code event coverage: target interval pages, first/last-code boundaries, exact target-row count, and the distinction between `NO_EVENT_OBSERVED_IN_INTERFACE` and `NO_EVENT_OFFICIALLY_ESTABLISHED`
- residual risks

### 9a) Repeat-and-improve loop

For a request to continue searching, use this loop and close every round
before beginning the next one:

1. Load the frozen manifest, prior packet hashes, and `evidence_gap_log.md`.
2. Select the highest-priority unresolved proof for the existing target set.
3. Add only already-known, bounded URLs or official linked paths justified in
   the round ledger. Keep the previous route for comparison.
4. Fetch/read only the permitted public content, freeze successful bodies with
   URL/locus/status/final-host/retrieval time, and classify every failure.
5. Update the packet's matrix and gap log, run the packet validator and the
   round comparison, and record the next finite action.
6. Stop the route when it produces no new proof, requires credentials/license,
   or reaches an explicit discovery stop. Do not turn a repeated unchanged
   result into a stronger verdict.

Only change this skill when a repeated round exposes a reusable procedural
failure (for example, a stable response format or a missing validation rule).
Keep round-specific facts in `D:\tmp` packet artifacts, not in the skill body.

Execution agent max status: `finalized`. Only orchestrator may `accepted`.

## Anti-Patterns

- Inferring adjusted_nav because DWJZ equals LJJZ on recent rows
- Calling free public “complete” when any target code lacks official identity + NAV-field check
- Treating a public “trial” button as proof of free price, duration, entitlement, or no manual review
- Treating a public application page as direct no-login field-dictionary/data access
- Following an official-looking redirect or subdomain without checking final-host/legal-operator identity
- Reading or retaining `Set-Cookie`/credential headers during a read-only fallback
- Submitting forms or opening login targets merely because the browser is unavailable
- Treating a static `暂无数据` shell or a manager's current `共0页` response as complete no-event history
- Sampling only `p1`, `p10`, or filtered-type pages and calling the target event history complete
- Treating equal unit/acc values, empty `unitMoney`, or “总回报最大化” investment text as adjusted NAV
- Putting probes/scripts inside the sealed package root
- Hashing `sha256.txt` into itself
- Updating `project_memory.md` unless the user/orchestrator authorizes a memory cutpoint
- Running checkers/pytest/backtests as a substitute for evidence

## Minimal Success Criteria

A discovery run is complete only when:

1. Every scoped code has an official check row (or explicit UNKNOWN with URL/error)
2. Field discipline is enforced in matrix/notes
3. Package boundary + hash contract validate via `scripts/validate_packet.py` (exit 0)
4. Verdict + qualifier are explicit and non-approving
5. Repo worktree remains free of unauthorized content writes
6. For vendor access tasks, public application/demo paths, human actions, price/term/unit-proof unknowns, and both access-path flags are explicit.
7. For event claims, every scoped target has a recorded code-interval coverage check and an explicit event/interface/no-event label; no interface observation is silently upgraded to official no-event.
