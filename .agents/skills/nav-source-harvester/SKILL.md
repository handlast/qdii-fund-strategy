---
name: nav-source-harvester
description: Run bounded NAV source-harvest rounds for Chinese public funds and QDII research, covering deterministic fetching and retries, response hashing, deduplication, and immutable-round comparison, and refresh already-approved NAV files (data/historical/nav) with the approved source. Use for transport-level collection coverage and reproducibility, to prepare source-approval material for human confirmation, and for approved-source incremental NAV refresh; do not use it to decide adjusted-NAV semantics, assemble or pre-admit evidence packets, approve sources, change Gate state, or authorize production.
---

# NAV Source Harvester

Build a growing, auditable NAV source pool through bounded, repeatable harvest
rounds. This skill improves collection quality and operational efficiency; it
never improves a research score by weakening evidence or changing a factor,
return basis, timing rule, or admission threshold.

This skill owns the bounded intake and transport-comparison loop before
semantic review. Hand off adjusted-NAV semantics, event coverage, evidence
packet layout/validation, and discovery verdicts to the explicit
`$adjusted-nav-evidence` skill; this skill does not make those decisions.

## Non-negotiable boundaries

- Require an explicit target manifest. Do not crawl arbitrary domains or run an
  unbounded daemon. One invocation is one bounded round with a fixed target
  list, timeout, retry budget, and output root.
- Write raw responses, logs, and manifests only below a dated `D:\tmp\...`
  root. Never write harvested data to `data/**`, `results/**`, a trading
  database, or a production source path.
- Use browser/session inspection first when the task requires an interactive
  page. If no usable browser session exists, use only bounded no-login `HEAD`
  or `GET` requests to already-known in-scope URLs. Do not submit forms, read
  cookies, inspect credential stores, or bypass login.
- Treat public reachability as separate from license, redistribution rights,
  and source approval. A fetched response is evidence, not an admitted source.
- Preserve raw field names and source-declared semantics. Do not relabel or
  promote `unit_nav`, `acc_nav`, or `adjusted_nav`; hand adjusted-NAV meaning
  and event coverage to `$adjusted-nav-evidence`.
- Record facts with URL/frozen path, status, final host, retrieval time, field
  locus, and SHA-256. Record unsupported claims as `UNKNOWN`.
- Preserve strict as-of semantics. A file retrieved today does not prove that
  its values were visible or usable on an historical signal date.
- Keep `research_only=true`, `gate_unlock=false`,
  `production_allowed=false`; do not unlock a Gate, enable shadow, or start
  trading as a result of a harvest.

## Local offline-audit handoff

When the required NAV bytes already exist locally and the current scope does
not require a network round, hand off to the repository's offline
`scripts/audit_nav_truth.py` flow instead of starting a fetcher. Pass an
explicit fixed code list (or the frozen cohort JSON via `--target-list`; its
`selected_codes` are accepted) and write its audit artifacts only below
`D:\tmp`. Never infer the target set from every CSV in a staging directory
when the directory contains extra diagnostic files.
Do not supply absent official, transport, or as-of records merely to make a
category pass. The audit is a local evidence-gap diagnostic: it must preserve
the separation of transport, identity, field semantics, as-of, coverage,
hash, and license statuses; keep `unit_nav`, `acc_nav`, and `adjusted_nav`
distinct; and retain `research_only=true`, `gate_unlock=false`, and
`production_allowed=false`. This handoff does not assemble or pre-admit an
evidence packet, approve a source, change a Gate, authorize optimization, or
authorize production. Record the audit output directory, input/result hashes,
target set, and remaining gaps in project memory.

## Input contract

Prepare a JSON target manifest with a stable `run_id`, declared scope, and
explicit targets. Each target must include `target_id`, `fund_code`,
`source_kind`, `source_id`, and a known `url`; include `allowed_hosts` when a
redirect must be constrained. When a known official route has several finite
path variants, add an ordered `url_candidates` list (maximum eight URLs per
target). Candidates must stay on the declared host allowlist, be justified in
the round ledger, and never be generated from arbitrary crawling. See
[harvest_manifest.md](references/harvest_manifest.md).
Optionally provide `body_reject_markers` for a known generic homepage/error
shell. These markers only control route selection; they do not prove fund
identity, field semantics, or event absence.

The manifest preflight is part of the bounded round: `scope` must be either
`discovery_only` or `packet_preparation`, and an invalid `interface_parser`
schema is rejected before the first request. For JSON interfaces, keep the
field map explicit. For JavaScript interfaces, declare only identifier-shaped
assignments and JSON-compatible literals; do not broaden the parser to execute
JavaScript. The selected body SHA-256 is computed before parsing, and a caller-
supplied hash that does not match produces `RESPONSE_HASH_MISMATCH` with no
observations.

Sort targets by `target_id` before processing. Reject duplicate IDs, embedded
URL credentials, unsupported schemes, missing fund codes, and missing source
identity before any network request. Keep the original manifest immutable and
hash it before the round starts.

### Declared JavaScript assignment interfaces

Some known public fund routes return JavaScript source rather than a JSON
document. Do not treat a `200` response as JSON automatically, execute the
response, or use a general JavaScript interpreter. For a known, finite route,
declare the static assignment layout in that target's `interface_parser`:

```json
{
  "interface_parser": {
    "format": "javascript_assignments",
    "fund_code_assignment": "fS_code",
    "array_field_map": {
      "Data_netWorthTrend": {
        "nav_field": "unit_nav",
        "date_field": "x",
        "value_field": "y"
      },
      "Data_ACWorthTrend": {
        "nav_field": "acc_nav",
        "date_index": 0,
        "value_index": 1
      }
    }
  }
}
```

The harvester reads only JSON-compatible literals after the declared
`var`/`let`/`const` assignment. Object rows use `date_field` and `value_field`;
tuple rows use `date_index` and `value_index`. A numeric `x` timestamp is
normalized from milliseconds (or seconds when unambiguous) to a UTC calendar
date, while the raw date and assignment path remain in each observation. This
normalization is transport parsing only: it does not prove valuation-date,
publication-time, historical as-of, coverage, or license semantics.

For the Eastmoney `pingzhongdata/{fund_code}.js` route, the frozen mapping above
keeps `Data_netWorthTrend` as `unit_nav` and `Data_ACWorthTrend` as `acc_nav`.
Neither name may be inferred or promoted to `adjusted_nav`; adjusted-NAV
meaning and event coverage remain with `$adjusted-nav-evidence`. Emit
`INTERFACE_EXPLICIT_OBSERVED` only after the declared fund-code assignment
matches the target and at least one mapped row has a parseable date and value.
Missing assignments, invalid literals, non-array values, target-code mismatch,
or rows without valid date/value pairs remain parser failures or non-observed
statuses and must stay visible in the gap log.

Each parser result also records whether the selected body hash was
`VERIFIED`/`COMPUTED`/`MISMATCH` and counts observations by raw NAV field. These
are provenance diagnostics only. They do not turn a `unit_nav` or `acc_nav`
observation into `adjusted_nav`, and they do not authorize CSV staging or
admission.

## Bounded harvest workflow

1. **Freeze scope.** Record the target codes, parent/share-class relationship,
   NAV field requested, source class, permitted hosts, retrieval budget, and
   whether the round is discovery-only or a transport retry. Read the repo
   `AGENTS.md` and current project memory before touching the repository.
 2. **Rank routes.** Try manager/CSRC official routes first, then documented
   vendor public/application routes, and aggregators only as secondary
   identity or sample evidence. Do not turn a supplier field into an official
   field without a dictionary or frozen export.
 3. **Fetch deterministically.** Use a bounded sequential fetcher for the
    explicit URL list. For a target with `url_candidates`, try the declared
    candidates in order and stop at the first body-bearing response whose final
    host passes the allowlist check; retain the complete candidate-attempt trail.
    When `allowed_hosts` is declared, every candidate host must pass it before
    any request is made, and the final redirect host must pass it again. Apply a
    small retry/backoff budget only to transient transport failures and 429/5xx
    responses. Save only the selected body bytes and a minimal metadata record;
    failed HTTP/error/redirect bodies are discarded even when a server returned
    a body. Never save response headers wholesale because they may contain
    `Set-Cookie` or other session material. Record final host and reject an
    unexpected host instead of silently merging it. A 200 WAF/challenge page is
    a transport result, not an identity or field-semantics proof; classify it in
    the parser/gap log.
 4. **Parse for provenance without promotion.** Preserve raw bytes and
   source-declared field names with a declared parser/source mapping. Keep
   candidate fields separate, but do not infer adjusted-NAV semantics, event
   absence, or official meaning. Capture publication/available timestamps,
   date semantics, timezone, currency, source version, and transport-visible
   coverage boundaries when actually shown.
 5. **Deduplicate and compare.** Deduplicate exact bytes by SHA-256, but keep
   source identity and URL provenance per observation. Compare repeated rounds
  by manifest hash, stable evidence fingerprint, response hash, field counts,
  coverage, and failure reason;
   never select the “best” response solely because it produces more data.
   Before editing the next manifest, run the offline
   `scripts/compare_rounds.py` comparator on the current and prior fetcher
   run. Use its `next_round_actions` only to choose a finite route repair or a
   documented defer/stop decision; it is transport-only and cannot promote a
   body or change field semantics.
6. **Close the harvest status per target.** Report the selected response,
   candidate-attempt trail, final host, hashes, parser field counts, and
   missing transport metadata. Record credential/license blockers without
   deciding source admissibility or a packet verdict; hand those questions to
   `$adjusted-nav-evidence`, which owns packet sealing.
7. **Close the round.** Emit a compact scorecard: attempted/succeeded,
   transient/permanent failures, unexpected hosts, duplicate bytes, field
   coverage, missing metadata fields, and the next repair action. A blocked
   round is a valid result; do not lower the target count or transport bar.

## QDII historical-repair lane

When the bounded target is a research-only QDII history cohort, use the
repository helper `scripts/repair_qdii_history.py` after reading
[`references/qdii_repair.md`](references/qdii_repair.md). It is an
orchestrator around this harvester, not a second fetcher. The helper follows
this fixed sequence:

1. Build a finite candidate inventory from the repository's existing
   `data/fund_names.json` and `data/historical/funds_universe.csv` records.
   A code is a QDII candidate only when its recorded name explicitly contains
   `QDII` (including `QDII-FOF`); a code number, market keyword, or missing
   local CSV is never enough. The inventory is sorted deterministically and
   sliced into bounded batches of at most 50 targets.
2. Emit an immutable manifest with the Eastmoney
   `pingzhongdata/{fund_code}.js` URL, the allowlisted
   `fund.eastmoney.com` host, and the explicit JavaScript assignment map.
   `Data_netWorthTrend` is retained as the raw `unit_nav` field and
   `Data_ACWorthTrend` as the separate raw `acc_nav` field. The parser never
   executes JavaScript and never labels either field `adjusted_nav`.
3. Run one sequential `batch_fetch.py` round. Only host-checked selected
   bodies are retained. A verified response hash and an explicit target-code,
   date, raw-field, and value observation are prerequisites for staging; HTTP
   200 alone is not sufficient.
4. Create new, temporary `D:\tmp` staging files containing only
   `date,unit_nav` observations copied from the declared unit-NAV assignment.
   The staging sidecar records the response hash, field locus, and research
   controls. This is a new diagnostic artifact; it never repairs, overwrites,
   or promotes an existing `data/**` sidecar and it never includes an
   `acc_nav` or `adjusted_nav` column.
5. Apply the earliest-captured research history contract without filling dates
   or repairing rows: at least one positive finite `unit_nav` observation from
   the source response, with the first staged row equal to the earliest
   captured source date, strictly increasing and unique dates, maximum date
   gap no greater than 45 days, and a verified CSV hash. There is no hard
   five-year or 1,260-row minimum in this lane. Rejected codes and every
   reason are retained. Fewer than 50 accepted files is
   `BLOCKED_INSUFFICIENT_ACCEPTED_COHORT`; the history bar is not lowered
   further and no missing dates are inferred.
6. Reuse `screen_nav_research.py`/`core.nav_research_catalog.py` for the
   deterministic cohort result, then reuse `scripts/audit_nav_truth.py` for
   the separate transport, identity, field-semantics, as-of, coverage, hash,
   and license categories. A public aggregator response may pass transport
   and hash while identity, semantics, as-of, or license remain `UNKNOWN` or
   `NOT_READY`.
7. Before another manifest change, compare the current and prior fetch runs
   with `scripts/compare_rounds.py`. A higher row count is not an improvement
   if it weakens provenance or mixes NAV bases. The helper writes all manifests,
   bodies, staging files, audits, and comparison artifacts only below the
   caller-provided dated `D:\tmp` root.

For multiple bounded batches, pass each immutable harvester `fetch/` directory
to the helper with repeatable `--reuse-fetch-run` arguments. Before staging,
the helper revalidates the run controls and every successful record's
`body_path`, byte count, and SHA-256 against `fetch_records.json`; missing,
tampered, path-escaping, or duplicate-code inputs fail closed. This is a
no-refetch consolidation step and leaves the input rounds unchanged. The
complete command and required round comparison are in
[`references/qdii_repair.md`](references/qdii_repair.md).

The lane's completion statement is therefore two-dimensional: it may report
`research_only_cohort_count >= 50` while strict source readiness remains below
50. Neither result permits adjusted-NAV approval, optimization, shadow,
production, or Gate unlock. The required controls remain
`research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
`optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false`.

## Source-approval preparation lane

When a research pipeline is blocked on NAV source identity (for example
`scripts/ic_all_sources.py` raises `missing NAV source identity/version
metadata`), prepare a human-approvable source-identity packet instead of
weakening the Gate:

1. **Recover the strongest candidate from repository code.** Match the NAV
   CSV column layout to its writer, then to the writer's fetcher and
   interface. Full procedure and the known repository state are in
   [`references/source_approval_prep.md`](references/source_approval_prep.md).
   The recovered candidate is evidence for the human, not proof and not a
   self-approval.
2. **Get explicit human confirmation of the source facts before any write.**
   Never invent a `source_id`; never approve a source yourself. If the human
   supplies a different real source, correct the declaration first.
3. **Write only through `core.data_fetcher.write_nav_metadata_sidecar`** with
   the smallest scope first (the funds the blocked pipeline actually uses).
   Default dry-run; explicit `--write` only after confirmation.
4. **Keep the Gate untouched.** Sidecars stay `research_only=true`,
   `gate_status=BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
   `production_allowed=false`, `adjusted_nav_semantics_proven=false`; only
   the `source_*` identity fields and approval/evidence status change.
5. **Verify read-only** with `scripts/verify_nav_sidecars.py`, then re-run
   the blocked pipeline; record unchanged CSV SHA-256 and changed sidecar
   fields.

## Approved-source refresh lane

When the NAV pool consumed by research pipelines is stale (for example the
approved 198-fund pool still ends weeks ago) and the source is already
human-approved (log H of `logs/2026-08-16_factor_registry_review.md`
confirmed `akshare_fund_open_fund_info_em`), refresh the approved pool
directly instead of starting a new approval cycle:

1. **Diagnose first, read-only.** Run
   `python scripts/refresh_approved_nav.py --dry-run`; it reports the
   per-fund last-date distribution (for example
   `{2026-06-26: 153, 2026-07-31: 43}`) and the approved-pool size. A pool
   ending weeks ago is stale; a pool ending yesterday may still be fine.
2. **Refresh with the approved source only.** `python
   scripts/refresh_approved_nav.py` fetches full unit-NAV history per fund
   through `core.data_fetcher.fetch_fund_nav_from_akshare` with the same
   `source_id`/`source_version` already approved, merges by date
   (append-only, same-date keeps the new value, never deletes rows), keeps
   the existing source sidecar, validates every frame with
   `core.metrics.validate_nav_dataframe`, and writes only on success with
   bounded adaptive concurrency (8 workers, one retry round). Options:
   `--dry-run`, `--limit N` (smoke), `--log-file PATH` (background runs).
3. **Verify freshness and forward-gate impact.** After refresh, check the
   new last-date distribution and how many trading days now follow the
   newest month-end. The no-lookahead guard in
   `scripts/tsfresh_asof_snapshots.monthly_dates_with_forward` only admits a
   month-end T once NAV covers T+20 trading days; a refresh that stops short
   of that does not change the tsfresh accumulation and no orchestration
   rerun is needed (see `scripts/update_tsfresh_oos.py`).
4. **Keep provenance intact.** Only the approved source may be used; a write
   never changes `source_*` identity, never labels `acc_nav`/`adjusted_nav`
   semantics, and never touches the Gate
   (`research_only=true`, `BACKTEST_CREDIBILITY_BLOCKED`,
   `production_allowed=false`). Failed funds are left untouched.

Full playbook and the measured run (2026-08-18: 198/198 in 1.8 minutes,
pool advanced to 2026-08-17) are in
[`references/approved_nav_refresh.md`](references/approved_nav_refresh.md).


## Latency and stall handling

Treat a slow round as an operational observation, not as permission to weaken
the evidence bar or increase concurrency. Classify the delay before taking a
repair action:

- **Transport stall:** target attempts stop completing, timeout/retry events
  increase, or no selected body is produced. Keep the fixed target list and
  retry budget; stop after the declared per-target budget and record the
  failure. Do not retry the whole round indefinitely.
- **Local processing delay:** the fetch round is complete, but body
  re-hashing, observation parsing, staging, screening, or offline audit is
  still processing. Do not refetch. Reuse the immutable `fetch/` directory in
  a new `D:\tmp` output root, and keep this delay separate from source
  transport success.

Every round handoff should record elapsed seconds for `fetch`, body/hash
verification, staging, screening, truth audit, and total runtime, together
with target count, retained body bytes, and parsed observation count. A
`no_progress` marker must include the last completed target/phase and the
active timeout/retry budget. This makes a slow local parse distinguishable from
an unavailable endpoint and prevents duplicate network work.

Use these bounded optimizations in order:

1. Reuse an already completed immutable fetch run before making another
   request; verify its body paths and hashes first.
2. Keep fetch batches at or below 50 targets and process only the accepted
   staging files during screening/audit; do not load unrelated repository
   history into the round.
3. Prefer one sequential retry pass with a small backoff over higher
   concurrency. If a route remains slow, compare the round and repair only a
   finite target subset.
4. Use focused parser/contract tests and `py_compile` for the harvest change;
   a full repository test run is a separate verification job and is not a
   transport-health signal.

If a local phase exceeds its recorded baseline, preserve the partial diagnostic
artifacts and record the phase/input-size pair before changing code. Do not
delete immutable bodies, silently rerun a completed round, lower the cohort
bar, or change `research_only`/Gate controls to make the run appear faster.

## Continuous improvement loop

Run repeated bounded rounds, not uncontrolled continuous scraping. For each
next round:

- Fix the largest observed operational gap first: endpoint status, parser
  coverage, source identity, date/as-of metadata, or duplicate handling.
- If a route repair needs several known URL variants, add an ordered bounded
  `url_candidates` list and compare candidate-attempt trails; do not replace a
  missing route with a site-wide crawler.
- Add a source only with a documented reason, expected field mapping, and
  allowed host; preserve the old candidate for comparison.
- Prefer conditional retrieval, stable pagination, deterministic ordering, and
  cached immutable bodies over higher concurrency. Respect robots, rate
  limits, terms, and server load.
- Add a small fixture or regression assertion before changing a parser. Old
  response hashes and field counts must remain explainable after the change.
   - Compare rounds with an append-only run ledger. A higher success count is not
   an improvement if it admits weaker provenance, mixes NAV bases, or loses
   as-of information. Use the fetcher's transport-only scorecard for route,
   retry, host, body-rejection, duplicate, and selected-index comparisons; its
   stable evidence fingerprint excludes retrieval timestamps and retry-count
   noise. It does not claim field semantics or historical as-of coverage until
   a parser/review step supplies them. Use
   `references/round_comparison.md` and `scripts/compare_rounds.py` to make
   per-target transitions and the next bounded action explicit before another
   round.
- When the official-evidence assembler emits `route_strategy=TRY_UNTRIED_SCOPE`,
  freeze one route in its `next_route_scope` for the next immutable round and
  do not retry its `no_progress_route_ids` for the same claim. Treat
  `STOP_NO_UNTRIED_SCOPE` and `STOP_AT_BOUNDARY` as a documented not-ready or
  authorization handoff, not as a reason to repeat the route or broaden the
  crawl.
- Stop and escalate when the next improvement requires credentials, a paid
  license, an undocumented endpoint, a new legal basis, or a source-semantic
  judgment. Mark it `CREDENTIAL_OR_LICENSE_REQUIRED` or `NOT_READY`.

See [iteration_scorecard.md](references/iteration_scorecard.md) for the
metrics and promotion rules.
See [round_comparison.md](references/round_comparison.md) for the offline
round comparator and action-plan contract.
See [body_retention.md](references/body_retention.md) when deciding whether a
response body is necessary for later review or should be discarded.

## Output states

Use exactly one non-approving state for the round:

- `HARVEST_COMPLETED_NO_ADMISSION` — bounded fetch and hashing completed;
  evidence still needs review.
- `PARTIAL_HARVEST_REPAIR_PENDING` — some targets succeeded, but required
  fields, coverage, or source identity remain incomplete.
- `CREDENTIAL_OR_LICENSE_REQUIRED` — the next useful step requires a human,
  account, paid entitlement, or license evidence.
- `DISCOVERY_EXHAUSTED_NOT_READY` — the bounded routes reviewed for this scope
  did not close the critical proof.
- `BLOCKED_INSUFFICIENT_INPUT` — target manifest, source identity, or required
  scope is missing.
- `SOURCE_APPROVAL_PREPARED_AWAITING_HUMAN` — source-identity packet and
  dry-run preview are ready; the write is blocked on human confirmation of
  the source facts.

Every state must retain `research_only=true`, `gate_unlock=false`,
`optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false`. None of these states means source approval,
`ADMISSIBLE_FOR_SOURCE_REVIEW`, Gate unlock, alpha, or production
authorization.

## Handoff checklist

Report the temp root, input manifest hash, stable evidence fingerprint,
per-target status, candidate-attempt trail, selected response hashes, final hosts, parser-field/transport-coverage gaps, license
and credential flags, retry budget, comparator output/hash and its next-round
action plan, round-to-round comparison, repository
writes (must be empty), hash verification status, raw NAV field counts,
phase elapsed times, retained body bytes, parsed observation count, and any
`no_progress` marker,
`research_only`, Gate, optimization, shadow, and production flags, and the
exact next bounded action. When the source-approval preparation lane ran,
also report the packet path, candidate source declaration, human
confirmation status, and dry-run preview. If adjusted-NAV or
event evidence is in scope, hand off to `adjusted-nav-evidence` and run its
packet validator rather than creating a second packet format here.
