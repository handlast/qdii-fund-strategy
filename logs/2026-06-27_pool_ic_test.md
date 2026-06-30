# 2026-06-27 两池分组因子IC测试

## 改动
- 新增 `scripts/pool_ic_test.py`：两池（QDII/政策红利）独立IC测试
- 池子映射：bond/passive/active/other → qdii，policy_other/policy_消费 → policy
- QDII池用标普500做regime，政策红利池用沪深300做regime
- regime方法：MA200 + 3月动量组合（>3%牛, <-3%熊）
- 新增9个因子：mom_weighted, vol_adj_mom, pain_index, recovery_speed, dd_frequency, ulcer_index, max_streak, consistency, skewness

## 结果

### QDII池 Top-5
| 因子 | IC | ICIR | 正IC率 |
|---|---|---|---|
| recovery_speed | +0.1176 | 0.33 | 67% |
| mom_3m | -0.0881 | -0.22 | 44% |
| dd_frequency | -0.0851 | -0.28 | 33% |
| volatility | -0.0797 | -0.20 | 44% |
| vol_adj_mom | -0.0752 | -0.29 | 44% |

### 政策红利池 Top-5
| 因子 | IC | ICIR | 正IC率 |
|---|---|---|---|
| volatility | -0.1711 | -0.48 | 33% |
| skewness | +0.1169 | 0.73 | 78% |
| consistency | +0.1168 | 0.58 | 89% |
| dd_frequency | -0.0713 | -0.29 | 44% |
| sortino | +0.0643 | 0.24 | 56% |

## 发现
- recovery_speed（新因子）在QDII池IC最高
- 政策红利池skewness和consistency的ICIR很稳（0.73和0.58）
- 政策红利池无bear段数据，需检查regime阈值
- 总共9段样本偏少

## 保存
- `results/pool_ic_results.json`
- 本地Python库清单已存入memory
