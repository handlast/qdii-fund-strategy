"""扩展基金宇宙：从全量19810只基金中筛选Top 2000，批量拉NAV。"""

import sys
import time
from collections.abc import Mapping
from pathlib import Path
from threading import local

import akshare as ak
import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.data_fetcher import (
    NavFetchOutcome,
    fetch_fund_nav_from_akshare,
    is_temporary_nav_error,
    load_nav_csv_with_metadata,
    run_adaptive_nav_fetch,
    write_nav_csv_with_metadata,
)
from core.metrics import validate_nav_dataframe

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"
NAV_DIR.mkdir(exist_ok=True)

# 排除的基金类型关键词
EXCLUDE_KW = "货币|短期理财|同业存单|净值型理财|活期|宝类"

# 最少交易天数（约2年）
MIN_DAYS = 480
_FETCH_STATUS = local()


def fetch_fund_list() -> pd.DataFrame:
    """拉取全量开放式基金列表。"""
    print("[1/3] 拉取全量基金列表...")
    df = ak.fund_open_fund_rank_em(symbol="全部")
    # 按位置重命名（列名有编码问题）
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    df["code"] = df["code"].astype(str).str.zfill(6)
    print(f"  全量: {len(df)} 只")
    return df


def filter_candidates(df: pd.DataFrame, top_n: int = 2000) -> list[str]:
    """筛选候选基金：排除货币/理财，按1年收益取Top N。"""
    print(f"[2/3] 筛选候选基金 (Top {top_n})...")

    # 排除货币/理财
    mask = ~df["name"].astype(str).str.contains(EXCLUDE_KW, na=False)
    filtered = df[mask].copy()
    print(f"  排除货币/理财后: {len(filtered)}")

    # 转换1年收益为数值
    filtered["chg_1y"] = pd.to_numeric(filtered["chg_1y"], errors="coerce")
    filtered = filtered.dropna(subset=["chg_1y"])

    # 按1年收益降序排列
    filtered = filtered.sort_values("chg_1y", ascending=False)

    # 取前N个（去重A/C份额，保留收益更高的）
    seen_base: dict[str, str] = {}
    selected: list[str] = []
    for _, row in filtered.iterrows():
        code = row["code"]
        name = str(row["name"])
        # 去重A/C份额
        import re
        base = re.sub(r"[ABC]$", "", name.replace("（", "(").split("(")[0].strip())
        if base in seen_base:
            continue
        seen_base[base] = code
        selected.append(code)
        if len(selected) >= top_n:
            break

    print(f"  去重A/C后选取: {len(selected)}")
    return selected


def _cached_nav_is_valid(cache: Path) -> bool:
    if not cache.exists():
        return False
    try:
        frame = load_nav_csv_with_metadata(cache)
        validate_nav_dataframe(frame, context=f"build_universe.cache:{cache}")
        return len(frame) >= MIN_DAYS
    except Exception:
        return False


def _fetch_nav_uncaught(
    code: str,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> NavFetchOutcome:
    cache = NAV_DIR / f"{code}.csv"
    if _cached_nav_is_valid(cache):
        return NavFetchOutcome(value=True)
    try:
        df = fetch_fund_nav_from_akshare(code, source_metadata=source_metadata)
        if len(df) < MIN_DAYS:
            return NavFetchOutcome(
                error=ValueError(f"NAV history shorter than {MIN_DAYS} days"),
            )
        write_nav_csv_with_metadata(df, cache, source_metadata=source_metadata)
        return NavFetchOutcome(value=True)
    except Exception as exc:
        return NavFetchOutcome(
            temporary=is_temporary_nav_error(exc),
            error=exc,
        )


def fetch_nav(
    code: str,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> bool:
    """拉取单只基金NAV，存CSV；保持旧的 bool 返回值。"""
    outcome = _fetch_nav_uncaught(code, source_metadata=source_metadata)
    _FETCH_STATUS.last = outcome
    if outcome.error is not None:
        print(f"  NAV获取失败 {code}: {type(outcome.error).__name__}: {outcome.error}")
    return outcome.succeeded


def _fetch_nav_attempt(
    code: str,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> NavFetchOutcome:
    """Call the compatibility wrapper while retaining retry classification."""
    _FETCH_STATUS.last = None
    try:
        result = fetch_nav(code, source_metadata=source_metadata)
    except Exception as exc:
        return NavFetchOutcome(
            temporary=is_temporary_nav_error(exc),
            error=exc,
        )
    status = getattr(_FETCH_STATUS, "last", None)
    if isinstance(status, NavFetchOutcome):
        return status
    return NavFetchOutcome(value=result)


def bulk_fetch_nav(
    codes: list[str],
    *,
    source_metadata: Mapping[str, object] | None = None,
    max_workers: int = 8,
    max_workers_cap: int = 16,
    retry_rounds: int = 1,
) -> int:
    """批量拉取NAV；并发按批次升降档，临时失败才重试。"""
    codes = list(dict.fromkeys(str(code).zfill(6) for code in codes))
    existing = sum(1 for c in codes if _cached_nav_is_valid(NAV_DIR / f"{c}.csv"))
    to_fetch = [c for c in codes if not _cached_nav_is_valid(NAV_DIR / f"{c}.csv")]
    print(
        f"[3/3] 拉取NAV: 已有{existing}, 需拉{len(to_fetch)}, "
        f"并发{max_workers}→{max_workers_cap}, 失败重试{retry_rounds}轮"
    )
    successful, failed = run_adaptive_nav_fetch(
        to_fetch,
        lambda code: _fetch_nav_attempt(code, source_metadata=source_metadata),
        item_label=str,
        max_workers=max_workers,
        max_workers_cap=max_workers_cap,
        retry_rounds=retry_rounds,
    )
    if failed:
        print(f"  最终失败: {len(failed)} 只: {', '.join(failed)}")

    total = existing + len(successful)
    print(f"  完成: 总计{total} 只基金有NAV数据")
    return total


def main() -> None:
    import argparse

    t0 = time.time()
    parser = argparse.ArgumentParser(description="扩展基金宇宙并批量拉取 NAV")
    parser.add_argument("--top-n", type=int, default=2000, help="候选基金数量")
    parser.add_argument("--workers", type=int, default=8, help="并发抓取数")
    parser.add_argument("--max-workers", type=int, default=16, help="并发上限")
    parser.add_argument("--retry-rounds", type=int, default=1, help="批量失败重试轮数")
    args = parser.parse_args()

    df = fetch_fund_list()
    codes = filter_candidates(df, top_n=args.top_n)
    total = bulk_fetch_nav(
        codes,
        max_workers=args.workers,
        max_workers_cap=args.max_workers,
        retry_rounds=args.retry_rounds,
    )
    elapsed = time.time() - t0
    print(f"\n总计: {total} 只基金NAV, 耗时 {elapsed/60:.1f} 分钟")
    print(f"NAV目录: {NAV_DIR}")


if __name__ == "__main__":
    main()
