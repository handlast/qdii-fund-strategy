"""Research-only Targeted Factor Routing study for A-share sector signals.

This script tests whether policy / sell-side sector signals have out-of-sample
direction only inside their intended theme fund pools. It reads local factor and
NAV files only, writes research artifacts, and does not call any production
strategy, fetch, news, LLM, or order-sizing path.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from tools.policy_mine import aggregate_daily

DATA_DIR = _ROOT / "data"
RESULTS_DIR = _ROOT / "results" / "research"
NAV_DIR = DATA_DIR / "historical" / "nav"

DATE_JSON_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
HORIZONS = (5, 20, 60)
TRAIN_START = pd.Timestamp("2021-01-01")
TRAIN_END = pd.Timestamp("2024-12-31")
TEST_START = pd.Timestamp("2025-01-01")
TEST_END = pd.Timestamp("2026-12-31")

SIGNAL_SOURCE_COLUMNS = (
    "policy_score",
    "report_heat_score",
    "report_momentum_score",
    "sector_density_score",
    "keyword_score",
    "cross_day_score",
    "sector_rotation_score",
)

EXCLUDED_FUND_KEYWORDS = (
    "QDII",
    "FOF",
    "REIT",
    "REITS",
    "债",
    "货币",
    "现金",
    "同业存单",
    "短债",
    "纯债",
    "可转债",
    "商品",
    "黄金",
    "原油",
    "海外",
    "境外",
    "全球",
    "美国",
    "纳斯达克",
    "恒生",
    "港股",
    "亚太",
    "印度",
    "越南",
    "美元",
    "标普",
    "日经",
)


@dataclass(frozen=True)
class RouteDef:
    route_id: str
    route_label: str
    signal_keywords: tuple[str, ...]
    pool_keywords: tuple[str, ...]
    pool_exclude_keywords: tuple[str, ...] = ()


ROUTES = (
    RouteDef(
        route_id="new_energy",
        route_label="新能源",
        signal_keywords=(
            "新能源",
            "光伏",
            "储能",
            "电池",
            "电力设备",
            "风电",
            "太阳能",
            "锂电",
            "新能源汽车",
            "充电",
            "碳中和",
        ),
        pool_keywords=("新能源", "光伏", "储能", "电池", "锂电", "电力设备", "新能源车", "新能源汽车", "碳中和"),
    ),
    RouteDef(
        route_id="tech_growth",
        route_label="科技成长",
        signal_keywords=(
            "半导体",
            "芯片",
            "AI",
            "人工智能",
            "算力",
            "电子",
            "科技",
            "计算机",
            "通信",
            "传媒",
            "软件",
            "信创",
            "科创",
            "光学光电子",
        ),
        pool_keywords=(
            "半导体",
            "芯片",
            "电子",
            "科技",
            "计算机",
            "通信",
            "人工智能",
            "AI",
            "软件",
            "信息",
            "信创",
            "科创",
            "互联网",
            "数字经济",
            "传媒",
        ),
        pool_exclude_keywords=("港股", "恒生", "全球", "海外", "QDII"),
    ),
    RouteDef(
        route_id="consumer",
        route_label="消费",
        signal_keywords=(
            "消费",
            "内需",
            "家电",
            "食品饮料",
            "商贸零售",
            "社会服务",
            "美容护理",
            "纺织服饰",
            "轻工制造",
            "白酒",
            "旅游",
            "餐饮",
        ),
        pool_keywords=("消费", "食品饮料", "食品", "饮料", "白酒", "家电", "商贸", "零售", "内需", "旅游", "美容"),
    ),
    RouteDef(
        route_id="healthcare",
        route_label="医药",
        signal_keywords=(
            "医药",
            "创新药",
            "医疗器械",
            "医疗服务",
            "生物医药",
            "生物科技",
            "中药",
            "CXO",
            "医疗",
        ),
        pool_keywords=("医药", "医疗", "创新药", "医疗器械", "生物医药", "生物科技", "中药", "健康", "药"),
        pool_exclude_keywords=("全球", "海外", "QDII", "港股", "恒生"),
    ),
    RouteDef(
        route_id="financial_dividend_cycle",
        route_label="金融/红利/周期",
        signal_keywords=(
            "央企",
            "国企",
            "红利",
            "银行",
            "保险",
            "券商",
            "证券",
            "非银金融",
            "周期",
            "煤炭",
            "有色",
            "钢铁",
            "石油",
            "化工",
            "基础化工",
            "建筑",
            "房地产",
            "公用事业",
            "交通运输",
            "机械",
            "建材",
        ),
        pool_keywords=(
            "央企",
            "国企",
            "红利",
            "银行",
            "保险",
            "证券",
            "券商",
            "金融",
            "非银",
            "周期",
            "煤炭",
            "有色",
            "钢铁",
            "石油",
            "油气",
            "化工",
            "基建",
            "建筑",
            "建材",
            "地产",
            "公用事业",
            "交通运输",
            "工程机械",
            "资源",
            "价值",
            "低波",
        ),
        pool_exclude_keywords=("新能源", "电池", "光伏", "储能", "港股", "恒生", "全球", "海外", "QDII"),
    ),
    RouteDef(
        route_id="broad_index",
        route_label="宽基/指数主题",
        signal_keywords=(
            "宽基",
            "指数",
            "流动性",
            "降准",
            "降息",
            "财政扩张",
            "财政",
            "专项债",
            "货币政策",
            "改革",
            "沪深300",
            "中证500",
            "中证1000",
            "创业板",
            "科创50",
            "上证50",
        ),
        pool_keywords=(
            "沪深300",
            "中证300",
            "中证500",
            "中证800",
            "中证1000",
            "中证A500",
            "中证A50",
            "上证50",
            "上证180",
            "深证100",
            "创业板",
            "科创50",
            "科创创业50",
            "MSCI中国A股",
            "A股",
            "全指",
            "指数增强",
            "ETF联接",
            "ETF连接",
            "宽基",
        ),
        pool_exclude_keywords=(
            "医药",
            "医疗",
            "消费",
            "食品",
            "饮料",
            "白酒",
            "新能源",
            "电池",
            "光伏",
            "半导体",
            "芯片",
            "电子",
            "计算机",
            "通信",
            "证券",
            "银行",
            "保险",
            "金融",
            "红利",
            "煤炭",
            "有色",
            "港股",
            "恒生",
            "QDII",
        ),
    ),
)

ROUTE_BY_ID = {route.route_id: route for route in ROUTES}


@dataclass
class JsonLoadStats:
    source: str
    files_seen: int = 0
    files_read: int = 0
    skipped_dynamic_pool: int = 0
    skipped_metadata: int = 0
    skipped_directories: int = 0
    skipped_non_date_json: int = 0
    skipped_bad_json: int = 0
    skipped_non_object: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_row(self) -> dict[str, object]:
        return {
            "source": self.source,
            "files_seen": self.files_seen,
            "files_read": self.files_read,
            "skipped_dynamic_pool": self.skipped_dynamic_pool,
            "skipped_metadata": self.skipped_metadata,
            "skipped_directories": self.skipped_directories,
            "skipped_non_date_json": self.skipped_non_date_json,
            "skipped_bad_json": self.skipped_bad_json,
            "skipped_non_object": self.skipped_non_object,
            "warnings": " | ".join(self.warnings[:5]),
        }


def parse_timestamp(value: object) -> pd.Timestamp | None:
    try:
        ts = pd.Timestamp(str(value)[:10])
    except Exception:
        return None
    return None if pd.isna(ts) else ts.normalize()


def split_label(date_value: object) -> str:
    ts = parse_timestamp(date_value)
    if ts is None:
        return "other"
    if TRAIN_START <= ts <= TRAIN_END:
        return "train"
    if TEST_START <= ts <= TEST_END:
        return "test"
    return "other"


def finite_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def repair_mojibake(text: object) -> str:
    raw = str(text or "")
    try:
        repaired = raw.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw
    raw_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in raw)
    repaired_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in repaired)
    return repaired if repaired_cjk > raw_cjk else raw


def contains_any(text: object, keywords: tuple[str, ...]) -> bool:
    haystack = str(text or "").upper()
    return any(keyword.upper() in haystack for keyword in keywords)


def split_sector_value(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"[|,，;；/、]+", text) if part.strip()]


def matching_routes_from_text(*parts: object) -> list[RouteDef]:
    text = " ".join(str(part or "") for part in parts)
    return [route for route in ROUTES if contains_any(text, route.signal_keywords)]


def iter_date_json_payloads(path: Path, source: str) -> tuple[list[tuple[pd.Timestamp, dict[str, Any]]], JsonLoadStats]:
    stats = JsonLoadStats(source=source)
    rows: list[tuple[pd.Timestamp, dict[str, Any]]] = []
    if not path.exists():
        stats.warnings.append("missing_path")
        return rows, stats

    for file_path in sorted(path.iterdir()):
        stats.files_seen += 1
        if file_path.is_dir():
            stats.skipped_directories += 1
            continue
        if file_path.name == "dynamic_pool.json":
            stats.skipped_dynamic_pool += 1
            continue
        if file_path.name == "_metadata.json":
            stats.skipped_metadata += 1
            continue
        if not DATE_JSON_RE.match(file_path.name):
            stats.skipped_non_date_json += 1
            continue
        date_value = parse_timestamp(file_path.stem)
        if date_value is None:
            stats.skipped_non_date_json += 1
            continue
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            stats.skipped_bad_json += 1
            continue
        if not isinstance(payload, dict):
            stats.skipped_non_object += 1
            continue
        json_date = parse_timestamp(payload.get("date"))
        if json_date is not None and json_date != date_value:
            stats.warnings.append(f"{file_path.name}: json_date={json_date.date()}")
        rows.append((date_value, payload))
        stats.files_read += 1
    return rows, stats


def add_signal(
    signals: dict[tuple[pd.Timestamp, str], dict[str, object]],
    date_value: pd.Timestamp,
    route_id: str,
    source_column: str,
    score: float,
) -> None:
    if not math.isfinite(score) or score == 0.0:
        return
    key = (date_value.normalize(), route_id)
    row = signals.setdefault(
        key,
        {
            "date": date_value.normalize(),
            "route_id": route_id,
            "route_label": ROUTE_BY_ID[route_id].route_label,
            **{column: 0.0 for column in SIGNAL_SOURCE_COLUMNS},
        },
    )
    row[source_column] = finite_float(row.get(source_column)) + score


def policy_item_score(item: dict[str, Any]) -> float:
    score = finite_float(item.get("adjusted_score"))
    direction = str(item.get("direction") or "").lower()
    if direction in {"negative", "bearish", "利空", "负面"}:
        return -abs(score)
    if direction in {"neutral", "中性"}:
        return 0.0
    return score


def load_policy_signals(data_dir: Path, signals: dict[tuple[pd.Timestamp, str], dict[str, object]]) -> JsonLoadStats:
    rows, stats = iter_date_json_payloads(data_dir / "factor" / "daily", "policy_daily")
    for date_value, payload in rows:
        items = payload.get("items")
        if isinstance(items, list):
            policy_items = [
                item for item in items
                if isinstance(item, dict) and item.get("source") != "研报聚合"
            ]
            # 对旧日文件按当前政策聚合规则重算，避免历史研报伪项污染 policy_score。
            policy_agg = aggregate_daily(policy_items)
            active_text = policy_agg.get("active_sectors", "")
            top_score = 0.6 * finite_float(policy_agg.get("policy_composite_score")) + 0.4 * finite_float(
                policy_agg.get("policy_total_score")
            )
        else:
            policy_items = []
            active_text = "|".join(split_sector_value(payload.get("active_sectors")))
            top_score = 0.6 * finite_float(payload.get("policy_composite_score")) + 0.4 * finite_float(
                payload.get("policy_total_score")
            )
        active_routes = matching_routes_from_text(active_text)
        if top_score:
            for route in active_routes:
                add_signal(signals, date_value, route.route_id, "policy_score", top_score)

        if not isinstance(items, list):
            continue
        for item in policy_items:
            if str(item.get("classification") or "") != "confirmed_real":
                continue
            item_text = " ".join(
                [
                    str(item.get("title") or ""),
                    "|".join(split_sector_value(item.get("sectors"))),
                    json.dumps(item.get("sector_details") or {}, ensure_ascii=False),
                ]
            )
            for route in matching_routes_from_text(item_text):
                add_signal(signals, date_value, route.route_id, "policy_score", policy_item_score(item))
    return stats


def load_report_heat_signals(data_dir: Path, signals: dict[tuple[pd.Timestamp, str], dict[str, object]]) -> JsonLoadStats:
    rows, stats = iter_date_json_payloads(data_dir / "factor" / "daily" / "report_heat", "report_heat")
    for date_value, payload in rows:
        top_sectors = payload.get("top_sectors")
        if not isinstance(top_sectors, dict):
            continue
        consensus = max(finite_float(payload.get("consensus_score")), 0.0)
        for sector, count_value in top_sectors.items():
            count = finite_float(count_value)
            if count <= 0:
                continue
            for route in matching_routes_from_text(sector):
                add_signal(signals, date_value, route.route_id, "report_heat_score", count * (1.0 + consensus))
    return stats


def load_report_momentum_signals(
    data_dir: Path,
    signals: dict[tuple[pd.Timestamp, str], dict[str, object]],
) -> JsonLoadStats:
    rows, stats = iter_date_json_payloads(data_dir / "factor" / "daily" / "report_momentum", "report_momentum")
    for date_value, payload in rows:
        score = (
            finite_float(payload.get("rating_upgrades"))
            - finite_float(payload.get("rating_downgrades"))
            + 0.5 * finite_float(payload.get("new_coverage_count"))
            + finite_float(payload.get("consensus_count"))
        )
        add_signal(signals, date_value, "broad_index", "report_momentum_score", score)
    return stats


def load_sector_density_signals(
    data_dir: Path,
    signals: dict[tuple[pd.Timestamp, str], dict[str, object]],
) -> JsonLoadStats:
    rows, stats = iter_date_json_payloads(data_dir / "factor" / "daily" / "sector_density", "sector_density")
    for date_value, payload in rows:
        sectors = payload.get("sectors")
        if not isinstance(sectors, list):
            continue
        for sector_row in sectors:
            if not isinstance(sector_row, dict):
                continue
            sector = str(sector_row.get("sector") or "")
            routes = matching_routes_from_text(sector)
            if not routes:
                continue
            score = (
                finite_float(sector_row.get("report_count"))
                + finite_float(sector_row.get("bull_count"))
                - finite_float(sector_row.get("bear_count"))
                + 10.0 * max(finite_float(sector_row.get("heat_7d")), 0.0)
                + max(finite_float(sector_row.get("momentum")), 0.0)
                + max(finite_float(sector_row.get("eps_upgrade_rate")), 0.0)
                + 0.5 * max(finite_float(sector_row.get("new_coverage_count")), 0.0)
            )
            for route in routes:
                add_signal(signals, date_value, route.route_id, "sector_density_score", score)
    return stats


def load_keyword_csv_signals(data_dir: Path, signals: dict[tuple[pd.Timestamp, str], dict[str, object]]) -> dict[str, object]:
    path = data_dir / "factor" / "mined" / "keyword_factors_daily.csv"
    coverage: dict[str, object] = {"source": "keyword_factors_daily", "path": str(path), "rows_read": 0, "status": "ok"}
    if not path.exists():
        coverage["status"] = "missing"
        return coverage
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        coverage["status"] = "parse_error"
        coverage["error"] = str(exc)
        return coverage
    if "date" not in df.columns:
        coverage["status"] = "missing_date"
        return coverage
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["date"])
    coverage["rows_read"] = int(len(df))

    route_columns = {
        "new_energy": ("kw_energy_hits",),
        "tech_growth": ("kw_technology_hits",),
        "consumer": ("kw_consumption_hits",),
        "healthcare": ("kw_healthcare_hits",),
        "financial_dividend_cycle": ("kw_soe_hits", "kw_bond_hits", "kw_infrastructure_hits"),
        "broad_index": ("kw_monetary_hits", "kw_reform_hits", "kw_infrastructure_hits", "kw_bullish_hits"),
    }
    for _, row in df.iterrows():
        date_value = pd.Timestamp(row["date"]).normalize()
        for route_id, columns in route_columns.items():
            score = sum(finite_float(row.get(column)) for column in columns if column in row.index)
            add_signal(signals, date_value, route_id, "keyword_score", score)
    return coverage


def load_cross_day_signals(data_dir: Path, signals: dict[tuple[pd.Timestamp, str], dict[str, object]]) -> dict[str, object]:
    path = data_dir / "factor" / "mined" / "cross_day_factors.csv"
    coverage: dict[str, object] = {"source": "cross_day_factors", "path": str(path), "rows_read": 0, "status": "ok"}
    if not path.exists():
        coverage["status"] = "missing"
        return coverage
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        coverage["status"] = "parse_error"
        coverage["error"] = str(exc)
        return coverage
    if "date" not in df.columns:
        coverage["status"] = "missing_date"
        return coverage
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["date"])
    coverage["rows_read"] = int(len(df))
    for _, row in df.iterrows():
        date_value = pd.Timestamp(row["date"]).normalize()
        active_routes = matching_routes_from_text("|".join(split_sector_value(row.get("active_sectors"))))
        route_score = (
            max(finite_float(row.get("policy_acceleration")), 0.0)
            + max(finite_float(row.get("composite_momentum_7d")), 0.0)
            + max(finite_float(row.get("policy_streak")), 0.0)
            + max(finite_float(row.get("real_fake_ratio")), 0.0)
            + max(finite_float(row.get("sector_concentration")), 0.0)
        )
        for route in active_routes:
            add_signal(signals, date_value, route.route_id, "cross_day_score", route_score)
        broad_score = (
            max(finite_float(row.get("composite_momentum_7d")), 0.0)
            + max(finite_float(row.get("policy_streak")), 0.0)
            + max(finite_float(row.get("real_fake_ratio")), 0.0)
        )
        add_signal(signals, date_value, "broad_index", "cross_day_score", broad_score)
    return coverage


def load_sector_rotation_signals(
    data_dir: Path,
    signals: dict[tuple[pd.Timestamp, str], dict[str, object]],
) -> dict[str, object]:
    path = data_dir / "factor" / "mined" / "sector_rotation_daily.csv"
    coverage: dict[str, object] = {
        "source": "sector_rotation_daily",
        "path": str(path),
        "rows_read": 0,
        "status": "ok",
    }
    if not path.exists():
        coverage["status"] = "missing"
        return coverage
    try:
        df = pd.read_csv(path)
    except Exception as exc:
        coverage["status"] = "parse_error"
        coverage["error"] = str(exc)
        return coverage
    if "date" not in df.columns or "sector" not in df.columns:
        coverage["status"] = "missing_required_columns"
        return coverage
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["date"])
    coverage["rows_read"] = int(len(df))
    for _, row in df.iterrows():
        score = finite_float(row.get("present")) + 0.2 * finite_float(row.get("streak")) + finite_float(row.get("is_new"))
        if score <= 0:
            continue
        for route in matching_routes_from_text(row.get("sector")):
            add_signal(signals, pd.Timestamp(row["date"]), route.route_id, "sector_rotation_score", score)
    return coverage


def build_route_signals(data_dir: Path = DATA_DIR) -> tuple[pd.DataFrame, pd.DataFrame]:
    signals: dict[tuple[pd.Timestamp, str], dict[str, object]] = {}
    coverage_rows: list[dict[str, object]] = []

    for stats in (
        load_policy_signals(data_dir, signals),
        load_report_heat_signals(data_dir, signals),
        load_report_momentum_signals(data_dir, signals),
        load_sector_density_signals(data_dir, signals),
    ):
        coverage_rows.append(stats.to_row())

    coverage_rows.append(load_keyword_csv_signals(data_dir, signals))
    coverage_rows.append(load_cross_day_signals(data_dir, signals))
    coverage_rows.append(load_sector_rotation_signals(data_dir, signals))

    if not signals:
        return pd.DataFrame(), pd.DataFrame(coverage_rows)
    frame = pd.DataFrame(signals.values())
    for column in SIGNAL_SOURCE_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
    frame["signal_score"] = frame[list(SIGNAL_SOURCE_COLUMNS)].sum(axis=1)
    frame = frame[frame["signal_score"] != 0.0].copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    frame = frame.dropna(subset=["date"]).sort_values(["date", "route_id"]).reset_index(drop=True)
    return frame, pd.DataFrame(coverage_rows)


def load_fund_names(data_dir: Path) -> dict[str, str]:
    path = data_dir / "fund_names.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(code).zfill(6): repair_mojibake(name) for code, name in payload.items()}


def is_excluded_fund_name(name: str) -> bool:
    return contains_any(name, EXCLUDED_FUND_KEYWORDS)


def normalize_share_class_name(name: str, fallback_code: str) -> str:
    if not name:
        return fallback_code
    base = re.sub(r"\s+", "", name.upper())
    base = re.sub(r"\((后端|前端|人民币|美元现汇|美元现钞)\)$", "", base)
    base = re.sub(r"\((A|B|C|D|E|I|R|Y)\)$", "", base)
    base = re.sub(r"(A/B|A类|B类|C类|D类|E类|I类|R类|Y类)$", "", base)
    base = re.sub(r"(?<![A-Z])(A|B|C|D|E|I|R|Y)$", "", base)
    return base or fallback_code


def count_csv_rows(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return max(sum(1 for _ in handle) - 1, 0)
    except OSError:
        return 0


def matches_route_pool(name: str, route: RouteDef) -> bool:
    if not contains_any(name, route.pool_keywords):
        return False
    return not contains_any(name, route.pool_exclude_keywords)


def select_theme_pools(
    nav_dir: Path = NAV_DIR,
    data_dir: Path = DATA_DIR,
    min_nav_rows: int = 250,
) -> tuple[dict[str, list[str]], pd.DataFrame, dict[str, str]]:
    names = load_fund_names(data_dir)
    candidates: list[dict[str, object]] = []
    for path in sorted(nav_dir.glob("*.csv")) if nav_dir.exists() else []:
        code = path.stem.zfill(6)
        row_count = count_csv_rows(path)
        if row_count < min_nav_rows:
            continue
        name = names.get(code, "")
        if name and is_excluded_fund_name(name):
            continue
        candidates.append(
            {
                "code": code,
                "name": name,
                "row_count": row_count,
                "base_name": normalize_share_class_name(name, code),
            }
        )

    selected_by_base: dict[str, dict[str, object]] = {}
    for item in sorted(candidates, key=lambda row: (-int(row["row_count"]), str(row["code"]))):
        selected_by_base.setdefault(str(item["base_name"]), item)

    selected = list(selected_by_base.values())
    all_codes = sorted(str(item["code"]) for item in selected)
    pools: dict[str, list[str]] = {"full_market_control": all_codes}
    pool_rows: list[dict[str, object]] = []

    for route in ROUTES:
        codes = sorted(str(item["code"]) for item in selected if matches_route_pool(str(item.get("name") or ""), route))
        pools[route.route_id] = codes
        pool_rows.append(
            {
                "route_id": route.route_id,
                "route_label": route.route_label,
                "pool_size": len(codes),
                "low_confidence_pool": len(codes) < 30,
                "sample_codes": "|".join(codes[:20]),
                "sample_names": " | ".join(names.get(code, "") for code in codes[:10]),
            }
        )

    pool_rows.append(
        {
            "route_id": "full_market_control",
            "route_label": "全市场控制组",
            "pool_size": len(all_codes),
            "low_confidence_pool": len(all_codes) < 30,
            "sample_codes": "|".join(all_codes[:20]),
            "sample_names": " | ".join(names.get(code, "") for code in all_codes[:10]),
        }
    )
    return pools, pd.DataFrame(pool_rows), names


def load_nav_wide(nav_dir: Path, codes: list[str], min_nav_rows: int = 250) -> pd.DataFrame:
    frames: dict[str, pd.Series] = {}
    for code in codes:
        path = nav_dir / f"{code}.csv"
        if not path.exists():
            continue
        try:
            df = pd.read_csv(path, usecols=["date", "nav"])
        except Exception:
            continue
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["date", "nav"]).sort_values("date").drop_duplicates("date", keep="last")
        if len(df) < min_nav_rows:
            continue
        frames[code] = df.set_index("date")["nav"].astype(float)
    if not frames:
        return pd.DataFrame()
    return pd.DataFrame(frames).sort_index().replace([np.inf, -np.inf], np.nan)


def min_forward_funds(pool_size: int) -> int:
    if pool_size <= 0:
        return 1
    return max(5, min(100, math.ceil(pool_size * 0.5)))


def equal_weight_forward_return(nav_wide: pd.DataFrame, horizon: int) -> tuple[pd.Series, pd.Series]:
    if nav_wide.empty:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    panel = nav_wide.shift(-horizon) / nav_wide - 1.0
    counts = panel.count(axis=1)
    target = panel.mean(axis=1, skipna=True)
    target[counts < min_forward_funds(nav_wide.shape[1])] = np.nan
    return target.sort_index(), counts.sort_index()


def map_signal_events_to_nav_dates(signal_events: pd.DataFrame, nav_calendar: pd.DatetimeIndex) -> pd.DataFrame:
    if signal_events.empty or nav_calendar.empty:
        return pd.DataFrame()
    calendar = pd.DatetimeIndex(nav_calendar).sort_values()
    rows: list[dict[str, object]] = []
    for _, row in signal_events.sort_values("date").iterrows():
        signal_date = pd.Timestamp(row["date"]).normalize()
        loc = calendar.searchsorted(signal_date, side="right")
        if loc >= len(calendar):
            continue
        mapped = row.to_dict()
        mapped["signal_date"] = signal_date
        mapped["anchor_date"] = pd.Timestamp(calendar[loc]).normalize()
        mapped["split"] = split_label(signal_date)
        rows.append(mapped)
    return pd.DataFrame(rows)


def spearman_corr(left: pd.Series, right: pd.Series, min_obs: int) -> tuple[float, int, str]:
    aligned = pd.concat([left, right], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    n_obs = int(len(aligned))
    if n_obs < min_obs:
        return np.nan, n_obs, "insufficient_samples"
    if aligned.iloc[:, 0].nunique() < 2:
        return np.nan, n_obs, "no_signal_variation"
    if aligned.iloc[:, 1].nunique() < 2:
        return np.nan, n_obs, "no_return_variation"
    return float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1], method="spearman")), n_obs, "ok"


def yearly_positive_ic_ratio(frame: pd.DataFrame, min_year_obs: int = 5) -> float:
    values: list[float] = []
    for _, group in frame.groupby(pd.to_datetime(frame["signal_date"]).dt.year):
        ic, _, status = spearman_corr(group["signal_score"], group["forward_return"], min_year_obs)
        if status == "ok" and math.isfinite(ic):
            values.append(ic)
    if not values:
        return np.nan
    return float(np.mean(np.array(values) > 0.0))


def high_low_spread(frame: pd.DataFrame) -> float:
    clean = frame[["signal_score", "forward_return"]].replace([np.inf, -np.inf], np.nan).dropna()
    if len(clean) < 10 or clean["signal_score"].nunique() < 2:
        return np.nan
    bucket_size = max(1, int(math.floor(len(clean) * 0.3)))
    ordered = clean.sort_values("signal_score")
    low = ordered.head(bucket_size)["forward_return"].mean()
    high = ordered.tail(bucket_size)["forward_return"].mean()
    return float(high - low)


def summarize_events(
    frame: pd.DataFrame,
    split: str,
    base: dict[str, object],
    min_obs: int = 15,
) -> dict[str, object]:
    if split == "full":
        sub = frame.copy()
    else:
        sub = frame[frame["split"] == split].copy()
    sub = sub.replace([np.inf, -np.inf], np.nan).dropna(subset=["signal_score", "forward_return"])

    ic, n_obs, status = spearman_corr(sub["signal_score"], sub["forward_return"], min_obs)
    row = dict(base)
    row.update(
        {
            "split": split,
            "sample_count": n_obs,
            "spearman_ic": ic,
            "positive_ic_ratio": yearly_positive_ic_ratio(sub) if n_obs else np.nan,
            "high_low_spread": high_low_spread(sub),
            "event_forward_return": float(sub["forward_return"].mean()) if n_obs else np.nan,
            "event_win_rate": float((sub["forward_return"] > 0).mean()) if n_obs else np.nan,
            "mean_signal_score": float(sub["signal_score"].mean()) if n_obs else np.nan,
            "mean_forward_fund_count": float(sub["forward_fund_count"].mean()) if n_obs else np.nan,
            "start_date": sub["signal_date"].min().date().isoformat() if n_obs else "",
            "end_date": sub["signal_date"].max().date().isoformat() if n_obs else "",
            "status": status,
        }
    )
    return row


def evaluate_route_events(
    signals: pd.DataFrame,
    nav_wide: pd.DataFrame,
    pools: dict[str, list[str]],
    pool_rows: pd.DataFrame,
    horizons: tuple[int, ...] = HORIZONS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summary_rows: list[dict[str, object]] = []
    detail_rows: list[pd.DataFrame] = []
    if signals.empty or nav_wide.empty:
        return pd.DataFrame(), pd.DataFrame()

    nav_calendar = pd.DatetimeIndex(nav_wide.index).sort_values()
    pool_meta = pool_rows.set_index("route_id").to_dict("index")

    for route in ROUTES:
        route_signals = signals[signals["route_id"] == route.route_id].copy()
        mapped = map_signal_events_to_nav_dates(route_signals, nav_calendar)
        if mapped.empty:
            continue
        for horizon in horizons:
            for pool_scope, code_list in (
                ("matched_theme", pools.get(route.route_id, [])),
                ("full_market_control", pools.get("full_market_control", [])),
            ):
                existing_codes = [code for code in code_list if code in nav_wide.columns]
                pool_nav = nav_wide[existing_codes]
                target, counts = equal_weight_forward_return(pool_nav, horizon)
                if target.empty:
                    aligned = mapped.iloc[0:0].copy()
                else:
                    aligned = mapped.merge(
                        target.rename("forward_return"),
                        left_on="anchor_date",
                        right_index=True,
                        how="left",
                    )
                    aligned = aligned.merge(
                        counts.rename("forward_fund_count"),
                        left_on="anchor_date",
                        right_index=True,
                        how="left",
                    )
                aligned["horizon"] = horizon
                aligned["pool_scope"] = pool_scope
                aligned["pool_size"] = len(existing_codes)
                aligned["low_confidence_pool"] = bool(len(existing_codes) < 30)
                aligned["entry_rule"] = "signal_date maps to first NAV date strictly after signal_date"
                detail_rows.append(aligned)

                meta = pool_meta.get(route.route_id, {})
                base = {
                    "route_id": route.route_id,
                    "route_label": route.route_label,
                    "horizon": horizon,
                    "pool_scope": pool_scope,
                    "pool_size": len(existing_codes),
                    "route_pool_size": int(meta.get("pool_size", len(existing_codes))),
                    "low_confidence_pool": bool(len(existing_codes) < 30),
                }
                for split in ("full", "train", "test"):
                    summary_rows.append(summarize_events(aligned, split=split, base=base))

    summary = pd.DataFrame(summary_rows)
    detail = pd.concat(detail_rows, ignore_index=True) if detail_rows else pd.DataFrame()
    return summary, detail


def classify_routes(summary: pd.DataFrame, pool_rows: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    if summary.empty:
        return pd.DataFrame()
    pool_meta = pool_rows.set_index("route_id").to_dict("index")
    for route in ROUTES:
        matched = summary[
            (summary["route_id"] == route.route_id)
            & (summary["pool_scope"] == "matched_theme")
            & (summary["split"] == "test")
            & (summary["status"] == "ok")
        ].copy()
        control = summary[
            (summary["route_id"] == route.route_id)
            & (summary["pool_scope"] == "full_market_control")
            & (summary["split"] == "test")
            & (summary["status"] == "ok")
        ].copy()
        train = summary[
            (summary["route_id"] == route.route_id)
            & (summary["pool_scope"] == "matched_theme")
            & (summary["split"] == "train")
            & (summary["status"] == "ok")
        ].copy()

        pool_size = int(pool_meta.get(route.route_id, {}).get("pool_size", 0))
        low_confidence = pool_size < 30
        test_good = matched[
            (matched["spearman_ic"] > 0)
            & (matched["high_low_spread"] > 0)
            & (matched["event_forward_return"] > 0)
        ]
        train_good = train[(train["spearman_ic"] > 0) & (train["high_low_spread"] > 0)]
        avg_test_ic = float(matched["spearman_ic"].mean()) if not matched.empty else np.nan
        avg_control_ic = float(control["spearman_ic"].mean()) if not control.empty else np.nan
        control_stronger = (
            math.isfinite(avg_test_ic)
            and math.isfinite(avg_control_ic)
            and avg_control_ic > avg_test_ic + 0.01
        )

        if low_confidence:
            verdict = "样本太少"
        elif control_stronger:
            verdict = "全市场控制更强"
        elif not matched.empty and len(test_good) >= 2 and math.isfinite(avg_test_ic) and avg_test_ic > 0:
            verdict = "样本外有方向"
        elif (
            not matched.empty
            and len(test_good) == 1
            and math.isfinite(avg_test_ic)
            and avg_test_ic > 0
        ):
            verdict = "弱方向/需观察"
        elif not train_good.empty and (matched.empty or len(test_good) == 0 or not math.isfinite(avg_test_ic) or avg_test_ic <= 0):
            verdict = "样本内噪声"
        else:
            verdict = "无稳定方向"

        rows.append(
            {
                "route_id": route.route_id,
                "route_label": route.route_label,
                "pool_size": pool_size,
                "low_confidence_pool": low_confidence,
                "test_ok_horizons": int(len(matched)),
                "test_positive_horizons": int(len(test_good)),
                "avg_test_ic": avg_test_ic,
                "avg_full_market_control_ic": avg_control_ic,
                "control_stronger": bool(control_stronger),
                "verdict": verdict,
            }
        )
    return pd.DataFrame(rows)


def format_float(value: object, digits: int = 4) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(f):
        return ""
    return f"{f:.{digits}f}"


def markdown_table(frame: pd.DataFrame, columns: list[str], max_rows: int = 20) -> list[str]:
    if frame.empty:
        return ["No rows."]
    out = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for _, row in frame.head(max_rows).iterrows():
        values = []
        for column in columns:
            value = row.get(column, "")
            if isinstance(value, float):
                values.append(format_float(value))
            else:
                values.append(str(value))
        out.append("| " + " | ".join(values) + " |")
    return out


def write_report(
    report_path: Path,
    summary: pd.DataFrame,
    detail: pd.DataFrame,
    pool_rows: pd.DataFrame,
    coverage: pd.DataFrame,
    classification: pd.DataFrame,
) -> None:
    test_matched = summary[(summary["split"] == "test") & (summary["pool_scope"] == "matched_theme")].copy()
    test_control = summary[(summary["split"] == "test") & (summary["pool_scope"] == "full_market_control")].copy()
    test_matched = test_matched.sort_values(["route_id", "horizon"])
    test_control = test_control.sort_values(["route_id", "horizon"])

    directional = classification[classification["verdict"] == "样本外有方向"]
    watch = classification[classification["verdict"] == "弱方向/需观察"]
    noise = classification[classification["verdict"].isin(["样本内噪声", "无稳定方向", "全市场控制更强"])]
    small = classification[classification["verdict"] == "样本太少"]

    lines = [
        "# TFR A-Share Sector Policy Research",
        "",
        "Scope: research-only Targeted Factor Routing study. No daily_strategy, daily pipeline, fetch, LLM/news, GP/GA, or buy-amount logic was run.",
        "",
        "## Method",
        "",
        "- Signals are route-date events built from local policy JSON, report heat, report momentum, sector density, mined keyword/cross-day factors, and sector rotation CSV.",
        "- JSON input is read only when the filename strictly matches `YYYY-MM-DD.json`; `dynamic_pool.json`, `_metadata.json`, directories, non-date files, and bad JSON are skipped.",
        "- Each signal date maps to the first NAV trading date strictly after the signal date before forward returns are measured, avoiding same-day NAV leakage.",
        "- Theme pools require NAV >= 250 rows, exclude QDII/bond/money/FOF/commodity/REIT/overseas-like names, and de-duplicate share classes by normalized name.",
        "- Fixed split: train 2021-2024, test 2025-2026. Conclusions below prioritize the test split.",
        "- Matched-theme results are compared with a full-market eligible-fund control to check whether the route is targeted rather than market-wide.",
        "",
        "## Theme Pools",
        "",
        *markdown_table(pool_rows[["route_label", "pool_size", "low_confidence_pool"]], ["route_label", "pool_size", "low_confidence_pool"]),
        "",
        "## Sample-Out 2025-2026 Matched Theme",
        "",
        *markdown_table(
            test_matched[
                [
                    "route_label",
                    "horizon",
                    "pool_size",
                    "sample_count",
                    "spearman_ic",
                    "positive_ic_ratio",
                    "high_low_spread",
                    "event_forward_return",
                    "status",
                ]
            ],
            [
                "route_label",
                "horizon",
                "pool_size",
                "sample_count",
                "spearman_ic",
                "positive_ic_ratio",
                "high_low_spread",
                "event_forward_return",
                "status",
            ],
            max_rows=80,
        ),
        "",
        "## Sample-Out Full-Market Control",
        "",
        *markdown_table(
            test_control[
                [
                    "route_label",
                    "horizon",
                    "pool_size",
                    "sample_count",
                    "spearman_ic",
                    "positive_ic_ratio",
                    "high_low_spread",
                    "event_forward_return",
                    "status",
                ]
            ],
            [
                "route_label",
                "horizon",
                "pool_size",
                "sample_count",
                "spearman_ic",
                "positive_ic_ratio",
                "high_low_spread",
                "event_forward_return",
                "status",
            ],
            max_rows=80,
        ),
        "",
        "## Route Classification",
        "",
        *markdown_table(
            classification[
                [
                    "route_label",
                    "pool_size",
                    "test_ok_horizons",
                    "test_positive_horizons",
                    "avg_test_ic",
                    "avg_full_market_control_ic",
                    "control_stronger",
                    "verdict",
                ]
            ],
            [
                "route_label",
                "pool_size",
                "test_ok_horizons",
                "test_positive_horizons",
                "avg_test_ic",
                "avg_full_market_control_ic",
                "control_stronger",
                "verdict",
            ],
        ),
        "",
        "## Conclusions",
        "",
        "- 样本外有方向: "
        + ("、".join(directional["route_label"].tolist()) if not directional.empty else "无"),
        "- 弱方向/仅观察: " + ("、".join(watch["route_label"].tolist()) if not watch.empty else "无"),
        "- 样本内/非靶向噪声: " + ("、".join(noise["route_label"].tolist()) if not noise.empty else "无"),
        "- 主题样本太少: " + ("、".join(small["route_label"].tolist()) if not small.empty else "无"),
        "- Shadow observation: "
        + (
            "worth next research-only shadow observation for sample-out routes; production_allowed=false"
            if not directional.empty
            else "not recommended; production_allowed=false"
        ),
        "",
        "## Input Coverage",
        "",
        *markdown_table(coverage.fillna(""), list(coverage.columns), max_rows=20),
        "",
        "## Output Files",
        "",
        f"- Summary rows: {len(summary)}",
        f"- Detail rows: {len(detail)}",
    ]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_research(
    data_dir: Path = DATA_DIR,
    results_dir: Path = RESULTS_DIR,
    min_nav_rows: int = 250,
    write: bool = True,
) -> dict[str, object]:
    signals, coverage = build_route_signals(data_dir)
    pools, pool_rows, _ = select_theme_pools(data_dir / "historical" / "nav", data_dir, min_nav_rows)
    nav_wide = load_nav_wide(data_dir / "historical" / "nav", pools.get("full_market_control", []), min_nav_rows)
    summary, detail = evaluate_route_events(signals, nav_wide, pools, pool_rows)
    classification = classify_routes(summary, pool_rows)

    if write:
        results_dir.mkdir(parents=True, exist_ok=True)
        summary.to_csv(results_dir / "tfr_a_share_sector_policy_summary.csv", index=False, encoding="utf-8-sig")
        detail.to_csv(results_dir / "tfr_a_share_sector_policy_detail.csv", index=False, encoding="utf-8-sig")
        write_report(
            results_dir / "tfr_a_share_sector_policy_report.md",
            summary,
            detail,
            pool_rows,
            coverage,
            classification,
        )

    return {
        "signals": signals,
        "coverage": coverage,
        "pool_rows": pool_rows,
        "nav_wide": nav_wide,
        "summary": summary,
        "detail": detail,
        "classification": classification,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Research-only A-share TFR sector policy study")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--min-nav-rows", type=int, default=250)
    args = parser.parse_args()

    result = run_research(args.data_dir, args.results_dir, min_nav_rows=args.min_nav_rows, write=True)
    classification = result["classification"]
    print(
        "TFR A-share sector policy research complete: "
        f"signals={len(result['signals'])}, "
        f"summary_rows={len(result['summary'])}, "
        f"detail_rows={len(result['detail'])}"
    )
    if isinstance(classification, pd.DataFrame) and not classification.empty:
        for _, row in classification.iterrows():
            print(
                f"{row['route_label']}: {row['verdict']} "
                f"(pool={int(row['pool_size'])}, avg_test_ic={format_float(row['avg_test_ic'])})"
            )
    print(f"Wrote {args.results_dir / 'tfr_a_share_sector_policy_report.md'}")
    print(f"Wrote {args.results_dir / 'tfr_a_share_sector_policy_summary.csv'}")
    print(f"Wrote {args.results_dir / 'tfr_a_share_sector_policy_detail.csv'}")


if __name__ == "__main__":
    main()
