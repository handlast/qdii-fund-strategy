# 2026-06-27 基金分析数据管道

## 改动
`tools/fund_analytics.py` 已有完整实现，本次修复 2 个 bug + 增强 CLI。

### Bug 修复
1. `fetch_risk` 的 metrics dict 缺少 `return_*` 和 `rank_*` 初始值，导致 `insert_fund_risk_metrics` 报 KeyError
2. CLI `risk` 命令只支持单只代码

### CLI 增强
- `risk all` 拉取持仓全部基金
- `risk 012922 021842` 支持多只

## 接口映射

| AKShare 接口 | 列名 | 映射到 DB 字段 |
|---|---|---|
| `fund_rating_all` | 代码/简称/基金经理/基金公司/5星评级家数/上海证券/招商证券/济安金信/晨星评级 | fund_ratings |
| `fund_individual_analysis_xq` | 周期/较同类风险收益比/年化波动率/年化夏普比率/最大回撤 | fund_risk_metrics (sharpe/drawdown/volatility/risk_reward) |
| `fund_individual_achievement_xq` | 业绩类型/周期/本产品区间收益/周期收益同类排名 | fund_risk_metrics (return_*/rank_*) |
| `fund_manager_em` | 姓名/所属公司/现任基金代码/累计从业时间/现任基金资产总规模/现任基金最佳回报 | fund_managers |

## 验证结果
```
评级: 1 条 (012922 晨星5星, 021842 不在评级库)
风险: 2 条 (012922: sharpe=6.81, 回撤=8.85%, 年收益=233%; 021842: 年收益=121%)
经理: 3 条 (郑希/狄星华/徐成)
```

## 已知限制
- 021842 的雪球分析接口无数据（新基金），只有业绩数据
- `fund_scale_change_em` 是行业聚合数据，非单只基金，已排除
