# QDII 基金动态定投系统说明书

## 1. 系统概述

`strategies/daily_strategy.py` 是核心策略引擎，负责基金定投回测和每日建议生成。系统还包括做T策略（`strategies/position_tracker.py`）、选基（`tools/fund_screener.py`）、组合汇总（`portfolio.py`）、结汇跟踪（`tools/fx_tracker.py`）等模块。共享配置在 `core/config.py`，工具函数在 `core/utils.py`。

它的目标不是“预测涨跌”，而是：

1. 把基金净值、市场环境、汇率、估值、宽度、信用利差等历史数据拼起来。
2. 用一组只依赖历史数据的规则打分。
3. 把分数映射成每日建议金额。
4. 再叠加基金申购状态、接口限额、最低申购额、暂停策略，得到最终可执行金额。
5. 输出回测结果、参数寻优结果、今日建议金额、风险报警。

当前这个项目里，它主要服务两只基金：

- `012922` 易方达全球精选混合，主仓，接口日限额按 `20` 元。
- `021842` 国富全球科技互联混合，辅仓，接口日限额按 `100` 元。

## 2. 核心目的

这个脚本想解决的不是“买不买”的抽象问题，而是下面四件事：

1. 在不突破申购限额的前提下，给出每日可执行金额。
2. 用历史数据做动态定投，而不是每天机械固定买同样金额。
3. 在行情弱、回撤深、趋势差时，自动压低金额或暂停。
4. 通过训练/验证/未参与寻优区间，尽量减少过拟合和未来函数。

## 3. 调用链总览

入口是 `main()`。

### 3.1 入口

`main()` -> `parse_args()`

先解析命令行参数，再构造 `BacktestConfig`。

### 3.2 数据获取

`main()` 里会做这些事：

1. `fetch_fund_nav_from_akshare()`  
   获取基金历史净值。
2. `fetch_market_data()`  
   获取或合并市场代理数据。
3. `fetch_fund_purchase_status_from_csv()` / `fetch_fund_purchase_status()`  
   获取基金申购状态、购买起点、日累计限定金额。
4. `apply_purchase_limit_override()`  
   把当前项目明确写死的实操限额套上去。
5. `add_market_indicators()`  
   在市场数据上补充趋势、回撤、宽度、波动等指标。

### 3.3 打分与风控

`prepare_scored_for_config()` 会串起：

1. `compute_indicators()`  
   从基金净值计算历史分位、回撤、动量、波动率。
2. `compute_score()`  
   把基金自身指标和市场指标合成 0-100 分。
3. `build_execution_score()`  
   把评分整体向后平移，避免当天数据当天决策。
4. `build_anti_smile_guard()`  
   检查是否还处于“下跌通道未企稳”。
5. `pause_dynamic_amounts()`  
   低分连续确认后暂停；如果触发防微笑风控，就压低到最低额或暂停。

### 3.4 回测与对比

`run_backtest()` 会同时跑四类策略：

1. 固定金额。
2. 等预算固定金额。
3. 动态定投。
4. 低分暂停动态。

它内部调用 `run_strategy()`，再由 `performance_metrics()` 计算：

- 总收益率
- XIRR
- 时间加权收益率
- 年化收益率
- 年化波动率
- Sharpe
- 最大回撤
- Calmar
- 胜率
- 资金利用率

### 3.5 寻优

当传 `--optimize` 时，`main()` 会调用：

1. `run_parameter_optimization()`
2. `save_optimization_results()`
3. `build_holdout_comparison()`
4. `save_holdout_comparison_results()`

寻优不是无约束暴力扫参，而是：

- 只在保守网格里搜。
- 用训练 / 验证 / 未参与寻优三段切分。
- 最终看验证集排名。
- 再用未参与寻优区间检验鲁棒性。

## 4. 数据都从哪里来

### 4.1 基金净值

来自 AkShare 的基金开放式基金接口。

作用：

- 计算基金自身回撤、动量、波动率。
- 作为定投回测的主时间序列。

### 4.2 市场环境

`fetch_market_data()` 会按可用性依次尝试：

- 本地 CSV
- AkShare
- FRED
- yfinance
- Stooq
- 集思录 QDII 溢价
- Shiller 估值数据

它会合并这些数据，形成：

- `sp500_close`
- `vix_close`
- `us10y_yield`
- `us10y_real_yield`
- `hy_credit_spread`
- `usdcny`
- `dxy_close`
- `qqq_close`
- `spy_close`
- `rsp_close`
- 宽度指标
- QDII 溢价

### 4.3 申购状态

来自：

- 本地申购状态 CSV
- 或 AkShare 基金申购状态接口

它决定：

- 是否可买
- 最低申购额
- 日累计限定金额
- 实际可执行金额

## 5. 评分原理

### 5.1 基金自身评分

`compute_indicators()` 会从基金净值算这些东西：

- 历史分位
- 滚动回撤
- 20 / 60 / 120 日动量
- 20 / 60 日波动率

这些再汇成 `fund_nav_score`。

### 5.2 市场评分

`add_market_indicators()` 会先算：

- SP500 回撤
- SP500 20 / 60 / 120 日动量
- MA200 偏离
- MA50/MA200 走势差
- RSI
- 布林带位置
- ATR
- 成交量和资金流
- 宽度指标
- QQQ/SPY 相对强弱
- 风险偏好
- 汇率和美元周期
- 估值和利率

这些再形成多个子分数，例如：

- `price_position_score`
- `trend_score`
- `kline_score`
- `flow_score`
- `vix_risk_score`
- `valuation_rate_score`
- `real_rate_score`
- `currency_score`
- `growth_relative_score`
- `market_width_score`
- `fund_premium_score`

### 5.3 综合评分

`compute_score()` 会把这些子分数按不同市场状态加权，生成 0-100 的综合评分 `score`。

它还会先判断市场状态：

- `panic`
- `strong_bull`
- `normal`

这个状态机用到了回撤、MA200 偏离、VIX、信用利差，并且带滞回，避免在阈值边缘来回跳。

## 6. 怎么避免未来函数

这个脚本最重要的约束之一是：只用“当时已知”的数据。

主要做了三层处理：

1. `apply_availability_lag()`  
   所有市场数据按可见性滞后处理。
2. `build_execution_score()`  
   执行评分整体 `shift()`，默认至少滞后 1 个交易日。
3. `build_anti_smile_guard()`  
   防微笑风控也只看滞后后的历史指标，不看当天尚未确认的数据。

所以，脚本默认不是“今天收盘知道今天答案再下单”，而是“用已经确认的数据给下一次动作建议”。

## 7. 暂停和防微笑原理

### 7.1 低分暂停

`pause_dynamic_amounts()` 的逻辑是：

1. 如果执行评分连续低于 `pause_threshold` 达到 `pause_confirm_days`，进入暂停。
2. 进入暂停后，只有评分恢复到 `resume_threshold` 才解除。
3. 暂停解除后，先回到最低额或正常动态，视分数而定。

### 7.2 防微笑曲线

`build_anti_smile_guard()` 处理的是“左侧补仓风险”。

它关注的不是一天跌没跌，而是：

- 基金是否已经明显回撤
- 基金中短期动量是否还在下行
- 市场是否还在 200 日线下方
- 市场趋势分是否仍弱
- 纳指代理是否还在走弱

如果这些条件同时满足，脚本会认为“还没真正企稳”。

触发后有两种动作：

- `min`：压到最低额
- `pause`：直接暂停

当前这套配置里：

- 易方达用 `min`
- 国富用 `pause`

## 8. 回测里比较了什么

`run_backtest()` 会比较四个策略：

1. 固定买
2. 等预算固定买
3. 动态买
4. 低分暂停动态

目的不是找“看起来最赚”的单点参数，而是看：

- 收益
- 波动
- 最大回撤
- Calmar
- XIRR
- 资金利用率

这能看出：

- 是不是只是靠少买把 XIRR 做高了
- 是不是回撤更小但收益也丢得太多
- 是不是暂停策略真的比动态更稳

## 9. 参数寻优怎么做

`run_parameter_optimization()` 只在保守网格里搜：

- `rolling_percentile_window`
- `drawdown_window`
- `signal_lag_days`
- `pause_threshold`
- `pause_confirm_days`

它不会放开去搜非常极端的参数。

原因很直接：

1. 防止过拟合。
2. 防止把规则调成历史特化。
3. 保持每日建议长期可用。

### 9.1 寻优目标

- `balanced`：收益风险均衡
- `stable`：更偏稳健，惩罚过高资金暴露

国富当前用的是 `stable`，因为它是辅仓。

### 9.2 训练 / 验证 / 未参与寻优

脚本不是只看训练集。

它会把历史切成三段：

- 训练集
- 验证集
- holdout（未参与寻优）

真正选参数看验证集，holdout 只做事后检验。

## 10. 输出了哪些文件

每次运行会写到 `results/`：

- `*_summary.csv`  
  各策略汇总指标
- `*_daily_backtest.csv`  
  每日回测序列
- `*_daily_suggestion.csv`  
  每日建议明细
- `*_latest_recommendation.csv`  
  最新一行建议
- `*_today_buy_amount.csv`  
  给日常看板用的简表
- `*_risk_alerts.csv`  
  风险报警
- `*_optimization.csv`  
  参数寻优结果
- `*_holdout_comparison.csv`  
  未参与寻优区间对比
- `portfolio_today_recommendation.csv`  
  两只基金的组合调度汇总

做T策略输出（`position_tracker.py`）：

- `data/positions/{fund_code}_ledger.csv`  
  持仓交易账本（每笔买入/卖出记录）
- `data/positions/{fund_code}_position.csv`  
  当前持仓快照
- `results/{fund_code}_t_recommendation.csv`  
  最新做T建议
- `results/{fund_code}_position_history.csv`  
  持仓历史明细

## 11. 每天你应该看什么

最直接看这几个：

1. `results/yfd_global_growth_c_012922_today_buy_amount.csv`
2. `results/guofu_global_tech_021842_today_buy_amount.csv`
3. `results/portfolio_today_recommendation.csv`
4. `results/021842_t_recommendation.csv`（做T建议）

你要重点看这些列：

- `primary_buy_amount`
- `interface_purchase_limit`
- `effective_purchase_limit`
- `pause_state`
- `pause_reason`
- `anti_smile_guard_active`
- `anti_smile_guard_reason`
- `execution_reason`

## 12. 当前这个项目的运行方式

### 12.1 每日定投流程

三个 bat：

- `run_yfd_012922.bat` — 单独跑易方达
- `run_guofu_021842.bat` — 单独跑国富
- `run_portfolio_daily.bat` — 组合汇总

### 12.2 做T策略（不限额基金）

`position_tracker.py` 用于国富等限额较高的基金，执行低买高卖的做T操作：

```bash
# 查看建议（不记录）
python position_tracker.py --fund 021842 --score 32.5 --nav 7.85

# 实际执行交易
python position_tracker.py --fund 021842 --score 32.5 --nav 7.85 --execute
```

做T逻辑：
- 评分 < 35：低位加仓
- 评分 > 65：高估减仓 30%
- 浮盈 > 8%：止盈卖出一半
- 浮亏 > 12%：止损清仓

持仓账本存在 `data/positions/{fund_code}_ledger.csv`，自动记录每笔交易和手续费（FIFO 法计算赎回费率）。

## 13. 你可以把它理解成什么

它本质上是一个“有纪律的定投决策器”：

- 不是交易下单器
- 不是预测器
- 也不是无限寻优器

它做的是：

1. 把历史数据整理成可解释分数。
2. 把分数转成每日建议金额。
3. 用限额和暂停规则把建议变成可执行金额。
4. 用回测和 holdout 检查规则是否太激进。

## 14. 运行流程图

### 14.1 单基金运行流程

```text
命令行 / bat
  |
  v
parse_args()
  |
  v
BacktestConfig
  |
  +--> fetch_fund_nav_from_akshare()
  |       获取基金历史净值
  |
  +--> fetch_market_data()
  |       获取 SP500 / VIX / 汇率 / DXY / 美债 / 信用利差 / ETF / Shiller 等
  |
  +--> fetch_fund_purchase_status()
  |       获取申购状态、购买起点、接口限额
  |
  v
apply_purchase_limit_override()
  |
  v
add_market_indicators()
  |
  v
compute_indicators()
  |
  v
compute_score()
  |
  v
build_execution_score()
  |
  v
build_anti_smile_guard()
  |
  v
pause_dynamic_amounts()
  |
  v
run_backtest()
  |
  v
save_outputs()
  |
  v
results/*.csv
```

### 14.2 组合每日运行流程

```text
run_portfolio_daily.bat
  |
  +--> run_yfd_012922.bat
  |       先跑易方达，主仓优先
  |
  +--> 等待 5 秒
  |
  +--> run_guofu_021842.bat
  |       再跑国富，辅仓
  |
  +--> portfolio.py
          汇总两只基金今日建议
```

### 14.3 做T策略流程

```text
position_tracker.py --fund 021842 --score X --nav Y
  |
  v
加载持仓账本 (data/positions/021842_ledger.csv)
  |
  v
计算当前持仓：份额、成本、均价
  |
  v
判断信号：
  - 浮亏 > 12%  → 止损清仓
  - 浮盈 > 8%   → 止盈卖出一半
  - 评分 > 65   → 高估减仓 30%
  - 评分 < 35   → 低位加仓
  - 其他        → 持有不动
  |
  v
输出建议 (dry-run) 或记录交易 (--execute)
```

### 14.4 寻优流程

```text
开启 --optimize
  |
  v
生成保守参数网格
  |
  v
每组参数重新计算评分和暂停状态
  |
  v
切分训练 / 验证 / holdout
  |
  v
验证集排序选第一名
  |
  v
holdout 只做检验，不参与选参
  |
  v
保存 optimization.csv 和 holdout_comparison.csv
```

## 15. 关键输出字段字典

### 15.1 `portfolio_today_recommendation.csv`

这是最适合每天看的组合汇总文件。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `priority` | 调度优先级 | `1` 是易方达，优先级更高 |
| `fund_code` | 基金代码 | `012922` 或 `021842` |
| `fund_name` | 基金名称 | 用来确认是不是对应基金 |
| `role` | 组合角色 | 主仓或辅仓 |
| `date` | 最新净值日期 | 注意两个 QDII 基金日期可能不同 |
| `action` | 今日动作 | 最直观的一列，例如 `买入 13 元` |
| `primary_strategy` | 当前采用的主策略 | 易方达通常是动态，国富通常是低分暂停动态 |
| `primary_model_amount` | 主策略模型建议金额 | 未经过最终解释前的模型值 |
| `primary_buy_amount` | 主策略实际可买金额 | 每天最该执行的金额 |
| `dynamic_buy_amount` | 动态策略实际金额 | 不考虑低分暂停时的参考金额 |
| `pause_buy_amount` | 暂停动态策略实际金额 | 考虑暂停后的参考金额 |
| `pause_state` | 暂停状态 | `正常动态`、`最低额`、`暂停`、`防微笑暂停` 等 |
| `pause_reason` | 暂停或最低额原因 | 解释为什么不是正常动态金额 |
| `anti_smile_guard_active` | 防微笑风控是否触发 | `True` 表示仍认为下跌通道未企稳 |
| `anti_smile_guard_reason` | 防微笑触发原因 | 例如基金回撤、趋势分低、低于 200 日线 |
| `interface_purchase_limit` | 接口返回的申购限额 | 接口本身识别出的限额 |
| `effective_purchase_limit` | 实操限额 | 脚本实际用于截断金额的限额 |
| `purchase_limit_source` | 限额来源 | 接口或命令行覆盖 |
| `execution_reason` | 执行解释 | 是否可买、是否被限额截断、是否低于购买起点 |

### 15.2 `*_today_buy_amount.csv`

这是单只基金的最新建议文件。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `date` | 最新净值日期 | QDII 可能比今天晚一到两个交易日 |
| `recommended_strategy` | 推荐策略显示名 | 给人看的策略名 |
| `recommended_amount` | 推荐金额 | 与主策略相关，但优先看 `primary_buy_amount` |
| `alternate_amount` | 备选策略金额 | 对比主策略保守或激进程度 |
| `primary_strategy_name` | 主策略名 | 当前实际采用的主策略 |
| `primary_model_amount` | 主策略模型金额 | 未经申购状态解释前的金额 |
| `primary_buy_amount` | 主策略实际可买金额 | 单基金每天最该看的一列 |
| `dynamic_model_amount` | 动态策略模型金额 | 由执行评分直接映射出来 |
| `dynamic_buy_amount` | 动态策略实际金额 | 被申购状态和限额处理后的金额 |
| `pause_model_amount` | 暂停策略模型金额 | 加入低分暂停和防微笑后的金额 |
| `pause_buy_amount` | 暂停策略实际金额 | 暂停策略最终可执行金额 |
| `cash_budget` | 回测预算 | 用于回测资金利用率和预算约束 |
| `pause_state` | 暂停状态 | 判断是否正常、最低额、暂停 |
| `pause_reason` | 暂停原因 | 判断是否因为低分、未恢复、还是防微笑 |
| `anti_smile_guard_active` | 防微笑是否触发 | `True` 时说明还没确认企稳 |
| `anti_smile_guard_reason` | 防微笑原因 | 解释触发依据 |
| `score` | 当期综合评分 | 当期数据算出的分数 |
| `execution_score` | 执行评分 | 已滞后的分数，真正用于算金额 |
| `score_regime` | 带滞回市场状态 | `normal`、`panic`、`strong_bull` |
| `score_regime_raw` | 瞬时市场状态 | 没经过滞回或更敏感的状态 |
| `rolling_percentile_window` | 分位窗口 | 当前参数 |
| `drawdown_window` | 回撤窗口 | 当前参数 |
| `signal_lag_days` | 综合信号滞后天数 | 避免未来函数 |
| `pause_threshold` | 暂停阈值 | 连续低于它会进入暂停 |
| `pause_confirm_days` | 暂停确认天数 | 连续几天低分才暂停 |
| `anti_smile_guard` | 是否启用防微笑 | `True` 表示启用 |
| `anti_smile_action` | 防微笑动作 | `min` 是最低额，`pause` 是暂停 |
| `anti_smile_min_drawdown` | 防微笑回撤阈值 | 例如 `-0.08` 表示约 8% 回撤触发检查 |
| `anti_smile_trend_threshold` | 防微笑趋势弱阈值 | 趋势分低于该值会偏保守 |
| `anti_smile_resume_trend` | 防微笑解除趋势阈值 | 趋势分恢复到该值附近才认为改善 |
| `score_fixed_weights` | 静态权重评分 | 不切换市场状态时的参考分 |
| `nav` | 单位净值 | 最新净值 |
| `interface_purchase_limit` | 接口申购限额 | 接口识别值 |
| `effective_purchase_limit` | 实操申购限额 | 实际截断金额用这个 |
| `purchase_limit_source` | 限额来源 | 命令行覆盖或接口 |
| `execution_reason` | 主策略执行原因 | 最终为什么买这个金额 |
| `is_purchasable` | 是否可买 | `False` 时不应买 |
| `blocked_by_purchase_status` | 是否被申购状态挡住 | 例如暂停申购 |
| `blocked_by_min_purchase` | 是否低于购买起点 | 低于最低申购额时金额变 0 |
| `capped_by_daily_limit` | 是否被日限额截断 | `True` 表示模型值超过限额 |
| `dynamic_execution_reason` | 动态策略执行解释 | 动态策略的申购状态解释 |
| `pause_execution_reason` | 暂停策略执行解释 | 暂停策略的申购状态解释 |

### 15.3 `*_daily_suggestion.csv`

这是单基金每日历史建议明细，字段很多，适合复盘。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `date` | 日期 | 每行一个基金净值日期 |
| `nav` | 单位净值 | 回测买入价格用它 |
| `score` | 综合评分 | 当期评分 |
| `execution_score` / `执行评分_滞后` | 执行评分 | 真正用于决策的滞后评分 |
| `fund_nav_score` | 基金自身净值分 | 低位、回撤、动量、波动综合 |
| `price_position_score` | 市场价格位置分 | 市场越低位通常分越高 |
| `trend_score` | 市场趋势分 | 趋势差时分低 |
| `kline_score` | 技术形态分 | RSI、布林、ATR 等 |
| `flow_score` | 量价资金分 | 成交量、MFI、CMF 等 |
| `risk_appetite_score` | 风险偏好分 | VIX 和信用利差综合 |
| `valuation_rate_score` | 估值利率分 | PE、CAPE、美债收益率等 |
| `real_rate_score` | 实际利率分 | TIPS 实际利率相关 |
| `currency_score` | 汇率分 | USDCNY 和 DXY 周期 |
| `growth_relative_score` | 成长相对强弱 | QQQ/SPY 相关 |
| `market_width_score` | 市场宽度分 | RSP/SPY、广度指标等 |
| `fund_premium_score` | QDII 溢价分 | 溢价高则不利 |
| `score_weight_*` | 当前权重 | 解释不同市场状态下权重变化 |
| `drawdown` | 基金滚动回撤 | 判断基金自身风险 |
| `all_time_drawdown` | 基金历史高点回撤 | 判断长期水位 |
| `market_drawdown_252` | 市场 252 日回撤 | 判断市场大环境 |
| `market_ma200_deviation` | 市场相对 MA200 偏离 | 防微笑和趋势判断会用 |
| `market_momentum_*` | 市场动量 | 20/60/120 日趋势 |
| `momentum_*` | 基金动量 | 20/60/120 日基金净值动量 |
| `volatility_*` | 基金波动率 | 风险惩罚使用 |
| `anti_smile_guard_active` | 防微笑是否触发 | 复盘哪些天因下跌通道被压低 |
| `anti_smile_guard_reason` | 防微笑原因 | 具体解释 |
| `pause_dynamic_amount` | 暂停动态模型金额 | 申购限额处理前 |
| `pause_state` / `暂停状态` | 暂停状态 | 中文列更方便查看 |
| `pause_reason` / `暂停原因` | 暂停原因 | 中文列更方便查看 |
| `模型建议金额_QDII保守10_20` | 动态模型金额 | 未截断 |
| `建议金额_QDII保守10_20` | 动态实际金额 | 最后一行会被申购限额处理 |
| `模型建议金额_低分暂停动态` | 暂停策略模型金额 | 未截断 |
| `建议金额_低分暂停动态` | 暂停策略实际金额 | 最后一行会被申购限额处理 |
| `申购状态` | 基金是否开放申购 | 最后一行有效 |
| `购买起点` | 最低申购额 | 低于它会变 0 |
| `接口日累计限定金额` | 接口限额 | 接口返回 |
| `实操日累计限定金额` | 实操限额 | 实际截断用 |
| `申购限额来源` | 限额来源 | 接口或命令行覆盖 |

### 15.4 `*_summary.csv`

这是策略级回测汇总。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `策略` | 策略名称 | 固定、等预算固定、动态、暂停动态 |
| `投入本金` | 回测期间累计投入 | 看资金使用量 |
| `期末市值` | 回测期末持仓市值 | 投入后的最终市值 |
| `总收益率` | 期末市值 / 投入本金 - 1 | 受资金流影响 |
| `XIRR` | 资金流内部收益率 | 定投更适合看这个 |
| `时间加权收益率` | 不受新增投入扭曲的组合收益 | 用于和标的走势比较 |
| `年化收益率` | 年化后的时间加权收益 | 长周期参考 |
| `年化波动率` | 波动风险 | 越低越稳 |
| `Sharpe` | 收益/波动比 | 越高越好，但不是唯一标准 |
| `最大回撤` | 历史最大回撤 | 求稳时重点看 |
| `Calmar` | 年化收益 / 最大回撤 | 当前脚本把它当收益风险比 |
| `胜率` | 日收益为正比例 | 参考价值有限 |
| `标的同期收益率` | 基金净值本身同期收益 | 用来对比定投效果 |
| `标的最大回撤` | 标的净值最大回撤 | 判断策略有没有改善体验 |
| `平均每日投入` | 平均每天买多少 | 判断资金消耗速度 |
| `最大单日投入` | 单日最大金额 | 确认是否突破预期 |
| `投入天数` | 实际买入天数 | 暂停策略会减少 |
| `资金利用率` | 实际投入 / 预算 | 太低可能错过行情，太高则暴露高 |
| `相对动态预算` | 相对动态策略投入比例 | 判断暂停少买了多少 |
| `相对标的收益率` | 策略收益率 - 标的同期收益率 | 看是否跑赢标的 |
| `收益风险比` | 当前等同 Calmar | 越高越好 |
| `是否主策略` | 当前采用策略 | 每只基金主策略只会有一行 True |

### 15.5 `*_optimization.csv`

这是参数寻优明细。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `rolling_percentile_window` | 分位窗口 | 不宜过短 |
| `drawdown_window` | 回撤窗口 | 不宜极端 |
| `signal_lag_days` | 信号滞后 | 不能为 0 才更安全 |
| `fund_nav_signal_lag_days` | 基金净值信号滞后 | QDII 默认至少 1 |
| `pause_threshold` | 暂停阈值 | 越高越容易暂停 |
| `pause_confirm_days` | 暂停确认天数 | 越大越不敏感 |
| `resume_threshold` | 恢复最低额阈值 | 暂停后恢复门槛 |
| `normal_threshold` | 恢复正常动态阈值 | 高于它才正常动态 |
| `validation_xirr` | 验证期 XIRR | 选参参考之一 |
| `validation_calmar` | 验证期 Calmar | 稳健性参考 |
| `validation_max_drawdown` | 验证期最大回撤 | 求稳重点看 |
| `validation_budget_use` | 验证期资金利用率 | 不能只靠少买刷指标 |
| `holdout_xirr` | 未参与寻优区间 XIRR | 看是否出样本失效 |
| `holdout_calmar` | 未参与寻优区间 Calmar | 看风险收益是否延续 |
| `holdout_max_drawdown` | 未参与寻优区间最大回撤 | 检查真实稳健性 |
| `objective_mode` | 寻优目标 | `balanced` 或 `stable` |
| `objective` | 排名用目标值 | 不是收益本身，是综合目标 |

### 15.6 `*_holdout_comparison.csv`

这是未参与寻优区间对比。

重点看：

- 未寻优参数和寻优参数的差距是否很大。
- 如果寻优明显好很多，但 holdout 没延续，说明过拟合风险高。
- 如果两者差别很小，说明当前参数不太依赖曲线拟合。

### 15.7 `*_risk_alerts.csv`

这是风险报警明细。

| 字段 | 含义 | 你该怎么看 |
| --- | --- | --- |
| `date` | 报警日期 | 触发风险提示的日期 |
| `alert_reasons` | 报警原因 | 基金回撤、标普回撤、纳指代理回撤 |
| `fund_drawdown` | 基金滚动回撤 | 判断基金自身压力 |
| `fund_all_time_drawdown` | 历史高点回撤 | 判断长期水位 |
| `sp500_drawdown_252` | 标普 252 日回撤 | 判断市场环境 |
| `nasdaq_proxy_drawdown_252` | 纳指代理回撤 | 科技成长风险参考 |
| `suggested_amount` | 当日建议金额 | 风险期金额变化 |
| `pause_state` | 暂停状态 | 是否进入暂停或最低额 |
| `pause_reason` | 暂停原因 | 解释风控动作 |
| `anti_smile_guard_active` | 防微笑是否触发 | 判断是否防止左侧越跌越买 |
| `anti_smile_guard_reason` | 防微笑原因 | 具体触发因子 |

## 16. 每天判断是否暂停的实际读法

不要只看 `score`。

更稳的顺序是：

1. 先看 `primary_buy_amount`。这是最终建议金额。
2. 再看 `pause_state`。如果是 `暂停` 或 `防微笑暂停`，当天不买。
3. 再看 `pause_reason`。判断是低分暂停、等待恢复，还是只是最低额。
4. 再看 `anti_smile_guard_active`。如果为 `True`，说明不是单纯低分，而是下跌通道仍未确认企稳。
5. 最后看 `execution_reason`。确认有没有被接口限额、申购状态、购买起点拦住。

## 17. 金额字段的优先级

每日实操按这个顺序看：

1. `primary_buy_amount`
2. `effective_purchase_limit`
3. `execution_reason`

不要直接按 `model_amount` 买。

原因是：

- `model_amount` 是模型建议。
- `primary_buy_amount` 已经考虑主策略。
- `effective_purchase_limit` 是接口可执行约束。
- `execution_reason` 会告诉你是否被限额截断或不可申购。

## 18. 当前两只基金的策略定位

### 18.1 易方达 `012922`

定位：

- 主仓
- 优先每日投
- 限额严格按 `20` 元

当前逻辑：

- 主策略是动态定投。
- 防微笑触发时偏向压到最低额，而不是直接停。
- 适合“每天有动作，但不追高、不盲目补跌”。

### 18.2 国富 `021842`

定位：

- 辅仓
- 无必要不投
- 限额严格按 `100` 元，但策略金额仍偏保守

当前逻辑：

- 主策略是低分暂停动态。
- 寻优目标是 `stable`。
- 防微笑触发时可以直接暂停。
- 适合“宁愿少买，也不在弱趋势里硬补仓”。

