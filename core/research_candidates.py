"""Pure, local-only research candidate generation.

The scanner consumes already-fetched artifacts. It never calls an LLM, network
client, broker, or order path. Missing or stale inputs remain visible and are
never replaced with fabricated values.
"""

from __future__ import annotations

import csv
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

US_QDII_KEYWORDS = (
    "美国",
    "美股",
    "标普",
    "纳斯达克",
    "纳指",
    "道琼斯",
    "美国科技",
    "S&P",
    "SP500",
)
DIVIDEND_KEYWORDS = ("红利", "股息", "高股息", "低波红利", "红利低波")
FUND_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("新能源", "碳中和", "锂", "电池", "光伏", "风电", "储能", "充电桩", "电动车"),
    "科技": ("半导体", "芯片", "AI", "人工智能", "算力", "云计算", "软件", "数字经济", "互联网", "科技"),
    "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游"),
    "基建": ("基建", "铁路", "公路", "水利", "城建"),
    "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康"),
    "金融": ("银行", "保险", "券商", "地产", "房地产"),
    "军工": ("军工", "国防", "航天", "航空"),
    "农业": ("农业", "种业", "粮食", "畜牧", "渔业"),
    "环保": ("环保", "碳中和", "碳达峰", "污染治理"),
    "数字经济": ("数字经济", "数据要素", "数字人民币", "智慧城市"),
}
SECTOR_ALIASES = {
    "计算机": "科技",
    "电子": "科技",
    "通信": "科技",
    "传媒": "科技",
    "电力设备": "新能源",
    "汽车": "新能源",
    "食品饮料": "消费",
    "家用电器": "消费",
    "商贸零售": "消费",
    "社会服务": "消费",
    "美容护理": "消费",
    "医药生物": "医药",
    "银行": "金融",
    "非银金融": "金融",
    "房地产": "金融",
    "建筑材料": "基建",
    "建筑装饰": "基建",
    "交通运输": "基建",
    "钢铁": "基建",
    "有色金属": "基建",
    "石油石化": "基建",
    "国防军工": "军工",
    "农林牧渔": "农业",
    "公用事业": "环保",
}
DEFAULT_PURCHASE_MAX_AGE_DAYS = 7
ERROR_CODES = {
    "SOURCE_MISSING",
    "FETCH_FAILED",
    "PARSE_FAILED",
    "STALE_DATA",
    "FUND_MAPPING_MISSING",
    "PURCHASE_STATUS_UNKNOWN",
    "PURCHASE_PAUSED",
}
REQUIRED_CANDIDATE_FIELDS = (
    "fund_code",
    "fund_name",
    "share_class",
    "candidate_amount",
    "generated_at",
    "data_as_of",
    "source_summary",
    "freshness",
    "missing_fields",
    "reasons",
    "producer",
    "producer_version",
)


def _as_text(value: object) -> str:
    return str(value or "").strip()


def _code(value: object) -> str:
    text = _as_text(value)
    return text.zfill(6) if text.isdigit() else text


def _parse_date(value: object) -> date | None:
    text = _as_text(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _number(value: object, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _canonical_sector(value: object) -> str:
    sector = _as_text(value)
    return SECTOR_ALIASES.get(sector, sector)


def _issue(
    code: str,
    severity: str,
    stage: str,
    message: str,
    *,
    recoverable: bool = True,
    **context: object,
) -> dict[str, object]:
    record: dict[str, object] = {
        "code": code,
        "severity": severity,
        "stage": stage,
        "message": message,
        "recoverable": recoverable,
    }
    record.update({key: value for key, value in context.items() if value not in (None, "")})
    return record


def _normalise_fund(row: Mapping[str, object]) -> dict[str, object]:
    name = _as_text(row.get("fund_name") or row.get("name"))
    fund_code = _code(row.get("fund_code") or row.get("code"))
    fund_type = _as_text(row.get("fund_type") or row.get("type"))
    share_class = _as_text(row.get("share_class"))
    if not share_class:
        match = re.search(r"(?:^|[\s(（])([ABC])(?:$|[)）\s])", name, re.I)
        share_class = match.group(1).upper() if match else ""
    return {
        "fund_code": fund_code,
        "fund_name": name,
        "fund_type": fund_type,
        "share_class": share_class,
        "sectors": tuple(
            _as_text(item)
            for item in (row.get("sectors") or row.get("sector") or [])
            if _as_text(item)
        )
        if isinstance(row.get("sectors") or row.get("sector"), (list, tuple))
        else tuple(filter(None, (_as_text(row.get("sector")),))),
    }


def load_fund_catalog(path: str | Path) -> list[dict[str, object]]:
    """Load a JSON mapping or CSV catalog without network access."""
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    if source.suffix.lower() == ".json":
        payload = json.loads(source.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return [
                _normalise_fund({"fund_code": code, "fund_name": name})
                for code, name in payload.items()
            ]
        if isinstance(payload, list):
            return [_normalise_fund(row) for row in payload if isinstance(row, dict)]
        raise ValueError("fund catalog JSON must be an object or list")

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        return [_normalise_fund(row) for row in csv.DictReader(handle)]


def load_us_qdii_pool(path: str | Path) -> dict[str, dict[str, object]]:
    """Load the manually reviewed, active US-QDII pool from a local CSV."""
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or not rows[0].get("fund_code"):
        raise ValueError("US-QDII pool requires a fund_code column")

    pool: dict[str, dict[str, object]] = {}
    for row in rows:
        code = _code(row.get("fund_code"))
        if not code:
            continue
        active = _as_text(row.get("active")).lower() in {"1", "true", "yes", "y", "active"}
        if not active:
            continue
        pool[code] = {
            "fund_code": code,
            "fund_name": _as_text(row.get("fund_name")),
            "category": _as_text(row.get("category")),
            "reviewed_at": _as_text(row.get("reviewed_at")),
            "note": _as_text(row.get("note")),
        }
    return pool


def load_purchase_status_csv(path: str | Path) -> dict[str, dict[str, object]]:
    """Load locally collected purchase status once; never request a remote source."""
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    column_map = {
        "基金代码": "fund_code", "code": "fund_code", "fund": "fund_code",
        "基金简称": "fund_name", "基金名称": "fund_name",
        "申购状态": "purchase_status", "status": "purchase_status",
        "日累计限定金额": "daily_purchase_limit", "daily_limit": "daily_purchase_limit",
        "购买起点": "min_purchase_amount",
        "净值日期": "purchase_as_of", "申购状态净值日期": "purchase_as_of",
        "purchase_nav_report_date": "purchase_as_of", "date": "purchase_as_of",
    }
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("purchase status CSV has no header")
        rows = list(reader)
    result: dict[str, dict[str, object]] = {}
    for raw in rows:
        row = {column_map.get(key, key): value for key, value in raw.items()}
        code = _code(row.get("fund_code"))
        if not code:
            continue
        prior = result.get(code)
        current_date = _parse_date(row.get("purchase_as_of"))
        prior_date = _parse_date(prior.get("purchase_as_of")) if prior else None
        if prior_date and (not current_date or current_date < prior_date):
            continue
        result[code] = row
    return result


def _classify_sector(text: object) -> str | None:
    value = _as_text(text)
    for sector, keywords in FUND_SECTOR_KEYWORDS.items():
        if any(keyword.lower() in value.lower() for keyword in keywords):
            return sector
    return None


def load_holdings_sector_map(path: str | Path) -> dict[str, tuple[str, ...]]:
    """Map local holdings to themes using deterministic stock-name keywords."""
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "fund_code" not in reader.fieldnames or "stock_name" not in reader.fieldnames:
            raise ValueError("holdings CSV requires fund_code and stock_name columns")
        rows = list(reader)

    weights: dict[str, dict[str, float]] = {}
    for row in rows:
        code = _code(row.get("fund_code"))
        sector = _classify_sector(row.get("stock_name"))
        if not code or not sector:
            continue
        weights.setdefault(code, {})[sector] = weights.setdefault(code, {}).get(sector, 0.0) + _number(row.get("weight_pct"))
    return {
        code: tuple(sector for sector, _ in sorted(by_sector.items(), key=lambda item: (-item[1], item[0])))
        for code, by_sector in weights.items()
    }


def us_qdii_match(fund: Mapping[str, object]) -> tuple[bool, list[str]]:
    text = " ".join(
        _as_text(fund.get(key)) for key in ("fund_name", "fund_type", "name", "type")
    )
    upper = text.upper()
    if "QDII" not in upper:
        return False, []
    hits = [keyword for keyword in US_QDII_KEYWORDS if keyword.upper() in upper]
    return bool(hits), hits


def dividend_match(fund: Mapping[str, object]) -> tuple[bool, list[str]]:
    text = " ".join(
        _as_text(fund.get(key)) for key in ("fund_name", "fund_type", "name", "type")
    )
    hits = [keyword for keyword in DIVIDEND_KEYWORDS if keyword in text]
    return bool(hits), hits


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_factor_snapshot(factor_dir: str | Path, target_date: date) -> dict[str, object]:
    path = Path(factor_dir) / f"{target_date.isoformat()}.json"
    if not path.exists():
        return {"date": target_date.isoformat(), "missing": [str(path)]}
    try:
        payload = _load_json(path)
    except (OSError, ValueError) as exc:
        return {"date": target_date.isoformat(), "missing": [f"{path}: {exc}"]}
    return payload if isinstance(payload, dict) else {"date": target_date.isoformat(), "missing": [str(path)]}


def _sector_rows(snapshot: Mapping[str, object]) -> list[dict[str, object]]:
    value = snapshot.get("sector_density")
    if isinstance(value, list):
        return [dict(row) for row in value if isinstance(row, dict)]
    return []


def _sector_score(
    row: Mapping[str, object],
) -> tuple[float, float, float, float, float, str]:
    return (
        _number(row.get("heat_7d"), _number(row.get("report_count"))),
        _number(row.get("momentum")),
        _number(row.get("report_attention_surprise")),
        _number(row.get("report_attention_breadth")),
        _number(row.get("report_attention_confirmation")),
        _as_text(row.get("sector")),
    )


def _fund_sectors(fund: Mapping[str, object], holdings_sectors: Iterable[str]) -> tuple[str, ...]:
    sectors = {_canonical_sector(item) for item in (fund.get("sectors") or []) if _as_text(item)}
    sectors.update(_canonical_sector(item) for item in holdings_sectors if _as_text(item))
    classified = _classify_sector(" ".join(_as_text(fund.get(key)) for key in ("fund_name", "fund_type")))
    if classified:
        sectors.add(classified)
    return tuple(sorted(sector for sector in sectors if sector))


def _purchase_state(
    row: Mapping[str, object] | None,
    target_date: date,
    max_age_days: int,
) -> dict[str, object]:
    if not row:
        return {
            "purchase_status": "UNKNOWN",
            "daily_purchase_limit": None,
            "purchase_as_of": None,
            "purchase_eligible": False,
            "purchase_reason": "申购状态缺失",
            "purchase_issue_code": "PURCHASE_STATUS_UNKNOWN",
        }
    status = _as_text(row.get("purchase_status") or row.get("status")).upper()
    limit_value = row.get("daily_purchase_limit") or row.get("daily_limit")
    limit = _number(limit_value, default=math.nan)
    as_of = _as_text(
        row.get("purchase_as_of") or row.get("purchase_nav_report_date") or row.get("date")
    ) or None
    status_date = _parse_date(as_of)
    if not status_date:
        return {
            "purchase_status": "UNKNOWN",
            "daily_purchase_limit": None if not math.isfinite(limit) else limit,
            "purchase_as_of": as_of,
            "purchase_eligible": False,
            "purchase_reason": "申购状态日期缺失或无法识别",
            "purchase_issue_code": "PURCHASE_STATUS_UNKNOWN",
        }
    if status_date > target_date or (target_date - status_date) > timedelta(days=max_age_days):
        return {
            "purchase_status": "UNKNOWN",
            "daily_purchase_limit": None if not math.isfinite(limit) else limit,
            "purchase_as_of": as_of,
            "purchase_eligible": False,
            "purchase_reason": "申购状态数据过期",
            "purchase_issue_code": "STALE_DATA",
        }
    if "暂停" in status or "CLOSED" in status or "SUSPEND" in status:
        eligible = False
        reason = "暂停申购"
        state = "PAUSED"
        issue_code = "PURCHASE_PAUSED"
    elif not status or status in {"UNKNOWN", "NAN", "NONE"}:
        eligible = False
        reason = "申购状态未知"
        state = "UNKNOWN"
        issue_code = "PURCHASE_STATUS_UNKNOWN"
    elif math.isfinite(limit) and limit <= 0:
        eligible = False
        reason = "申购额度为 0"
        state = "PAUSED"
        issue_code = "PURCHASE_PAUSED"
    else:
        eligible = True
        reason = "开放申购" if not math.isfinite(limit) else "有限购额度"
        state = "OPEN" if not math.isfinite(limit) else "LIMITED"
        issue_code = ""
    return {
        "purchase_status": state,
        "daily_purchase_limit": None if not math.isfinite(limit) else limit,
        "purchase_as_of": as_of,
        "purchase_eligible": eligible,
        "purchase_reason": reason,
        "purchase_issue_code": issue_code,
    }


def _candidate(
    *,
    fund: Mapping[str, object],
    route: str,
    target_date: date,
    data_as_of: str,
    reasons: list[str],
    purchase: Mapping[str, object] | None = None,
    warnings: list[str] | None = None,
    data_issues: Iterable[str] = (),
    purchase_max_age_days: int = DEFAULT_PURCHASE_MAX_AGE_DAYS,
) -> dict[str, object]:
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    warnings = list(warnings or [])
    missing = []
    for key in ("fund_code", "fund_name", "share_class"):
        if not _as_text(fund.get(key)):
            missing.append(key)
    if not data_as_of:
        missing.append("data_as_of")
    purchase_state = _purchase_state(purchase, target_date, purchase_max_age_days)
    data_issues = list(data_issues)
    if not purchase_state.get("purchase_eligible"):
        warnings.append(_as_text(purchase_state.get("purchase_reason")))
    if purchase_state.get("purchase_issue_code"):
        data_issues.append(_as_text(purchase_state.get("purchase_issue_code")))
    return {
        "research_candidate_allowed": (
            not missing
            and not warnings
            and bool(purchase_state.get("purchase_eligible"))
        ),
        "execution_allowed": False,
        "automatic_order_allowed": False,
        "gate_unlock": False,
        "fund_code": _as_text(fund.get("fund_code")),
        "fund_name": _as_text(fund.get("fund_name")),
        "share_class": _as_text(fund.get("share_class")),
        "candidate_amount": "0",
        "generated_at": generated,
        "data_as_of": data_as_of,
        "source_summary": {"route": route, "target_date": target_date.isoformat()},
        "freshness": {
            "status": "fresh" if data_as_of and not data_issues else "unknown",
            "policy_result": "adoptable" if data_as_of and not data_issues else "blocked",
        },
        "missing_fields": sorted(set(missing)),
        "reasons": reasons,
        "warnings": sorted(set(item for item in warnings if item)),
        "producer": "research_candidate_scan",
        "producer_version": "1",
        **purchase_state,
    }


def build_candidates(
    *,
    target_date: date,
    factor_snapshot: Mapping[str, object],
    funds: Iterable[Mapping[str, object]],
    purchase_status: Mapping[str, Mapping[str, object]] | None = None,
    qdii_pool: Mapping[str, Mapping[str, object]] | set[str] | None = None,
    holdings_sector_map: Mapping[str, Iterable[str]] | None = None,
    input_issue_records: Iterable[Mapping[str, object]] = (),
    purchase_max_age_days: int = DEFAULT_PURCHASE_MAX_AGE_DAYS,
) -> dict[str, object]:
    """Build policy and US-QDII candidates from already-loaded local inputs."""
    purchase_status = purchase_status or {}
    holdings_sector_map = holdings_sector_map or {}
    fund_rows = list(funds)
    if purchase_max_age_days < 0:
        raise ValueError("purchase_max_age_days must be non-negative")
    factor_date = _parse_date(factor_snapshot.get("date"))
    data_as_of = factor_date.isoformat() if factor_date else ""
    snapshot_missing = factor_snapshot.get("missing") or []
    issue_records = [
        _issue("SOURCE_MISSING", "error", "factor_snapshot", _as_text(item), path=_as_text(item))
        for item in snapshot_missing
    ]
    issue_records.extend(dict(record) for record in input_issue_records)
    rows = _sector_rows(factor_snapshot)
    ordered = sorted(rows, key=_sector_score, reverse=True)
    active_rows = [row for row in ordered if _as_text(row.get("sector"))]
    active_sectors = [_as_text(row.get("sector")) for row in active_rows[:10]]
    active_themes = {_canonical_sector(sector) for sector in active_sectors}
    if qdii_pool is None:
        pool_entries: dict[str, Mapping[str, object]] | None = None
    elif isinstance(qdii_pool, Mapping):
        pool_entries = {_code(code): entry for code, entry in qdii_pool.items()}
    else:
        pool_entries = {_code(code): {} for code in qdii_pool}

    policy: list[dict[str, object]] = []
    qdii: list[dict[str, object]] = []
    mapping_missing_codes: list[str] = []
    purchase_issue_codes: dict[str, list[str]] = {}
    purchase_issue_messages: dict[str, str] = {}
    for raw_fund in fund_rows:
        fund = _normalise_fund(raw_fund)
        code = _as_text(fund.get("fund_code"))
        purchase = purchase_status.get(code)
        if pool_entries is not None:
            is_qdii = code in pool_entries
            qdii_hits = ["fixed_pool"] if is_qdii else []
        else:
            is_qdii, qdii_hits = us_qdii_match(fund)
        if is_qdii:
            pool_entry = pool_entries.get(code, {}) if pool_entries is not None else {}
            category = _as_text(pool_entry.get("category"))
            candidate = _candidate(
                fund=fund,
                route="us_qdii",
                target_date=target_date,
                data_as_of=data_as_of,
                reasons=[
                    f"美国 QDII 固定池命中: {', '.join(qdii_hits)}",
                    *([f"池类别: {category}"] if category else []),
                ],
                purchase=purchase,
                warnings=[*snapshot_missing],
                data_issues=snapshot_missing,
                purchase_max_age_days=purchase_max_age_days,
            )
            qdii.append(candidate)
            issue_code = _as_text(candidate.get("purchase_issue_code"))
            if issue_code:
                purchase_issue_codes.setdefault(issue_code, []).append(code)
                purchase_issue_messages[issue_code] = _as_text(candidate.get("purchase_reason"))
        is_dividend, dividend_hits = dividend_match(fund)
        if not is_dividend or "QDII" in _as_text(fund.get("fund_name")).upper():
            continue
        fund_sectors = _fund_sectors(fund, holdings_sector_map.get(code, ()))
        matched_sectors = sorted(set(fund_sectors) & active_themes)
        if not fund_sectors:
            mapping_missing_codes.append(code)
            continue
        if not matched_sectors:
            continue
        source_sectors = [sector for sector in active_sectors if _canonical_sector(sector) in matched_sectors]
        candidate = _candidate(
            fund=fund,
            route="policy_dividend",
            target_date=target_date,
            data_as_of=data_as_of,
            reasons=[
                f"红利标签命中: {', '.join(dividend_hits)}",
                f"行业热度命中: {', '.join(source_sectors)}",
            ],
            purchase=purchase,
            warnings=[*snapshot_missing],
            data_issues=snapshot_missing,
            purchase_max_age_days=purchase_max_age_days,
        )
        policy.append(candidate)
        issue_code = _as_text(candidate.get("purchase_issue_code"))
        if issue_code:
            purchase_issue_codes.setdefault(issue_code, []).append(code)
            purchase_issue_messages[issue_code] = _as_text(candidate.get("purchase_reason"))
    if mapping_missing_codes:
        mapping_context: dict[str, object]
        if len(mapping_missing_codes) == 1:
            mapping_context = {"fund_code": mapping_missing_codes[0]}
        else:
            mapping_context = {
                "affected_count": len(mapping_missing_codes),
                "fund_codes_sample": mapping_missing_codes[:20],
            }
        issue_records.append(
            _issue(
                "FUND_MAPPING_MISSING",
                "warning",
                "fund_sector_mapping",
                f"{len(mapping_missing_codes)} 只红利基金没有可用的名称或持仓行业映射",
                **mapping_context,
            )
        )
    for issue_code, codes in purchase_issue_codes.items():
        purchase_context: dict[str, object]
        if len(codes) == 1:
            purchase_context = {"fund_code": codes[0]}
        else:
            purchase_context = {"affected_count": len(codes), "fund_codes_sample": codes[:20]}
        issue_records.append(
            _issue(
                issue_code,
                "warning",
                "purchase_status",
                f"{len(codes)} 只候选：{purchase_issue_messages[issue_code]}",
                **purchase_context,
            )
        )
    if pool_entries is not None:
        catalog_codes = {_as_text(_normalise_fund(fund).get("fund_code")) for fund in fund_rows}
        for code in sorted(set(pool_entries) - catalog_codes):
            issue_records.append(
                _issue(
                    "FUND_MAPPING_MISSING",
                    "warning",
                    "qdii_pool",
                    "固定池基金不在当前全市场目录中",
                    fund_code=code,
                )
            )
    policy.sort(key=lambda item: (not bool(item["research_candidate_allowed"]), item["fund_code"]))
    qdii.sort(key=lambda item: (not bool(item["research_candidate_allowed"]), item["fund_code"]))
    return {
        "date": target_date.isoformat(),
        "data_as_of": data_as_of,
        "status": "ok" if data_as_of and not issue_records else "degraded",
        "active_sectors": active_sectors,
        "active_themes": sorted(active_themes),
        "policy_candidates": policy,
        "us_qdii_candidates": qdii,
        "issues": list(dict.fromkeys(_as_text(record.get("message")) for record in issue_records)),
        "issue_records": issue_records,
        "us_qdii_pool_count": len(pool_entries or {}),
        "research_only": True,
    }
