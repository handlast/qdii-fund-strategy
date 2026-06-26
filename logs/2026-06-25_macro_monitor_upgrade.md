# 2026-06-25~26 macro_monitor.py 升级日志

---

## 第一轮：基础功能（2026-06-25 白天）

### 1. XLY 影子匹配（新增）
- 新增 `XLY_TOP_HOLDINGS_FALLBACK` 硬编码 XLY 前 20 大可选消费龙头
- 新增 `XLY_NAME_ALIASES` 中英文对照映射（20 组）
- 新增 `fetch_xly_holdings_live()` — 尝试 OpenBB 实时拉取，国内网络不通自动回退
- 新增 `_get_xly_live_names()` — 懒加载，只拉一次
- 新增 `shadow_match_score()` — 两层匹配：硬编码别名 + 实时子串

### 2. LLM 纯度检查升级
- `check_purity_batch()` 返回值从 `list[str]` 改为 `tuple[list[str], dict]`
- prompt 新增 XLY 重合信息，告知 LLM "XLY重合>=2 是天选之基"
- MACRO_SYSTEM prompt 新增 XLY 辅助参考

### 3. 基金经理重要性分档（新增）
- 新增 `classify_manager_importance(fund_type, fund_name)` → `(权重, 标签)`
  - 主动型(0.8): QDII 混合/股票型
  - 主题型(0.4): 行业主题（芯片/新能源/科技互联网）
  - 指数型(0.0): 跟踪指数
- 集成到 `check_purity_batch` prompt 和 `build_fund_summary`

### 4. 防御行动清单（新增）
- 新增 `print_defense_plan()` — 防御信号触发时输出：
  - ① 停止定投
  - ② 当前持仓审查（收益/赎回费/决策建议）
  - ③ XLY 高重合基金提示
  - ④ 转进攻触发条件

### 5. 输出增强
- `print_result()` 新增 XLY 匹配排名 + 配置建议带 ★XLY 标签
- `build_fund_summary()` 新增 [主动型/主题型/指数型] 标签 + XLY 重合度
- CSV 结果新增 `xly_shadow_match` 和 `allocation` 列
- CSV 写入加 PermissionError 容错

### 6. 因子权重回测（新增脚本）
- 新建 `tools/factor_backtest.py`
- 720 种权重组合穷举 × 3 种基金类型

---

## 第二轮：修复（2026-06-25 晚间）

### 修复 1: QDII 指数型基金漏判
- 问题：`classify_manager_importance` 只检测"指数/etf/被动/index"四个关键词
- 标普500、纳斯达克100、恒生、日经225 等纯被动 QDII 基金被错分为主动型
- 修复：新增 18 个指数关键词（标普/s&p/纳斯达克/nasdaq/纳指/恒生/hang seng/日经/nikkei/dax/msci/中证/沪深300/罗素/russell）
- 同步修复 `tools/factor_backtest.py` 中的同名函数

### 修复 2: 动态因子权重（避免 2024 回测过度拟合）
- 问题：回测权重是拿 2024 答案推导的公式，2026 宏观环境剧变后可能严重失准
- 修复：新增 `get_dynamic_weights(fund_type_tag, macro_data)` 函数
  - 基准权重沿用回测底稿（主动型/主题型各一套）
  - VIX > 25 → 回撤权重 +10%（恐慌市场防守优先）
  - DGS10 > 4.5% → 经理任期 +8%（加息周期老将更稳）
  - 美元指数上行 >2% → 规模 +5%（大船抗风浪）
  - 自动归一化，权重之和始终 = 1

### 修复 3: pypfopt 无解崩溃防护
- 问题：DGS10 > 4.5% 时给科技基加权重上限 20%，若候选池全是科技基 → 约束无解 → 脚本死机
- 修复：
  - 加约束前先检查非科技基金数量，< 2 只时跳过约束并打印警告
  - 优化失败时自动尝试无约束 fallback（bounds=0-100%）
  - 双重 try-except 防崩溃

### 修复 4: 防御清单具体盯盘数字
- 问题：转进攻条件写宏观经济学黑话，用户不知道具体盯什么数字
- 修复：
  - DGS10: 自动计算"当前值降 30bp"为目标（最低 4.0%）
  - VIX: 硬编码 < 18 为触发线
  - 美元指数: 22 日动量为负（当前价 < 22日前价格）
  - 高收益债利差: 22 日内未扩大超 10bp
  - 实时显示 [OK]/[  ] 状态 + 达成数/总数
  - 未全部达成时红字警告"雷打不动保持防御"

### 修复 5: XLY 硬编码季度更新警告
- 在 XLY_TOP_HOLDINGS_FALLBACK 上方添加醒目注释
- 提醒每季度末（3/6/9/12月）需手动更新硬编码列表
- 提供更新方法（SPDR 官网或 OpenBB 拉取）

### 修复 6: 美元指数判定逻辑修正
- 原写法"连续22日下行"在数学上极罕见（中间一天都不能反弹）
- 修正为"22日动量为负"（当前价 < 22日前价格）
- 同步修正 `get_dynamic_weights()` 中的美元指数判定

### 修复 7: pypfopt 无约束 fallback 降级为 Equal Weight
- 当双重 try-except 都失败时，不再直接 return {}
- 降级为平均分配（Equal Weight）+ 黄字警告"请人工介入审查"
- 确保极端情况下仍能输出配置建议，不会白屏

---

## 第三轮：2025 回测验证 + 接入实际流程（2026-06-26 凌晨）

### 修复 8: 因子权重 2025 年验证 + 接入打分流程

#### 8a. factor_backtest.py 支持指定验证年份
- `eval_year` 默认从 2024 → 2025
- CLI 支持 `--year` 参数：`python tools/factor_backtest.py --year 2024`
- 输出标题/收益标签全部用变量，CSV 路径带年份

#### 8b. 2025 年回测结果（发现 2024 权重严重过拟合）

**全量最优（62 只 QDII，2025 年）**
| 因子 | 2024 权重 | 2025 权重 | 变化 |
|------|-----------|-----------|------|
| Sharpe | **53%** | 17% | ↓ 36pp |
| 基金规模 | 20% | **25%** | ↑ |
| 经理任期 | 13% | 8% | ↓ |
| 最大回撤 | 7% | **25%** | ↑ 18pp |
| 经理重要性 | 7% | **25%** | ↑ 18pp |
| 收益 | +17.3% | +43.1% | 大牛市 |

**主动型（52 只，2025 年）**
| 因子 | 2024 | 2025 |
|------|------|------|
| Sharpe | 17% | 22% |
| 经理任期 | **25%** | 11% |
| 基金规模 | **25%** | 22% |
| 最大回撤 | 17% | 22% |
| 经理重要性 | 17% | 22% |
| 收益 | +18.3% | +47.1% |

**主题型（10 只，2025 年）**
| 因子 | 2024 | 2025 |
|------|------|------|
| Sharpe | **33%** | 25% |
| 经理重要性 | **33%** | **0%** |
| 基金规模 | 17% | **38%** |
| 经理任期 | 8% | 12% |
| 最大回撤 | 8% | 25% |
| 收益 | +20.8% | +42.6% |

**关键发现：**
1. 2025 是大牛市（+43~47%），权重区分度极低 — Top 10 组合选的基金完全相同
2. 2024 的"Sharpe 53%为王"在 2025 不成立 — 牛市里 Sharpe 拉不开差距
3. 主题型的经理重要性从 33% → 0% — 牛市里赛道比选股重要
4. 进一步印证：静态回测权重是刻舟求剑，必须用 `get_dynamic_weights()` 动态调权

#### 8c. get_dynamic_weights 接入实际打分流程
- 删除 `local_rank_by_sharpe()`（单因子排序）
- 新增 `score_and_rank_funds()`（多因子打分）：
  - 每只基金分类（主动型/主题型/指数型）
  - 拉净值算 Sharpe + 回撤
  - 调用 `get_dynamic_weights(mgr_tag, macro_data)` 获取实时权重
  - 五因子加权打分排序
  - 指数型不参与打分，直接通过
- `fetch_manager_size()` 新增提取 `tenure_days` → `tenure_years`
- `hard_filter()` 合并 `tenure_years` 列
- `main()` 中宏观数据提前到 Step 1 硬过滤后拉取，供打分函数使用

---

## 第四轮：结构性问题修复（2026-06-26 凌晨）

### 修复 9: XLY 硬编码列表更新 + 数据新鲜度标注
- XLY_TOP_HOLDINGS_FALLBACK 更新为 SSGA Jun 24 2026 数据（WebFetch 抓取）
- RCL（皇家加勒比）进入 Top 10，Nike 降至第 20 位
- 添加醒目注释提醒季度更新，提供 WebFetch 更新方法
- `score_and_rank_funds()` 输出中新增数据新鲜度黄色警告：
  - 基金规模/经理任期来自季报，滞后≤3个月
  - XLY 硬编码列表需季度末手动刷新

### 修复 10: 季报数据滞后结构性说明
- 基金规模（AUM）和经理任期来自公募基金季报，非实时数据
- 2026年6月底运行 → 最新可用数据为 2026Q1（3月）
- 二季报（6月30日数据）要到 7月中下旬才全量披露
- 打分输出中标注数据截止时间，避免用户误以为是实时数据

---

## 新增脚本：压力测试沙箱

### `tools/macro_backtest_sandbox.py`
- FRED 10 年历史数据自动扫描极端宏观时期（VIX>25 + DXY 22日动量为正）
- 验证 `get_dynamic_weights()` 在极端时期的权重调整
- XLY 离线 fallback 测试（mock 网络断连）
- pypfopt Equal Weight 降级测试（mock 优化器崩溃）
- 输出 JSON 报告到 `tests/sandbox_stress_test_report.json`
- CLI: `python tools/macro_backtest_sandbox.py`（全量）或 `--quick`（跳过 FRED）

#### 首次运行结果（2026-06-26）
- 10 个极端时期识别（2024-08 ~ 2026-04）
- VIX 峰值 52.33（2025-04 关税冲击）
- DD 权重提升 +9.73% 在所有极端期均触发
- DGS10 最高仅 4.50%（=阈值），tenure +8% 提升从未触发（10年数据事实）
- XLY 离线匹配 2 只（Amazon, Tesla），硬编码 fallback 正常
- pypfopt Equal Weight 降级 33.3%×3，黄字警告已触发
- **[PASS] 压力测试全部通过**

---

## 全链路验证（2026-06-26）

```
python tools/macro_monitor.py --skip-llm
```
- 硬过滤后 62 只 → 多因子动态打分 → 最终候选 10 只
- 动态权重: sharpe=17%, mgr_tenure=25%, fund_size=25%, max_drawdown=17%, manager_importance=17%
- 数据新鲜度警告正常输出
- 宏观信号: 【进攻】（10Y收益率下降 + 美元指数上升）
- Max Sharpe 优化正常，无止盈触发
- 结果保存: results/macro_monitor_2026-06-26.csv

```
python tools/macro_backtest_sandbox.py
```
- **[PASS] 压力测试全部通过**

```
python tools/factor_backtest.py --year 2025
```
- 全量最优: +43.1%, 主动型: +47.1%, 主题型: +42.6%

---

## FMP/OpenBB 状态
- FMP 免费 tier 不支持 ETF holdings（付费接口）
- OpenBB/yfinance 国内网络超时
- SSGA 官网可访问，WebFetch 能抓取 Top 10 持仓（每日更新）
- 当前用硬编码 XLY 拉持仓，季度更新即可

## 文件变更清单

| 文件 | 变更类型 | 说明 |
|------|----------|------|
| `tools/macro_monitor.py` | 修改 | 修复 1-10，新增函数，删除 local_rank_by_sharpe |
| `tools/factor_backtest.py` | 修改 | 修复 1 同步，支持 --year 参数 |
| `tools/macro_backtest_sandbox.py` | 新增 | 压力测试沙箱 |
| `tests/sandbox_stress_test_report.json` | 新增 | 沙箱测试报告 |
| `results/factor_backtest_2025.csv` | 新增 | 2025 年回测结果 |
| `results/macro_monitor_2026-06-26.csv` | 新增 | 全链路运行结果 |
