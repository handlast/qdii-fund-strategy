# Source-Approval Preparation Lane

Goal: turn a blocked research pipeline (for example `scripts/ic_all_sources.py`
fail-closed on NAV source identity) into a human-approvable source-identity
packet without weakening the repository Gate.

## Boundaries (unchanged)

- This lane prepares material and performs **controlled writes only after a
  human confirms the source facts**. It never approves a source itself, never
  invents a `source_id`, and never changes Gate state.
- All sidecar writes keep `research_only=true`,
  `gate_status=BACKTEST_CREDIBILITY_BLOCKED`, `gate_unlock=false`,
  `production_allowed=false`, `adjusted_nav_semantics_proven=false`. Only the
  `source_*` identity fields and the approval/evidence status change.

## Known state (2026-08-16 audit)

- `data/historical/nav/*.csv` (2332 files) carry sidecars with
  `source_id=null`, `source_approval_status="not_approved"`,
  `source_evidence_status="not_proven"`, `source_metadata_complete=false`.
- `core.metrics.load_nav_source_metadata` fails closed by design; the pilot
  manifest intentionally lacks source fields.
- No automatic approval tool exists in the repository. Approval is an
  external human fact. `scripts/verify_nav_sidecars.py` is read-only.

## Recover source facts from the code chain

Before asking the human, recover the strongest candidate from repository code
(evidence for the human, not proof):

1. Match the NAV CSV column layout against known writers:
   `date|nav|unit_nav|daily_return_pct|acc_nav` equals
   `scripts/backfill_acc_nav.py` `OUTPUT_COLUMNS`.
2. Follow the writer's fetcher: `core/data_fetcher.py:fetch_fund_nav_from_akshare`
   uses AKShare `fund_open_fund_info_em` (Eastmoney/Tiantian fund interface)
   with Chinese columns 净值日期/单位净值/累计净值/日增长率.
3. Cross-check the sidecar `source_indicator` (`单位净值走势`/`累计净值走势`)
   and `source_discovery_route` against that interface.
4. Produce a candidate source declaration:

   - `source_id`: `akshare_fund_open_fund_info_em`
   - `source_family`: `akshare_eastmoney_fund_api`
   - `source_version`: pinned by the interface snapshot / akshare version used
   - `currency`: `CNY`; `timezone`: `Asia/Shanghai`
   - `date_semantics`: 净值日期 (official disclosure date)
   - field map: `unit_nav`=单位净值, `acc_nav`=累计净值,
     `daily_return_pct`=日增长率%

5. Present the candidate to the human and get explicit confirmation before
   any write. If the data came from a different route, the human supplies the
   real source and the declaration is corrected before writing.

## Approval packet schema

```json
{
  "approval_id": "nav_source_approval_2026-08-16",
  "source": {
    "source_id": "akshare_fund_open_fund_info_em",
    "source_family": "akshare_eastmoney_fund_api",
    "source_version": "2026-08-16-interface-snapshot",
    "currency": "CNY",
    "timezone": "Asia/Shanghai",
    "date_semantics": "official nav disclosure date"
  },
  "codes": ["000001", "012922"],
  "confirmed_by": "<human>",
  "confirmation_date": "2026-08-16"
}
```

## Controlled write

- Use only `core.data_fetcher.write_nav_metadata_sidecar(path,
  source_metadata=...)`. It does not change the CSV bytes, recomputes
  SHA-256, and re-classifies the NAV basis.
- Default dry-run; explicit `--write` only after human confirmation.
- Write only the `source_*` identity fields; leave `research_only`, Gate,
  and production flags untouched.
- Known limitation (2026-08-16): `_build_nav_sidecar_metadata` forcibly resets
  `source_approval_status=not_approved` and `source_evidence_status=not_proven`
  on every sidecar write. The sidecar generator does not allow a caller to set
  approval status; formal approval is a separate human process. A write that
  declares source identity therefore yields
  `source_metadata_complete=true` with approval still `not_approved` — exactly
  the conservative intermediate state for research-only unlock.
- Prefer the smallest scope first: the funds the blocked pipeline actually
  uses (for `ic_all_sources.py` the default top-200 by history length), then
  expand on request.

## Verification after write

- Re-run `python scripts/verify_nav_sidecars.py` (read-only) to confirm
  structure, hashes, and approval fields.
- Re-run the blocked research pipeline (for example
  `python scripts/ic_all_sources.py`) and confirm IC output advances.
- Record per-file before/after SHA-256 (must be identical) and the changed
  sidecar fields in the audit note.

## States

- `SOURCE_APPROVAL_PREPARED_AWAITING_HUMAN` — packet and dry-run preview are
  ready; the write is blocked on human confirmation of source facts.
- After human confirmation and write: report the write list, verify, and
  re-run the pipeline. The pipeline state remains `research_only` with the
  Gate still `BACKTEST_CREDIBILITY_BLOCKED`.
