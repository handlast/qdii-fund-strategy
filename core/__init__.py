"""金融因子分析框架。

子模块：
- config: 全局配置
- metrics: 公共指标计算（NAV加载/Sharpe/回撤/NW调整）
- factor_utils: 因子计算
- factor_registry: 因子注册表
- ic_engine: 统一IC计算框架（5种方法 + 截面/时序/滚动/分位/分组）
- ic_significance: IC显著性检验（Newey-West + BH-FDR）
- ir_module: IR分解
- benchmark: 基准对比（做T vs 持有，红利 vs 板块）
- walkforward: Walk-Forward 回测（IR选因子 + 双信号）
- backtest: 月度回测框架
- trading: 日度做T交易框架
- scoring: 评分
- data_fetcher: 数据获取
- llm_provider: LLM接入
"""

from core.metrics import (
    MetricsResult,
    NAV_DIR,
    MAX_NAV_GAP_DAYS,
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    ensure_homogeneous_nav_basis,
    validate_nav_aggregation_contract,
    validate_research_nav_aggregation_contract,
    validate_interface_observed_research_contract,
    validate_interface_observed_research_only_contract,
    load_nav_series,
    load_nav_dataframe,
    load_multi_nav,
    compute_daily_returns,
    compute_period_return,
    compute_portfolio_daily_returns,
    calc_metrics,
    calc_sharpe,
    calc_newey_west_sharpe,
    calc_max_drawdown,
)
from core.benchmark import (
    BenchmarkComparison,
    BenchmarkResult,
    FullBenchmark,
    buy_and_hold_return,
    compare_trading_vs_hold,
    print_benchmark_report,
    run_full_benchmark,
    sample_universe_returns,
)
from core.walkforward import (
    get_candidate_factors,
    DualWeights,
    FactorIR,
    WFPeriod,
    WFResult,
    compute_factor_ic_series,
    compute_factor_ir,
    generate_dual_signal,
    print_wf_report,
    run_walkforward,
    select_dual_weights,
)
from core.ic_engine import (
    IC_METHODS,
    compute_ic,
    compute_panel_ic,
    compute_panel_ic_multi,
    compute_panel_ic_by_regime,
    compute_ts_ic,
    compute_rolling_ic,
    compute_panel_ic_multi_period,
    compute_quantile_returns,
    compute_group_ic,
    compute_factor_eval,
    build_nav_factor_panels,
    build_monthly_dates,
)
from core.ic_significance import (
    ic_ttest_naive,
    ic_ttest_newey_west,
    ic_significance_permutation,
    bh_fdr_correction,
    test_factor_ic,
    batch_test_factors,
    bootstrap_ic_ci,
    deflated_sharpe_ratio,
    fama_macbeth_significance,
    harvey_threshold_test,
)

__all__ = [
    # ── metrics ──
    "MetricsResult",
    "NAV_DIR",
    "MAX_NAV_GAP_DAYS",
    "DEFAULT_RETURN_BASIS",
    "NavBasisError",
    "ensure_homogeneous_nav_basis",
    "validate_nav_aggregation_contract",
    "validate_research_nav_aggregation_contract",
    "validate_interface_observed_research_contract",
    "validate_interface_observed_research_only_contract",
    "load_nav_series",
    "load_nav_dataframe",
    "load_multi_nav",
    "compute_daily_returns",
    "compute_period_return",
    "compute_portfolio_daily_returns",
    "calc_metrics",
    "calc_sharpe",
    "calc_newey_west_sharpe",
    "calc_max_drawdown",
    # ── benchmark ──
    "BenchmarkResult",
    "BenchmarkComparison",
    "FullBenchmark",
    "buy_and_hold_return",
    "sample_universe_returns",
    "compare_trading_vs_hold",
    "run_full_benchmark",
    "print_benchmark_report",
    # ── walkforward ──
    "get_candidate_factors",
    "FactorIR",
    "DualWeights",
    "WFPeriod",
    "WFResult",
    "compute_factor_ic_series",
    "compute_factor_ir",
    "select_dual_weights",
    "generate_dual_signal",
    "run_walkforward",
    "print_wf_report",
    # ── ic_engine ──
    "IC_METHODS",
    "compute_ic",
    "compute_panel_ic",
    "compute_panel_ic_multi",
    "compute_panel_ic_by_regime",
    "compute_ts_ic",
    "compute_rolling_ic",
    "compute_panel_ic_multi_period",
    "compute_quantile_returns",
    "compute_group_ic",
    "compute_factor_eval",
    "build_nav_factor_panels",
    "build_monthly_dates",
    # ── ic_significance ──
    "ic_ttest_naive",
    "ic_ttest_newey_west",
    "ic_significance_permutation",
    "bh_fdr_correction",
    "test_factor_ic",
    "batch_test_factors",
    "bootstrap_ic_ci",
    "deflated_sharpe_ratio",
    "fama_macbeth_significance",
    "harvey_threshold_test",
]
