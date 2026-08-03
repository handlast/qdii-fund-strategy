---
name: nav-source-harvester
description: Run bounded NAV source-harvest rounds for Chinese public funds and QDII research, covering deterministic fetching and retries, response hashing, deduplication, and immutable-round comparison. Use for transport-level collection coverage and reproducibility; do not use it to decide adjusted-NAV semantics, assemble or pre-admit evidence packets, approve sources, change Gate state, or authorize production.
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

Sort targets by `target_id` before processing. Reject duplicate IDs, embedded
URL credentials, unsupported schemes, missing fund codes, and missing source
identity before any network request. Keep the original manifest immutable and
hash it before the round starts.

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

None of these states means source approval, `ADMISSIBLE_FOR_SOURCE_REVIEW`,
Gate unlock, alpha, or production authorization.

## Handoff checklist

Report the temp root, input manifest hash, stable evidence fingerprint,
per-target status, candidate-attempt trail, selected response hashes, final hosts, parser-field/transport-coverage gaps, license
and credential flags, retry budget, comparator output/hash and its next-round
action plan, round-to-round comparison, repository
writes (must be empty), and the exact next bounded action. If adjusted-NAV or
event evidence is in scope, hand off to `adjusted-nav-evidence` and run its
packet validator rather than creating a second packet format here.
