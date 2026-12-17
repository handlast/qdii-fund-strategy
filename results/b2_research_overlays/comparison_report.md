# B2 多资产研究叠加层离线对比

- `research_only=true`，`gate_unlock=false`。
- 不修改现有 Gate 状态，也不修改 B2 v1.1 生产默认权重。
- 数据：data/research/etf_broad_hfq_2019_2026/close.csv（后复权研究收益序列，不可作为实盘股数依据）。
- 区间：2019-01-18 至 2026-11-27；统一单边费率 0.05%。
- 月度目标只传给回测执行日前一交易日，采用 T 决策、下一交易日执行。

## 样本内 2019–2023

| 策略 | CAGR | Sharpe | MaxDD | CVaR 95% | 年换手 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 静态 B2 60/40 | 6.20% | 0.686 | -12.39% | -1.42% | 35.10% |
| B1 股债相关性三态防御 | 6.12% | 0.677 | -12.39% | -1.43% | 40.58% |
| B4 波动率目标防御 | 5.97% | 0.698 | -11.45% | -1.33% | 61.31% |

### 静态 B2 的调仓时点运气（RTL）

月内偏移：[1, 5, 10, 15, 20]；`cagr_spread_bps=14.09`，`sharpe_std=0.0059`，`max_dd_worst=-12.43%`，`avg_annual_turnover=33.95%`。

### 单日调仓 vs 2-tranche 分批

| 单日 RTL bps | 分批 RTL bps | RTL 降幅 bps | 额外成本 bps | 净收益 bps | 结论 |
| ---: | ---: | ---: | ---: | ---: | --- |
| 14.09 | 11.37 | 2.72 | 0.03 | 2.70 | USE_TRANCHED |

## 样本外 2024–2026

| 策略 | CAGR | Sharpe | MaxDD | CVaR 95% | 年换手 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 静态 B2 60/40 | 7.44% | 0.837 | -8.55% | -1.28% | 50.67% |
| B1 股债相关性三态防御 | 7.44% | 0.837 | -8.55% | -1.28% | 50.67% |
| B4 波动率目标防御 | 7.94% | 0.922 | -8.55% | -1.21% | 70.81% |

### 静态 B2 的调仓时点运气（RTL）

月内偏移：[1, 5, 10, 15, 20]；`cagr_spread_bps=121.01`，`sharpe_std=0.0547`，`max_dd_worst=-9.15%`，`avg_annual_turnover=48.82%`。

### 单日调仓 vs 2-tranche 分批

| 单日 RTL bps | 分批 RTL bps | RTL 降幅 bps | 额外成本 bps | 净收益 bps | 结论 |
| ---: | ---: | ---: | ---: | ---: | --- |
| 121.01 | 113.60 | 7.41 | 0.00 | 7.41 | USE_TRANCHED |

## 范围说明

not_evaluated: local ETF price cache has no earnings-yield, dividend-yield, or bond-yield panel; missing-data behavior is covered by unit tests
