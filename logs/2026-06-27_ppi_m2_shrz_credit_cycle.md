# 2026-06-27 PPI/M2/社融接入 + 信用周期信号

## 背景
宏观因子只有 PE/PMI/CPI 三个，缺少通胀先行指标（PPI）和流动性指标（M2/社融）。
三个指标组合可生成信用周期信号。

## 新增文件
无

## 修改文件

### `tools/macro_factors.py` — 新增 3 个拉取函数 + 2 个信号函数

新增：
- `fetch_china_ppi()`: PPI 当月同比（ak.macro_china_ppi）
- `fetch_china_m2()`: M2 同比增速（ak.macro_china_money_supply）
- `fetch_china_shrz()`: 社会融资规模增量（ak.macro_china_shrzgm）
- `ppi_cycle_signal(ppi_yoy)`: PPI → 强通胀/温和通胀/中性/通缩压力/通缩
- `credit_cycle_signal(m2_yoy, shrz_total)`: M2+社融 → 宽信用/偏宽/中性/偏紧/紧信用

`fetch_all_macro()` 新增返回字段：
- `china_ppi`, `china_m2`, `china_shrz`, `credit_signal`

### `strategies/recommendation.py` — 新增 2 个微调信号

建议层新增（7→9 信号）：
- 信用周期: 宽信用→建议×1.1，紧信用→建议×0.9
- PPI: 强通胀/通缩→建议×0.9

### `tools/dashboard.py` — 宏观卡片扩展

新增 PPI、M2、社融增量、信用周期 4 个指标展示。

## 当前宏观状态（2026-06-27）
- A股PE分位: 71.7%（偏高）
- 制造业PMI: 50.0
- CPI同比: 1.20%
- PPI同比: 3.9%（温和通胀）
- M2同比: 8.6%
- 社融增量: 20516 亿元
- 信用周期: 偏宽

## 因子体系总览

### 选基层（21因子）
sharpe / calmar / max_drawdown / annualized_return / manager_tenure /
best_return / return_consistency / company_reputation / fund_size /
daily_limit / concentration / fee / age / peer_rank / profit_prob / scale_trend /
**volatility** / **risk_reward** / **momentum_1m** / **momentum_3m** / **rank_1m**

### 建议层（9信号）
return_trend / score_trend / cost_action / pnl_pct / rank_1m / pe_pctile / regime /
**credit_cycle** / **ppi_cycle**
