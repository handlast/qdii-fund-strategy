# 数据字典

> LLM 读此文件即可理解所有数据结构，无需追代码。
> 更新日期：2026-08-08

---

## 目录结构

```
data/
├── raw/policy/official/       # 官方政策原文快照（research-only，不直接作为因子）
├── positions.db              # SQLite 主库（交易/快照/因子/新闻/研报/基金评级/风险指标/经理）
├── positions/                # CSV 备份（每只基金一个ledger+一个position）
├── historical/               # 历史回测数据（全量historical/nav默认ignored）
│   ├── nav/                  # NAV输出层；repo当前只tracked 3个pilot acc_nav CSV
│   ├── regimes.csv           # 宏观regime分类（月频）
│   ├── funds_universe.csv    # 基金池（code, name, type）
│   ├── managers.csv          # 基金经理原始数据（从东方财富拉取）
│   ├── benchmark_sp500.csv   # 标普500基准（月频close）
│   ├── xq_factors.csv        # 雪球API因子缓存
│   ├── extra_factors.csv     # 额外因子（经理从业时间/规模/最佳回报/评级/费率）
│   └── factor_panels.pkl     # 预计算因子面板（12因子×1920基金×284月）
├── cache/                    # API响应缓存（可再生）
├── news/                     # 新闻与政策信号
│   ├── raw/                  # CCTV新闻原始数据（180天，全文）
│   ├── daily/                # 日频新闻JSON
│   ├── weekly/               # 周频新闻JSON
│   ├── fundamental/          # 基本面信号（业绩报表/预告/公告）
│   └── sentiment/            # 情绪面信号（CLS快讯+微博）
├── reports/                  # 研报数据
│   ├── raw/                  # 原始研报明细（每只股票一个CSV，含publishDate）
│   ├── raw_json/             # 每日研报原始JSON（东方财富API，172天）
│   ├── fund_holdings.csv     # 基金持仓快照（季报Top-10重仓股+占比）
│   └── stock_signals.csv     # 股票研报信号聚合（最新快照）
├── market/                   # 行情数据
│   ├── stock/                # 个股K线（679只研报覆盖股，180天）
│   └── index/                # 指数K线（上证/沪深300/创业板）
├── factor/                   # 因子数据（按频率分层）
│   ├── daily/                # 日频因子
│   │   ├── *.json            # 政策因子（LLM评分raw + 每日聚合分）
│   │   ├── report_heat/      # 研报热力因子
│   │   ├── report_momentum/  # 评级动量因子
│   │   ├── sector_density/   # 行业密度因子
│   │   └── market/           # 市场行情因子
│   ├── weekly/               # 周频因子：7d/14d滚动窗口 + momentum
│   ├── monthly/              # 月频因子：最近4周平均
│   └── ic/                   # IC测试结果
├── docs/                     # API文档/目录
├── vix_history.csv           # VIX历史（日频OHLC）
├── sp500_valuation_auto.csv  # 标普500估值（月频PE/CAPE）
├── sp500_breadth.csv         # 标普500市场宽度（日频）
└── shiller_ie_data.xls       # Shiller IE数据（CAPE原始源）
```

### 官方政策原文快照 (`raw/policy/official/`)

这是政策证据的固定原始材料路径，与现有 `news/raw/` 日频新闻输入和
`factor/daily/` 派生政策因子严格分离。该目录只保存公开 HTTPS 响应的不可变
快照，不自动生成 `PolicyDocument`、`PolicyClaim` 或正式因子。

| 内容 | 固定位置/入口 |
|------|--------------|
| 原文文件 | `data/raw/policy/official/{source_id}/{sha256}.{ext}` |
| 原文清单 | `data/raw/policy/official/official_snapshots.v1.jsonl` |
| 候选清单 | `data/raw/policy/official/official_policy_candidates.v1.jsonl` |
| 失败清单 | `data/raw/policy/official/official_batch_failures.v1.jsonl` |
| 来源白名单 | `core/official_policy_sources.py` |
| 农业农村部入口 | `core/official_policy_batch.py:MOA_POLICY_INDEXES` |
| 批量采集命令 | `scripts/harvest_moa_policy_batch.py` |

当前固定的农业农村部入口为“农业农村部文件”和“农业农村部办公厅文件”。
新增来源必须显式加入 HTTPS 主机白名单；不得使用泛化的 `*.gov.cn`、搜索结果
或未审计镜像。快照保持 `research_only=true`、`official_evidence=false`，通过
主张抽取和时序审核后才可进入后续研究层。

现有政策信号日频管线仍从 `data/news/raw/YYYY-MM-DD.json` 读取新闻原料，
由 `tools/news_fetch.py` 获取、`tools/policy_mine.py` 分析；在证据抽取契约
完成前，不把这条旧管线与官方原文快照目录混用。

---

## 一、历史NAV数据 (`historical/nav/*.csv`)

`data/historical/nav/` 是历史 NAV 输出层，但当前不是完整入库目录：

- 该目录整体仍被 `.gitignore` 中的 `data/historical/` 忽略，普通 Git 不承载全量 NAV CSV。
- 当前 repo 只 force-add/tracked 3 个 pilot acc_nav CSV：`data/historical/nav/012922.csv`、`data/historical/nav/017641.csv`、`data/historical/nav/021842.csv`。
- 3 个 pilot CSV 由 `docs/nav_historical_manifest.csv` 管理 checksum、行数、日期范围、字段、唯一性和单调性校验。
- full NAV 数据后续不进入普通 Git；边界和完整性靠 manifest/checksum + 可重跑脚本管理。
- pilot CSV / manifest 是数据管线样本和完整性校验口径，不构成生产收益证明。

pilot CSV 文件名=基金代码（如 `012922.csv`），当前字段为：

| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 净值日期 |
| nav | float | 单位净值；pilot 中与 `unit_nav` 相同 |
| unit_nav | float | 单位净值 |
| daily_return_pct | float | 日收益率（%），如0.1表示+0.1% |
| acc_nav | float | 累计净值；来自 AkShare 累计净值走势的完整正数覆盖 |

注意：

- `acc_nav` 不等于 `adjusted_nav`；当前 pilot manifest 中 `has_adjusted_nav=false`，不得把 `acc_nav` 当作复权净值或分红调整后的收益证明。
- 部分基金可能为**周频**更新（非日频），日期间隔不固定。

---

## 二、宏观Regime (`historical/regimes.csv`)

月频宏观环境分类，用于因子权重动态调整。

| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 月末日期 |
| close | float | 标普500收盘价（归一化，基准=1.0） |
| mom_3m | float | 3个月动量（可为空） |
| regime | str | 环境分类：`bull`/`neutral`/`bear`/`unknown` |

regime分类逻辑：基于标普500动量+VIX+利率综合判断。

---

## 三、基金池 (`historical/funds_universe.csv`)

筛选后的QDII基金池。

| 列名 | 类型 | 含义 |
|------|------|------|
| code | str | 6位基金代码 |
| name | str | 基金名称 |
| type | str | 类型分类：`bond`(偏债)/`low`(被动指数)/`medium`(主题行业)/`high`(主动管理) |

---

## 四、经理数据 (`historical/managers.csv`)

从东方财富拉取的基金经理原始数据。

| 列名 | 类型 | 含义 |
|------|------|------|
| 序号 | int | 经理编号（同一个人所有基金共享） |
| 姓名 | str | 经理姓名 |
| 所属公司 | str | 基金公司 |
| 现任基金代码 | str | 6位代码 |
| 现任基金 | str | 基金全称 |
| 累计从业时间 | int | 天数 |
| 现任基金资产总规模 | float | 亿元 |
| 现任基金最佳回报 | float | % |

规模：34952行，4086位独立经理，26815只基金。

---

## 五、雪球因子 (`historical/xq_factors.csv`)

从雪球API拉取的基金分析数据，每只基金一行。

| 列名 | 类型 | 含义 | 方向 |
|------|------|------|------|
| code | str | 6位基金代码 | - |
| risk_reward_peer_1y | float | 近1年较同类风险收益比百分位（0-100，越高越好） | ↑ |
| risk_resist_peer_1y | float | 近1年较同类抗风险波动百分位（0-100，越高越好） | ↑ |
| sharpe_xq_1y | float | 近1年年化夏普比率（雪球计算） | ↑ |
| risk_reward_peer_3y | float | 近3年较同类风险收益比百分位 | ↑ |
| rank_pct_3m | float | 近3月收益同类排名百分位（越低=排名越靠前） | ↓ |
| rank_pct_1y | float | 近1年收益同类排名百分位 | ↓ |
| profit_prob_1y | float | 满1年盈利概率（%） | ↑ |
| profit_prob_3y | float | 满3年盈利概率（%） | ↑ |

---

## 六、额外因子 (`historical/extra_factors.csv`)

基金基础信息因子，每只基金一行。

| 列名 | 类型 | 含义 | 方向 |
|------|------|------|------|
| fund_code | str | 6位基金代码 | - |
| manager_tenure_days | int | 经理从业天数 | ↑ |
| manager_aum | float | 经理管理总规模（亿元） | ↑ |
| manager_best_return | float | 经理最佳历史回报（%） | ↑ |
| avg_rating | float | 平均评级（1-5星） | ↑ |
| star5_count | int | 5星评级机构数 | ↑ |
| fee_rate | float | 费率（如0.0008=0.08%） | ↓ |

---

## 七、基准数据

### `benchmark_sp500.csv`
| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 月末日期 |
| close | float | 标普500收盘价（归一化） |

### `vix_history.csv`
| 列名 | 类型 | 含义 |
|------|------|------|
| DATE | str | 日期（MM/DD/YYYY格式） |
| OPEN/HIGH/LOW/CLOSE | float | VIX OHLC |

### `sp500_valuation_auto.csv`
| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 月末日期 |
| sp500_pe | float | 标普500市盈率 |
| sp500_cape | float | 标普500 CAPE（周期调整市盈率，Shiller PE） |

### `sp500_breadth.csv`
| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 日期 |
| sp500_above_50dma_pct | float | 站上50日均线的比例（%） |
| sp500_above_200dma_pct | float | 站上200日均线的比例（%） |
| sp500_advance_decline_line | float | 腾落线 |
| sp500_new_highs_new_lows | float | 新高新低差 |

---

## 八、SQLite数据库 (`positions.db`)

路径：`data/positions.db`

### 8.1 trades — 交易记录

| 列名 | 类型 | 含义 |
|------|------|------|
| fund_code | TEXT | 6位基金代码 |
| trade_date | TEXT | 交易日期（YYYY-MM-DD） |
| action | TEXT | 操作：`买入`/`卖出`/`定投`/`止盈`/`止损`/`调仓` |
| amount | REAL | 金额（元） |
| nav | REAL | 成交净值 |
| shares | REAL | 成交份额 |
| fee | REAL | 手续费（元） |
| fee_rate | REAL | 费率 |
| note | TEXT | 备注（含决策依据） |

唯一约束：(fund_code, trade_date, action, amount)

### 8.2 daily_snapshots — 每日快照

| 列名 | 类型 | 含义 |
|------|------|------|
| fund_code | TEXT | 6位基金代码 |
| snapshot_date | TEXT | 快照日期 |
| nav | TEXT | 当日净值 |
| total_shares | REAL | 持有份额 |
| total_cost | REAL | 累计投入成本（元） |
| market_value | REAL | 当日市值 |
| daily_pnl | REAL | 当日盈亏（元） |
| daily_return_pct | REAL | 当日收益率（%） |
| cumulative_pnl | REAL | 累计盈亏（元） |
| cumulative_return_pct | REAL | 累计收益率（%） |
| strategy | TEXT | 策略标识 |
| execution_score | REAL | 执行评分（0-100） |
| t_action | TEXT | 建议操作（如`T止盈`/`持有`/`加仓`） |

### 8.3 daily_factors — 每日因子评分

做T执行评分层（17因子），每个因子0-100分，50=中性。

| 列名 | 类型 | 含义 | 来源 |
|------|------|------|------|
| fund_code | TEXT | 基金代码 | - |
| snapshot_date | TEXT | 日期 | - |
| score_regime | TEXT | 当日regime：`normal`/`strong_bull`/`panic` | 宏观模型 |
| fund_nav_score | REAL | 净值位置评分 | NAV |
| price_position_score | REAL | 价格位置评分 | NAV |
| trend_score | REAL | 趋势评分 | NAV |
| kline_score | REAL | K线形态评分 | NAV |
| flow_score | REAL | 资金流向评分 | NAV |
| risk_appetite_score | REAL | 风险偏好评分 | 宏观 |
| vix_risk_score | REAL | VIX风险评分 | VIX |
| credit_spread_score | REAL | 信用利差评分 | FRED |
| valuation_rate_score | REAL | 估值利率评分 | 宏观 |
| real_rate_score | REAL | 实际利率评分 | FRED |
| currency_score | REAL | 汇率评分 | USD/CNY |
| growth_relative_score | REAL | 相对增长评分 | 宏观 |
| market_width_score | REAL | 市场宽度评分 | 标普500 |
| fund_premium_score | REAL | 基金溢价评分 | NAV |
| ssf_sentiment_score | REAL | 聪明钱情绪评分 | 社保/XLY |
| qdii_purity_score | REAL | QDII纯度评分 | 基金类型 |
| resonance_score | REAL | 共振评分（XLY+SSF持仓重叠） | DB |
| xly_overlap_count | INT | XLY重叠持仓数 | DB |
| ssf_overlap_count | INT | 社保重叠持仓数 | DB |
| usdcny | REAL | 美元/人民币汇率 | API |
| vix_close | REAL | VIX收盘价 | API |
| hy_credit_spread | REAL | 高收益信用利差 | FRED |
| sp500_close | REAL | 标普500收盘价 | API |
| dxy_close | REAL | 美元指数收盘价 | API |
| us10y_real_yield | REAL | 美国10年期实际收益率 | FRED |

### 8.4 news_items — 新闻

| 列名 | 类型 | 含义 |
|------|------|------|
| news_date | TEXT | 新闻日期 |
| source | TEXT | 来源（如`eastmoney`/`sina`/`cls`） |
| tag | TEXT | 标签 |
| title | TEXT | 标题 |
| url | TEXT | 链接 |
| sentiment | INT | 情绪：1=利好, -1=利空, 0=中性 |
| bullish_count | INT | 看多信号数 |
| bearish_count | INT | 看空信号数 |
| sectors | TEXT | 关联板块（逗号分隔） |
| stock_codes | TEXT | 关联股票代码 |
| importance | INT | 重要性（0-5） |
| rating | TEXT | 研报评级（如`买入`/`增持`） |
| broker | TEXT | 券商名称 |
| sentiment_score | REAL | 情绪分数（连续值，-1到+1） |
| eps | REAL | 每股收益 |
| pe | REAL | 市盈率 |

### 8.5 report_signals — 研报信号

| 列名 | 类型 | 含义 |
|------|------|------|
| stock_code | TEXT | 股票代码 |
| run_date | TEXT | 运行日期 |
| pool | TEXT | 股票池标识 |
| report_count | INT | 总研报数 |
| cover_brokers | INT | 覆盖券商数 |
| recent_30d | INT | 近30天研报数 |
| avg_signal | REAL | 平均信号强度 |
| avg_rating | REAL | 平均评级 |
| consensus | REAL | 一致性（0-1） |
| eps_latest | REAL | 最新EPS |
| eps_revision | REAL | EPS修正（%） |
| pe_latest | REAL | 最新PE |
| top_rating | TEXT | 最高评级 |
| top_broker | TEXT | 给出最高评级的券商 |

### 8.6 fund_ratings — 基金评级

| 列名 | 类型 | 含义 |
|------|------|------|
| fund_code | TEXT | 基金代码 |
| run_date | TEXT | 运行日期 |
| fund_name | TEXT | 基金名称 |
| manager | TEXT | 经理姓名 |
| company | TEXT | 基金公司 |
| rating_zs | INT | 招商评级（1-5） |
| rating_sh | INT | 上证评级（1-5） |
| rating_ja | INT | 济安评级（1-5） |
| rating_ms | REAL | 晨星评级（1-5） |
| star5_count | INT | 5星评级数量 |
| avg_rating | REAL | 平均评级 |

### 8.7 fund_risk_metrics — 基金风险指标

| 列名 | 类型 | 含义 | 方向 |
|------|------|------|------|
| fund_code | TEXT | 基金代码 | - |
| run_date | TEXT | 运行日期 | - |
| sharpe_1y | REAL | 近1年夏普比率 | ↑ |
| sharpe_3y | REAL | 近3年夏普比率 | ↑ |
| max_drawdown_1y | REAL | 近1年最大回撤（负值） | ↓ |
| max_drawdown_3y | REAL | 近3年最大回撤（负值） | ↓ |
| volatility_1y | REAL | 近1年年化波动率 | ↓ |
| volatility_3y | REAL | 近3年年化波动率 | ↓ |
| risk_reward_peer_1y | INT | 近1年风险收益比同类排名百分位（0-100） | ↑ |
| risk_reward_peer_3y | INT | 近3年风险收益比同类排名百分位 | ↑ |
| rank_1m | INT | 近1月排名百分位 | ↓ |
| rank_1y | INT | 近1年排名百分位 | ↓ |
| return_1m | REAL | 近1月收益率（%） | ↑ |
| return_3m | REAL | 近3月收益率（%） | ↑ |
| return_6m | REAL | 近6月收益率（%） | ↑ |
| return_1y | REAL | 近1年收益率（%） | ↑ |
| return_ytd | REAL | 今年以来收益率（%） | ↑ |

### 8.8 fund_managers — 基金经理

| 列名 | 类型 | 含义 |
|------|------|------|
| manager_name | TEXT | 经理姓名 |
| run_date | TEXT | 运行日期 |
| company | TEXT | 基金公司 |
| fund_codes | TEXT | 管理的所有基金代码（逗号分隔） |
| fund_names | TEXT | 管理的所有基金名称（逗号分隔） |
| tenure_days | INT | 从业天数 |
| total_aum | REAL | 管理总规模（亿元） |
| best_return | REAL | 最佳历史回报（%） |

---

## 九、新闻JSON (`news/daily/*.json`, `news/weekly/*.json`)

日频文件名：`YYYY-MM-DD.json`，周频：`YYYY-WXX.json`

结构：
```json
{
  "date": "2026-06-27",
  "fetched_at": "ISO时间",
  "item_count": 792,
  "aggregate": {
    "total_sentiment": 1495,       // 总情绪分
    "bullish_total": 827,          // 看多条数
    "bearish_total": 2,            // 看空条数
    "top_sectors": {"科技": 261},  // 热门板块及条数
    "top_stocks": {"比亚迪": 1},   // 热门个股及条数
    "report_ratings": {"买入": 404} // 研报评级分布
  },
  "items": [...]  // 新闻条目列表
}
```

---

## 十、政策因子数据 (`factor/daily/`, `factor/weekly/`, `factor/monthly/`)

### 10.1 日频因子 (`factor/daily/*.json`)

LLM评分raw + 每日聚合分。文件名：`YYYY-MM-DD.json`

政策日频文件只包含政策新闻及其评分。行业研报因子单独存放在
`factor/daily/report_heat/`、`factor/daily/sector_density/` 和
`factor/daily/report_momentum/`；历史旧文件中的 `source="研报聚合"` 不参与
政策分数、计数或活跃行业汇总。

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| fetched_at | str | 拉取时间 |
| item_count | int | 新闻条数 |
| aggregate | dict | 聚合指标（见下表） |
| llm_provider | str | LLM提供者（ollama/openai） |
| llm_model | str | 模型名称 |
| vote_rounds | int | 投票轮数（3） |
| items | list | 每条新闻的LLM评分详情 |

**aggregate 字段：**

| 字段 | 类型 | 含义 |
|------|------|------|
| policy_total_score | float | 所有真政策score×direction之和 |
| policy_composite_score | float | 加duration/speed权重后的综合分 |
| policy_real_count | int | 真政策数量 |
| policy_fake_count | int | 假信号数量 |
| policy_report_count | int | 旧混合文件中的研报项数，仅兼容诊断，不参与政策因子；新文件为0 |
| active_sectors | str | 活跃行业汇总 |

**items 每条新闻字段（LLM评分后）：**

| 字段 | 类型 | 含义 |
|------|------|------|
| classification | str | confirmed_real / confirmed_fake / crossval_rejected |
| adjusted_score | float | -10~10，多数票中位数 |
| direction | str | positive / negative / neutral |
| classify_reason | str | LLM理由 |
| sectors | list[str] | 影响行业（申万一级） |
| duration | str | short / medium / long（持续性） |
| duration_score | float | 1~10 |
| duration_weight | float | 0.1~1.0 |
| speed | str | fast / medium / slow（见效速度） |
| speed_score | float | 1~10 |
| speed_weight | float | 0.1~1.0 |

### 10.2 周频因子 (`factor/weekly/*.json`)

7d/14d滚动窗口 + momentum。文件名：`YYYY-MM-DD.json`

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| score_7d | float | 最近7天policy_total_score均值 |
| composite_7d | float | 最近7天policy_composite_score均值 |
| real_7d | float | 最近7天真政策数均值 |
| score_14d | float | 最近14天policy_total_score均值 |
| composite_14d | float | 最近14天policy_composite_score均值 |
| real_14d | float | 最近14天真政策数均值 |
| momentum | float | score_7d - score_14d（政策加速度） |
| active_sectors | str | 活跃行业汇总 |

### 10.3 月频因子 (`factor/monthly/*.json`)

滚动28天窗口。文件名：`YYYY-MM-DD.json`

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| score_28d | float | 最近28天score_7d均值 |
| composite_28d | float | 最近28天composite_7d均值 |
| real_28d | float | 最近28天真政策数均值 |
| momentum_28d | float | 最近28天动量均值 |
| days_used | int | 窗口内实际天数 |
| active_sectors | str | 活跃行业汇总 |

---

## 十一、预计算因子面板 (`historical/factor_panels.pkl`)

pickle格式，用于IC回测加速。

结构：
```python
{
  "factor_panels": {          # 12个因子
    "sharpe": {date: {code: value}},
    "sortino": {date: {code: value}},
    "calmar": {date: {code: value}},
    "max_drawdown": {date: {code: value}},
    "volatility": {date: {code: value}},
    "annualized_return": {date: {code: value}},
    "total_return": {date: {code: value}},
    "return_consistency": {date: {code: value}},
    "momentum_1m": {date: {code: value}},
    "momentum_3m": {date: {code: value}},
    "risk_reward": {date: {code: value}},
    "years": {date: {code: value}},
  },
  "nav_wide": DataFrame,      # (6094日期 × 1920基金) NAV宽表
  "monthly_dates": [Timestamp], # 284个月末评估日期
}
```

---

## 十二、结果文件 (`results/weight_optimization.json`)

因子权重优化引擎输出。

关键字段：
- `mode`: 运行模式（如 `diverse_50`）
- `engine`: 引擎版本（`v3_ic`）
- `top_weights`: Top N权重组合，含 `mean_ic`/`icir`/`weights`
- `factor_diagnosis`: 单因子IC/ICIR/正IC率
- `random_baseline`: 随机基线统计
- `synthesis`: 跨年综合权重
- `by_regime`: 各regime最优权重
- `by_type`: 各基金类型最优权重

---

## 十三、CSV备份 (`positions/`)

每只基金两个文件：
- `{code}_ledger.csv`: 交易流水（列同trades表）
- `{code}_position.csv`: 当前持仓快照（列同daily_snapshots + t_action/t_amount/t_shares/t_fee/t_reason/fund_code/fund_name/trade_date/dca_amount/is_dry_run）

---

## 十四、研报因子体系

### 13.1 原始研报明细 (`reports/raw/*.csv`)

每只股票一个文件，文件名=股票代码（如 `600519.csv`）。用于月度回溯计算。

| 列名 | 类型 | 含义 | 计算方式 |
|------|------|------|----------|
| code | str | 股票代码 | - |
| pub_date | date | 研报发布日期 | API字段 `publishDate` |
| rating_score | float | 评级分（1-3） | 买入=3, 增持=2, 中性=1, 其他=0 |
| signal_score | float | 综合信号分 | `(rating_score + keyword_score×0.5) × broker_weight × recency` |
| broker | str | 券商名称 | API字段 `orgSName` |
| broker_weight | float | 券商权威度 | 头部券商=1.2, 其他=1.0 |
| keyword_score | float | 标题关键词情绪 | 看多词数 - 看空词数 |
| recency | float | 时效衰减系数 | ≤30天=1.0, ≤90天=0.7, ≤180天=0.4, >180天=0.2 |
| eps | float | 每股收益预测 | API字段 `predictThisYearEps` 或 `predictNextYearEps` |

**时效衰减逻辑**：`recency` 基于研报发布日距"当前"的天数。月度回溯时，"当前"=月末日期（非真实今天），避免前视偏差。

### 13.2 股票研报信号聚合 (`reports/stock_signals.csv`)

每只股票一行，聚合该股票所有研报的信号。

| 列名 | 类型 | 含义 | 计算方式 |
|------|------|------|----------|
| code | str | 股票代码 | - |
| report_count | int | 研报总数 | 去重计数 |
| cover_brokers | int | 覆盖券商数 | `unique(broker)` |
| recent_30d | int | 近30天研报数 | `count(days_old ≤ 30)` |
| avg_signal | float | 平均信号分 | `mean(signal_score)` |
| avg_rating | float | 平均评级分 | `mean(rating_score)` |
| consensus | float | 评级共识 | `avg_rating × (1 + 0.1 × min(cover_brokers, 10))` |
| eps_latest | float | 最新EPS | 最近一份研报的EPS |
| eps_revision_pct | float | EPS修订趋势(%) | `(最近EPS - 前一份EPS) / 前一份EPS × 100` |
| pe_latest | float | 最新PE | 最近一份研报的PE |
| top_rating | str | 最高频评级 | 众数评级 |
| top_broker | str | 最新研报券商 | 最近一份研报的券商 |

### 13.3 基金持仓快照 (`reports/fund_holdings.csv`)

基金季报披露的重仓股持仓。

| 列名 | 类型 | 含义 | 来源 |
|------|------|------|------|
| fund_code | str | 基金代码 | ak.fund_portfolio_hold_em |
| stock_code | str | 股票代码 | 同上，col1 |
| stock_name | str | 股票名称 | 同上，col2 |
| weight_pct | float | 占净值比(%) | 同上，col3 |

**更新频率**：季报披露后手动更新。季报滞后约1个月（Q1数据4月底出，Q2数据7月底出）。

### 13.4 基金研报因子 — 静态快照 (`historical/fund_report_factors.csv`)

每只基金一行，用最新研报信号×当前持仓权重计算。用于无月度数据时的fallback。

| 列名 | 类型 | 含义 | 计算方式 |
|------|------|------|----------|
| fund_code | str | 基金代码 | - |
| report_avg_signal | float | 加权平均研报信号 | `Σ(weight_i × avg_signal_i)` |
| report_avg_rating | float | 加权平均评级 | `Σ(weight_i × avg_rating_i)` |
| report_consensus | float | 加权评级共识 | `Σ(weight_i × consensus_i)` |
| report_eps_revision_pct | float | 加权EPS修订趋势 | `Σ(weight_i × eps_revision_pct_i)` |
| report_cover_brokers | float | 加权覆盖券商数 | `Σ(weight_i × cover_brokers_i)` |
| report_recent_30d | float | 加权近30天研报数 | `Σ(weight_i × recent_30d_i)` |
| report_report_count | float | 加权研报总数 | `Σ(weight_i × report_count_i)` |
| report_composite | float | 综合研报分 | `avg_signal × (1 + consensus/10) × (1 + min(cover_brokers,10)/10)` |

**加权方式**：`weight_i = 持仓占比 / 总占比`（归一化到1）。只有A股（0/3/6开头，6位）参与计算。

### 13.5 基金研报因子 — 月度动态 (`historical/fund_report_factors_monthly.csv`)

每月每基金一行。用截至该月末的研报×季报持仓计算。用于滚动窗口回测。

| 列名 | 类型 | 含义 |
|------|------|------|
| month | str | 月份（YYYY-MM） |
| fund_code | str | 基金代码 |
| report_avg_signal ~ report_composite | float | 同13.4，但用截至该月的研报信号 |

**回溯逻辑**：
1. 每月末：只取 `pub_date ≤ 月末` 的研报
2. 重新计算每只股票的信号（recency基于月末而非今天）
3. 按持仓权重加权到基金层面
4. 持仓用最近的季报快照（季度间不变）

**覆盖范围**：2020-01 ~ 2026-05，77个月，66只基金/月。

### 14.6 批量研报原始数据 (`reports/raw_json/*.json`)

按日期存储，文件名=`YYYY-MM-DD.json`。160只持仓股×180天。

| 字段 | 类型 | 含义 |
|------|------|------|
| stock_code | str | 股票代码 |
| title | str | 研报标题 |
| rating | str | 评级（买入/增持/中性/减持/卖出） |
| broker | str | 券商名称 |
| date | str | 发布日期 |
| pdf_url | str | PDF链接 |
| eps | float | 当年EPS预测（无=0） |
| pe | float | 当年PE预测（无=0） |
| eps_next | float | 次年EPS预测 |
| pe_next | float | 次年PE预测 |
| eps_2y | float | 后年EPS预测 |
| pe_2y | float | 后年PE预测 |
| industry | str | 行业分类（东方财富） |

### 14.7 每日研报热力因子 (`factor/daily/report_heat/*.json`)

| 字段 | 类型 | 含义 | 因子方向 |
|------|------|------|----------|
| report_count | int | 当日去重且有行业字段的研报总数 | ↑ 机构关注度 |
| bull_count | int | 看多研报数 | ↑ |
| bear_count | int | 看空研报数 | ↓ |
| bull_ratio | float | 看多占比 | ↑ 评级共识 |
| eps_mean | float | 平均EPS预测 | ↑ 盈利预期 |
| pe_mean | float | 平均PE预测 | ↓ 估值过高 |
| unique_stocks | int | 覆盖股票数 | ↑ 覆盖广度 |
| unique_brokers | int | 参与券商数 | ↑ 机构参与度 |
| top_sectors | dict | 行业Top5计数 | 结构性信号 |
| consensus_score | float | 共识度=bull_ratio×ln(count+1) | ↑ 综合共识 |

### 14.8 行业研报密度因子 (`factor/daily/sector_density/*.json`)

按日期×行业聚合。每日N个行业条目。

| 字段 | 类型 | 含义 | 因子方向 |
|------|------|------|----------|
| sector | str | 行业名称 | - |
| report_count | int | 该行业当日研报数 | ↑ 行业热度 |
| report_attention_surge | int | 研报关注度激增标记（0/1） | `report_count >= 5` 且达到过去60个有研报日该行业日均数的2倍；历史不足60日为0 |
| report_attention_surprise | float | 行业研报占比相对过去60日中位数/MAD的正向异常度，最大10；历史不足60日为0 | ↑ 关注度异常 |
| report_attention_breadth | float | 覆盖股票数 / 过去60个有研报日覆盖数中位数；历史不足60日为0 | ↑ 覆盖扩散 |
| report_attention_confirmation | float | 券商数增加与Top3集中度下降两项确认的平均值（0/0.5/1） | ↑ 多机构确认 |
| bull_count | int | 看多数 | ↑ |
| bear_count | int | 看空数 | ↓ |
| bull_ratio | float | 看多占比 | ↑ |
| eps_mean | float | 行业平均EPS | ↑ |
| pe_mean | float | 行业平均PE | ↓ |
| stock_count | int | 覆盖股票数 | ↑ |
| heat_7d | float | 近7天研报数占全市场比例 | ↑ 关注度趋势 |
| momentum | float | 近7天report_count线性回归斜率，行业缺席日按0计 | ↑ 研报加速 |
| eps_revision | float | eps_mean_today - eps_mean_7d_avg | ↑ 盈利上修 |
| rotation_signal | int | 连续出现在Top5行业的天数 | ↑ 轮动持续性 |
| breadth | float | stock_count / 当前及之前59个有研报日的滚动最大覆盖数，不使用未来样本 | ↑ 覆盖深度 |
| eps_upgrade_rate | float | EPS上调股票数 / 覆盖股票数 | ↑ 盈利修正方向 |
| new_coverage_count | int | 该行业当日首次出现的股票数 | ↑ 机构新关注 |
| broker_concentration | float | Top3券商研报数 / 该行业总研报数 | ↑ 共识强度 |
| report_share_chg | float | 该行业研报占比 - 7日前占比 | ↑ 关注度迁移 |

### 14.9 市场行情因子 (`factor/daily/market/*.json`)

来源：akshare A股日K线 + 指数行情（沪深300）

| 字段 | 类型 | 含义 | 因子方向 |
|------|------|------|----------|
| momentum_5d | float | 沪深300 5日收益率 | ↑ 短期趋势 |
| momentum_20d | float | 沪深300 20日收益率 | ↑ 中期趋势 |
| volatility_20d | float | 沪深300 20日年化波动率 | ↓ 风险 |
| volume_chg | float | 沪深300 成交量/7日均量 | ↑ 资金活跃 |
| max_drawdown_20d | float | 沪深300 20日最大回撤 | ↓ 风险 |
| advance_ratio | float | 上涨股票占比 | ↑ 市场情绪 |
| pct_chg_mean | float | 全市场平均涨跌幅 | ↑ 市场收益 |
| limit_up_count | int | 涨停股票数 | ↑ 极端情绪 |
| limit_down_count | int | 跌停股票数 | ↓ 极端恐慌 |
| high_turnover_count | int | 高换手(>5%)股票数 | ↑ 资金活跃 |
| pct_above_ma20 | float | 收盘价>20日均线的股票占比 | ↑ 市场宽度 |
| volume_price_div | float | 上涨股均量/下跌股均量 | ↑ 资金方向 |
| market_rsi | float | 市场级14日RSI（各股均值） | ↓ 超买/↑ 超卖 |

---

## 十五、因子方向约定

所有因子的"方向"指：**值越大 = 越好（越值得持有）**。

- 正向因子（↑）：sharpe、calmar、annualized_return、momentum等 — 值越大越好
- 反向因子（↓）：max_drawdown、volatility、fee_rate等 — 值越小越好，在计算时取负号归一化

在IC测试和权重优化中，反向因子会乘以-1后再计算Spearman相关系数。
