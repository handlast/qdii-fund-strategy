---
name: akshare
description: 'Project-local, offline-first AKShare documentation and API reference for Chinese market-data research. Use inside this repository to look up AKShare interfaces, parameters, return columns, topic pages, or explicitly refresh the bundled public documentation snapshot. This skill is repository-scoped and must stop with SCOPE_MISMATCH outside that project.'
---

# AKShare project documentation

Use the bundled AKShare public documentation to answer API and topic-page
questions without loading the entire site into context. The snapshot is
vendor documentation, not a live data cache.

## Mandatory project scope gate

Before reading any bundled reference, running the fetcher, or opening the
website, resolve the current working directory. Continue only when it is
the repository root or a descendant. Otherwise return
`SCOPE_MISMATCH` and do not read this skill's references or network routes.

This skill is intentionally stored only at `.agents\skills\akshare`. Do not
copy it to `%USERPROFILE%\.codex\skills`, another repository, or a shared
skill directory. The bundled fetcher repeats the same scope check and refuses
an output path outside this skill.

## Reference navigation

Load only the smallest relevant reference in this order:

1. Read `references/api_index.json` and find the requested function name.
2. Read the listed `snapshot_path` under `references/docs/`.
3. Use `references/topic_index.json` when the request is topic-oriented rather
   than API-oriented.
4. Use `references/manifest.json` to report snapshot time, source URL, status,
   byte count, and SHA-256. Do not treat an HTTP status alone as semantic
   validation.

The current snapshot is built from the site's Sphinx `searchindex.js` and all
49 listed `_sources` pages. Keep the API index as the lookup layer; do not
preload every large page. Treat a missing API index entry as
`NOT_IN_SNAPSHOT`, not as permission to guess a function or parameter.

## API lookup workflow

- Identify the exact documented interface and its topic page before writing a
  call.
- Read the page section for the interface and preserve the documented
  parameter names, types, defaults, allowed values, date format, and output
  columns.
- Distinguish the documented source/endpoint from the returned dataframe. A
  function name or source label is not proof that a result is current,
  complete, licensed, or official.
- If the task requires execution, inspect the installed package separately and
  state when package behavior may differ from this frozen documentation.
- Cite the local snapshot path and its manifest SHA-256 when handing off a
  non-trivial answer; use the public URL only as the source locator.

## Refreshing the snapshot

Refresh only when explicitly requested. Run the bundled deterministic GET-only
fetcher from the project (it accepts no cookies, credentials, forms, or POST):

```text
rtk python .agents\skills\akshare\scripts\fetch_docs.py
```

It reads the official Sphinx document list, tries the fixed source suffixes
`.md.txt` then `.rst.txt`, records per-page SHA-256 values, and writes only
under `.agents\skills\akshare\references`. A nonzero result means the
manifest contains failures and the snapshot must not be described as complete.

## Financial-data boundary

Treat AKShare as a supplier/aggregator and comparison-data interface only.
Never promote an AKShare page or returned dataframe to official identity,
NAV semantics, as-of/coverage evidence, license proof, source approval, Gate
unlock, or production data. Keep `research_only=true`, `gate_unlock=false`,
and `production_allowed=false`; never write `data/**` or `results/**` from
this skill.


