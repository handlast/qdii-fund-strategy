"""Read-only verification for a historical NAV CSV/sidecar migration."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SOURCE_FIELDS = (
    "source_id",
    "source_family",
    "source_version",
    "currency",
    "timezone",
    "date_semantics",
)


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    return (rows[0], rows[1:]) if rows else ([], [])


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(inventory_path: Path, nav_dir: Path) -> dict[str, object]:
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    records = list(inventory.get("files") or [])
    missing: list[str] = []
    csv_sha_mismatches: list[str] = []
    structure_mismatches: list[str] = []
    metadata_failures: list[str] = []
    source_failures: list[str] = []
    acc_basis_failures: list[str] = []
    adjusted_promotions: list[str] = []

    for record in records:
        relative_path = str(record["path"])
        csv_path = ROOT / Path(relative_path)
        sidecar_path = csv_path.with_suffix(".metadata.json")
        if not sidecar_path.is_file():
            missing.append(relative_path)
            continue

        csv_digest = _sha256(csv_path)
        if csv_digest != str(record["sha256"]):
            csv_sha_mismatches.append(relative_path)

        columns, rows = _read_csv(csv_path)
        date_index = columns.index("date") if "date" in columns else -1
        dates = [row[date_index] for row in rows if date_index >= 0 and len(row) > date_index]
        payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
        if (
            payload.get("row_count") != len(rows)
            or payload.get("columns") != columns
            or payload.get("coverage_start") != (min(dates) if dates else "")
            or payload.get("coverage_end") != (max(dates) if dates else "")
        ):
            structure_mismatches.append(relative_path)

        if (
            payload.get("sha256") != csv_digest
            or payload.get("sha256_verified") is not True
            or payload.get("research_only") is not True
            or payload.get("production_allowed") is not False
            or payload.get("adjusted_nav_semantics_proven") is not False
            or payload.get("gate_unlock") is not False
            or payload.get("gate_status") != "BACKTEST_CREDIBILITY_BLOCKED"
        ):
            metadata_failures.append(relative_path)

        if any(payload.get(field) is not None for field in SOURCE_FIELDS):
            source_failures.append(relative_path)
        if payload.get("source_metadata_complete") is not False:
            source_failures.append(relative_path)
        if "acc_nav" in columns and payload.get("return_basis") != "acc_nav_research_only":
            acc_basis_failures.append(relative_path)
        if payload.get("return_basis") in {
            "adjusted_nav",
            "adjusted_nav_research_candidate",
        }:
            adjusted_promotions.append(relative_path)

    csv_paths = sorted(nav_dir.glob("*.csv"))
    sidecar_paths = sorted(nav_dir.glob("*.metadata.json"))
    raw_sidecar_paths = sorted((ROOT / "data" / "raw" / "fund" / "nav").glob("*.metadata.json"))
    csv_names = {path.stem for path in csv_paths}
    sidecar_names = {path.name.removesuffix(".metadata.json") for path in sidecar_paths}
    extra_sidecars = sorted(sidecar_names - csv_names)

    summary = {
        "inventory_csv_count": len(records),
        "csv_count": len(csv_paths),
        "sidecar_count": len(sidecar_paths),
        "raw_sidecar_count": len(raw_sidecar_paths),
        "missing_sidecars": len(missing),
        "csv_sha_mismatches": len(csv_sha_mismatches),
        "structure_mismatches": len(structure_mismatches),
        "metadata_contract_failures": len(metadata_failures),
        "source_field_failures": len(source_failures),
        "acc_basis_failures": len(acc_basis_failures),
        "adjusted_promotions": len(adjusted_promotions),
        "extra_sidecars": len(extra_sidecars),
        "examples": {
            "missing": missing[:3],
            "csv_sha": csv_sha_mismatches[:3],
            "structure": structure_mismatches[:3],
            "metadata": metadata_failures[:3],
            "source": source_failures[:3],
            "acc_basis": acc_basis_failures[:3],
            "adjusted": adjusted_promotions[:3],
            "extra": extra_sidecars[:3],
        },
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument(
        "--nav-dir",
        type=Path,
        default=ROOT / "data" / "historical" / "nav",
    )
    args = parser.parse_args()
    summary = verify(args.inventory, args.nav_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    failures = (
        summary["inventory_csv_count"] != summary["csv_count"]
        or summary["csv_count"] != summary["sidecar_count"]
        or summary["raw_sidecar_count"] != 0
        or any(summary[key] != 0 for key in (
            "missing_sidecars",
            "csv_sha_mismatches",
            "structure_mismatches",
            "metadata_contract_failures",
            "source_field_failures",
            "acc_basis_failures",
            "adjusted_promotions",
            "extra_sidecars",
        ))
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
