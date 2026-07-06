# QDII 基金动态定投系统

基于宏观信号的 QDII 基金动态定投策略，含选基、每日策略、做T、组合汇总、结汇跟踪。

## 模块

| 模块 | 文件 | 功能 |
|------|------|------|
| `core/` | `config.py` | 全局配置：权重、阈值、基金列表 |
| | `utils.py` | 共享工具：缓存数据获取、评分函数、风险指标 |
| `strategies/` | `daily_strategy.py` | 每日策略引擎：回测、评分、动态金额、暂停逻辑 |
| | `position_tracker.py` | 做T策略：低买高卖、手续费FIFO、止盈止损、持仓账本 |
| `tools/` | `fund_screener.py` | QDII 选基：Sharpe/Calmar/经理/规模综合筛选 |
| | `fx_tracker.py` | 结汇跟踪：USD/CNY 分位分析，结汇时机建议 |
| 根目录 | `portfolio.py` | 组合汇总入口：读取各基金建议，输出组合级别建议 |

## 快速开始

```bash
# 每日策略（单只基金）
python strategies\daily_strategy.py --fund 012922 --fixed 10

# 做T策略（不限额基金，如国富021842）
python strategies\position_tracker.py --fund 021842 --score 32.5 --nav 7.85
python strategies\position_tracker.py --fund 021842 --score 32.5 --nav 7.85 --execute  # 实际记录

# 选基
python tools\fund_screener.py --top 10 --category 混合

# 组合汇总
python portfolio.py

# 结汇分析
python tools\fx_tracker.py --budget 5000
```

## 批处理

```bash
# 跑完整组合（两只基金 + 汇总）
run_portfolio_daily.bat
```

## 项目结构

```
├── core/                    # 共享基础设施
│   ├── config.py            # 全局配置
│   └── utils.py             # 缓存、评分、风险指标
├── strategies/              # 策略引擎
│   ├── daily_strategy.py    # 每日定投策略
│   └── position_tracker.py  # 做T策略与持仓管理
├── tools/                   # 分析工具
│   ├── fund_screener.py     # QDII 选基
│   └── fx_tracker.py        # 结汇跟踪
├── scripts/                 # 调试/探针工具
├── docs/                    # 文档
│   ├── README.md            # 本文件：项目概览
│   ├── data_dictionary.md   # 内部数据字典（pipeline/factor/DB/positions）
│   ├── raw_data_dictionary.md # 原始数据字段注册表（data/raw/ 全部接口）
│   ├── factor_library.md    # 因子库（~25个因子，5个信号类型）
│   └── daily_strategy_manual.md # 策略手册（每日策略/做T/选基/风控）
├── portfolio.py             # 组合汇总入口
├── run_*.bat                # 批处理脚本
├── data/                    # 缓存数据（gitignore）
│   └── positions/           # 持仓账本
├── results/                 # 输出结果（gitignore）
└── _libs/                   # 本地库（gitignore）
```

## 防过拟合

- 信号全部使用 `shift(lag_days)` 确保无未来函数
- `pd.merge_asof` 统一使用 `direction="backward"`
- 回测支持 train/val/test 三段分割
- 参数优化使用保守搜索空间
