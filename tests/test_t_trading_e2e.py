"""做T模块端到端测试：验证 generate_t_signal → execute_daily 完整链路。"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.trading import engine as trading_engine
from core.trading.signal import generate_t_signal, DailySignal
from core.trading.executor import TradingConfig, execute_daily
from core.trading.position import Portfolio, Position


def make_position(code="TEST", shares=1000, cost=1.0, nav=1.0):
    """快速构造持仓。"""
    pos = Position(code=code, name=code, shares=shares, cost_basis=cost, current_nav=nav, max_nav=nav)
    return pos


def make_nav_frame(dates, navs):
    return pd.DataFrame({"date": pd.to_datetime(list(dates)), "nav": list(navs)})


def make_fee_schedule(rows):
    return pd.DataFrame(
        rows,
        columns=[
            "fund_code",
            "side",
            "effective_from",
            "effective_to",
            "amount_min",
            "amount_max",
            "holding_days_min",
            "holding_days_max",
            "fee_bps",
            "fixed_fee",
            "source",
        ],
    )


def test_empty_position_buy():
    """空仓 + 评分<35 → 买入。"""
    sig = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=20.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "buy", f"期望 buy, 实际 {sig.action}"
    assert sig.amount == 10.0, f"期望金额 10.0, 实际 {sig.amount}"
    assert "T建仓" in sig.reason
    print("  [PASS] 空仓+评分20 → 买入")


def test_empty_position_hold():
    """空仓 + 评分>=35 → 持有。"""
    sig = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=50.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "hold", f"期望 hold, 实际 {sig.action}"
    assert "T空仓等待" in sig.reason
    print("  [PASS] 空仓+评分50 → 持有")


def test_sell_high_score():
    """有持仓 + 评分>65 → 卖出30%。"""
    pos = make_position(shares=1000, cost=1.0, nav=1.0)
    sig = generate_t_signal(
        position=pos, nav=1.0, nav_change_pct=0.0,
        t_score=70.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "sell", f"期望 sell, 实际 {sig.action}"
    assert sig.sell_pct == 0.30, f"期望卖出比例 0.30, 实际 {sig.sell_pct}"
    assert "T卖" in sig.reason
    print("  [PASS] 有持仓+评分70 → 卖出30%")


def test_stop_loss():
    """有持仓 + 浮亏<=-12% → 止损清仓。"""
    # 成本1.0，当前0.87 → 浮亏-13%
    pos = make_position(shares=1000, cost=1.0, nav=0.87)
    sig = generate_t_signal(
        position=pos, nav=0.87, nav_change_pct=-0.02,
        t_score=50.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "sell", f"期望 sell, 实际 {sig.action}"
    assert sig.sell_pct == 1.0, f"期望清仓 1.0, 实际 {sig.sell_pct}"
    assert "T止损" in sig.reason
    print("  [PASS] 浮亏-13% → 止损清仓")


def test_take_profit():
    """有持仓 + 浮盈>=8% → 止盈卖出50%。"""
    # 成本1.0，当前1.10 → 浮盈+10%
    pos = make_position(shares=1000, cost=1.0, nav=1.10)
    sig = generate_t_signal(
        position=pos, nav=1.10, nav_change_pct=0.01,
        t_score=50.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "sell", f"期望 sell, 实际 {sig.action}"
    assert sig.sell_pct == 0.50, f"期望卖出比例 0.50, 实际 {sig.sell_pct}"
    assert "T止盈" in sig.reason
    print("  [PASS] 浮盈+10% → 止盈卖出50%")


def test_buy_low_score_with_position():
    """有持仓 + 评分<35 → 加仓。"""
    pos = make_position(shares=1000, cost=1.0, nav=1.0)
    sig = generate_t_signal(
        position=pos, nav=1.0, nav_change_pct=-0.01,
        t_score=25.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "buy", f"期望 buy, 实际 {sig.action}"
    assert sig.amount == 10.0, f"期望金额 10.0, 实际 {sig.amount}"
    assert "T买" in sig.reason
    print("  [PASS] 有持仓+评分25 → 加仓10元")


def test_hold_mid_score():
    """有持仓 + 35<=评分<=65 + 无盈亏 → 持有。"""
    pos = make_position(shares=1000, cost=1.0, nav=1.0)
    sig = generate_t_signal(
        position=pos, nav=1.0, nav_change_pct=0.0,
        t_score=50.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "hold", f"期望 hold, 实际 {sig.action}"
    assert "T持有" in sig.reason
    print("  [PASS] 有持仓+评分50 → 持有")


def test_stop_loss_priority_over_take_profit():
    """止损优先于止盈：浮亏-12%即使评分高也应止损。"""
    pos = make_position(shares=1000, cost=1.0, nav=0.87)
    sig = generate_t_signal(
        position=pos, nav=0.87, nav_change_pct=-0.03,
        t_score=80.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert sig.action == "sell" and sig.sell_pct == 1.0, "止损应优先"
    assert "T止损" in sig.reason
    print("  [PASS] 止损优先于高评分卖出")


def test_execute_daily_integration():
    """端到端：generate_t_signal → execute_daily → Portfolio 状态验证。"""
    portfolio = Portfolio(cash=10000.0, initial_cash=10000.0)
    config = TradingConfig(base_buy_amount=10.0, cost_bps=20.0, min_buy_amount=10.0)
    navs = {"TEST": 1.0}

    # 场景1：空仓+低分 → 买入
    sig_buy = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=20.0, date="2026-07-01", code="TEST",
        portfolio_value=10000.0,
    )
    trades = execute_daily(portfolio, [sig_buy], config, navs=navs)
    assert len(trades) == 1, f"期望1笔交易, 实际 {len(trades)}"
    assert trades[0].action == "buy"
    assert "TEST" in portfolio.positions
    pos = portfolio.positions["TEST"]
    assert pos.shares > 0
    print(f"  [PASS] 买入后: 份额={pos.shares:.2f}, 现金={portfolio.cash:.2f}")

    # 场景2：模拟浮盈 → 止盈
    portfolio.update_nav("TEST", 1.10)  # 涨10%
    sig_tp = generate_t_signal(
        position=portfolio.get_position("TEST"), nav=1.10, nav_change_pct=0.01,
        t_score=50.0, date="2026-07-02", code="TEST",
        portfolio_value=portfolio.total_value,
    )
    assert sig_tp.action == "sell" and "止盈" in sig_tp.reason
    trades2 = execute_daily(portfolio, [sig_tp], config, navs={"TEST": 1.10})
    assert len(trades2) == 1
    assert trades2[0].action == "sell"
    print(f"  [PASS] 止盈后: 份额={portfolio.positions['TEST'].shares:.2f}, 现金={portfolio.cash:.2f}")

    # 场景3：模拟浮亏 → 止损
    portfolio.update_nav("TEST", 0.85)  # 从成本跌到0.85
    sig_sl = generate_t_signal(
        position=portfolio.get_position("TEST"), nav=0.85, nav_change_pct=-0.05,
        t_score=50.0, date="2026-07-03", code="TEST",
        portfolio_value=portfolio.total_value,
    )
    assert sig_sl.action == "sell" and sig_sl.sell_pct == 1.0
    trades3 = execute_daily(portfolio, [sig_sl], config, navs={"TEST": 0.85})
    assert len(trades3) == 1
    # 止损后应该清仓
    assert "TEST" not in portfolio.positions or portfolio.positions["TEST"].is_empty
    print(f"  [PASS] 止损后: 清仓完成, 现金={portfolio.cash:.2f}")


def test_min_sell_amount_guard():
    """持仓市值*卖出比例 < min_sell_amount 时不触发高分减仓。"""
    # 极小持仓：10份，净值1.0，市值=10元，30%=3元 < 10元最小卖出
    pos = make_position(shares=10, cost=1.0, nav=1.0)
    sig = generate_t_signal(
        position=pos, nav=1.0, nav_change_pct=0.0,
        t_score=70.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0, min_sell_amount=10.0,
    )
    # 市值10 * 0.3 = 3 < 10 min_sell_amount → 不卖，降级到加仓或持有
    assert sig.action != "sell" or "T卖" not in sig.reason, \
        f"小额不应触发高分减仓, 实际: {sig.action} {sig.reason}"
    print("  [PASS] 小额持仓不触发高分减仓")


def test_t_score_factor_score_mapping_is_internal_sort_key():
    """验证 t_score → factor_score 只用于做T内部买入排序。"""
    # t_score 0 → factor=1.0 (做T低分买入优先，不代表DCA execution_score)
    sig0 = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=0.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert abs(sig0.factor_score - 1.0) < 0.01, f"评分0→factor应≈1.0, 实际{sig0.factor_score}"

    # t_score 100 → factor=0.0 (做T高分卖出/降优先，不代表DCA execution_score)
    sig100 = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=100.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert abs(sig100.factor_score - 0.0) < 0.01, f"评分100→factor应≈0.0, 实际{sig100.factor_score}"

    # t_score 50 → factor=0.5
    sig50 = generate_t_signal(
        position=None, nav=1.0, nav_change_pct=0.0,
        t_score=50.0, date="2026-07-01", code="TEST",
        portfolio_value=100000.0,
    )
    assert abs(sig50.factor_score - 0.5) < 0.01, f"评分50→factor应≈0.5, 实际{sig50.factor_score}"
    print("  [PASS] t_score 内部映射正确 (0→1, 100→0, 50→0.5)")


def test_run_t_trading_executes_signal_on_next_nav_day(monkeypatch):
    """2026-07-01 信号只能在下一 NAV 日 2026-07-02 成交。"""
    nav_df = make_nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.1])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=110.0,
        cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-02": 50.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    assert len(trades) == 1
    assert trades[0].date == "2026-07-02"
    assert results[0].trades == []
    assert results[1].diagnostics["executed_signal_date_by_code"]["TEST"] == "2026-07-01"
    assumptions = results[0].diagnostics["assumptions"]
    assert assumptions["fund_codes"] == ["TEST"]
    assert assumptions["date_range"] == {"start": "2026-07-01", "end": "2026-07-02"}
    assert assumptions["initial_cash"] == 1000.0
    assert assumptions["base_buy_amount"] == 110.0
    assert assumptions["t_buy_score"] == 35.0
    assert assumptions["t_sell_score"] == 65.0
    assert assumptions["sell_pct"] == 0.30
    assert assumptions["stop_loss_pct"] == -0.12
    assert assumptions["take_profit_pct"] == 0.08
    assert assumptions["execution_model"] == "next_available_unit_nav"
    assert assumptions["signal_uses_prior_visible_nav"] is True
    assert assumptions["t_scores_provided"] is True


def test_run_t_trading_uses_execution_date_nav_for_shares(monkeypatch):
    """买入份额按 execution_date NAV=1.1 计算，不按 signal_date NAV=1.0。"""
    nav_df = make_nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.1])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=110.0,
        cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    trade = [trade for day in results for trade in day.trades][0]
    assert trade.nav == 1.1
    assert abs(trade.shares - 100.0) < 1e-12


def test_run_t_trading_fallback_score_excludes_signal_date_nav(monkeypatch):
    """fallback T score 只用 signal_date 之前的 NAV；首日当日 NAV 不会触发同日买入。"""
    prior_dates = pd.date_range(end="2026-06-30", periods=119, freq="D")
    nav_df = pd.DataFrame(
        {
            "date": list(prior_dates) + pd.to_datetime(["2026-07-01", "2026-07-02"]).tolist(),
            "nav": [1.0] * 119 + [2.0, 2.1],
        }
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        t_scores=None,
    )

    assert results[0].factor_scores["TEST"] == 50.0
    assert results[0].trades == []
    assert [trade for day in results for trade in day.trades] == []


def test_run_t_trading_day_result_positions_are_deep_copied(monkeypatch):
    """买入日 positions 快照不应被后续卖出修改。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    final_day = results[-1]
    assert abs(buy_day.positions["TEST"].shares - 100.0) < 1e-12
    assert abs(final_day.positions["TEST"].shares - 70.0) < 1e-12
    assert abs(buy_day.positions["TEST"].lots[0].shares - 100.0) < 1e-12
    assert abs(final_day.positions["TEST"].lots[0].shares - 70.0) < 1e-12


def test_run_t_trading_applies_short_redemption_fee_by_lot(monkeypatch):
    """持有不足7天卖出时，按短赎费率收费。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=50.0,
        short_redemption_days=7,
        short_redemption_cost_bps=150.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    sell = trades[1]
    assert sell.date == "2026-07-04"
    assert abs(sell.shares - 30.0) < 1e-12
    assert abs(sell.cost - 0.45) < 1e-12
    assert abs(sell.amount - 29.55) < 1e-12
    assert results[-1].diagnostics["assumptions"]["short_redemption_enabled"] is True


def test_run_t_trading_uses_regular_redeem_fee_after_short_period(monkeypatch):
    """持有满7天卖出时，只收普通赎回费。"""
    dates = pd.date_range("2026-07-01", "2026-07-09", freq="D")
    nav_df = make_nav_frame(dates, [1.0] * len(dates))
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-09"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=50.0,
        short_redemption_days=7,
        short_redemption_cost_bps=150.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-08": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    sell = trades[1]
    assert sell.date == "2026-07-09"
    assert abs(sell.shares - 30.0) < 1e-12
    assert abs(sell.cost - 0.15) < 1e-12
    assert abs(sell.amount - 29.85) < 1e-12


def test_run_t_trading_business_day_lag_zero_still_immediate(monkeypatch):
    """business_days 分支下 lag=0 仍保持即时确认/结算。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        subscribe_confirm_lag_days=0,
        redeem_settlement_lag_days=0,
        settlement_lag_basis="business_days",
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    sell_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert abs(buy_day.positions["TEST"].shares - 100.0) < 1e-12
    assert buy_day.positions["TEST"].lots[0].buy_date == "2026-07-02"
    assert [trade.action for trade in sell_day.trades] == ["sell"]
    assert abs(sell_day.cash - 930.0) < 1e-12
    assert abs(sell_day.positions["TEST"].shares - 70.0) < 1e-12
    assumptions = buy_day.diagnostics["assumptions"]
    assert assumptions["settlement_lag_basis"] == "business_days"
    assert assumptions["settlement_roll_rule"] == "following"
    assert assumptions["settlement_calendar_enabled"] is True
    assert assumptions["settlement_holidays_count"] == 0


def test_run_t_trading_calendar_day_lag_basis_keeps_weekend_roll_forward(monkeypatch):
    """calendar_days 保持旧语义：周五+2自然日为周日，下一 NAV 日才体现。"""
    nav_df = make_nav_frame(
        ["2026-07-02", "2026-07-03", "2026-07-06"],
        [1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-02", "2026-07-06"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=2,
        settlement_lag_basis="calendar_days",
        t_scores={"TEST": {"2026-07-02": 20.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-03")
    confirm_visible_day = next(day for day in results if day.date == "2026-07-06")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert "TEST" not in buy_day.positions
    assert abs(confirm_visible_day.positions["TEST"].shares - 100.0) < 1e-12
    assert confirm_visible_day.positions["TEST"].lots[0].buy_date == "2026-07-05"
    assert buy_day.diagnostics["assumptions"]["settlement_lag_basis"] == "calendar_days"


def test_run_t_trading_business_day_subscribe_confirmation_skips_weekend(monkeypatch):
    """business_days 申购确认从成交日后计数并跳过周末。"""
    nav_df = make_nav_frame(
        ["2026-07-02", "2026-07-03", "2026-07-06", "2026-07-07"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-02", "2026-07-07"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=2,
        settlement_lag_basis="business_days",
        t_scores={"TEST": {"2026-07-02": 20.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-03")
    monday = next(day for day in results if day.date == "2026-07-06")
    tuesday = next(day for day in results if day.date == "2026-07-07")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert "TEST" not in monday.positions
    assert abs(tuesday.positions["TEST"].shares - 100.0) < 1e-12
    assert tuesday.positions["TEST"].lots[0].buy_date == "2026-07-07"


def test_run_t_trading_business_day_redeem_settlement_skips_weekend(monkeypatch):
    """business_days 赎回结算跳过周末，待结算款计入 total_value 但不进 cash。"""
    nav_df = make_nav_frame(
        ["2026-06-29", "2026-06-30", "2026-07-01", "2026-07-02", "2026-07-03", "2026-07-06", "2026-07-07"],
        [1.0] * 7,
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-06-29", "2026-07-07"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        redeem_settlement_lag_days=2,
        settlement_lag_basis="business_days",
        t_scores={"TEST": {"2026-06-29": 20.0, "2026-07-02": 80.0}},
    )

    sell_day = next(day for day in results if day.date == "2026-07-03")
    monday = next(day for day in results if day.date == "2026-07-06")
    tuesday = next(day for day in results if day.date == "2026-07-07")
    assert [trade.action for trade in sell_day.trades] == ["sell"]
    assert abs(monday.cash - 900.0) < 1e-12
    assert monday.portfolio_value == 1000.0
    assert abs(tuesday.cash - 930.0) < 1e-12
    assert tuesday.portfolio_value == 1000.0


def test_run_t_trading_business_day_holiday_delays_subscribe_confirmation(monkeypatch):
    """business_days 申购确认跳过传入 fixture holidays，且不受 NAV 行存在影响。"""
    nav_df = make_nav_frame(
        ["2026-06-30", "2026-07-01", "2026-07-02", "2026-07-03"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-06-30", "2026-07-03"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=1,
        settlement_lag_basis="business_days",
        settlement_holidays={"2026-07-02"},
        t_scores={"TEST": {"2026-06-30": 20.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-01")
    holiday_nav_day = next(day for day in results if day.date == "2026-07-02")
    confirm_day = next(day for day in results if day.date == "2026-07-03")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert "TEST" not in holiday_nav_day.positions
    assert abs(confirm_day.positions["TEST"].shares - 100.0) < 1e-12
    assert confirm_day.positions["TEST"].lots[0].buy_date == "2026-07-03"
    assumptions = buy_day.diagnostics["assumptions"]
    assert assumptions["settlement_holidays_enabled"] is True
    assert assumptions["settlement_holidays_count"] == 1


def test_run_t_trading_business_day_short_redemption_period_starts_at_delayed_confirmation(monkeypatch):
    """business_days 延迟确认后，短赎持有天数仍从 lot buy_date 开始。"""
    nav_df = make_nav_frame(
        ["2026-06-30", "2026-07-01", "2026-07-02", "2026-07-03", "2026-07-06"],
        [1.0, 1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-06-30", "2026-07-06"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=50.0,
        subscribe_confirm_lag_days=1,
        short_redemption_days=4,
        short_redemption_cost_bps=150.0,
        settlement_lag_basis="business_days",
        settlement_holidays={"2026-07-02"},
        t_scores={"TEST": {"2026-06-30": 20.0, "2026-07-03": 80.0}},
    )

    confirm_day = next(day for day in results if day.date == "2026-07-03")
    trades = [trade for day in results for trade in day.trades]
    sell = trades[1]
    assert confirm_day.positions["TEST"].lots[0].buy_date == "2026-07-03"
    assert sell.date == "2026-07-06"
    assert abs(sell.shares - 30.0) < 1e-12
    assert abs(sell.cost - 0.45) < 1e-12


def test_run_t_trading_buy_shares_visible_only_after_subscribe_confirmation(monkeypatch):
    """申购成交份额只在确认日后进入可见持仓。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03"],
        [1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-03"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=1,
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    confirm_day = next(day for day in results if day.date == "2026-07-03")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert "TEST" not in buy_day.positions
    assert abs(confirm_day.positions["TEST"].shares - 100.0) < 1e-12
    assert confirm_day.positions["TEST"].lots[0].buy_date == "2026-07-03"


def test_run_t_trading_sell_cash_available_only_after_redeem_settlement(monkeypatch):
    """赎回成交现金只在结算日后进入可用现金。"""
    nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-06", freq="D"), [1.0] * 6)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-06"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        subscribe_confirm_lag_days=1,
        redeem_settlement_lag_days=2,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    sell_day = next(day for day in results if day.date == "2026-07-04")
    before_settlement_day = next(day for day in results if day.date == "2026-07-05")
    settlement_day = next(day for day in results if day.date == "2026-07-06")
    assert [trade.action for trade in sell_day.trades] == ["sell"]
    assert abs(sell_day.cash - 900.0) < 1e-12
    assert abs(before_settlement_day.cash - 900.0) < 1e-12
    assert abs(settlement_day.cash - 930.0) < 1e-12
    assert sell_day.portfolio_value == 1000.0
    assert before_settlement_day.portfolio_value == 1000.0
    assert settlement_day.portfolio_value == 1000.0
    assert sell_day.diagnostics["assumptions"]["settlement_lag_basis"] == "calendar_days"


def test_run_t_trading_qdii_subscribe_confirmation_uses_fixture_rule(monkeypatch):
    """QDII fixture rule 可把申购确认日延后，确认前不进入持仓。"""
    nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-04", freq="D"), [1.0] * 4)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["QDII001"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=1,
        fund_rule_calendar=[
            {
                "fund_code": "QDII001",
                "side": "subscribe",
                "trade_date": "2026-07-02",
                "lag_days": 1,
                "lag_basis": "calendar_days",
                "confirm_date": "2026-07-04",
            }
        ],
        t_scores={"QDII001": {"2026-07-01": 20.0, "2026-07-02": 50.0, "2026-07-03": 50.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    before_confirm_day = next(day for day in results if day.date == "2026-07-03")
    confirm_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert buy_day.positions == {}
    assert before_confirm_day.positions == {}
    assert before_confirm_day.portfolio_value == 900.0
    assert abs(confirm_day.positions["QDII001"].shares - 100.0) < 1e-12
    assert confirm_day.positions["QDII001"].lots[0].buy_date == "2026-07-04"
    assumptions = buy_day.diagnostics["assumptions"]
    assert assumptions["qdii_fixture_rule_enabled"] is True
    assert assumptions["fund_rule_calendar_enabled"] is True


def test_run_t_trading_qdii_redeem_settlement_uses_fixture_rule(monkeypatch):
    """QDII fixture rule 可把赎回结算日延后，应收进 total_value 但不进 cash。"""
    nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-08", freq="D"), [1.0] * 8)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["QDII001"],
        ("2026-07-01", "2026-07-08"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        redeem_settlement_lag_days=1,
        fund_rule_calendar=[
            {
                "fund_code": "QDII001",
                "side": "redeem",
                "trade_date": "2026-07-04",
                "lag_days": 1,
                "lag_basis": "calendar_days",
                "settlement_date": "2026-07-08",
            }
        ],
        t_scores={"QDII001": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    sell_day = next(day for day in results if day.date == "2026-07-04")
    before_settlement_day = next(day for day in results if day.date == "2026-07-07")
    settlement_day = next(day for day in results if day.date == "2026-07-08")
    assert [trade.action for trade in sell_day.trades] == ["sell"]
    assert abs(sell_day.cash - 900.0) < 1e-12
    assert sell_day.portfolio_value == 1000.0
    assert abs(before_settlement_day.cash - 900.0) < 1e-12
    assert before_settlement_day.portfolio_value == 1000.0
    assert abs(settlement_day.cash - 930.0) < 1e-12
    assert settlement_day.portfolio_value == 1000.0
    assert sell_day.diagnostics["assumptions"]["qdii_fixture_rule_enabled"] is True


def test_run_t_trading_qdii_lag_zero_still_immediate(monkeypatch):
    """存在 QDII fixture rule 时，lag=0 仍保持即时确认/结算语义。"""
    nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-04", freq="D"), [1.0] * 4)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["QDII001"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        subscribe_confirm_lag_days=0,
        redeem_settlement_lag_days=0,
        fund_rule_calendar=[
            {
                "fund_code": "QDII001",
                "side": "subscribe",
                "trade_date": "2026-07-02",
                "confirm_date": "2026-07-04",
            },
            {
                "fund_code": "QDII001",
                "side": "redeem",
                "trade_date": "2026-07-04",
                "settlement_date": "2026-07-08",
            },
        ],
        t_scores={"QDII001": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    sell_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in buy_day.trades] == ["buy"]
    assert abs(buy_day.positions["QDII001"].shares - 100.0) < 1e-12
    assert buy_day.positions["QDII001"].lots[0].buy_date == "2026-07-02"
    assert [trade.action for trade in sell_day.trades] == ["sell"]
    assert abs(sell_day.cash - 930.0) < 1e-12
    assert abs(sell_day.positions["QDII001"].shares - 70.0) < 1e-12
    assert sell_day.diagnostics["assumptions"]["qdii_fixture_rule_enabled"] is True


def test_run_t_trading_portfolio_value_uses_confirmed_shares_only(monkeypatch):
    """组合市值只使用已确认份额，不包含待确认申购份额。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03"],
        [1.0, 1.0, 2.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-03"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        subscribe_confirm_lag_days=1,
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    buy_day = next(day for day in results if day.date == "2026-07-02")
    confirm_day = next(day for day in results if day.date == "2026-07-03")
    assert buy_day.positions == {}
    assert buy_day.portfolio_value == 900.0
    assert confirm_day.portfolio_value == 1100.0


def test_run_t_trading_short_redemption_holding_period_starts_at_subscribe_confirmation(monkeypatch):
    """短赎持有天数从申购确认日开始计算。"""
    nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-05", freq="D"), [1.0] * 5)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-05"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=50.0,
        subscribe_confirm_lag_days=2,
        redeem_settlement_lag_days=0,
        short_redemption_days=2,
        short_redemption_cost_bps=150.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-04": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    sell = trades[1]
    assert sell.date == "2026-07-05"
    assert abs(sell.shares - 30.0) < 1e-12
    assert abs(sell.cost - 0.45) < 1e-12


def test_run_t_trading_applies_subscribe_fee_schedule_by_amount_tier(monkeypatch):
    """申购按 execution_date + gross amount 命中 [min, max) 金额分档。"""
    nav_df = make_nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.0])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)
    fee_schedule = make_fee_schedule([
        {
            "fund_code": "TEST",
            "side": "subscribe",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "amount_min": 0.0,
            "amount_max": 200.0,
            "fee_bps": 10.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
        {
            "fund_code": "TEST",
            "side": "subscribe",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "amount_min": 200.0,
            "amount_max": None,
            "fee_bps": 30.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
    ])

    small_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=999.0,
        fee_schedule=fee_schedule,
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )
    boundary_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=200.0,
        cost_bps=999.0,
        fee_schedule=fee_schedule,
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    small_buy = [trade for day in small_results for trade in day.trades][0]
    boundary_buy = [trade for day in boundary_results for trade in day.trades][0]
    assert abs(small_buy.cost - 0.10) < 1e-12
    assert abs(small_buy.shares - 99.90) < 1e-12
    assert abs(boundary_buy.cost - 0.60) < 1e-12
    assert abs(boundary_buy.shares - 199.40) < 1e-12
    assert boundary_results[-1].diagnostics["assumptions"]["fee_schedule_enabled"] is True


def test_run_t_trading_applies_redeem_fee_schedule_by_holding_days(monkeypatch):
    """赎回按 execution_date + FIFO lot holding_days 命中持有天数分档。"""
    fee_schedule = make_fee_schedule([
        {
            "fund_code": "TEST",
            "side": "redeem",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "holding_days_min": 0.0,
            "holding_days_max": 7.0,
            "fee_bps": 150.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
        {
            "fund_code": "TEST",
            "side": "redeem",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "holding_days_min": 7.0,
            "holding_days_max": None,
            "fee_bps": 50.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
    ])

    short_nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: short_nav_df)
    short_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=999.0,
        short_redemption_days=7,
        short_redemption_cost_bps=999.0,
        fee_schedule=fee_schedule,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    full_nav_df = make_nav_frame(pd.date_range("2026-07-01", "2026-07-09", freq="D"), [1.0] * 9)
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: full_nav_df)
    full_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-09"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=999.0,
        short_redemption_days=7,
        short_redemption_cost_bps=999.0,
        fee_schedule=fee_schedule,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-08": 80.0}},
    )

    short_sell = [trade for day in short_results for trade in day.trades][1]
    full_sell = [trade for day in full_results for trade in day.trades][1]
    assert short_sell.date == "2026-07-04"
    assert abs(short_sell.shares - 30.0) < 1e-12
    assert abs(short_sell.cost - 0.45) < 1e-12
    assert full_sell.date == "2026-07-09"
    assert abs(full_sell.shares - 30.0) < 1e-12
    assert abs(full_sell.cost - 0.15) < 1e-12


def test_run_t_trading_fee_schedule_no_match_falls_back_to_scalar_fees(monkeypatch):
    """schedule 未匹配时，申购和短赎都回退旧标量手续费。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)
    fee_schedule = make_fee_schedule([
        {
            "fund_code": "OTHER",
            "side": "subscribe",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "amount_min": 0.0,
            "amount_max": None,
            "fee_bps": 1.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
        {
            "fund_code": "OTHER",
            "side": "redeem",
            "effective_from": "2026-07-01",
            "effective_to": None,
            "holding_days_min": 0.0,
            "holding_days_max": None,
            "fee_bps": 1.0,
            "fixed_fee": 0.0,
            "source": "test",
        },
    ])

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=20.0,
        redeem_cost_bps=50.0,
        short_redemption_days=7,
        short_redemption_cost_bps=150.0,
        fee_schedule=fee_schedule,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    buy, sell = [trade for day in results for trade in day.trades]
    assert abs(buy.cost - 0.20) < 1e-12
    assert abs(buy.shares - 99.80) < 1e-12
    assert abs(sell.shares - 29.94) < 1e-12
    assert abs(sell.cost - 0.4491) < 1e-12


def test_run_t_trading_skips_sell_when_redeem_suspended(monkeypatch):
    """暂停赎回日的卖出信号不成交，并记录 skipped reason。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=50.0,
        redeem_suspensions={"TEST": {"2026-07-04"}},
        min_redeem_amount=999.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    skipped_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in trades] == ["buy"]
    assert skipped_day.diagnostics["skipped_trades"][0]["reason"] == "redeem_suspended"
    assert skipped_day.diagnostics["skipped_trades"][0]["code"] == "TEST"
    assert skipped_day.diagnostics["assumptions"]["redeem_constraints_enabled"] is True
    assert abs(skipped_day.positions["TEST"].shares - 100.0) < 1e-12


def test_run_t_trading_skips_buy_when_purchase_suspended(monkeypatch):
    """暂停申购日的买入信号不成交，并记录 purchase_suspended。"""
    nav_df = make_nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.0])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        purchase_suspensions={"TEST": {"2026-07-02"}},
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    skipped_day = next(day for day in results if day.date == "2026-07-02")
    assert trades == []
    assert skipped_day.diagnostics["skipped_trades"][0]["reason"] == "purchase_suspended"
    assert skipped_day.diagnostics["skipped_trades"][0]["action"] == "buy"
    assert skipped_day.diagnostics["assumptions"]["purchase_restrictions_enabled"] is True
    assert skipped_day.positions == {}


def test_run_t_trading_buy_suspensions_alias_skips_buy(monkeypatch):
    """buy_suspensions 作为 purchase_suspensions 的别名生效。"""
    nav_df = make_nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.0])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        buy_suspensions={"TEST": {"2026-07-02"}},
        t_scores={"TEST": {"2026-07-01": 20.0}},
    )

    skipped_day = next(day for day in results if day.date == "2026-07-02")
    assert [trade for day in results for trade in day.trades] == []
    assert skipped_day.diagnostics["skipped_trades"][0]["reason"] == "purchase_suspended"
    assert skipped_day.diagnostics["assumptions"]["purchase_restrictions_enabled"] is True


def test_run_t_trading_purchase_suspension_does_not_block_sell(monkeypatch):
    """暂停申购日只拦买入，不影响卖出成交。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        purchase_suspensions={"TEST": {"2026-07-04"}},
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    sell_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in trades] == ["buy", "sell"]
    assert sell_day.diagnostics["skipped_trades"] == []
    assert abs(trades[1].shares - 30.0) < 1e-12


def test_run_t_trading_skips_sell_below_min_redeem_amount(monkeypatch):
    """低于最低赎回金额时卖出不成交。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        min_redeem_amount=31.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    skipped_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in trades] == ["buy"]
    assert skipped_day.diagnostics["skipped_trades"][0]["reason"] == "below_min_redeem_amount"
    assert skipped_day.diagnostics["assumptions"]["min_redeem_constraints_enabled"] is True
    assert abs(skipped_day.positions["TEST"].shares - 100.0) < 1e-12


def test_run_t_trading_skips_sell_below_min_redeem_shares(monkeypatch):
    """低于最低赎回份额时卖出不成交。"""
    nav_df = make_nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.0, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        min_redeem_shares=31.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    skipped_day = next(day for day in results if day.date == "2026-07-04")
    assert [trade.action for trade in trades] == ["buy"]
    assert skipped_day.diagnostics["skipped_trades"][0]["reason"] == "below_min_redeem_shares"
    assert skipped_day.diagnostics["assumptions"]["min_redeem_constraints_enabled"] is True
    assert abs(skipped_day.positions["TEST"].shares - 100.0) < 1e-12


if __name__ == "__main__":
    tests = [
        test_empty_position_buy,
        test_empty_position_hold,
        test_sell_high_score,
        test_stop_loss,
        test_take_profit,
        test_buy_low_score_with_position,
        test_hold_mid_score,
        test_stop_loss_priority_over_take_profit,
        test_execute_daily_integration,
        test_min_sell_amount_guard,
        test_t_score_factor_score_mapping_is_internal_sort_key,
        test_run_t_trading_executes_signal_on_next_nav_day,
        test_run_t_trading_uses_execution_date_nav_for_shares,
        test_run_t_trading_fallback_score_excludes_signal_date_nav,
        test_run_t_trading_day_result_positions_are_deep_copied,
        test_run_t_trading_applies_short_redemption_fee_by_lot,
        test_run_t_trading_uses_regular_redeem_fee_after_short_period,
        test_run_t_trading_applies_subscribe_fee_schedule_by_amount_tier,
        test_run_t_trading_applies_redeem_fee_schedule_by_holding_days,
        test_run_t_trading_fee_schedule_no_match_falls_back_to_scalar_fees,
        test_run_t_trading_skips_sell_when_redeem_suspended,
        test_run_t_trading_skips_buy_when_purchase_suspended,
        test_run_t_trading_buy_suspensions_alias_skips_buy,
        test_run_t_trading_purchase_suspension_does_not_block_sell,
        test_run_t_trading_skips_sell_below_min_redeem_amount,
        test_run_t_trading_skips_sell_below_min_redeem_shares,
    ]
    passed = 0
    failed = 0
    for t in tests:
        try:
            t()
            passed += 1
        except Exception as e:
            print(f"  [FAIL] {t.__name__}: {e}")
            failed += 1
    print(f"\n结果: {passed} 通过, {failed} 失败, 共 {len(tests)} 个测试")
    sys.exit(1 if failed else 0)
