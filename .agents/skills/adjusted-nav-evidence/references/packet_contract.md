# Packet Contract

## Directory Roles

| Path | Role |
| --- | --- |
| `D:\tmp\<packet_id>\` | Sealed discovery package (immutable payload + two control files) |
| `D:\tmp\<packet_id>_work\` | Probes, raw pages, helper scripts, scratch parsers |

## Sealed Package Root Allowlist

Only these names:

- `downloads/`
- `coverage_matrix.csv`
- `evidence_gap_log.md`
- `source_candidates.md`
- `MANIFEST.json`
- `sha256.txt`

Anything else must be moved to `*_work/` before finalization.

## Payload vs Control

**Payload (immutable evidence + reports):**

- every file under `downloads/`
- `coverage_matrix.csv`
- `evidence_gap_log.md`
- `source_candidates.md`

**Control:**

- `MANIFEST.json`
- `sha256.txt`

## MANIFEST.json required fields

Top-level (all required, non-empty strings unless noted):

| Field | Rule |
| --- | --- |
| `packet_id` | non-empty string |
| `generated_at` | non-empty string (ISO-8601 recommended) |
| `temp_root` | non-empty string |
| `work_scratch_root` | non-empty string |
| `authorization` | object with `date`, `scope` (non-empty strings), `not_included` (non-empty string list) |
| `target_codes` | object with lists `pilot`, `parent_reference`, `frozen_gaps`; `pilot` non-empty; codes unique across all three lists |
| `total_verdict` | one of `CANDIDATE_PACKET_ASSEMBLED`, `CREDENTIAL_OR_LICENSE_REQUIRED`, `DISCOVERY_EXHAUSTED_NOT_READY`, `NOT_READY` |
| `verdict_qualifier` | non-empty string |
| `field_discipline` | object with non-empty `unit_nav`, `acc_nav`, `adjusted_nav` |
| `payload_files` | non-empty list of `{path, bytes, sha256}` |
| `control_files` | exactly `["MANIFEST.json","sha256.txt"]` |
| `counts` | ints: `payload_file_count`, `control_file_count`, `total_file_count`, `unmanifested_file_count` |
| `hash_contract` | see below |
| `repo_writes` | non-empty string |

### hash_contract (four keys)

| Key | Type | Rule |
| --- | --- | --- |
| `manifest_lists` | string | non-empty |
| `sha256_txt_lists` | string | non-empty |
| `sha256_txt_self_hash` | bool | must be `false` |
| `manifest_self_hash_in_payload` | bool | must be `false` |

### payload path rules

Each `payload_files[].path` and each `sha256.txt` path must be a relative POSIX path:

- no absolute paths, no drive letters, no backslashes
- no empty segments
- no `.` or `..` segments
- payload paths must not include control filenames

`payload_files` must **not** include `MANIFEST.json` or `sha256.txt`.

## sha256.txt

Format (coreutils style, trailing newline required):

```text
<hex>  <relative/path>
...
<hex>  MANIFEST.json
```

Rules:

- list every payload path exactly once, **in the same order as** `MANIFEST.payload_files`
- append final `MANIFEST.json` hash last
- do **not** list `sha256.txt` itself

## coverage_matrix.csv

Required columns:

- `fund_code`
- `official_url`
- `official_artifact`
- `official_nav_fields`
- `official_adjusted_nav_terms`
- `aggregator_adjusted_nav`
- `adjusted_nav_status`

Rules enforced by the validator:

- `fund_code` unique
- set(`fund_code`) **exactly equals** `pilot ∪ parent_reference ∪ frozen_gaps`
- critical fields non-empty: `fund_code`, `official_url`, `official_nav_fields`, `official_adjusted_nav_terms`, `aggregator_adjusted_nav`, `adjusted_nav_status`
- `aggregator_adjusted_nav` ∈ {`yes`,`no`,`UNKNOWN`}
- if `official_artifact` is non-empty, it must be a declared payload path under `downloads/`

## Validation Checklist

1. Root allowlist only
2. MANIFEST required schema (including authorization/target_codes/field_discipline/hash_contract/repo_writes/verdict)
3. `all_files == payload ∪ control`
4. `unmanifested_file_count == 0`
5. Recompute every `sha256.txt` line → `mismatches == 0`
6. Coverage code set equals target_codes union
7. Report external MANIFEST hash in the human summary

## Validator

Run from the skill tree (stdlib only):

```bash
python scripts/validate_packet.py "<package_root>"
```

Unit tests:

```bash
python -B scripts/test_validate_packet.py
```

(or run with cwd = skill root / scripts as documented in SKILL.md)

Exit 0 required before reporting finalized discovery.
