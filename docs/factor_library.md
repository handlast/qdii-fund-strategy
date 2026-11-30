# 因子库

> 所有因子的定义、计算方式、数据来源、因子方向。
> 更新日期：2026-06-30

---

## 因子方向约定

- **↑ 正向**：值越大 = 越好（越值得持有）
- **↓ 反向**：值越小 = 越好，计算时取负号归一化

---

## 一、政策信号因子（日频）

来源：CCTV新闻 → LLM评分 → 聚合

边界：政策链路只处理政策新闻；行业研报链路独立处理 `report_heat`、
`sector_density` 和 `report_momentum`。历史文件中的 `source="研报聚合"`
仅作兼容诊断，不进入政策计数、政策分数或 `active_sectors`。两类信号如需
联合，只能在下游策略/回测中显式组合。

| 因子ID | 名称 | 计算方式 | 方向 | 数据路径 |
|--------|------|----------|------|----------|
| `policy_total_score` | 政策总分 | `Σ(adjusted_score × direction)`，仅confirmed_real | ↑ | `factor/daily/*.json` |
| `policy_composite_score` | 政策综合分 | `Σ(adjusted_score × direction × duration_weight × speed_weight)` | ↑ | 同上 |
| `policy_real_count` | 真政策数 | `count(classification == "confirmed_real")` | ↑ | 同上 |
| `policy_fake_count` | 假政策数 | `count(classification == "confirmed_fake")` | ↓ | 同上 |
| `policy_subsidy_hits` | 补贴命中 | 标题含"补贴/补助/财政支持"关键词数 | ↑ | 同上 |
| `policy_tax_hits` | 税收命中 | 标题含"减税/免税/税收优惠"关键词数 | ↑ | 同上 |
| `policy_bond_hits` | 专项债命中 | 标题含"专项债/地方债"关键词数 | ↑ | 同上 |
| `policy_soe_hits` | 国资命中 | 标题含"国企/央企/国资"关键词数 | ↑ | 同上 |
| `policy_political_hits` | 政治信号 | 标题含政治关键词数 | ↑ | 同上 |

### 周频因子

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `policy_score_7d` | 7日均分 | `mean(daily_score, 7d)` | ↑ |
| `policy_composite_7d` | 7日综合均分 | `mean(daily_composite, 7d)` | ↑ |
| `policy_real_7d` | 7日真政策均数 | `mean(daily_real_count, 7d)` | ↑ |
| `policy_momentum` | 动量 | `score_7d[-1] - score_7d[-7]` | ↑ |

### 月频因子（28天滚动）

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `policy_score_28d` | 28日均分 | `mean(score_7d, 28d)` | ↑ |
| `policy_composite_28d` | 28日综合均分 | `mean(composite_7d, 28d)` | ↑ |
| `policy_real_28d` | 28日真政策均数 | `mean(real_7d, 28d)` | ↑ |
| `policy_momentum_28d` | 28日动量 | `mean(momentum, 28d)` | ↑ |

### 关键词密度因子（日频）

来源：CCTV新闻原始内容 → 关键词匹配

数据路径：`factor/mined/keyword_factors_daily.csv`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `kw_subsidy_hits` | 补贴命中 | 标题+内容含补贴/补助/财政支持关键词数 | ↑ |
| `kw_tax_hits` | 税收命中 | 标题+内容含减税/免税/税收优惠关键词数 | ↑ |
| `kw_bond_hits` | 专项债命中 | 标题+内容含专项债/地方债关键词数 | ↑ |
| `kw_political_hits` | 政治信号 | 标题+内容含政治局/国务院/中央关键词数 | ↑ |
| `kw_monetary_hits` | 货币政策 | 标题+内容含降准/降息/MLF关键词数 | ↑ |
| `kw_regulation_hits` | 监管信号 | 标题+内容含监管/规范/整顿关键词数 | ↓ |
| `kw_reform_hits` | 改革信号 | 标题+内容含改革/开放/试点关键词数 | ↑ |
| `kw_infrastructure_hits` | 基建信号 | 标题+内容含基建/新基建关键词数 | ↑ |
| `kw_consumption_hits` | 消费信号 | 标题+内容含消费/内需关键词数 | ↑ |
| `kw_technology_hits` | 科技信号 | 标题+内容含科技/芯片/AI关键词数 | ↑ |
| `kw_energy_hits` | 能源信号 | 标题+内容含能源/新能源/碳中和关键词数 | ↑ |
| `kw_bullish_hits` | 看多词数 | 标题+内容含利好/支持/鼓励等关键词数 | ↑ |
| `kw_bearish_hits` | 看空词数 | 标题+内容含利空/限制/收紧等关键词数 | ↓ |
| `kw_sentiment_ratio` | 情绪比率 | `bullish / (bullish + bearish)` | ↑ |

### 跨日模式因子（日频）

来源：factor/daily 聚合 → 跨日计算

数据路径：`factor/mined/cross_day_factors.csv`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `policy_acceleration` | 政策加速度 | `real_count[t] - real_count[t-1]` | ↑ 加速利好 |
| `composite_momentum_7d` | 7日综合动量 | `mean(composite, 7d).diff()` | ↑ 动量增强 |
| `sector_concentration` | 行业集中度 | `1 / active_sector_count` | ↑ 集中利好 |
| `policy_streak` | 政策持续天数 | 连续有真政策的天数 | ↑ 持续性 |
| `score_volatility_7d` | 7日分数波动 | `std(total_score, 7d)` | ↓ 稳定性 |
| `real_fake_ratio` | 真假比率 | `real_count / (real + fake)` | ↑ 政策纯度 |

### 行业轮动因子（日频×行业）

来源：factor/daily active_sectors → 行业维度展开

数据路径：`factor/mined/sector_rotation_daily.csv`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `sector.present` | 当日出现 | 该行业当日是否有政策信号 | ↑ |
| `sector.streak` | 连续天数 | 该行业连续出现的天数 | ↑ 持续性 |
| `sector.is_new` | 新出现 | 该行业是否当日新出现 | ↑ 新催化 |

---

## 二、研报热力因子（日频）

来源：东方财富全市场研报API → 过滤无评级报告 → 聚合

数据路径：`factor/daily/report_heat/*.json`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `report_count` | 研报数 | `count(当日去重且有行业字段的研报)` | ↑ 机构关注度 |
| `bull_count` | 看多数 | `count(rating ∈ {买入,强烈推荐,增持,推荐})` | ↑ |
| `bear_count` | 看空数 | `count(rating ∈ {减持,卖出,回避})` | ↓ |
| `bull_ratio` | 看多比 | `bull_count / (bull_count + bear_count)` | ↑ 评级共识 |
| `eps_mean` | 平均EPS | `mean(eps) where eps > 0` | ↑ 盈利预期 |
| `pe_mean` | 平均PE | `mean(pe) where pe > 0` | ↓ 估值过高 |
| `unique_stocks` | 覆盖股票数 | `count(distinct stock_code)` | ↑ 覆盖广度 |
| `unique_brokers` | 参与券商数 | `count(distinct broker)` | ↑ 机构参与度 |
| `consensus_score` | 共识度 | `bull_ratio × ln(report_count + 1)` | ↑ 综合共识 |
| `top_sectors` | 行业Top5 | `当日研报数最多的5个行业计数` | 结构性信号 |

---

## 三、行业研报密度因子（日频）

来源：研报raw → 按行业聚合

数据路径：`factor/daily/sector_density/*.json`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `sector.report_count` | 行业研报数 | `count(该行业当日研报)` | ↑ 行业热度 |
| `sector.report_attention_surge` | 研报关注度激增 | `report_count >= max(5, 2 × 过去60个有研报日该行业日均研报数)`；历史窗口不足60日时为0 | ↑ 关注度事件 |
| `sector.report_attention_surprise` | 研报关注度异常 | `max(0, (行业研报占比 - 过去60日中位数) / (1.4826 × MAD))`，截断到10；历史不足60日为0 | ↑ 关注度异常 |
| `sector.report_attention_breadth` | 关注覆盖异常 | `stock_count / 过去60个有研报日覆盖数中位数`；历史不足60日为0 | ↑ 覆盖扩散 |
| `sector.report_attention_confirmation` | 关注度确认 | `(券商数高于历史中位数 + Top3集中度低于历史中位数) / 2`；历史不足60日为0 | ↑ 多机构确认 |
| `sector.bull_ratio` | 行业看多比 | `bull / (bull + bear)`；保留作诊断，不进入关注度排序 | 诊断 |
| `sector.eps_mean` | 行业EPS | `mean(eps) where eps > 0` | ↑ |
| `sector.pe_mean` | 行业PE | `mean(pe) where pe > 0` | ↓ |
| `sector.stock_count` | 行业覆盖股数 | `count(distinct stock_code)` | ↑ |
| `sector.heat_7d` | 行业7日热度 | `sum(report_count, 7d) / sum(all_report_count, 7d)` | ↑ 关注度趋势 |
| `sector.momentum` | 行业研报动量 | `linreg_slope(report_count, 7d)`，行业缺席日按0计 | ↑ 研报加速 |
| `sector.eps_revision` | 行业EPS修正 | `eps_mean_today - mean(eps_mean, 7d)` | ↑ 盈利上修 |
| `sector.rotation_signal` | 轮动信号 | `连续出现在Top5行业的天数` | ↑ 轮动持续性 |
| `sector.breadth` | 行业覆盖深度 | `stock_count / 当前及之前59个有研报日的滚动最大覆盖数`，不使用未来样本 | ↑ 覆盖率 |
| `sector.eps_upgrade_rate` | EPS上调率 | `EPS上调股票数 / 覆盖股票数` | ↑ 盈利修正方向 |
| `sector.new_coverage_count` | 新覆盖数 | `该行业当日首次出现的股票数` | ↑ 机构新关注 |
| `sector.broker_concentration` | 券商集中度 | `Top3券商研报数 / 该行业总研报数` | ↑ 共识强度 |
| `sector.report_share_chg` | 研报占比变化 | `占比_now - 占比_7d前` | ↑ 关注度迁移 |

---

## 四、评级动量因子（日频）

来源：同一股票近期评级变化

数据路径：`factor/daily/report_momentum/*.json`

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `rating_upgrades` | 评级升级数 | `count(当前评级分 > 前一次评级分)` | ↑ 看多动量 |
| `rating_downgrades` | 评级降级数 | `count(当前评级分 < 前一次评级分)` | ↓ 看空动量 |
| `new_coverage_count` | 新覆盖数 | `count(该股票首次被研报覆盖)` | ↑ 机构新关注 |
| `consensus_count` | 共识股票数 | `count(同一股票≥2家同时看多或看空)` | ↑ 机构共识 |
| `coverage_count` | 覆盖总股数 | `count(distinct stock_code)` | ↑ |

---

## 五、市场行情因子（日频）

来源：akshare A股日K线 + 指数行情

数据路径：`factor/daily/market/*.json`

### 指数级因子

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `momentum_5d` | 5日动量 | `(close[-1] / close[-5]) - 1` | ↑ 短期趋势 |
| `momentum_20d` | 20日动量 | `(close[-1] / close[-20]) - 1` | ↑ 中期趋势 |
| `volatility_20d` | 20日波动率 | `std(returns, 20d) × √252` | ↓ 风险 |
| `volume_chg` | 成交量变化 | `volume_today / mean(volume, 7d)` | ↑ 资金活跃 |
| `max_drawdown_20d` | 20日最大回撤 | `max((peak - trough) / peak)` | ↓ 风险 |

### 市场宽度因子（个股聚合）

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `advance_ratio` | 上涨占比 | `上涨股票数 / 总股票数` | ↑ 市场情绪 |
| `pct_chg_mean` | 平均涨跌幅 | `mean(涨跌幅)` | ↑ 市场收益 |
| `limit_up_count` | 涨停数 | `count(涨跌幅 >= 9.9%)` | ↑ 极端情绪 |
| `limit_down_count` | 跌停数 | `count(涨跌幅 <= -9.9%)` | ↓ 极端恐慌 |
| `high_turnover_count` | 高换手数 | `count(换手率 > 5%)` | ↑ 资金活跃 |

### 技术因子（个股聚合）

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `pct_above_ma20` | 均线上方占比 | `close > MA20的股票数 / 总数` | ↑ 市场宽度 |
| `volume_price_div` | 量价背离 | `上涨股均量 / 下跌股均量` | ↑ 资金方向 |
| `market_rsi` | 市场RSI | `mean(各股14日RSI)` | ↓ 超买/↑ 超卖 |

---

## 六、研报评分规则

### 6.1 评级评分

```
评级 → 分数映射:
  买入/强烈推荐 = +3
  推荐/增持     = +2
  中性/观望     = +1
  减持/回避     = -1
  卖出          = -2
```

### 6.2 研报综合评分

```
score = (bullish_count - bearish_count) + rating_adjustment + eps_adjustment

rating_adjustment:
  买入/强烈推荐/增持 → +2
  减持/卖出          → -2
  其他               → 0

eps_adjustment:
  eps > 0 → +1
  eps ≤ 0 → 0
```

### 6.3 共识度计算

```
consensus_score = bull_ratio × ln(report_count + 1)

含义：看多占比 × 研报数量的对数
  - 看多占比越高 → 越高
  - 研报越多 → 越高（对数衰减，避免数量碾压）
```

### 6.4 评级动量

```
评级分数: 买入=3, 增持=2, 中性=1, 减持=-1, 卖出=-2

升级: 当前分数 > 前一次分数
降级: 当前分数 < 前一次分数
新覆盖: 该股票历史上首次出现研报
```

---

## 七、因子统计（2023-01-01 ~ 2026-08-07）

| 因子 | 有数据天 | 日均值 | 说明 |
|------|----------|--------|------|
| report_count | 1226 | 49.6 | 全市场日均研报数（去重且有行业字段） |
| bull_ratio | 1226 | 100% | 看多占比（含评级报告多为正面） |
| consensus_score | 1226 | 3.25 | 共识度 |
| rating_upgrades | 1226 | 6.7/天 | 评级升级 |
| rating_downgrades | 1226 | 6.8/天 | 评级降级 |
| new_coverage_count | 1226 | 2.7/天 | 新覆盖股票 |
| report_attention_surge | 362 | - | 至少一个行业出现关注度激增的日期数；行业事件共2428次 |
| consensus_count | 1226 | 5.7/天 | 共识股票 |

---

## 八、NAV自定义因子（月频）

来源：基金NAV净值 → 分段IC测试

数据路径：`scripts/custom_factors.py` → `CUSTOM_FACTORS` 注册表

| 因子ID | 名称 | 计算方式 | 方向 |
|--------|------|----------|------|
| `nav_dd_recovery` | 回撤恢复质量 | 深度回撤的恢复速度加权均值 | ↑ |
| `nav_tail_adj_return` | 尾部风险调整收益 | 年化收益 / \|5%分位日收益\| | ↑ |
| `nav_updown_capture` | 上下行捕获比 | 上涨日均收益 / \|下跌日均收益\| | ↑ |
| `nav_dd_pattern` | 回撤模式评分 | `(1-avg_depth) × recovery_rate / (1+dd_per_year)` | ↑ |
| `nav_consistency` | 滚动收益一致性 | 60日滚动收益正收益率 × (1-变异系数) | ↑ |
| `nav_calmar_2y` | 近2年Calmar比率 | 近2年年化收益 / 最大回撤 | ↑ |
| `nav_recovery_days` | 最大回撤恢复天数 | 负数（恢复越快值越大） | ↑ |
| `nav_skewness` | 收益偏度 | `E[((r-μ)/σ)³]` | ↑ |

---

## 九、tsfresh自动挖掘因子（月频）

来源：NAV日收益率序列 → tsfresh EfficientFCParameters 自动提取

数据路径：`data/factor/tsfresh/tsfresh_registry.json` + `tsfresh_features.csv`

挖掘方法：
- 输入：每只基金的日收益率序列（`daily_return_pct`）
- 工具：tsfresh EfficientFCParameters（73个特征函数）
- 筛选：截面Spearman IC测试，按|IC|降序取Top N
- 注册：每个因子记录挖掘方法、计算方式、IC/ICIR/正IC率

边界校验：
- NAV数据最少252天
- IC测试最少30只基金
- IC样本数 >= 3个月

### 特征函数分类

| 类别 | 示例特征 | 说明 |
|------|----------|------|
| 统计 | mean, variance, skewness, kurtosis | 基础统计量 |
| 分位数 | quantile, index_mass_quantile | 分布形状 |
| 自相关 | autocorrelation, partial_autocorrelation | 序列依赖 |
| 熵 | approximate_entropy, permutation_entropy, binned_entropy | 复杂度 |
| 趋势 | linear_trend, agg_linear_trend | 线性趋势 |
| 频域 | fft_coefficient, cwt_coefficients, spkt_welch_density | 频谱分析 |
| 峰谷 | number_peaks, first_location_of_maximum | 极值位置 |
| 变化 | abs_energy, absolute_sum_of_changes, mean_abs_change | 变化幅度 |
| 分段 | energy_ratio_by_chunks, range_count | 分段统计 |

### 注册格式

```json
{
  "tsf__abs_energy": {
    "feature_name": "value__abs_energy",
    "mining_method": "tsfresh EfficientFCParameters 自动提取",
    "computation": "tsfresh.abs_energy(daily_return_pct)",
    "direction": 1,
    "mean_ic": 0.0123,
    "icir": 0.45,
    "positive_pct": 0.67,
    "n_months": 12,
    "n_funds": 500,
    "source": "NAV日收益率序列"
  }
}
```

---

## 十、命名规范

### 脚本命名

格式：`{动词}_{对象}.py`

| 脚本 | 功能 |
|------|------|
| `market_fetch.py` | 拉取行情数据 |
| `market_mine.py` | 挖掘行情因子 |
| `report_fetch.py` | 拉取研报数据 |
| `report_mine.py` | 挖掘研报因子 |
| `factor_tsfresh.py` | tsfresh自动因子挖掘 |
| `factor_combine.py` | 因子组合测试 |
| `factor_alpha_test.py` | 因子Alpha回测 |
| `ic_rolling_test.py` | IC滚动窗口测试 |
| `ic_rolling_audit.py` | 滚动IC审计 |
| `ic_all_sources.py` | 五源因子IC测试 |
| `normalize_factors.py` | 因子存储规范化 |
| `morning_brief.py` | 晨间简报 |
| `midday_update.py` | 盘中增量更新 |

### 因子ID命名

格式：`{来源前缀}_{因子名}`

| 来源 | 前缀 | 示例 |
|------|------|------|
| 政策信号 | `policy_` | `policy_total_score`, `policy_composite_score` |
| 研报热力 | `report_` | `report_count`, `bull_ratio`, `consensus_score` |
| 行业密度 | `sector_` | `sector.heat_7d`, `sector.momentum` |
| 评级动量 | `rating_` | `rating_upgrades`, `rating_downgrades` |
| 市场行情 | `market_` | `momentum_5d`, `volatility_20d` |
| NAV因子 | `nav_` | `sharpe`, `sortino`, `calmar` |
| NAV自定义 | `nav_` | `nav_dd_recovery`, `nav_skewness` |
| tsfresh | `tsf_` | `tsf_value__abs_energy` |

### 日志命名

格式：`YYYY-MM-DD_{描述}.md`

示例：`2026-06-30_tsfresh_factor_mining.md`

### 数据目录

```
data/
├── factor/
│   ├── daily/          # 日频因子JSON
│   │   ├── report_heat/
│   │   ├── report_momentum/
│   │   ├── sector_density/
│   │   └── market/
│   ├── weekly/         # 周频因子JSON
│   ├── monthly/        # 月频因子JSON
│   ├── ic/             # IC测试结果
│   └── tsfresh/        # tsfresh挖掘结果
│       ├── tsfresh_registry.json
│       ├── tsfresh_features.csv
│       └── tsfresh_ic_all.json
├── market/
│   ├── stock/          # 个股K线JSON
│   └── index/          # 指数K线JSON
└── reports/
    └── raw_json/       # 研报原始数据
```

### JSON文件格式规范

所有因子JSON文件：
1. 顶层必须有 `date` 字段（第一位）
2. 因子值平铺，不嵌套在 `aggregate` 等子结构里
3. 数值型字段直接存储，非数值字段（如 `top_sectors`）保持原结构

---

## 十一、因子与广度法则

广度法则：IR = IC × √N

当前因子库共 **~55个因子**，分属6个信号类型：
1. 政策信号（9个日频 + 4个周频 + 4个月频）
2. 研报热力（10个日频）
3. 行业密度（14个日频：5个基础 + 9个衍生）
4. 评级动量（5个日频）
5. 市场行情（13个日频：5个指数级 + 5个市场宽度 + 3个技术因子）
6. NAV自定义（8个月频）

因子间低相关性来源：
- 政策 vs 研报：不同信息源
- 热力 vs 动量：存量 vs 变化量
- 行业 vs 全市场：局部 vs 整体
- NAV vs 市场：基金层面 vs 市场层面
