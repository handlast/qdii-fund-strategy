"""Read-only discovery helpers for persisted policy research views."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from core.local_research_store import LocalResearchStore, LocalResearchStoreError, sha256_bytes


POLICY_PERSISTENCE_VERSION = "policy-persistent-research-v2"
POLICY_INPUT_VIEW_TYPE = "policy_input"
POLICY_PANEL_VIEW_TYPE = "policy_event_panel"
POLICY_FACTOR_VIEW_TYPE = "policy_factor_research"
FUND_NAV_VIEW_TYPE = "fund_nav_input"
DEFAULT_POLICY_DATASET_ID = "policy_factor_union_20260830_r01"


def _intact_view_path(root: Path, view: dict[str, Any]) -> Path:
    if str(view.get("status") or "") != "research_only":
        raise LocalResearchStoreError(
            f"persisted view is not research-only: {view['view_id']}"
        )
    output_path = (root / str(view["output_relative_path"])).resolve()
    try:
        output_path.relative_to(root)
    except ValueError as exc:
        raise LocalResearchStoreError(
            f"persisted view escapes store root: {view['view_id']}"
        ) from exc
    if not output_path.is_file():
        raise LocalResearchStoreError(f"persisted view output missing: {output_path}")
    actual = sha256_bytes(output_path.read_bytes())
    if actual != str(view["output_sha256"]).lower():
        raise LocalResearchStoreError(
            f"persisted view hash mismatch: {view['view_id']}"
        )
    return output_path


def _select_latest_view(
    views: Sequence[dict[str, Any]],
    *,
    logical_name: str,
    dataset_id: str | None = None,
) -> dict[str, Any] | None:
    matches = [
        view
        for view in views
        if isinstance(view.get("selector"), dict)
        and view["selector"].get("logical_name") == logical_name
        and (
            dataset_id is None
            or view["selector"].get("dataset_id") == dataset_id
        )
    ]
    if not matches:
        return None
    if dataset_id is None:
        lineages = {
            (
                view["selector"].get("dataset_id"),
                str(view.get("output_sha256") or "").lower(),
            )
            for view in matches
        }
        if len(lineages) > 1:
            raise LocalResearchStoreError(
                f"multiple persisted view versions for {logical_name}; "
                "specify dataset_id"
            )
    return max(
        matches,
        key=lambda view: (str(view.get("created_at", "")), view["view_id"]),
    )


def latest_view(
    store_root: Path | str,
    *,
    view_type: str,
    logical_name: str,
    dataset_id: str | None = None,
) -> dict[str, Any] | None:
    """Return the newest intact view for a logical name.

    A catalog entry with a missing or hash-mismatched file is an integrity
    error, not a reason to silently fall back to an older view.
    """

    root = Path(store_root).resolve()
    if not (root / "catalog.sqlite3").is_file():
        return None
    store = LocalResearchStore(root)
    selected = _select_latest_view(
        store.list_views(view_type=view_type),
        logical_name=logical_name,
        dataset_id=dataset_id,
    )
    if selected is None:
        return None
    store.observation_round_ids(selected["input_observation_ids"])
    output_path = _intact_view_path(root, selected)
    return selected | {"output_path": output_path}


def latest_view_path(
    store_root: Path | str,
    *,
    view_type: str,
    logical_name: str,
    dataset_id: str | None = None,
) -> Path | None:
    selected = latest_view(
        store_root,
        view_type=view_type,
        logical_name=logical_name,
        dataset_id=dataset_id,
    )
    return None if selected is None else Path(selected["output_path"])


def latest_view_paths(
    store_root: Path | str,
    *,
    view_type: str,
    logical_prefix: str,
    logical_names: Sequence[str] | None = None,
    dataset_id: str | None = None,
    require_complete: bool = False,
    require_common_round: bool = False,
) -> dict[str, Path]:
    """Resolve a coherent set of newest intact views under one prefix.

    ``require_common_round`` prevents a refresh of only part of a dataset from
    silently producing a mixed-vintage input set.  ``require_complete`` is
    useful for offline runs where falling back to a temporary or source
    directory would violate the caller's isolation contract.
    """

    root = Path(store_root).resolve()
    if not (root / "catalog.sqlite3").is_file():
        if require_complete:
            raise LocalResearchStoreError(
                f"persistent store catalog not found: {root / 'catalog.sqlite3'}"
            )
        return {}
    store = LocalResearchStore(root)
    wanted = (
        {str(value).strip() for value in logical_names if str(value).strip()}
        if logical_names is not None
        else None
    )
    matching_views: dict[str, list[dict[str, Any]]] = {}
    for row in store.list_views(view_type=view_type):
        selector = row.get("selector")
        if not isinstance(selector, dict):
            continue
        name = str(selector.get("logical_name", ""))
        if not name.startswith(logical_prefix):
            continue
        if wanted is not None and name not in wanted:
            continue
        if dataset_id is not None and selector.get("dataset_id") != dataset_id:
            continue
        matching_views.setdefault(name, []).append(row)
    names = sorted(matching_views)
    if wanted is not None and require_complete:
        missing = sorted(wanted - set(names))
        if missing:
            raise LocalResearchStoreError(
                "persistent view set is incomplete: " + ", ".join(missing)
            )
    result: dict[str, Path] = {}
    selected_rows: list[dict[str, Any]] = []
    for name in names:
        selected = _select_latest_view(
            matching_views[name],
            logical_name=name,
            dataset_id=dataset_id,
        )
        if selected is None:
            continue
        result[name] = _intact_view_path(root, selected)
        selected_rows.append(selected)
    if require_common_round and selected_rows:
        view_round_ids = {
            str(view["selector"].get("view_round_id") or "").strip()
            for view in selected_rows
            if isinstance(view.get("selector"), dict)
        }
        if view_round_ids and "" not in view_round_ids:
            if len(view_round_ids) != 1:
                raise LocalResearchStoreError(
                    "persistent view set has mixed acquisition rounds (view rounds): "
                    + ", ".join(sorted(view_round_ids))
                )
            # Dependencies may legitimately span an input round and a derived
            # artifact round.  Validate that they exist and are successful,
            # but use the explicit view round for version coherence.
            for view in selected_rows:
                observation_ids = view.get("input_observation_ids")
                if not isinstance(observation_ids, list) or not observation_ids:
                    raise LocalResearchStoreError(
                        f"persisted view has no input observations: {view['view_id']}"
                    )
                store.observation_round_ids(observation_ids)
            return result

        # Legacy views predate the explicit view-round marker.  Preserve the
        # strict dependency-round check for those records.
        round_ids: set[str] = set()
        for view in selected_rows:
            observation_ids = view.get("input_observation_ids")
            if not isinstance(observation_ids, list) or not observation_ids:
                raise LocalResearchStoreError(
                    f"persisted view has no input observations: {view['view_id']}"
                )
            view_rounds = set(store.observation_round_ids(observation_ids).values())
            if len(view_rounds) != 1:
                raise LocalResearchStoreError(
                    f"persisted view has mixed acquisition rounds: {view['view_id']}"
                )
            round_ids.update(view_rounds)
        if len(round_ids) != 1:
            raise LocalResearchStoreError(
                "persistent view set has mixed acquisition rounds: "
                + ", ".join(sorted(round_ids))
            )
    return result


__all__ = [
    "DEFAULT_POLICY_DATASET_ID",
    "POLICY_FACTOR_VIEW_TYPE",
    "FUND_NAV_VIEW_TYPE",
    "POLICY_INPUT_VIEW_TYPE",
    "POLICY_PANEL_VIEW_TYPE",
    "POLICY_PERSISTENCE_VERSION",
    "latest_view",
    "latest_view_path",
    "latest_view_paths",
]
