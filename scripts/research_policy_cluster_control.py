"""Run an industry-cluster-weighted control for the policy fund IC.

The ordinary fund IC repeats one industry exposure for every fund in that
industry pool.  This control first averages excess returns within each
industry cluster, then gives each active industry one weight.  It is a
research diagnostic only and never promotes a factor or changes a Gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import LocalResearchStoreError  # noqa: E402
from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_FACTOR_VIEW_TYPE,
    latest_view_path,
    latest_view_paths,
)
from scripts.research_policy_factor import (  # noqa: E402
    _canonical,
    _ic_summary,
    _independent_dates,
    _spearman,
)
from scripts.research_policy_fund_returns import (  # noqa: E402
    DEFAULT_NAV_DIR,
    _build_benchmark,
    _finite,
    _forward_window,
    _return_between,
    load_nav_series,
)


HORIZONS = (1, 5, 20)
DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_RELATIONS = (
    ROOT
    / "tmp"
    / "policy_fund_factor_research_20260831_full403_scope_v4_claimlevel"
    / "fund_factor_relations.jsonl"
)
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_cluster_control_20260831_full403_scope_v4"
MIN_CLUSTERS = 5
MIN_FUNDS_PER_CLUSTER = 2
VERSION = "policy-cluster-control-v1"
RETURN_BASIS = "legacy_nav_unverified_research_only"


class PolicyClusterControlError(RuntimeError):
    """Raised when the cluster control input is malformed."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _guard_output_lineage(
    output_dir: Path,
    *,
    relations_path: Path,
    nav_paths: Mapping[str, Path],
    research_config: Mapping[str, Any],
) -> None:
    """Refuse to overwrite a control result with a different lineage."""

    manifest_path = output_dir / "manifest.json"
    if not manifest_path.is_file():
        return
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        inputs = prior.get("inputs") or {}
        prior_hashes = {
            "relations": str((inputs.get("relations") or {}).get("sha256") or ""),
            "nav_files": {
                str(item.get("code")): str(item.get("sha256") or "")
                for item in inputs.get("nav_files") or []
                if isinstance(item, Mapping)
            },
        }
        prior_config = prior.get("research_config") or {}
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyClusterControlError(
            f"existing cluster-control manifest is unreadable: {manifest_path}"
        ) from exc
    current_hashes = {
        "relations": _sha256(relations_path),
        "nav_files": {code: _sha256(path) for code, path in sorted(nav_paths.items())},
    }
    if prior_hashes != current_hashes or prior_config != dict(research_config):
        raise PolicyClusterControlError(
            "cluster-control output has different input lineage or research config; "
            "choose a new output directory"
        )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyClusterControlError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyClusterControlError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyClusterControlError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def build_clusters(
    relation_rows: Sequence[Mapping[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Group fund relations by signal date and THS code."""

    clusters: dict[tuple[str, str], dict[str, Any]] = {}
    for row in relation_rows:
        if row.get("research_only") is not True:
            raise PolicyClusterControlError("relation is not research_only")
        if row.get("candidate_status") != "candidate_only":
            raise PolicyClusterControlError("relation is not candidate_only")
        event_date = str(row.get("event_date") or "").strip()
        ths_code = str(row.get("ths_code") or "").strip()
        fund_code = str(row.get("fund_code") or "").strip()
        factor_value = _finite(row.get("factor_value"))
        if not event_date or not ths_code or not fund_code or factor_value is None:
            raise PolicyClusterControlError("relation has invalid date/code/value")
        key = (event_date, ths_code)
        cluster = clusters.setdefault(
            key,
            {"event_date": event_date, "ths_code": ths_code, "factor_value": factor_value, "fund_codes": set()},
        )
        if abs(float(cluster["factor_value"]) - factor_value) > 1e-12:
            raise PolicyClusterControlError(f"conflicting factor values in cluster: {key}")
        cluster["fund_codes"].add(fund_code)
    return clusters


def build_cluster_periods(
    clusters: Mapping[tuple[str, str], Mapping[str, Any]],
    nav: Mapping[str, pd.Series],
    benchmark: pd.Series,
    *,
    horizon: int,
    min_clusters: int = MIN_CLUSTERS,
    min_funds_per_cluster: int = MIN_FUNDS_PER_CLUSTER,
) -> list[dict[str, Any]]:
    """Return date-level IC after equal-weighting industry clusters."""

    if horizon < 1 or min_clusters < 3 or min_funds_per_cluster < 1:
        raise PolicyClusterControlError("control thresholds are invalid")
    dates = sorted({date_text for date_text, _ in clusters})
    periods: list[dict[str, Any]] = []
    for date_text in dates:
        event_date = pd.Timestamp(date_text)
        factor_values: list[float] = []
        cluster_returns: list[float] = []
        cluster_funds = 0
        excluded_small_clusters = 0
        for (cluster_date, _), cluster in sorted(clusters.items()):
            if cluster_date != date_text:
                continue
            excess_returns: list[float] = []
            for fund_code in sorted(cluster["fund_codes"]):
                series = nav.get(fund_code)
                if series is None:
                    continue
                asset = _forward_window(series, event_date, horizon)
                if asset is None:
                    continue
                benchmark_return = _return_between(benchmark, asset[0], asset[1])
                if benchmark_return is not None:
                    excess_returns.append(float(asset[2] - benchmark_return))
            if len(excess_returns) < min_funds_per_cluster:
                excluded_small_clusters += 1
                continue
            factor_values.append(float(cluster["factor_value"]))
            cluster_returns.append(sum(excess_returns) / len(excess_returns))
            cluster_funds += len(excess_returns)
        active_clusters = sum(abs(value) > 1e-12 for value in factor_values)
        if len(factor_values) < min_clusters or active_clusters < min_clusters:
            reason = (
                "insufficient_active_clusters"
                if active_clusters < min_clusters
                else "insufficient_clusters"
            )
            periods.append(
                {
                    "event_date": date_text,
                    "n_clusters": len(factor_values),
                    "n_active_clusters": active_clusters,
                    "n_active": active_clusters,
                    "n_funds": cluster_funds,
                    "excluded_small_clusters": excluded_small_clusters,
                    "ic": None,
                    "invalid_reason": reason,
                }
            )
            continue
        ic = _spearman(factor_values, cluster_returns, min_obs=min_clusters)
        periods.append(
            {
                "event_date": date_text,
                "n_clusters": len(factor_values),
                "n_active_clusters": active_clusters,
                "n_active": active_clusters,
                "n_funds": cluster_funds,
                "excluded_small_clusters": excluded_small_clusters,
                "ic": ic,
                "invalid_reason": None if ic is not None else "constant_or_invalid_ic",
            }
        )
    return periods


def run_control(
    relations_path: Path,
    nav_dir: Path,
    output_dir: Path,
    *,
    nav_paths: Mapping[str, Path] | None = None,
    min_clusters: int = MIN_CLUSTERS,
    min_funds_per_cluster: int = MIN_FUNDS_PER_CLUSTER,
) -> dict[str, Any]:
    try:
        output_dir.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError as exc:
        raise PolicyClusterControlError("output must stay under the repository tmp directory") from exc
    if not output_dir.name.startswith("policy_cluster_control_"):
        raise PolicyClusterControlError("output must start with policy_cluster_control_")
    relations = _read_jsonl(relations_path)
    clusters = build_clusters(relations)
    fund_codes = sorted({fund for cluster in clusters.values() for fund in cluster["fund_codes"]})
    nav, nav_audit = load_nav_series(nav_dir, fund_codes, nav_paths=nav_paths)
    benchmark, benchmark_members = _build_benchmark(nav)
    research_config = {
        "min_clusters": int(min_clusters),
        "min_funds_per_cluster": int(min_funds_per_cluster),
    }
    resolved_nav_paths = {
        code: Path(nav_audit[code]["path"]) for code in sorted(nav_audit)
    }
    _guard_output_lineage(
        output_dir,
        relations_path=relations_path,
        nav_paths=resolved_nav_paths,
        research_config=research_config,
    )

    periods: dict[int, list[dict[str, Any]]] = {}
    summaries: dict[str, Any] = {}
    signal_dates = sorted({date_text for date_text, _ in clusters})
    for horizon in HORIZONS:
        current = build_cluster_periods(
            clusters,
            nav,
            benchmark,
            horizon=horizon,
            min_clusters=min_clusters,
            min_funds_per_cluster=min_funds_per_cluster,
        )
        periods[horizon] = current
        summaries[str(horizon)] = _ic_summary(current, 12, total_periods=len(signal_dates))

    independent: dict[str, Any] = {}
    independent_dates: dict[int, list[str]] = {}
    for horizon in HORIZONS:
        kept, counts = _independent_dates(signal_dates, benchmark, horizon)
        independent_dates[horizon] = kept
        independent[str(horizon)] = {
            **counts,
            "ic": _ic_summary(
                [row for row in periods[horizon] if row["event_date"] in set(kept)],
                12,
                total_periods=len(kept),
            ),
        }

    blockers = [
        "cluster_control_is_not_factor_promotion",
        "legacy_nav_semantics_unproven",
        "historical_fund_membership_not_proven",
        "historical_signal_availability_not_proven",
        "mapping_candidates_not_formally_approved",
        "fund_return_source_not_approved",
        "backtest_credibility_gate_blocked",
    ]
    if any(not item["valid"] for item in summaries.values()):
        blockers.append("insufficient_cluster_ic_periods")
    if any(not item["ic"]["valid"] for item in independent.values()):
        blockers.append("insufficient_independent_cluster_windows")
    summary = {
        "schema": VERSION,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {"relations": str(relations_path.resolve()), "nav_dir": str(nav_dir.resolve()) if nav_paths is None else None, "nav_source": "persistent_store" if nav_paths is not None else "local_directory"},
        "research_config": research_config,
        "method": "equal weight across THS clusters; equal weight funds within each cluster; excess return against dynamic fund benchmark",
        "cluster_count": len(clusters),
        "signal_date_count": len(signal_dates),
        "fund_count": len(fund_codes),
        "return_basis": RETURN_BASIS,
        "benchmark_member_min": int(benchmark_members.loc[benchmark.index].min()),
        "benchmark_member_max": int(benchmark_members.loc[benchmark.index].max()),
        "results": {
            "cluster_equal_weighted_ic": summaries,
            "independent_cluster_ic": independent,
            "periods": {str(horizon): rows for horizon, rows in periods.items()},
        },
        "formal_status": {
            "cluster_control_computation_complete": True,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": blockers,
        },
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    periods_path = output_dir / "cluster_ic_periods.jsonl"
    summary_path = output_dir / "research_summary.json"
    manifest_path = output_dir / "manifest.json"
    periods_path.write_text(
        "".join(_canonical({"horizon": horizon, **row}) + "\n" for horizon in HORIZONS for row in periods[horizon]),
        encoding="utf-8",
        newline="\n",
    )
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "artifact_type": "policy_cluster_control_manifest",
        "artifact_version": VERSION,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "inputs": {
            "relations": {"path": str(relations_path.resolve()), "sha256": _sha256(relations_path)},
            "nav_files": [{"code": code, "path": nav_audit[code]["path"], "sha256": nav_audit[code]["sha256"]} for code in sorted(nav_audit)],
        },
        "research_config": research_config,
        "outputs": {
            "periods": {"path": str(periods_path.resolve()), "sha256": _sha256(periods_path)},
            "summary": {"path": str(summary_path.resolve()), "sha256": _sha256(summary_path)},
        },
        "summary": summary,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relations", type=Path, default=None)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--min-clusters", type=int, default=MIN_CLUSTERS)
    parser.add_argument("--min-funds-per-cluster", type=int, default=MIN_FUNDS_PER_CLUSTER)
    args = parser.parse_args(argv)
    try:
        if args.offline and args.relations is not None:
            raise PolicyClusterControlError("--offline cannot be combined with --relations")
        relations_from_store = args.relations is None
        relations = args.relations
        nav_paths = None
        if relations is None:
            relations = latest_view_path(
                args.store_root,
                view_type=POLICY_FACTOR_VIEW_TYPE,
                logical_name="policy.fund_applicability.relations",
                dataset_id=args.dataset_id,
            )
            if relations is None:
                if args.offline:
                    raise PolicyClusterControlError("persistent fund relations are missing")
                relations = DEFAULT_RELATIONS
        relation_rows = _read_jsonl(relations)
        fund_codes = sorted({str(row.get("fund_code") or "") for row in relation_rows if str(row.get("fund_code") or "").strip()})
        if relations_from_store:
            persisted_nav = latest_view_paths(
                args.store_root,
                view_type="fund_nav_input",
                logical_prefix="fund.nav.",
                logical_names=[f"fund.nav.{code}" for code in fund_codes],
                dataset_id=args.dataset_id,
                require_complete=args.offline,
                require_common_round=True,
            )
            if persisted_nav:
                nav_paths = {name.rsplit(".", 1)[-1]: path for name, path in persisted_nav.items()}
                if set(nav_paths) != set(fund_codes):
                    raise PolicyClusterControlError("persistent fund NAV input set is incomplete")
        manifest = run_control(
            relations,
            args.nav_dir,
            args.output_dir,
            nav_paths=nav_paths,
            min_clusters=args.min_clusters,
            min_funds_per_cluster=args.min_funds_per_cluster,
        )
    except (OSError, LocalResearchStoreError, PolicyClusterControlError) as exc:
        print(f"policy cluster control blocked: {exc}")
        return 2
    print(
        "policy cluster control: "
        f"clusters={manifest['summary']['cluster_count']}, dates={manifest['summary']['signal_date_count']}, "
        f"funds={manifest['summary']['fund_count']}, research_only=true, factor_ready=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
