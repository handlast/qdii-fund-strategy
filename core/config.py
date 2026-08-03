"""全局配置：基金列表、评分权重、策略参数、缓存路径。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


# ── 路径 ──────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parent.parent
LOCAL_LIBS = ROOT / "_libs"
DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"

VIX_HISTORY_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
VIX_CACHE_FILE = DATA_DIR / "vix_history.csv"
SHILLER_VALUATION_URL = "https://www.irrationalexuberance.com/shiller_downloads/ie_data.xls"
SHILLER_CACHE_FILE = DATA_DIR / "shiller_ie_data.xls"

LOCAL_VALUATION_CSV = DATA_DIR / "sp500_valuation.csv"
LOCAL_BREADTH_CSV = DATA_DIR / "sp500_breadth.csv"


# ── 基金列表 ──────────────────────────────────────────────────────────────────

FUNDS: list[dict[str, object]] = [
    {
        "priority": 1,
        "code": "012922",
        "name": "易方达全球精选混合",
        "role": "主仓，优先每日投",
        "latest_file": "yfd_global_growth_c_012922_today_buy_amount.csv",
        "detail_file": "yfd_global_growth_c_012922_latest_recommendation.csv",
        "history_file": "yfd_global_growth_c_012922_daily_suggestion.csv",
        "signal_args": [
            "--fixed", "10",
            "--min-dynamic", "5",
            "--max-dynamic", "10",
            "--primary-strategy", "dynamic",
            "--cash-budget", "3000",
            "--rolling-window", "150",
            "--drawdown-window", "150",
            "--signal-lag-days", "1",
            "--fund-nav-signal-lag-days", "1",
            "--pause-threshold", "32.5",
            "--pause-confirm-days", "2",
            "--resume-threshold", "37.5",
            "--normal-threshold", "42.5",
        ],
    },
    {
        "priority": 2,
        "code": "021842",
        "name": "国富全球科技互联混合",
        "role": "辅仓，低分可暂停",
        "latest_file": "guofu_global_tech_021842_today_buy_amount.csv",
        "detail_file": "guofu_global_tech_021842_latest_recommendation.csv",
        "history_file": "guofu_global_tech_021842_daily_suggestion.csv",
        "signal_args": [
            "--fixed", "20",
            "--min-dynamic", "10",
            "--max-dynamic", "20",
            "--primary-strategy", "pause_dynamic",
            "--cash-budget", "3000",
            "--anti-smile-action", "pause",
            "--optimization-objective-mode", "stable",
            "--rolling-window", "250",
            "--drawdown-window", "150",
            "--signal-lag-days", "1",
            "--fund-nav-signal-lag-days", "1",
            "--pause-threshold", "35",
            "--pause-confirm-days", "2",
            "--resume-threshold", "40",
            "--normal-threshold", "45",
        ],
    },
]

FUND_CODE_TO_NAME: dict[str, str] = {f["code"]: f["name"] for f in FUNDS}

DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES: dict[str, float] = {
    "012922": 10.0,
    "021842": 100.0,
    "017641": 20.0,
}


# ── 数据滞后天数 ──────────────────────────────────────────────────────────────

DEFAULT_US_MARKET_DATA_LAG_DAYS = 1
DEFAULT_FX_DATA_LAG_DAYS = 1
DEFAULT_LOCAL_DATA_LAG_DAYS = 1
DEFAULT_MACRO_DATA_LAG_DAYS = 1
DEFAULT_SHILLER_DATA_LAG_DAYS = 30
DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS = 1


# ── 评分体系 ──────────────────────────────────────────────────────────────────

SCORE_COMPONENTS: tuple[str, ...] = (
    "fund_nav_score",
    "price_position_score",
    "trend_score",
    "kline_score",
    "flow_score",
    "risk_appetite_score",
    "vix_risk_score",
    "credit_spread_score",
    "valuation_rate_score",
    "real_rate_score",
    "currency_score",
    "growth_relative_score",
    "market_width_score",
    "fund_premium_score",
    "ssf_sentiment_score",
    "qdii_purity_score",
    "resonance_score",
)

NORMAL_SCORE_WEIGHTS: dict[str, float] = {
    "fund_nav_score": 0.06,
    "price_position_score": 0.10,
    "trend_score": 0.10,
    "kline_score": 0.08,
    "flow_score": 0.06,
    "risk_appetite_score": 0.12,
    "valuation_rate_score": 0.10,
    "real_rate_score": 0.08,
    "currency_score": 0.08,
    "growth_relative_score": 0.05,
    "market_width_score": 0.04,
    "fund_premium_score": 0.02,
    "ssf_sentiment_score": 0.05,
    "qdii_purity_score": 0.02,
    "resonance_score": 0.04,
}

STRONG_BULL_SCORE_WEIGHTS: dict[str, float] = {
    "fund_nav_score": 0.04,
    "price_position_score": 0.07,
    "trend_score": 0.15,
    "kline_score": 0.09,
    "flow_score": 0.09,
    "risk_appetite_score": 0.07,
    "valuation_rate_score": 0.05,
    "real_rate_score": 0.06,
    "currency_score": 0.08,
    "growth_relative_score": 0.12,
    "market_width_score": 0.07,
    "fund_premium_score": 0.02,
    "ssf_sentiment_score": 0.04,
    "qdii_purity_score": 0.03,
    "resonance_score": 0.02,
}

PANIC_SCORE_WEIGHTS: dict[str, float] = {
    "fund_nav_score": 0.06,
    "price_position_score": 0.10,
    "trend_score": 0.02,
    "kline_score": 0.04,
    "flow_score": 0.03,
    "risk_appetite_score": 0.00,
    "vix_risk_score": 0.18,
    "credit_spread_score": 0.12,
    "valuation_rate_score": 0.17,
    "real_rate_score": 0.10,
    "currency_score": 0.08,
    "growth_relative_score": 0.00,
    "market_width_score": 0.01,
    "fund_premium_score": 0.02,
    "ssf_sentiment_score": 0.03,
    "qdii_purity_score": 0.02,
    "resonance_score": 0.06,
}

VALUATION_ABSOLUTE_WEIGHT = 0.55
VALUATION_RELATIVE_WINDOW = 756

# 内存级动态黑名单 — 每日由 LLM 扫雷更新，持仓穿透一票否决
GLOBAL_STOCK_BLACKLIST: list[str] = []


# ── 市场状态阈值（带滞回） ────────────────────────────────────────────────────

PANIC_ENTER_DRAWDOWN = -0.15
PANIC_EXIT_DRAWDOWN = -0.10
PANIC_ENTER_VIX = 30.0
PANIC_EXIT_VIX = 25.0
PANIC_ENTER_CREDIT_SPREAD = 6.0
PANIC_EXIT_CREDIT_SPREAD = 5.0
DXY_SHOCK_3D_THRESHOLD = 0.03   # DXY 3日暴拉 3% → 美元流动性冲击
DXY_SHOCK_5D_THRESHOLD = 0.05   # DXY 5日暴拉 5% → 极端流动性冲击

STRONG_BULL_ENTER_DRAWDOWN = -0.05
STRONG_BULL_EXIT_DRAWDOWN = -0.08
STRONG_BULL_ENTER_MA200_DEVIATION = 0.08
STRONG_BULL_EXIT_MA200_DEVIATION = 0.05
STRONG_BULL_ENTER_VIX = 25.0
STRONG_BULL_EXIT_VIX = 27.0


# ── 策略默认参数 ──────────────────────────────────────────────────────────────

DEFAULT_DRAWDOWN_WINDOW = 252
DEFAULT_PAUSE_THRESHOLD = 37.5
DEFAULT_PAUSE_CONFIRM_DAYS = 2
DEFAULT_RESUME_THRESHOLD = 42.5
DEFAULT_NORMAL_THRESHOLD = 47.5

DEFAULT_ANTI_SMILE_GUARD = True
DEFAULT_ANTI_SMILE_MIN_DRAWDOWN = -0.08
DEFAULT_ANTI_SMILE_TREND_THRESHOLD = 42.0
DEFAULT_ANTI_SMILE_RESUME_TREND = 48.0
DEFAULT_ANTI_SMILE_ACTION = "min"

# 参数优化搜索空间
CONSERVATIVE_OPT_ROLLING_WINDOWS = (150, 250, 504, 756)
CONSERVATIVE_OPT_DRAWDOWN_WINDOWS = (126, 150, 250, 252)
CONSERVATIVE_OPT_SIGNAL_LAGS = (1, 2)
CONSERVATIVE_OPT_PAUSE_THRESHOLDS = (32.5, 35.0, 37.5)
CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS = (2, 3)
OPTIMIZATION_OBJECTIVE_MODES = ("balanced", "stable")
OPT_ROLLING_WINDOW_RANGE = (120, 756)
OPT_DRAWDOWN_WINDOW_RANGE = (60, 378)
OPT_PAUSE_THRESHOLD_RANGE = (30.0, 50.0)


# ── 回测配置 ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class BacktestConfig:
    fund_code: str = "017641"
    start: str | None = None
    end: str | None = None
    fixed_amount: float = 10.0
    min_dynamic_amount: float = 5.0
    max_dynamic_amount: float = 20.0
    rolling_percentile_window: int = 756
    drawdown_window: int = DEFAULT_DRAWDOWN_WINDOW
    signal_lag_days: int = 1
    fee_rate: float = 0.0
    risk_free_rate: float = 0.0
    output_prefix: str = "fund_dca"
    market_csv: str | None = None
    valuation_csv: str | None = None
    breadth_csv: str | None = None
    fund_purchase_csv: str | None = None
    qdii_premium_csv: str | None = None
    fast_daily: bool = False
    daily_purchase_limit: float | None = None
    cash_budget: float | None = None
    primary_strategy: str = "dynamic"
    us_market_data_lag_days: int = DEFAULT_US_MARKET_DATA_LAG_DAYS
    fx_data_lag_days: int = DEFAULT_FX_DATA_LAG_DAYS
    local_data_lag_days: int = DEFAULT_LOCAL_DATA_LAG_DAYS
    macro_data_lag_days: int = DEFAULT_MACRO_DATA_LAG_DAYS
    shiller_data_lag_days: int = DEFAULT_SHILLER_DATA_LAG_DAYS
    fund_nav_signal_lag_days: int = DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS
    alert_lookback_days: int = 60
    alert_max_rows: int = 12
    fund_drawdown_alert: float = -0.08
    sp500_drawdown_alert: float = -0.05
    nasdaq_drawdown_alert: float = -0.07
    pause_threshold: float = DEFAULT_PAUSE_THRESHOLD
    pause_confirm_days: int = DEFAULT_PAUSE_CONFIRM_DAYS
    resume_threshold: float = DEFAULT_RESUME_THRESHOLD
    normal_threshold: float = DEFAULT_NORMAL_THRESHOLD
    anti_smile_guard: bool = DEFAULT_ANTI_SMILE_GUARD
    anti_smile_min_drawdown: float = DEFAULT_ANTI_SMILE_MIN_DRAWDOWN
    anti_smile_trend_threshold: float = DEFAULT_ANTI_SMILE_TREND_THRESHOLD
    anti_smile_resume_trend: float = DEFAULT_ANTI_SMILE_RESUME_TREND
    anti_smile_action: str = DEFAULT_ANTI_SMILE_ACTION
    optimization_objective_mode: str = "balanced"
    # Explicit opt-in for the personal short-holding contract.  ``object``
    # avoids a config-layer import cycle; the strategy validates the value.
    personal_research: bool = False
    personal_research_contract: object | None = None
    research_contract: object | None = None
    fee_schedule: object | None = None


@dataclass(frozen=True)
class StrategySpec:
    name: str
    mode: str
    fixed_amount: float | None = None
    daily_cap: float | None = None


# ── 选基配置 ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ScreenerConfig:
    min_history_years: float = 3.0
    top_n: int = 20
    category_filter: str | None = None
    theme_filter: str | None = None
    risk_free_rate: float = 0.02
    w_sharpe: float = 0.18
    w_calmar: float = 0.10
    w_max_drawdown: float = 0.08
    w_annualized_return: float = 0.10
    w_manager_tenure: float = 0.10
    w_manager_best_return: float = 0.06
    w_return_consistency: float = 0.05
    w_company_reputation: float = 0.05
    w_fund_size: float = 0.08
    w_daily_limit: float = 0.05
    w_concentration: float = 0.05
    w_fee: float = 0.05
    w_age: float = 0.05


# ── 缓存配置 ──────────────────────────────────────────────────────────────────

CACHE_DIR = DATA_DIR / "cache"
CACHE_TTL_HOURS = 4          # 批量接口缓存有效期
CACHE_TTL_NAV_HOURS = 24     # 单只基金净值缓存有效期
API_CALL_DELAY_SEC = 1.5     # 连续 API 调用间隔（秒）


# ── YAML配置加载 ──────────────────────────────────────────────────────────────

YAML_CONFIG_FILE = ROOT / "config" / "strategy_weights.yaml"


def load_yaml_weights(regime: str = "normal") -> dict[str, float]:
    """从YAML加载评分权重，fallback到Python默认值。"""
    try:
        import yaml
    except ImportError:
        # 没有PyYAML，用Python默认值
        defaults = {"normal": NORMAL_SCORE_WEIGHTS, "strong_bull": STRONG_BULL_SCORE_WEIGHTS, "panic": PANIC_SCORE_WEIGHTS}
        return dict(defaults.get(regime, NORMAL_SCORE_WEIGHTS))

    if not YAML_CONFIG_FILE.exists():
        defaults = {"normal": NORMAL_SCORE_WEIGHTS, "strong_bull": STRONG_BULL_SCORE_WEIGHTS, "panic": PANIC_SCORE_WEIGHTS}
        return dict(defaults.get(regime, NORMAL_SCORE_WEIGHTS))

    try:
        with open(YAML_CONFIG_FILE, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        if regime in cfg and isinstance(cfg[regime], dict):
            return dict(cfg[regime])
    except Exception as e:
        log.warning("YAML权重加载失败，使用默认值: %s", e)

    defaults = {"normal": NORMAL_SCORE_WEIGHTS, "strong_bull": STRONG_BULL_SCORE_WEIGHTS, "panic": PANIC_SCORE_WEIGHTS}
    return dict(defaults.get(regime, NORMAL_SCORE_WEIGHTS))


def load_yaml_regime_thresholds() -> dict[str, object]:
    """从YAML加载市场状态阈值，fallback到Python默认值。"""
    defaults = {
        "panic_enter_drawdown": PANIC_ENTER_DRAWDOWN,
        "panic_exit_drawdown": PANIC_EXIT_DRAWDOWN,
        "panic_enter_vix": PANIC_ENTER_VIX,
        "panic_exit_vix": PANIC_EXIT_VIX,
        "strong_bull_enter_vix": STRONG_BULL_ENTER_VIX,
        "strong_bull_exit_vix": STRONG_BULL_EXIT_VIX,
    }
    try:
        import yaml
    except ImportError:
        return defaults

    if not YAML_CONFIG_FILE.exists():
        return defaults

    try:
        with open(YAML_CONFIG_FILE, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        r = cfg.get("regime", {})
        return {
            "panic_enter_drawdown": r.get("panic", {}).get("enter_drawdown", defaults["panic_enter_drawdown"]),
            "panic_exit_drawdown": r.get("panic", {}).get("exit_drawdown", defaults["panic_exit_drawdown"]),
            "panic_enter_vix": r.get("panic", {}).get("enter_vix", defaults["panic_enter_vix"]),
            "panic_exit_vix": r.get("panic", {}).get("exit_vix", defaults["panic_exit_vix"]),
            "strong_bull_enter_vix": r.get("strong_bull", {}).get("enter_vix", defaults["strong_bull_enter_vix"]),
            "strong_bull_exit_vix": r.get("strong_bull", {}).get("exit_vix", defaults["strong_bull_exit_vix"]),
        }
    except Exception as e:
        log.warning("YAML regime阈值加载失败，使用默认值: %s", e)
        return defaults


def load_yaml_policy_config() -> dict[str, float]:
    """从YAML加载政策信号参数。"""
    defaults = {
        "political_weight": 2.0,
        "fake_keyword_penalty": 0.5,
        "report_discount": 0.3,
        "main_force_threshold": 0.6,
    }
    try:
        import yaml
    except ImportError:
        return defaults

    if not YAML_CONFIG_FILE.exists():
        return defaults

    try:
        with open(YAML_CONFIG_FILE, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        p = cfg.get("policy", {})
        return {k: p.get(k, v) for k, v in defaults.items()}
    except Exception as e:
        log.warning("YAML政策配置加载失败，使用默认值: %s", e)
        return defaults
