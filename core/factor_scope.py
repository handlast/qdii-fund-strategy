"""Research-only routing from factor targets to related fund pools.

Industry and policy factors are not market-wide by default.  A target that
cannot be mapped to an explicit industry pool stays ``unknown``; it never
falls back to the full fund universe.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping, Sequence
from typing import Any


ROUTING_VERSION = "factor-fund-scope-v1"
SCOPE_RESOLVED = "resolved"
SCOPE_PARTIAL = "partial"
SCOPE_UNKNOWN = "unknown"
FUND_IN_SCOPE = "in_scope"
FUND_NOT_APPLICABLE = "not_applicable"
FUND_SCOPE_UNKNOWN = "unknown_scope"
MEMBERSHIP_BASIS = "industry_fund_pool_name_keyword_static_research_proxy"


# These are deliberately explicit research mappings.  They are routing
# proxies, not an official industry taxonomy or a production fund universe.
POLICY_SECTOR_TO_INDUSTRY_CODES: dict[str, tuple[str, ...]] = {
    "农业": ("881101", "881102", "881103"),
    "农林牧渔": ("881101", "881102", "881103"),
    "汽车": ("881125", "881126", "881128"),
    "汽车行业": ("881125", "881126", "881128"),
    "新能源": ("881279", "881280", "881281", "881282"),
    "科技": ("881121", "881129", "881130", "881162", "881271", "881272"),
    "消费": (
        "881125", "881126", "881128", "881131", "881132", "881133",
        "881134", "881139", "881158", "881160", "881173", "881174",
    ),
    "基建": ("881115", "881116", "881145", "881148", "881149"),
    "医药": ("881140", "881141", "881142", "881143", "881144", "881175"),
    "金融": ("881153", "881155", "881156", "881157", "881283"),
    "军工": ("881166", "881276"),
    "环保": ("881181", "881284"),
    "通信": ("881129", "881162"),
}


POLICY_SUBSET_TO_INDUSTRY_CODES: dict[str, tuple[str, ...]] = {
    "agri_machinery": ("881118",),
    "feed": ("881102", "881103"),
    "seed": ("881101",),
    "vet_drug": ("881140", "881142", "881143"),
    "aquatic": ("881102", "881103"),
    "grain": ("881101", "881103"),
    "exhibition": ("881179",),
    "fishery_enforcement": ("881102",),
    "fertilizer": ("881263", "881108", "881109"),
    "livestock": ("881102",),
    "livestock_disposal": ("881181", "881284"),
    "new_agri_entities": ("881101",),
    "quality_agri": ("881101", "881103"),
    "agri_market": ("881159", "881103"),
    "central_investment": ("881115", "881116"),
}

POLICY_SUBSET_NAME_TO_ID: dict[str, str] = {
    "农机": "agri_machinery",
    "饲料": "feed",
    "种业": "seed",
    "兽药": "vet_drug",
    "水产": "aquatic",
    "粮食": "grain",
    "展会活动": "exhibition",
    "渔政执法": "fishery_enforcement",
    "农资肥料": "fertilizer",
    "养殖": "livestock",
    "病死畜禽无害化": "livestock_disposal",
    "新型农业经营主体": "new_agri_entities",
    "三品一标": "quality_agri",
    "农产品产地市场": "agri_market",
    "中央预算内投资农业项目": "central_investment",
}


def _normalise_code(value: object) -> str | None:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit() or len(text) > 6:
        return None
    return text.zfill(6)


def _unique_text(values: Sequence[object] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


def _pool_funds(entry: object) -> tuple[str, ...]:
    if not isinstance(entry, Mapping):
        return ()
    values = entry.get("funds")
    if not isinstance(values, (list, tuple, set)):
        return ()
    codes = {_normalise_code(value) for value in values}
    return tuple(sorted(code for code in codes if code is not None))


def _normalised_pools(
    industry_pools: Mapping[object, object],
) -> dict[str, object]:
    return {
        code: entry
        for raw_code, entry in industry_pools.items()
        if (code := _normalise_code(raw_code)) is not None
    }


@dataclass(frozen=True)
class FactorFundScope:
    """Resolved target scope for one research factor or policy event."""

    target_kind: str
    target_ids: tuple[str, ...]
    target_names: tuple[str, ...]
    industry_codes: tuple[str, ...]
    fund_codes: tuple[str, ...]
    status: str
    reason_codes: tuple[str, ...] = ()
    routing_version: str = ROUTING_VERSION
    membership_basis: str = MEMBERSHIP_BASIS
    unknown_fund_codes: tuple[str, ...] = ()
    # Historical as-of routing metadata is optional so the current snapshot
    # resolver remains wire-compatible.  Historical callers populate these
    # fields from official, visibility-qualified evidence only.
    as_of_status: str = "not_requested"
    as_of: str | None = None
    report_date: str | None = None
    publication_datetime: str | None = None
    available_datetime: str | None = None
    source_hashes: tuple[str, ...] = ()
    industry_mapping_version: str | None = None
    as_of_details: tuple[dict[str, Any], ...] = ()
    fund_identity_labels: tuple[tuple[str, str | None, str], ...] = ()
    research_only: bool = True
    gate_unlock: bool = False
    production_allowed: bool = False

    @property
    def fund_count(self) -> int:
        return len(self.fund_codes)

    def fund_label(self, fund_code: object, share_class: object | None = None) -> str:
        if share_class is None and isinstance(fund_code, Mapping):
            share_class = fund_code.get("share_class")
            fund_code = fund_code.get("fund_code", fund_code.get("code"))
        elif share_class is None and isinstance(fund_code, (tuple, list)):
            if fund_code:
                share_class = fund_code[1] if len(fund_code) > 1 else None
                fund_code = fund_code[0]
        code = _normalise_code(fund_code)
        if code is None:
            return FUND_SCOPE_UNKNOWN
        if share_class is not None or self.fund_identity_labels:
            normalized_share = str(share_class).strip().upper() if share_class is not None else None
            exact = {
                (item[0], item[1]): item[2]
                for item in self.fund_identity_labels
            }.get((code, normalized_share))
            if exact is not None:
                return exact
            if share_class is not None:
                return FUND_SCOPE_UNKNOWN
            labels = {
                item[2]
                for item in self.fund_identity_labels
                if item[0] == code
            }
            if len(labels) == 1:
                return next(iter(labels))
            if len(labels) > 1:
                return FUND_SCOPE_UNKNOWN
        if code in self.unknown_fund_codes:
            return FUND_SCOPE_UNKNOWN
        if self.status == SCOPE_UNKNOWN:
            return FUND_SCOPE_UNKNOWN
        return FUND_IN_SCOPE if code in self.fund_codes else FUND_NOT_APPLICABLE

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "target_kind": self.target_kind,
            "target_ids": list(self.target_ids),
            "target_names": list(self.target_names),
            "industry_codes": list(self.industry_codes),
            "fund_codes": list(self.fund_codes),
            "fund_count": self.fund_count,
            "status": self.status,
            "reason_codes": list(self.reason_codes),
            "routing_version": self.routing_version,
            "membership_basis": self.membership_basis,
            "unknown_fund_codes": list(self.unknown_fund_codes),
        }
        if self.as_of_status != "not_requested" or any(
            value is not None
            for value in (
                self.as_of,
                self.report_date,
                self.publication_datetime,
                self.available_datetime,
                self.industry_mapping_version,
            )
        ) or self.source_hashes or self.as_of_details or self.fund_identity_labels:
            result.update({
                "as_of_status": self.as_of_status,
                "as_of": self.as_of,
                "report_date": self.report_date,
                "publication_datetime": self.publication_datetime,
                "available_datetime": self.available_datetime,
                "source_hashes": list(self.source_hashes),
                "industry_mapping_version": self.industry_mapping_version,
                "as_of_details": [dict(item) for item in self.as_of_details],
                "fund_identity_labels": [
                {
                    "fund_code": code,
                    "share_class": share,
                    "label": label,
                }
                for code, share, label in self.fund_identity_labels
                ],
                "research_only": self.research_only,
                "gate_unlock": self.gate_unlock,
                "production_allowed": self.production_allowed,
            })
        return result


def resolve_industry_scope(
    industry_codes: Sequence[object],
    industry_pools: Mapping[object, object] | None = None,
    *,
    repository: object | None = None,
    run_id: str | None = None,
) -> FactorFundScope:
    """Resolve explicit industry codes to their related research fund pool."""

    if repository is not None or industry_pools is None:
        return resolve_classification_industry_scope(industry_codes, repository, run_id=run_id)

    requested = _unique_text(industry_codes)
    pools = _normalised_pools(industry_pools)
    resolved_codes: set[str] = set()
    funds: set[str] = set()
    reasons: list[str] = []
    for raw_code in requested:
        code = _normalise_code(raw_code)
        if code is None:
            reasons.append("invalid_industry_code")
            continue
        entry = pools.get(code)
        if entry is None:
            reasons.append("industry_pool_missing")
            continue
        pool_funds = _pool_funds(entry)
        if not pool_funds:
            reasons.append("industry_pool_empty")
            continue
        resolved_codes.add(code)
        funds.update(pool_funds)

    if not requested:
        status = SCOPE_UNKNOWN
        reasons.append("industry_target_missing")
    elif not resolved_codes:
        status = SCOPE_UNKNOWN
    elif len(resolved_codes) < len(requested) or reasons:
        status = SCOPE_PARTIAL
    else:
        status = SCOPE_RESOLVED

    return FactorFundScope(
        target_kind="industry",
        target_ids=requested,
        target_names=(),
        industry_codes=tuple(sorted(resolved_codes)),
        fund_codes=tuple(sorted(funds)),
        status=status,
        reason_codes=tuple(sorted(set(reasons))),
    )


def resolve_policy_scope(
    *,
    target_ids: Sequence[object] = (),
    target_names: Sequence[object] = (),
    industry_codes: Sequence[object] = (),
    industry_pools: Mapping[object, object] | None = None,
    repository: object | None = None,
    run_id: str | None = None,
    policy_id: str = "scope",
    claim_id: str = "scope",
) -> FactorFundScope:
    """Resolve policy target IDs/names to related industry fund pools.

    ``target_ids`` may be normalized policy subset IDs or explicit six-digit
    industry codes.  Unknown targets remain unknown and never receive a full
    market fallback.
    """

    if repository is not None or industry_pools is None:
        return resolve_classification_policy_scope(
            target_ids=target_ids,
            target_names=target_names,
            industry_codes=industry_codes,
            repository=repository,
            run_id=run_id,
            policy_id=policy_id,
            claim_id=claim_id,
        )

    ids = _unique_text(target_ids)
    names = _unique_text(target_names)
    codes: set[str] = set()
    reasons: list[str] = []

    for target_id in ids:
        direct_code = _normalise_code(target_id)
        if direct_code is not None:
            codes.add(direct_code)
        elif target_id in POLICY_SUBSET_TO_INDUSTRY_CODES:
            codes.update(POLICY_SUBSET_TO_INDUSTRY_CODES[target_id])
        else:
            reasons.append("policy_target_unmapped")

    for name in names:
        mapped = POLICY_SECTOR_TO_INDUSTRY_CODES.get(name)
        if mapped is None:
            subset_id = POLICY_SUBSET_NAME_TO_ID.get(name)
            mapped = POLICY_SUBSET_TO_INDUSTRY_CODES.get(subset_id or "")
        if mapped is None:
            reasons.append("policy_sector_unmapped")
        else:
            codes.update(mapped)

    for code in industry_codes:
        normalised = _normalise_code(code)
        if normalised is None:
            reasons.append("invalid_industry_code")
        else:
            codes.add(normalised)

    if not ids and not names and not industry_codes:
        reasons.append("policy_target_missing")

    scope = resolve_industry_scope(tuple(sorted(codes)), industry_pools)
    all_reasons = tuple(sorted(set((*scope.reason_codes, *reasons))))
    if scope.status == SCOPE_UNKNOWN:
        status = SCOPE_UNKNOWN
    elif reasons or scope.status == SCOPE_PARTIAL:
        status = SCOPE_PARTIAL
    else:
        status = SCOPE_RESOLVED
    return FactorFundScope(
        target_kind="policy",
        target_ids=ids,
        target_names=names,
        industry_codes=scope.industry_codes,
        fund_codes=scope.fund_codes,
        status=status,
        reason_codes=all_reasons,
    )


def resolve_policy_matches(
    matches: Sequence[Mapping[str, object]],
    industry_pools: Mapping[object, object],
) -> FactorFundScope:
    """Resolve normalized ``matched_subsets`` rows without broad fallback."""

    target_ids = []
    target_names = []
    for match in matches:
        if not isinstance(match, Mapping):
            continue
        subset_id = match.get("subset_id")
        if subset_id:
            target_ids.append(subset_id)
        elif match.get("name"):
            target_names.append(match["name"])
        target_ids.extend(
            value for value in (match.get("target_ids") or [])
            if value
        )
        target_names.extend(
            value for value in (match.get("target_names") or [])
            if value
        )
    return resolve_policy_scope(
        target_ids=target_ids,
        target_names=target_names,
        industry_pools=industry_pools,
    )


def label_funds(
    fund_codes: Sequence[object],
    scope: FactorFundScope,
) -> dict[str, str]:
    """Label all candidate funds without treating unrelated funds as failures."""

    normalised = sorted(
        code for code in (_normalise_code(value) for value in fund_codes)
        if code is not None
    )
    return {code: scope.fund_label(code) for code in normalised}


def resolve_classification_industry_scope(
    industry_codes: Sequence[object],
    repository: object | None = None,
    *,
    run_id: str | None = None,
) -> FactorFundScope:
    """Resolve a factor scope from evidence in the independent fund DB.

    Positive observed exposure is ``in_scope``.  A fund with a failed or
    incomplete classification is ``unknown``; it is never silently treated
    as an unrelated control.  This is intentionally separate from the legacy
    name-keyword pool resolver above.
    """

    from core.fund_classification import ClassificationRepository, normalize_industry_code

    requested: list[str] = []
    reasons: list[str] = []
    for raw in _unique_text(industry_codes):
        try:
            requested.append(normalize_industry_code(raw))
        except Exception:
            reasons.append("invalid_industry_code")
    requested = list(dict.fromkeys(requested))
    if repository is None:
        repository = ClassificationRepository()
    elif not hasattr(repository, "fund_codes_for_industry_scope"):
        repository = ClassificationRepository(repository)
    if not requested:
        return FactorFundScope(
            target_kind="industry",
            target_ids=(),
            target_names=(),
            industry_codes=(),
            fund_codes=(),
            status=SCOPE_UNKNOWN,
            reason_codes=tuple(sorted(set((*reasons, "industry_target_missing")))),
            membership_basis="fund_classification_evidence_v1",
        )
    groups = repository.fund_codes_for_industry_scope(requested, run_id=run_id)
    in_scope = tuple(groups.get("in_scope", ()))
    unknown = tuple(groups.get("unknown", ()))
    if not in_scope and unknown:
        status = SCOPE_UNKNOWN
    elif unknown or reasons:
        status = SCOPE_PARTIAL
    elif in_scope:
        status = SCOPE_RESOLVED
    else:
        status = SCOPE_UNKNOWN
        reasons.append("classification_run_missing")
    return FactorFundScope(
        target_kind="industry",
        target_ids=tuple(requested),
        target_names=(),
        industry_codes=tuple(requested),
        fund_codes=in_scope,
        status=status,
        reason_codes=tuple(sorted(set(reasons))),
        membership_basis="fund_classification_evidence_v1",
        unknown_fund_codes=unknown,
    )


def resolve_classification_policy_scope(
    *,
    target_ids: Sequence[object] = (),
    target_names: Sequence[object] = (),
    industry_codes: Sequence[object] = (),
    repository: object | None = None,
    run_id: str | None = None,
    policy_id: str = "scope",
    claim_id: str = "scope",
) -> FactorFundScope:
    """Resolve policy targets through the versioned classification DB."""

    from core.fund_classification import ClassificationRepository, claim_target_industries

    if repository is None:
        repository = ClassificationRepository()
    elif not hasattr(repository, "fund_codes_for_industry_scope"):
        repository = ClassificationRepository(repository)
    claim = {
        "policy_id": policy_id,
        "claim_id": claim_id,
        "target_id": list(target_ids),
        "target_name": list(target_names),
        "industry_codes": list(industry_codes),
    }
    overrides = repository.policy_mapping_overrides(policy_id=policy_id, claim_id=claim_id)
    codes = claim_target_industries(claim, mapping_overrides=overrides)
    scope = resolve_classification_industry_scope(codes, repository, run_id=run_id)
    return FactorFundScope(
        target_kind="policy",
        target_ids=_unique_text(target_ids),
        target_names=_unique_text(target_names),
        industry_codes=scope.industry_codes,
        fund_codes=scope.fund_codes,
        status=scope.status,
        reason_codes=scope.reason_codes,
        membership_basis=scope.membership_basis,
        unknown_fund_codes=scope.unknown_fund_codes,
    )


def resolve_historical_industry_scope(
    industry_codes: Sequence[object],
    as_of: object,
    *,
    membership_store: object,
) -> FactorFundScope:
    """Resolve historical industry membership without changing the snapshot route.

    The implementation lives in the independent historical research store so
    that this public routing module remains usable by existing current-snapshot
    callers.  Importing lazily also avoids a module cycle during package load.
    """

    from core.historical_fund_pool import resolve_historical_industry_scope as _resolve

    return _resolve(industry_codes, as_of, membership_store=membership_store)


resolve_classification_scope = resolve_classification_industry_scope


__all__ = [
    "FUND_IN_SCOPE",
    "FUND_NOT_APPLICABLE",
    "FUND_SCOPE_UNKNOWN",
    "FactorFundScope",
    "MEMBERSHIP_BASIS",
    "POLICY_SECTOR_TO_INDUSTRY_CODES",
    "POLICY_SUBSET_NAME_TO_ID",
    "POLICY_SUBSET_TO_INDUSTRY_CODES",
    "ROUTING_VERSION",
    "SCOPE_PARTIAL",
    "SCOPE_RESOLVED",
    "SCOPE_UNKNOWN",
    "label_funds",
    "resolve_industry_scope",
    "resolve_classification_industry_scope",
    "resolve_classification_policy_scope",
    "resolve_classification_scope",
    "resolve_historical_industry_scope",
    "resolve_policy_matches",
    "resolve_policy_scope",
]
