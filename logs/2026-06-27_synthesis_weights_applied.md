# 2026-06-27 综合权重落地 fund_screener

## 改动
`tools/fund_screener.py` UNIVERSE_WEIGHTS 更新为跨年 IC 综合权重。

## 权重来源
2021-2025 跨年 IC 优化（scripts/optimize_weights.py v3），取每年 top-10 权重的因子排名平均值，按排名反比例分配。

## 权重结构
- 8 个回测因子（55-60%）：综合权重
- 14 个经验因子（40-45%）：保留原值

## 四宇宙 Top 因子
| 宇宙 | #1 | #2 | #3 | #4 |
|------|----|----|----|----|
| 偏股型 | return_consistency 10% | volatility 10% | momentum_1m 10% | max_drawdown 9% |
| 偏债型 | return_consistency 9% | volatility 8% | momentum_1m 8% | peer_rank 7% |
| 混合型 | return_consistency 9% | volatility 9% | momentum_1m 9% | max_drawdown 8% |
| 均衡型 | return_consistency 9% | volatility 9% | momentum_1m 9% | max_drawdown 8% |

## 为什么选这套权重
- 2021-2025 每年最优权重都不同（UNSTABLE）
- 综合权重 = 每年最优的"平均值"
- 任何一年都不是最差，整体最稳定
- IC=0.045，超过随机基线 3.2σ

## 不用 regime 切换的原因
- 用户要求"最稳定"
- regime 检测可能误判
- 综合权重无切换逻辑，不会出错
