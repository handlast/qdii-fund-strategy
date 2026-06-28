# 数据字典

> LLM 读此文件即可理解所有数据结构，无需追代码。
> 更新日期：2026-06-28

---

## 目录结构

```
data/
├── positions.db          # SQLite 主库（交易/快照/因子/新闻/研报/基金评级/风险指标/经理）
├── positions/            # CSV 备份（每只基金一个ledger+一个position）
├── historical/           # 历史回测数据
│   ├── nav/              # 1979只基金NAV时序（每只一个CSV）
│   ├── regimes.csv       # 宏观regime分类（月频）
│   ├── funds_universe.csv # 基金池（code, name, type）
│   ├── managers.csv      # 基金经理原始数据（从东方财富拉取）
│   ├── benchmark_sp500.csv # 标普500基准（月频close）
│   ├── xq_factors.csv    # 雪球API因子缓存
│   ├── extra_factors.csv # 额外因子（经理从业时间/规模/最佳回报/评级/费率）
│   └── factor_panels.pkl # 预计算因子面板（12因子×1920基金×284月）
├── cache/                # API响应缓存（可再生）
├── news/                 # 新闻数据
│   ├── daily/            # 日频新闻JSON
│   └── weekly/           # 周频新闻JSON
├── reports/              # 研报数据
│   └── batch/            # 批量研报JSON
├── docs/                 # API文档/目录
├── vix_history.csv       # VIX历史（日频OHLC）
├── sp500_valuation_auto.csv # 标普500估值（月频PE/CAPE）
├── sp500_breadth.csv     # 标普500市场宽度（日频）
└── shiller_ie_data.xls   # Shiller IE数据（CAPE原始源）
```

---

## 一、历史NAV数据 (`historical/nav/*.csv`)

每只基金一个文件，文件名=基金代码（如 `000001.csv`）。

| 列名 | 类型 | 含义 |
|------|------|------|
| date | date | 净值日期 |
| nav | float | 单位净值 |
| daily_return_pct | float | 日收益率（%），如0.1表示+0.1% |

注意：部分基金为**周频**更新（非日频），日期间隔不固定。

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

## 十、预计算因子面板 (`historical/factor_panels.pkl`)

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

## 十一、结果文件 (`results/weight_optimization.json`)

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

## 十二、CSV备份 (`positions/`)

每只基金两个文件：
- `{code}_ledger.csv`: 交易流水（列同trades表）
- `{code}_position.csv`: 当前持仓快照（列同daily_snapshots + t_action/t_amount/t_shares/t_fee/t_reason/fund_code/fund_name/trade_date/dca_amount/is_dry_run）

---

## 十三、因子方向约定

所有因子的"方向"指：**值越大 = 越好（越值得持有）**。

- 正向因子（↑）：sharpe、calmar、annualized_return、momentum等 — 值越大越好
- 反向因子（↓）：max_drawdown、volatility、fee_rate等 — 值越小越好，在计算时取负号归一化

在IC测试和权重优化中，反向因子会乘以-1后再计算Spearman相关系数。
