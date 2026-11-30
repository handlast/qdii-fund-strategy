# Harvest iteration scorecard

Compare each round against the prior manifest and response hashes. Keep this
scorecard operational; it is not a research-performance score.

## Required counters

- target count and attempted count
- HTTP success, transient failure, permanent failure, timeout, and host-reject
  counts
- exact-byte duplicate count and unique response count
- target count with candidate fallback, candidate attempts by outcome, and
  selected route index
- HTTP-200 body-route rejections (generic error page, homepage shell, or WAF
  challenge) and the next bounded route repair
- targets with explicit source identity/version
- targets with explicit currency, timezone, date semantics, and
  publication/available-time evidence
- targets with distinct `unit_nav`, `acc_nav`, or explicitly proven
  `adjusted_nav` semantics
- targets with complete stated coverage and unresolved as-of gaps
- input manifest hash and per-response body SHA-256 values
- selected-body hash verification status and parser observation counts by raw
  NAV field; a mismatch is a parser gap, not a successful observation

The bundled fetcher records the transport counters under
`run_manifest.json.scorecard`, including `candidate_attempts_by_outcome`,
`selected_route_index_counts`, `http_status_counts`,
`http_200_body_route_rejection_count`, `unexpected_host_candidate_count`,
`exact_body_duplicate_count`, and `unique_response_count`. The scorecard is
not a parser result: `field_semantics_status` and `as_of_coverage_status`
remain explicit `NOT_PARSED_BY_TRANSPORT_HELPER` values until a later review
step supplies those facts.
The round controls must also remain explicit: `research_only=true`,
`gate_unlock=false`, `optimization_allowed=false`, `shadow_allowed=false`, and
`production_allowed=false`.

For repeated rounds, run `scripts/compare_rounds.py` after the fetcher. Its
output is an offline transport comparison, not an admission result. Review
`transition_counts`, `current_failure_class_counts`, `scorecard_delta`, and
`next_round_actions` before changing the manifest. The comparator ignores
retrieval timestamps and retry-count noise, but keeps route, status, host,
body hash, and body-rejection outcomes.

## Improvement rule

Promote a change to the next round only when:

1. It addresses a recorded failure or coverage gap.
2. It leaves old fixture outputs and known response hashes explainable.
3. It does not widen the URL/domain scope implicitly, send a candidate outside
   its declared host allowlist, remove a required field, mix NAV bases, or
   weaken an admission state.
4. It records the new source, parser, endpoint, or retry behavior in the round
   ledger.

Prefer, in order:

1. deterministic URL/host and pagination fixes;
2. source identity and field-semantic evidence;
3. publication/as-of and coverage evidence;
4. retry/backoff, caching, and duplicate elimination;
5. only then bounded throughput improvements that respect rate limits.

Do not optimize for the number of non-empty files, the number of rows, or a
backtest metric. A response with more rows but weaker provenance is not an
improvement.

For a failure class that remains unchanged across two rounds, do not spend
another round repeating the same route without a documented transport or
candidate change. A browser/WAF or credential boundary is a stop/defer state,
not a reason to increase retries or broaden the domain.

## Stop conditions

Stop the round and report a blocker when the next action needs credentials,
paid access, an undocumented endpoint, a legal/license judgment, or a human
confirmation. Keep the previous frozen evidence intact and label the new round
`CREDENTIAL_OR_LICENSE_REQUIRED`, `DISCOVERY_EXHAUSTED_NOT_READY`, or
`NOT_READY` as appropriate.
