# 2026-06-27 全量接口接入 + 因子体系扩展

## 背景
本地安装了 akshare/tushare/baostock/ccxt/yfinance/pandas_datareader 共 1424 个函数，
已用 176 个，未用 1006 个。本次接入剩余有价值的接口并调整权重。

## 新增文件

### `tools/macro_factors.py` — 中国宏观因子
- `fetch_china_pe()`: 全A等权PE(TTM) + 10年分位数
- `fetch_china_pmi()`: 制造业/非制造业PMI
- `fetch_china_cpi()`: CPI同比
- `pe_cycle_signal()`: PE分位→周期信号（低估/偏低/中性/偏高/高估）
- CLI: `python tools/macro_factors.py report`

## 修改文件

### `tools/fund_screener.py` — 选基因子 14→16
新增因子：
- `s_profit_prob`: 雪球持有6个月盈利概率（权重 10-11%）
- `s_scale_trend`: 基金规模季度环比变动（权重 5-6%）

新增函数：
- `_fetch_profit_prob(code)`: 逐只拉取盈利概率
- `_merge_profit_prob(df)`: 批量合并（有JSON缓存）
- `_merge_scale_trend(df)`: 批量拉取规模变动

4 宇宙权重均调整为 16 因子，总和 = 1.00。

### `strategies/recommendation.py` — 建议微调 +2 信号
新增：
- A股PE分位 > 80% → 建议金额 ×0.8（高估保守）
- A股PE分位 < 20% → 建议金额 ×1.2（低估积极）
- A股PE分位 20-35% → 标注"估值偏低有利"

### `tools/dashboard.py` — 基金分析卡片
- 新增 `/api/analytics` + `/api/analytics/run` 端点
- 新增基金分析卡片（评级/风险/经理表格）
- 拉取按钮触发 fund_analytics.fetch_all()

## 因子体系总览

### 选基层（16因子）
sharpe / calmar / max_drawdown / annualized_return / manager_tenure /
best_return / return_consistency / company_reputation / fund_size /
daily_limit / concentration / fee / age / **peer_rank** / **profit_prob** / **scale_trend**

### 做T层（16因子）
fund_nav / price_position / trend / kline / flow / risk_appetite /
vix_risk / credit_spread / valuation_rate / real_rate / currency /
growth_relative / market_width / fund_premium / ssf_sentiment / qdii_purity

### 建议层（7信号）
return_trend / score_trend / cost_action / pnl_pct / rank_1m / **pe_pctile** / regime

## 未接入的接口（确认无价值）
- A股个股财务报表（~400个）：不做个股投资
- 期货/期权合约细节（~200个）：只用指数级数据
- 各国宏观（~150个）：与QDII择时相关性低
- 债券/可转债细节（~100个）：不做债券投资
