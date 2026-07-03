"""做T交易框架：日度信号 → 执行 → 风控。

模块：
- position: 持仓状态（Position, Portfolio, Trade）
- signal: 每日信号（DailySignal, generate_signal, calc_buy_amount）
- executor: 执行逻辑（TradingConfig, execute_daily, run_daily_signals）
- engine: 日循环引擎（run_trading, DayResult, print_summary, save_csv）
"""

from core.trading.executor import TradingConfig, execute_daily, run_daily_signals
from core.trading.position import Portfolio, Position, Trade
from core.trading.signal import DailySignal, calc_buy_amount, generate_signal
from core.trading.engine import DayResult, load_fund_nav, run_trading, print_summary, save_csv

__all__ = [
    # position
    "Position",
    "Portfolio",
    "Trade",
    # signal
    "DailySignal",
    "calc_buy_amount",
    "generate_signal",
    # executor
    "TradingConfig",
    "execute_daily",
    "run_daily_signals",
    # engine
    "DayResult",
    "load_fund_nav",
    "run_trading",
    "print_summary",
    "save_csv",
]
