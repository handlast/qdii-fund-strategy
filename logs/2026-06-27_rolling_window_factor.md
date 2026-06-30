# 2026-06-27 滚动窗口因子测试

## 改动
- 新增 `scripts/rolling_factor_test.py`：月度滚动窗口 + regime one-hot特征
- 新增 `scripts/factor_combine.py`：LightGBM因子组合（已废弃，样本太小）
- 因子总数29个（基础19 + 新增10：omega_ratio, tail_ratio, hit_rate, max_dd_duration, return_autocorr, hurst, rolling_calmar_2y, avg_monthly_ret, positive_month_pct, downside_vol_ratio, gain_loss_ratio）

## 结果

### 滚动窗口 vs 分段法对比

| 指标 | QDII(分段→滚动) | 政策红利(分段→滚动) |
|---|---|---|
| 样本量 | 659→6372 | 217→1518 |
| LightGBM IC | +0.053→+0.245 | -0.069→+0.426 |
| Q5-Q1 spread | +0.005→+0.039 | -0.052→+0.127 |

### Top-5因子
- QDII: regime_bull, mom_1m, mom_12m, mom_weighted, regime_neutral
- 政策红利: mom_12m, mom_1m, rolling_calmar_2y, mom_weighted, regime_bear

### 关键发现
1. regime_bull是QDII最强因子（牛市选基更重要）
2. mom_12m是政策红利最强因子（A股政策基金追趋势）
3. 滚动窗口让LightGBM从过拟合变为可用
4. 动量类因子在两池都是top特征

## 保存
- `results/rolling_factor_results.json`
