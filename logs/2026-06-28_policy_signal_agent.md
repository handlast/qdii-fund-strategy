# 2026-06-28 政策真伪信号 — 三层漏斗

## 改动
- `tools/policy_signal.py`（新增）：三层漏斗架构
  - Layer 1 硬规则：四维关键词评分+假政策过滤（纯逻辑，0 token）
  - Layer 2 评分阈值：宏观交叉验证+综合分分类（纯逻辑，0 token）
  - Layer 3 LLM：只处理灰色地带（score 1.5-5 且信号矛盾）
- `scripts/rolling_factor_test.py`：接入月度政策因子
  - 新增 `load_monthly_policy_factors()` + `MacroValidator` 类
  - `build_monthly_panel()` 新增 `monthly_policy_factors` 参数

## 三层漏斗设计
```
新闻 → L1关键词评分 → L2宏观交叉验证 → 分类
                                          ├── confirmed_real  → 跳过LLM
                                          ├── likely_real     → 跳过LLM
                                          ├── confirmed_fake  → 跳过LLM
                                          ├── likely_fake     → 跳过LLM
                                          └── gray_zone       → L3 LLM判断
```

## 分类阈值
| 分类 | 条件 | LLM |
|------|------|-----|
| confirmed_real | score>=8 或 (score>=5 且 dims>=3) | 否 |
| likely_real | dims>=2 且 adj>=3，或 dims==1 且 adj>=5 | 否 |
| confirmed_fake | score<=0 或 fake>=2 | 否 |
| likely_fake | adj<1.5 | 否 |
| gray_zone | 其他 | 是 |

## 测试结果
| 测试 | 分类 | adj | LLM |
|------|------|-----|-----|
| 补贴+减税(财政下降) | gray_zone | 2.5 | 是 |
| 市场人士认为或将研究 | confirmed_fake | -0.5 | 否 |
| 专项债2万亿 | likely_real | 6.0 | 否 |
| 央企重组+国资 | likely_real | 6.6 | 否 |
| 纯假词 | confirmed_fake | -0.5 | 否 |

## 研报政策信号接入
- `fetch_report_policy_signals()`：从研报因子缓存提取聚合信号（不是逐条）
- 权重×0.3（卖方研报本质是营销，不是政府真金白银）
- 聚合指标：近30天研报数×平均信号×EPS上调比例
- 接入 `run_daily_policy()` 采集流程
- `aggregate_daily()` 新增 `policy_report_count` 字段

## 财报因子接入（qstock）
- `fetch_stock_financials()`：qstock.stock_indicator() 一次拉全102期财报
- 用索引映射列名（中文乱码问题）：eps/roe/roa/gross_margin/revenue/debt_ratio等
- `compute_fund_financial_factors()`：按持仓权重加权到基金层面
- 前缀 `fin_` 区分财报因子（vs `report_` 研报因子）
- 缓存到 `data/reports/stock_financials.csv`
- `rolling_factor_test.py`：`fin_*` 列加入因子分析

## 动态政策红利池
- `tools/dynamic_pool.py`（新增）：政策信号驱动 + 主力资金过滤
  - `classify_fund_sector()`：从基金名称提取行业标签（科技/新能源/军工/医药/消费/基建/金融）
  - `classify_fund_by_holdings()`：从持仓股票推断行业（fallback）
  - `fetch_main_force_flow()`：qstock.stock_money() 拉1/3/5/10/20日主力净流入
  - `filter_by_main_force()`：排除主力净流入过大的基金（主力入场=获利了结风险）
  - `build_dynamic_policy_pool()`：活跃行业匹配→候选池→主力过滤→输出
- 政策信号→行业映射：从 policy JSON 提取 confirmed_real/likely_real/gray_zone(真政策) 的 sectors
- 主力过滤逻辑：重仓股中>60%出现主力净流入 → 排除（主力在买=已入场=危险）
- `pool_ic_test.py` + `rolling_factor_test.py`：新增 `--dynamic` 参数使用动态池

## 用法
```bash
python tools/policy_signal.py              # 每日三层漏斗（含研报）
python tools/policy_signal.py --monthly    # 生成月度因子
python tools/dynamic_pool.py               # 生成动态政策红利池
python scripts/pool_ic_test.py --dynamic   # 用动态池跑IC
python scripts/rolling_factor_test.py --dynamic  # 用动态池跑滚动因子
```
