"""因子存储规范化：统一为平铺JSON，date字段在第一位。

规范化规则：
1. 所有文件顶层必须有date字段（第一位）
2. 因子值平铺，不嵌套在aggregate/sectors等子结构里
3. 去除原始数据（items）和元数据（fetched_at/llm_provider等）

用法:
    python scripts/normalize_factors.py
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────

POLICY_DIR = DATA_DIR / "factor" / "daily"
HEAT_DIR = DATA_DIR / "factor" / "daily" / "report_heat"
SECTOR_DIR = DATA_DIR / "factor" / "daily" / "sector_density"
MOMENTUM_DIR = DATA_DIR / "factor" / "daily" / "report_momentum"
MARKET_DIR = DATA_DIR / "factor" / "daily" / "market"
WEEKLY_DIR = DATA_DIR / "factor" / "weekly"
MONTHLY_DIR = DATA_DIR / "factor" / "monthly"


def _ordered(date: str, **fields: object) -> dict[str, object]:
    """构造date在第一位的dict。"""
    return {"date": date, **fields}


def normalize_policy_daily() -> int:
    """政策日频：提取因子字段，去除items/metadata。"""
    skip = {"dynamic_pool.json"}
    count = 0

    for f in sorted(POLICY_DIR.glob("*.json")):
        if f.name in skip:
            continue
        raw = json.loads(f.read_text("utf-8"))
        p = raw.get("policy", {})

        if p:
            # 新格式
            clean = _ordered(
                date=raw["date"],
                policy_composite=p.get("composite", 0.0),
                policy_count=p.get("count", 0),
                policy_positive=p.get("positive", 0),
                policy_negative=p.get("negative", 0),
                policy_sectors="|".join(p.get("sectors", {}).keys()),
            )
        else:
            # 旧格式兜底
            agg = raw.get("aggregate", {})
            if not agg:
                continue
            clean = _ordered(
                date=raw["date"],
                policy_total_score=agg.get("policy_total_score", 0.0),
                policy_composite_score=agg.get("policy_composite_score", 0.0),
                policy_real_count=agg.get("policy_real_count", 0),
                policy_fake_count=agg.get("policy_fake_count", 0),
                policy_report_count=agg.get("policy_report_count", 0),
                active_sectors=agg.get("active_sectors", ""),
            )
        f.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    return count


def normalize_sector_density() -> int:
    """行业密度：保持sectors数组结构，date在第一位。"""
    count = 0

    for f in sorted(SECTOR_DIR.glob("*.json")):
        raw = json.loads(f.read_text("utf-8"))
        clean = _ordered(
            date=raw["date"],
            sector_count=raw.get("sector_count", 0),
            sectors=raw.get("sectors", []),
        )
        f.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    return count


def normalize_report_momentum() -> int:
    """评级动量：date移到第一位。"""
    count = 0

    for f in sorted(MOMENTUM_DIR.glob("*.json")):
        raw = json.loads(f.read_text("utf-8"))
        dt = raw.pop("date", "")
        clean = _ordered(date=dt, **raw)
        f.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    return count


def normalize_weekly() -> int:
    """周频因子：date在第一位。"""
    count = 0

    for f in sorted(WEEKLY_DIR.glob("*.json")):
        raw = json.loads(f.read_text("utf-8"))
        dt = raw.get("date", "")
        # 只保留因子字段，去除items等
        keep = {k: v for k, v in raw.items()
                if k not in ("date", "items", "fetched_at", "llm_provider", "llm_model")}
        clean = _ordered(date=dt, **keep)
        f.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    return count


def normalize_monthly() -> int:
    """月频因子：date在第一位。"""
    count = 0

    for f in sorted(MONTHLY_DIR.glob("*.json")):
        raw = json.loads(f.read_text("utf-8"))
        dt = raw.get("date", "")
        keep = {k: v for k, v in raw.items()
                if k not in ("date", "items", "fetched_at", "llm_provider", "llm_model")}
        clean = _ordered(date=dt, **keep)
        f.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    return count


def verify_all() -> None:
    """验证所有因子文件格式。"""
    dirs = [
        ("policy_daily", POLICY_DIR, {"dynamic_pool.json"}),
        ("report_heat", HEAT_DIR, set()),
        ("sector_density", SECTOR_DIR, set()),
        ("report_momentum", MOMENTUM_DIR, set()),
        ("market", MARKET_DIR, set()),
        ("weekly", WEEKLY_DIR, set()),
        ("monthly", MONTHLY_DIR, set()),
    ]

    errors: list[str] = []
    for name, d, skip in dirs:
        files = sorted(d.glob("*.json"))
        for f in files:
            if f.name in skip:
                continue
            try:
                data = json.loads(f.read_text("utf-8"))
            except json.JSONDecodeError:
                errors.append(f"{name}/{f.name}: JSON解析失败")
                continue
            if "date" not in data:
                errors.append(f"{name}/{f.name}: 缺少date字段")
            keys = list(data.keys())
            if keys and keys[0] != "date":
                errors.append(f"{name}/{f.name}: date不在第一位")

    if errors:
        log.warning("\n验证发现 %d 个问题:", len(errors))
        for e in errors:
            log.warning("  %s", e)
    else:
        log.info("\n验证通过: 所有因子文件格式规范")


def main() -> None:
    log.info("因子存储规范化")
    log.info("=" * 50)

    n = normalize_policy_daily()
    log.info("政策日频: %d文件", n)

    n = normalize_sector_density()
    log.info("行业密度: %d文件", n)

    n = normalize_report_momentum()
    log.info("评级动量: %d文件", n)

    n = normalize_weekly()
    log.info("周频因子: %d文件", n)

    n = normalize_monthly()
    log.info("月频因子: %d文件", n)

    log.info("研报热力: 跳过（已规范）")
    log.info("市场行情: 跳过（已规范）")

    verify_all()


if __name__ == "__main__":
    main()
