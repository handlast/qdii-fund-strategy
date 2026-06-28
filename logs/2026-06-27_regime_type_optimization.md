# 2026-06-27 回测引擎 v3.1：Regime + 分类型优化

## 新增功能

### 1. 宏观 Regime 分析
- 拉取 FRED VIX + DGS10 数据
- 每个评估窗口按宏观环境分类：紧缩/宽松/常态
- 各 Regime 独立权重优化

### 2. 分类型优化
- 按基金类型（债券/主动/被动/主题）拆分窗口
- 每种类型独立权重搜索

## 结果

### 模型有效性
- IC = 0.0446，超过随机基线 3.2σ（p<0.001）

### Regime 差异
| Regime | IC | 最优因子 |
|--------|-----|---------|
| 常态震荡 | 0.24 | volatility 57% + return_consistency 13% |
| 宽松进攻 | 0.19 | max_drawdown 59% + calmar 19% |
| 紧缩防御 | 无数据 | VIX/DGS10 未达阈值 |

**关键发现**：常态靠波动率，宽松靠回撤控制。两种 regime 因子完全不同。

### 分类型差异
| 类型 | IC | 最优因子 |
|------|-----|---------|
| 主题/行业 | 0.14 | annualized_return 33% + return_consistency 31% |
| 主动管理 | 0.11 | return_consistency 34% + momentum_3m 22% |
| 债券QDII | 0.10 | return_consistency 60% + calmar 17% |
| 被动跟踪 | 0.09 | calmar 45% + momentum_1m 35% |

**关键发现**：
- 债券/主动靠 return_consistency（收益一致性）
- 被动靠 calmar + momentum（收益动量）
- 主题靠 annualized_return + return_consistency（高收益+稳定）

### 各类型最优权重

**债券QDII**：return_consistency 60% + calmar 17% + volatility 14%
**主动管理**：return_consistency 34% + momentum_3m 22% + annualized_return 20%
**被动跟踪**：calmar 45% + momentum_1m 35% + return_consistency 9%
**主题/行业**：annualized_return 33% + return_consistency 31% + momentum_1m 11%

## 实战建议
1. 债券型：用 return_consistency 做主因子，高一致性 = 好基金
2. 被动型：用 calmar + momentum，跟踪误差小+近期动量强
3. 主动型：return_consistency + momentum_3m，稳定+中期趋势
4. 主题型：annualized_return + return_consistency，高收益+稳定
5. 宏观 regime 变化时切换权重：常态→volatility 导向，宽松→max_drawdown 导向
