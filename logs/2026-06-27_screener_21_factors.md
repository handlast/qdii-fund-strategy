# 2026-06-27 选基因子 16→21：风险质量+短期动量

## 背景
fund_risk_metrics 表存了 16 个字段，选基只用了 rank_1y（1个）。
剩余 15 个中，5 个有明确选基价值，直接接入，零额外 API 调用。

## 新增 5 因子

| 因子 | 来源 | 含义 | 权重范围 |
|------|------|------|----------|
| w_volatility | volatility_1y | 年化波动率，越低越好（偏债型关键） | 4-5% |
| w_risk_reward | risk_reward_peer_1y | 风险收益比同类排名百分位 | 3% |
| w_momentum_1m | return_1m | 近1月收益动量 | 2-3% |
| w_momentum_3m | return_3m | 近3月收益动量 | 2-3% |
| w_rank_1m | rank_1m | 近1月排名百分位 | 3-4% |

## 改动文件

### `tools/fund_screener.py`
- 新增 `_merge_risk_quality()`: 从 risk_metrics 表合并 5 个字段，零 API 调用
- `build_scores()` 新增 s_volatility/s_risk_reward/s_momentum_1m/s_momentum_3m/s_rank_1m
- `total_score` 公式从 16 项 → 21 项
- `UNIVERSE_WEIGHTS` 4 宇宙均调整为 21 因子

## 权重分配（4 宇宙 × 21 因子 = 1.00）

### 偏股型
```
sharpe=15%  calmar=8%   max_dd=12%  ann_ret=8%
tenure=5%   best_ret=2% consistency=2%  company=2%
size=2%     limit=2%    concentration=1%  fee=1%  age=1%
peer_rank=10%  profit_prob=8%  scale_trend=4%
volatility=4%  risk_reward=3%  momentum_1m=3%  momentum_3m=3%  rank_1m=4%
```

### 偏债型（波动率权重最高 5%，回撤最高 18%）
```
sharpe=9%   calmar=6%   max_dd=18%  ann_ret=3%
tenure=5%   best_ret=2% consistency=2%  company=2%
size=6%     limit=3%    concentration=2%  fee=3%  age=2%
peer_rank=8%  profit_prob=8%  scale_trend=4%
volatility=5%  risk_reward=3%  momentum_1m=2%  momentum_3m=3%  rank_1m=4%
```

### 混合型
```
sharpe=9%   calmar=6%   max_dd=9%   ann_ret=6%
tenure=9%   best_ret=3% consistency=2%  company=3%
size=5%     limit=2%    concentration=2%  fee=2%  age=2%
peer_rank=11%  profit_prob=9%  scale_trend=5%
volatility=4%  risk_reward=3%  momentum_1m=3%  momentum_3m=2%  rank_1m=3%
```

### 均衡型
```
sharpe=8%   calmar=5%   max_dd=9%   ann_ret=6%
tenure=7%   best_ret=2% consistency=2%  company=3%
size=5%     limit=3%    concentration=5%  fee=4%  age=4%
peer_rank=10%  profit_prob=8%  scale_trend=4%
volatility=4%  risk_reward=3%  momentum_1m=3%  momentum_3m=2%  rank_1m=3%
```

## 未接入的 risk_metrics 字段（确认无独立价值）
- sharpe_1y/3y: screener 已从 NAV 原始计算，更准
- max_drawdown_1y/3y: 同上
- return_6m/1y/ytd: 已有 return_1y（从排名表）和 annualized_return（从 NAV）
- rank_1y: 已有 peer_rank_pct
