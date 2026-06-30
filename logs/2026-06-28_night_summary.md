# 2026-06-28 晚间工作总结

## 今晚做了什么

### 1. 政策信号系统重写
**文件:** `tools/policy_signal.py`

**旧架构:** 关键词评分 → 宏观乘数调整 → LLM只判灰色地带
**新架构:** 数据采集 → LLM批量分析 → 交叉验证 → 行业深度 → 持续性速度

删除了所有关键词常量和三层漏斗逻辑，改为纯LLM判断。

### 2. 4次LLM调用流水线
```
CCTV/CLS新闻 → LLM-1(真伪+力度) → LLM-X(交叉验证) → LLM-2(行业深度) → LLM-3(持续性+速度) → 聚合
```

| 调用 | 函数 | 作用 |
|------|------|------|
| LLM-1 | `llm_analyze_policy_batch()` | 判断真伪+评分(0-10) |
| LLM-X | `llm_cross_validate()` | 对抗性挑战，拒绝误判 |
| LLM-2 | `llm_analyze_sector_impact()` | 行业影响深度(0-1) |
| LLM-3 | `llm_analyze_duration()` | 持续性+落地速度 |

- 模型: gemma4:e2b-it-qat (本地Ollama)
- 温度: 0.05, top_p: 0.1
- 延迟: ~90s/天, 成本: 0元

### 3. 因子公式
```
composite = Σ(score × duration_weight × speed_weight)    # 每条真政策
deep_match = Σ(持仓行业权重 × sector_impact)               # 持仓匹配
policy_factor = composite × deep_match                     # per-fund
```

- 持仓行业权重: 从stock_name推断行业，用基金持仓weight_pct加权
- sector_impact: LLM打分0-1，表示政策对该行业的影响深度
- 交叉验证: LLM-X对每条"真政策"做对抗性挑战，拒绝理由不充分的

### 4. 因子Alpha回测
**文件:** `scripts/factor_alpha_test.py`

单因子IC (6年, 2931样本, 66基金):
- **report_composite IC=+0.038* (p=0.040)** — 唯一显著因子
- policy_factor IC=+0.051 (不显著，仅1个月数据)
- 其他因子(评级/经理/费率/研报数)均不显著

组合因子:
- report_composite单独最好 (IC=+0.038, Q5-Q1=+2.49%)
- 加其他因子反而降低IC

分年度稳定性:
- 2024年IC为负(-0.098*) — 因子反向
- 2026年IC很高(+0.270***) — 可能过拟合
- **结论: 因子不稳定，在某些市场环境失效**

### 5. 政策因子验证 (仅2026-06)
- 有匹配基金: +7.57% (n=11)
- 无匹配基金: +4.47% (n=118)
- 超额: +3.11%
- 但科技基金没政策匹配也涨了+15.97% — 6月是科技行情

## 当前状态

### 政策因子
- 2026-06-28: 25条新闻 → 3条硬政策(交叉验证后)
- 总分26.09, composite 12.78
- 消费基金100%匹配, 金融62%, 科技15%
- **仅1个月数据，无法评估alpha**

### 研报因子
- 6年数据, 66基金
- report_composite是唯一显著因子
- 但2024年反向，稳定性差

## 待办

### 短期
- [ ] **历史政策因子回测**: 需要历史CCTV/CLS新闻数据，当前接口只抓当天，没有归档
  - 方案A: 每天跑一次policy_signal.py，自动积累JSON到data/policy/
  - 方案B: 找历史新闻数据源(可能需要付费API)
- [ ] **政策因子IC稳定性**: 积累12个月以上数据后重新评估
- [ ] **因子正交性**: 测policy_factor和report_composite的相关性

### 中期
- [ ] **因子动态权重**: 根据近期IC调整因子权重，而不是固定等权
- [ ] **report_composite改进**: 2024年反向说明因子需要加入市场环境调节
- [ ] **自动化日跑**: 设置定时任务，每天自动采集政策信号

### 长期
- [ ] **因子库扩展**: 更多因子源(资金流、技术指标、情绪等)
- [ ] **回测框架**: 完整的因子回测+组合优化框架

## 关键文件

| 文件 | 说明 |
|------|------|
| `tools/policy_signal.py` | 政策信号系统(4次LLM) |
| `scripts/factor_alpha_test.py` | 因子alpha回测 |
| `data/policy/2026-06-28.json` | 今日政策信号 |
| `data/historical/fund_policy_factors_monthly.csv` | 月度政策因子 |
| `data/historical/fund_report_factors_monthly.csv` | 月度研报因子 |
| `data/historical/extra_factors.csv` | 基金经理/评级/费率 |
| `logs/2026-06-28_policy_llm_rewrite.md` | LLM架构重写日志 |
| `logs/2026-06-28_policy_4pass_llm.md` | 4次LLM流水线日志 |
| `logs/2026-06-28_factor_alpha_backtest.md` | 因子alpha回测日志 |
