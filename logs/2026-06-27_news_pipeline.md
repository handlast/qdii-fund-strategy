# 2026-06-27 新闻/研报三层压缩管道 + LLM纯度检查替代

## 改动文件

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `tools/news_pipeline.py` | 新增 | 三层压缩管道：日提取→周汇总→月方向 |
| `core/db.py` | 修改 | 新增 news_items 表 + CRUD + 聚合查询 |
| `tools/dashboard.py` | 修改 | 新增 /api/news、/api/news/run + 前端面板 |
| `tools/macro_monitor.py` | 修改 | LLM纯度检查→规则化，省1次LLM调用 |

---

## 1. news_pipeline.py（新增）

### 功能
- `fetch_daily_cx()` — 财联社快讯 ~100条
- `fetch_daily_baidu()` — 百度经济日历 ~99条
- `fetch_daily_weibo()` — 微博舆情 ~50只
- `_get_fund_holdings_codes()` — 自动从持仓基金拉重仓股（A股，最多30只）
- `fetch_daily_reports(stock_codes)` — 逐股拉研报，每只最近20条，评级加分（买入+2，增持+2，减持-2）
- `_extract_signals(text)` — 规则化信号提取：情绪分、板块、股票代码
- `_aggregate_daily(items)` — 日聚合：情绪总分、板块排名、热股、研报评级统计
- `run_weekly()` — 读7天JSON→压缩500字摘要（不调LLM）
- `run_monthly()` — 读4周JSON→合并方向（不调LLM）

### 关键词词典
- 多头词：利好、超预期、增持、买入、增长、突破、资金流入...共18个
- 空头词：利空、减持、卖出、暴雷、亏损、违约、退市...共18个
- 板块词：科技、医药、消费、新能源、金融、周期、军工，7大类

### 研报评级情绪分
```
买入/强烈推荐/增持 → sentiment += 2
减持/卖出         → sentiment -= 2
```

---

## 2. core/db.py（修改）

### 新增表
```sql
news_items (
    news_date, source, tag, title, url,
    sentiment, bullish_count, bearish_count,
    sectors, stock_codes, importance, rating, broker,
    UNIQUE(news_date, source, title)
)
```

### 新增函数
- `insert_news_item()` — 单条插入，重复跳过
- `insert_news_batch(items)` — 批量插入，**同日先删后插**保证不重复
- `load_news_by_date(date)` — 按日查询
- `load_news_latest(days)` — 最近N天
- `load_news_aggregate(date)` — SQL聚合：情绪、板块、热股、研报评级、覆盖股

### 去重策略
重复获取当天数据时，先 `DELETE WHERE news_date = ?` 再全量插入，保证同日数据不重复。

---

## 3. tools/dashboard.py（修改）

### 新增路由
- `GET /api/news` — 读SQLite聚合，自动回退最近有数据的一天
- `GET /api/news/run` — 运行 `news_pipeline.py daily`

### 前端面板
- 今日情绪分（正绿负红）
- 新闻条数、多/空信号
- 板块信号、热股
- 研报数量、评级分布、覆盖股
- 最新10条新闻（颜色区分多空）
- 周报摘要
- "拉取今日新闻"按钮

---

## 4. tools/macro_monitor.py（修改）

### LLM纯度检查→规则化
删除 `check_purity_batch()` 中的 LLM 调用（`llm_chat()`），替换为 `_rule_purity_check()`：
- 指数型（含"指数/etf/被动/index/标普/纳斯达克/恒生/日经/msci"）→ 直接放行
- 主题型（含"科技/医药/消费/新能源/金融"）→ 检查持仓匹配度≥20%
- 主动型 → 有持仓就放行

**省1次LLM调用，每次运行节省约2000-3000 token。**

---

## 实测结果

```
拉取 2026-06-27 新闻/研报...
  财联社快讯...
  百度经济日历...
  微博舆情...
  个股研报 (4 只)...

  [OK] 保存 280 条 (DB新增280)
  情绪总分: +219 (多140 空1)
  板块: 科技(+80), 消费(+7), 新能源(+10)
  研报评级: {'买入': 66, '增持': 14}
```

## Token 消耗对比

| 操作 | 改动前 | 改动后 |
|------|--------|--------|
| 每日纯度检查 | 1次LLM (~2500 token) | 0 token（规则化） |
| 日信号提取 | 不可用 | 0 token（规则提取） |
| 周汇总 | 不可用 | 0 token（JSON压缩） |
| 月汇总 | 不可用 | 0 token（JSON合并） |
| **每日研报处理** | **不处理** | **0 token，80份研报规则提取** |
