# 2026-06-27 基金分析数据接口接入

## 背景
项目原有 16 个因子但缺少基金自身质量维度（评级、风险、经理）。通过扫描发现 101 个 AKShare 基金接口只用了 10 个。

## 新增文件

### `tools/fund_analytics.py` — 基金分析数据拉取
- `fetch_ratings(filter_codes)`: 从 fund_rating_all 拉取 4 家评级（招商/上海/济安/晨星）
- `fetch_risk(code)`: 从雪球拉取夏普比率、最大回撤、波动率、阶段收益、排名
- `fetch_managers(filter_codes)`: 从 fund_manager_em 拉取经理从业时间、规模、最佳回报
- CLI: `python tools/fund_analytics.py ratings|risk|managers|all`

### `tools/data_baostock.py` — Baostock A股数据源
- 分红数据、行业分类、交易日历、指数成分股、重仓股基本面分析
- 服务器当前不可达，待恢复后测试

### `tools/data_tushare.py` — Tushare Pro 数据源
- CPI/GDP/货币供应量/SHIBOR/沪深港通资金流/基金持股
- 需要 token: `tushare set_token YOUR_TOKEN`

### `tools/analytics_runner.py` — 统一分析入口
- `daily`: 每日拉取评级+风险+经理
- `full`: 全量拉取（含 baostock/tushare）
- `report`: 生成分析报告

### `scripts/sync_data_apis.py` — 全库接口扫描器
- 扫描 akshare/tushare/baostock/ccxt/yfinance/pandas_datareader
- 对比项目已用接口，生成未用接口清单
- 升级任意数据库后跑一次防漏接口

## 数据库变更

### `core/db.py` — 新增 3 张表
- `fund_ratings`: 评级快照（fund_code + run_date）
- `fund_risk_metrics`: 风险指标（按日存储，17 列）
- `fund_managers`: 经理快照（按姓名 + 日期去重）

## 测试结果
- 012922 评级: 晨星 5.0，均值 5.0
- 012922 风险: 夏普 6.81, 回撤 8.85%, 收益 1Y 232.86%
- 021842 风险: 收益 1Y 121.37%, 排名 24/165
- 3 位经理数据入库（郑希 5020 天从业，239.88 亿规模）

## 未完成
- [ ] baostock 服务器恢复后测试
- [ ] tushare 配置 token 后测试
- [ ] 将新因子量化为 0-100 分并接入权重体系
