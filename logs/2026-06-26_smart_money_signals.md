# 2026-06-26 三层聪明钱信号

## 一、XLY 海外聪明钱动量（进攻加成）

**数据源**：AKShare `stock_us_daily(symbol="XLY")` — XLY ETF 日线成交量+价格

**信号逻辑**：
- `bullish`：近5日量比>1.5x 且 涨幅>2% → 海外资金涌入可选消费
- `panic_outflow`：量比>1.5x 且 跌幅>3% → 恐慌出逃
- `mild_bullish`：量比>1.3x 且 涨幅>0% → 温和流入
- `neutral`：其他

**实战价值**：XLY 量价齐升 + QDII 基金 ★XLY 标签 → "海外吃肉，国内喝汤"

### 改动文件
1. `tools/macro_monitor.py` — 新增 `xly_momentum_signal()` 函数

## 二、社保国家队安全气囊（防御加成）

**数据源**：AKShare `stock_report_fund_hold(symbol='社保持仓')` — 社保基金季度个股持仓

**信号逻辑**：
- 取社保持股市值前50名作为"社保重仓"
- 与基金前十大重仓股按名称/代码比对重合度
- 重合 >= 3 只 = "国家队安全气囊"，防御行情下抗跌

**实战价值**：社保重合度高的基金 = 国家认可的"铁底"估值，流动性收紧时优先选择

### 改动文件
1. `core/data_fetcher.py` — 新增 `fetch_ssf_stock_list()` 返回社保个股级持仓（带缓存）
2. `tools/macro_monitor.py` — 新增 `ssf_overlap_score()` 函数

## 三、溢价排雷增强（防御排雷）

**原有逻辑**：溢价 > 3% + 60日跌 → 警告
**增强后**：
- 溢价 > 5% → 🚨 极高风险，立即回避
- 溢价 > 3% + 60日跌 → ⛔ 散户抄底接盘
- 溢价 > 2% + 60日跌超5% → ⚠ 警惕溢价抹平

**实战价值**：溢价是散户情绪的温度计。溢价越高，套利资金抹平越猛，追涨者亏损越大。

### 改动文件
1. `strategies/daily_strategy.py` — 背离信号增强：3级阈值（5%/3%/2%）
2. `tools/macro_monitor.py` — 新增 `premium_defense_level()` 函数，4级防御等级

## 四、聪明钱信号面板（集成）

`macro_monitor.py` 主流程新增 Step 2.5/7：聪明钱信号面板，一次输出三个信号：
1. XLY 海外聪明钱方向
2. 社保国家队重合度
3. 溢价排雷等级

### 步骤编号更新
原 6 步 → 7 步（新增 Step 2.5）

## 验证

- `import tools.macro_monitor` 成功
- `import strategies.daily_strategy` 成功
- `import core.data_fetcher` 成功
