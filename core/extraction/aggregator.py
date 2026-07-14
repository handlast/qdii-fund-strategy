"""聚合器：从raw提取结果聚合为因子文件。"""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from core.config import DATA_DIR

log = logging.getLogger(__name__)

SIGNAL_DIR = DATA_DIR / "raw" / "signal"
FACTOR_DIR = DATA_DIR / "factor" / "daily"

RATING_BULL = ("买入", "增持", "推荐", "强烈推荐")
RATING_BEAR = ("减持", "卖出")


def _safe_positive(val: object) -> float | None:
    """返回正数 float 或 None（过滤 None/0/负数/NaN）。"""
    if val is None:
        return None
    try:
        f = float(val)
        return f if f == f and f > 0 else None  # f == f 过滤 NaN
    except (ValueError, TypeError):
        return None


def build_daily_heat(target_date: date) -> dict:
    """每日热力因子：研报数量/看多比/共识度。"""
    path = SIGNAL_DIR / "reports" / f"{target_date}.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text("utf-8"))
        items = data.get("items", [])
    except Exception:
        return {}

    if not items:
        return {}

    bull = sum(1 for it in items if it.get("rating", "") in RATING_BULL)
    bear = sum(1 for it in items if it.get("rating", "") in RATING_BEAR)
    rated = bull + bear
    eps_vals = [_safe_positive(it.get("eps")) for it in items]
    eps_vals = [v for v in eps_vals if v is not None]
    pe_vals = [_safe_positive(it.get("pe")) for it in items]
    pe_vals = [v for v in pe_vals if v is not None]
    stocks = {it.get("stock_code", "") for it in items}
    brokers = {it.get("broker", "") for it in items}

    sector_counts: dict[str, int] = defaultdict(int)
    for it in items:
        for s in it.get("sectors", []):
            sector_counts[s] += 1
    top_sectors = dict(sorted(sector_counts.items(), key=lambda x: -x[1])[:5])

    consensus = (bull / rated * math.log(len(items) + 1)) if rated > 0 else 0.0

    return {
        "date": str(target_date),
        "report_count": len(items),
        "bull_count": bull,
        "bear_count": bear,
        "bull_ratio": round(bull / rated, 4) if rated > 0 else 0.0,
        "eps_mean": round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
        "pe_mean": round(sum(pe_vals) / len(pe_vals), 2) if pe_vals else 0.0,
        "unique_stocks": len(stocks),
        "unique_brokers": len(brokers),
        "top_sectors": top_sectors,
        "consensus_score": round(consensus, 4),
    }


def build_sector_density(target_date: date, window: int = 7) -> list[dict]:
    """行业密度因子：N日滚动行业研报密度。"""
    end = target_date
    start = end - timedelta(days=window)

    sector_data: dict[str, list[dict]] = defaultdict(list)
    for d in range(window + 1):
        dt = start + timedelta(days=d)
        path = SIGNAL_DIR / "reports" / f"{dt}.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text("utf-8"))
            for it in data.get("items", []):
                for s in it.get("sectors", []):
                    sector_data[s].append(it)
        except Exception:
            pass

    results = []
    for sector, items in sector_data.items():
        bull = sum(1 for it in items if it.get("rating", "") in RATING_BULL)
        bear = sum(1 for it in items if it.get("rating", "") in RATING_BEAR)
        eps_vals = [_safe_positive(it.get("eps")) for it in items]
        eps_vals = [v for v in eps_vals if v is not None]
        results.append({
            "sector": sector,
            "report_count": len(items),
            "bull_count": bull,
            "bear_count": bear,
            "bull_ratio": round(bull / (bull + bear), 4) if (bull + bear) > 0 else 0.0,
            "eps_mean": round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
            "window_days": window,
        })

    return sorted(results, key=lambda x: -x["report_count"])


def build_report_momentum(target_date: date, window: int = 7) -> dict:
    """研报动量因子：评级变化趋势。"""
    end = target_date
    start = end - timedelta(days=window)

    all_items = []
    for d in range(window + 1):
        dt = start + timedelta(days=d)
        path = SIGNAL_DIR / "reports" / f"{dt}.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text("utf-8"))
            for it in data.get("items", []):
                it["_date"] = str(dt)
                all_items.append(it)
        except Exception:
            pass

    if not all_items:
        return {}

    # 按股票聚合，按日期排序
    by_stock: dict[str, list[dict]] = defaultdict(list)
    for it in all_items:
        code = it.get("stock_code", "")
        if code:
            by_stock[code].append(it)
    for code in by_stock:
        by_stock[code].sort(key=lambda x: x.get("_date", ""))

    upgrades = 0
    downgrades = 0
    for code, items in by_stock.items():
        if len(items) < 2:
            continue
        first_score = items[0].get("rating_score", 0)
        last_score = items[-1].get("rating_score", 0)
        if last_score > first_score:
            upgrades += 1
        elif last_score < first_score:
            downgrades += 1

    return {
        "date": str(target_date),
        "window_days": window,
        "total_reports": len(all_items),
        "unique_stocks": len(by_stock),
        "upgrades": upgrades,
        "downgrades": downgrades,
        "net_momentum": upgrades - downgrades,
    }


def aggregate_all(target_date: date) -> dict:
    """聚合所有因子到当日factor文件。"""
    heat = build_daily_heat(target_date)
    density = build_sector_density(target_date)
    momentum = build_report_momentum(target_date)

    # 读取已有factor文件（policy可能已写入）
    factor_path = FACTOR_DIR / f"{target_date}.json"
    existing: dict = {}
    if factor_path.exists():
        try:
            existing = json.loads(factor_path.read_text("utf-8"))
        except Exception:
            pass

    result = dict(existing)
    result["date"] = str(target_date)
    if heat:
        result["heat"] = heat
    if density:
        result["sector_density"] = density
    if momentum:
        result["momentum"] = momentum

    FACTOR_DIR.mkdir(parents=True, exist_ok=True)
    factor_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 同时保存子目录
    if heat:
        heat_dir = FACTOR_DIR / "report_heat"
        heat_dir.mkdir(parents=True, exist_ok=True)
        (heat_dir / f"{target_date}.json").write_text(
            json.dumps(heat, ensure_ascii=False, indent=2), encoding="utf-8")

    if density:
        density_dir = FACTOR_DIR / "sector_density"
        density_dir.mkdir(parents=True, exist_ok=True)
        (density_dir / f"{target_date}.json").write_text(
            json.dumps(density, ensure_ascii=False, indent=2), encoding="utf-8")

    if momentum:
        mom_dir = FACTOR_DIR / "report_momentum"
        mom_dir.mkdir(parents=True, exist_ok=True)
        (mom_dir / f"{target_date}.json").write_text(
            json.dumps(momentum, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "date": str(target_date),
        "has_heat": bool(heat),
        "has_density": bool(density),
        "has_momentum": bool(momentum),
    }
