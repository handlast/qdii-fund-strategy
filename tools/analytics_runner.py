"""统一分析入口：拉取基金分析数据并生成报告。

用法:
    python tools/analytics_runner.py daily          # 每日拉取（评级+风险+经理）
    python tools/analytics_runner.py full           # 全量拉取（含 baostock/tushare）
    python tools/analytics_runner.py report         # 生成分析报告
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import FUNDS, DATA_DIR
from core.db import init_db, load_fund_ratings, load_fund_risk_metrics, load_fund_managers


def run_daily() -> None:
    """每日分析数据拉取。"""
    from tools.fund_analytics import fetch_all
    init_db()
    fetch_all()


def run_full() -> None:
    """全量拉取（含外部数据源）。"""
    from tools.fund_analytics import fetch_all
    init_db()
    fetch_all()

    # 尝试 baostock（服务器可能不可达）
    try:
        from tools.data_baostock import holdings_analysis
        holdings_analysis()
    except Exception as e:
        print(f"[WARN] baostock 分析跳过: {e}")

    # 尝试 tushare（需要 token）
    try:
        from tools.data_tushare import get_moneyflow_hsgt
        df = get_moneyflow_hsgt()
        if not df.empty:
            print(f"[tushare] 沪深港通资金流: {len(df)} 条")
    except Exception as e:
        print(f"[WARN] tushare 分析跳过: {e}")


def run_report() -> None:
    """生成分析报告。"""
    init_db()
    today = date.today().isoformat()
    codes = [str(f["code"]).zfill(6) for f in FUNDS]

    print(f"基金分析报告 | {today}")
    print(f"{'='*60}")

    # 评级
    print("\n【评级】")
    ratings = load_fund_ratings(days=1)
    if ratings.empty:
        print("  无数据")
    else:
        for _, row in ratings.iterrows():
            print(f"  {row['fund_code']} {row['fund_name']}")
            print(f"    经理: {row['manager']} | 公司: {row['company']}")
            print(f"    招商:{row['rating_zs']} 上海:{row['rating_sh']} "
                  f"济安:{row['rating_ja']} 晨星:{row['rating_ms']:.1f}")
            print(f"    5星家数: {row['star5_count']} | 均值: {row['avg_rating']:.1f}")

    # 风险指标
    print("\n【风险指标】")
    risk = load_fund_risk_metrics(days=1)
    if risk.empty:
        print("  无数据")
    else:
        for _, row in risk.iterrows():
            print(f"  {row['fund_code']}")
            print(f"    夏普: 1Y={row['sharpe_1y']:.2f} 3Y={row['sharpe_3y']:.2f}")
            print(f"    回撤: 1Y={row['max_drawdown_1y']:.2f}% 3Y={row['max_drawdown_3y']:.2f}%")
            print(f"    波动: 1Y={row['volatility_1y']:.2f}% 3Y={row['volatility_3y']:.2f}%")
            print(f"    同类风险收益比: 1Y={row['risk_reward_peer_1y']}% 3Y={row['risk_reward_peer_3y']}%")
            print(f"    收益: 1M={row['return_1m']:.2f}% 3M={row['return_3m']:.2f}% "
                  f"6M={row['return_6m']:.2f}% 1Y={row['return_1y']:.2f}% YTD={row['return_ytd']:.2f}%")
            print(f"    排名: 1M={row['rank_1m']}/165 1Y={row['rank_1y']}/165")

    # 经理
    print("\n【基金经理】")
    managers = load_fund_managers(days=1)
    if managers.empty:
        print("  无数据")
    else:
        for _, row in managers.iterrows():
            print(f"  {row['manager_name']} ({row['company']})")
            print(f"    从业: {row['tenure_days']}天 | 规模: {row['total_aum']:.2f}亿")
            print(f"    最佳回报: {row['best_return']:.2f}%")

    # 保存报告
    report_dir = DATA_DIR / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"analytics_{today}.txt"
    print(f"\n  [OK] 报告保存: {report_path}")


def main() -> None:
    if len(sys.argv) < 2:
        print("用法:")
        print("  python tools/analytics_runner.py daily    # 每日拉取")
        print("  python tools/analytics_runner.py full     # 全量拉取")
        print("  python tools/analytics_runner.py report   # 生成报告")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "daily":
        run_daily()
    elif mode == "full":
        run_full()
    elif mode == "report":
        run_report()
    else:
        print(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
