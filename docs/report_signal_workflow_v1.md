# 行业研报信号工作流 V1

状态：**已退役（2026-12-02）**。本文件保留为历史研究记录，不再用于新的
Laya 推理或研究信号。当前流程只使用确定性规则和人工核验原文。

## 输入边界

1. 政策必须来自当日可获得的原文，先按工作流一输出严格 JSON。
2. 行业使用 AKShare 申万一级或二级名称与代码，程序会实时核对代码、名称和上级行业。
3. 研报只使用标题、首页正文前 600 字和政策验证点；遇到“风险提示”“投资风险”
   “免责声明”等标记立即截断，不把尾部风险章节传给 Laya。
4. 研报 PDF 按 `report_id + source_url` 缓存在
   `data/reports/pdf_text_cache/`，重复报告不再下载。
5. 所有日期窗口只读取 `as_of` 当日及以前的数据；未来研报和基金记录会被排除。

## 历史 Laya 字段

当时 Laya 只回答以下四个结构化问题，不预测 `is_hype`：

- `evidence_score`
- `trend_direction`
- `hit_policy_signal`
- `risk_alert`

`evidence_raw_score` 保留 1-5 连续期望分并四舍五入到 3 位小数；
`evidence_score` 是它的整数化结果。不生成自由文本摘要，汇报时以研报标题作为简述。

## 过热规则

过热预警只使用量化行情：

- 近 5 个交易日研报总数不低于此前 60 个交易日均值的 2 倍；
- 且 ETF 近 10 个交易日累计涨幅不低于 15%，或近 5 日平均换手率不低于
  近 1 年的 90% 分位。

## 参数

V1 基准参数位于：

`config/report_signal_policy_v1.json`

修改参数不会改变 Gate、实盘或生产权限。`research_only=true` 和
`trade_execution=false` 是加载配置时的硬约束。

## 执行入口

```powershell
python scripts/report_signal_daily.py `
  --as-of 2026-11-27 `
  --sw-level l2 `
  --sw-code 801737 `
  --sw-name 电池 `
  --sw-parent 电力设备 `
  --report-industry 电池 `
  --etf-code 159755 `
  --policy path\to\policy_parse.json `
  --policy-published-at 2026-09-01 `
  --fund-state path\to\fund_state.json
```

历史入口曾会：

1. 从 `data/reports/industry_raw_json/` 读取当前 5 个交易日及此前 60 个交易日；
2. 对当前窗口研报提取并缓存 PDF 首页文本；
3. 调用本地 Laya 的四项固定问题并保留连续期望分；该步骤现已停用；
4. 通过 AKShare 拉取 ETF 日线并计算 10 日累计涨幅与换手率历史分位；
5. 生成信号状态和 Markdown 报告，不执行任何交易。

输出默认写入：

`reports/report_signals/`

## 基金风控输入

基金持仓、净值偏离和当前持仓盈亏由上游本地工具计算后传入
`--fund-state`。这些字段是可开启或维持定投前的必填风控证据；任一项缺失时，
状态降级为 `insufficient_data`，不会把“未评估”当作“无风险”。支持字段：

```json
{
  "top_holdings": [
    {"code": "600000", "name": "示例公司"}
  ],
  "holding_reports": [
    {
      "report_id": "holding-report-1",
      "holding_code": "600000",
      "date": "2026-11-27",
      "risk_alert": true
    }
  ],
  "nav_comparison": [
    {
      "date": "2026-11-27",
      "actual_return_pct": 0.2,
      "estimated_return_pct": 0.1
    }
  ],
  "position_return_pct": -5.0
}
```

净值偏离只在同日实际收益与重仓股估算收益都可得时计算。缺失数据不会被填零。
`nav_comparison` 必须覆盖截至 `as_of` 的最近 5 个共同交易日；少于 5 条时视为
风控数据不完整。

## 信号状态

- `confirmed`：可开启或维持定投，仅为研究状态。
- `overheated`：暂停定投或分批卖出，仅为研究状态。
- `risk_alert`：立刻停投或触发警报，仅为研究状态。
- `waiting_confirmation`：等待验证据。
- `insufficient_data`：研报覆盖、PDF 审核或行情数据不足。

最终 JSON 固定包含：

```json
{
  "research_only": true,
  "trade_execution": false,
  "gate_unlock": false,
  "production_allowed": false
}
```
