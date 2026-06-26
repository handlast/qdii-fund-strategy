# 2026-06-26 社保基金情绪因子

## 新增 `ssf_sentiment_score` — 第 15 个评分因子

从社保基金季度持仓数据中提取市场情绪信号：
- **持仓宽度比** (breadth): 增仓股票数 / (增仓 + 减仓)，>0.5 = 净加仓
- **市值变动率** (value_change): 季度持股市值环比变化

数据源: AKShare `stock_report_fund_hold(symbol='社保持仓')`, 2020Q1 至今，季度频率 forward-fill 到每日。

## 权重分配

| 牛熊市 | ssf_sentiment_score 权重 |
|--------|------------------------|
| normal | 6% |
| strong_bull | 5% |
| panic | 3% |

14 因子 → 15 因子，三套权重均 sum=1.0。

## 改动文件

1. `core/config.py` — 新增 ssf_sentiment_score 到 SCORE_COMPONENTS 和三套权重
2. `core/data_fetcher.py` — 新增 fetch_ssf_holdings() / fetch_ssf_quarterly_series()，集成到 fetch_market_data()
3. `core/scoring.py` — add_market_indicators() 新增社保情绪因子计算
4. `core/db.py` — daily_factors 表新增 ssf_sentiment_score 列 + ALTER TABLE 迁移
5. `strategies/snapshot.py` — FACTOR_COLS 追加 ssf_sentiment_score
6. `strategies/daily_strategy.py` — suggestion_cols 追加 ssf_sentiment_score + score_weight_ssf_sentiment，控制台输出追加社保情绪和社保宽度比

## 验证

- AKShare API 可用，获取 7 个季度数据
- 完整 daily_strategy 运行通过，ssf_sentiment_score=63.37（社保净加仓中）
- CSV/DB/控制台输出均包含新因子
