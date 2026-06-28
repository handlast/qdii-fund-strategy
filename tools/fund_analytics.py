"""基金分析数据拉取：评级、风险指标、经理信息。

用法:
    python tools/fund_analytics.py ratings              # 全量评级快照
    python tools/fund_analytics.py risk 012922          # 单只风险指标
    python tools/fund_analytics.py risk 012922 021842   # 多只
    python tools/fund_analytics.py risk all             # 持仓全部
    python tools/fund_analytics.py managers             # 全量经理快照
    python tools/fund_analytics.py all                  # 拉持仓基金全部数据
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import FUNDS, DATA_DIR
from core.db import (
    get_connection,
    init_db,
    insert_fund_ratings_batch,
    insert_fund_risk_metrics,
    insert_fund_managers_batch,
    load_fund_ratings,
    load_fund_risk_metrics,
    load_fund_managers,
)


def _retry(func, *args, retries: int = 2, timeout_sec: int = 30, label: str = ""):
    """带重试和超时的 API 调用。"""
    import concurrent.futures
    for attempt in range(retries):
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(func, *args)
                return future.result(timeout=timeout_sec)
        except Exception as e:
            if attempt == retries - 1:
                print(f"  [FAIL] {label}: {e}")
                return None
    return None


def _fund_codes() -> list[str]:
    return [str(f["code"]).zfill(6) for f in FUNDS]


# ── 评级 ────────────────────────────────────────────────────────────────────


def fetch_ratings(filter_codes: list[str] | None = None) -> int:
    """拉取基金评级。filter_codes 为空则拉全量。返回写入条数。"""
    import akshare as ak

    today = date.today().isoformat()
    print(f"[ratings] 拉取评级数据 ({today})...")

    df = _retry(ak.fund_rating_all, retries=2, timeout_sec=60, label="fund_rating_all")
    if df is None or df.empty:
        print("  [WARN] 评级数据为空")
        return 0

    # 代码列标准化
    df["代码"] = df["代码"].astype(str).str.zfill(6)

    # 如果指定了基金代码，只保留匹配的
    if filter_codes:
        df = df[df["代码"].isin(filter_codes)]
        if df.empty:
            print(f"  [WARN] 指定基金 {filter_codes} 在评级数据中未找到")
            return 0

    items = []
    for _, row in df.iterrows():
        ratings = []
        r_sh = _safe_int(row.get("上海证券"))
        r_zs = _safe_int(row.get("招商证券"))
        r_ja = _safe_int(row.get("济安金信"))
        r_ms = _safe_float(row.get("晨星评级"))
        for r in (r_sh, r_zs, r_ja, r_ms):
            if r > 0:
                ratings.append(r)

        items.append({
            "fund_code": str(row["代码"]),
            "fund_name": str(row.get("简称", "")),
            "manager": str(row.get("基金经理", "")),
            "company": str(row.get("基金公司", "")),
            "rating_sh": r_sh,
            "rating_zs": r_zs,
            "rating_ja": r_ja,
            "rating_ms": r_ms,
            "star5_count": _safe_int(row.get("5星评级家数")),
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0,
        })

    count = insert_fund_ratings_batch(items, today)
    print(f"  [OK] 写入 {count} 条评级 (过滤后 {len(df)} 只)")
    return count


# ── 风险指标 ────────────────────────────────────────────────────────────────


def fetch_risk(fund_code: str) -> bool:
    """拉取单只基金的风险指标（雪球分析+业绩）。返回是否成功。"""
    import akshare as ak

    today = date.today().isoformat()
    code = str(fund_code).zfill(6)
    print(f"[risk] 拉取 {code} 风险指标...")

    # 分析数据（夏普、波动率、回撤）
    analysis = _retry(
        ak.fund_individual_analysis_xq, code,
        retries=2, timeout_sec=30, label=f"analysis_{code}",
    )

    # 业绩数据（收益、排名）
    achievement = _retry(
        ak.fund_individual_achievement_xq, code,
        retries=2, timeout_sec=30, label=f"achievement_{code}",
    )

    if analysis is None and achievement is None:
        print(f"  [FAIL] {code}: 两个数据源都失败")
        return False

    # 解析分析数据
    metrics = {
        "fund_code": code,
        "sharpe_1y": 0.0, "sharpe_3y": 0.0,
        "max_drawdown_1y": 0.0, "max_drawdown_3y": 0.0,
        "volatility_1y": 0.0, "volatility_3y": 0.0,
        "risk_reward_peer_1y": 50, "risk_reward_peer_3y": 50,
        "rank_1m": 0, "rank_1y": 0,
        "return_1m": 0.0, "return_3m": 0.0, "return_6m": 0.0,
        "return_1y": 0.0, "return_ytd": 0.0,
    }

    if analysis is not None and not analysis.empty:
        # 雪球接口列名可能因基金类型不同而变化，做容错处理
        cols = set(analysis.columns)
        for _, row in analysis.iterrows():
            period = str(row.get("周期", ""))
            is_1y = "1" in period
            is_3y = "3" in period

            # 尝试多种可能的列名
            sharpe = _safe_float(
                row.get("年化夏普比率") or row.get("self_index.sharpe_rank") or 0
            )
            drawdown = _safe_float(
                row.get("最大回撤") or row.get("self_index.max_draw_down") or 0
            )
            volatility = _safe_float(
                row.get("年化波动率") or row.get("self_index.volatility_rank") or 0
            )
            risk_reward = _safe_int(
                row.get("较同类风险收益比") or row.get("investment_cost_performance") or 50
            )

            if is_1y:
                metrics["sharpe_1y"] = sharpe
                metrics["max_drawdown_1y"] = drawdown
                metrics["volatility_1y"] = volatility
                metrics["risk_reward_peer_1y"] = risk_reward
            elif is_3y:
                metrics["sharpe_3y"] = sharpe
                metrics["max_drawdown_3y"] = drawdown
                metrics["volatility_3y"] = volatility
                metrics["risk_reward_peer_3y"] = risk_reward

    # 解析业绩数据
    if achievement is not None and not achievement.empty:
        for _, row in achievement.iterrows():
            period = str(row.get("周期", ""))
            typ = str(row.get("业绩类型", ""))
            ret = _safe_float(row.get("本产品区间收益"))
            rank_str = str(row.get("周期收益同类排名", ""))
            rank = _parse_rank(rank_str)

            if typ == "阶段业绩":
                if "1月" in period or "近1月" in period:
                    metrics["return_1m"] = ret
                    metrics["rank_1m"] = rank
                elif "3月" in period or "近3月" in period:
                    metrics["return_3m"] = ret
                elif "6月" in period or "近6月" in period:
                    metrics["return_6m"] = ret
                elif "1年" in period or "近1年" in period:
                    metrics["return_1y"] = ret
                    metrics["rank_1y"] = rank
            elif typ == "年度业绩":
                if "今年" in period:
                    metrics["return_ytd"] = ret

    insert_fund_risk_metrics(
        fund_code=code,
        run_date=today,
        **{k: v for k, v in metrics.items() if k != "fund_code"},
    )
    print(f"  [OK] {code}: 夏普1Y={metrics['sharpe_1y']:.2f}, "
          f"回撤1Y={metrics['max_drawdown_1y']:.2f}%, "
          f"收益1Y={metrics['return_1y']:.2f}%")
    return True


# ── 经理 ────────────────────────────────────────────────────────────────────


def fetch_managers(filter_codes: list[str] | None = None) -> int:
    """拉取基金经理数据。filter_codes 为空则拉全量。返回写入条数。"""
    import akshare as ak

    today = date.today().isoformat()
    print(f"[managers] 拉取经理数据 ({today})...")

    df = _retry(ak.fund_manager_em, retries=2, timeout_sec=120, label="fund_manager_em")
    if df is None or df.empty:
        print("  [WARN] 经理数据为空")
        return 0

    # 标准化基金代码列
    df["现任基金代码"] = df["现任基金代码"].astype(str).str.zfill(6)

    # 如果指定了基金代码，只保留管理这些基金的经理
    if filter_codes:
        mask = df["现任基金代码"].isin(filter_codes)
        df = df[mask]
        if df.empty:
            print(f"  [WARN] 指定基金 {filter_codes} 的经理未找到")
            return 0

    # 按经理姓名聚合（同一经理管理多只基金）
    grouped = df.groupby("姓名")
    items = []
    for name, group in grouped:
        fund_codes = group["现任基金代码"].unique().tolist()
        fund_names = group["现任基金"].unique().tolist()
        row = group.iloc[0]
        items.append({
            "manager_name": str(name),
            "company": str(row.get("所属公司", "")),
            "fund_codes": json.dumps(fund_codes, ensure_ascii=False),
            "fund_names": json.dumps(fund_names, ensure_ascii=False),
            "tenure_days": _safe_int(row.get("累计从业时间")),
            "total_aum": _safe_float(row.get("现任基金资产总规模")),
            "best_return": _safe_float(row.get("现任基金最佳回报")),
        })

    count = insert_fund_managers_batch(items, today)
    print(f"  [OK] 写入 {count} 条经理数据")
    return count


# ── 辅助函数 ────────────────────────────────────────────────────────────────


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        import math
        if isinstance(val, float) and math.isnan(val):
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def _safe_int(val, default: int = 0) -> int:
    try:
        if val is None:
            return default
        import math
        if isinstance(val, float) and math.isnan(val):
            return default
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _parse_rank(rank_str: str) -> int:
    """解析 '6/165' 格式排名，返回分子。"""
    try:
        if "/" in str(rank_str):
            return int(str(rank_str).split("/")[0].strip())
        return int(float(rank_str))
    except (ValueError, TypeError):
        return 0


# ── 全量拉取 ────────────────────────────────────────────────────────────────


def fetch_all() -> None:
    """拉取持仓基金的全部分析数据。"""
    codes = _fund_codes()
    if not codes:
        print("[WARN] 无持仓基金配置")
        return

    print(f"[all] 持仓基金: {codes}")
    print()

    # 1. 评级（全量快照，过滤持仓）
    fetch_ratings(filter_codes=codes)
    print()

    # 2. 风险指标（逐只拉取）
    for code in codes:
        fetch_risk(code)
    print()

    # 3. 经理（全量快照，过滤持仓相关经理）
    fetch_managers(filter_codes=codes)
    print()

    # 汇总
    print("=" * 50)
    print("[all] 完成。数据概览:")
    ratings_df = load_fund_ratings(days=1)
    risk_df = load_fund_risk_metrics(days=1)
    managers_df = load_fund_managers(days=1)
    print(f"  评级: {len(ratings_df)} 条")
    print(f"  风险: {len(risk_df)} 条")
    print(f"  经理: {len(managers_df)} 条")


# ── CLI ─────────────────────────────────────────────────────────────────────


def main() -> None:
    init_db()
    if len(sys.argv) < 2:
        print("用法:")
        print("  python tools/fund_analytics.py ratings              # 全量评级快照")
        print("  python tools/fund_analytics.py risk 012922          # 单只风险指标")
        print("  python tools/fund_analytics.py risk all             # 持仓全部")
        print("  python tools/fund_analytics.py managers             # 全量经理快照")
        print("  python tools/fund_analytics.py all                  # 持仓基金全部数据")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "ratings":
        fetch_ratings()
    elif mode == "risk":
        if len(sys.argv) < 3:
            print("需要传入基金代码: python tools/fund_analytics.py risk 012922 [021842 ...]")
            sys.exit(1)
        codes = sys.argv[2:]
        if codes == ["all"]:
            codes = _fund_codes()
        for code in codes:
            fetch_risk(code)
    elif mode == "managers":
        fetch_managers()
    elif mode == "all":
        fetch_all()
    else:
        print(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
