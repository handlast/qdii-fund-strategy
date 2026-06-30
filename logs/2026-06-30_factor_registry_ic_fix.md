# 2026-06-30 统一因子注册表 + IC脚本修复 + 政策池增强 + 消除存活偏差

## 新增
- `core/factor_registry.py` — 统一因子注册表，汇总9个来源474个因子
  - `FactorDef` dataclass：name/source/direction/computation/category/mean_ic/icir/positive_pct
  - `build_registry()` — 自动从所有来源注册因子
  - `get_registry()` — 单例访问
  - 查询工具：`factors_by_source()`, `factors_by_category()`, `top_ic_factors()`, `direction_map()`
  - CLI：`python -m core.factor_registry` 打印汇总表

## 修复
- `scripts/ic_all_sources.py`：
  - **alphalens IC 返回 0** — alphalens 0.4.6 对月频数据有频率推断bug（`compute_forward_returns` 设置freq时崩溃），改用 `ic_panel_spearman()` 手动计算面板IC
  - **custom_factors 调用签名错误** — `compute_custom_factors(nav_arr)` 改为 `compute_custom_factors(sub_df, dt)`，原调用被 try/except 静默吞掉
  - **截面阈值过高** — `len(ics) >= 5` 改为 `>= 3`，月频+前瞻天数会损失尾部月份
  - **市场级占位符过滤** — 面板IC计算时跳过 `"_m"` 代码

## 增强
- `scripts/policy_pool_backtest.py`（#5 增强政策池）：
  - **基金质量筛选** — `compute_fund_quality_score()` 用6个NAV因子加权评分（sharpe/calmar/max_dd/volatility/consistency/ann_ret）
  - **行业密度信号** — `load_sector_density_signals()` 从 sector_density JSON 提取 heat_7d 作为行业热度
  - **增强活跃行业** — `get_enhanced_active_sectors()` 政策信号 + 行业密度联合判断
  - **质量筛选参数** — `--top-pct 0.5` 只保留质量分前50%的基金
  - 效果：平均超额 +3.19% → +5.73%，胜率 50% → 83%

- `scripts/selection_backtest.py`（#3 消除存活偏差）：
  - **移除在线API依赖** — 删除 `fetch_universe()`/`fetch_nav()`/`fetch_all_nav()`（akshare在线拉取+随机抽样）
  - **改用本地NAV数据** — `load_local_universe()` 从 `data/historical/nav/*.csv` 加载，所有有足够历史的基金都参与
  - **消除存活偏差** — 不随机抽样，不依赖当前在线基金列表，1963只基金 vs 原来50只
  - **加入交易成本** — `cost_bps` 参数（默认20bps=0.2%），换仓时扣除申购/赎回费
  - **效果** — 269个换仓期，策略累计1382.3% vs 基准630.9%，2.1σ显著

- `scripts/policy_pool_backtest.py`（#4 加入交易成本）：
  - **交易成本参数** — `--cost-bps 20` 默认20bps，可配置
  - **换仓成本计算** — 跟踪上月动态池，计算换手率，按比例扣除成本
  - **单位修复** — 返回值统一为百分比单位（原来小数/百分比混用导致符号错误）

## 影响
- IC测试从27个因子扩展到64个（30 NAV + 8 custom + 26 JSON因子）
- NAV因子panel IC正常计算（如 tail_ratio=0.073, mom_1m=0.181）
- 政策池回测增强：质量筛选+行业密度信号，超额收益提升80%
- 选基回测消除存活偏差：1963只基金，269个换仓期，2.1σ显著
- 两个回测都加入交易成本：默认20bps，可配置

- `scripts/unified_backtest.py`（#1 连接三框架）：
  - **统一策略** — 政策信号选行业 × NAV因子选基 × 市场状态调仓
  - **信号融合** — `get_policy_sectors()` + `get_density_sectors()` 联合判断活跃行业
  - **质量评分** — `compute_quality_score()` 6因子加权
  - **市场状态** — `classify_market_regime()` 基于60日收益+波动，normal/strong_bull/panic三档
  - **仓位调节** — normal=100%, strong_bull=70%, panic=30%
  - **四策略对比** — 统一 vs 纯选基 vs 纯政策池 vs 基准
  - **效果** — 统一+99.3% vs 基准+15.7%，83%胜率

## 影响
- IC测试从27个因子扩展到64个（30 NAV + 8 custom + 26 JSON因子）
- NAV因子panel IC正常计算（如 tail_ratio=0.073, mom_1m=0.181）
- 政策池回测增强：质量筛选+行业密度信号，超额收益提升80%
- 选基回测消除存活偏差：1963只基金，269个换仓期，2.1σ显著
- 两个回测都加入交易成本：默认20bps，可配置
- 统一回测连接三框架：+99.3% vs 基准+15.7%，83%胜率

## 回测框架稳定性修复

- `scripts/_backtest_common.py`（新增）— 三脚本公共逻辑抽取
  - 常量：`QDII_KEYWORDS`, `FUND_SECTOR_KEYWORDS`, `QUALITY_WEIGHTS`, `NAV_DIR`
  - 函数：`load_universe()`, `load_nav()`, `classify_fund_sector()`, `get_monthly_return()`, `month_end()`
  - **质量评分归一化** — `compute_quality_score_raw()` 返回原始加权和，`compute_quality_scores_normalized()` 做截面百分位归一化（0-1）
  - 消除三个脚本间的代码重复，修一个=修全部

- `scripts/unified_backtest.py`：
  - 导入共享模块，删除本地重复实现
  - **质量评分归一化** — `compute_quality_score` 替换为 `compute_quality_scores_normalized`，截面内0-1可比
  - **月末日期** — `pd.Timestamp(f"{year}-{month:02d}-28")` 替换为 `month_end(year, month)`
  - 修复 `classify_market_regime` 重复docstring

- `scripts/policy_pool_backtest.py`：
  - 导入共享模块，删除本地重复实现（`compute_fund_quality_score`/`load_universe`/`load_nav`/`classify_fund_sector`/`get_monthly_return`）
  - **质量评分归一化** — 同上
  - **月末日期** — 同上
  - 默认评分从 `-999` 改为 `-1.0`（适配归一化后的分值范围）

- `scripts/selection_backtest.py`：
  - `NAV_DIR` 改为从 `_backtest_common` 导入
