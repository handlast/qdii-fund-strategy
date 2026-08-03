# Bounded round comparison

Use `scripts/compare_rounds.py` after a fetch round and before changing the
next manifest. It reads only `run_manifest.json` and `fetch_records.json`; it
does not read response bodies or make network requests.

```text
rtk python scripts/compare_rounds.py <current-run> \
  --baseline-run <previous-run> \
  --output-root D:\tmp\<comparison-id>
```

The comparator removes retrieval timestamps and retry counts from its stable
projection. It reports:

- per-target `IMPROVED`, `REGRESSED`, route/body changes, or unchanged states;
- scalar and counter deltas from the transport scorecard;
- current transport failure classes;
- a grouped `next_round_actions` list with target IDs and explicit do-not-do
  boundaries;
- `comparison_sha256` for the comparison itself.

The action table is deliberately conservative:

| Observation | Next action | Boundary |
| --- | --- | --- |
| WAF/error shell | browser or declared same-origin API review | no challenge, login, POST, or arbitrary crawl |
| network error | retry known route after transport recovery | no status-000 absence claim |
| 403/401 | official access review | no credentials or bypass |
| 404 | verify finite documented variant | no host crawl or inferred fund absence |
| 200 body | parse identity/field semantics | no adjusted-NAV or source promotion |

The comparison is transport-only. It cannot establish field semantics,
historical as-of coverage, licensing, adjusted NAV, source approval, Gate
unlock, shadow, production, or trading permission. A higher success count is
not sufficient when provenance or semantics become weaker.
