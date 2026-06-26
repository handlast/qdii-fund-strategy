# 2026-06-26 snapshot 子命令 + 每日因子记录

## 改动概述

新增 `snapshot` 子命令，打通 daily_strategy → DB 的闭环。
同时新增 `daily_factors` 表，记录每天的14因子评分和关键市场指标。

## 修改文件

- **修改** `core/db.py` — 新增 `daily_factors` 表 + `record_daily_factors()` / `load_daily_factors()`
- **修改** `strategies/position_tracker.py` — 新增 `snapshot_from_csv()` + `snapshot` CLI 子命令

## 功能

```bash
# 全量更新（自动扫描 results/ 下最新 suggestion CSV）
python strategies/position_tracker.py snapshot

# 单基金更新
python strategies/position_tracker.py snapshot --fund 012922
```

## 设计要点

### 快照更新
- 优先读 `*_daily_suggestion.csv`（含全部因子），回退到 `*_today_buy_amount.csv`
- 每只基金只取最新修改的 CSV（避免旧前缀文件重复）
- 只更新 NAV、execution_score、market_value
- 保留已有快照的 total_shares 和 total_cost（不动持仓）
- market_value = total_shares × nav（用已有份额重算）

### 每日因子记录（daily_factors 表）
- 14因子评分：fund_nav, price_position, trend, kline, flow, risk_appetite, vix_risk, credit_spread, valuation_rate, real_rate, currency, growth_relative, market_width, fund_premium
- 市场状态：score_regime（normal/strong_bull/panic）— 先判断牛熊市再记录
- 关键指标：usdcny, vix_close, hy_credit_spread, sp500_close, dxy_close, us10y_real_yield
- QDII 特有因子已包含：currency_score（汇率）、fund_premium_score（QDII溢价）、real_rate_score（实际利率）

### 牛熊市判断逻辑
- `classify_score_regime()` 基于回撤、MA200偏离、VIX、信用利差的滞回状态机
- 三种状态：normal（震荡）、strong_bull（强趋势牛市）、panic（恐慌/深回撤）
- 不同状态使用不同因子权重（见 config.py SCORE_WEIGHT_REGIMES）
