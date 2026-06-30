# 因子命名规范化 (2026-06-30)

## 背景

因子库有~47个因子分属5个来源，命名风格不一致：
- Report Heat: `avg_eps`/`avg_pe` 太模糊，不知道 avg 什么
- Report Momentum: `upgrades`/`downgrades` 无上下文
- Market: 指数因子带冗余 `index_` 前缀（factor_combine 已自动加 `market.`），宽度因子不带
- Custom/NAV: 无前缀，和市场因子混在一起时分不清来源
- Docs: 两个"五"章节编号重复

## 工作流程

1. 用 codegraph_explore 扫描全部因子定义（custom_factors/policy_mine/market_mine/report_mine）
2. 用 Grep 确认旧因子名在代码中的分布
3. 制定命名规范：`{qualifier}_{metric}` 模式
4. 逐文件修改 TypedDict + 实例化 + 注册表
5. 全局 Grep 验证无残留旧名
6. Python import 验证全部通过

## 改动表

### Report Heat 因子
| 旧名 | 新名 | 原因 |
|------|------|------|
| `avg_eps` | `eps_mean` | "avg"模糊，"mean"是标准统计命名 |
| `avg_pe` | `pe_mean` | 同上 |

### Report Momentum 因子
| 旧名 | 新名 | 原因 |
|------|------|------|
| `upgrades` | `rating_upgrades` | 明确是评级升级 |
| `downgrades` | `rating_downgrades` | 同上 |
| `new_coverage` | `new_coverage_count` | 与其他count字段一致 |
| `consensus_stocks` | `consensus_count` | 更简洁 |
| `total_stocks` | `coverage_count` | 更准确 |

### Market 因子
| 旧名 | 新名 | 原因 |
|------|------|------|
| `index_momentum_5d` | `momentum_5d` | factor_combine已加`market.`前缀，去掉冗余`index_` |
| `index_momentum_20d` | `momentum_20d` | 同上 |
| `index_volatility_20d` | `volatility_20d` | 同上 |
| `index_volume_chg` | `volume_chg` | 同上 |
| `index_max_drawdown_20d` | `max_drawdown_20d` | 同上 |
| `avg_pct_chg` | `pct_chg_mean` | 与eps_mean一致 |
| `rsi_14` | `market_rsi` | 14是实现细节 |

### Custom/NAV 因子
| 旧名 | 新名 | 原因 |
|------|------|------|
| `dd_recovery_quality` | `nav_dd_recovery` | 加nav前缀标识来源 |
| `tail_risk_adj_return` | `nav_tail_adj_return` | 同上 |
| `up_down_capture` | `nav_updown_capture` | 同上 |
| `drawdown_pattern` | `nav_dd_pattern` | 同上 |
| `rolling_consistency` | `nav_consistency` | 同上 |
| `calmar_2y` | `nav_calmar_2y` | 同上 |
| `max_recovery_days` | `nav_recovery_days` | 同上 |
| `nav_skewness` | 不变 | 已有nav前缀 |

## 改动文件（7个）

| 文件 | 改动内容 |
|------|----------|
| `core/schemas.py` | DailyReportHeat: avg_eps→eps_mean, avg_pe→pe_mean; SectorReportDensity: 同; MarketFactor: 去index_前缀, avg_pct_chg→pct_chg_mean, rsi_14→market_rsi |
| `scripts/market_mine.py` | MarketFactor实例化4处 + print_stats字段引用 + 注释 |
| `scripts/report_mine.py` | build_daily_heat + build_sector_density + build_report_momentum + save_all + print_stats 共12处 |
| `scripts/report_fetch.py` | DailyReportHeat实例化2处 + SectorReportDensity实例化1处 |
| `scripts/custom_factors.py` | CUSTOM_FACTORS注册表8个key + docstring |
| `docs/factor_library.md` | 全部因子名 + 修复重复章节编号(两个"五") + 新增NAV因子章节(第八节) + 因子总数更新(~47→~55) |
| `docs/data_dictionary.md` | 热力/密度/行情因子字段名共12处 |

## 文档章节编号修复

原文档有两个"五"章节，修正后：
- 五、市场行情因子
- 六、研报评分规则（原第二个"五"）
- 七、因子统计（原"六"）
- 八、NAV自定义因子（**新增**，8个因子）
- 九、因子与广度法则（原"七"）

## 未改动的文件

- `scripts/factor_combine.py` — 自动从目录名加前缀（`policy.`, `heat.`, `momentum.`, `market.`），无需改
- `scripts/pool_ic_test.py` — `rolling_calmar_2y` 是局部变量，非因子注册表ID
- `scripts/alphalens_ic.py` — 同上
- `tests/test_policy_mine.py` — 不涉及因子名

## 待办

- 已有JSON数据文件（`factor/daily/` 下）使用旧字段名，需重新运行挖掘脚本生成：
  - `python scripts/market_mine.py`
  - `python scripts/report_mine.py`
