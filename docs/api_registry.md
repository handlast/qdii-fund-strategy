# 数据接口注册表

> 最后更新: 2026-08-17

## 目录

| # | 接口 | 数据源 | 脚本 | 存储路径 | 条数 | 频率 |
|---|------|--------|------|----------|------|------|
| 1 | 基金净值 | akshare | `scripts/fetch_10y_data.py` | `data/raw/fund/nav/{code}.csv`; pilot: `data/historical/nav/{code}.csv` | raw/local快照1982只；tracked pilot 3只 | 日频 |
| 2 | 基金经理 | akshare | `scripts/fetch_extra_factors.py` | `data/raw/fund/manager/all_managers.csv` | 1份 | 快照 |
| 3 | 基金评级 | akshare | `scripts/fetch_extra_factors.py` | `data/raw/fund/rating/all_ratings.csv` | 1份 | 快照 |
| 4 | A股K线 | akshare | `scripts/market_fetch.py` | `data/raw/market/stock/{code}.csv` | 1749只 | 日频 |
| 5 | 指数K线 | akshare | `scripts/market_fetch.py` | `data/raw/market/index/{symbol}.csv` | 10个 | 日频 |
| 6 | ETF行情 | akshare | `scripts/fetch_10y_data.py` | `data/raw/market/etf/{symbol}.csv` | 10个 | 日频 |
| 7 | 宏观数据 | akshare/FRED | `scripts/fetch_10y_data.py` | `data/raw/market/macro/` | 7文件 | 月频 |
| 8 | CCTV新闻 | 央视网爬虫 | `tools/news_fetch.py` | `data/raw/signal/cctv/{date}.json` | 1210天 | 日频 |
| 9 | 研报日报 | 东方财富API | `scripts/report_fetch.py` | `data/raw/signal/reports/{date}.json` | 173天 | 日频 |
| 10 | 业绩报表 | akshare | `tools/news_fetch.py` | `data/raw/signal/yjbb/{date}.json` + `data/news/fundamental/` | 1190天 | 日频 |
| 11 | 公司公告 | akshare | `tools/news_fetch.py` | `data/raw/signal/notices/{date}.json` | 927天 | 日频 |
| 12 | 新闻/舆情 | 多源 | `tools/news_fetch.py` | `data/raw/signal/news/{date}.json` | 181天 | 日频 |
| 13 | 社保持仓 | akshare | `scripts/fetch_10y_data.py` | `data/raw/social_security/` | 2文件 | 季频 |
| 14 | 雪球评分 | akshare | `scripts/fetch_qstock_factors.py` | `data/historical/xq_factors.csv` | ~1900只 | 快照 |
| 15 | finta因子 | 本地计算 | `scripts/finta_factors.py` | `data/historical/factor/finta_factors.csv` | 1210天 | 日频 |
| 16 | 行业研报 | 东方财富reportapi | `scripts/industry_report_fetch.py` / `scripts/industry_report_daily.py` | `data/reports/industry_raw_json/` | 1318天/112,455条 | 日频 |
| 17 | 行业热力因子 | 行业研报 | `scripts/industry_report_mine.py` | `data/factor/{daily,weekly,monthly}/industry_heat/` | 日1252/周189/月44 | 日频 |
| 18 | 行业指数行情 | 同花顺行业指数 | `scripts/industry_market_fetch.py` | `data/raw/market/industry_ths/{code}.csv` | 90个/78,390行 | 日频 |
| 19 | 因子注册表 | 本地计算 | `scripts/_register_factors.py` | `data/factor/registered_factors.json` (+ `registered_factors_decorrelated.json`) | 784 | 重注册时 |
| 20 | tsfresh as-of IC | 本地计算 | `scripts/tsfresh_asof_snapshots.py` | `data/factor/tsfresh/tsfresh_ic_asof_*.json` | 732特征/17月 | 月频快照 |
| 21 | 逐因子 OOS IC | 本地计算 | `scripts/factor_oos_ic.py` | `data/factor/oos/factor_oos_ic_*.json` | 776 | 重算时 |

---

## 1. 基金净值 (NAV)

- **数据源**: `akshare.fund_open_fund_rank_em` → 逐只 `fund_open_fund_info_em`
- **脚本**: `scripts/fetch_10y_data.py`
- **存储**:
  - Raw/local snapshot: `data/raw/fund/nav/{code}.csv` (每只基金一个文件)
  - Historical pilot: `data/historical/nav/{code}.csv`
- **覆盖边界**:
  - `data/raw/fund/nav/{code}.csv` 的 1982 只描述的是旧本地 raw 快照口径，不代表 repo tracked 文件范围。
  - Raw NAV 字段和覆盖口径以 `docs/raw_data_dictionary.md` 为准。
  - 不要把 `data/raw/fund/nav/` 或完整 `data/historical/nav/` 理解为已经全量纳入 Git。
  - historical NAV 当前只按 `docs/nav_historical_manifest.csv` 覆盖 3 个 tracked pilot CSV：`012922`、`017641`、`021842`。
  - pilot CSV 包含 `acc_nav`，但 `acc_nav` 不是 `adjusted_nav`；pilot manifest 不构成生产收益证明。
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 YYYY-MM-DD |
| nav | float | 单位净值 |
| daily_return | float | 日收益率(%) |

- **计算因子**: `core/factor_utils.py:compute_nav_factors()` 30个NAV因子

---

## 2. 基金经理

- **数据源**: `akshare.fund_manager_em()`
- **脚本**: `scripts/fetch_extra_factors.py`
- **存储**: `data/raw/fund/manager/all_managers.csv`
- **覆盖**: 全市场基金经理快照
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| rank | int | 排名 |
| manager | str | 基金经理姓名 |
| company | str | 基金公司 |
| fund_code | str | 基金代码(6位) |
| fund_name | str | 基金名称 |
| tenure_days | int | 任职天数 |
| aum | float | 管理规模(亿) |
| best_return | float | 最佳收益(%) |

---

## 3. 基金评级

- **数据源**: `akshare.fund_rating_all()`
- **脚本**: `scripts/fetch_extra_factors.py`
- **存储**: `data/raw/fund/rating/all_ratings.csv`
- **覆盖**: 全市场基金评级快照
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| 代码 | str | 基金代码(6位) |
| 简称 | str | 基金名称 |
| 基金经理 | str | 基金经理姓名 |
| 基金公司 | str | 基金公司 |
| 5星评级家数 | int | 给5星评级的机构数 |
| 上海证券 | float | 上海证券评级(1-5) |
| 招商证券 | float | 招商证券评级(1-5) |
| 济安金信 | float | 济安金信评级(1-5) |
| 晨星评级 | float | 晨星评级(1-5) |
| 手续费 | float | 费率(小数) |
| 类型 | str | 基金类型 |

---

## 4. A股K线

- **数据源**: `akshare.stock_zh_a_hist(symbol, period="daily", adjust="qfq")`
- **脚本**: `scripts/market_fetch.py`
- **存储**: `data/raw/market/stock/{code}.csv` (每只股票一个文件)
- **覆盖**: 1749只研报覆盖股, 180天
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| open | float | 开盘价(前复权) |
| close | float | 收盘价(前复权) |
| high | float | 最高价 |
| low | float | 最低价 |
| volume | int | 成交量(手) |
| amount | float | 成交额(元) |
| pct_change | float | 涨跌幅(%) |
| turnover | float | 换手率(%) |

---

## 5. 指数K线

- **数据源**: `akshare.stock_zh_index_daily(symbol)`
- **脚本**: `scripts/market_fetch.py`
- **存储**: `data/raw/market/index/{symbol}.csv`
- **覆盖**: 10个指数

| 指数代码 | 名称 | 说明 |
|----------|------|------|
| sh000001 | 上证指数 | |
| sh000016 | 上证50 | |
| sh000300 | 沪深300 | |
| sh000688 | 科创50 | |
| sh000852 | 中证1000 | |
| sz399001 | 深证成指 | |
| sz399006 | 创业板指 | |
| sz399303 | 国证2000 | |
| HSI | 恒生指数 | |
| DJIA | 道琼斯 | |

- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| open | float | 开盘价 |
| close | float | 收盘价 |
| high | float | 最高价 |
| low | float | 最低价 |
| volume | int | 成交量 |

---

## 6. ETF行情

- **数据源**: `akshare.fund_etf_hist_em` / `akshare.index_zh_a_hist` / yfinance
- **脚本**: `scripts/fetch_10y_data.py`
- **存储**: `data/raw/market/etf/{symbol}.csv`
- **覆盖**: 10个ETF/指数

| 文件 | 跟踪标的 |
|------|----------|
| spy.csv | 标普500 |
| qqq.csv | 纳斯达克100 |
| rsp.csv | 标普500等权 |
| nasdaq.csv | 纳斯达克 |
| gold.csv | 黄金 |
| hs300.csv | 沪深300 |
| sz50.csv | 上证50 |
| zz500.csv | 中证500 |
| cyb.csv | 创业板 |
| kgi.csv | KGI |

- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| {symbol}_close | float | 收盘价 |
| {symbol}_volume | float | 成交量 |

---

## 7. 宏观数据

- **数据源**: akshare + FRED
- **脚本**: `scripts/fetch_10y_data.py` + `tools/macro_monitor.py`
- **存储**: `data/raw/market/macro/`
- **覆盖**: 7个宏观指标, 2021-07 ~ 2026-06

| 文件 | 字段 | 来源 |
|------|------|------|
| china_macro.csv | date, lpr_1y, fiscal_revenue_yoy, new_credit_yoy, m2_yoy | akshare |
| credit_spread.csv | date, aa_spread | akshare |
| dxy.csv | date, dxy_close | FRED |
| tips10y.csv | date, tips10y | FRED |
| us10y.csv | date, us10y | FRED |
| usdcny.csv | date, usdcny_close | akshare |
| vix.csv | date, vix_close | CBOE/yfinance |

---

## 8. CCTV新闻

- **数据源**: 央视网爬虫 (`news.cctv.com`)
- **脚本**: `tools/news_fetch.py daily`
- **存储**: `data/raw/signal/cctv/{date}.json`
- **覆盖**: 1210天 (2022-11 ~ 2026-06-30)
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| source | str | 固定 "央视新闻" |
| date | str | 日期 |
| title | str | 新闻标题 |
| content | str | 新闻正文(截断) |
| sentiment | int | 情绪分(-5~+5) |
| bullish_count | int | 利好关键词数 |
| bearish_count | int | 利空关键词数 |
| sectors | list[str] | 关联行业 |
| stock_codes | list[str] | 关联股票代码 |

---

## 9. 研报日报

- **数据源**: 东方财富研报列表API (`reportapi.eastmoney.com/report/list`)
- **脚本**: `scripts/report_fetch.py`
- **存储**:
  - Raw: `data/raw/signal/reports/{date}.json`
  - 热力因子: `data/factor/daily/report_heat/{date}.json`
  - 行业密度: `data/factor/daily/sector_density/{date}.json`
- **覆盖**: 173天 (全市场研报)
- **Raw字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| stock_code | str | 股票代码 |
| title | str | 研报标题 |
| rating | str | 评级(买入/增持/中性/减持/卖出) |
| broker | str | 券商名称 |
| date | str | 发布日期 |
| pdf_url | str | PDF链接 |
| eps | float | 今年EPS预测 |
| pe | float | 今年PE预测 |
| eps_next | float | 明年EPS预测 |
| pe_next | float | 明年PE预测 |
| eps_2y | float | 后年EPS预测 |
| pe_2y | float | 后年PE预测 |
| industry | str | 所属行业 |

- **热力因子字段** (`report_heat/{date}.json`):

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| report_count | int | 研报总数 |
| bull_count | int | 看多研报数 |
| bear_count | int | 看空研报数 |
| bull_ratio | float | 看多比例 |
| eps_mean | float | 平均EPS预测 |
| pe_mean | float | 平均PE预测 |
| unique_stocks | int | 覆盖股票数 |
| unique_brokers | int | 券商数 |
| top_sectors | dict | 热门行业{行业:篇数} |
| consensus_score | float | 一致性得分 |

- **行业密度字段** (`sector_density/{date}.json`):

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 日期 |
| sector | str | 行业名 |
| report_count | int | 该行业研报数 |
| report_attention_surge | int | 研报关注度激增标记（0/1） |
| report_attention_surprise | float | 行业研报占比相对过去60日中位数/MAD的正向异常度 |
| report_attention_breadth | float | 覆盖股票数相对过去60日中位数 |
| report_attention_confirmation | float | 券商参与增加与集中度下降的确认分（0/0.5/1） |
| bull_count | int | 看多数 |
| bear_count | int | 看空数 |
| bull_ratio | float | 看多比例 |
| eps_mean | float | EPS均值 |
| pe_mean | float | PE均值 |
| stock_count | int | 覆盖股票数 |
| heat_7d | float | 7日热度 |
| momentum | float | 热度动量 |
| eps_revision | float | EPS修正 |
| rotation_signal | int | 轮动信号 |
| breadth | float | 广度 |
| eps_upgrade_rate | float | EPS上调率 |
| new_coverage_count | int | 新覆盖数 |
| broker_concentration | float | 券商集中度 |
| report_share_chg | float | 研报份额变化 |

---

## 10. 业绩报表 (yjbb)

- **数据源**: `akshare.stock_yjbb_em(date=季度末日期)`
- **脚本**: `tools/news_fetch.py daily` → `fetch_daily_yjbb()`
- **存储**: `data/raw/signal/fundamental/{date}.json` (合并存储)
- **覆盖**: 1190天
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| source | str | 固定 "业绩报表" |
| stock_code | str | 股票代码 |
| stock_name | str | 股票简称 |
| eps | float | 每股收益 |
| revenue | float | 营业总收入 |
| revenue_yoy | float | 营收同比(%) |
| net_profit | float | 净利润 |
| profit_yoy | float | 净利润同比(%) |
| roe | float | 净资产收益率(%) |
| gross_margin | float | 销售毛利率(%) |
| sentiment | int | 量化情绪分 |
| sectors | list[str] | 关联行业 |

---

## 11. 公司公告 (notices)

- **数据源**: `akshare.stock_notice_report(symbol="全部", date=YYYYMMDD)`
- **脚本**: `tools/news_fetch.py daily` → `fetch_daily_notices()`
- **存储**: `data/raw/signal/notices/{date}.json`
- **覆盖**: 927天 (缺283天)
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| source | str | 固定 "公司公告" |
| stock_code | str | 股票代码 |
| stock_name | str | 股票简称 |
| title | str | 公告标题 |
| notice_type | str | 公告类型 |
| url | str | 公告链接 |
| sentiment | int | 关键词情绪分 |
| bullish_count | int | 利好关键词数 |
| bearish_count | int | 利空关键词数 |
| sectors | list[str] | 关联行业 |
| stock_codes | list[str] | 关联股票 |

---

## 12. 新闻/舆情

- **数据源**: 财联社 + 微博舆情 + CLS快讯
- **脚本**: `tools/news_fetch.py daily`
- **存储**: `data/raw/signal/news/{date}.json`
- **覆盖**: 181天
- **字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| source | str | 来源(财联社/微博舆情) |
| date | str | 日期 |
| title | str | 标题 |
| content | str | 内容(可选) |
| sentiment_score | float | 情绪分(微博) |
| sentiment | int | 情绪方向 |
| sectors | list[str] | 关联行业 |
| stock_codes | list[str] | 关联股票 |

---

## 13. 社保持仓

- **数据源**: `akshare.stock_social_security_holdings`
- **脚本**: `scripts/fetch_10y_data.py`
- **存储**:
  - `data/raw/social_security/ssf_stock_list.csv` — 最新社保重仓股列表
  - `data/raw/social_security/ssf_quarterly.csv` — 季度汇总
- **覆盖**: 最新季度
- **ssf_stock_list字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| SECURITY_CODE | str | 股票代码 |
| SECURITY_NAME | str | 股票简称 |
| TRADE_DATE | str | 报告期 |
| HOLD_SHARES | int | 持股数量 |
| HOLD_MARKET_CAP | float | 持股市值(元) |
| CHANGE_RATE | float | 变动比例(%) |
| HOLD_SHARES_RATIO | float | 占流通股比(%) |

- **ssf_quarterly字段**:

| 字段 | 类型 | 含义 |
|------|------|------|
| date | str | 报告期 |
| total_value | float | 总持仓市值 |
| stock_count | int | 持仓股票数 |
| increased_count | int | 增持数 |
| decreased_count | int | 减持数 |
| unchanged_count | int | 不变数 |
| ssf_breadth | float | 社保广度(增持/总数) |
| ssf_value_change | float | 市值变化率 |

---

## 14. 雪球评分

- **数据源**: `qstock.fund_perfmance` / `qstock.fund_position`
- **脚本**: `scripts/fetch_qstock_factors.py`
- **存储**:
  - `data/historical/qstock_performance.csv` — 同类排名
  - `data/historical/qstock_position.csv` — 持仓集中度
- **字段 (performance)**:

| 字段 | 类型 | 含义 |
|------|------|------|
| fund_code | str | 基金代码 |
| period | str | 时间段(1月/3月/1年等) |
| return_pct | float | 区间收益(%) |
| peer_avg | float | 同类平均(%) |
| peer_rank | int | 同类排名 |
| peer_count | int | 同类总数 |

- **字段 (xq_factors.csv)**:

| 字段 | 类型 | 含义 |
|------|------|------|
| code | str | 基金代码 |
| risk_reward_peer_1y | float | 1年风险收益同类排名 |
| risk_resist_peer_1y | float | 1年抗风险同类排名 |
| sharpe_xq_1y | float | 1年Sharpe(雪球) |
| risk_reward_peer_3y | float | 3年风险收益同类排名 |
| rank_pct_3m | float | 3月排名百分位 |
| rank_pct_1y | float | 1年排名百分位 |
| profit_prob_1y | float | 1年盈利概率 |
| profit_prob_3y | float | 3年盈利概率 |

---

## 15. finta技术因子

- **数据源**: 本地指数OHLCV → finta库计算
- **脚本**: `scripts/finta_factors.py`
- **存储**: `data/historical/factor/finta_factors.csv`
- **覆盖**: 1210天, 10个指数聚合
- **字段**:

| 字段 | 类型 | 含义 | 方向 |
|------|------|------|------|
| rsi_14 | float | 14日RSI | + |
| macd | float | MACD线 | - |
| macd_signal | float | MACD信号线 | - |
| stoch | float | 随机指标K | + |
| cci | float | 商品通道指数 | + |
| roc | float | 变化率 | + |
| ao | float | 动量振荡器 | - |
| ema_12 | float | 12日EMA(标准化) | - |
| ema_26 | float | 26日EMA(标准化) | - |
| adx | float | 平均趋向指数 | + |
| bb_width | float | 布林带宽度比率 | + |
| atr_pct | float | ATR/Close比率 | + |
| obv_pct | float | OBV/60日均值 | + |
| adl_pct | float | ADL/60日均值 | + |
| efi_pct | float | EFI/60日均值 | + |

---

## 16. 行业研报

- **数据源**: 东方财富 reportapi（q1 行业研报 + q2 策略研报）
- **脚本**: 全量回拉 `scripts/industry_report_fetch.py`；每日增量 `scripts/industry_report_daily.py`（差集模式，幂等可重跑）
- **存储**: `data/reports/industry_raw_json/`（按日 JSON，断点续跑）
- **覆盖**: 2023-01-01 起 1318 天 / 112,455 条（行业 68,666 + 策略 43,789），0 hits 失配
- **限流**: 东财 HTTP 567 → 3 并发 + 5 次重试退避
- **前端入口**: 「政策因子」页「行业研报增量」按钮 → `POST /api/task/start/industry_daily`（任务注册 `api/tasks.py` TASK_REGISTRY，不走 formal gate）
- **L3 9B 分类（可选）**: `scripts/industry_report_l3.py` 或 daily `--l3`，输出
  `data/reports/industry_l3/{date}.jsonl`（direction/signals/logic + L2 后处理，
  按 infoCode 断点续跑；key 走环境变量不落盘）

---

## 17. 行业热力因子 (L2)

- **数据源**: 行业研报 JSON
- **脚本**: `scripts/industry_report_mine.py`（每日增量由 `industry_report_daily.py` 触发全量重算）
- **存储**: `data/factor/daily/industry_heat/`（1252 天/36,498 行）+ `data/factor/weekly/industry_heat/`（189/14,136 行）+ `data/factor/monthly/industry_heat/`（44/4,749 行）
- **字段**:

| 字段 | 含义 |
|------|------|
| report_count | 当日行业研报数 |
| org_count | 当日覆盖机构数 |
| bull_ratio | 看多占比 |
| new_coverage_count | 首次覆盖数 |
| deep_count | 深度报告数 |
| top_broker_count | 头部券商数 |
| kw_bull / kw_bear | 关键词看多/看空信号 |
| heat_30d | API 近30日滚动报告数 |
| heat_7d | 7日报告占比 |
| heat_7d_z | 60日 z 值（稀疏行业<5 置 None） |
| heat_rank_pct | 横截面排名分位 |

---

## 18. 行业指数行情

- **数据源**: 同花顺行业指数（881xxx，`d.10jqka.com.cn/v4/line/bk_{code}/01/{year}.js`）
- **背景**: 东财板块 K 线主机 push2his 实测不可达，v1 用同花顺行业指数做行情侧
- **脚本**: `scripts/industry_market_fetch.py`（幂等，2023-01-01 起，按年拉取合并）
- **存储**: `data/raw/market/industry_ths/{code}.csv`，90 个行业 × 871 天 = 78,390 行
- **映射**: `data/reports/industry_ths_map.json`（研报行业名 → THS，归一化 + 人工别名，
  132/135 匹配）；THS 清单快照 `data/reports/ths_industry_list.json`
- **字段**: date, open, high, low, close, volume, amount

---

## 二阶因子 (计算产物)

| 因子 | 输入 | 脚本 | 存储 |
|------|------|------|------|
| NAV因子(30个) | NAV CSV | `core/factor_utils.py` | 运行时计算 |
| 政策因子 | CCTV JSON | `tools/news_fetch.py` | `data/factor/daily/{date}.json` |
| 研报热力因子 | 研报JSON | `scripts/report_fetch.py` | `data/factor/daily/report_heat/{date}.json` |
| 行业密度因子 | 研报JSON | `scripts/report_fetch.py` | `data/factor/daily/sector_density/{date}.json` |
| 行业热力因子(L2) | 行业研报 | `scripts/industry_report_mine.py` | `data/factor/{daily,weekly,monthly}/industry_heat/` |
| 市场因子 | 指数K线 | `scripts/market_mine.py` | `data/factor/daily/market/{date}.json` |
| 研报动量因子 | 研报JSON | `scripts/report_mine.py` | `data/factor/daily/report_momentum/{date}.json` |
| Custom因子(8个) | NAV+静态 | `scripts/custom_factors.py` | 运行时计算 |

---

## 回填缺口

| 接口 | 当前 | 目标 | 缺口 | 优先级 |
|------|------|------|------|--------|
| 公司公告 | 927天 | 1210天 | 283天 | 高 |
| 业绩报表 | 1190天 | 1210天 | 20天 | 中 |
| 业绩预告 | 1163天 | 1210天 | 47天 | 中 |
| A股K线 | 680只 | 1749只 | 1069只 | 低(研报覆盖股) |


---

## 因子注册表与 IC 前端接口（只读）

> 全部响应经 `_research_result_payload` 包裹：`research_only=true`、
> `gate_status=BACKTEST_CREDIBILITY_BLOCKED`、`production_allowed=false`。
> 注册表/IC 产物为研究级证据，不构成生产收益证明。

| 端点 | 说明 |
|------|------|
| `GET /api/factors` | 注册表全量快照（无参数）。支持过滤：`source`、`entity_level`（含 catalog 的 market/sector/industry 定义）、`q`（名称/说明搜索）、`min_abs_ic`、`min_wf_oos_ic`、`has_wf_oos`（`oos_months>0`）、`sort`（ic/icir/oos_ic/name）、`order`、`limit`、`offset` |
| `GET /api/factors/{name}` | 单因子：注册信息 + 最新全源 IC（tsfresh 走 as-of 兜底）+ 逐因子 OOS IC + 审计（`ic_source`/`oos_source`/`registered_at`） |
| `GET /api/ic?source=all` | 最新 `ic_all_sources_*.json`（gate 合规 panel IC，90 因子） |
| `GET /api/ic?source=tsfresh` | 最新 `tsfresh_ic_asof_*.json`（732 特征，无前视） |
| `GET /api/ic?source=oos` | 最新 `factor_oos_ic_*.json`（776 因子 walk-forward OOS IC） |
| `GET /api/ic/detail?factor=` | 单因子 IC 详情；tsfresh 因子自动兜底 as-of IC，含 `wf_oos_*`、`oos_months`、`ic_source` |
| `GET /api/ic/factors` | 因子库全量 + IC 检验状态 |
| `GET /api/factor_sources` | 来源/域计数（GA 下拉框） |

产物文件：

| 产物 | 内容 |
|------|------|
| `data/factor/registered_factors.json` | 784 因子（nav 30/custom 7/composite 9/static 6/tsfresh 732），含 `mean_ic`/`wf_oos_*`/`lifecycle`/`oos_validation_status`/`oos_months`/`producer` 与 `ic_source`/`oos_source` 审计 |
| `data/factor/registered_factors_decorrelated.json` | 去相关标注（贪心，threshold=0.7，默认 top 30），`factor_walkforward.py` 优先消费 |
| `data/factor/tsfresh/tsfresh_ic_asof_*.json` | tsfresh 按月 as-of 快照 IC（滚动 504 交易日窗口，无前视） |
| `data/factor/oos/factor_oos_ic_*.json` | 逐因子 walk-forward OOS IC（train=12 月，OOS 只记录不拟合） |
