# 2026-06-27 月度研报因子回溯

## 改动
- `fund_report_factor.py`：新增 `fetch_and_save_raw_reports()` 保存原始研报到 `data/reports/raw/*.csv`
- `monthly_report_factor.py`（新增）：按月切片原始研报→逐月重算stock signal→逐月重算fund factor
- `rolling_factor_test.py`：接入月度研报因子（优先月度快照，fallback静态）
- `docs/data_dictionary.md`：新增第十三章"研报因子体系"，覆盖6个数据文件的字段、计算方式、来源

## 数据
- 原始研报：102只股票，时间范围2017-01-16 ~ 2026-06-26（API每只返回最新100条）
- 月度因子：4319行，66只基金，77个月（2020-01 ~ 2026-05）
- 覆盖率：66/135只基金（49%）

## 结果对比

| 指标 | 静态研报 | 月度动态研报 |
|---|---|---|
| 政策红利 LightGBM IC | +0.433 | +0.477 |
| 政策红利 Q5-Q1 | +0.130 | +0.151 |
| QDII LightGBM IC | +0.251 | +0.250 |

## 研报因子重要性（月度动态）
- report_recent_30d: 4.5%（政策红利LightGBM top-4特征）
- report_avg_signal: 4.0%
- report_eps_revision_pct: 3.6%

## 关键发现
1. 月度动态研报因子比静态快照IC提升10%（+0.433→+0.477）
2. 研报因子首次进入LightGBM top-10特征（之前静态快照排名靠后）
3. QDII无变化（QDII持仓以美股/港股为主，A股研报覆盖低）

## 待改进
- 覆盖率49%→目标80%+（需拉更多基金的持仓）
- 持仓季度滞后误差（季报只披露Top-10，实际持仓可能变动）
- 研报API每只只返回100条，更早的研报无法获取
