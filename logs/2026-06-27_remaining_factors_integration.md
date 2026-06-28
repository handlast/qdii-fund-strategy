# 2026-06-27 剩余有利因子接入：共振评分+经理规模+新闻情绪

## 背景
DB 中有 3 个已算好/已存好但未进入任何因子的数据，本次全部接入。

## 新增因子

### 1. resonance_score → 做T执行评分层（17因子）
- 来源：daily_factors 表（XLY+SSF 持仓重叠共振）
- 权重：normal 4%, strong_bull 2%, panic 6%
- panic 权重最高：集中持仓在恐慌期是更大风险
- 改动：`core/config.py` SCORE_COMPONENTS + 3 个权重表
- 改动：`strategies/daily_strategy.py` prepare_scored_for_config 从 DB 加载

### 2. manager_total_aum → 选基评分层（22因子）
- 来源：fund_managers 表（经理管理全部基金的总规模）
- 含义：明星经理（>50亿）vs 小规模新手
- 权重：4 宇宙均 2%
- 改动：`tools/fund_screener.py` 新增 _merge_manager_aum()

### 3. 新闻情绪 → 建议微调层（10信号）
- 来源：news_items 表（近7天 sentiment_score 均值）
- 逻辑：偏空(<-0.15)→建议×0.9，偏多(>0.15)→建议×1.05
- 改动：`strategies/recommendation.py` 新增情绪微调

## 当前因子体系总览

### 做T执行评分层（17因子，3 regime）
fund_nav / price_position / trend / kline / flow / risk_appetite /
vix_risk / credit_spread / valuation_rate / real_rate / currency /
growth_relative / market_width / fund_premium / ssf_sentiment /
qdii_purity / **resonance**

### 选基评分层（22因子，4宇宙）
sharpe / calmar / max_drawdown / annualized_return / manager_tenure /
best_return / return_consistency / company_reputation / fund_size /
daily_limit / concentration / fee / age / peer_rank / profit_prob /
scale_trend / volatility / risk_reward / momentum_1m / momentum_3m /
rank_1m / **manager_aum**

### 建议微调层（10信号）
return_trend / score_trend / cost_action / pnl_pct / rank_1m /
pe_pctile / regime / credit_cycle / ppi_cycle / **news_sentiment**
