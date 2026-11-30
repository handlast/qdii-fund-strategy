# QDII historical-repair procedure

This procedure grows a temporary, research-only QDII history inventory. It is
not a source approval procedure and it does not authorize a backtest, an
adjusted-NAV transform, optimization, shadow execution, or production.

## Fixed definition of an earliest-captured research-only history

One fund code is accepted into the temporary cohort only when all of these
conditions are true:

- the code came from a recorded fund name containing the literal `QDII`;
- the selected response is a host-checked 2xx body whose SHA-256 is verified;
- the declared `fS_code` assignment matches the target code;
- `Data_netWorthTrend` yields the explicit raw `unit_nav` field, with a date
  and finite positive value for every staged row;
- there is at least one positive finite `unit_nav` observation; no hard
  five-year or 1,260-row minimum applies;
- dates are unique and strictly increasing in source order;
- the first staged row is the earliest `unit_nav` date returned by the source,
  the largest observed date interval is at most 45 days; and
- the staged CSV's SHA-256 is declared by its newly generated temporary
  sidecar.

The staged CSV has exactly `date,unit_nav` and starts at the earliest captured
source date. This does not prove that the source has no earlier unpublished or
unavailable history. `Data_ACWorthTrend` is kept in the raw response and fetch
record as a separate `acc_nav` diagnostic, but is never copied into that CSV.
Neither assignment is called `adjusted_nav`.

## Bounded execution

Run one batch at a time, with a maximum of 50 explicit targets:

```powershell
rtk python scripts/repair_qdii_history.py `
  --output-root D:\tmp\qdii_history_repair_20260803_r01 `
  --batch-index 0
```

The helper reads the repository inventory but writes no repository data. A
successful invocation creates, below its output root:

- `candidate_inventory.json`: source inventory hashes, candidates, and stable
  ordering;
- `harvest_manifest.json`: the exact target list and parser map;
- `fetch/`: the bounded harvester round, including selected bodies and hashes;
- `staging/`: only accepted `date,unit_nav` research files and new temporary
  sidecars;
- `rejected.json`: per-code transport/parser/coverage rejection reasons;
- `screening/`: the existing catalog and deterministic cohort result;
- `truth_audit/`: the existing seven-category offline audit; and
- `summary.json`: counts, hashes, status, and the unchanged Gate controls.

The command must be rerun with a new empty `D:\tmp` root for a new round. Do
not copy staging files into `data/**` or `results/**`. If a subsequent batch is
needed, compare its `fetch/` directory with the previous one using the bundled
round comparator before changing the target selection.

## Consolidating bounded rounds

When more than one bounded batch is needed, consolidate the immutable fetch
directories without refetching them:

```powershell
rtk python scripts/repair_qdii_history.py `
  --output-root D:\tmp\qdii_history_repair_20260803_final `
  --reuse-fetch-run D:\tmp\qdii_history_repair_20260803_r01\fetch `
  --reuse-fetch-run D:\tmp\qdii_history_repair_20260803_r02\fetch
```

Each `--reuse-fetch-run` value must point to a complete harvester `fetch/`
directory. Before staging, the helper checks the run manifest controls,
requires every successful record's referenced body file to exist below that
run root, and recomputes its SHA-256 (and declared byte length) against
`fetch_records.json`. Missing or tampered bodies fail the consolidation; they
are not silently reused. Duplicate fund codes across rounds also fail closed.
The consolidation still writes a new diagnostic output only below `D:\tmp` and
does not change either input round.

Run the offline round comparator between successive fetch rounds before
changing the next target selection:

```powershell
rtk python .agents/skills/nav-source-harvester/scripts/compare_rounds.py `
  D:\tmp\qdii_history_repair_20260803_r02\fetch `
  --baseline-run D:\tmp\qdii_history_repair_20260803_r01\fetch `
  --output-root D:\tmp\qdii_history_repair_20260803_compare
```

The comparator and consolidation are transport/reproducibility checks only.
They do not convert a public response into approved evidence or change the
strict truth-audit result.

## Latency triage for a slow round

The QDII lane has two different slow paths:

- If target attempts are still timing out or no body is being selected, treat
  it as a bounded transport stall. Keep the target list, timeout, retry count,
  and backoff fixed; close the round with its failure reasons.
- If `fetch_records.json` and selected bodies are complete but consolidation is
  slow, treat it as local JSON/observation IO or screening work. Do not
  refetch. Run a new output root with `--reuse-fetch-run`, which verifies the
  immutable bodies and reuses the completed transport evidence.

For each run ledger, record elapsed seconds for fetch, body/hash verification,
staging, screening, truth audit, and total runtime, plus target count, retained
body bytes, and parsed observation count. Record the last completed phase when
there is no progress. This is enough to distinguish endpoint unavailability
from local processing cost without weakening the history bar.

Keep the practical limits fixed: at most 50 targets per fetch round, one
sequential retry pass with a small backoff, and focused tests for the helper.
Do not use a full repository pytest timeout as evidence that the NAV endpoint
is slow; treat it as a separate verification job.

## Interpreting the result

`research_only_cohort_count=50` means only that 50 temporary unit-NAV files
pass the earliest-captured mechanical history contract. It does not mean 50
sources are approved, and a short history is not evidence of full fund-life
coverage. The truth audit must still be read per fund across:

`transport`, `identity`, `field_semantics`, `as_of`, `coverage`, `hash`, and
`license`.

The expected public-aggregator outcome is often transport/hash `PASS` with
identity, field semantics, as-of, or license `UNKNOWN`/`NOT_READY`. Keep those
gaps visible. If the count is below 50, report
`BLOCKED_INSUFFICIENT_ACCEPTED_COHORT` and retain all rejection reasons rather
than lowering any threshold or joining predecessor/share-class histories.
