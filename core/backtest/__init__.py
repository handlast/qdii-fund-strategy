"""统一回测框架：一个引擎 + 可插拔模块。

用法：
    from core.backtest import BacktestConfig, BacktestData, run_backtest
    config = BacktestConfig(name="红利因子", date_range=("2026-01-01", "2026-06-30"))
    data = BacktestData.load(config)
    results = run_backtest(config, data)
"""

from core.backtest.data import BacktestData
from core.backtest.engine import BacktestConfig, MonthResult, run_backtest
from core.backtest.position import apply_equal_weight, apply_quality_weight, apply_regime
from core.backtest.report import compare_strategies, print_fund_details, print_summary, save_csv
from core.backtest.score import score_combined, score_factors, score_quality
from core.backtest.select import select_by_factor, select_by_holdings, select_by_sector, select_qdii, select_universe

__all__ = [
    "BacktestData",
    "BacktestConfig",
    "MonthResult",
    "run_backtest",
    "select_by_sector",
    "select_by_factor",
    "select_by_holdings",
    "select_qdii",
    "select_universe",
    "score_quality",
    "score_factors",
    "score_combined",
    "apply_regime",
    "apply_equal_weight",
    "apply_quality_weight",
    "print_summary",
    "print_fund_details",
    "save_csv",
    "compare_strategies",
]
