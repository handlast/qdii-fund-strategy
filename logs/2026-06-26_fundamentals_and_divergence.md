# 2026-06-26 基本面评分 + 背离信号

## 一、选基器新增基本面维度

原有 10 维度 → 13 维度，新增 3 个基本面指标：

| 维度 | 权重 | 数据源 | 说明 |
|------|------|--------|------|
| 行业集中度 | 5% | fund_portfolio_industry_allocation_em | 第一大行业占比，越低越好 |
| 总费率 | 5% | 雪球 fund_individual_detail_info_xq | 管理费+托管费+销售服务费 |
| 基金年龄 | 5% | 雪球 fund_individual_basic_info_xq | 越老越稳 |

权重总和 1.0。原有权重微调：sharpe 0.20→0.18，annualized_return 0.12→0.10，manager_tenure 0.12→0.10，best_return 0.08→0.06，fund_size 0.10→0.08，daily_limit 0.10→0.05。

### 改动文件

1. `core/data_fetcher.py` — 新增 fetch_fund_sector_concentration() 和 fetch_fund_basic_info()
2. `core/config.py` — ScreenerConfig 新增 w_concentration/w_fee/w_age
3. `tools/fund_screener.py` — build_scores() 新增 s_concentration/s_fee/s_age，run_screener() 新增步骤获取基本面数据，输出新增行业/费率/年龄列

## 二、日常策略新增背离信号

在控制台输出中检测 3 类背离：

| 背离类型 | 触发条件 | 含义 |
|---------|---------|------|
| 科技股背离 | QQQ/SPY 低于 MA200 超 8% 且大盘 60 日涨 | 科技板块跑输，大盘在涨 |
| 科技股过热 | QQQ/SPY 高于 MA200 超 12% 且大盘 60 日跌 | 科技泡沫风险 |
| 基金跑输大盘 | 基金 60 日跌超 5% 且大盘涨超 5% | 选错基金 |
| 基金逆势上涨 | 基金 60 日涨超 10% 且大盘跌超 5% | 警惕补跌 |
| 溢价追跌 | 溢价 > 3% 且基金 60 日跌 | 散户在抄底接盘 |

### 改动文件

1. `strategies/daily_strategy.py` — 关键因子输出后新增背离信号检测和输出

## 三、反微笑风控默认开启

`DEFAULT_ANTI_SMILE_GUARD` 从 False 改为 True。

### 改动文件

1. `core/config.py` — DEFAULT_ANTI_SMILE_GUARD = True

## 验证

- 选基权重 sum=1.0
- daily_strategy 运行通过，输出"背离信号：无"（当前无背离）
- 反微笑风控显示"未触发"（当前不在微笑曲线中）
