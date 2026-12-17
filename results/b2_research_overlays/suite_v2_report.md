# B2 Phase-2 研究叠加层统一对比

- `research_only=true`，`gate_unlock=false`。
- 不修改现有 Gate、B2 v1.1 默认权重或生产权限。
- 价格：后复权交易所收盘价，仅为研究收益序列，不能作为真实股数依据。
- 样本外：2024-01-02 至 2026-11-27，单边费率 0.05%。
- T 日冻结目标，下一交易日执行；RTL 使用月内第 1/5/10/15/20 个交易日。

## 样本外统一对比

| 模块 | OOS CAGR | OOS Sharpe | OOS MaxDD | OOS CVaR 95% | 年换手 | RTL 离散度 bps | 自动结论 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 静态 B2 60/40 | 7.44% | 0.837 | -8.55% | -1.28% | 50.67% | 121.011 | 基线 |
| B1 股债相关性三态防御 (`stock_bond_regime`) | 7.44% | 0.837 | -8.55% | -1.28% | 50.67% | 121.011 | REJECTED：no_material_OOS_sharpe_calmar_or_cvar_improvement |
| B2 ERP 风险溢价走廊 (`risk_premium_allocation`) | 7.44% | 0.837 | -8.55% | -1.28% | 50.67% | 121.011 | REJECTED：not_evaluated_with_unified_return_engine; degraded_or_partial_research_inputs |
| B3 RTL 成本感知分批 (`rtl_cost_aware_tranched_rebalance`) | 7.27% | 0.815 | -8.77% | -1.29% | 49.54% | 113.601 | REJECTED：no_material_OOS_sharpe_calmar_or_cvar_improvement |
| B4 波动率目标防御 (`vol_target_overlay`) | 7.94% | 0.922 | -8.55% | -1.21% | 70.81% | 139.429 | REJECTED：RTL_cagr_spread_worsened_beyond_tolerance |
| P2-1 条件风险平价 / 控风险 TAA (`regime_risk_parity`) | 7.59% | 0.824 | -8.87% | -1.33% | 50.84% | 125.972 | REJECTED：no_material_OOS_sharpe_calmar_or_cvar_improvement; RTL_cagr_spread_worsened_beyond_tolerance |
| P2-2 ETF 拥挤度追高阀 (`etf_crowding_guard`) | 7.44% | 0.837 | -8.55% | -1.28% | 51.31% | 120.740 | REJECTED：not_evaluated_with_unified_return_engine; degraded_or_partial_research_inputs |
| P2-3 跨境 QDII 汇率三因子 (`fx_qdii_tilt`) | N/A | N/A | N/A | N/A | N/A | N/A | REJECTED：not_evaluated_with_unified_return_engine |
| P2-4 左尾 CVaR 最小化 (`cvar_tail_allocation`) | 6.98% | 1.032 | -5.38% | -0.93% | 53.29% | 70.052 | KEEP_CANDIDATE：通过 |

## 自动淘汰口径

- Sharpe 改善至少 0.050，或 Calmar 改善至少 0.020，或 CVaR 95% 左尾损失下降至少 0.10%；且 RTL 离散度恶化不超过 1.0 bps。
- 这是预先设定的经济显著性门槛，不是统计 p 值检验。
- 缺失/部分输入导致的降级项不得标为 `KEEP_CANDIDATE`。

## 数据缺口与边界

- 市场状态：`loaded`。
- 估值数据：`evaluated_static_fallback`；原因：`missing_local_valuation_cache`。
- 汇率/利差数据：`skipped`；原因：`missing_local_combined_fx_and_10y_rate_cache`。
- ERP、汇率利差或 QDII 价格不可得时，不把同权重回退或未执行模块解释为有效收益证据。
- HFQ 价格、固定当前产品池和理想化收盘成交仍是研究限制；本报告不构成生产准入或实盘指令。
