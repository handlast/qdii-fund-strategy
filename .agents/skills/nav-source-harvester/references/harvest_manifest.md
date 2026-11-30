# Harvest manifest contract

Keep this file as the input to one bounded harvest round. It is a request
manifest, not an admission decision.

```json
{
  "run_id": "nav_sources_20260802_r01",
  "scope": "discovery_only",
  "return_basis_requested": "unit_nav_unadjusted_research_only",
  "max_targets": 50,
  "targets": [
    {
      "target_id": "012922:manager_public_nav",
      "fund_code": "012922",
      "share_class": "UNKNOWN",
      "source_kind": "manager_official",
      "source_id": "manager.example.public_nav",
      "url": "https://example.invalid/fund/012922/nav",
      "url_candidates": [
        "https://example.invalid/fund/012922/nav",
        "https://example.invalid/fund/detail/012922"
      ],
      "allowed_hosts": ["example.invalid"],
      "requested_fields": ["date", "unit_nav", "publication_time"]
    }
  ]
}
```

Required fields:

- `run_id`: stable, unique round identifier.
- `scope`: `discovery_only` or `packet_preparation`.
- `targets`: non-empty list with unique `target_id` values.
- Each target's `fund_code`, `source_kind`, `source_id`, and absolute `http` or
  `https` URL.
- `url_candidates` is optional. If present, it is an ordered list of at most
  eight explicit absolute URLs; the primary `url` is tried first. Use it only
  for known, bounded route variants on the declared official host. It is not a
  license to enumerate paths or crawl a domain.
- `body_reject_markers` is optional and capped at ten non-empty strings. It
  rejects a known HTTP-200 homepage/error shell so the next declared candidate
  can be tried. The fetcher also rejects common 404/403/WAF markers. This is a
  transport-route safeguard only, not a semantic or completeness check.
- When `allowed_hosts` is present, every candidate URL host must be one of its
  normalized entries before any request is sent; final redirect hosts are
  checked separately. A candidate outside the allowlist is a manifest error,
  not a request to attempt.

Recommended fields:

- `allowed_hosts` to constrain redirects.
- `requested_fields` and `return_basis_requested` to make field intent
  inspectable before fetching.
- `share_class`, parent code, and expected source version when known; use
  `UNKNOWN` instead of inference.

The fetcher must reject URL credentials, unsupported schemes, duplicate target
IDs, missing source identity, and a target count above the configured bound.
Do not place credentials, cookies, authorization headers, or access tokens in
this file. Failed candidate response bodies are never retained; only the
selected body is written under the output `bodies/` directory.

## Per-target output

Record at least:

`target_id`, `fund_code`, `source_kind`, `source_id`, `requested_url`,
`candidate_url_count`, `selected_url`, `selected_candidate_index`,
`candidate_attempts`, `final_url`, `final_host`, `http_status`,
`retrieved_at_utc`, `content_type`, `body_bytes`, `body_sha256`, `host_check`,
`outcome`, and an explicit `error_class`/`error_message` when retrieval fails.
Do not persist all response headers. Also emit a stable round fingerprint that
excludes retrieval timestamps and retry-count noise but includes target, final
URL/status, host check, outcome, route-level candidate trail, and body SHA-256.
The run manifest should include a transport-only scorecard, explicit
`research_only=true`, `gate_unlock=false`, `optimization_allowed=false`,
`shadow_allowed=false`, and `production_allowed=false`; it is not field-
semantic, license, or as-of proof. A response record does not prove field
semantics, coverage, license, or as-of availability. Parser output must also
retain response hash status and raw NAV-field counts. Only the selected
candidate body is retained; failed candidate bodies are not retained.
