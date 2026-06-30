# 五源因子 × 五库IC测试 (2026-06-30)

## 背景

因子库有~50个因子分属5个来源（policy/heat/momentum/market/nav），之前IC逻辑散落在5个脚本中。新建 `scripts/ic_all_sources.py` 统一入口，用7个库分别算IC对比差异。

## 脚本

`scripts/ic_all_sources.py` — 五源因子 × 五库IC统一测试

### 7个IC库

| 库名 | IC方法 | 特点 |
|------|--------|------|
| scipy_spearman | Spearman rank | 标准IC，非参数 |
| scipy_kendall | Kendall tau | 比Spearman保守 |
| scipy_pearson | Pearson | 线性关系 |
| statsmodels_ols | OLS标准化斜率 | 等价Pearson |
| sklearn_mi | 互信息 | 非线性关系检测 |
| vectorbt_rank | pandas rank corr | 等价Spearman |
| alphalens | 面板IC | 标准因子分析库 |

### 结果摘要（500基金, 12月截面, forward=20d）

**来源汇总：**

| 来源 | 因子数 | 均IC | 中位IC |
|------|--------|------|--------|
| policy | 4 | +0.3363 | +0.3363 |
| market | 11 | +0.2584 | +0.3424 |
| nav | 37 | +0.0375 | +0.0389 |
| momentum | 5 | +0.0373 | +0.0546 |
| heat | 7 | -0.2402 | -0.2143 |

**Top 10 因子（Spearman IC）：**

1. market.high_turnover_count: IC=+0.8571 (N=7, 样本少)
2. market.volume_chg: IC=+0.5714
3. market.momentum_20d: IC=+0.5357
4. market.limit_up_count: IC=+0.5357
5. market.volatility_20d: IC=+0.3571
6. policy.policy_total_score: IC=+0.3563
7. policy.policy_composite_score: IC=+0.3563
8. momentum.rating_downgrades: IC=+0.3424
9. market.limit_down_count: IC=+0.3424
10. policy.policy_real_count: IC=+0.3162

**库间一致性最高的因子（σ最小, |IC|>0.02）：**
- max_streak: IC=-0.0205, σ=0.0095
- max_dd_duration: IC=+0.0282, σ=0.0107
- nav_tail_adj_return: IC=+0.0306, σ=0.0126

**库间差异最大的因子（一致性最差）：**
- market.high_turnover_count: spread=0.8571 (sklearn_mi显著低于其他)
- heat.eps_mean: spread=0.6786 (Spearman=-0.6786, Pearson=-0.5357)
- heat.report_count: spread=0.6280 (Spearman和Pearson方向相反)

## 关键发现

1. **scipy_spearman ≡ vectorbt_rank** — 完全一致，vectorbt底层用pandas rank
2. **scipy_pearson ≡ statsmodels_ols** — OLS标准化后等价Pearson
3. **sklearn_mi是异类** — 互信息是非线性度量，值域不同，方向可能反
4. **alphalens返回全0** — 面板函数格式有问题，待修
5. **市场级因子IC很高但N很小** — 只有7个月截面，需要更多数据验证
6. **heat因子IC为负** — eps_mean/report_count与未来收益负相关

## 待办

- [ ] 修复alphalens面板IC函数
- [ ] 增加月截面数到36+以提高统计显著性
- [ ] 市场级因子改用滚动窗口IC（样本太少）
