"""Build research-only fund-pool membership and coverage artifacts.

This script reads one completed classification run through a SQLite read-only
connection.  It does not fetch data, mutate the classification database, or
change any Gate state.  Positive industry exposure creates a multi-label pool;
incomplete evidence remains ``unknown`` and is never treated as no exposure.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "research" / "fund_classification.sqlite"
DEFAULT_RUN_ID = "fund-classification-akshare-current-20260829-r02"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "research" / "fund_pool_coverage" / DEFAULT_RUN_ID
SCHEMA_VERSION = "fund-pool-coverage-v1"
MEMBERSHIP_BASIS = "fund_classification_evidence_v1"
RESEARCH_FLAGS = {
    "research_only": True,
    "gate_unlock": False,
    "production_allowed": False,
}


class PoolCoverageError(RuntimeError):
    """Raised when the selected run cannot support a closed audit."""


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def response_hash(value: Any) -> str:
    return sha256_bytes(canonical_json(value).encode("utf-8"))


def _as_bool(value: object) -> bool:
    return bool(int(value)) if isinstance(value, (int, float)) else str(value).lower() in {"1", "true"}


def _finite_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def is_positive_exposure(row: Mapping[str, Any]) -> bool:
    weight = _finite_float(row.get("weight_pct"))
    return weight is not None and weight > 0


def classify_membership(
    classification_status: str,
    classification_complete: bool,
    matching_exposures: Iterable[Mapping[str, Any]],
) -> str:
    """Return the factor-scope label for one fund/industry pair."""

    matching = list(matching_exposures)
    if any(is_positive_exposure(row) for row in matching):
        return "in_scope"
    explicit_none = bool(matching) and all(
        _as_bool(row.get("explicit_zero")) and _as_bool(row.get("evidence_complete"))
        for row in matching
    )
    if explicit_none or (classification_status == "resolved" and classification_complete):
        return "not_applicable"
    return "unknown"


def _read_only_connection(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise PoolCoverageError(f"classification database not found: {path}")
    uri = f"{path.resolve().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _latest_rows(connection: sqlite3.Connection, run_id: str) -> dict[str, dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT * FROM (
            SELECT fc.*,
                   ROW_NUMBER() OVER (
                       PARTITION BY fc.fund_code
                       ORDER BY fc.revision DESC, fc.classification_id DESC
                   ) AS rn
            FROM fund_classifications AS fc
            WHERE fc.run_id = ?
        )
        WHERE rn = 1
        """,
        (run_id,),
    ).fetchall()
    return {str(row["fund_code"]): dict(row) for row in rows}


def _load_exposures(
    connection: sqlite3.Connection,
    run_id: str,
    latest: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    by_fund: dict[str, list[dict[str, Any]]] = defaultdict(list)
    latest_ids = {str(row["classification_id"]): code for code, row in latest.items()}
    for row in connection.execute(
        "SELECT * FROM fund_industry_exposures WHERE run_id = ? ORDER BY fund_code, industry_code, evidence_type, content_hash",
        (run_id,),
    ):
        classification_id = str(row["classification_id"])
        fund_code = latest_ids.get(classification_id)
        if fund_code is not None:
            by_fund[fund_code].append(dict(row))

    overrides: dict[tuple[str, str], dict[str, Any]] = {}
    for row in connection.execute(
        """
        SELECT * FROM classification_overrides
        WHERE run_id IS NULL OR run_id = ?
        ORDER BY fund_code, industry_code, version, override_id
        """,
        (run_id,),
    ):
        key = (str(row["fund_code"]), str(row["industry_code"]))
        prior = overrides.get(key)
        if prior is None or (int(row["version"]), str(row["override_id"])) >= (
            int(prior["version"]), str(prior["override_id"])
        ):
            overrides[key] = dict(row)

    for (fund_code, industry_code), override in overrides.items():
        values = by_fund.get(fund_code, [])
        by_fund[fund_code] = [
            row for row in values if str(row["industry_code"]) != industry_code
        ]
        by_fund[fund_code].append(
            {
                "industry_code": industry_code,
                "weight_pct": override["weight_pct"],
                "report_date": override["report_date"],
                "evidence_type": override["evidence_type"],
                "source": override["source"],
                "response_hash": override["response_hash"],
                "evidence_complete": 1,
                "explicit_zero": 1 if _finite_float(override["weight_pct"]) == 0 else 0,
                "mapping_note": f"manual override {override['override_id']}",
                "override_id": override["override_id"],
                "override_version": override["version"],
            }
        )
    for values in by_fund.values():
        values.sort(key=lambda row: (
            str(row.get("industry_code") or ""),
            str(row.get("evidence_type") or ""),
            str(row.get("content_hash") or row.get("override_id") or ""),
        ))
    return dict(by_fund)


def _validate_run(
    run: Mapping[str, Any],
    roster: Mapping[str, Mapping[str, Any]],
    latest: Mapping[str, Mapping[str, Any]],
) -> None:
    if run.get("status") != "completed":
        raise PoolCoverageError(f"run is not completed: {run.get('status')}")
    if not _as_bool(run.get("research_only")) or _as_bool(run.get("gate_unlock")) or _as_bool(run.get("production_allowed")):
        raise PoolCoverageError("selected run does not have the required research-only flags")
    expected = int(run["expected_count"])
    if len(roster) != expected:
        raise PoolCoverageError(f"roster count {len(roster)} != expected count {expected}")
    missing = sorted(set(roster) - set(latest))
    unexpected = sorted(set(latest) - set(roster))
    if missing or unexpected:
        raise PoolCoverageError(
            f"classification roster mismatch: missing={missing[:5]} unexpected={unexpected[:5]}"
        )


def _json_list(values: Iterable[object]) -> str:
    return canonical_json(list(values))


def _exposure_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "weight_pct",
        "report_date",
        "evidence_type",
        "source",
        "response_hash",
        "evidence_complete",
        "explicit_zero",
        "mapping_note",
        "override_id",
        "override_version",
    )
    result = {field: row.get(field) for field in fields if field in row}
    result["evidence_complete"] = _as_bool(result.get("evidence_complete"))
    result["explicit_zero"] = _as_bool(result.get("explicit_zero"))
    return result


def build_report(
    db_path: Path,
    run_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    with _read_only_connection(db_path) as connection:
        run_row = connection.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if run_row is None:
            raise PoolCoverageError(f"run not found: {run_id}")
        run = dict(run_row)
        roster_rows = connection.execute(
            "SELECT * FROM fund_roster WHERE run_id = ? ORDER BY fund_code",
            (run_id,),
        ).fetchall()
        roster = {str(row["fund_code"]): dict(row) for row in roster_rows}
        latest = _latest_rows(connection, run_id)
        _validate_run(run, roster, latest)
        exposures = _load_exposures(connection, run_id, latest)
        dictionary_rows = connection.execute(
            """
            SELECT industry_code, name
            FROM industry_dictionary
            WHERE dictionary_version = ?
            ORDER BY industry_code
            """,
            (run["industry_dictionary_version"],),
        ).fetchall()
        if not dictionary_rows:
            raise PoolCoverageError("industry dictionary is empty for selected run")
        dictionary_codes = {str(row["industry_code"]) for row in dictionary_rows}
        exposure_codes = {
            str(row["industry_code"])
            for values in exposures.values()
            for row in values
        }
        unexpected_codes = sorted(exposure_codes - dictionary_codes)
        if unexpected_codes:
            raise PoolCoverageError(
                "exposure codes missing from the selected industry dictionary: "
                + ", ".join(unexpected_codes[:10])
            )

    coverage_rows: list[dict[str, Any]] = []
    membership_rows: list[dict[str, Any]] = []
    fund_pool_codes: dict[str, list[str]] = defaultdict(list)
    global_exposure_rows = 0
    global_positive_rows = 0
    global_funds_with_rows = 0
    global_funds_with_positive = 0

    for fund_code, values in exposures.items():
        if values:
            global_funds_with_rows += 1
        positive_values = [row for row in values if is_positive_exposure(row)]
        global_positive_rows += len(positive_values)
        global_exposure_rows += len(values)
        if positive_values:
            global_funds_with_positive += 1
    for dictionary_row in dictionary_rows:
        industry_code = str(dictionary_row["industry_code"])
        industry_name = str(dictionary_row["name"])
        counts = Counter()
        in_scope_by_classification: Counter[str] = Counter()
        for fund_code, roster_row in roster.items():
            classification = latest[fund_code]
            matching = [
                row for row in exposures.get(fund_code, [])
                if str(row["industry_code"]) == industry_code
            ]
            status = classify_membership(
                str(classification["status"]),
                _as_bool(classification["evidence_complete"]),
                matching,
            )
            counts[status] += 1
            if status != "in_scope":
                continue
            in_scope_by_classification[str(classification["status"])] += 1
            positive = [row for row in matching if is_positive_exposure(row)]
            fund_pool_codes[fund_code].append(industry_code)
            membership_rows.append(
                {
                    "run_id": run_id,
                    "industry_code": industry_code,
                    "industry_name": industry_name,
                    "fund_code": fund_code,
                    "fund_name": roster_row["fund_name"],
                    "fund_type": roster_row["fund_type"],
                    "share_class": roster_row["share_class"],
                    "roster_as_of": roster_row["as_of"],
                    "membership_status": status,
                    "classification_status": classification["status"],
                    "classification_evidence_complete": _as_bool(classification["evidence_complete"]),
                    "positive_evidence_count": len(positive),
                    "positive_weights_pct_json": _json_list(
                        _finite_float(row.get("weight_pct")) for row in positive
                    ),
                    "exposure_rows_json": canonical_json(
                        [_exposure_payload(row) for row in matching]
                    ),
                    "membership_basis": MEMBERSHIP_BASIS,
                    **RESEARCH_FLAGS,
                }
            )

        roster_count = len(roster)
        accounted_count = sum(counts.values())
        if counts["in_scope"] == 0:
            pool_state = (
                "no_applicable_funds_complete"
                if counts["unknown"] == 0
                else "evidence_gap_no_observed_positive_exposure"
            )
        elif counts["unknown"]:
            pool_state = "observed_positive_with_evidence_gap"
        else:
            pool_state = "observed_positive_complete_scope"
        coverage_rows.append(
            {
                "run_id": run_id,
                "industry_code": industry_code,
                "industry_name": industry_name,
                "roster_count": roster_count,
                "in_scope_count": counts["in_scope"],
                "in_scope_partial_count": in_scope_by_classification["partial"],
                "in_scope_resolved_count": in_scope_by_classification["resolved"],
                "not_applicable_count": counts["not_applicable"],
                "unknown_count": counts["unknown"],
                "accounted_count": accounted_count,
                "accounting_complete": accounted_count == roster_count,
                "pool_state": pool_state,
                "pool_coverage_rate": round(counts["in_scope"] / roster_count, 6),
                "known_coverage_rate": round(
                    (counts["in_scope"] + counts["not_applicable"]) / roster_count, 6
                ),
                "unknown_rate": round(counts["unknown"] / roster_count, 6),
                "membership_basis": MEMBERSHIP_BASIS,
                **RESEARCH_FLAGS,
            }
        )

    for values in fund_pool_codes.values():
        values.sort()
    accounting_rows: list[dict[str, Any]] = []
    for fund_code, roster_row in roster.items():
        classification = latest[fund_code]
        fund_exposures = exposures.get(fund_code, [])
        positive = [row for row in fund_exposures if is_positive_exposure(row)]
        if positive:
            overall_status = "has_positive_exposure"
        elif str(classification["status"]) == "resolved" and _as_bool(classification["evidence_complete"]):
            overall_status = "no_positive_exposure_complete"
        else:
            overall_status = "unknown"
        accounting_rows.append(
            {
                "run_id": run_id,
                "fund_code": fund_code,
                "fund_name": roster_row["fund_name"],
                "fund_type": roster_row["fund_type"],
                "share_class": roster_row["share_class"],
                "roster_as_of": roster_row["as_of"],
                "classification_status": classification["status"],
                "classification_evidence_complete": _as_bool(classification["evidence_complete"]),
                "exposure_row_count": len(fund_exposures),
                "positive_exposure_row_count": len(positive),
                "pool_count": len(fund_pool_codes.get(fund_code, [])),
                "pool_codes_json": _json_list(fund_pool_codes.get(fund_code, [])),
                "overall_pool_status": overall_status,
                "classification_source": classification["source"],
                "classification_response_hash": classification["response_hash"],
                "membership_basis": MEMBERSHIP_BASIS,
                **RESEARCH_FLAGS,
            }
        )

    roster_codes = sorted(roster)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "classification_version": run["classification_version"],
        "industry_dictionary_version": run["industry_dictionary_version"],
        "membership_basis": MEMBERSHIP_BASIS,
        "source": {
            "database": str(db_path.resolve().relative_to(ROOT)),
            "run_manifest_hash": run["manifest_hash"],
            "roster_count": len(roster),
            "roster_code_hash": response_hash(roster_codes),
        },
        "classification_status_counts": dict(
            sorted(Counter(str(row["status"]) for row in latest.values()).items())
        ),
        "fund_accounting_status_counts": dict(
            sorted(Counter(row["overall_pool_status"] for row in accounting_rows).items())
        ),
        "exposure_counts": {
            "rows_latest_classifications": global_exposure_rows,
            "positive_rows": global_positive_rows,
            "funds_with_exposure_rows": global_funds_with_rows,
            "funds_with_positive_exposure": global_funds_with_positive,
        },
        "pool_counts": {
            "industry_codes": len(dictionary_rows),
            "positive_membership_pairs": len(
                {(row["industry_code"], row["fund_code"]) for row in membership_rows}
            ),
            "funds_with_any_positive_exposure": global_funds_with_positive,
            "industry_codes_with_observed_positive_exposure": sum(
                int(row["in_scope_count"] > 0) for row in coverage_rows
            ),
            "industry_codes_with_evidence_gap": sum(
                int(row["unknown_count"] > 0) for row in coverage_rows
            ),
            "pool_state_counts": dict(
                sorted(Counter(row["pool_state"] for row in coverage_rows).items())
            ),
        },
        "coverage_checks": {
            "run_completed": True,
            "research_only": True,
            "roster_to_classification_complete": True,
            "no_unexpected_classification_codes": True,
            "per_pool_accounting_complete": all(
                bool(row["accounting_complete"]) for row in coverage_rows
            ),
            "all_membership_codes_in_roster": all(
                row["fund_code"] in roster for row in membership_rows
            ),
            "membership_pairs_unique": len(
                {(row["industry_code"], row["fund_code"]) for row in membership_rows}
            ) == len(membership_rows),
        },
        "historical_membership_proven": False,
        **RESEARCH_FLAGS,
    }
    return manifest, coverage_rows, membership_rows, accounting_rows


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise PoolCoverageError(f"refusing to write empty CSV: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_report(
    output_dir: Path,
    manifest: dict[str, Any],
    coverage_rows: list[dict[str, Any]],
    membership_rows: list[dict[str, Any]],
    accounting_rows: list[dict[str, Any]],
    *,
    force: bool = False,
) -> dict[str, Path]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "coverage": output_dir / "industry_pool_coverage.csv",
        "membership": output_dir / "fund_pool_membership.csv",
        "accounting": output_dir / "fund_pool_accounting.csv",
        "manifest": output_dir / "manifest.json",
    }
    if not force:
        existing = [str(path) for path in paths.values() if path.exists()]
        if existing:
            raise PoolCoverageError(
                "output exists; pass --force only to replace these explicit files: "
                + ", ".join(existing)
            )
    _write_csv(paths["coverage"], coverage_rows)
    _write_csv(paths["membership"], membership_rows)
    _write_csv(paths["accounting"], accounting_rows)
    manifest["outputs"] = {
        key: {
            "path": str(path.relative_to(ROOT)),
            "sha256": sha256_file(path),
            "rows": len(rows),
        }
        for key, path, rows in (
            ("coverage", paths["coverage"], coverage_rows),
            ("membership", paths["membership"], membership_rows),
            ("accounting", paths["accounting"], accounting_rows),
        )
    }
    _write_json(paths["manifest"], manifest)
    return paths


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--force", action="store_true", help="replace only the four explicit output files")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest, coverage_rows, membership_rows, accounting_rows = build_report(args.db, args.run_id)
    paths = write_report(
        args.output_dir,
        manifest,
        coverage_rows,
        membership_rows,
        accounting_rows,
        force=args.force,
    )
    print(
        f"run={args.run_id} roster={manifest['source']['roster_count']} "
        f"industries={manifest['pool_counts']['industry_codes']} "
        f"membership_pairs={manifest['pool_counts']['positive_membership_pairs']}"
    )
    print(f"coverage={paths['coverage']}")
    print(f"membership={paths['membership']}")
    print(f"accounting={paths['accounting']}")
    print(f"manifest={paths['manifest']}")


if __name__ == "__main__":
    main()
