# 数据字段注册表

> 自动生成于 2026-07-01，覆盖 `data/raw/` 下全部 15 个数据目录；NAV 段已补充 `data/historical/nav` pilot 样本层说明。

---

## 1. 基金净值 — `data/raw/fund/nav/{code}.csv` 与 `data/historical/nav/{code}.csv`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期，YYYY-MM-DD |
| nav | float | legacy alias，等于 `unit_nav`；不是累计净值，也不是确认过的复权净值 |
| unit_nav | float | 单位净值；`fetch_fund_nav_from_akshare()` 的主净值字段 |
| acc_nav | float | 可选累计净值；仅当 AkShare `累计净值走势` 对返回日期完整正数覆盖时出现，不等同于 `adjusted_nav` |
| daily_return_pct | float | 可选日增长率（%），来自 AkShare `单位净值走势` 的 `日增长率` |
| daily_return | float | 历史文件中的日收益率（%），如 1.10 表示 +1.1%；当前未确认复权收益口径 |

- `data/raw/fund/nav` 是 raw 层目录；当前 Git tracked 文件数为 0。本地 raw 层主要是 legacy unit-nav 文件，旧快照曾统计约 1982 个文件、日期范围 2021-07-01 ~ 2026-06-24，但这不是当前 repo 入库范围。
- 本地 legacy raw 文件可能仍只有 `date`、`nav` 和 `daily_return`；新抓取接口输出至少包含 `date`、`nav`、`unit_nav`，并可能包含 `daily_return_pct` 和 `acc_nav`。
- `data/historical/nav` 是历史 NAV 输出/样本层；该目录整体仍被 `data/historical/` ignore，当前 repo 只 force-add tracked 3 个 pilot acc_nav CSV：`012922.csv`、`017641.csv`、`021842.csv`。
- 3 个 pilot CSV 字段包含 `date`、`nav`、`unit_nav`、`daily_return_pct`、`acc_nav`；复核状态为 `012922` 1045 行、`021842` 469 行、`017641` 769 行，latest_date 均为 2026-07-03，`acc_nav` 完整正数，且 `nav == unit_nav`。
- 编码：CSV 使用 UTF-8-BOM。
- 口径约定：`nav` 等同 `unit_nav`，只是旧调用兼容字段；不是累计净值，也不是确认过的复权净值。
- `acc_nav` 仅表示 AkShare 累计净值走势对相同日期有完整正数覆盖；它不是 `adjusted_nav`，也不能证明全量 `data/historical/nav` 已入库。
- `adjusted_nav` 当前仍未提供，不能用 `unit_nav` 复制或填 0 伪造。ETF/LOF 场内价格 qfq/hfq 不能混入开放式基金 NAV。
- 研究收益口径选择规则：收益、回撤、动量、IC、TFR 等指标应优先使用 `adjusted_nav`，其次 `acc_nav`，最后才降级到 `unit_nav`/`nav`。
- 降级含义：当没有 `acc_nav` 且 return basis 为 `unit_nav_unadjusted` 时，研究收益仍应标记为 `unit_nav_unadjusted_research_only`，`dividend_adjusted=false`，表示分红/除权导致的单位净值跳变可能被误计为策略收益或亏损。
- 执行口径：成交份额、买入/卖出金额换算必须使用 `unit_nav`/`nav`，即使同一数据帧存在 `adjusted_nav`。

---

## 2. 基金经理 — `fund/manager/all_managers.csv`

| 字段 | 类型 | 说明 |
|------|------|------|
| rank | int | 排名（按管理规模） |
| manager | str | 基金经理姓名 |
| company | str | 所属基金公司 |
| fund_code | int | 基金代码 |
| fund_name | str | 基金名称 |
| tenure_days | int | 任职天数 |
| aum | float | 管理规模（亿元） |
| best_return | float | 最佳回报（%） |

- 文件数：1（合并表，35022行）

---

## 3. 基金评级 — `fund/rating/all_ratings.csv`

| 字段 | 类型 | 说明 |
|------|------|------|
| code | int | 基金代码 |
| name | str | 基金名称 |
| manager | str | 基金经理 |
| company | str | 基金公司 |
| 五年星级 | int | 五年评级星级（0-5） |
| 海通证券 | float | 海通证券评级 |
| 招商证券 | float | 招商证券评级 |
| 晨星公司 | float | 晨星评级 |
| 上海证券 | float | 上海证券评级 |
| 济安金信 | float | 济安金信评级 |
| category | str | 基金分类 |

- 文件数：1（合并表，17531行）

---

## 4. 个股K线 — `market/stock/{code}.csv`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期，YYYY-MM-DD |
| open | float | 开盘价（前复权） |
| close | float | 收盘价（前复权） |
| high | float | 最高价 |
| low | float | 最低价 |
| volume | int | 成交量（股） |
| amount | float | 成交额（元） |
| pct_change | float | 涨跌幅（%），如 2.87 表示 +2.87% |
| turnover | float | 换手率（%） |

- 文件数：1749（每只股票一个文件）
- 日期范围：2021-07-01 ~ 2026-06-30
- 数据源：akshare sina API（`ak.stock_zh_a_daily`）

---

## 5. 指数行情 — `market/index/{symbol}.csv`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期，YYYY-MM-DD |
| open | float | 开盘价 |
| close | float | 收盘价 |
| high | float | 最高价 |
| low | float | 最低价 |
| volume | int | 成交量 |

- 文件数：10
- 指数列表：sh000001(上证指数), sh000300(沪深300), sz399006(创业板指), sh000905(中证500), sh000852(中证1000), sh000016(上证50), sz399001(深证成指), sz399005(中小板指), sh000688(科创50), sz399303(国证2000)

---

## 6. ETF行情 — `market/etf/{prefix}.csv`

### 美股ETF（spy/qqq/rsp）

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| {prefix}_close | float | 收盘价（USD） |
| {prefix}_volume | float | 成交量 |

### A股ETF（hs300/zz500/sz50/cyb/gold/nasdaq/kgi）

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| open | float | 开盘价 |
| close | float | 收盘价 |
| high | float | 最高价 |
| low | float | 最低价 |
| volume | int | 成交量 |
| amount | float | 成交额（元） |

- 文件数：10
- ETF列表：SPY, QQQ, RSP, 沪深300(510300), 中证500(510500), 上证50(510050), 创业板(159915), 黄金(518880), 纳指(513100), 中概互联(513050)

---

## 7. 宏观数据 — `market/macro/`

### 7.1 china_macro.csv

| 字段 | 类型 | 说明 | 频率 |
|------|------|------|------|
| date | str | 日期（月末） | 月 |
| lpr_1y | float | 1年期LPR（%） | 日（变动时更新） |
| fiscal_revenue_yoy | float | 财政收入同比（%） | 月 |
| new_credit_yoy | float | 新增信贷同比（%） | 月 |
| m2_yoy | float | M2同比（亿元，原始值） | 月 |

- 119行，覆盖2021-07 ~ 2026-05
- 数据源：akshare `macro_china_*` 系列

### 7.2 vix.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| vix_close | float | VIX恐慌指数收盘价 |

- 1284行，CBOE数据

### 7.3 us10y.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| us10y_yield | float | 美国10年期国债收益率（%） |

- 1246行，FRED数据

### 7.4 tips10y.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| us10y_real_yield | float | 美国10年期TIPS实际收益率（%） |

- 1246行

### 7.5 credit_spread.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| hy_credit_spread | float | 高收益债信用利差（%） |

- 785行（2023-07起）

### 7.6 dxy.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| dxy_close | float | 美元指数收盘价 |

- 1247行

### 7.7 usdcny.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| usdcny | float | 美元兑人民币汇率 |

- 1247行

---

## 8. 社保基金 — `social_security/`

### 8.1 ssf_quarterly.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 季度末日期 |
| total_value | float | 持仓总市值（元） |
| stock_count | int | 持股只数 |
| increased_count | int | 增持只数 |
| decreased_count | int | 减持只数 |
| unchanged_count | int | 不变只数 |
| ssf_breadth | float | 社保广度 = increased / stock_count |
| ssf_value_change | float | 市值环比变化率 |

- 6行（最近6个季度）

### 8.2 ssf_stock_list.csv

| 字段 | 类型 | 说明 |
|------|------|------|
| SECURITY_CODE | str | 股票代码（6位） |
| SECURITY_NAME | str | 股票名称 |
| TRADE_DATE | str | 报告期 |
| HOLD_SHARES | int | 持股数量（股） |
| HOLD_MARKET_CAP | float | 持股市值（元） |
| CHANGE_RATE | float | 持股变化率（%） |
| HOLD_SHARES_RATIO | float | 持股占流通股比例（%） |

- 2009行（最新季度快照）

---

## 9. CCTV新闻 — `signal/cctv/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| source | str | 来源（"央视新闻"） |
| date | str | 日期 |
| title | str | 新闻标题 |
| content | str | 新闻正文 |
| sentiment | int | 情绪标签（-1/0/1） |
| bullish_count | int | 看多关键词数 |
| bearish_count | int | 看空关键词数 |
| sectors | list | 关联行业板块 |
| stock_codes | list | 关联股票代码 |

- 文件数：1210（完整覆盖2021-07-01 ~ 2026-06-30）
- 每日一个JSON，内含当日多条新闻（list）

---

## 10. 业绩报告 — `signal/yjbb/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| source | str | "业绩报告" |
| stock_code | int | 股票代码 |
| stock_name | str | 股票名称 |
| eps | float | 每股收益（元） |
| revenue_yoy | float | 营收同比（%） |
| profit_yoy | float | 净利润同比（%） |
| roe | float | 净资产收益率（%） |
| date | str | 报告期 |

- 文件数：1190（季报期密集）

---

## 11. 业绩预告 — `signal/yjyg/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| source | str | "业绩预告" |
| stock_code | str | 股票代码 |
| stock_name | str | 股票名称 |
| change_pct | float | 预计变动幅度（%） |
| pred_type | str | 预告类型（预增/预减/扭亏/首亏/续亏/略增/略减） |
| reason | str | 变动原因说明 |
| date | str | 报告期 |

- 文件数：1163

---

## 12. 公司公告 — `signal/notices/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| source | str | "公司公告" |
| stock_code | str | 股票代码 |
| stock_name | str | 股票名称 |
| title | str | 公告标题 |
| notice_type | str | 公告类型（分红/增减持/股权激励等） |
| url | str | 公告详情链接 |
| sentiment | int | 情绪标签 |
| bullish_count | int | 看多关键词数 |
| bearish_count | int | 看空关键词数 |
| sectors | list | 关联行业 |
| stock_codes | list | 关联股票 |

- 文件数：816+（后台仍在拉取，目标1210）

---

## 13. 研报日报 — `signal/reports_daily/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| stock_code | str | 股票代码 |
| title | str | 研报标题 |
| rating | str | 评级（买入/增持/中性/减持/卖出） |
| broker | str | 券商名称 |
| date | str | 发布日期 |
| eps | float | 预测每股收益 |
| pe | float | 预测市盈率 |
| industry | str | 所属行业 |

- 文件数：1677（完整覆盖）

---

## 14. 新闻归档 — `signal/news/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| fetched_at | str | 抓取时间 |
| category | str | 分类（"政策信号"等） |
| item_count | int | 条目数 |
| items | list | 新闻条目列表，每条含 source/date/title/content |

- 文件数：181（已有历史数据）

---

## 15. 研报归档 — `signal/reports/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| fetched_at | str | 抓取时间 |
| item_count | int | 条目数 |
| items | list | 研报条目列表，每条含 stock_code/title/rating/broker |

- 文件数：173（已有历史数据）

---

## 16. 基本面信号 — `signal/fundamental/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| fetched_at | str | 抓取时间 |
| category | str | "基本面" |
| item_count | int | 条目数 |
| items | list | 条目（来源为公告/业绩报告等） |

- 文件数：2（仅当日数据，不支持历史回填）

---

## 17. 情绪面信号 — `signal/sentiment/{date}.json`

| 字段 | 类型 | 说明 |
|------|------|------|
| date | str | 日期 |
| fetched_at | str | 抓取时间 |
| category | str | "情绪面" |
| item_count | int | 条目数 |
| items | list | 条目（来源为社交媒体/论坛等） |

- 文件数：2（仅当日数据，不支持历史回填）

---

## 通用约定

- **编码**：CSV 用 UTF-8-BOM，JSON 用 UTF-8
- **日期格式**：YYYY-MM-DD（str 类型）
- **缺失值**：CSV 中为空白或 NaN，JSON 中为 null
- **文件命名**：CSV 用代码/符号命名（如 `600519.csv`），JSON 用日期命名（如 `2026-06-30.json`）
- **目录结构**：`data/raw/{category}/{type}/{file}`
