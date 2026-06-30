# 2026-06-27 研报因子管道

## 改动
- 新增 `scripts/fund_report_factor.py`：基金持仓×股票研报→基金层面研报因子
- 修正 `fund_portfolio_hold_em` 列映射（col1=代码, col2=名称）
- 过滤港股/美股，只取A股研报信号
- 研报因子接入 `rolling_factor_test.py`

## 结果
- 持仓：87只基金，435条持仓记录
- A股：91只（排除港股/美股）
- 有研报信号：88只股票
- 有研报因子的基金：44只（覆盖率33%）

## 研报因子
- report_avg_signal: 平均研报信号分
- report_avg_rating: 平均评级分
- report_consensus: 评级共识（覆盖度加权）
- report_eps_revision_pct: EPS修订趋势
- report_cover_brokers: 覆盖券商数
- report_recent_30d: 近30天研报数
- report_composite: 综合研报分

## 对滚动窗口的影响
- QDII LightGBM IC: +0.245→+0.251（微升）
- 政策红利 LightGBM IC: +0.426→+0.433（微升）
- 政策红利 Q5-Q1: +0.127→+0.130（微升）

## 待改进
- 覆盖率需从33%提升到80%+
- 研报因子需按月更新（静态→动态）
- 经理因子待接入
- 红头文件解析待接入
